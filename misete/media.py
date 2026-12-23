"""ffmpeg まわり: 素材の取り込み、動きの解析、音声の読み込み。"""
import json, re, shutil, subprocess, uuid, wave
from pathlib import Path
import cv2
import numpy as np
from . import MiseteError

FPS = 30
IMG = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
VID = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v", ".gif"}
SR = 48000


def ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(args, **kw):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
                       capture_output=True, **kw)
    if r.returncode:
        raise MiseteError("ffmpeg の処理に失敗しました: " + r.stderr.decode("utf8", "replace")[-600:])
    return r.stdout


def make_proxy(path: Path):
    """編集画面用の軽い映像。全コマが独立しているので、どこへ飛んでも速い。"""
    run(["-i", path, "-an", "-vf", "scale=960:-2", "-c:v", "mjpeg", "-q:v", "4", path.with_suffix(".proxy.avi")])


def video_info(path):
    c = cv2.VideoCapture(str(path))
    n, w, h = (int(c.get(k)) for k in (cv2.CAP_PROP_FRAME_COUNT, cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT))
    c.release()
    if n < 1 or w < 1:
        raise MiseteError(f"映像として読み込めません: {Path(path).name}")
    return {"dur": n / FPS, "w": w, "h": h}


def active_spans(path, extra=(), pad=0.12):
    """画面が動いている区間 [[start, end], ...]。文字カーソルの点滅は無視する。"""
    W, H, R = 480, 270, 10
    p = subprocess.Popen([ffmpeg(), "-loglevel", "error", "-i", str(path), "-an", "-vf",
                          f"fps={R},scale={W}:{H}", "-pix_fmt", "gray", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    prev, i, act = None, 0, []
    while True:
        b = p.stdout.read(W * H)
        if len(b) < W * H:
            break
        g = np.frombuffer(b, np.uint8).reshape(H, W)
        if prev is not None:
            m = (cv2.absdiff(g, prev) > 20).astype(np.uint8)
            if m.any():
                _, _, w, h = cv2.boundingRect(m)
                if not (w <= 2 and h <= 16):
                    act.append(((i - 1) / R, (i + 1) / R))
        prev = g
        i += 1
    p.wait()
    spans = sorted([(max(0, a - pad), b + pad) for a, b in act] + [tuple(e) for e in extra])
    out = []
    for a, b in spans:
        if out and a <= out[-1][1] + 0.05:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [[round(a, 3), round(b, 3)] for a, b in out]


def cut_still(t0, t1, spans, max_still=0.7, keep=0.3):
    """[t0, t1] から、動きのない時間が max_still 秒を超える部分を落とした区間の一覧。"""
    out, cur = [], t0
    inside = [(max(a, t0), min(b, t1)) for a, b in spans if b > t0 and a < t1]
    for a, b in inside + [(t1, t1)]:
        if a - cur > max_still:
            if out and out[-1][1] >= cur - 1e-6:
                out[-1][1] = cur + keep
            else:
                out.append([cur, cur + keep])
            start = a
        else:
            start = cur
        if b > start:
            if out and out[-1][1] >= start - 1e-6:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([start, b])
        cur = max(cur, b)
    return [[round(a, 3), round(b, 3)] for a, b in out if b - a > 1 / FPS]


def ingest(src, pdir: Path, name=None):
    """画像・動画をプロジェクトに取り込み、(id, 情報) を返す。"""
    src, ext = Path(src), Path(name or src).suffix.lower()
    if not src.is_file():
        raise MiseteError(f"素材が見つかりません: {src}")
    mid = re.sub(r"[^\w-]", "_", Path(name or src).stem)[:40] + "_" + uuid.uuid4().hex[:4]
    (pdir / "media").mkdir(parents=True, exist_ok=True)
    if ext in IMG:
        im = cv2.imdecode(np.fromfile(src, np.uint8), cv2.IMREAD_UNCHANGED)
        if im is None:
            raise MiseteError(f"画像として読み込めません: {src.name}")
        dst = pdir / "media" / f"{mid}.png"
        dst.write_bytes(cv2.imencode(".png", im)[1].tobytes())
        return mid, {"kind": "image", "path": f"media/{dst.name}", "w": im.shape[1], "h": im.shape[0]}
    if ext in VID:
        dst = pdir / "media" / f"{mid}.mp4"
        run(["-i", src, "-an", "-vf", f"fps={FPS},scale='min(1920,iw)':-2", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "16", "-g", "15", "-pix_fmt", "yuv420p", dst])
        info = {"kind": "video", "path": f"media/{dst.name}", **video_info(dst)}
        wav = dst.with_suffix(".wav")
        try:
            run(["-i", src, "-vn", "-ac", "1", "-ar", SR, wav])
            info["audio"] = f"media/{wav.name}"
        except MiseteError:
            wav.unlink(missing_ok=True)  # 音声トラックなし
        make_proxy(dst)
        info["active"] = active_spans(dst)
        return mid, info
    raise MiseteError(f"対応していない形式です: {ext or src.name}(動画: mp4/webm/mov など、画像: png/jpg など)")


def load_audio(path):
    """任意の音声を 48kHz モノラル float32 で読む。"""
    return np.frombuffer(run(["-i", path, "-ac", "1", "-ar", SR, "-f", "f32le", "-"]), np.float32).copy()


def write_wav(path, x, sr=SR):
    x = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1 if x.ndim == 1 else x.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(x.tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
        return x.reshape(-1, w.getnchannels()).mean(1), w.getframerate()


def save_json(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), "utf8")
    tmp.replace(path)
