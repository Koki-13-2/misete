"""自動カット・音声エンジン連携・手持ち動画の取り込みの確認。 python tests/test_core.py"""
import io, json, subprocess, tempfile, threading, wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from misete import MiseteError, build, media, model, render, tts

# 自動カット
assert media.cut_still(0, 10, [[1, 2], [6, 7]]) == [[0, .3], [1, 2.3], [6, 7.3]]
assert media.cut_still(0, 3, []) == [[0, .3]]
assert media.cut_still(5, 6, [[5.2, 5.9]]) == [[5, 6]]
# 読みと文の分割
assert tts.show_text("{行間|ぎょうかん}を読む") == "行間を読む" and tts.read_text("{行間|ぎょうかん}を読む") == "ぎょうかんを読む"
assert tts.sentences("始めます。次は?最後!") == ["始めます。", "次は?", "最後!"]
assert tts.sentences("本当\uff01そう\uff1fはい") == ["本当\uff01", "そう\uff1f", "はい"]
seen = []


class V(BaseHTTPRequestHandler):          # VOICEVOX の公開仕様に合わせた模擬サーバー
    def log_message(self, *a): pass
    def do_POST(self):
        b = self.rfile.read(int(self.headers.get("Content-Length") or 0)); seen.append((self.path, b))
        if self.path.startswith("/audio_query"):
            mo = lambda c, cl, v, vl: {"text": "x", "consonant": c, "consonant_length": cl, "vowel": v, "vowel_length": vl, "pitch": 5.0}
            r = json.dumps({"accent_phrases": [{"moras": [mo("k", .05, "o", .1), mo(None, None, "N", .1), mo("m", .06, "a", .12)], "accent": 1, "pause_mora": None, "is_interrogative": False}],
                            "speedScale": 1, "pitchScale": 0, "intonationScale": 1, "volumeScale": 1, "prePhonemeLength": .1, "postPhonemeLength": .1, "outputSamplingRate": 24000, "outputStereo": False}).encode()
        else:
            f = io.BytesIO(); w = wave.open(f, "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(b"\x10\x20" * 12000); w.close(); r = f.getvalue()
        self.send_response(200); self.send_header("Content-Length", str(len(r))); self.end_headers(); self.wfile.write(r)


s = HTTPServer(("127.0.0.1", 0), V); threading.Thread(target=s.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    r = tts.synth({"text": "こんま。"}, {"voice": {"engine": "voicevox", "speaker": 3, "speed": 1.0, "url": f"http://127.0.0.1:{s.server_port}"}}, td)
    assert abs(r["dur"] - .5) < .01 and [m[1] for m in r["mouth"]] == ["o", "n", "n", "a", "n"], r
    assert "speaker=3" in seen[0][0] and json.loads(seen[1][1])["speedScale"] == 1
    try: tts.synth({"text": "あ"}, {"voice": {"engine": "voicevox", "url": "http://127.0.0.1:9"}}, td); assert 0
    except MiseteError as e: assert "起動してください" in str(e)
    # 手持ち動画: 3秒動く → 5秒静止 → 2秒動く。音声つきは勝手に切らない
    v = td / "a.mp4"
    subprocess.run([media.ffmpeg(), "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=3,tpad=stop_mode=clone:stop_duration=5", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=2", "-filter_complex", "concat=n=2:v=1", str(v)], check=True)
    d, p = build.import_video([v], td / "p")
    c = p["scenes"][0]["clips"]; L = sum(map(model.clip_len, c)); assert len(c) == 2 and 5 < L < 5.8, (L, c)
    va = td / "b.mp4"; subprocess.run([media.ffmpeg(), "-loglevel", "error", "-y", "-i", str(v), "-f", "lavfi", "-i", "sine=d=10", "-shortest", str(va)], check=True)
    d, p = build.import_video([va], td / "q"); assert len(p["scenes"][0]["clips"]) == 1 and p["media"][p["scenes"][0]["clips"][0]["media"]]["audio"]
    r = render.render(p, d, height=270); i = media.video_info(r["out"]); assert abs(i["dur"] - p["scenes"][0]["clips"][0]["out"]) < .2
print("OK")
