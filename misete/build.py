"""台本と録画の記録から、編集済みの状態のプロジェクトを組み立てる。"""
import time
from pathlib import Path
import yaml
from . import MiseteError, character, design
from .media import cut_still, ingest
from .model import clip_len, normalize, save, uid
from .record import check, record, step_of
from .tts import credit, synth

GAP, TAIL = 0.3, 0.45
KEYS = ("title", "width", "height", "layout", "voice", "readings", "character", "captions", "click_sound", "theme")


def read_script(path):
    try:
        s = yaml.safe_load(Path(path).read_text("utf8"))
    except FileNotFoundError:
        raise MiseteError(f"台本がありません: {path}")
    except yaml.YAMLError as e:
        raise MiseteError(f"台本の書式が正しくありません: {e}")
    check(s)
    return s


def _say(v):
    return {"text": v} if isinstance(v, str) else dict(v)


def build(script_path, pdir=None, log=print, template=None):
    script_path = Path(script_path).resolve()
    base, script = script_path.parent, read_script(script_path)
    pdir = Path(pdir) if pdir else script_path.with_suffix(".misete")
    pdir.mkdir(parents=True, exist_ok=True)
    proj = {k: script[k] for k in KEYS if k in script}
    proj.setdefault("title", script_path.stem)
    if script.get("size"):
        proj["width"], proj["height"] = script["size"]
    media = {}
    if "bgm" in script:
        b = script["bgm"]
        proj["bgm"] = {"file": "builtin"} if b is True or b == "builtin" else {"file": ""} if not b else {"file": b} if isinstance(b, str) else dict(b)
        f = proj["bgm"].get("file")
        if f and f != "builtin":
            proj["bgm"]["file"] = str((base / f).resolve())
    if isinstance(proj.get("character"), (bool, str)):
        c = proj["character"]
        proj["character"] = {"show": c} if isinstance(c, bool) else {"look": c}
    look = (proj.get("character") or {}).get("look")
    if look and look not in character.BUILTIN:
        proj["character"]["look"] = str((base / look).resolve())
    theme = dict(script.get("theme") or {})
    if theme.get("logo"):
        theme["logo"] = str((base / theme["logo"]).resolve())
        if not Path(theme["logo"]).is_file():
            raise MiseteError(f"ロゴが見つかりません: {script['theme']['logo']}")
    ref = template or script.get("template")
    if ref:                                  # テンプレートを土台に、台本の theme で上書きする
        proj["template"], got = design.load_template(ref, base)
        theme = {**got, **theme}
    proj["theme"] = design.adopt(theme, pdir)
    tmp = normalize(proj)

    # 録画より先に声を作る。声の設定ミスに早く気づける
    n = 0
    for sc in script["scenes"]:
        for v in ([sc["say"]] if sc.get("say") else []) + [step_of(d, "")[1] for d in sc.get("do") or [] if "say" in (d if isinstance(d, dict) else {})]:
            synth(_say(v), tmp, pdir)
            n += 1
    log(f"声を {n} 件用意しました")
    steps = []
    if any(sc.get("do") for sc in script["scenes"]):
        media["rec"], steps = record(script, base, pdir, log)

    def add_media(f):
        mid, info = ingest(base / f, pdir)
        media[mid] = info
        return mid
    scenes, src = [], 0.0
    keep_still = float(script.get("max_still", 0.7))
    for i, sc in enumerate(script["scenes"]):
        s = {"id": uid("s"), "name": sc.get("name") or f"場面{i + 1}", "clips": [], "voices": [], "telops": [], "marks": [], "zooms": [], "inserts": []}
        for k in ("layout", "emotion", "transition", "character", "min_dur"):
            if k in sc:
                s[k] = sc[k]
        if sc.get("card"):
            s["card"] = {"title": sc["card"]} if isinstance(sc["card"], str) else dict(sc["card"])
            if s["card"].get("credit") is True:
                s["card"]["credit"] = credit(tmp["voice"])
        cur = [0.0]            # 場面内の現在時刻
        voice_end = [0.0]
        opened = []            # 場面の終わりまで続く目印・ズーム

        def hold(sec):
            if sec <= 0.001:
                return
            if not s["clips"] and "rec" in media:
                a = min(src, media["rec"]["dur"] - 1 / 30)
                s["clips"].append({"id": uid("c"), "media": "rec", "in": a, "out": a + 1 / 30, "speed": 1, "hold": 0})
                cur[0] += 1 / 30
            if s["clips"]:
                s["clips"][-1]["hold"] = round(s["clips"][-1]["hold"] + sec, 3)
            cur[0] += sec

        def say(v):
            v = _say(v)
            hold(voice_end[0] + (GAP if s["voices"] else 0) - cur[0])
            at = cur[0] + (0.25 if not s["voices"] else 0)
            s["voices"].append({"id": uid("v"), "start": round(at, 3), **v})
            voice_end[0] = at + synth(v, tmp, pdir)["dur"]
        if sc.get("say"):
            say(sc["say"])
        for st in [x for x in steps if x["scene"] == i]:
            v, val, ex, t0, t1 = st["verb"], st["value"], st["extra"], st["t0"], st["t1"]
            if v not in ("say", "highlight", "spotlight", "arrow", "blur", "zoom", "telop", "insert", "sync", "pause"):
                for a, b in cut_still(t0, t1, media["rec"]["active"], keep_still):
                    b = min(b, media["rec"]["dur"])
                    if b - a < 1 / 30:
                        continue
                    last = s["clips"][-1] if s["clips"] else None
                    if last and last["hold"] == 0 and last["speed"] == ex.get("speed", 1) and abs(last["out"] - a) < 0.05:
                        last["out"] = b
                    else:
                        s["clips"].append({"id": uid("c"), "media": "rec", "in": a, "out": b, "speed": float(ex.get("speed", 1)), "hold": 0})
                    cur[0] = sum(clip_len(c) for c in s["clips"])
            src = t1
            if v == "say":
                say({**_say(val), **ex})
            elif v == "sync":
                hold(voice_end[0] - cur[0])
            elif v == "pause":
                hold(float(val or 1))
            elif v in ("highlight", "spotlight", "arrow", "blur"):
                m = {"id": uid("m"), "kind": "box" if v == "highlight" else v, **st["box"], "start": round(cur[0] + 0.05, 3)}
                if ex.get("label"):
                    m["label"] = ex["label"]
                if v == "blur" or ex.get("dur") == "scene":
                    opened.append(m)
                    m["dur"] = 0.1
                else:
                    m["dur"] = float(ex.get("dur", 2.4))
                    hold(m["dur"] + 0.1)
                s["marks"].append(m)
            elif v == "zoom":
                for z in [z for z in opened if z["id"][0] == "z"]:
                    z["dur"] = round(max(0.3, cur[0] - z["start"]), 3)
                    opened.remove(z)
                if st.get("box"):
                    b, p = st["box"], float(ex.get("margin", 0.05))
                    z = {"id": uid("z"), "x": max(0, b["x"] - p), "y": max(0, b["y"] - p), "w": min(1, b["w"] + 2 * p), "h": min(1, b["h"] + 2 * p),
                         "start": round(cur[0], 3), "dur": 0.3}
                    opened.append(z)
                    s["zooms"].append(z)
                hold(0.7)
            elif v == "telop":
                n = {"text": val} if isinstance(val, str) else dict(val)
                n = {"id": uid("t"), "style": "point", "dur": 2.6, **n, **ex, "start": round(cur[0] + 0.05, 3)}
                s["telops"].append(n)
            elif v == "insert":
                n = {"id": uid("i"), "mode": "full", "dur": 3.0, **ex, "media": add_media(val), "start": round(cur[0], 3)}
                s["inserts"].append(n)
                if n["mode"] == "full":
                    hold(n["dur"])
        if sc.get("telop"):
            n = {"text": sc["telop"]} if isinstance(sc["telop"], str) else dict(sc["telop"])
            s["telops"].append({"id": uid("t"), "style": "title", "start": 0.2, "dur": 3.0, **n})
        end = max(cur[0], voice_end[0] + TAIL, float(sc.get("min_dur", 0)))
        if not s["clips"] and not s.get("card") and "rec" in media:
            hold(end)
        for x in opened:
            x["dur"] = round(end - x["start"] + 0.5, 3)
        for x in s["telops"]:
            if x["dur"] == "scene":
                x["dur"] = round(end - x["start"], 3)
        if s.get("card") and "min_dur" not in s:
            s["min_dur"] = 2.5
        scenes.append(s)
    proj.update(media=media, scenes=scenes, script=str(script_path))
    proj = normalize(proj)
    old = pdir / "project.json"
    if old.exists():           # 画面で直した内容を消さないよう、前の版を残す
        (pdir / "backup").mkdir(exist_ok=True)
        old.replace(pdir / "backup" / f"project-{time.strftime('%Y%m%d-%H%M%S')}.json")
    save(pdir, proj)
    return pdir, proj


def import_video(files, pdir, autocut=True, title=None):
    """手持ちの動画・画像を並べたプロジェクトを作る。"""
    pdir = Path(pdir)
    if (pdir / "project.json").exists():
        raise MiseteError(f"すでにプロジェクトがあります: {pdir}")
    pdir.mkdir(parents=True, exist_ok=True)
    media, scenes = {}, []
    for f in files:
        mid, m = ingest(f, pdir)
        media[mid] = m
        scenes.append({"name": Path(f).stem, "clips": clips_for(mid, m, autocut)})
    p = normalize({"title": title or Path(files[0]).stem, "media": media, "scenes": scenes})
    save(pdir, p)
    return pdir, p


def clips_for(mid, m, autocut):
    if m["kind"] == "image":
        return [{"id": uid("c"), "media": mid, "hold": 4}]
    spans = cut_still(0, m["dur"], m["active"]) if autocut and not m.get("audio") else [[0, m["dur"]]]
    return [{"id": uid("c"), "media": mid, "in": a, "out": b, "speed": 1, "hold": 0} for a, b in spans or [[0, m["dur"]]]]
