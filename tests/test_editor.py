"""ホーム画面と編集画面を実際のブラウザで操作して確かめる。 python tests/test_editor.py <プロジェクト> [画像の保存先]"""
import json, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from playwright.sync_api import sync_playwright
src = Path(sys.argv[1]); shot = Path(sys.argv[2]) if len(sys.argv) > 2 else None
d = Path(tempfile.mkdtemp()) / "p"; shutil.copytree(src, d)
import hashlib, os
os.environ.update(MISETE_HOME=str(d.parent / "home"), MISETE_PROJECTS=str(d.parent / "made")); URL = "http://127.0.0.1:8799"
sv = subprocess.Popen([sys.executable, "-m", "misete", "edit", str(d), "--port", "8799", "--no-open"])
time.sleep(3)
disk = lambda: json.loads((d / "project.json").read_text("utf8"))
try:
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
        pg = b.new_page(viewport={"width": 1440, "height": 900}); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(URL + "/edit?p=" + hashlib.sha1(str(d.resolve()).encode()).hexdigest()[:12]); pg.wait_for_function("geo!==undefined&&cv.width>400")
        n0 = disk()
        idle = lambda: (pg.wait_for_timeout(350), pg.wait_for_function("!dirty&&!saving&&!busy"))
        # 声の編集 → 作り直して長さが変わる
        pg.evaluate("seek(T.scenes[2].start+1.2)"); idle()
        v = n0["scenes"][2]["voices"][0]
        pg.locator(".it", has_text="あとは").click(); pg.locator("textarea").fill("ボタンを押します。"); idle()
        assert disk()["scenes"][2]["voices"][0]["text"] == "ボタンを押します。"; print("声の編集 OK")
        if shot: pg.screenshot(path=str(shot))
        pg.click("h1"); pg.click("#undo"); idle(); assert disk()["scenes"][2]["voices"][0]["text"] == v["text"]; print("元に戻す OK")
        # 囲みをドラッグで追加: 画面で囲んだ場所と保存値が合う
        pg.evaluate("seek(T.scenes[2].start+T.scenes[2].dur-0.6)"); idle()
        g, R, cw = pg.evaluate("[geo,cv.getBoundingClientRect().toJSON(),canvas[0]]"); k = R["width"] / cw; r = g["rect"]
        P = lambda x, y: (R["x"] + (r[0] + x * r[2]) * k, R["y"] + (r[1] + y * r[3]) * k)
        pg.click("[data-add=box]"); pg.mouse.move(*P(.3, .2)); pg.mouse.down(); pg.mouse.move(*P(.6, .5), steps=4); pg.mouse.up(); idle()
        m = disk()["scenes"][2]["marks"][-1]; assert abs(m["x"] - .3) < .01 and abs(m["w"] - .3) < .01 and abs(m["h"] - .3) < .01, m; print("囲みの追加 OK")
        # 分割・削除
        pg.evaluate("seek(T.scenes[2].start+3.2)"); idle(); c0 = len(disk()["scenes"][2]["clips"]); d0 = pg.evaluate("T.dur")
        pg.click("#split"); idle(); assert len(disk()["scenes"][2]["clips"]) == c0 + 1; assert abs(pg.evaluate("T.dur") - d0) < .07
        pg.click("#del"); idle(); assert len(disk()["scenes"][2]["clips"]) == c0; print("分割・削除 OK")
        # 項目のドラッグ移動
        bx = pg.locator(".it", has_text="待ち時間は").bounding_box(); s0 = disk()["scenes"][2]["telops"][0]["start"]
        pg.mouse.move(bx["x"] + 20, bx["y"] + 10); pg.mouse.down(); pg.mouse.move(bx["x"] - 10, bx["y"] + 10, steps=4); pg.mouse.up(); idle()
        assert disk()["scenes"][2]["telops"][0]["start"] < s0; print("ドラッグ移動 OK")
        # 差し込み・タイトル場面・画面の形
        png = d / "x.png"; pg.locator("#cv").screenshot(path=str(png))
        with pg.expect_file_chooser() as fc: pg.click("[data-add=insert]")
        fc.value.set_files(str(png)); pg.wait_for_function("P.scenes.some(s=>s.inserts.length)"); idle(); print("差し込み OK")
        n = len(disk()["scenes"]); pg.click("[data-add=card]"); idle(); assert len(disk()["scenes"]) == n + 1; print("タイトル場面 OK")
        # 再生
        pg.evaluate("sel=null;seek(8);inspect();window.N=0;const o=show;show=f=>{N++;o(f)}"); pg.click("#play"); pg.wait_for_function("playing"); pg.wait_for_timeout(3000)
        fps, t = pg.evaluate("[N/3,t]"); pg.click("#play"); assert t > 10; print(f"再生 OK 毎秒{fps:.0f}コマ")
        # 画面録画 → 場面になる
        n = len(disk()["scenes"]); pg.click("#rec"); pg.wait_for_timeout(2500)
        if pg.inner_text("#rec") == "録画を終える":
            pg.click("#rec"); pg.wait_for_function(f"P.scenes.length>{n}", timeout=30000); idle(); print("画面録画 OK")
        else: print("画面録画: この環境では確認できず", pg.inner_text("#msg"))
        # 書き出し
        pg.click("#out"); pg.locator("dialog select").nth(1).select_option("draft"); pg.locator("dialog .pri").click(); pg.wait_for_selector("text=動画を保存", timeout=180000); print("書き出し OK")
        pg.click("text=閉じる")
        # 画像から見た目を作り、保存して使う
        import cv2, numpy as np
        x = np.full((300, 450, 3), (120, 70, 30), np.uint8); x[200:260, 300:400] = (40, 190, 250); cv2.imwrite(str(d.parent / "mood.png"), x)
        pg.click("#look"); pg.wait_for_selector("#dd .cards .card img"); 
        with pg.expect_file_chooser() as fc: pg.click("#dd .dz")
        fc.value.set_files(str(d.parent / "mood.png")); pg.wait_for_selector("text=画像から作った候補"); pg.locator("#dd .card", has_text="濃い").click(); pg.wait_for_timeout(500)
        pg.locator('#dd select[data-k=side]').select_option("left"); pg.fill("#dd .name", "自社の色"); pg.click("text=テンプレートとして保存"); pg.wait_for_selector("#dd .card.on:has-text('自社の色')"); pg.wait_for_timeout(500)
        if shot: pg.screenshot(path=str(shot) + ".look.png")
        pg.locator('#dd input[data-k=ink]').evaluate("e=>{e.value='#dddddd';e.oninput()}"); pg.wait_for_selector("text=明暗差が足りません"); pg.click("text=読みやすく直す"); pg.wait_for_function("!document.querySelector('#dd .warn').textContent"); print("読みやすさの検査と修正 OK")
        pg.locator("#dd .card", has_text="自社の色").click(); pg.click("text=この見た目を使う"); pg.wait_for_selector("#dd", state="detached"); idle()
        p1 = disk(); assert p1["template"] == "自社の色" and p1["theme"]["side"] == "left"; print("画像 → 見た目 → 保存 → 適用 OK")
        pg.evaluate("seek(T.scenes[3].start+1.5)"); idle()
        if shot: pg.screenshot(path=str(shot) + ".edit.png")
        # ホーム: 一覧・テンプレートを使って新規作成・台本から作成
        pg.goto(URL + "/"); pg.wait_for_selector(".p img"); pg.locator("#new select.t").select_option("自社の色"); pg.fill("#new [name=title]", "二本目/試し")
        if shot: pg.screenshot(path=str(shot) + ".home.png")
        pg.click("#new button"); pg.wait_for_url("**/edit?p=*"); q = json.loads((d.parent / "made" / "二本目_試し" / "project.json").read_text("utf8")); assert q["theme"]["accent"] == p1["theme"]["accent"]
        pg.wait_for_selector("text=まだ場面がありません"); pg.goto(URL + "/"); pg.wait_for_function("document.querySelectorAll('.p').length===2"); print("ホームから新規作成 OK")
        (d.parent / "s.yaml").write_text("title: 台本から\nvoice: { engine: none }\nscenes: [{ name: a, card: 題, say: こんにちは。 }]\n", "utf8")
        pg.fill("#build [name=script]", str(d.parent / "s.yaml")); pg.click("#build button"); pg.wait_for_url("**/edit?p=*", timeout=60000); pg.wait_for_function("P&&P.title==='台本から'"); print("ホームから台本 OK")
        assert not errs, errs
        b.close()
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", 8799); c.request("POST", "/api/new", "{}", {"Origin": "http://evil.example"}); assert c.getresponse().status == 403; print("外部サイトからの操作を拒否 OK")
finally:
    sv.terminate()
