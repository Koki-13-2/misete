"""音声合成と口の形。文ごとに合成するので、字幕と音声の時刻が正確に合う。

engine:
  openjtalk  端末内で完結。追加インストール不要 (声: HTS Voice "Mei", CC BY 3.0)
  voicevox   起動中の VOICEVOX を使う (http://127.0.0.1:50021)
  aivis      起動中の AivisSpeech を使う (http://127.0.0.1:10101, VOICEVOX 互換)
  google / aws / azure / openai / elevenlabs / compatible
             各社のAPI (cloud.py)。voice に声の名前、model にモデル名を書く
  none       無音。文字数から長さを見積もる
"""
import hashlib, io, json, re, tempfile, threading, urllib.error, urllib.parse, urllib.request, wave
from pathlib import Path
import numpy as np
from . import MiseteError, cloud
from .media import SR, load_audio, read_wav, write_wav

GAP = 0.22
_lock, _locks = threading.Lock(), {}
URLS = {"voicevox": "http://127.0.0.1:50021", "aivis": "http://127.0.0.1:10101"}


def show_text(s):
    """{表示|よみ} の表示側。"""
    return re.sub(r"\{([^{}|]+)\|([^{}|]+)\}", r"\1", s)


def read_text(s, readings=None):
    s = re.sub(r"\{([^{}|]+)\|([^{}|]+)\}", r"\2", s)
    for k in sorted(readings or {}, key=len, reverse=True):
        s = s.replace(k, str(readings[k]))
    return s


def sentences(text, limit=60):
    out = []
    for s in re.findall("[^。!?\uff01\uff1f\n]+[。!?\uff01\uff1f」』\uff09)]*", text):
        s = s.strip()
        if not s:
            continue
        while len(show_text(s)) > limit and "、" in s[10:-6]:
            mid = min((m.start() for m in re.finditer("、", s) if 10 <= m.start() < len(s) - 6),
                      key=lambda i: abs(i - len(s) / 2))
            if s[:mid].count("{") != s[:mid].count("}"):
                break
            out.append(s[:mid + 1])
            s = s[mid + 1:]
        out.append(s)
    return out


def _openjtalk(text, v):
    import pyopenjtalk
    x, sr = pyopenjtalk.tts(text, speed=float(v.get("speed", 1)) * 1.02, half_tone=float(v.get("pitch", 0)))
    return align(np.asarray(x, np.float32) / 32768, text)


def _cloud(text, v):
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "a"
        f.write_bytes(cloud.speak(text, v))
        return align(load_audio(f), text)


def align(x, text):
    """前後の無音を落とし、文の読みと音量から口の形の時刻を割り出す。"""
    import pyopenjtalk
    sr = SR
    if len(x) < sr // 20 or np.abs(x).max() < 1e-4:
        return np.zeros(SR // 5, np.float32), []
    env = np.convolve(np.abs(x), np.ones(480) / 480, "same")
    on = np.flatnonzero(env > env.max() * 0.04)
    a, b = max(0, on[0] - 1200), min(len(x), on[-1] + 2400)
    x, env = x[a:b], env[a:b]
    ph = pyopenjtalk.g2p(text).split()
    w = [2.6 if p in ("pau", "sil") else 1.0 if p in "aiueoAIUEO" else 0.75 if p in ("N", "cl") else 0.55 for p in ph]
    t, end = 1200 / sr, len(x) / sr - 2400 / sr
    k = (end - t) / max(sum(w), 1e-6)
    mouth = []
    for p, wi in zip(ph, w):
        shape = p if p in ("a", "i", "u", "e", "o") else "n" if p in ("N", "m", "b", "p", "pau", "sil", "cl") else None
        i = min(int((t + wi * k / 2) * sr), len(env) - 1)
        if shape and shape != "n" and env[i] < env.max() * 0.06:
            shape = "n"
        if shape:
            mouth.append([t, shape])
        t += wi * k
    return x, mouth + [[t, "n"]]


def _http(url, data=b"", timeout=120):
    req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "application/json"})
    # 端末内のエンジンなので、社内プロキシの設定は通さない
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
        return r.read()


def _voicevox(text, v):
    eng = v["engine"]
    base, sp = v.get("url") or URLS[eng], v.get("speaker", 3 if eng == "voicevox" else 888753760)
    try:
        q = json.loads(_http(f"{base}/audio_query?" + urllib.parse.urlencode({"text": text, "speaker": sp})))
        q.update(speedScale=float(v.get("speed", 1)), pitchScale=float(v.get("pitch", 0)),
                 intonationScale=float(v.get("intonation", 1)), prePhonemeLength=0.05, postPhonemeLength=0.08)
        raw = _http(f"{base}/synthesis?speaker={sp}", json.dumps(q).encode())
    except urllib.error.HTTPError as e:
        raise MiseteError(f"{eng} が読み上げに失敗しました (speaker={sp}): {e.read()[:200].decode('utf8', 'replace')}")
    except OSError:
        raise MiseteError(f"{base} に接続できません。{'VOICEVOX' if eng == 'voicevox' else 'AivisSpeech'} を起動してください"
                          "(起動せずに試すなら voice.engine を openjtalk に)")
    with wave.open(io.BytesIO(raw)) as w:
        sr, ch = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, ch).mean(1).astype(np.float32) / 32768
    if sr != SR:
        n = int(len(x) * SR / sr)
        x = np.interp(np.arange(n) * sr / SR, np.arange(len(x)), x).astype(np.float32)
    t, k, mouth = 0.05 / q["speedScale"], 1 / q["speedScale"], []
    for ph in q["accent_phrases"]:
        for m in ph["moras"] + ([ph["pause_mora"]] if ph.get("pause_mora") else []):
            c = (m.get("consonant_length") or 0) * k
            if m.get("consonant") in ("m", "b", "p", "my", "by", "py"):
                mouth.append([t, "n"])
            t += c
            vw = m["vowel"].lower()
            mouth.append([t, vw if vw in ("a", "i", "u", "e", "o") else "n"])
            t += m["vowel_length"] * k
    return x, mouth + [[t, "n"]]


def _silent(text, v):
    n = len(re.sub(r"[\s、。]", "", text))
    d = max(0.6, n / 7.5 / float(v.get("speed", 1)))
    return np.zeros(int(d * SR), np.float32), []


def _from_file(path):
    x = load_audio(path)
    step = SR // 15
    e = np.array([np.sqrt(np.mean(x[i:i + step] ** 2)) for i in range(0, len(x), step)] or [0])
    top = max(np.percentile(e, 95), 1e-4)
    return x, [[i / 15, "n" if v < top * .15 else "u" if v < top * .4 else "e" if v < top * .7 else "a"] for i, v in enumerate(e)]


def _sentence(fn, text, v, d):
    """文ごとに保存しておく。1文だけ直したとき、残りの文を作り直さない (料金もかからない)。"""
    k = hashlib.sha1(json.dumps([text, v, 1], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    with _lock:
        lk = _locks.setdefault("s" + k, threading.Lock())
    with lk:
        wav, js = d / f"s-{k}.wav", d / f"s-{k}.json"
        if js.exists():
            return read_wav(wav)[0], json.loads(js.read_text("utf8"))
        x, m = fn(text, v)
        write_wav(wav, x)
        js.write_text(json.dumps(m), "utf8")
        return x, m


def unsent(p, pdir):
    """これから外部サービスへ送ることになる文字数。"""
    n = 0
    for s in p["scenes"]:
        for v in s["voices"]:
            if v.get("text") and not v.get("file"):
                k, c = voice_key(v, p["voice"], p.get("readings") or {})
                if c.get("engine") in cloud.SERVICES and not (Path(pdir) / "voice" / f"{k}.json").exists():
                    n += len(read_text(v["text"], p.get("readings")))
    return n


def voice_key(item, cfg, readings):
    v = {**cfg, **(item.get("voice") or {})}
    v.pop("credit", None)
    src = json.dumps([item.get("text", ""), item.get("file"), v, readings, 4], sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(src.encode()).hexdigest()[:16], v


def synth(item, project, pdir: Path):
    """1つの声を用意し {file, dur, mouth, captions} を返す。同じ内容なら作り直さない。"""
    readings = project.get("readings") or {}
    key, v = voice_key(item, project.get("voice") or {"engine": "openjtalk"}, readings)
    d = pdir / "voice"
    meta = d / f"{key}.json"
    with _lock:
        lk = _locks.setdefault(key, threading.Lock())
    with lk:
        if meta.exists():
            return json.loads(meta.read_text("utf8"))
        d.mkdir(parents=True, exist_ok=True)
        eng = v.get("engine", "openjtalk")
        parts, mouth, caps, t = [], [], [], 0.0
        sents = sentences(item.get("text", ""))
        if item.get("file"):
            x, mouth = _from_file(pdir / item["file"])
            parts, total = [x], max(1, sum(len(show_text(s)) for s in sents))
            dur = len(x) / SR
            for s in sents:
                n = dur * len(show_text(s)) / total
                caps.append([round(t, 3), round(t + n, 3), show_text(s).rstrip("。")])
                t += n
        else:
            fn = {"openjtalk": _openjtalk, "voicevox": _voicevox, "aivis": _voicevox, "none": _silent, **{k: _cloud for k in cloud.SERVICES}}.get(eng)
            if not fn:
                raise MiseteError(f"voice.engine が不明です: {eng}(openjtalk / voicevox / aivis / {' / '.join(cloud.SERVICES)} / none)")
            for s in sents:
                x, m = _sentence(fn, read_text(s, readings), v, d)
                n = len(x) / SR
                mouth += [[t + a, b] for a, b in m]
                caps.append([round(t, 3), round(t + n, 3), show_text(s).rstrip("。")])
                parts += [x, np.zeros(int(GAP * SR), np.float32)]
                t += n + GAP
            parts = parts[:-1] or [np.zeros(SR // 5, np.float32)]
        x = np.concatenate(parts)
        loud = x[np.abs(x) > 0.01]
        if len(loud):  # 文や声が変わっても音量をそろえる
            x = x * min(0.13 / np.sqrt(np.mean(loud ** 2)), 0.95 / np.abs(x).max())
        write_wav(d / f"{key}.wav", x)
        res = {"file": f"voice/{key}.wav", "dur": round(len(x) / SR, 3),
               "mouth": [[round(a, 3), b] for a, b in mouth], "captions": caps}
        meta.write_text(json.dumps(res, ensure_ascii=False), "utf8")
        return res


def credit(cfg):
    if cfg.get("credit"):
        return cfg["credit"]
    eng = cfg.get("engine", "openjtalk")
    if eng == "openjtalk":
        return 'Voice: HTS Voice "Mei" (Nagoya Institute of Technology, CC BY 3.0)'
    if eng == "voicevox":
        sp = cfg.get("speaker", 3)
        try:
            op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for c in json.loads(op.open((cfg.get("url") or URLS["voicevox"]) + "/speakers", timeout=3).read()):
                if any(s["id"] == sp for s in c["styles"]):
                    return f"VOICEVOX:{c['name']}"
        except OSError:
            pass
        return "VOICEVOX:ずんだもん" if sp in (1, 3, 5, 7, 22, 38) else "VOICEVOX:(使った声の名前)"
    return ""


def local_voices(eng):
    if eng not in URLS:
        return []
    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        r = json.loads(op.open(URLS[eng] + "/speakers", timeout=5).read())
    except OSError:
        raise MiseteError(f"{'VOICEVOX' if eng == 'voicevox' else 'AivisSpeech'} が起動していません")
    return [[str(s["id"]), f"{c['name']}({s['name']})"] for c in r for s in c["styles"]]
