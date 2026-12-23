"""しゃべるキャラクター。

look: neko / kuma / usagi … 内蔵のキャラクター(ねこ・くま・うさぎ)。すべて図形で描く
look: フォルダ … 自分の立ち絵。同じ大きさの透過PNGを次の名前で置く
    base.png            体と顔 (口なし・目なしでもよい)
    mouth_n.png         閉じた口。mouth_a / i / u / e / o.png があれば母音ごとに切り替え
    eyes_open.png       目 (任意)
    eyes_closed.png     閉じた目 (任意、まばたきに使う)
    base_happy.png など 表情ごとの体 (任意: happy / surprised / think / sorry / explain)
"""
import math
from pathlib import Path
import skia

EMOTIONS = ("normal", "happy", "surprised", "think", "sorry", "explain")
CREAM, INK = 0xFFF8E9D3, 0xFF33211A
PINK, RED, TONGUE = 0xFFF0A08A, 0xFFF0532D, 0xFFE8705F


def fill(c):
    return skia.Paint(Color=c, AntiAlias=True)


def line(c, w):
    return skia.Paint(Color=c, AntiAlias=True, Style=skia.Paint.kStroke_Style, StrokeWidth=w,
                      StrokeCap=skia.Paint.kRound_Cap, StrokeJoin=skia.Paint.kRound_Join)


def path(*ops):
    p = skia.Path()
    for o in ops:
        {"M": p.moveTo, "L": p.lineTo, "Q": p.quadTo, "C": p.cubicTo}[o[0]](*o[1:])
    return p


def oval(c, x, y, rx, ry, paint):
    c.drawOval(skia.Rect.MakeLTRB(x - rx, y - ry, x + rx, y + ry), paint)


def blink(t):
    """0=開 1=閉。間隔を少しずつ変えて機械的に見えないようにする。"""
    n = int(t / 3.1)
    at = n * 3.1 + 0.5 + (math.sin(n * 12.9898) * 0.5 + 0.5) * 2.0
    d = t - at
    return max(0.0, 1 - abs(d - 0.08) / 0.08) if 0 <= d <= 0.16 else 0.0


class Mascot:
    """図形だけで描く内蔵キャラの土台。原点は足もとの中央。高さはおよそ 440。

    種ごとに色(fur/belly/face など)と、耳・鼻・首まわりの飾りだけを差し替える。
    揺れ・口パク・まばたき・表情は共通で、立ち絵(Pictures)と同じ引数で描ける。
    """
    height = 440
    fur = 0xFF9BA6B2       # 体の色
    fur_d = 0xFF6B7682     # 体の影・手足
    belly = CREAM          # お腹と口もと
    face = 0xFFB7C0C8      # 顔の下地
    cheek = 0x88F0A0A8     # ほお (上位8ビットは濃さ)
    nose_c = INK           # 鼻
    ear_in = 0xFFE9B7BE    # 耳の内側
    edge = INK             # まゆ・ひげの色
    paw = PINK             # 手のひら
    whiskers = True

    def __init__(self, accent=RED):
        self.red = accent
        r, g, b = (accent >> 16 & 255, accent >> 8 & 255, accent & 255)
        self.red_d = 0xFF000000 | int(r * .82) << 16 | int(g * .82) << 8 | int(b * .82)

    def draw(self, c, t, mouth, emotion, talking, pointing):
        bob = math.sin(t * 2.1) * 2.5
        tilt = math.sin(t * 1.3) * 1.2 + (math.sin(t * 7.5) * 1.6 if talking else 0)
        if emotion == "think":
            tilt += 6
        if emotion == "sorry":
            tilt -= 5
        c.save()
        c.translate(0, bob * 0.5)
        self._body(c)
        self._arms(c, t, emotion, talking, pointing)
        self._accessory(c)
        c.restore()
        c.save()
        c.translate(0, -170 + bob)
        c.rotate(tilt)
        self._ears(c)
        self._head(c)
        self._face(c, t, mouth, emotion)
        c.restore()

    def _body(self, c):
        c.drawPath(path(("M", -92, 0), ("C", -112, -80, -92, -176, 0, -180), ("C", 92, -176, 112, -80, 92, 0)), fill(self.fur))
        c.drawPath(path(("M", -56, 0), ("C", -68, -62, -52, -132, 0, -134), ("C", 52, -132, 68, -62, 56, 0)), fill(self.belly))
        oval(c, -44, -2, 34, 17, fill(self.fur_d))
        oval(c, 44, -2, 34, 17, fill(self.fur_d))

    def _head(self, c):
        oval(c, 0, -122, 132, 112, fill(self.face))
        for s in (-1, 1):                          # ふっくらした口もと
            oval(c, s * 40, -66, 60, 45, fill(self.belly))
        oval(c, 0, -46, 62, 36, fill(self.belly))

    def _ears(self, c):
        pass

    def _accessory(self, c):                       # 首まわりの飾り。アクセント色を使う
        c.drawPath(path(("M", -76, -172), ("Q", 0, -124, 76, -172), ("L", 68, -146), ("Q", 0, -98, -68, -146)), fill(self.red))
        c.drawPath(path(("M", 26, -128), ("L", 58, -78), ("L", 34, -84), ("L", 20, -66), ("L", 8, -122)), fill(self.red_d))

    def _nose(self, c):
        oval(c, 0, -94, 15, 11, fill(self.nose_c))

    def _arms(self, c, t, emotion, talking, pointing):
        sway = math.sin(t * 5) * 5 if talking else math.sin(t * 2.1) * 2

        def arm(s, ex, ey, hx, hy):
            c.drawPath(path(("M", s * 76, -140), ("Q", ex, ey, hx, hy)), line(self.fur_d, 38))
            oval(c, hx, hy, 23, 22, fill(self.fur_d))
            oval(c, hx, hy + 2, 11, 10, fill(self.paw))
        if pointing or emotion == "explain":      # 画面側 (左) を指す
            arm(-1, -138, -112, -158, -176 + sway)
            arm(1, 104, -92, 62, -76)
        elif emotion == "happy":
            arm(-1, -140, -120, -146, -196 + sway)
            arm(1, 140, -120, 146, -196 - sway)
        elif emotion == "think":
            arm(-1, -104, -92, -44, -88)
            arm(1, 116, -110, 70, -178)
        elif emotion == "surprised":
            arm(-1, -132, -108, -112, -170 + sway)
            arm(1, 132, -108, 112, -170 + sway)
        else:
            arm(-1, -112, -96, -52, -84 + sway)
            arm(1, 112, -96, 52, -84 - sway)

    def _face(self, c, t, mouth, emotion):
        b = blink(t)
        happy = (self.cheek & 0xFFFFFF) | 0xCC000000
        for s in (-1, 1):
            x, y = s * 56, -122
            oval(c, s * 100, -88, 18, 12, fill(self.cheek if emotion != "happy" else happy))
            if emotion == "happy" and b < 0.5 and int(t / 1.7) % 2 == 0:
                c.drawPath(path(("M", x - 17, y + 4), ("Q", x, y - 20, x + 17, y + 4)), line(INK, 7))
            elif b > 0.6:
                c.drawPath(path(("M", x - 16, y + 2), ("Q", x, y + 10, x + 16, y + 2)), line(INK, 7))
            else:
                k = (1.12 if emotion == "surprised" else 1) * (1 - b)
                oval(c, x, y, 16, 21 * k, fill(INK))
                oval(c, x + 5, y - 8 * k, 6, 7 * k, fill(0xFFFFFFFF))
                oval(c, x - 5, y + 8 * k, 3, 3 * k, fill(0xCCFFFFFF))
            br = {"surprised": (-12, 0), "think": (-4, 7 * s), "sorry": (0, -9)}.get(emotion, (0, 0))
            c.drawPath(path(("M", x - s * 15, -156 + br[0] + br[1]), ("Q", x, -165 + br[0], x + s * 15, -156 + br[0] - br[1])),
                       line(self.edge, 6))
        self._nose(c)
        if self.whiskers:
            wc = (self.edge & 0xFFFFFF) | 0x77000000
            for s in (-1, 1):
                for dy in (0, 13):
                    c.drawLine(s * 66, -66 + dy, s * 104, -70 + dy * 1.8, line(wc, 3))
        c.drawPath(path(("M", 0, -80), ("L", 0, -70)), line(INK, 5))
        self._mouth(c, mouth, emotion)

    def _mouth(self, c, m, emotion):
        y = -68
        if m == "n":
            if emotion == "sorry":
                p = path(("M", -18, y + 8), ("Q", 0, y - 4, 18, y + 8))
            else:
                p = path(("M", -26, y - 2), ("Q", -14, y + 13, 0, y), ("Q", 14, y + 13, 26, y - 2))
            c.drawPath(p, line(INK, 6))
            return
        w, h = {"a": (27, 38), "i": (30, 15), "u": (12, 16), "e": (27, 24), "o": (18, 31)}[m]
        p = path(("M", -w, y), ("Q", 0, y - 6, w, y), ("C", w + 2, y + h * 1.25, -w - 2, y + h * 1.25, -w, y)) \
            if m in "aie" else None
        if p is None:
            p = skia.Path()
            p.addOval(skia.Rect.MakeLTRB(-w, y - 2, w, y - 2 + h))
        c.drawPath(p, fill(0xFF6B2219))
        if m in "aeo":
            c.save()
            c.clipPath(p, skia.ClipOp.kIntersect, True)
            oval(c, 0, y + h, w * 0.75, h * 0.42, fill(TONGUE))
            c.restore()
        c.drawPath(p, line(INK, 5))


class Neko(Mascot):
    """ねこ。とがった三角の耳とひげ。"""
    fur, fur_d, belly, face = 0xFF9BA6B2, 0xFF6B7682, 0xFFF4F6F8, 0xFFB7C0C8
    cheek, nose_c, ear_in, edge, paw = 0x88F0A0A8, 0xFFEF9AA6, 0xFFE9B7BE, 0xFF4A5560, PINK
    whiskers = True

    def _ears(self, c):
        for s in (-1, 1):
            c.drawPath(path(("M", s * 44, -210), ("L", s * 100, -252), ("L", s * 108, -184)), fill(self.fur))
            c.drawPath(path(("M", s * 58, -206), ("L", s * 92, -236), ("L", s * 96, -196)), fill(self.ear_in))

    def _nose(self, c):
        c.drawPath(path(("M", -13, -98), ("Q", 0, -100, 13, -98), ("Q", 6, -84, 0, -84), ("Q", -6, -84, -13, -98)), fill(self.nose_c))


class Kuma(Mascot):
    """くま。小さな丸い耳。ひげはなし。"""
    fur, fur_d, belly, face = 0xFFB58A5E, 0xFF8A6238, 0xFFF1E2CB, 0xFFC79A6E
    cheek, nose_c, ear_in, edge, paw = 0x88EC8A70, 0xFF3A2A20, 0xFF8A6238, 0xFF5A3F26, 0xFFD6A878
    whiskers = False

    def _ears(self, c):
        for s in (-1, 1):
            oval(c, s * 92, -204, 32, 32, fill(self.fur))
            oval(c, s * 92, -204, 17, 17, fill(self.ear_in))


class Usagi(Mascot):
    """うさぎ。長い耳と、首もとのリボン。"""
    fur, fur_d, belly, face = 0xFFF2ECE4, 0xFFCDC2B4, 0xFFFFFFFF, 0xFFFAF6F0
    cheek, nose_c, ear_in, edge, paw = 0x88F0A0A8, 0xFFEF9AA6, 0xFFF2C2CB, 0xFF9A8F82, PINK
    whiskers = True

    def _ears(self, c):
        for s in (-1, 1):
            c.save()
            c.translate(s * 44, -196)
            c.rotate(s * 9)
            oval(c, 0, -74, 24, 80, fill(self.fur))
            oval(c, 0, -74, 12, 60, fill(self.ear_in))
            c.restore()

    def _accessory(self, c):                       # 首もとのリボン
        for s in (-1, 1):
            c.drawPath(path(("M", 0, -140), ("L", s * 44, -158), ("L", s * 44, -122), ("L", 0, -140)), fill(self.red))
        oval(c, 0, -140, 12, 12, fill(self.red_d))

    def _nose(self, c):
        c.drawPath(path(("M", -11, -97), ("Q", 0, -99, 11, -97), ("Q", 5, -85, 0, -85), ("Q", -5, -85, -11, -97)), fill(self.nose_c))


class Pictures:
    def __init__(self, folder):
        self.im = {f.stem: skia.Image.open(str(f)) for f in Path(folder).glob("*.png")}
        if "base" not in self.im:
            from . import MiseteError
            raise MiseteError(f"立ち絵フォルダに base.png がありません: {folder}")
        self.height = 440

    def draw(self, c, t, mouth, emotion, talking, pointing):
        base = self.im.get(f"base_{emotion}") or self.im["base"]
        k = self.height / base.height()
        c.save()
        c.translate(0, math.sin(t * 2.1) * 2.5 + (abs(math.sin(t * 7)) * -3 if talking else 0))
        c.scale(k, k)
        c.translate(-base.width() / 2, -base.height())
        so = skia.SamplingOptions(skia.CubicResampler.Mitchell())
        eyes = "eyes_closed" if blink(t) > 0.5 and "eyes_closed" in self.im else "eyes_open"
        ms = f"mouth_{mouth}" if f"mouth_{mouth}" in self.im else "mouth_n" if mouth == "n" else "mouth_a"
        for im in (base, self.im.get(eyes), self.im.get(ms)):
            if im:
                c.drawImage(im, 0, 0, so)
        c.restore()


BUILTIN = {"neko": Neko, "kuma": Kuma, "usagi": Usagi}


def make(cfg, pdir, accent=RED):
    look = cfg.get("look", "neko")
    cls = BUILTIN.get(look)
    return cls(accent) if cls else Pictures(Path(pdir) / look)
