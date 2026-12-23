"""台本どおりにブラウザを操作して録画し、操作の時刻と位置を記録する。"""
import base64, os, shutil, signal, subprocess, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import urljoin
from . import MiseteError
from .media import FPS, active_spans, ffmpeg, make_proxy, video_info

VERBS = ("goto", "click", "dblclick", "type", "press", "hover", "select", "scroll", "wait", "wait_for", "eval",
         "say", "sync", "highlight", "spotlight", "arrow", "blur", "zoom", "telop", "insert", "pause")
TARGETED = ("click", "dblclick", "hover", "highlight", "spotlight", "arrow", "blur")


def step_of(st, where):
    """{動詞: 値, 追加...} を (動詞, 値, 追加) に分ける。"""
    if isinstance(st, str):
        st = {st: None}
    if not isinstance(st, dict):
        raise MiseteError(f"{where}: 手順の書き方が正しくありません: {st!r}")
    vs = [k for k in st if k in VERBS]
    if len(vs) != 1:
        raise MiseteError(f"{where}: 1つの手順には動詞を1つだけ書いてください。使える動詞: {', '.join(VERBS)}(書かれた内容: {st})")
    v = vs[0]
    return v, st[v], {k: x for k, x in st.items() if k != v}


def check(script):
    """録画する前に台本の書き間違いを見つける。"""
    if not isinstance(script, dict) or not isinstance(script.get("scenes"), list) or not script["scenes"]:
        raise MiseteError("台本に scenes: の一覧がありません")
    for i, sc in enumerate(script["scenes"], 1):
        where = f"場面{i}「{sc.get('name', '')}」" if isinstance(sc, dict) else f"場面{i}"
        if not isinstance(sc, dict):
            raise MiseteError(f"{where}: name / say / do などを持つ形で書いてください")
        for j, st in enumerate(sc.get("do") or [], 1):
            v, val, ex = step_of(st, f"{where} 手順{j}")
            if v in TARGETED + ("wait_for", "type", "insert", "say", "press") and not val:
                raise MiseteError(f"{where} 手順{j}: {v} の対象が空です")
            if v in ("type", "select") and not (isinstance(val, list) and len(val) == 2):
                raise MiseteError(f"{where} 手順{j}: {v} は [対象, 文字] の形で書いてください")
    if any(sc.get("do") for sc in script["scenes"]) and not script.get("url"):
        raise MiseteError("操作を録画するには url: が必要です")


def _up(url):
    try:
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=2)
        return True
    except urllib.error.HTTPError:
        return True
    except (OSError, ValueError):
        return False


class App:
    """録画の間だけ開発サーバーを起動する。すでに動いていればそれを使う。"""
    def __init__(self, cfg, url, base):
        self.p = None
        if not cfg or url.startswith("file:") or _up(url):
            return
        cfg = {"command": cfg} if isinstance(cfg, str) else cfg
        kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}
        self.log = tempfile.TemporaryFile()
        self.p = subprocess.Popen(cfg["command"], shell=True, cwd=base / cfg.get("cwd", "."), stdout=self.log, stderr=self.log, **kw)
        end = time.time() + cfg.get("timeout", 60)
        while not _up(url):
            if self.p.poll() is not None or time.time() > end:
                self.log.seek(0)
                msg = self.log.read()[-500:].decode("utf8", "replace")
                self.stop()
                raise MiseteError(f"アプリを起動できませんでした: {cfg['command']}\n{msg}")
            time.sleep(0.3)

    def stop(self):
        if self.p and self.p.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.p.pid)], capture_output=True)
            else:
                os.killpg(self.p.pid, signal.SIGTERM)


def record(script, base: Path, pdir: Path, log=print):
    """録画し、(素材情報, 手順の記録) を返す。"""
    from playwright.sync_api import Error as PWError, sync_playwright
    url = script["url"]
    if "://" not in url:
        url = (base / url).resolve().as_uri()
    app = App(script.get("app"), url, base)
    vw, vh = script.get("viewport") or (1280, 720)
    tmp = Path(tempfile.mkdtemp(prefix="misete_"))
    frames, steps, cursor, clicks = {}, [], [], []
    try:
        with sync_playwright() as pw:
            k = max(1.0, min(3.0, 1920 / vw))
            args = [f"--force-device-scale-factor={k}"]
            try:
                br = pw.chromium.launch(args=args)
            except PWError as e:
                if "Executable doesn't exist" not in str(e):
                    raise
                try:                                   # 手元の Chrome があれば、それを使う
                    br = pw.chromium.launch(args=args, channel="chrome")
                except PWError:
                    raise MiseteError("録画用のブラウザがありません。次を実行してください: misete setup")
            opt = {"viewport": {"width": vw, "height": vh}, "device_scale_factor": k, "locale": script.get("locale", "ja-JP"),
                   "color_scheme": script.get("color_scheme", "light")}
            if script.get("storage_state"):
                opt["storage_state"] = str(base / script["storage_state"])
            cx = br.new_context(**opt)
            if script.get("mask"):                     # 隠したい部分は、録画の時点でぼかしておく
                css = ",".join(script["mask"]) + "{filter:blur(9px)!important}"
                cx.add_init_script("(()=>{const a=()=>{const s=document.createElement('style');s.textContent=%r;document.documentElement.append(s)};"
                                   "document.documentElement?a():new MutationObserver((m,o)=>{if(document.documentElement){o.disconnect();a()}})"
                                   ".observe(document,{childList:true})})()" % css)
            pg = cx.new_page()
            pg.set_default_timeout(script.get("timeout", 10) * 1000)
            try:
                pg.goto(url)
            except PWError as e:
                raise MiseteError(f"ページを開けません: {url}\n{str(e).splitlines()[0]}")
            pg.wait_for_timeout(600)
            t0 = time.time()
            cdp, alive = cx.new_cdp_session(pg), [True]

            def on(e):
                n = max(0, int((e["metadata"].get("timestamp", time.time()) - t0) * FPS))
                (tmp / f"{n:07}.jpg").write_bytes(base64.b64decode(e["data"]))
                frames[n] = 1
                if alive[0]:
                    try:
                        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})
                    except PWError:
                        pass
            cdp.on("Page.screencastFrame", on)
            cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": int(vw * k), "maxHeight": int(vh * k)})
            now = lambda: time.time() - t0
            pg.wait_for_timeout(300)
            mouse = [vw * 0.5, vh * 0.55]
            cursor.append([0, mouse[0] / vw, mouse[1] / vh])

            def box(sel, scroll=True):
                lo = pg.locator(sel).first
                lo.wait_for(state="visible")
                if scroll:
                    lo.scroll_into_view_if_needed()
                b = lo.bounding_box()
                return [b["x"], b["y"], b["width"], b["height"]]

            def move(x, y):
                d = ((x - mouse[0]) ** 2 + (y - mouse[1]) ** 2) ** 0.5
                if d < 2:
                    return
                T, a, (mx, my) = 0.28 + min(0.45, d / 2200), now(), mouse
                cursor.append([a, mx / vw, my / vh])
                while (q := (now() - a) / T) < 1:
                    e = q * q * (3 - 2 * q)
                    pg.mouse.move(mx + (x - mx) * e, my + (y - my) * e)
                    pg.wait_for_timeout(25)
                pg.mouse.move(x, y)
                cursor.append([now(), x / vw, y / vh])
                mouse[:] = x, y

            def go(sel):
                b = box(sel)
                move(b[0] + min(b[2] / 2, 160), b[1] + b[3] / 2)
                pg.wait_for_timeout(180)

            def click(sel, count=1):
                go(sel)
                clicks.append([now(), mouse[0] / vw, mouse[1] / vh])
                pg.mouse.click(*mouse, click_count=count, delay=60)

            def norm(b):
                x0, y0, x1, y1 = max(0, b[0]), max(0, b[1]), min(vw, b[0] + b[2]), min(vh, b[1] + b[3])
                return {"x": round(x0 / vw, 4), "y": round(y0 / vh, 4), "w": round((x1 - x0) / vw, 4), "h": round((y1 - y0) / vh, 4)}

            for i, sc in enumerate(script["scenes"]):
                log(f"録画中 {i + 1}/{len(script['scenes'])}: {sc.get('name', '')}")
                for j, st in enumerate(sc.get("do") or []):
                    v, val, ex = step_of(st, "")
                    rec, busy = {"scene": i, "verb": v, "value": val, "extra": ex, "t0": now()}, False
                    try:
                        if v == "goto":
                            pg.goto(urljoin(url, val))
                        elif v == "click":
                            click(val)
                        elif v == "dblclick":
                            click(val, 2)
                        elif v == "hover":
                            go(val)
                        elif v == "type":
                            click(val[0])
                            if ex.get("clear", True):
                                pg.keyboard.press("ControlOrMeta+A")
                                pg.keyboard.press("Delete")
                            for ch in str(val[1]):
                                pg.keyboard.type(ch) if ord(ch) < 128 else pg.keyboard.insert_text(ch)
                                pg.wait_for_timeout(int(1000 / float(ex.get("cps", 14))))
                        elif v == "press":
                            pg.keyboard.press(val)
                        elif v == "select":
                            go(val[0])
                            clicks.append([now(), mouse[0] / vw, mouse[1] / vh])
                            pg.select_option(val[0], label=str(val[1]))
                        elif v == "scroll":
                            if isinstance(val, str):
                                pg.locator(val).first.evaluate("e=>e.scrollIntoView({behavior:'smooth',block:'center'})")
                                pg.wait_for_timeout(700)
                            else:
                                move(vw / 2, vh / 2)
                                for q in range(24):
                                    pg.mouse.wheel(0, float(val or 400) / 24)
                                    pg.wait_for_timeout(22)
                        elif v == "wait":
                            pg.wait_for_timeout(float(val or 1) * 1000)
                        elif v == "wait_for":
                            pg.locator(val).first.wait_for(state=ex.get("state", "visible"), timeout=float(ex.get("timeout", 60)) * 1000)
                        elif v == "eval":
                            pg.evaluate(val)
                        elif v in ("highlight", "spotlight", "arrow", "blur") or (v == "zoom" and val not in (None, "out", False)):
                            rec["box"] = norm(box(val))
                            if rec["box"]["w"] <= 0 or rec["box"]["h"] <= 0:
                                raise MiseteError("対象が画面の外にあります")
                        if v in ("goto", "click", "dblclick", "type", "press", "select", "scroll", "eval", "hover"):
                            pg.wait_for_timeout(float(ex.get("settle", 0.45)) * 1000)
                            busy = True
                    except (PWError, MiseteError) as e:
                        shot = pdir / "out" / "error.png"
                        shot.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            pg.screenshot(path=str(shot))
                        except PWError:
                            pass
                        raise MiseteError(f"場面{i + 1}「{sc.get('name', '')}」の手順{j + 1} {st} で止まりました: {str(e).splitlines()[0]}\n"
                                          f"止まったときの画面: {shot}")
                    rec["t1"], rec["busy"] = now(), busy
                    steps.append(rec)
            pg.wait_for_timeout(350)
            end = now()
            alive[0] = False
            cdp.send("Page.stopScreencast")
            pg.wait_for_timeout(150)
            br.close()
        log("録画を映像にまとめています")
        info = _encode(tmp, sorted(frames), end, pdir)
    finally:
        app.stop()
        shutil.rmtree(tmp, ignore_errors=True)
    # カーソル移動・入力の間は「動いている」とみなす
    act = [[cursor[i][0], cursor[i + 1][0] + 0.1] for i in range(len(cursor) - 1) if cursor[i][1:] != cursor[i + 1][1:]]
    act += [[s["t0"], s["t1"]] for s in steps if s["busy"]]
    info["active"] = active_spans(pdir / info["path"], act)
    info["cursor"] = [[round(x, 4) for x in c] for c in cursor]
    info["clicks"] = [[round(x, 4) for x in c] for c in clicks]
    return info, steps


def _encode(tmp, keys, end, pdir):
    if not keys:
        raise MiseteError("画面を1コマも録画できませんでした")
    (pdir / "media").mkdir(parents=True, exist_ok=True)
    dst = pdir / "media" / f"rec_{int(time.time())}.mp4"
    p = subprocess.Popen([ffmpeg(), "-y", "-loglevel", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-r", str(FPS), "-i", "-",
                          "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-g", "15",
                          "-pix_fmt", "yuv420p", str(dst)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    j, data = 0, (tmp / f"{keys[0]:07}.jpg").read_bytes()
    for n in range(int(end * FPS) + 1):
        if j < len(keys) and keys[j] <= n:
            while j < len(keys) and keys[j] <= n:
                j += 1
            data = (tmp / f"{keys[j - 1]:07}.jpg").read_bytes()
        p.stdin.write(data)
    _, err = p.communicate()
    if p.returncode:
        raise MiseteError("録画の変換に失敗しました: " + err.decode("utf8", "replace")[-400:])
    make_proxy(dst)
    return {"kind": "video", "path": f"media/{dst.name}", **video_info(dst)}
