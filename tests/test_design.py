"""画像からの配色とテンプレートの確認。 python tests/test_design.py"""
import os, tempfile
from pathlib import Path
td = Path(tempfile.mkdtemp()); os.environ["MISETE_HOME"] = str(td / "home")
import cv2, numpy as np
from misete import MiseteError, build, design, model


def refuse(f, word):
    try: f()
    except MiseteError as e: assert word in str(e), e
    else: raise AssertionError(word)


assert abs(design.contrast("#000000", "#FFFFFF") - 21) < .01
for h in ("#F0532D", "#C9DED8", "#17302C", "#FFFFFF", "#0000FF"): assert design.lch(*design.polar(h)) == h, h
# どんな色の画像でも、読める組み合わせになる
r = np.random.default_rng(0); im = td / "a.png"
for i in range(40):
    k = r.integers(1, 6); x = r.integers(0, 256, (k, 3)).astype(np.uint8)[r.integers(0, k, (60, 90))]
    cv2.imwrite(str(im), x)
    c = design.from_image(im)["candidates"]; assert len(c) == 4
    for t in c:
        assert not design.problems(t["theme"]), (i, t); q = design.resolve(t["theme"])
        assert design.contrast(q["ink"], q["paper"]) >= 6.9 and design.contrast(q["on_card"], q["card"]) >= 4.5 and design.contrast(q["shape"], q["card"]) >= 1.3, (i, t)
print("40種類の画像で読みやすさの基準を満たす OK")
# 小さくても鮮やかな色を強調に使う
x = np.full((300, 400, 3), (60, 95, 60), np.uint8); x[100:140, 100:150] = (40, 50, 215); cv2.imwrite(str(im), x)
a = design.from_image(im)["candidates"][0]["theme"]["accent"]; L, C, h = design.polar(a); assert abs(h - design.polar("#D73228")[2]) < .25, a
# 透明なロゴは、透明な部分を数えない / 白黒・1色も止まらない
l = np.zeros((200, 200, 4), np.uint8); l[50:150, 50:150] = (190, 90, 20, 255); cv2.imwrite(str(im), l); assert design.from_image(im)["colors"][0]["share"] > .9
for v in (0, 128, 255): cv2.imwrite(str(im), np.full((50, 50), v, np.uint8)); design.from_image(im)
cv2.imwrite(str(im), np.full((50, 50, 3), 40000, np.uint16)); design.from_image(im)
(td / "x.png").write_text("no"); refuse(lambda: design.from_image(td / "x.png"), "読み込めません"); print("いろいろな画像 OK")
# 書き間違い
refuse(lambda: design.resolve({"bg": "red"}), "#C9DED8"); refuse(lambda: design.resolve({"pattern": "zebra"}), "none"); refuse(lambda: design.load_template("ない"), "ありません")
bad = {"ink": "#CCCCCC", "accent": "#FFFFFE"}; assert design.problems(bad); assert not design.problems(design.fix(bad))
# 保存 → 台本から使う。ロゴはプロジェクトの中へ入る
cv2.imwrite(str(td / "logo.png"), l); t = {"bg": "#112233", "accent": "#FFCC00", "logo": "logo.png", "side": "left"}
design.save_template("自社", t, td); assert "自社" in [x["name"] for x in design.templates()]; refuse(lambda: design.save_template("夜", t, td), "同じ名前"); refuse(lambda: design.slug("///"[:0]), "名前")
(td / "s.yaml").write_text("template: 自社\ntheme: { bg: '#445566' }\nvoice: { engine: none }\nscenes: [{ name: a, card: 題, say: あ }]\n", "utf8")
d, p = build.build(td / "s.yaml", log=lambda *a: 0); assert p["theme"]["bg"] == "#445566" and p["theme"]["accent"] == "#FFCC00" and (d / p["theme"]["logo"]).is_file() and not Path(p["theme"]["logo"]).is_absolute()
d, p = build.build(td / "s.yaml", log=lambda *a: 0, template="夜"); assert p["template"] == "夜" and p["theme"]["accent"] == "#FFC247"
# フォルダに置いたテンプレートは、外のファイルを読まない
o = td / "other"; design.save_template("x", {**t}, td, folder=o); (o / "template.yaml").write_text("name: x\ntheme: { logo: ../logo.png }\n"); refuse(lambda: design.load_template("other", td), "同じフォルダ")
design.delete_template("自社"); assert "自社" not in [x["name"] for x in design.templates()]; print("保存・台本・ロゴ OK")
for side in ("left", "right"):
    for pt in ("none", "gradient", "dots"): design.preview({"side": side, "pattern": pt, "radius": 48}, height=180)
print("すべて OK")
