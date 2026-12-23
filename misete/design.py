"""見た目のテンプレート。色・角丸・書体・背景・ロゴ・キャラクターの向きをまとめて扱う。

画像からは、色の面積と鮮やかさを調べて役割 (背景・文字・強調・タイトル面) に割り当て、
文字が読める明暗差になるまで調整する。すべて端末内の計算で、画像は外へ送らない。
"""
import base64, os, re, shutil, sys
from pathlib import Path
import cv2
import numpy as np
import yaml
from . import MiseteError

COLORS = ("bg", "paper", "ink", "accent", "card")
DEFAULT = {"bg": "#C9DED8", "paper": "#FFFFFF", "ink": "#17302C", "accent": "#F0532D", "card": "#17302C",
           "radius": 14, "font_kind": "gothic", "font": "", "pattern": "none", "side": "right", "logo": ""}
CHOICES = {"font_kind": ("gothic", "mincho", "maru"), "pattern": ("none", "gradient", "dots"), "side": ("right", "left")}
BUILTIN = {
    "海辺": {},
    "白と紺": {"bg": "#E7ECF2", "ink": "#14233B", "accent": "#C8371B", "card": "#14233B", "radius": 6},
    "夜": {"bg": "#26313D", "ink": "#18222C", "accent": "#FFC247", "card": "#121A22", "pattern": "gradient"},
    "ひなた": {"bg": "#FFD66B", "ink": "#3B2413", "accent": "#C93A2B", "card": "#3B2413", "radius": 26, "font_kind": "maru", "pattern": "dots"},
    "落ち着き": {"bg": "#D9D5CB", "ink": "#2B2A27", "accent": "#7A4B2A", "card": "#38423A", "radius": 4, "font_kind": "mincho"},
}


# ---- 色の計算 (OKLab: 見た目の明るさと鮮やかさをそろえて扱える) ----
def to_lab(rgb):
    c = np.asarray(rgb, float) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = c @ np.array([[0.4122214708, 0.2119034982, 0.0883024619], [0.5363325363, 0.6806995451, 0.2817188376], [0.0514459929, 0.1073969566, 0.6299787005]])
    return np.cbrt(m) @ np.array([[0.2104542553, 1.9779984951, 0.0259040371], [0.7936177850, -2.4285922050, 0.7827717662], [-0.0040720468, 0.4505937099, -0.8086757660]])


def _rgb(lab):
    m = (np.asarray(lab, float) @ np.array([[1, 1, 1], [0.3963377774, -0.1055613458, -0.0894841775], [0.2158037573, -0.0638541728, -1.2914855480]])) ** 3
    c = m @ np.array([[4.0767416621, -1.2684380046, -0.0041960863], [-3.3077115913, 2.6097574011, -0.7034186147], [0.2309699292, -0.3413193965, 1.7076147010]])
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.maximum(c, 0) ** (1 / 2.4) - 0.055)


def lch(L, C, h):
    """明るさ・鮮やかさ・色相 → #RRGGBB。画面に出せない鮮やかさは、色相を保ったまま下げる。"""
    L = min(1, max(0, L))
    for _ in range(60):
        c = _rgb([L, C * np.cos(h), C * np.sin(h)])
        if (c >= -0.002).all() and (c <= 1.002).all():
            break
        C *= 0.94
    return "#" + "".join(f"{int(round(min(1, max(0, v)) * 255)):02X}" for v in c)


def parse(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def polar(h):
    L, a, b = to_lab(parse(h))
    return float(L), float(np.hypot(a, b)), float(np.arctan2(b, a))


def contrast(a, b):
    """WCAG の明暗差 (1〜21)。"""
    def lum(h):
        c = np.array(parse(h)) / 255
        return float(np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4) @ [0.2126, 0.7152, 0.0722])
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def separate(fg, bg, ratio):
    """fg の色味を保ったまま、bg との明暗差が ratio になるまで明るさを動かす。"""
    if contrast(fg, bg) >= ratio:
        return fg
    L, C, h = polar(fg)
    best = fg
    for way in ((-1, 1) if contrast("#000000", bg) >= contrast("#FFFFFF", bg) else (1, -1)):
        for i in range(1, 101):
            c = lch(L + way * i * 0.01, C, h)
            if contrast(c, bg) > contrast(best, bg):
                best = c
            if contrast(c, bg) >= ratio:
                return c
    return best


def on(color, ink="#17302C"):
    """その色の上に置く、大きく太い文字の色。白が読めるなら白にする。"""
    return max(("#FFFFFF", ink, "#111111"), key=lambda c: (contrast(c, color) >= 3, c == "#FFFFFF", contrast(c, color)))


def resolve(theme):
    """足りない項目を補い、書き間違いを利用者に伝わる形で止める。"""
    t = {**DEFAULT, **{k: v for k, v in (theme or {}).items() if v not in (None, "")}}
    if theme and "ink" in theme and not theme.get("card"):
        t["card"] = t["ink"]
    for k in COLORS:
        v = str(t[k])
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
            raise MiseteError(f"見た目の {k} は #C9DED8 の形で書いてください(書かれた内容: {v})")
        t[k] = v.upper()
    for k, allowed in CHOICES.items():
        if t[k] not in allowed:
            raise MiseteError(f"見た目の {k} は {' / '.join(allowed)} から選んでください")
    t["radius"] = min(48.0, max(0.0, float(t["radius"])))
    t["on_accent"] = on(t["accent"], t["ink"])
    t["on_card"] = on(t["card"], t["ink"])
    # キャラクターの後ろの円。タイトル面に溶け込むなら紙の色を使う
    t["shape"] = t["bg"] if contrast(t["bg"], t["card"]) >= 1.6 else t["paper"] if contrast(t["paper"], t["card"]) >= 1.6 else t["accent"]
    return t


def problems(theme):
    """読みにくい組み合わせ。"""
    t = resolve(theme)
    out = []
    if contrast(t["ink"], t["paper"]) < 4.5:
        out.append("字幕の文字と背景の明暗差が足りません")
    if contrast(t["accent"], t["paper"]) < 2.5 and contrast(t["accent"], t["ink"]) < 2.5:
        out.append("強調の色が目立ちません")
    if contrast(t["on_accent"], t["accent"]) < 3:
        out.append("強調テロップの文字が読みにくくなります")
    return out


def fix(theme):
    """読みやすさの基準を満たすように、色味を保って明るさだけ直す。"""
    t = resolve(theme)
    ink = separate(t["ink"], t["paper"], 7)
    accent = t["accent"]
    if max(contrast("#FFFFFF", accent), contrast(ink, accent)) < 3.5:
        accent = separate(accent, "#FFFFFF", 3.5)
    if contrast(accent, t["paper"]) < 2.5 and contrast(accent, ink) < 2.5:
        accent = separate(accent, t["paper"], 3)
    return {**(theme or {}), "ink": ink, "accent": accent}


# ---- 画像の解析 ----
def read_image(path):
    im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    if im is None:
        raise MiseteError(f"画像として読み込めません: {Path(path).name}")
    if im.dtype != np.uint8:
        im = (im / 257).astype(np.uint8)
    if im.ndim == 2:
        im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    return im


def analyse(im):
    """[(面積の割合, L, C, h)] の主な色と、鮮やかな色の候補。"""
    k = min(1, 220 / max(im.shape[:2]))
    im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    px = im.reshape(-1, im.shape[2])
    if px.shape[1] == 4:                            # 透明な部分は数えない (ロゴなど)
        px = px[px[:, 3] > 128]
        if len(px) < 20:
            raise MiseteError("画像がほとんど透明です")
    lab = to_lab(px[:, 2::-1]).astype(np.float32)
    n = min(8, len(np.unique(px[:, :3], axis=0)))
    cv2.setRNGSeed(1)
    _, label, ctr = cv2.kmeans(lab, n, None, (3, 40, 1e-4), 4, cv2.KMEANS_PP_CENTERS)
    share = np.bincount(label.ravel(), minlength=n) / len(lab)
    groups = []
    for i in np.argsort(-share):                    # よく似た色はまとめる
        for g in groups:
            if np.linalg.norm(g[1] - ctr[i]) < 0.06:
                g[1] = (g[1] * g[0] + ctr[i] * share[i]) / (g[0] + share[i])
                g[0] += share[i]
                break
        else:
            groups.append([float(share[i]), ctr[i].copy()])
    main = [(s, float(c[0]), float(np.hypot(c[1], c[2])), float(np.arctan2(c[2], c[1]))) for s, c in sorted(groups, key=lambda g: -g[0])]
    # 小さくても鮮やかな色 (ボタンやロゴ) を色相ごとに拾う
    C, h = np.hypot(lab[:, 1], lab[:, 2]), np.arctan2(lab[:, 2], lab[:, 1])
    ok = (C > 0.07) & (lab[:, 0] > 0.25) & (lab[:, 0] < 0.95)
    hist = np.bincount(((h[ok] + np.pi) / (2 * np.pi) * 36).astype(int) % 36, weights=C[ok], minlength=36)
    hist = np.convolve(np.r_[hist[-1], hist, hist[0]], [0.5, 1, 0.5], "valid")
    vivid = []
    for i in np.argsort(-hist):
        if hist[i] < 0.0006 * len(lab) or len(vivid) == 4:
            break
        mid = (i + 0.5) / 36 * 2 * np.pi - np.pi
        if any(abs(_gap(mid, v[3])) < 0.6 for v in vivid):
            continue
        near = ok & (np.abs(_gap(h, mid)) < 0.35)
        top = near & (C >= np.percentile(C[near], 60))
        a = lab[top].mean(0)
        vivid.append((float(near.mean()), float(a[0]), float(np.hypot(a[1], a[2])), float(np.arctan2(a[2], a[1]))))
    return main, vivid


def _gap(a, b):
    return (a - b + np.pi) % (2 * np.pi) - np.pi


def from_image(path):
    """画像から、見た目の候補を4つ作る。"""
    main, vivid = analyse(read_image(path))
    base = main[0]
    colored = [m for m in main if m[2] > 0.025] or main
    tone = max(colored, key=lambda m: m[0] * (0.3 + min(m[2], 0.15) * 5))     # 全体の色味
    if base[2] <= 0.025 and tone[0] < 0.12 and tone is not base:
        tone = base                                                         # 白黒が基調の画像に、小さな色を広げない
    th, tc = tone[3], tone[2]
    light = sum(s * L for s, L, _, _ in main)
    lively = sum(s * C for s, _, C, _ in main)

    def pick_accent(bg):
        """背景の色味から離れた、いちばん鮮やかな色。なければ反対側の色を作る。"""
        bL, bC, bh = polar(bg)
        best = None
        for s, L, C, h in vivid:
            away = abs(_gap(h, bh)) if bC > 0.03 else 1.2
            score = min(C, 0.2) * (0.25 + min(1.2, away)) * (0.6 + min(s, 0.1) * 4)
            if best is None or score > best[0]:
                best = (score, L, C, h, away)
        if best and (best[4] > 0.45 or bC < 0.05):
            top = 0.86 if 1.1 < best[3] < 2.0 else 0.72             # 黄色は暗くすると濁る
            return lch(min(top, max(0.5, best[1])), max(0.13, best[2]), best[3])
        return lch(0.6, 0.17, (bh + np.pi) if bC > 0.03 or tc > 0.03 else 0.6)
    soft = {"radius": 24 if light > 0.72 and lively > 0.05 else 6 if light < 0.45 or lively < 0.02 else 14}
    ink = lch(0.27, min(0.05, tc * 0.5), th)
    strong = max(colored, key=lambda m: m[2] * min(1, m[0] * 6 + 0.2))
    sets = [
        ("明るい", {"bg": lch(0.90, min(0.045, max(tc * 0.4, 0.012 if tc > 0.012 else 0)), th), "card": lch(0.32, min(0.07, tc * 0.7), th), "pattern": "none"}),
        ("画像の色のまま", {"bg": lch(min(0.94, max(0.28, base[1])), base[2], base[3]), "card": lch(min(0.42, max(0.22, min(main, key=lambda m: m[1])[1])), min(0.09, tc), th), "pattern": "none"}),
        ("濃い", {"bg": lch(0.36, min(0.075, tc * 0.8), th), "card": lch(0.23, min(0.05, tc * 0.6), th), "pattern": "gradient"}),
        ("鮮やか", {"bg": lch(0.82, min(0.13, max(0.07, strong[2])) if strong[2] > 0.025 else 0, strong[3]), "card": lch(0.36, min(0.12, strong[2]), strong[3]), "pattern": "dots"}),
    ]
    cands = []
    for name, t in sets:
        t = {"paper": "#FFFFFF", "ink": ink, "accent": pick_accent(t["bg"]), **soft, **t}
        cands.append({"name": name, "theme": fix(t)})
    return {"colors": [{"hex": lch(L, C, h), "share": round(float(s), 3)} for s, L, C, h in main[:6]]
            + [{"hex": lch(L, C, h), "share": round(float(s), 3)} for s, L, C, h in vivid[:2]], "candidates": cands}


# ---- 保存と読み込み ----
def config_dir():
    if os.environ.get("MISETE_HOME"):
        return Path(os.environ["MISETE_HOME"])
    root = Path(os.environ.get("APPDATA") or Path.home()) if sys.platform == "win32" else Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "misete"


def _clean(theme):
    resolve(theme)
    return {k: theme[k] for k in DEFAULT if theme.get(k) not in (None, "")}


def slug(name):
    n = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", str(name)).strip(" .")[:60]
    if not n:
        raise MiseteError("テンプレートに名前を付けてください")
    return n


def save_template(name, theme, base=None, folder=None):
    """1つのテンプレートは1つのフォルダ。ロゴも一緒に入れるので、そのまま渡して使える。"""
    name = slug(name)
    if name in BUILTIN:
        raise MiseteError("内蔵のテンプレートと同じ名前は使えません")
    d = Path(folder) if folder else config_dir() / "templates" / name
    t = _clean(theme)
    d.mkdir(parents=True, exist_ok=True)
    if t.get("logo"):
        src = Path(base or ".") / t["logo"]
        if not src.is_file():
            raise MiseteError(f"ロゴが見つかりません: {t['logo']}")
        dst = d / ("logo" + src.suffix.lower())
        if src.resolve() != dst.resolve():
            shutil.copyfile(src, dst)
        t["logo"] = dst.name
    (d / "template.yaml").write_text(yaml.safe_dump({"name": name, "theme": t}, allow_unicode=True, sort_keys=False), "utf8")
    return d


def load_template(ref, base=None):
    """名前、フォルダ、template.yaml のどれでも読める。戻り値のロゴは絶対パス。"""
    ref = str(ref)
    if ref in BUILTIN:
        return ref, dict(BUILTIN[ref])
    for f in (Path(base or ".") / ref, config_dir() / "templates" / ref):
        f = f / "template.yaml" if f.is_dir() else f
        if f.is_file() and f.suffix in (".yaml", ".yml"):
            try:
                d = yaml.safe_load(f.read_text("utf8"))
                t = _clean(d["theme"] or {})
            except (yaml.YAMLError, KeyError, TypeError):
                raise MiseteError(f"テンプレートを読めません: {f}")
            if t.get("logo"):
                p = (f.parent / t["logo"]).resolve()
                if f.parent.resolve() not in p.parents:      # もらったテンプレートに、別の場所のファイルを読ませない
                    raise MiseteError("テンプレートのロゴは、同じフォルダに置いてください")
                t["logo"] = str(p)
            return str(d.get("name") or f.parent.name), t
    raise MiseteError(f"テンプレートがありません: {ref}(あるもの: {'、'.join(x['name'] for x in templates())})")


def templates():
    out = [{"name": n, "theme": dict(t), "builtin": True} for n, t in BUILTIN.items()]
    for f in sorted((config_dir() / "templates").glob("*/template.yaml")):
        try:
            out.append({"name": f.parent.name, "theme": load_template(f.parent.name)[1], "builtin": False})
        except MiseteError:
            continue
    return out


def delete_template(name):
    d = config_dir() / "templates" / slug(name)
    if (d / "template.yaml").is_file():
        shutil.rmtree(d)


def adopt(theme, pdir):
    """ロゴをプロジェクトの中へ写し、フォルダごと動かしても使えるようにする。"""
    t = _clean(theme)
    logo = t.get("logo")
    if logo and Path(logo).is_absolute():
        (Path(pdir) / "media").mkdir(parents=True, exist_ok=True)
        dst = Path(pdir) / "media" / ("logo" + Path(logo).suffix.lower())
        shutil.copyfile(logo, dst)
        t["logo"] = f"media/{dst.name}"
    return t


def preview(theme, pdir=None, project=None, t=None, height=270):
    """見た目を確かめる画像。タイトル、操作の場面、強調の3つを並べる。"""
    from .compose import Composer
    from .model import normalize
    m = {"id": "x", "file": "", "dur": 9, "mouth": [[0, "a"]], "captions": [[0, 9, "操作の説明が、ここに出ます"]]}
    scenes = [{"id": "a", "name": "", "card": {"title": "動画のタイトル", "subtitle": "サブタイトル"}, "emotion": "happy", "transition": "cut"},
              {"id": "b", "name": "", "transition": "cut", "clips": [{"media": "s", "hold": 9}], "voices": [{"id": "v", "start": 0, "text": "x"}],
               "telops": [{"style": "title", "start": 0, "dur": 9, "text": "1. 見出し"}, {"style": "point", "start": 0, "dur": 9, "text": "強調テロップ"}],
               "marks": [{"kind": "box", "start": 0, "dur": 9, "x": .07, "y": .3, "w": .3, "h": .13, "label": "ここを押す"}]}]
    p = normalize({"width": 1920, "height": 1080, "theme": theme, "character": (project or {}).get("character") or {}, "scenes": scenes,
                   "media": {"s": {"kind": "image", "path": "", "w": 1280, "h": 720}}})
    tm = {"scenes": [{"id": "a", "start": 0, "dur": 9, "voices": {}}, {"id": "b", "start": 9, "dur": 9, "voices": {"v": m}}], "dur": 18}
    cp = Composer(p, tm, pdir or ".", height)
    s = np.full((720, 1280, 3), 250, np.uint8)                              # 仮の画面
    cv2.rectangle(s, (0, 0), (1280, 76), (255, 255, 255), -1)
    for x, y, w, h, g in ((90, 130, 380, 24, 200), (90, 216, 380, 90, 90), (90, 340, 380, 24, 220), (90, 385, 260, 24, 220),
                          (540, 130, 650, 90, 232), (540, 240, 650, 90, 232), (540, 350, 650, 90, 232)):
        cv2.rectangle(s, (x, y), (x + w, y + h), (g, g, g), -1)
    cp.clips["s"] = s
    im = np.hstack([cp.frame(2)[..., :3], cp.frame(12)[..., :3]])
    return cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, 86])[1].tobytes()


def sheet(cands, out):
    """候補を縦に並べた画像。AI や人が見比べるためのもの。"""
    rows = [cv2.imdecode(np.frombuffer(preview(c["theme"]), np.uint8), 1) for c in cands]
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_bytes(cv2.imencode(".jpg", np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes())
    return str(out)


def data_url(jpg):
    return "data:image/jpeg;base64," + base64.b64encode(jpg).decode()
