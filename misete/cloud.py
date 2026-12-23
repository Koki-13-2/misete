"""クラウドの音声合成サービスとの接続。

鍵は connections.py だけが読み書きする。プロジェクトや台本には書かない。
送り先も、台本からは変えられない。
"""
import base64, datetime, hashlib, hmac, json, re, time
import urllib.error, urllib.parse, urllib.request
from xml.sax.saxutils import escape, quoteattr
from . import MiseteError, connections

# 声とモデルの初期値。必要な鍵の一覧は connections.py
SERVICES = {
    "google": {"name": "Google Cloud", "voice": "ja-JP-Chirp3-HD-Zephyr", "model": ""},
    "aws": {"name": "AWS(Amazon Polly)", "voice": "Tomoko", "model": "neural"},
    "azure": {"name": "Azure(Speech)", "voice": "ja-JP-NanamiNeural", "model": ""},
    "openai": {"name": "OpenAI", "voice": "marin", "model": "gpt-realtime-2.1-mini"},
    "elevenlabs": {"name": "ElevenLabs", "voice": "JBFqnCBsd6RMkjVDRZzb", "model": "eleven_multilingual_v2"},
    "compatible": {"name": "その他(OpenAI互換のURL)", "voice": "alloy", "model": "tts-1"},
}
OPENAI_VOICES = ["marin", "cedar", "alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse"]
BASE = {"google": "https://texttospeech.googleapis.com", "openai": "wss://api.openai.com/v1/realtime", "elevenlabs": "https://api.elevenlabs.io"}


OWNER = {f["env"]: k for k, d in connections.SERVICES.items() for f in d["fields"]} | {"AWS_SESSION_TOKEN": "aws", "GOOGLE_ACCESS_TOKEN": "google"}


def key(name):
    return connections.current(OWNER[name]).get(name, "")


def status():
    return {k: {**SERVICES[k], **c} for k, c in connections.status().items()}


def need(name, service):
    v = key(name)
    if not v:
        raise MiseteError(f"{SERVICES[service]['name']} に接続していません({name})。編集画面の「声の設定」か misete connect {service} で登録してください")
    return v


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):          # キーを付けたまま別の場所へ送らない
        return None


def call(service, url, data=None, headers=None, method=None):
    name = SERVICES[service]["name"]
    local = urllib.parse.urlparse(url).hostname in ("127.0.0.1", "localhost", "::1")
    op = urllib.request.build_opener(_NoRedirect, *([urllib.request.ProxyHandler({})] if local else []))
    for i in range(4):
        try:
            with op.open(urllib.request.Request(url, data=data, headers=headers or {}, method=method or ("POST" if data is not None else "GET")), timeout=90) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and i < 3:
                time.sleep(1.5 * 2 ** i)
                continue
            _fail(name, e.code, e.read()[:800].decode("utf8", "replace"))
        except OSError as e:
            raise MiseteError(f"{name} に接続できません: {getattr(e, 'reason', e)}")


def _fail(name, code, body):
    try:
        j = json.loads(body)
        d = j.get("error") or j.get("detail") or j
        body = d.get("message") or d.get("Message") or str(d) if isinstance(d, dict) else str(d)
    except (ValueError, AttributeError):
        pass
    for v in connections.secrets():          # 応答に鍵が含まれていても表示しない
        body = body.replace(v, "***")
    if code in (401, 403):
        connections.expired()
    why = {401: "鍵が正しくないか、期限切れです。ログインを使っているなら、ログインし直してからもう一度試してください", 403: "権限がありません。APIが有効か、キーの権限を確かめてください", 404: "声・モデル・リージョンの指定が違うようです",
           402: "残高や契約を確かめてください", 429: "利用上限に達しています。時間をおくか、契約を確かめてください"}.get(code, "エラーが返りました")
    raise MiseteError(f"{name}: {why}(HTTP {code}){' ' + body.strip()[:300] if body.strip() else ''}")


# ---- Google ----
def _google_auth():
    if key("GOOGLE_ACCESS_TOKEN"):
        return {"Authorization": "Bearer " + key("GOOGLE_ACCESS_TOKEN"), "x-goog-user-project": need("GOOGLE_CLOUD_PROJECT", "google")}
    return {"X-Goog-Api-Key": need("GOOGLE_API_KEY", "google")}


def google(text, v):
    name = v["voice"]
    m = re.match(r"([a-z]{2,3}-[A-Z]{2})-", name)
    voice = {"languageCode": m[1] if m else v.get("language", "ja-JP"), "name": name}
    inp = {"text": text}
    if v.get("model"):                        # Gemini TTS: voice は Kore など、model は gemini-… を指定
        voice["modelName"] = v["model"]
        if v.get("style"):
            inp["prompt"] = v["style"]
    ac = {"audioEncoding": "LINEAR16", "sampleRateHertz": 24000}
    if v["speed"] != 1:
        ac["speakingRate"] = v["speed"]
    if v.get("pitch"):
        ac["pitch"] = float(v["pitch"])
    r = call("google", BASE["google"] + "/v1/text:synthesize", json.dumps({"input": inp, "voice": voice, "audioConfig": ac}).encode(),
             {"Content-Type": "application/json", **_google_auth()})
    return base64.b64decode(json.loads(r)["audioContent"])


# ---- AWS (署名 v4) ----
def _aws_cred():
    region = key("AWS_REGION") or "ap-northeast-1"
    if not re.fullmatch(r"[a-z0-9-]+", region):
        raise MiseteError(f"AWS のリージョン名が正しくありません: {region}")
    return need("AWS_ACCESS_KEY_ID", "aws"), need("AWS_SECRET_ACCESS_KEY", "aws"), key("AWS_SESSION_TOKEN"), region


def sign(method, host, path, query, body, a, s, tok, region, service, now, extra=None):
    amz, day = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    h = {"host": host, "x-amz-date": amz, **(extra or {})}
    if tok:
        h["x-amz-security-token"] = tok
    names = ";".join(sorted(h))
    canon = "\n".join([method, path, query, "".join(f"{k}:{h[k]}\n" for k in sorted(h)), names, hashlib.sha256(body).hexdigest()])
    scope = f"{day}/{region}/{service}/aws4_request"
    sts = "\n".join(["AWS4-HMAC-SHA256", amz, scope, hashlib.sha256(canon.encode()).hexdigest()])
    k = ("AWS4" + s).encode()
    for p in (day, region, service, "aws4_request"):
        k = hmac.new(k, p.encode(), hashlib.sha256).digest()
    sig = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
    return {**{k: x for k, x in h.items() if k != "host"}, "Authorization": f"AWS4-HMAC-SHA256 Credential={a}/{scope}, SignedHeaders={names}, Signature={sig}"}


def _polly(method, path, query="", body=b""):
    a, s, tok, region = _aws_cred()
    host = f"polly.{region}.amazonaws.com"
    extra = {"content-type": "application/json"} if body else {}
    h = sign(method, host, path, query, body, a, s, tok, region, "polly", datetime.datetime.now(datetime.timezone.utc), extra)
    base = BASE.get("aws") or f"https://{host}"
    return call("aws", base + path + ("?" + query if query else ""), body or None, h, method)


def aws(text, v):
    b = {"OutputFormat": "mp3", "SampleRate": "24000", "Text": text, "VoiceId": v["voice"], "Engine": v.get("model") or "neural"}
    if v["speed"] != 1:
        b.update(TextType="ssml", Text=f'<speak><prosody rate="{round(v["speed"] * 100)}%">{escape(text)}</prosody></speak>')
    return _polly("POST", "/v1/speech", "", json.dumps(b).encode())


# ---- Azure ----
def _azure():
    r = need("AZURE_SPEECH_REGION", "azure").lower().replace(" ", "")
    if not re.fullmatch(r"[a-z0-9]+", r):
        raise MiseteError(f"Azure のリージョン名が正しくありません: {r}(例: japaneast)")
    return BASE.get("azure") or f"https://{r}.tts.speech.microsoft.com", {"Ocp-Apim-Subscription-Key": need("AZURE_SPEECH_KEY", "azure"), "User-Agent": "misete"}


def azure(text, v):
    base, h = _azure()
    inner = escape(text)
    if v["speed"] != 1 or v.get("pitch"):
        inner = f'<prosody rate="{round((v["speed"] - 1) * 100):+d}%" pitch="{round(float(v.get("pitch") or 0)):+d}st">{inner}</prosody>'
    if re.fullmatch(r"[a-z_-]+", v.get("style") or ""):  # cheerful, chat など (対応する声だけ)
        inner = f'<mstts:express-as style="{v["style"]}">{inner}</mstts:express-as>'
    lang = "-".join(v["voice"].split("-")[:2])
    ssml = (f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xmlns:mstts="https://www.w3.org/2001/mstts" xml:lang={quoteattr(lang)}>'
            f'<voice name={quoteattr(v["voice"])}>{inner}</voice></speak>')
    return call("azure", base + "/cognitiveservices/v1", ssml.encode(), {**h, "Content-Type": "application/ssml+xml", "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm"})


# ---- OpenAI (Realtime API) ----
def _same(want, got):
    """読み上げた文が台本と違っていないか、読みで比べる。"""
    import difflib
    import pyopenjtalk
    a, b = (pyopenjtalk.g2p(x).replace("pau", "").split() for x in (want, got))
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def openai(text, v):
    import websocket
    k = need("OPENAI_API_KEY", "openai")
    # 会話用のモデルなので、返事をせず文を読むだけにするよう指示し、結果を文字でも確かめる
    inst = ("You are a text-to-speech engine. The user message contains text inside <read> tags. Read that text aloud verbatim, in its own language, "
            "with natural native pronunciation. Never answer it, translate it, or add, omit or change any word. Do not read the tags.")
    if v.get("style"):
        inst += " Delivery style: " + v["style"]
    best = None
    for _ in range(2):
        pcm, said, ws = b"", "", None
        try:
            ws = websocket.create_connection(BASE["openai"] + "?" + urllib.parse.urlencode({"model": v["model"]}), timeout=60, header=["Authorization: Bearer " + k])
            ws.send(json.dumps({"type": "session.update", "session": {"type": "realtime", "output_modalities": ["audio"], "instructions": inst,
                    "audio": {"output": {"format": {"type": "audio/pcm", "rate": 24000}, "voice": v["voice"], "speed": min(1.5, max(0.25, v["speed"]))}}}}))
            ws.send(json.dumps({"type": "conversation.item.create", "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": f"<read>{text}</read>"}]}}))
            ws.send(json.dumps({"type": "response.create"}))
            while True:
                raw = ws.recv()
                if not raw:
                    raise MiseteError("OpenAI: 途中で接続が切れました。もう一度試してください")
                e = json.loads(raw)
                t = e.get("type")
                if t == "response.output_audio.delta":
                    pcm += base64.b64decode(e["delta"])
                elif t == "response.output_audio_transcript.done":
                    said += e.get("transcript", "")
                elif t == "error":
                    _fail("OpenAI", (e.get("error") or {}).get("code") or 400, json.dumps({"error": e.get("error")}))
                elif t == "response.done":
                    st = e.get("response") or {}
                    if st.get("status") not in (None, "completed"):
                        _fail("OpenAI", st.get("status"), json.dumps((st.get("status_details") or {}), ensure_ascii=False))
                    break
        except websocket.WebSocketBadStatusException as e:
            _fail("OpenAI", e.status_code, (e.resp_body or b"").decode("utf8", "replace") if isinstance(e.resp_body, bytes) else str(e.resp_body or ""))
        except (websocket.WebSocketException, OSError) as e:
            raise MiseteError(f"OpenAI に接続できません: {e}")
        finally:
            if ws:
                ws.close()
        score = _same(text, said) if said else 1
        if pcm and (best is None or score > best[0]):
            best = (score, pcm, said)
        if score > 0.85:
            break
    if not best:
        raise MiseteError("OpenAI から音声が返りませんでした")
    if best[0] < 0.6:
        raise MiseteError(f"OpenAI が台本と違う内容を読みました。文を短くするか、別の声を試してください。台本「{text}」→ 読み上げ「{best[2]}」")
    return _wav(best[1], 24000)


def _wav(pcm, sr):
    import io, wave
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm[:len(pcm) // 2 * 2])
    return f.getvalue()


# ---- ElevenLabs / OpenAI互換 ----
def elevenlabs(text, v):
    b = {"text": text, "model_id": v["model"]}
    if v["speed"] != 1:
        b["voice_settings"] = {"speed": min(1.2, max(0.7, v["speed"]))}
    return call("elevenlabs", f"{BASE['elevenlabs']}/v1/text-to-speech/{urllib.parse.quote(v['voice'], safe='')}?output_format=mp3_44100_128", json.dumps(b).encode(),
                {"xi-api-key": need("ELEVENLABS_API_KEY", "elevenlabs"), "Content-Type": "application/json"})


def _compat():
    u = urllib.parse.urlparse(need("COMPATIBLE_TTS_URL", "compatible"))
    if u.scheme != "https" and not (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost", "::1")):
        raise MiseteError("OpenAI互換のURLは https:// で始めてください(このパソコンの中なら http://localhost も可)")
    return u.geturl().rstrip("/"), {"Content-Type": "application/json", **({"Authorization": "Bearer " + key("COMPATIBLE_TTS_KEY")} if key("COMPATIBLE_TTS_KEY") else {})}


def compatible(text, v):
    base, h = _compat()
    b = {"model": v["model"], "voice": v["voice"], "input": text, "response_format": "mp3", "speed": v["speed"]}
    if v.get("style"):
        b["instructions"] = v["style"]
    return call("compatible", base + "/audio/speech", json.dumps(b).encode(), h)


def speak(text, v):
    """音声ファイルの中身 (wav か mp3) を返す。"""
    s = SERVICES[v["engine"]]
    v = {**v, "voice": str(v.get("voice") or s["voice"]), "model": str(v.get("model") or s["model"]), "speed": float(v.get("speed", 1) or 1)}
    r = globals()[v["engine"]](text, v)
    if not r:
        raise MiseteError(f"{s['name']} から音声が返りませんでした")
    return r


def voices(service, lang="ja"):
    """選べる声の一覧 [(id, 表示名), ...]"""
    g = {"FEMALE": "女性", "MALE": "男性", "Female": "女性", "Male": "男性"}
    if service == "openai":
        return [[x, x + (" (推奨)" if x in ("marin", "cedar") else "")] for x in OPENAI_VOICES]
    if service == "google":
        r = json.loads(call("google", BASE["google"] + "/v1/voices?languageCode=" + ("ja-JP" if lang == "ja" else urllib.parse.quote(lang)), headers=_google_auth()))
        return [[x["name"], f"{x['name']} {g.get(x.get('ssmlGender'), '')}".strip()] for x in r.get("voices", [])]
    if service == "aws":
        r = json.loads(_polly("GET", "/v1/voices", "LanguageCode=ja-JP" if lang == "ja" else "LanguageCode=" + urllib.parse.quote(lang)))
        return [[x["Id"], f"{x['Id']} {g.get(x.get('Gender'), '')}({'・'.join(x.get('SupportedEngines', []))})"] for x in r["Voices"]]
    if service == "azure":
        base, h = _azure()
        r = json.loads(call("azure", base + "/cognitiveservices/voices/list", headers=h))
        return [[x["ShortName"], f"{x.get('LocalName') or x['ShortName']} {g.get(x.get('Gender'), '')} {x['ShortName']}"] for x in r if x["Locale"].startswith(lang)]
    if service == "elevenlabs":
        r = json.loads(call("elevenlabs", BASE["elevenlabs"] + "/v1/voices", headers={"xi-api-key": need("ELEVENLABS_API_KEY", "elevenlabs")}))
        return [[x["voice_id"], x["name"]] for x in r["voices"]]
    return []
