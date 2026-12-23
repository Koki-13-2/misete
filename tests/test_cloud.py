"""外部音声サービスの接続を、公開仕様に合わせた模擬サーバーで確かめる。
python tests/test_cloud.py [プロジェクト]   """
import base64, datetime, json, os, shutil, stat, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
td = Path(tempfile.mkdtemp()); os.environ["MISETE_HOME"] = str(td / "k"); store = td / "k" / "credentials.json"
for k in list(os.environ):
    if k.startswith(("AWS_", "OPENAI", "GOOGLE_", "AZURE", "ELEVEN", "COMPATIBLE", "DEV_HARNESS")): del os.environ[k]
os.environ["OPENAI_API_KEY"] = "FROMENV12"
import pyopenjtalk, numpy as np
from misete import MiseteError, cloud, connections, media, tts
assert 'OPENAI_API_KEY' not in os.environ and connections.values('openai') == {'OPENAI_API_KEY': 'FROMENV12'}; connections._env.clear()
x, sr = pyopenjtalk.tts("テストの声です。"); wav = cloud._wav((np.asarray(x) * .8).astype("<i2").tobytes(), 48000)
(td / "a.wav").write_bytes(wav); media.run(["-i", td / "a.wav", td / "a.mp3"]); mp3 = (td / "a.mp3").read_bytes()
pcm24 = media.run(["-i", td / "a.wav", "-ar", 24000, "-f", "s16le", "-"]); log = []; fail = []


class M(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def go(self):
        b = self.rfile.read(int(self.headers.get("Content-Length") or 0)); log.append((self.command, self.path, dict(self.headers), b))
        if fail: return self.out(fail.pop(0), b'{"error":{"message":"bad key SECRETKEY1"}}')
        p = self.path
        if p.startswith("/v1/text:synth"): r = json.dumps({"audioContent": base64.b64encode(wav).decode()}).encode()
        elif p.startswith("/v1/voices?languageCode"): r = b'{"voices":[{"name":"ja-JP-Chirp3-HD-Zephyr","ssmlGender":"FEMALE"}]}'
        elif p.startswith("/v1/voices?LanguageCode"): r = b'{"Voices":[{"Id":"Tomoko","Gender":"Female","SupportedEngines":["neural"]}]}'
        elif p.endswith("/voices/list"): r = '[{"ShortName":"ja-JP-NanamiNeural","LocalName":"七海","Gender":"Female","Locale":"ja-JP"},{"ShortName":"en-US-X","Locale":"en-US"}]'.encode()
        elif p == "/v1/voices": r = b'{"voices":[{"voice_id":"abc","name":"George"}]}'
        elif p == "/cognitiveservices/v1": r = wav
        else: r = mp3
        self.out(200, r)
    def out(self, c, r):
        self.send_response(c); self.send_header("Content-Length", str(len(r))); self.end_headers(); self.wfile.write(r)
    do_GET = do_POST = go


srv = ThreadingHTTPServer(("127.0.0.1", 0), M); threading.Thread(target=srv.serve_forever, daemon=True).start(); U = f"http://127.0.0.1:{srv.server_port}"
# OpenAI Realtime
from websockets.sync.server import serve
said = ["ぜんぜん違う返事をしてしまいました", None]; wsl = []
def rt(ws):
    wsl.append(dict(ws.request.headers.raw_items())); text = ""
    for m in ws:
        e = json.loads(m); wsl.append(e)
        if e["type"] == "conversation.item.create": text = e["item"]["content"][0]["text"][6:-7]
        if e["type"] == "response.create":
            for i in range(0, len(pcm24), 9601): ws.send(json.dumps({"type": "response.output_audio.delta", "delta": base64.b64encode(pcm24[i:i + 9601]).decode()}))
            s = said.pop(0) if said else None
            ws.send(json.dumps({"type": "response.output_audio_transcript.done", "transcript": s or text})); ws.send(json.dumps({"type": "response.done", "response": {"status": "completed"}}))
wss = serve(rt, "127.0.0.1", 0); threading.Thread(target=wss.serve_forever, daemon=True).start()
cloud.BASE.update(google=U, aws=U, azure=U, elevenlabs=U, openai=f"ws://127.0.0.1:{wss.socket.getsockname()[1]}/v1/realtime")

# 未登録なら案内が出る
for s in cloud.SERVICES:
    try: cloud.speak("あ", {"engine": s}); assert 0, s
    except MiseteError as e: assert "接続していません" in str(e), e
def save(url):
    for k, v in {"google": {"GOOGLE_API_KEY": "SECRETKEY1"}, "aws": {"AWS_ACCESS_KEY_ID": "AKIDEXAMPLE", "AWS_SECRET_ACCESS_KEY": "SECRETKEY2", "AWS_REGION": "ap-northeast-1"},
                 "azure": {"AZURE_SPEECH_KEY": "SECRETKEY3", "AZURE_SPEECH_REGION": "japaneast"}, "openai": {"OPENAI_API_KEY": "SECRETKEY4"}, "elevenlabs": {"ELEVENLABS_API_KEY": "SECRETKEY5"},
                 "compatible": {"COMPATIBLE_TTS_URL": url, "COMPATIBLE_TTS_KEY": "SECRETKEY6"}}.items(): connections.save(k, v)
save(U + "/v1")
assert json.loads(store.read_text())["openai"] == {"OPENAI_API_KEY": "SECRETKEY4"}
assert os.name == "nt" or stat.S_IMODE(store.stat().st_mode) == 0o600
assert "SECRETKEY" not in json.dumps(cloud.status()) and "SECRETKEY" not in json.dumps(dict(os.environ)); print("接続の登録 OK")
store.write_text("{"); 
try: connections.save("openai", {"OPENAI_API_KEY": "x"}); assert 0
except MiseteError as e: assert "読めません" in str(e) and store.read_text() == "{"
store.unlink(); save(U + "/v1")
# dev-harness の保存場所があれば、そちらを使う
h = os.environ.pop("MISETE_HOME"); os.environ["DEV_HARNESS_HOME"] = str(td / "h"); assert connections.store().parent.name == "misete"; (td / "h").mkdir(); (td / "h" / "credentials.json").write_text('{"openai":{"OPENAI_API_KEY":"shared-key"}}')
assert connections.values("openai") == {"OPENAI_API_KEY": "shared-key"}; connections.save("azure", {"AZURE_SPEECH_REGION": "japaneast"}); assert set(json.loads((td / "h" / "credentials.json").read_text())) == {"openai", "azure"}
os.environ["MISETE_HOME"] = h; del os.environ["DEV_HARNESS_HOME"]; print("鍵の置き場所は1か所 OK")
P = lambda e, **k: {"voice": {"engine": e, "speed": 1.1, **k}, "readings": {}}
for s in cloud.SERVICES:
    r = tts.synth({"text": "これは&試験<です>。次の文。"}, P(s, **({"style": "明るく"} if s in ("openai", "compatible") else {})), td)
    assert r["dur"] > 1.5 and len(r["captions"]) == 2 and {m[1] for m in r["mouth"]} >= {"a", "e", "n"}, (s, r); print(s, "音声・字幕・口の動き OK", r["dur"])
    if s != "openai" and s != "compatible": assert cloud.voices(s)
req = lambda path: next(l for l in log if l[1].startswith(path))
g = req("/v1/text:synth"); assert g[2]["X-Goog-Api-Key"] == "SECRETKEY1" and json.loads(g[3])["audioConfig"]["speakingRate"] == 1.1
a = req("/cognitiveservices/v1"); assert b"&amp;" in a[3] and b'rate="+10%"' in a[3]
import xml.dom.minidom; xml.dom.minidom.parseString(a[3])
assert any("Bearer SECRETKEY4" in str(l) for l in wsl); assert len([l for l in wsl if l.get("type") == "response.create"]) >= 3; print("OpenAI: 台本と違う読みは自動でやり直す OK")
# AWS 署名を公式ライブラリの計算結果と比べる
now = datetime.datetime(2026, 12, 23, 5, 0, 0, tzinfo=datetime.timezone.utc)      # 期待値は botocore で計算した
for me, pa, q, bo, sig in (("POST", "/v1/speech", "", b'{"Text":"a"}', "5f2a600e735c7257b604aa41ce51cfbd3fb9df1556820fb025dd69187c541dc8"),
                           ("GET", "/v1/voices", "LanguageCode=ja-JP", b"", "4489dc064075f5d7a7498f6dcc1a09f79853876cdeaca3952f68fdd5052a8e55")):
    ex = {"content-type": "application/json"} if bo else {}
    assert cloud.sign(me, "polly.ap-northeast-1.amazonaws.com", pa, q, bo, "AKIDEXAMPLE", "SECRETKEY2", "TOK", "ap-northeast-1", "polly", now, ex)["Authorization"].endswith(sig)
print("AWS の署名が公式ライブラリと一致 OK")
# 1文だけ直したら、その文だけ送る / 失敗時にキーを出さない / 混雑時の再試行
n = len(log); tts.synth({"text": "これは&試験<です>。直した文。"}, P("elevenlabs"), td); assert len(log) == n + 1; print("直した文だけ送る OK")
fail[:] = [401]
try: tts.synth({"text": "別の文"}, P("google"), td); assert 0
except MiseteError as e: assert "SECRETKEY" not in str(e) and "401" in str(e), e
fail[:] = [429]; tts.synth({"text": "再試行の文"}, P("google"), td); print("エラー表示・再試行 OK")
connections.save("compatible", {"COMPATIBLE_TTS_URL": "http://example.com/v1"})
try: tts.synth({"text": "だめ"}, P("compatible"), td); assert 0
except MiseteError as e: assert "https" in str(e)
connections.save("compatible", {"COMPATIBLE_TTS_URL": U + "/v1"})

if len(sys.argv) > 1:       # 編集画面から声を変える
    d = td / "p"; shutil.copytree(sys.argv[1], d); disk = lambda: json.loads((d / "project.json").read_text("utf8"))
    ed = subprocess.Popen([sys.executable, "-m", "misete", "edit", str(d), "--port", "8798", "--no-open"]); time.sleep(3)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"]); pg = b.new_page(viewport={"width": 1440, "height": 900}); er = []; pg.on("pageerror", lambda e: er.append(str(e)))
            import hashlib; pg.goto("http://127.0.0.1:8798/edit?p=" + hashlib.sha1(str(d.resolve()).encode()).hexdigest()[:12]); pg.wait_for_function("cv.width>400"); idle = lambda: (pg.wait_for_timeout(400), pg.wait_for_function("!dirty&&!saving&&!busy"))
            pg.evaluate("seek(T.scenes[3].start+1.5)"); pg.click("#chr"); idle(); assert disk()["character"]["show"] is False
            if len(sys.argv) > 2: pg.screenshot(path=sys.argv[2] + "1.png")
            pg.click("#chr"); idle(); assert disk()["character"]["show"] is True; print("キャラの切り替え OK")
            pg.click("#vset"); sel = pg.locator("dialog select").first; sel.select_option("openai"); pg.wait_for_timeout(200)
            if len(sys.argv) > 2: pg.screenshot(path=sys.argv[2] + "2.png")
            sel.select_option("compatible"); n = len(log); pg.click("text=試しに聞く"); pg.wait_for_function("!document.querySelector('dialog').innerText.includes('お待ちください')"); assert len(log) > n; assert not pg.locator("dialog [role=alert]").inner_text(); print("試聴 OK")
            n = len(log); pg.click("dialog .pri"); pg.wait_for_selector("text=文字を送って"); assert len(log) == n; pg.click("dialog .pri"); pg.wait_for_selector("dialog", state="hidden"); assert disk()["voice"]["engine"] == "compatible"; assert "SECRET" not in (d / "project.json").read_text(); print("確認のうえ切り替え OK")
            n = len(log); pg.locator(".it", has_text="食費の目安").click(); ta = pg.locator("#ins textarea"); ta.click(); ta.fill("入力の途中です。"); pg.wait_for_timeout(900); assert len(log) == n
            pg.click("header h1"); idle(); assert len(log) == n + 1; assert disk()["scenes"][3]["voices"][0]["text"] == "入力の途中です。"; print("入力中は送らず、確定時に1回だけ送る OK")
            fail[:] = [401] * 9; pg.click("#vset"); pg.locator("dialog select").first.select_option("elevenlabs"); pg.evaluate("0"); pg.click("dialog .pri"); pg.wait_for_selector("text=文字を送って"); fail.clear()
            pg.click("text=閉じる"); assert disk()["voice"]["engine"] == "compatible"; assert not er, er; b.close()
    finally: ed.terminate()
print("すべて OK")
