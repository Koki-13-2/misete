"""書き出しと、確認用の静止画一覧。"""
import subprocess, tempfile, time
from pathlib import Path
import cv2
import numpy as np
from . import MiseteError
from .audio import write_mix
from .compose import Composer
from .media import FPS, ffmpeg
from .model import srt, timing
from .tts import credit


def render(p, pdir, out=None, size=None, height=None, progress=None):
    """height: 仕上がりの縦の画素数 (下書きなら 540 など)。size: (幅, 高さ) を変えて書き出す。"""
    pdir = Path(pdir)
    if not p["scenes"]:
        raise MiseteError("場面が1つもありません")
    if size:
        p = {**p, "width": size[0], "height": size[1]}
    tm = timing(p, pdir)
    cp = Composer(p, tm, pdir, height)
    out = Path(out) if out else pdir / "out" / "movie.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    n = int(round(tm["dur"] * FPS))
    t0 = time.time()
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "mix.wav"
        write_mix(p, tm, pdir, wav)
        log = open(Path(td) / "log", "w+b")
        ff = subprocess.Popen(
            [ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{cp.w}x{cp.h}", "-r", str(FPS), "-i", "-",
             "-i", str(wav), "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
             "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
             "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "192k", "-shortest",
             "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE, stderr=log)
        try:
            for i in range(n):
                ff.stdin.write(cp.frame(i / FPS).data)
                if progress and i % 10 == 0:
                    progress(i / n)
            ff.stdin.close()
        except BrokenPipeError:
            pass
        if ff.wait():
            log.seek(0)
            raise MiseteError("書き出しに失敗しました: " + log.read().decode("utf8", "replace")[-500:])
        log.close()
    out.with_suffix(".srt").write_text(srt(p, tm), "utf8")
    ch = [f"{int(l['start'] // 60)}:{int(l['start'] % 60):02} {s['name']}" for s, l in zip(p["scenes"], tm["scenes"])]
    cr = credit(p["voice"]) if any(l["voices"] for l in tm["scenes"]) else ""
    out.with_suffix(".txt").write_text("\n".join([p["title"], "", *ch, "", cr]).strip() + "\n", "utf8")
    if progress:
        progress(1)
    return {"out": str(out), "dur": tm["dur"], "sec": round(time.time() - t0, 1), "credit": cr}


def stills(p, pdir, out=None, times=None, cols=3):
    """見どころの瞬間を1枚に並べる。AI が仕上がりを目で確かめるためのもの。"""
    pdir = Path(pdir)
    tm = timing(p, pdir)
    cp = Composer(p, tm, pdir, 540 if p["width"] >= p["height"] else 960)
    if not times:
        times = []
        for s, l in zip(p["scenes"], tm["scenes"]):
            ts = [x["start"] + min(0.8, x["dur"] / 2) for k in ("marks", "telops", "zooms", "inserts") for x in s[k]] + [l["dur"] * 0.6]
            got = []
            for t in sorted(ts):
                if t < l["dur"] and (not got or t - got[-1] > 1.0):
                    got.append(t)
            times += [l["start"] + t for t in got]
    ims = []
    for t in times:
        im = cp.frame(t)[..., :3].copy()
        cv2.rectangle(im, (0, 0), (92, 26), (0, 0, 0), -1)
        cv2.putText(im, f"{t:.1f}s", (6, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1, cv2.LINE_AA)
        ims.append(im)
    while len(ims) % cols:
        ims.append(np.full_like(ims[0], 40))
    sheet = np.vstack([np.hstack(ims[i:i + cols]) for i in range(0, len(ims), cols)])
    out = Path(out) if out else pdir / "out" / "stills.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(cv2.imencode(".jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
    return str(out), times
