"""1コマの絵を作る。編集画面のプレビューと書き出しは、どちらもここを通る。"""
import bisect, math, re, threading
from pathlib import Path
import cv2
import numpy as np
import skia
from . import character, design
from .character import fill, line
from .model import clip_len

FONTS = {
    "gothic": ["Noto Sans CJK JP", "Noto Sans JP", "Hiragino Sans", "BIZ UDPGothic", "Yu Gothic UI", "Meiryo", "IPAexGothic"],
    "mincho": ["Noto Serif CJK JP", "Noto Serif JP", "Hiragino Mincho ProN", "BIZ UDPMincho", "Yu Mincho", "IPAexMincho"],
    "maru": ["Zen Maru Gothic", "M PLUS Rounded 1c", "Rounded Mplus 1c", "Hiragino Maru Gothic ProN", "Kosugi Maru", "HGMaruGothicMPRO"],
}
FADE, ZOOM_T = 0.24, 0.65


def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def out_back(x):
    x = min(1.0, max(0.0, x)) - 1
    return 1 + 2.2 * x ** 3 + 1.2 * x ** 2


def col(s, a=1.0):
    s = s.lstrip("#")
    return int(a * 255) << 24 | int(s[:6], 16)


class Clip:
    """順に読むときは速く、飛んだときだけ位置を合わせ直す。"""
    def __init__(self, path):
        self.c, self.pos, self.cur = cv2.VideoCapture(str(path)), -1, None
        self.n = int(self.c.get(cv2.CAP_PROP_FRAME_COUNT))

    def frame(self, t):
        i = max(0, min(self.n - 1, int(t * 30 + 0.01)))
        if i == self.pos:
            return self.cur
        if not self.pos < i <= self.pos + 40:
            self.c.set(cv2.CAP_PROP_POS_FRAMES, i)
        else:
            for _ in range(i - self.pos - 1):
                self.c.grab()
        ok, f = self.c.read()
        if ok:
            self.cur = f
        self.pos = i
        return self.cur


def break_lines(text, font, width, maxlines=2):
    """日本語の切れ目 (読点の後、ひらがなの後) を優先して、行の長さをそろえて折る。"""
    lines = []
    for para in text.split("\n"):
        if font.measureText(para) <= width:
            lines.append(para)
            continue
        n = max(2, math.ceil(font.measureText(para) / width))
        while n < 12:
            rest, got = para, []
            for k in range(n, 1, -1):
                total, best = font.measureText(rest), None
                for i in range(1, len(rest)):
                    a, b = rest[i - 1], rest[i]
                    w = font.measureText(rest[:i])
                    if w > width or b in "、。,.!?\uff01\uff1f)」』ーっゃゅょッャュョ々" or a in "(「『":
                        continue
                    if re.match(r"[A-Za-z0-9._\-]{2}", a + b) or re.match(r"[ァ-ヴー]{2}", a + b) or re.match(r"[一-龥]{2}", a + b):
                        pen = 6
                    elif a in "、。 !?":
                        pen = 0
                    elif re.match(r"[ぁ-ん][^ぁ-ん]", a + b):
                        pen = 0.8
                    else:
                        pen = 4
                    s = pen + abs(w - total / k) / max(total / k, 1) * 7
                    if best is None or s < best[0]:
                        best = (s, i)
                if not best:
                    break
                got.append(rest[:best[1]].strip())
                rest = rest[best[1]:].strip()
            got.append(rest)
            if all(font.measureText(g) <= width for g in got):
                break
            n += 1
        lines += got
    return lines


class Composer:
    def __init__(self, project, timing, pdir, height=None, proxy=False):
        self.p, self.tm, self.dir, self.proxy = project, timing, Path(pdir), proxy
        self.k = (height or project["height"]) / project["height"]
        self.w, self.h = (int(round(project[a] * self.k)) // 2 * 2 for a in ("width", "height"))
        self.u = min(project["width"], project["height"]) / 1080      # 1単位 = 短辺/1080
        self.s = self.k * self.u
        self.W, self.H = project["width"] / self.u, project["height"] / self.u
        self.th = design.resolve(project.get("theme"))
        self.left = self.th["side"] == "left"
        self.R = self.th["radius"]
        self.char = character.make(project["character"], pdir, col(self.th["accent"]))
        self.clips, self.imgs, self.fonts, self.bgs = {}, {}, {}, {}
        self.last_tail = (None, None)
        self.lock = threading.Lock()
        self.starts = [s["start"] for s in timing["scenes"]]

    # ---- 道具 ----
    def font(self, size, bold=True):
        key = (size, bold)
        if key not in self.fonts:
            st = skia.FontStyle.Bold() if bold else skia.FontStyle.Normal()
            ff, tf = self.th["font"], None
            if ff and Path(ff).suffix.lower() in (".ttf", ".otf", ".ttc"):
                tf = skia.Typeface.MakeFromFile(str(self.dir / ff))
            else:
                mgr = skia.FontMgr()
                for f in ([ff] if ff else []) + FONTS[self.th["font_kind"]] + FONTS["gothic"]:
                    tf = mgr.matchFamilyStyle(f, st)
                    if tf:
                        break
                tf = tf or mgr.matchFamilyStyleCharacter("", st, ["ja"], ord("あ"))
            f = skia.Font(tf, size)
            f.setEdging(skia.Font.Edging.kAntiAlias)
            f.setSubpixel(True)
            self.fonts[key] = f
        return self.fonts[key]

    def text(self, c, s, x, y, font, color, align="left", stroke=None):
        w = font.measureText(s)
        x -= {"left": 0, "center": w / 2, "right": w}[align]
        if stroke:
            c.drawString(s, x, y, font, line(*stroke))
        c.drawString(s, x, y, font, fill(color))

    def image(self, path):
        if path not in self.imgs:
            self.imgs[path] = skia.Image.open(str(self.dir / path))
        return self.imgs[path]

    def source(self, mid, t=0):
        m = self.p["media"][mid]
        if m["kind"] == "image":
            if mid not in self.clips:
                im = cv2.imdecode(np.fromfile(self.dir / m["path"], np.uint8), cv2.IMREAD_UNCHANGED)
                if im.ndim == 2:
                    im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
                elif im.shape[2] == 4:
                    a = im[..., 3:].astype(np.uint16)
                    im = ((im[..., :3] * a + 255 * (255 - a)) // 255).astype(np.uint8)
                self.clips[mid] = im
            return self.clips[mid]
        if mid not in self.clips:
            f = self.dir / m["path"]
            px = f.with_suffix(".proxy.avi")
            self.clips[mid] = Clip(px if self.proxy and px.exists() else f)
        return self.clips[mid].frame(t)

    # ---- 位置と時刻 ----
    def locate(self, t):
        i = max(0, bisect.bisect_right(self.starts, t + 1e-6) - 1)
        return i, max(0, t - self.starts[i])

    def clip_at(self, s, t):
        """場面内の時刻 → (クリップ, 素材の時刻)"""
        acc = 0
        for c in s["clips"]:
            d = clip_len(c)
            if t < acc + d - 1e-6 or c is s["clips"][-1]:
                if "in" in c:
                    return c, min(c["in"] + max(0, t - acc) * c["speed"], c["out"] - 1 / 60)
                return c, 0
            acc += d
        return None, 0

    def shown(self, s):
        return self.p["character"].get("show", True) and s.get("character", True)

    def rect(self, s, clip):
        """録画を映す枠 (x, y, w, h)。"""
        lay = s.get("layout") or self.p["layout"]
        m = self.p["media"].get((clip or {}).get("media")) or {"w": 16, "h": 9}
        tall = self.H > self.W
        if lay == "full":
            bx, by, bw, bh = 0, 0, self.W, self.H
        elif tall:
            bx, by, bw, bh = 40, 330, self.W - 80, 620
        else:
            # キャラクターがいなければ、録画を中央に置く
            bx, by, bw, bh = 56, 44, self.W - (420 if self.shown(s) else 112), self.H - 232
            if self.left and self.shown(s):
                bx = self.W - bx - bw
        k = min(bw / m["w"], bh / m["h"])
        w, h = m["w"] * k, m["h"] * k
        return bx + (bw - w) / 2, by + (bh - h) / 2, w, h

    def view(self, s, t):
        """いま映している範囲 (素材に対する割合)。ズームはここで決まる。"""
        full = (0.0, 0.0, 1.0, 1.0)

        def reg(z):
            w = min(1, max(0.2, z["w"], z["h"]))
            return (min(max(0, z["x"] + z["w"] / 2 - w / 2), 1 - w), min(max(0, z["y"] + z["h"] / 2 - w / 2), 1 - w), w, w)

        def mix(a, b, k):
            return tuple(x + (y - x) * k for x, y in zip(a, b))
        v, end = full, None
        for z in sorted(s["zooms"], key=lambda z: z["start"]):
            if z["start"] > t:
                break
            frm = v if end is not None and z["start"] <= end + 0.05 else full
            v = mix(frm, reg(z), ease((t - z["start"]) / ZOOM_T))
            end = z["start"] + z["dur"]
        if end is not None and t > end:
            v = mix(v, full, ease((t - end) / ZOOM_T))
        return v

    # ---- 描画 ----
    def frame(self, t):
        with self.lock:
            t = min(max(0, t), max(0, self.tm["dur"] - 1 / 60))
            i, lt = self.locate(t)
            im = self._scene(i, lt, t)
            if i > 0 and lt < FADE and self.p["scenes"][i].get("transition", "fade") == "fade":
                if self.last_tail[0] != i:
                    d = self.tm["scenes"][i - 1]["dur"] - 1 / 30
                    self.last_tail = (i, self._scene(i - 1, d, self.starts[i - 1] + d))
                a = ease((lt + 1 / 30) / FADE)
                im = cv2.addWeighted(im, a, self.last_tail[1], 1 - a, 0)
            return im

    def _canvas(self, buf):
        info = skia.ImageInfo.Make(self.w, self.h, skia.kBGRA_8888_ColorType, skia.kPremul_AlphaType)
        sf = skia.Surface.MakeRasterDirect(info, buf, self.w * 4)
        c = sf.getCanvas()
        c.scale(self.s, self.s)
        return sf, c

    def _bg(self, key, rect, lay):
        """背景と録画枠の影。動かないので一度だけ描く。角丸のマスクも一緒に作る。"""
        if key not in self.bgs:
            buf = np.zeros((self.h, self.w, 4), np.uint8)
            sf, c = self._canvas(buf)
            c.clear(col(self.th["bg"] if lay != "full" else self.th["ink"]))
            if lay != "full":
                self._pattern(c, self.th["bg"])
            mask = None
            if rect and lay != "full":
                x, y, w, h = rect
                sh = skia.Paint(Color=col(self.th["ink"], 0.30), AntiAlias=True,
                                MaskFilter=skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 16))
                c.drawRoundRect(skia.Rect.MakeXYWH(x, y + 10, w, h), self.R, self.R, sh)
                m = np.zeros_like(buf)
                sm, cm = self._canvas(m)
                cm.drawRoundRect(skia.Rect.MakeXYWH(x, y, w, h), self.R, self.R, fill(0xFFFFFFFF))
                sm.flushAndSubmit()
                mask = m[..., :1].copy()
            sf.flushAndSubmit()
            self.bgs[key] = (buf, mask)
        return self.bgs[key]

    def _pattern(self, c, color):
        L, C, h = design.polar(color)
        if self.th["pattern"] == "gradient":
            a, b = design.lch(L + 0.05, C, h), design.lch(L - 0.07, C, h)
            sh = skia.GradientShader.MakeLinear([(0, 0), (self.W, self.H)], [col(a), col(b)])
            c.drawRect(skia.Rect.MakeWH(self.W, self.H), skia.Paint(Shader=sh, Dither=True))
        elif self.th["pattern"] == "dots":
            p = fill(col(design.lch(L + (0.05 if L < 0.75 else -0.05), C, h)))
            for j in range(int(self.H / 44) + 2):
                for i in range(int(self.W / 44) + 2):
                    c.drawCircle(i * 44 + (j % 2) * 22, j * 44, 7, p)

    def _logo(self, c, s, lay):
        if not self.th["logo"] or not (self.dir / self.th["logo"]).is_file():
            return
        im, tall, shown = self.image(self.th["logo"]), self.H > self.W, self.shown(s)
        if s.get("card"):
            x, y, w, h, ax = (self.W / 2 - 200, 90, 400, 150, .5) if tall or not shown else (self.W - 880 if self.left else 120, 70, 420, 120, 0)
        elif tall:
            x, y, w, h, ax = self.W / 2 - 220, 110, 440, 150, .5
        elif lay == "full":
            x, y, w, h, ax = (40, 32, 220, 90, 0) if self.left else (self.W - 260, 32, 220, 90, 1)
        else:
            w = 260 if shown else 150
            x, y, h, ax = (52 if shown else 30) if self.left else self.W - w - (52 if shown else 30), 48, 130, .5
        k = min(w / im.width(), h / im.height())
        W, H = im.width() * k, im.height() * k
        c.drawImageRect(im, skia.Rect.MakeXYWH(x + (w - W) * ax, y, W, H), skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear))

    def _scene(self, i, t, gt):
        s, tm = self.p["scenes"][i], self.tm["scenes"][i]
        clip, st = self.clip_at(s, t)
        lay = s.get("layout") or self.p["layout"]
        if s.get("card"):
            return self._card(s, tm, t, gt)
        rect = self.rect(s, clip) if clip and clip.get("media") else None
        bg, mask = self._bg((rect, lay), rect, lay)
        buf = bg.copy()
        view = self.view(s, t)
        if rect:
            self._video(buf, bg, mask, clip["media"], st, rect, view)
        sf, c = self._canvas(buf)
        area = rect or self.rect(s, None)
        if rect:
            c.save()
            c.clipRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(*rect), *((self.R, self.R) if lay != "full" else (0, 0))), True)

            def pos(x, y):
                return rect[0] + (x - view[0]) / view[2] * rect[2], rect[1] + (y - view[1]) / view[3] * rect[3]
            pointing = self._marks(sf, c, buf, s, t, pos)
            self._cursor(c, self.p["media"][clip["media"]], st, t, s, pos, 1 / view[2])
            c.restore()
        else:
            pointing = False
        self._inserts(c, s, t, area, lay)
        self._logo(c, s, lay)
        self._telops(c, s, t, area)
        self._talk(c, s, tm, t, gt, lay, pointing)
        sf.flushAndSubmit()
        return buf

    def _video(self, buf, bg, mask, mid, st, rect, v):
        f = self.source(mid, st)
        if f is None:
            return
        x0, y0 = (int(round(rect[a] * self.s)) for a in (0, 1))
        x1, y1 = (int(round((rect[a] + rect[a + 2]) * self.s)) for a in (0, 1))
        w, h = x1 - x0, y1 - y0
        fh, fw = f.shape[:2]
        kx, ky = w / (v[2] * fw), h / (v[3] * fh)
        if v == (0.0, 0.0, 1.0, 1.0):
            r = f if (fw, fh) == (w, h) else cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA if kx < 1 else cv2.INTER_LINEAR)
        else:
            m = np.float32([[kx, 0, -v[0] * fw * kx + (kx - 1) / 2], [0, ky, -v[1] * fh * ky + (ky - 1) / 2]])
            r = cv2.warpAffine(f, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        dst = buf[y0:y1, x0:x1]
        r = r[:dst.shape[0], :dst.shape[1]]
        cv2.cvtColor(r, cv2.COLOR_BGR2BGRA, dst)
        if mask is not None:                       # 四隅だけ背景となじませる
            n = int((self.R + 2) * self.s) + 1
            for ys in (slice(0, n), slice(-n, None)):
                for xs in (slice(0, n), slice(-n, None)):
                    a = mask[y0:y1, x0:x1][ys, xs].astype(np.uint16)
                    dst[ys, xs] = ((dst[ys, xs] * a + bg[y0:y1, x0:x1][ys, xs] * (255 - a)) // 255).astype(np.uint8)

    def _marks(self, sf, c, buf, s, t, pos):
        pointing = False
        ac = self.th["accent"]
        for m in sorted(s["marks"], key=lambda m: m.get("kind") == "box"):
            a = min(ease((t - m["start"]) / 0.25), ease((m["start"] + m["dur"] - t) / 0.2))
            if not m["start"] <= t < m["start"] + m["dur"]:
                continue
            kind, x = m.get("kind", "box"), t - m["start"]
            pad = 0.006 if kind in ("box", "spotlight") else 0
            x0, y0 = pos(m["x"] - pad, m["y"] - pad * 1.6)
            x1, y1 = pos(m["x"] + m["w"] + pad, m["y"] + m["h"] + pad * 1.6)
            r = skia.Rect.MakeLTRB(x0, y0, x1, y1)
            if kind == "blur":                      # ぼかしは出始めも必ず全部隠す
                sf.flushAndSubmit()
                X0, Y0, X1, Y1 = (int(round(v * self.s)) for v in (x0, y0, x1, y1))
                X0, Y0, X1, Y1 = max(0, X0), max(0, Y0), min(self.w, X1), min(self.h, Y1)
                if X1 > X0 and Y1 > Y0:
                    b = buf[Y0:Y1, X0:X1]
                    q = max(10, int(22 * self.s))
                    sm = cv2.resize(b, (max(1, (X1 - X0) // q), max(1, (Y1 - Y0) // q)), interpolation=cv2.INTER_AREA)
                    buf[Y0:Y1, X0:X1] = cv2.resize(sm, (X1 - X0, Y1 - Y0), interpolation=cv2.INTER_NEAREST)
                    sf.notifyContentWillChange(skia.Surface.kRetain_ContentChangeMode)
                continue
            pointing = True
            if kind == "spotlight":
                p = skia.Path()
                p.addRoundRect(r, 14, 14)
                p.addRect(skia.Rect.MakeWH(self.W, self.H))
                p.setFillType(skia.PathFillType.kEvenOdd)
                c.drawPath(p, fill(col(self.th["ink"], 0.62 * a)))
            elif kind == "arrow":
                cx, cy = (x0 + x1) / 2, y0 - 12 - abs(math.sin(x * 3.4)) * 14
                c.save()
                if y0 < 160:
                    cy = y1 + 12 + abs(math.sin(x * 3.4)) * 14
                    c.translate(cx, cy)
                    c.scale(1, -1)
                else:
                    c.translate(cx, cy)
                p = character.path(("M", 0, 0), ("L", -40, -46), ("L", -16, -46), ("L", -16, -110), ("L", 16, -110), ("L", 16, -46), ("L", 40, -46), ("L", 0, 0))
                p.close()
                c.drawPath(p, line(col("#FFFFFF", a), 12))
                c.drawPath(p, fill(col(ac, a)))
                c.restore()
            else:                                   # 囲み: 線を引いていくように出す
                p = skia.Path()
                p.addRoundRect(r, 12, 12)
                for color, w in (("#FFFFFF", 12), (ac, 7)):
                    pt = line(col(color, min(1, a * 2)), w)
                    if x < 0.4:
                        L = skia.PathMeasure(p, False).getLength()
                        pt.setPathEffect(skia.DashPathEffect.Make([max(1, L * ease(x / 0.4)), L * 2], 0))
                    c.drawPath(p, pt)
            if m.get("label"):
                f = self.font(34)
                w = f.measureText(m["label"]) + 36
                lx = max(pos(0, 0)[0] + 8, min(x0, self.W - w - 20))
                ly = y1 + 14 if y0 < 120 else y0 - 72
                c.drawRoundRect(skia.Rect.MakeXYWH(lx, ly, w, 58), 10, 10, fill(col(ac, a)))
                self.text(c, m["label"], lx + 18, ly + 41, f, col(self.th["on_accent"], a))
        return pointing

    def _cursor(self, c, m, st, t, s, pos, zoom):
        cur = m.get("cursor")
        if not cur:
            return
        i = bisect.bisect_right([k[0] for k in cur], st)
        if i == 0:
            return
        a = cur[i - 1]
        x, y = a[1:3]
        if i < len(cur):
            b = cur[i]
            k = ease((st - a[0]) / max(b[0] - a[0], 1e-3))
            x, y = a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k
        z = min(1.7, zoom) * 1.5
        for ct, cx, cy in m.get("clicks", []):
            # 波紋は場面の時刻で進める (画面を止めている間も広がりきる)
            d = self._since(s, ct, t)
            if d is not None and 0 <= d < 0.55:
                X, Y = pos(cx, cy)
                c.drawCircle(X, Y, (12 + 46 * ease(d / 0.55)) * z / 1.5, line(col(self.th["accent"], 1 - d / 0.55), 7))
        X, Y = pos(x, y)
        c.save()
        c.translate(X, Y)
        c.scale(z, z)
        p = character.path(("M", 0, 0), ("L", 0, 24), ("L", 5.6, 18.8), ("L", 9.6, 27.6), ("L", 14, 25.6), ("L", 10, 17), ("L", 17.4, 16.4))
        p.close()
        c.drawPath(p, line(0xFFFFFFFF, 4))
        c.drawPath(p, fill(0xFF111111))
        c.restore()

    def _since(self, s, src, t):
        """素材の時刻 src が画面に出てから何秒たったか。"""
        acc = 0
        for c in s["clips"]:
            if "in" in c and c["in"] <= src < c["out"]:
                return t - (acc + (src - c["in"]) / c["speed"])
            acc += clip_len(c)
        return None

    def _inserts(self, c, s, t, area, lay):
        for n in s["inserts"]:
            x = t - n["start"]
            if not 0 <= x < n["dur"] or n.get("media") not in self.p["media"]:
                continue
            a = min(ease(x / 0.2), ease((n["dur"] - x) / 0.2))
            m = self.p["media"][n["media"]]
            f = self.source(n["media"], n.get("in", 0) + x)
            im = skia.Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2BGRA), skia.kBGRA_8888_ColorType)
            ax, ay, aw, ah = area
            if n.get("mode", "full") == "pip":
                w = aw * n.get("w", 0.42)
                h = w * m["h"] / m["w"]
                px, py = ax + aw * n.get("x", 0.55), ay + ah * n.get("y", 0.08)
                c.drawRoundRect(skia.Rect.MakeXYWH(px - 8, py - 8, w + 16, h + 16), 14, 14, fill(col("#FFFFFF", a)))
            else:
                c.drawRoundRect(skia.Rect.MakeXYWH(*area), self.R, self.R, fill(col(self.th["ink"], a)))
                k = min(aw / m["w"], ah / m["h"]) * (0.96 + 0.04 * ease(x / 0.4))
                w, h = m["w"] * k, m["h"] * k
                px, py = ax + (aw - w) / 2, ay + (ah - h) / 2
            c.save()
            c.clipRRect(skia.RRect.MakeRectXY(skia.Rect.MakeXYWH(px, py, w, h), 10, 10), True)
            c.drawImageRect(im, skia.Rect.MakeXYWH(px, py, w, h), skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear),
                            skia.Paint(AntiAlias=True, Alphaf=a))
            c.restore()

    def _telops(self, c, s, t, area):
        ax, ay, aw, ah = area
        for n in s["telops"]:
            x = t - n["start"]
            if not (0 <= x < n["dur"] and n.get("text")):
                continue
            st = n.get("style", "point")
            size, fg, bg, dx, dy = {
                "title": (46, self.th["paper"], self.th["ink"], 0.0, 0.0),
                "note": (32, self.th["paper"], self.th["ink"], 0.03, 0.95),
            }.get(st, (68, self.th["on_accent"], self.th["accent"], 0.5, 0.90))
            f = self.font(size * float(n.get("size", 1)))
            lines = break_lines(n["text"], f, aw * 0.86)
            w = max(f.measureText(l) for l in lines) + size * 1.1
            lh = f.getSize() * 1.32
            h = lh * len(lines) + size * 0.5
            px, py = n.get("x", dx), n.get("y", dy)
            X = ax + aw * px - w * (0 if px < 0.34 else 1 if px > 0.66 else 0.5)
            Y = ay + ah * py - h * (0 if py < 0.34 else 1 if py > 0.66 else 0.5)
            a = min(1, x / 0.12, (n["dur"] - x) / 0.15)
            c.saveLayerAlpha(None, int(255 * a))
            if st == "title":
                c.translate(-26 * (1 - ease(x / 0.25)), 0)
                p = skia.Path()
                p.addRoundRect(skia.Rect.MakeXYWH(X, Y, w, h), [self.R, self.R, 0, 0, self.R, self.R, 0, 0])
                c.drawPath(p, fill(col(bg)))
            else:
                k = 0.86 + 0.14 * out_back(x / 0.28)
                c.translate(X + w / 2, Y + h / 2)
                c.scale(k, k)
                c.translate(-X - w / 2, -Y - h / 2)
                c.drawRoundRect(skia.Rect.MakeXYWH(X, Y, w, h), self.R * .8, self.R * .8, fill(col(bg, 1 if st == "point" else 0.88)))
            for i, l in enumerate(lines):
                self.text(c, l, X + w / 2, Y + size * 0.25 + lh * i + lh * 0.77, f, col(fg), "center")
            c.restore()

    def _speech(self, s, tm, t):
        """いま話している声 → (口, 表情, 話し中か, 字幕)"""
        mouth, emo, talking, cap = "n", s.get("emotion", "normal"), False, None
        for v in s["voices"]:
            r, x = tm["voices"].get(v["id"]), t - v["start"]
            if not r or not -0.15 <= x < r["dur"] + 0.3:
                continue
            emo = v.get("emotion") or emo
            if v.get("caption", True):
                for a, b, tx in r["captions"]:
                    if a - 0.05 <= x < b + (0.3 if [a, b, tx] == r["captions"][-1] else 0.2):
                        cap = (tx, x - a)
            if 0 <= x < r["dur"]:
                talking = True
                i = bisect.bisect_right([m[0] for m in r["mouth"]], x) - 1
                if i >= 0:
                    mouth = r["mouth"][i][1]
        return mouth, emo if emo in character.EMOTIONS else "normal", talking, cap

    def _tail(self, x, y, w):
        e, d = (x + 2, -1) if self.left else (x + w - 2, 1)
        return character.path(("M", e, y + 34), ("L", e + 36 * d, y + 50), ("L", e, y + 74))

    def _figure(self, c, x, y, k, t, sp, pointing):
        c.save()
        if self.left:                       # 左に置くときは、画面の方を向くように反転する
            c.translate(self.W - x, y)
            c.scale(-k, k)
        else:
            c.translate(x, y)
            c.scale(k, k)
        self.char.draw(c, t, sp[0], sp[1], sp[2], pointing)
        c.restore()

    def _talk(self, c, s, tm, t, gt, lay, pointing):
        sp = self._speech(s, tm, t)
        ch = self.p["character"]
        shown = self.shown(s)
        scale, tall = float(ch.get("scale", 1)), self.H > self.W
        if shown:
            if tall:
                self._figure(c, self.W / 2, self.H + 6, 1.5 * scale, gt, sp, pointing)
            elif lay == "full":
                self._figure(c, self.W - 175, self.H + 6, 0.72 * scale, gt, sp, pointing)
            else:
                self._figure(c, self.W - 184, self.H + 6, 0.98 * scale, gt, sp, pointing)
        if not (sp[3] and self.p["captions"]):
            return
        text, _ = sp[3]
        if lay == "full" and not tall:
            f = self.font(50)
            ls = break_lines(text, f, self.W - (720 if shown else 320))
            for i, l in enumerate(ls):
                self.text(c, l, self.W / 2, self.H - 52 - 68 * (len(ls) - 1 - i), f, col("#FFFFFF"), "center", (col(self.th["ink"]), 14))
            return
        x, y, w, h = (40, 990, self.W - 80, 190) if tall else (364 if self.left and shown else 56, self.H - 160, self.W - (420 if shown else 112), 128)
        size = 46 if tall else 44
        f = self.font(size)
        ls = break_lines(text, f, w - 72)
        if len(ls) > (3 if tall else 2):
            size = 34
            f = self.font(size)
            ls = break_lines(text, f, w - 72)
        p = skia.Path()
        p.addRoundRect(skia.Rect.MakeXYWH(x, y, w, h), min(60, self.R * 1.5), min(60, self.R * 1.5))
        if shown:
            q = character.path(("M", x + w / 2 - 24, y + h - 2), ("L", x + w / 2, y + h + 34), ("L", x + w / 2 + 24, y + h - 2)) if tall else \
                self._tail(x, y, w)
            p = skia.Op(p, q, skia.PathOp.kUnion_PathOp)
        c.drawPath(p, fill(col(self.th["paper"])))
        lh = size * 1.28
        y0 = y + h / 2 - lh * len(ls) / 2
        for i, l in enumerate(ls):
            self.text(c, l, x + w / 2, y0 + lh * i + lh * 0.77, f, col(self.th["ink"]), "center")

    def _card(self, s, tm, t, gt):
        cd, tall = s["card"], self.H > self.W
        buf = np.zeros((self.h, self.w, 4), np.uint8)
        sf, c = self._canvas(buf)
        c.clear(col(self.th["card"]))
        if self.th["pattern"] != "none":
            self._pattern(c, self.th["card"])
        sp = self._speech(s, tm, t)
        shown = self.shown(s)
        if shown:
            x, y, r = (self.W / 2, self.H, 520) if tall else (self.W - 430, self.H, 560)
            c.drawCircle(self.W - x if self.left else x, y, r * (0.9 + 0.1 * out_back(t / 0.5)), fill(col(self.th["shape"])))
            self._figure(c, x, self.H + 6, 1.75, gt, sp, False)
        w = self.W - (160 if tall or not shown else 1160)
        al = "center" if tall or not shown else "left"
        X = self.W / 2 if al == "center" else self.W - 120 - w if self.left else 120
        size = 104
        while True:
            f = self.font(size)
            ls = break_lines(cd.get("title", ""), f, w)
            if len(ls) <= cd.get("title", "").count("\n") + 1 or (size <= 76 and len(ls) <= 3) or size < 50:
                break
            size -= 8
        f2 = self.font(42, False)
        subs = break_lines(cd["subtitle"], f2, w) if cd.get("subtitle") else []
        H = len(ls) * size * 1.25 + (30 + len(subs) * 60 if subs else 0)
        y = (self.H * (0.30 if tall else 0.47)) - H / 2
        for i, l in enumerate(ls):
            k = ease((t - 0.08 * i) / 0.35)
            self.text(c, l, X, y + size * (1.25 * i + 0.98) + 24 * (1 - k), f, col(self.th["on_card"], k), al)
        for i, l in enumerate(subs):
            k = ease((t - 0.25) / 0.35)
            self.text(c, l, X, y + len(ls) * size * 1.25 + 30 + 60 * i + 42, f2, col(self.th["on_card"], 0.82 * k), al)
        if cd.get("credit"):
            for i, l in enumerate(cd["credit"].split("\n")):
                self.text(c, l, X, self.H - 48 - 34 * (len(cd["credit"].split("\n")) - 1 - i), self.font(24, False), col(self.th["on_card"], 0.75), al)
        if sp[3] and self.p["captions"] and s.get("captions", False):
            self.text(c, sp[3][0], self.W / 2, self.H - 60, self.font(44), col("#FFFFFF"), "center", (col(self.th["ink"]), 14))
        self._logo(c, s, None)
        sf.flushAndSubmit()
        return buf
