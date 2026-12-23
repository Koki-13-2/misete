"""音声サービスの接続情報。このアプリで鍵を読み書きするのは、ここだけ。

dev-harness を使っているパソコンでは、そちらの保存場所と形式をそのまま使い、鍵を二重に持たない。
dev-harness から起動されたときは、渡された分だけを使い、登録も dev-harness に頼む。
"""
import json, os, re, subprocess, sys
from pathlib import Path
from . import MiseteError


def _f(env, label, secret=True):
    return {"env": env, "label": label, "secret": secret}


SERVICES = {
    "google": {"fields": [_f("GOOGLE_CLOUD_PROJECT", "プロジェクトID(gcloud のログインを使うとき)", False), _f("GOOGLE_API_KEY", "APIキー(ログインを使わないとき)")],
               "permission": "Cloud Text-to-Speech API だけに制限したキー", "login": "gcloud auth application-default login"},
    "aws": {"fields": [_f("AWS_PROFILE", "プロファイル名(aws のログインを使うとき)", False), _f("AWS_ACCESS_KEY_ID", "アクセスキーID(ログインを使わないとき)"),
                       _f("AWS_SECRET_ACCESS_KEY", "シークレットアクセスキー(同上)"), _f("AWS_REGION", "リージョン(例: ap-northeast-1)", False)],
            "permission": "polly:SynthesizeSpeech と polly:DescribeVoices", "login": "aws sso login または aws configure"},
    "azure": {"fields": [_f("AZURE_SPEECH_KEY", "キー"), _f("AZURE_SPEECH_REGION", "リージョン(例: japaneast)", False)], "permission": "Speech リソースのキー"},
    "openai": {"fields": [_f("OPENAI_API_KEY", "APIキー")], "permission": "Realtime API を使えるプロジェクトのキー"},
    "elevenlabs": {"fields": [_f("ELEVENLABS_API_KEY", "APIキー")], "permission": "Text to Speech の実行と、声の一覧の読み取り"},
    "compatible": {"fields": [_f("COMPATIBLE_TTS_URL", "URL(例: http://localhost:8880/v1)", False), _f("COMPATIBLE_TTS_KEY", "APIキー(不要なら空)")], "permission": "音声合成の実行"},
}
TEMPORARY = ("AWS_SESSION_TOKEN", "GOOGLE_ACCESS_TOKEN")
_given = {c["id"]: c for c in json.loads(os.environ.pop("DEV_HARNESS_CONNECTIONS", "[]"))}
_broker = json.loads(os.environ.pop("DEV_HARNESS_CONNECT", "null"))
# 録画のために起動するアプリやブラウザへ引き継がないよう、受け取ったら環境変数から消す
_env = {n: v for n in [f["env"] for s in SERVICES.values() for f in s["fields"]] + list(TEMPORARY) if (v := os.environ.pop(n, "").strip())}
_temp = {}


def _root():
    return Path(os.environ.get("APPDATA") or Path.home()) if sys.platform == "win32" else Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def store():
    if os.environ.get("MISETE_HOME"):
        return Path(os.environ["MISETE_HOME"]) / "credentials.json"
    home = os.environ.get("DEV_HARNESS_HOME")
    shared = Path(home) / "credentials.json" if home else _root() / "dev-harness" / "credentials.json"
    return shared if shared.exists() else _root() / "misete" / "credentials.json"


def _read():
    f = store()
    if _broker or not f.exists():
        return {}
    try:
        return json.loads(f.read_text("utf8"))
    except ValueError:                    # 壊れたまま上書きすると、ほかの接続まで失う
        raise MiseteError(f"接続情報を読めません。内容を確かめてください: {f}")


def values(service):
    """環境変数の鍵と保存した鍵は混ぜない。"""
    fs, saved = SERVICES[service]["fields"], _read().get(service, {})
    env = any(_env.get(f["env"]) for f in fs if f["secret"])
    return {f["env"]: v for f in fs if (v := _env.get(f["env"]) or ("" if env and f["secret"] else saved.get(f["env"], "")))}


def _run(service, *args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=60, shell=sys.platform == "win32" and args[0] == "gcloud")
        if r.returncode == 0:
            return r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    # 各社のコマンドの出力には鍵が混ざりうるので、そのまま出さない
    raise MiseteError(f"ログインの情報を受け取れませんでした。次を試してください: {SERVICES[service]['login']}")


def current(service):
    """使う値。ログインを使う接続なら、一時的な鍵を受け取る (保存はしない)。"""
    v = values(service)
    if service == "aws":
        if v.get("AWS_PROFILE") and not v.get("AWS_ACCESS_KEY_ID"):
            if "aws" not in _temp:
                j = json.loads(_run("aws", "aws", "configure", "export-credentials", "--profile", v["AWS_PROFILE"], "--format", "process"))
                reg = v.get("AWS_REGION") or _run("aws", "aws", "configure", "get", "region", "--profile", v["AWS_PROFILE"])
                _temp["aws"] = {"AWS_ACCESS_KEY_ID": j["AccessKeyId"], "AWS_SECRET_ACCESS_KEY": j["SecretAccessKey"], "AWS_SESSION_TOKEN": j.get("SessionToken", ""), "AWS_REGION": reg}
            return _temp["aws"]
        if _env.get("AWS_SESSION_TOKEN") and _env.get("AWS_ACCESS_KEY_ID"):
            v["AWS_SESSION_TOKEN"] = _env["AWS_SESSION_TOKEN"]
    if service == "google" and not v.get("GOOGLE_API_KEY") and v.get("GOOGLE_CLOUD_PROJECT"):
        if _env.get("GOOGLE_ACCESS_TOKEN"):
            v["GOOGLE_ACCESS_TOKEN"] = _env["GOOGLE_ACCESS_TOKEN"]
        else:
            if "google" not in _temp:
                _temp["google"] = _run("google", "gcloud", "auth", "application-default", "print-access-token")
            v["GOOGLE_ACCESS_TOKEN"] = _temp["google"]
    return v


def expired():
    """期限切れのとき、次の呼び出しでログインから取り直す。"""
    _temp.clear()


def secrets():
    out = [v for t in _temp.values() for v in (t.values() if isinstance(t, dict) else [t])] + [_env[n] for n in TEMPORARY if n in _env]
    try:
        for s, d in SERVICES.items():
            out += [v for f in d["fields"] if f["secret"] and (v := values(s).get(f["env"]))]
    except MiseteError:
        pass
    return [v for v in out if len(v) > 5]


def save(service, new):
    if service not in SERVICES:
        raise MiseteError(f"知らないサービスです: {service}")
    names = {f["env"] for f in SERVICES[service]["fields"]}
    for k, v in new.items():
        if k not in names or not isinstance(v, str) or re.search(r"[\r\n\0]", v):
            raise MiseteError(f"接続の内容が正しくありません: {k}")
    if _broker:
        r = subprocess.run([*_broker, "set", service, "--stdin"], input=json.dumps(new), capture_output=True, text=True, encoding="utf8", timeout=30)
        if r.returncode:
            raise MiseteError(r.stderr.strip() or "接続を登録できませんでした")
        _env.update({k: v.strip() for k, v in new.items()})
    else:
        all_ = _read()
        d = {**all_.get(service, {}), **{k: v.strip() for k, v in new.items()}}
        all_[service] = {k: v for k, v in d.items() if v}
        f = store()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8") as w:
            json.dump({k: v for k, v in all_.items() if v}, w, ensure_ascii=False, indent=2)
        tmp.replace(f)
    _temp.clear()


def status():
    """画面に渡す情報。鍵そのものは決して返さない。"""
    out = {}
    for s, d in SERVICES.items():
        if _given and s not in _given:        # dev-harness が許していないサービス
            continue
        v = values(s)
        out[s] = {"permission": d["permission"], "fields": [
            {**f, "set": bool(v.get(f["env"])), "fixed": bool(_env.get(f["env"])) and not _broker, "value": "" if f["secret"] else v.get(f["env"], "")} for f in d["fields"]]}
    return out
