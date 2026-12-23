"""プロジェクトの読み書きと時間の計算。

動画は「場面」の並び。場面の中の時刻はすべて場面の先頭からの秒数なので、
ある場面を伸ばしても、ほかの場面の声や目印はずれない。
"""
import copy, json, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from . import MiseteError, design
from .media import save_json
from .tts import synth

DEFAULT = {
    "version": 1, "title": "無題", "width": 1920, "height": 1080, "layout": "stage",
    "voice": {"engine": "openjtalk", "speed": 1.0}, "readings": {},
    "character": {"look": "neko", "show": True}, "captions": True, "click_sound": True,
    "bgm": {"file": "builtin", "volume": 0.5}, "theme": {}, "media": {}, "scenes": [],
}
LISTS = ("clips", "voices", "telops", "marks", "zooms", "inserts")
TAIL = 0.45


def uid(p):
    return p + uuid.uuid4().hex[:6]


def normalize(p):
    q = copy.deepcopy(DEFAULT)
    p = dict(p or {})
    if isinstance(p.get("character"), (bool, str)):      # character: false / フォルダ名 とも書ける
        c = p["character"]
        p["character"] = {"show": c} if isinstance(c, bool) else {"look": c}
    for k, v in p.items():
        q[k] = {**q[k], **v} if isinstance(q.get(k), dict) and isinstance(v, dict) else v
    design.resolve(q["theme"])
    if not isinstance(q["scenes"], list):
        raise MiseteError("scenes は一覧で書いてください")
    q["width"], q["height"] = (max(240, min(3840, int(q[k]))) // 2 * 2 for k in ("width", "height"))
    for s in q["scenes"]:
        s.setdefault("id", uid("s"))
        s.setdefault("name", "場面")
        for k in LISTS:
            s.setdefault(k, [])
            for it in s[k]:
                it.setdefault("id", uid(k[0]))
        for c in s["clips"]:
            m = q["media"].get(c.get("media"))
            if c.get("media") and not m:
                raise MiseteError(f"場面「{s['name']}」の素材が見つかりません: {c['media']}")
            c["speed"] = min(16, max(0.1, float(c.get("speed", 1))))
            c["hold"] = max(0, float(c.get("hold", 0)))
            if m and m["kind"] == "video":
                c["in"] = min(max(0, float(c.get("in", 0))), m["dur"] - 1 / 30)
                c["out"] = min(max(c["in"] + 1 / 30, float(c.get("out", m["dur"]))), m["dur"])
        for k in LISTS[1:]:
            for it in s[k]:
                it["start"] = max(0, float(it.get("start", 0)))
                if k != "voices":
                    it["dur"] = max(0.1, float(it.get("dur", 2.5)))
    return q


def clip_len(c):
    return ((c["out"] - c["in"]) / c["speed"] if "in" in c else 0) + c["hold"]


def timing(p, pdir):
    """声を用意し、場面ごとの開始・長さを決める。"""
    t, out = 0.0, []
    with ThreadPoolExecutor(4) as ex:                     # 外部サービスの声は並行して用意する
        list(ex.map(lambda v: synth(v, p, pdir), [v for s in p["scenes"] for v in s["voices"] if v.get("text") or v.get("file")]))
    for s in p["scenes"]:
        voices = {v["id"]: synth(v, p, pdir) for v in s["voices"] if v.get("text") or v.get("file")}
        clips = sum(clip_len(c) for c in s["clips"])
        ends = [v["start"] + voices[v["id"]]["dur"] + TAIL for v in s["voices"] if v["id"] in voices]
        ends += [i["start"] + i["dur"] for i in s["inserts"]]
        d = round(max([clips, float(s.get("min_dur", 0)), 0.5, *ends]) * 30) / 30
        out.append({"id": s["id"], "start": round(t, 4), "dur": round(d, 4), "clips": round(clips, 4), "voices": voices})
        t += d
    return {"scenes": out, "dur": round(t, 4)}


def load(pdir):
    f = Path(pdir) / "project.json"
    if not f.exists():
        raise MiseteError(f"project.json がありません: {pdir}")
    return normalize(json.loads(f.read_text("utf8")))


def save(pdir, p):
    save_json(Path(pdir) / "project.json", p)


def srt(p, tm):
    def f(t):
        ms = round(t * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    n, out = 0, []
    for s, l in zip(p["scenes"], tm["scenes"]):
        for v in sorted(s["voices"], key=lambda v: v["start"]):
            for a, b, x in l["voices"].get(v["id"], {}).get("captions", []):
                n += 1
                o = l["start"] + v["start"]
                out.append(f"{n}\n{f(o + a)} --> {f(o + b)}\n{x}\n")
    return "\n".join(out)
