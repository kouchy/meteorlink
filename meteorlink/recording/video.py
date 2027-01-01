"""A video of frames a..b of a night, as the viewer shows them: 8 bits with the display settings of the page (gain,
black and white levels, curve), cropped and reduced if asked, encoded by ffmpeg in H.264 in an MP4 file (played by
every browser, phone and presentation program). Shared by MeteorLink Campaign and MeteorLink Catalog.

ffmpeg is a program apart, found on the PATH: without it there is no video (available() is None) and the pages do not
offer one. It gets its frames on its standard input (raw 8-bit gray) and its options as a list, never through a
shell. The levels are taken once, on the middle frame, and kept for every frame (levels found again on each frame
would make the sky flicker).

A video is for looking and showing, not for measuring: the data are the frames of the session (the extracts in
.bin, .binz or FITS); its first frame and the UTC time of it are written in the metadata of the file.
"""

import os
import shutil
import subprocess
import tempfile
import threading
import time

from meteorlink.recording.frames import frame_to_hi_lo, to_display

MAX_FRAMES = 1500             # one minute at 25 fps
MAX_PIXELS = 1920 * 1200      # of one frame of the video, once cropped and reduced
FRAME_MOST_S = 2.0            # ... or that much per frame, for a long one
TIMEOUT_S = 300               # ffmpeg is stopped beyond (a video of a minute takes a few seconds)
STRETCHES = ("linear", "sqrt", "log")
_ENC = {}                     # ffmpeg path -> the encoder it has (cached: asking costs a process)


class VideoError(ValueError):
    """A video that cannot be made as asked: the reason is for the visitor."""



def utc_text(t):
    """A time to the millisecond, "YYYY-MM-DD HH:MM:SS.mmm" (rounded once: 40.9996 s is 41.000), "?" when unknown."""
    if not isinstance(t, (int, float)) or t != t or t in (float("inf"), float("-inf")):
        return "?"
    ms = round(t * 1000)
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ms // 1000)) + ".%03d" % (ms % 1000)

def ffmpeg():
    """The path of ffmpeg, None when there is none (MeteorLink then offers no video)."""
    return shutil.which("ffmpeg")


def encoder(path):
    """libx264 (H.264) when this ffmpeg has it, else mpeg4 (MPEG-4 part 2, older players): both in MP4."""
    if path not in _ENC:
        try:
            out = subprocess.run([path, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            return None   # (a machine too busy to answer: asked again the next time)
        _ENC[path] = "libx264" if " libx264 " in out else "mpeg4" if " mpeg4 " in out else None
    return _ENC[path]


def available():
    """'H.264' or 'MPEG-4' when a video can be made here, None otherwise."""
    p = ffmpeg()
    e = encoder(p) if p else None
    return {"libx264": "H.264", "mpeg4": "MPEG-4"}.get(e)


def hevc(path=None):
    """Whether this ffmpeg makes H.265 (libx265) too: smaller, longer to make, and not read everywhere."""
    path = path or ffmpeg()
    if path and ("hevc", path) not in _ENC:
        try:
            _ENC["hevc", path] = " libx265 " in subprocess.run([path, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20, check=True).stdout
        except (OSError, subprocess.SubprocessError):
            return False   # (asked again the next time)
    return bool(path) and _ENC["hevc", path]


def settings(q):
    """The display settings of a request (the query of /api/replay/frame.png), checked: gain 0..4, levels 0..255,
    auto, curve, reduction 1..8, crop x y w h (all four, or none), speed 0.05..1."""
    one = lambda k, d: (q.get(k) or [d])[0] if isinstance(q.get(k, [d]), list) else q.get(k, d)
    try:
        s = {"gain": int(one("gain", "0")), "black": float(one("black", "0")), "white": float(one("white", "255")),
             "auto": one("auto", "1") == "1", "stretch": one("stretch", "linear"), "scale": int(one("scale", "1")),
             "speed": float(one("speed", "1"))}
        crop = [one(k, "") for k in ("x", "y", "w", "h")]
        s["crop"] = [int(v) for v in crop] if all(crop) else None
    except (TypeError, ValueError):
        raise VideoError("bad parameter")
    if not (0 <= s["gain"] <= 4 and 0 <= s["black"] <= 255 and 0 <= s["white"] <= 255 and 1 <= s["scale"] <= 8
            and 0.05 <= s["speed"] <= 1 and s["stretch"] in STRETCHES):
        raise VideoError("bad parameter")
    if any(crop) and not s["crop"]:
        raise VideoError("a crop needs x, y, w and h")
    return s


def plan(night, a, b, s, most=MAX_FRAMES):
    """(first, last, width, height of the video, crop in pixels of the camera) for frames a..b with settings s; what
    make() would refuse is refused here. most: frames at most, None for no limit."""
    total = night.total
    if not total:
        raise VideoError("no frame in this session")
    a, b = max(0, a), min(total - 1, b)
    if b < a:
        raise VideoError("no frame between these two")
    if most is not None and b - a + 1 > most:
        raise VideoError("%d frames: at most %d in one video (%d s at 25 fps)" % (b - a + 1, most, most // 25))
    _, meta = night.frame(a)
    W, H = meta["w"], meta["h"]
    x, y, w, h = s["crop"] or (0, 0, W, H)
    if not (0 <= x < W and 0 <= y < H and w >= 16 and h >= 16 and x + w <= W and y + h <= H):
        raise VideoError("the crop is not inside the image")
    f = s["scale"]
    vw, vh = (w // f) & ~1, (h // f) & ~1   # even: what the encoders of MP4 take
    if vw < 16 or vh < 16:
        raise VideoError("the video would be smaller than 16 pixels")
    if vw * vh > MAX_PIXELS:
        raise VideoError("%dx%d pixels: at most %d in one frame of a video (crop or reduce it)" % (vw, vh, MAX_PIXELS))
    return a, b, vw, vh, (x, y, w, h)


# H.265: 3 times smaller than the H.264 of a video to keep, 4 times as long; the faintest meteors lose up to a quarter of their light (three
# meteors of a real night: as faithful, it would be as large). hvc1: the players of Apple ask for it
HEVC = ["-c:v", "libx265", "-preset", "superfast", "-crf", "20", "-x265-params", "log-level=none:pools=2:early-skip=0:rskip=0", "-tag:v", "hvc1"]
LIGHT_CRF = 24   # a clip to look at: 3 times smaller than a video to keep, and the faint stars still seen (measured on a real night)


def fps_of(night):
    """The frames per second a night was recorded at."""
    return (night.segs[0].fps if getattr(night, "segs", None) else None) or 25.0


def make(night, a, b, s, out, about=None, say=None, objs=None, show_time=False, light=False, most=MAX_FRAMES, h265=False):
    """Write the MP4 of frames a..b (settings s, from settings()) to the file out. about: {title, comment, ...}
    written in its metadata. objs: the objects drawn over the frames (overlay.objects), show_time: the UTC time of
    each frame written in a corner (both need numpy; the frames then go to ffmpeg in colour). light: for a clip
    (clips.py), smaller, without the grain of the sky. h265: in H.265, not H.264 (hevc()). say(done, total): how
    far it went. Returns what it is: frames, size, fps, levels, codec, seconds."""
    drawn = bool(objs) or show_time
    path = ffmpeg()
    enc = encoder(path) if path else None
    if not enc:
        raise VideoError("no video on this server: ffmpeg is not installed")
    if h265:
        if not hevc(path):
            raise VideoError("no H.265 on this machine: its ffmpeg has no libx265")
        enc = "libx265"
    a, b, vw, vh, (x, y, w, h) = plan(night, a, b, s, most)
    f = s["scale"]
    data, meta = night.frame((a + b) // 2)   # the levels of the middle frame, for every frame
    hi, lo = frame_to_hi_lo(data, meta["w"], meta["h"], meta["fmt"])
    _, st = to_display(hi, lo, s["gain"], s["black"], s["white"], s["auto"], s["stretch"])
    black, white = st["black"], st["white"]
    fps = round(fps_of(night) * s["speed"], 3)
    if drawn:
        import numpy as np
        from meteorlink.recording import overlay
    cmd = [path, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24" if drawn else "gray", "-s", "%dx%d" % (vw, vh),
           "-r", "%g" % fps, "-i", "pipe:0", "-an"]
    cmd += HEVC if h265 else (["-c:v", "libx264", "-preset", "veryfast", "-crf", "%d" % (LIGHT_CRF if light else 20)] + ([] if light else ["-tune", "grain"]) if enc == "libx264"
            else ["-c:v", "mpeg4", "-q:v", "5" if light else "2"])
    cmd += ["-threads", "2", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]   # two cores: the night comes first
    for k, v in (about or {}).items():
        cmd += ["-metadata", "%s=%s" % (k, str(v).replace("\n", " ")[:300])]
    cmd += ["-f", "mp4", out]
    errf = tempfile.TemporaryFile()   # what ffmpeg says, in a file: never a pipe it could fill while frames are written
    nice = shutil.which("nice")   # niced: on the acquisition machine the camera and FMDT come first (a program, not a
    if nice:                      # preexec_fn: not safe in a server with threads)
        cmd = [nice, "-n", "10"] + cmd
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errf)
    except BaseException:
        errf.close()
        raise
    timer = threading.Timer(TIMEOUT_S if most is not None and not h265 else max(TIMEOUT_S, FRAME_MOST_S * (b - a + 1)), proc.kill)
    timer.daemon = True
    timer.start()
    W = meta["w"]
    try:
        for g in range(a, b + 1):
            data, m = night.frame(g)
            if (m["w"], m["h"]) != (meta["w"], meta["h"]):
                raise VideoError("the frames change size within these frames")
            hi, lo = frame_to_hi_lo(data, m["w"], m["h"], m["fmt"])
            img, _ = to_display(hi, lo, s["gain"], black, white, False, s["stretch"])
            if (x, y, w, h) != (0, 0, W, m["h"]) or f > 1:
                rows = [img[r * W + x:r * W + x + w:f][:vw] for r in range(y, y + h, f)][:vh]
                img = b"".join(rows)
            elif w != vw or h != vh:   # odd sizes: one column or row less
                img = b"".join(img[r * W:r * W + vw] for r in range(vh))
            if drawn:
                rgb = np.repeat(np.frombuffer(img, np.uint8).reshape(vh, vw, 1), 3, axis=2)
                overlay.draw(rgb, g, objs or [], (x, y), f, (utc_text(m.get("utc")) + " UTC") if show_time else None)
                img = rgb.tobytes()
            proc.stdin.write(img)
            if say and (g - a) % 5 == 0:
                say(g - a, b - a + 1)
        proc.stdin.close()
        while True:   # (the end of a long one is written again, for minutes: who asked may stop it)
            try:
                rc = proc.wait(0.5)
                break
            except subprocess.TimeoutExpired:
                if say:
                    say(b - a + 1, b - a + 1)
    except BrokenPipeError:
        rc = proc.wait()
    except BaseException:
        proc.kill()
        proc.wait()
        errf.close()
        raise
    finally:
        timer.cancel()
    with errf:
        errf.seek(max(0, errf.seek(0, 2) - 65536))   # its last words
        err = errf.read().decode("utf-8", "replace")
    if rc != 0:
        raise RuntimeError("ffmpeg ended with %d: %s" % (rc, err.strip()[-300:]))
    return {"first": a, "last": b, "frames": b - a + 1, "width": vw, "height": vh, "fps": fps, "codec": enc,
            "black": black, "white": white, "bytes": os.path.getsize(out)}
