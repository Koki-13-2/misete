import argparse, json, os, shutil, sys
from pathlib import Path
from . import MiseteError, __version__

HERE = Path(__file__).parent


def bar(x):
    if sys.stderr.isatty():
        print(f"\r書き出し中 {x * 100:3.0f}%", end="\n" if x >= 1 else "", file=sys.stderr, flush=True)


def size(s):
    try:
        w, h = s.lower().split("x")
        return int(w), int(h)
    except ValueError:
        raise argparse.ArgumentTypeError("1080x1920 の形で書いてください")


def doctor():
    ok = True

    def row(name, good, note=""):
        print(("OK  " if good else "NG  ") + name + (f" … {note}" if note else ""))
        return good
    from . import media, tts
    try:
        ok &= row("ffmpeg", True, media.ffmpeg())
    except Exception as e:
        ok &= row("ffmpeg", False, str(e))
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            try:
                p.chromium.launch().close()
                row("録画用ブラウザ", True)
            except Exception:
                p.chromium.launch(channel="chrome").close()
                row("録画用ブラウザ", True, "手元の Chrome を使います")
    except Exception:
        ok &= row("録画用ブラウザ", False, "misete setup を実行してください")
    try:
        tts._openjtalk("テスト", {})
        row("内蔵の音声合成", True)
    except Exception as e:
        ok &= row("内蔵の音声合成", False, str(e))
    import urllib.request
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for n, u in tts.URLS.items():
        try:
            row(n, True, "起動中 (version " + op.open(u + "/version", timeout=1).read().decode().strip('"') + ")")
        except OSError:
            print(f"--  {n} … 起動していません(使わないなら問題ありません)")
    return ok


def main():
    if os.name == "nt":
        for s in (sys.stdout, sys.stderr):
            s.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="misete", description="台本ファイルからアプリ紹介動画を作ります")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("app", help="アプリを開く(何も付けずに misete でも同じ)")
    a = sub.add_parser("make", help="台本 → 録画 → 編集 → 書き出しを一度に行う")
    a.add_argument("script")
    a.add_argument("-o", "--out")
    a.add_argument("--draft", action="store_true", help="小さい画面で速く書き出す")
    a.add_argument("--no-character", action="store_true", help="キャラクターを出さずに書き出す")
    a.add_argument("--template", help="見た目のテンプレート(名前かフォルダ)")
    a = sub.add_parser("record", help="台本どおりに録画し、編集済みのプロジェクトを作る")
    a.add_argument("script")
    a.add_argument("--project")
    a.add_argument("--template", help="見た目のテンプレート(名前かフォルダ)")
    a = sub.add_parser("check", help="台本の書き間違いを調べる")
    a.add_argument("script")
    a = sub.add_parser("import", help="手持ちの動画・画像からプロジェクトを作る")
    a.add_argument("files", nargs="+")
    a.add_argument("--project", required=True)
    a.add_argument("--no-autocut", action="store_true", help="動きのない部分を自動で切らない")
    a = sub.add_parser("edit", help="ブラウザの編集画面を開く")
    a.add_argument("project")
    a.add_argument("--port", type=int, default=8791)
    a.add_argument("--no-open", action="store_true")
    a = sub.add_parser("render", help="動画を書き出す")
    a.add_argument("project")
    a.add_argument("-o", "--out")
    a.add_argument("--size", type=size, help="例: 1080x1920 (縦長)")
    a.add_argument("--no-character", action="store_true", help="キャラクターを出さずに書き出す")
    a.add_argument("--draft", action="store_true")
    a = sub.add_parser("stills", help="見どころの静止画を1枚に並べる")
    a.add_argument("project")
    a.add_argument("-o", "--out")
    a.add_argument("--at", help="秒を指定 例: 1.5,4,12")
    a = sub.add_parser("init", help="サンプル一式を置く")
    a.add_argument("dir", nargs="?", default="misete-sample")
    a = sub.add_parser("template", help="見た目のテンプレートを画像から作る・一覧を見る")
    a.add_argument("image", nargs="?", help="イメージ画像。省くと一覧を出す")
    a.add_argument("--name", help="保存する名前。省くと候補を見比べる画像だけを作る")
    a.add_argument("--pick", type=int, default=1, help="候補の番号 1〜4")
    a.add_argument("--logo", help="ロゴの画像")
    a.add_argument("--out", help="保存先のフォルダ(省くと利用者の設定フォルダ)")
    a.add_argument("--sheet", default="template-candidates.jpg", help="候補を並べた画像の保存先")
    a = sub.add_parser("connect", help="音声サービスの接続を見る・登録する")
    a.add_argument("service", nargs="?")
    sub.add_parser("setup", help="録画用のブラウザを入れる")
    a = sub.add_parser("voices", help="選べる声の一覧と試し方")
    a.add_argument("service")
    a.add_argument("--lang", default="ja")
    sub.add_parser("doctor", help="必要なものがそろっているか調べる")
    x = ap.parse_args()
    try:
        return go(x)
    except MiseteError as e:
        print(f"エラー: {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)


def go(x):
    from . import build, model, render
    if x.cmd == "doctor":
        sys.exit(0 if doctor() else 1)
    from . import cloud, tts
    if x.cmd in (None, "app"):
        from .server import serve
        return serve()
    if x.cmd == "setup":
        import subprocess
        sys.exit(subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"]).returncode)
    if x.cmd == "template":
        return template(x)
    if x.cmd == "connect":
        return connect(x.service)
    if x.cmd == "voices" and x.service not in (*cloud.SERVICES, *tts.URLS):
        raise MiseteError(f"サービス名は {' / '.join(cloud.SERVICES)} から選んでください")
    if x.cmd == "voices":
        for a, b in (cloud.voices(x.service, x.lang) if x.service in cloud.SERVICES else tts.local_voices(x.service)):
            print(f"{a}\t{b}")
        return
    if x.cmd == "check":
        s = build.read_script(x.script)
        print("台本に問題はありません")
        v = s.get("voice") or {}
        if v.get("engine") in cloud.SERVICES:
            says = [t for sc in s["scenes"] for t in [sc.get("say"), *[d.get("say") for d in sc.get("do") or [] if isinstance(d, dict)]] if t]
            n = sum(len(tts.read_text(t if isinstance(t, str) else t.get("text", ""), s.get("readings"))) for t in says)
            print(f"{cloud.SERVICES[v['engine']]['name']} へ送る文字数は、全部で {n} 文字です")
    elif x.cmd == "init":
        d = Path(x.dir)
        if d.exists() and any(d.iterdir()):
            raise MiseteError(f"空でないフォルダには作れません: {d}")
        shutil.copytree(HERE / "web" / "sample", d, dirs_exist_ok=True)
        print(f"作りました: {d}\n次は: misete make {d / 'script.yaml'}")
    elif x.cmd in ("record", "make"):
        pdir, p = build.build(x.script, getattr(x, "project", None), template=x.template)
        print(f"プロジェクト: {pdir}")
        if x.cmd == "make":
            if x.no_character:
                p["character"]["show"] = False
                model.save(pdir, p)
            r = render.render(p, pdir, x.out, height=540 if x.draft else None, progress=bar)
            s, _ = render.stills(p, pdir)
            show(r)
            print(f"確認用の静止画: {s}")
        print(f"手直しするには: misete edit {pdir}")
    elif x.cmd == "import":
        pdir, p = build.import_video(x.files, x.project, not x.no_autocut)
        print(f"プロジェクト: {pdir}\n次は: misete edit {pdir}")
    elif x.cmd == "render":
        p = model.load(x.project)
        if x.no_character:
            p["character"]["show"] = False
        h = None
        if x.draft:
            w0, h0 = x.size or (p["width"], p["height"])
            h = 540 if w0 >= h0 else 960
        show(render.render(p, x.project, x.out, x.size, h, bar))
    elif x.cmd == "stills":
        at = [float(v) for v in x.at.split(",")] if x.at else None
        print(render.stills(model.load(x.project), x.project, x.out, at)[0])
    elif x.cmd == "edit":
        from .server import serve
        serve(x.project, x.port, not x.no_open)


def template(x):
    from . import design
    if not x.image:
        for t in design.templates():
            print(t["name"] + ("(内蔵)" if t["builtin"] else ""))
        return
    r = design.from_image(x.image)
    print("画像の色: " + " ".join(c["hex"] for c in r["colors"]))
    for i, c in enumerate(r["candidates"], 1):
        t = c["theme"]
        print(f"{i}. {c['name']}: 背景 {t['bg']} / タイトル {t['card']} / 強調 {t['accent']} / 文字 {t['ink']}")
    if not x.name:
        print(f"見比べる画像: {design.sheet(r['candidates'], x.sheet)}\n保存するには --name 名前 --pick 番号 を付けてください")
        return
    if not 1 <= x.pick <= len(r["candidates"]):
        raise MiseteError(f"--pick は 1〜{len(r['candidates'])} で指定してください")
    t = r["candidates"][x.pick - 1]["theme"]
    if x.logo:
        t["logo"] = str(Path(x.logo).resolve())
    d = design.save_template(x.name, t, folder=x.out)
    print(f"保存しました: {d}\n台本では template: {x.out or x.name} と書きます")


def connect(service):
    from . import cloud, connections
    if not service:
        for k, s in cloud.status().items():
            print(f"{k}: {s['name']}(必要な権限: {s['permission']})")
            for f in s["fields"]:
                if f["set"]:
                    print(f"    {f['env']} = {'(登録済み)' if f['secret'] else f['value']}{' ※環境変数' if f['fixed'] else ''}")
        print(f"保存場所: {connections.store()}\n登録するには: misete connect サービス名")
        return
    if service not in connections.SERVICES:
        raise MiseteError(f"サービス名は {' / '.join(connections.SERVICES)} から選んでください")
    if not sys.stdin.isatty():
        raise MiseteError("鍵は、人が端末で入力してください")
    import getpass
    d = connections.SERVICES[service]
    if d.get("login"):
        print(f"ログインを使うなら、先に「{d['login']}」を済ませてください")
    print("変えない項目は空のまま Enter を押してください")
    got = {f["env"]: v for f in d["fields"] if (v := (getpass.getpass if f["secret"] else input)(f["label"] + ": ").strip())}
    if got:
        connections.save(service, got)
        print("保存しました")


def show(r):
    print(f"動画: {r['out']}({r['dur']:.1f}秒、書き出し {r['sec']}秒)")
    if r["credit"]:
        print(f"公開するときは次の表記を入れてください: {r['credit']}")
