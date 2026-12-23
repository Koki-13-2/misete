"""ホーム画面と編集画面のサーバー。この端末からのアクセスだけを受け付ける。"""
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, threading, time, traceback, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import cv2
from . import MiseteError, cloud, connections, design, tts
from .audio import write_mix
from .build import build, clips_for
from .compose import Composer
from .media import ingest, save_json
from .model import DEFAULT, load, normalize, save, timing
from .render import render

WEB = Path(__file__).parent / "web"


class Studio:
    def __init__(self, pdir):
        self.dir = Path(pdir).resolve()
        self.lock = threading.RLock()
        self.job = {"state": "idle"}
        self.rev = 0
        self.mixed = None
        self.thumb = False
        self.set(load(self.dir), False)

    def set(self, p, write=True):
        with self.lock:
            p = normalize(p)
            tm = timing(p, self.dir)
            cp = Composer(p, tm, self.dir, 540 if p["width"] >= p["height"] else 960, proxy=True)
            self.p, self.tm, self.cp = p, tm, cp
            self.rev += 1
            if write:
                save(self.dir, p)
        return self.state()

    def state(self):
        p, tm, cp = self.p, self.tm, self.cp
        return {"project": p, "timing": tm, "rev": self.rev, "canvas": [cp.W, cp.H], "dir": str(self.dir)}

    def frame(self, t):
        cp = self.cp
        im = cp.frame(t)
        if not self.thumb:                    # ホーム画面の一覧に使う
            self.thumb = True
            (self.dir / "out").mkdir(exist_ok=True)
            (self.dir / "out" / "thumb.jpg").write_bytes(cv2.imencode(".jpg", cv2.resize(cp.frame(2)[..., :3], None, fx=.4, fy=.4, interpolation=cv2.INTER_AREA))[1].tobytes())
        i, lt = cp.locate(t)
        s = self.p["scenes"][i] if cp is self.cp and self.p["scenes"] else None
        geo = None
        if s and not s.get("card"):
            c, _ = cp.clip_at(s, lt)
            if c and c.get("media"):
                geo = {"rect": cp.rect(s, c), "view": cp.view(s, lt)}
        return cv2.imencode(".jpg", im[..., :3], [cv2.IMWRITE_JPEG_QUALITY, 82])[1].tobytes(), geo

    def audio(self):
        with self.lock:
            f = self.dir / "out" / "preview.wav"
            if self.mixed != self.rev:
                f.parent.mkdir(exist_ok=True)
                write_mix(self.p, self.tm, self.dir, f)
                self.mixed = self.rev
            return f.read_bytes()

    def render(self, opt):
        if self.job["state"] == "run":
            raise MiseteError("書き出しの途中です")
        size = opt.get("size")
        name = "movie-tall" if size and size[1] > size[0] else "movie"
        self.job = {"state": "run", "progress": 0}
        p = json.loads(json.dumps(self.p))

        def work():
            try:
                h = None
                if opt.get("draft"):
                    w0, h0 = size or (p["width"], p["height"])
                    h, n = (540 if w0 >= h0 else 960), name + "-draft"
                else:
                    n = name
                r = render(p, self.dir, self.dir / "out" / f"{n}.mp4", size, h, lambda x: self.job.update(progress=x))
                self.job = {"state": "done", "file": f"{n}.mp4", **r}
            except Exception as e:
                if not isinstance(e, MiseteError):
                    traceback.print_exc()
                self.job = {"state": "error", "error": str(e)}
        threading.Thread(target=work, daemon=True).start()


def projects_root():
    return Path(os.environ.get("MISETE_PROJECTS") or Path.home() / "Misete")


class App:
    """開いているプロジェクトを id で区別する。複数のタブで開いても混ざらない。"""
    def __init__(self):
        self.studios, self.lock, self.job = {}, threading.Lock(), {"state": "idle"}

    def open(self, d):
        d = Path(d).expanduser().resolve()
        pid = hashlib.sha1(str(d).encode()).hexdigest()[:12]
        with self.lock:
            if pid not in self.studios:
                self.studios[pid] = Studio(d)
            self.remember([str(d), *[x for x in self.recent() if x != str(d)]][:40])
        return pid

    def studio(self, pid):
        if pid not in self.studios:
            for d in self.recent():          # アプリを起動し直した後の、開いたままのタブ
                if hashlib.sha1(d.encode()).hexdigest()[:12] == pid:
                    self.open(d)
        if pid not in self.studios:
            raise MiseteError("プロジェクトが開かれていません。ホーム画面から開き直してください")
        return self.studios[pid]

    def recent(self):
        try:
            return [str(x) for x in json.loads((design.config_dir() / "recent.json").read_text("utf8"))]
        except (OSError, ValueError):
            return []

    def remember(self, dirs):
        design.config_dir().mkdir(parents=True, exist_ok=True)
        save_json(design.config_dir() / "recent.json", dirs)

    def projects(self):
        out = []
        for d in self.recent():
            f = Path(d) / "project.json"
            try:
                title = json.loads(f.read_text("utf8")).get("title", "")
            except (OSError, ValueError):
                continue
            th = Path(d) / "out" / "thumb.jpg"
            out.append({"dir": d, "title": title, "time": f.stat().st_mtime, "thumb": design.data_url(th.read_bytes()) if th.is_file() else ""})
        return out

    def new(self, o):
        title = str(o.get("title") or "").strip() or "無題"
        root, n = projects_root(), design.slug(title)
        d, i = root / n, 2
        while d.exists():
            d, i = root / f"{n} {i}", i + 1
        size = o.get("size") or [1920, 1080]
        name, theme = design.load_template(o.get("template") or next(iter(design.BUILTIN)))
        d.mkdir(parents=True)
        p = normalize({**DEFAULT, "title": title, "width": size[0], "height": size[1], "template": name, "theme": design.adopt(theme, d)})
        save_json(d / "project.json", p)
        return self.open(d)

    def build(self, o):
        """台本から作る。録画に時間がかかるので裏で進める。"""
        if self.job["state"] == "run":
            raise MiseteError("ほかの台本を処理しています")
        script = Path(str(o.get("script") or "").strip().strip('"')).expanduser()
        if not script.is_file():
            raise MiseteError(f"台本がありません: {script}")
        self.job = {"state": "run", "log": "準備しています"}

        def work():
            try:
                d, _ = build(script, log=lambda m: self.job.update(log=m), template=o.get("template") or None)
                self.studios.pop(hashlib.sha1(str(Path(d).resolve()).encode()).hexdigest()[:12], None)
                self.job = {"state": "done", "id": self.open(d)}
            except Exception as e:
                if not isinstance(e, MiseteError):
                    traceback.print_exc()
                self.job = {"state": "error", "error": str(e)}
        threading.Thread(target=work, daemon=True).start()


def handler(app, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json; charset=utf-8", **hd):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in hd.items():
                self.send_header(k.replace("_", "-"), v)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def guard(self):
            """ほかのサイトを開いているブラウザ経由で操作されないようにする。"""
            o = self.headers.get("Origin")
            if self.headers.get("Host") in hosts and (o is None or urlparse(o).netloc in hosts):
                return True
            self.close_connection = True
            self.send(403, {"error": "許可されていないアクセスです"})

        def handle_any(self, fn):
            if not self.guard():
                return
            u = urlparse(self.path)
            try:
                fn(u.path, {k: v[0] for k, v in parse_qs(u.query).items()})
            except MiseteError as e:
                self.send(400, {"error": str(e)})
            except (KeyError, ValueError, TypeError) as e:
                traceback.print_exc()
                self.send(400, {"error": f"内容を処理できませんでした: {e}"})

        def do_GET(self):
            self.handle_any(self.get)

        def do_POST(self):
            self.handle_any(self.post)

        def get(self, path, q):
            page = {"/": "home.html", "/edit": "edit.html"}.get(path)
            if page:
                return self.send(200, (WEB / page).read_bytes(), "text/html; charset=utf-8")
            if path in ("/design.js", "/app.css"):
                return self.send(200, (WEB / path[1:]).read_bytes(), "text/javascript; charset=utf-8" if path.endswith("js") else "text/css; charset=utf-8")
            if path == "/api/home":
                return self.send(200, {"projects": app.projects(), "root": str(projects_root()), "templates": [x["name"] for x in design.templates()]})
            if path == "/api/build":
                return self.send(200, app.job)
            if path == "/api/templates":
                return self.send(200, [{**x, "image": design.data_url(design.preview(x["theme"]))} for x in design.templates()])
            st = app.studio(q.get("p", ""))
            if path == "/api/state":
                return self.send(200, st.state())
            if path == "/api/services":
                return self.send(200, cloud.status())
            if path == "/api/voices":
                return self.send(200, cloud.voices(q["service"]) if q["service"] in cloud.SERVICES else tts.local_voices(q["service"]))
            if path == "/api/job":
                return self.send(200, st.job)
            if path == "/frame":
                if not st.p["scenes"]:
                    return self.send(404, {"error": "場面がありません"})
                b, geo = st.frame(float(q.get("t", 0)))
                return self.send(200, b, "image/jpeg", X_Geo=json.dumps(geo))
            if path == "/audio":
                return self.send(200, st.audio(), "audio/wav")
            m = re.fullmatch(r"/out/([\w-]+\.(?:mp4|srt|txt))", path)
            f = st.dir / "out" / m[1] if m else None
            if f and f.exists():
                return self.send(200, f.read_bytes(), "video/mp4" if f.suffix == ".mp4" else "text/plain; charset=utf-8",
                                 Content_Disposition=f'attachment; filename="{f.name}"')
            self.send(404, {"error": "見つかりません"})

        def post(self, path, q):
            n = int(self.headers.get("Content-Length") or 0)
            if path in ("/api/design", "/api/logo"):          # 画像 → 見た目の候補 / ロゴ
                if n > 60 << 20:
                    self.close_connection = True
                    raise MiseteError("画像が大きすぎます(60MBまで)")
                with tempfile.TemporaryDirectory() as td:
                    f = Path(td) / "image"
                    f.write_bytes(self.rfile.read(n))
                    if path == "/api/design":
                        r = design.from_image(f)
                        for c in r["candidates"]:
                            c["image"] = design.data_url(design.preview(c["theme"]))
                        return self.send(200, r)
                    im = design.read_image(f)
                    k = min(1, 900 / max(im.shape[:2]))
                    im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
                    d = app.studio(q["p"]).dir / "media" if q.get("p") else design.config_dir() / "logos"
                    d.mkdir(parents=True, exist_ok=True)
                    b = cv2.imencode(".png", im)[1].tobytes()
                    out = d / f"logo_{hashlib.sha1(b).hexdigest()[:8]}.png"
                    out.write_bytes(b)
                    return self.send(200, {"logo": f"media/{out.name}" if q.get("p") else str(out)})
            st = app.studio(q["p"]) if q.get("p") else None
            if path in ("/api/new", "/api/open", "/api/forget", "/api/build", "/api/preview", "/api/fix", "/api/templates", "/api/untemplate", "/api/adopt"):
                body = json.loads(self.rfile.read(n) or b"{}")
                base = st.dir if st else None
                if path == "/api/new":
                    return self.send(200, {"id": app.new(body)})
                if path == "/api/open":
                    return self.send(200, {"id": app.open(str(body["dir"]).strip().strip('"'))})
                if path == "/api/forget":                      # 一覧から外すだけで、ファイルは消さない
                    app.remember([d for d in app.recent() if d != body["dir"]])
                    return self.send(200, {})
                if path == "/api/build":
                    app.build(body)
                    return self.send(200, app.job)
                t = body.get("theme") or {}
                if path == "/api/fix":
                    t = design.fix(t)
                if path == "/api/templates":
                    design.save_template(body["name"], t, base)
                if path == "/api/untemplate":
                    design.delete_template(body["name"])
                    return self.send(200, {})
                if path == "/api/adopt":
                    return self.send(200, {"theme": design.adopt(t, base)})
                return self.send(200, {"theme": t, "problems": design.problems(t), "image": design.data_url(design.preview(t, base, st.p if st else None, height=360))})
            if st is None:
                raise MiseteError("プロジェクトが開かれていません")
            if path == "/api/upload":
                name = Path(q.get("name", "file").replace("\\", "/")).name
                with tempfile.TemporaryDirectory() as td:
                    f = Path(td) / ("src" + Path(name).suffix.lower())
                    with open(f, "wb") as w:
                        while n > 0:
                            b = self.rfile.read(min(n, 1 << 20))
                            if not b:
                                break
                            w.write(b)
                            n -= len(b)
                    if q.get("as") == "audio":          # BGM・収録した声
                        from .media import SR, load_audio, write_wav
                        d = st.dir / "media"
                        d.mkdir(exist_ok=True)
                        out = d / (re.sub(r"[^\w-]", "_", Path(name).stem)[:40] + f"_{int(time.time())}.wav")
                        write_wav(out, load_audio(f), SR)
                        return self.send(200, {"file": f"media/{out.name}"})
                    mid, info = ingest(f, st.dir, name)
                return self.send(200, {"id": mid, "media": info, "clips": clips_for(mid, info, q.get("autocut") == "1")})
            body = json.loads(self.rfile.read(n) or b"{}")
            if path == "/api/project":
                return self.send(200, st.set(body))
            if path == "/api/keys":
                connections.save(str(body["service"]), body["values"])
                return self.send(200, cloud.status())
            if path == "/api/unsent":
                return self.send(200, {"chars": tts.unsent(normalize(body), st.dir)})
            if path == "/api/try":                     # 試聴
                r = tts.synth({"text": str(body["text"])[:80]}, {"voice": body["voice"], "readings": st.p.get("readings")}, st.dir)
                return self.send(200, (st.dir / r["file"]).read_bytes(), "audio/wav")
            if path == "/api/render":
                st.render(body)
                return self.send(200, st.job)
            self.send(404, {"error": "見つかりません"})
    return H


def show(url):
    """Chrome か Edge があれば、アドレス欄のないアプリの窓で開く。"""
    names = ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "msedge", "chrome")
    found = [shutil.which(n) for n in names]
    if sys.platform == "darwin":
        found += [f"/Applications/{n}.app/Contents/MacOS/{n}" for n in ("Google Chrome", "Microsoft Edge")]
    if sys.platform == "win32":
        found += [str(Path(os.environ[r]) / p) for r in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA") if os.environ.get(r)
                  for p in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe")]
    exe = next((f for f in found if f and Path(f).exists()), None)
    try:
        if exe:
            subprocess.Popen([exe, f"--app={url}", "--window-size=1440,920"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    except OSError:
        pass
    webbrowser.open(url)


def serve(pdir=None, port=8791, open_browser=True):
    app = App()
    pid = app.open(pdir) if pdir else None
    for p in range(port, port + 20):              # 使用中なら次の番号を試す
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), handler(app, p))
            break
        except OSError:
            continue
    else:
        raise MiseteError(f"ポート {port}〜{port + 19} がすべて使用中です")
    srv.daemon_threads = True
    url = f"http://127.0.0.1:{p}/" + (f"edit?p={pid}" if pid else "")
    print(f"misete: {url}\n終わるときは Ctrl+C", flush=True)
    if open_browser:
        show(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
