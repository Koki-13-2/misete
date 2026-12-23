"""声・元の音・クリック音・BGM を1本に混ぜる。"""
from pathlib import Path
import numpy as np
from .media import SR, load_audio, read_wav, write_wav
from .model import clip_len


def click_sound():
    n = int(SR * 0.05)
    t = np.arange(n) / SR
    rng = np.random.default_rng(1)
    return (np.sin(2 * np.pi * 1900 * t) * np.exp(-t * 160) * 0.10 + rng.normal(0, 1, n) * np.exp(-t * 700) * 0.05).astype(np.float32)


def builtin_bgm(sec=32):
    """内蔵BGM。ここで計算して作る音なので、権利表記はいらない。"""
    out = np.zeros(int(sec * SR), np.float32)
    beat = 0.5
    chords = [(48, 64, 67, 71), (45, 60, 64, 67), (53, 60, 65, 69), (43, 59, 62, 67)]
    mel = [76, None, 74, 71, None, 67, 71, None, 72, None, 71, 67, None, 64, 67, None,
           69, None, 72, 76, None, 74, 72, None, 71, None, 74, 79, None, 74, 71, None]

    def note(at, midi, dur, vol, bright):
        n = int(dur * SR)
        t = np.arange(n) / SR
        f = 440 * 2 ** ((midi - 69) / 12)
        x = (np.sin(2 * np.pi * f * t) + bright * np.sin(4 * np.pi * f * t) * np.exp(-t * 6)) * np.exp(-t * 3.2 / dur)
        x *= np.minimum(1, t / 0.006) * np.minimum(1, (dur - t) / 0.05) * vol
        i = (int(at * SR) + np.arange(n)) % len(out)
        out[i] += x.astype(np.float32)
    for b in range(int(sec / beat)):
        ch = chords[b // 4 % 4]
        if b % 4 == 0:
            note(b * beat, ch[0], 1.9, 0.10, 0.4)
        note(b * beat, ch[1 + b % 3], 0.8, 0.045, 0.2)
        note(b * beat + beat / 2, ch[1 + (b + 1) % 3], 0.6, 0.030, 0.2)
        m = mel[b % 32]
        if m and b // 32 % 2 == 0:
            note(b * beat, m, 1.0, 0.045, 0.3)
    return out


def mix(p, tm, pdir: Path):
    N = int(tm["dur"] * SR) + 1
    voice, other = np.zeros(N, np.float32), np.zeros(N, np.float32)

    def add(buf, x, at, g=1.0):
        i = int(at * SR)
        x = x[:max(0, N - i)]
        buf[i:i + len(x)] += x * g
    ck = click_sound()
    for s, l in zip(p["scenes"], tm["scenes"]):
        for v in s["voices"]:
            r = l["voices"].get(v["id"])
            if r:
                add(voice, read_wav(pdir / r["file"])[0], l["start"] + v["start"], float(v.get("volume", 1)))
        at = l["start"]
        for c in s["clips"]:
            m = p["media"].get(c.get("media"), {})
            if "in" in c:
                if m.get("audio") and c.get("volume", 1) > 0:
                    x = read_wav(pdir / m["audio"])[0][int(c["in"] * SR):int(c["out"] * SR)]
                    if c["speed"] != 1 and len(x):
                        x = np.interp(np.arange(int(len(x) / c["speed"])) * c["speed"], np.arange(len(x)), x)
                    x = x.astype(np.float32).copy()
                    f = min(240, len(x) // 2)
                    if f:
                        x[:f] *= np.linspace(0, 1, f)
                        x[-f:] *= np.linspace(1, 0, f)
                    add(other, x, at, float(c.get("volume", 1)))
                if p.get("click_sound"):
                    for ct, *_ in m.get("clicks", []):
                        if c["in"] <= ct < c["out"]:
                            add(other, ck, at + (ct - c["in"]) / c["speed"])
            at += clip_len(c)
    out = voice + other
    b = p.get("bgm") or {}
    if b.get("file") and float(b.get("volume", 0)) > 0:
        x = builtin_bgm() if b["file"] == "builtin" else load_audio(pdir / b["file"])
        if len(x):
            x = np.resize(x, N)
            if b["file"] != "builtin":
                x = x * (0.06 / max(np.sqrt(np.mean(x ** 2)), 1e-4))
            hop = SR // 50                        # 声が出ている間はBGMを下げる
            e = np.array([np.abs(voice[i:i + hop]).max() for i in range(0, N, hop)]) > 0.02
            e = np.convolve(np.pad(e.astype(float), 25, "edge"), np.hanning(27) / np.hanning(27).sum(), "same")[25:-25]
            duck = np.interp(np.arange(N), np.arange(len(e)) * hop, 1 - 0.62 * np.clip(e * 1.5, 0, 1))
            fade = np.minimum(1, np.minimum(np.arange(N) / (SR * 0.5), (N - np.arange(N)) / (SR * 1.5)))
            out = out + (x * duck * fade * float(b["volume"])).astype(np.float32)
    return out


def write_mix(p, tm, pdir, path):
    write_wav(path, mix(p, tm, Path(pdir)))
