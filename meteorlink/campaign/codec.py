"""Codec: what the frames a night keeps are written in, as the Start form asks it for each camera.

    raw         the files of the camera driver, .bin or .binz (the default; nothing here is used)
    lossless    8-bit lossless: the 8 high bits of every pixel in an H.264 video, back bit for bit
    high        8-bit high quality: the same, a few gray levels away at most, several times smaller

The driver records as always. The encoder of the night (recording/encoder.py) then replaces each raw file, an event when
the night keeps its meteors only, a segment when it is recorded in full, by a video that was compared with it. THE LOW BITS
ARE THEN GONE. What Start sends: codec ("raw", "lossless", "high") and codec_speed (one of encode.SPEEDS); the plan holds

    "codec": {"quality": "lossless" or "high", "speed": ...}

which the night runner writes in the record of each launch. What cannot be encoded is refused by hand (refusal()), and
recorded raw, with why, by a scheduled evening. A machine too slow for the camera is never a refusal: nothing is lost, the
raw files wait. It is a warning, from what was measured here (measure()): real frames of the camera, taken from its preview,
encoded and compared in RAM as the encoder does, at each speed. Never while a camera records: a night comes first, and a
measure stops when one starts. What was measured is kept per camera in STATE_DIR/codec_speed.json.
"""

import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

from meteorlink.core import STATE_DIR, iso, read_json, write_json
from meteorlink.recording import encode, encoder, events, segz

RAW = "raw"
SPEED = "superfast"        # when Start gives none
NAMES = {"lossless": "8-bit lossless", "high": "8-bit high quality"}
MARGIN = 1.3               # a machine that encodes less than this many times the rate of the camera holds it with nothing to spare
SEGMENT_S = 120            # the length of a segment when Start gives none (the driver's)
FRAMES = 150               # encoded at each speed ...
FRAMES_LEAST = 25          # ... made of this many different ones at least, or of 2 s of them (a preview keeps the last seconds only)
FRAMES_BYTES = 400e6       # ... and of at most this many raw bytes, all in RAM
MOST_S = 240               # a measure is stopped after that long
KEPT = 32
PREFIX = "meteorlink-codec-"
RAM = "/dev/shm"           # (elsewhere than on Linux: the temporary folder of the system)
STORE = os.path.join(STATE_DIR, "codec_speed.json")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_LOCK = threading.Lock()
_JOB = {}                  # the measure that runs, or the last one: {"camera", "quality", "busy", "step", "error"}


# ---- what Start asks -------------------------------------------------------------------------------------------------- #

def asked(p):
    """What the form asks: (None, None) for the raw files, (the "codec" of the plan, None), (None, why not) when it cannot
    be read."""
    q = str(p.get("codec") or RAW).strip().lower()
    if q == RAW:
        return None, None
    if q not in encode.QUALITIES:
        return None, "codec: %s" % ", ".join([RAW] + list(encode.QUALITIES))
    speed = str(p.get("codec_speed") or SPEED).strip().lower()
    if speed not in encode.SPEEDS:
        return None, "speed of the codec: %s" % ", ".join(encode.SPEEDS)
    return {"quality": q, "speed": speed}, None


def refusal(pixel_format, features, full):
    """Why the frames of a night cannot be encoded, None when they can. pixel_format: None when it is not known (the
    encoder then leaves raw what it cannot encode); features: what the driver said it does; full: recorded in full."""
    why = encode.available()
    if why:
        return "8-bit video: %s. Choose Raw" % why
    if pixel_format and encode.refusal(pixel_format):
        return "8-bit video: %s. Choose Raw" % encode.refusal(pixel_format)
    if full and "segment_lines" not in (features or []):
        return "8-bit video: the driver of this camera does not announce its segments: nothing says which ones may be replaced. Choose Raw"
    return None


def pixel_format(manifest, settings):
    return (settings or {}).get("pixel_format") or (manifest.get("pixel_formats") or [None])[0]


def shape(manifest, settings, cam=None):
    """(pixel format, width, height, frames per second) the camera will give, as far as its settings and the camera say; None for
    what they do not (the size and the rate in the [[rates]] of a driver are an example, not the ones of this camera)."""
    out = [pixel_format(manifest, settings)]
    for k in ("width", "height", "fps"):
        v = None
        for src in (settings or {}, cam or {}):
            try:
                x = float(src.get(k) or 0)
            except (TypeError, ValueError):
                continue
            if x > 0 and math.isfinite(x):
                v = x
                break
        out.append(v)
    return tuple(out)


# ---- what is said before a night ---------------------------------------------------------------------------------------- #

def known(camera=None):
    """What was measured: {camera key: {"w", "h", "fmt", "fps", "speeds": {quality: {speed: {"fps", "kb", "t"}}}}}, or the one
    of a camera ({} when none)."""
    j = read_json(STORE)
    j = {k: v for k, v in j.items() if isinstance(v, dict) and isinstance(v.get("speeds"), dict)} if isinstance(j, dict) else {}
    return j if camera is None else j.get(camera) or {}


def measured(k, codec, want):
    """What was measured of this codec for frames like those of the night (want: shape()), None otherwise."""
    m = ((k.get("speeds") or {}).get(codec["quality"]) or {}).get(codec["speed"])
    if not isinstance(m, dict) or not all(isinstance(m.get(x), (int, float)) and m[x] > 0 for x in ("fps", "kb")):
        return None
    same = all(b is None or a == b for a, b in zip((k.get("fmt"), k.get("w"), k.get("h")), want[:3]))
    return m if same else None


def pace(m, fps):
    """"ok", "tight" (it holds the rate with nothing to spare), "slow"."""
    return "slow" if m["fps"] < fps else "tight" if m["fps"] < MARGIN * fps else "ok"


def rate_left(rate_gb_h, m, fps):
    """GB per hour that stay on the disk while the night records in full: the videos of what is encoded, the raw files of
    what is not yet."""
    done = min(1.0, m["fps"] / fps)
    return rate_gb_h * (1.0 - done) + done * m["kb"] * 1e3 * fps * 3600 / 1e9


def say(codec, full, k, want, rate_gb_h=None, hours=None, segment_s=None, keep_gb=None):
    """The checks of a night whose frames are encoded, once refusal() found nothing: [(name, level, what)]."""
    name = "Codec: %s, %s" % (NAMES[codec["quality"]], codec["speed"])
    gone = "the raw files are REMOVED once their video was compared with them: 8 bits stay, the low bits cannot be brought back"
    if not full:
        return [(name, "ok", "each event kept is encoded after it is written; %s" % gone)]
    out = [(name, "ok", "each segment is encoded during the night; %s" % gone)]
    fps, m = want[3] or k.get("fps"), measured(k, codec, want)
    if not m or not fps:
        out.append(("Codec: speed", "warn", "not measured for this camera as it is set (Start, Measure the encoder). A machine that is too slow "
                    "loses nothing: the raw files wait on the disk, take their room, and are encoded after the night"))
    else:
        p = pace(m, fps)
        txt = "%.0f frames/s measured here with nothing else running, on frames of %s x %s; the camera gives %.0f" % (m["fps"], k.get("w"), k.get("h"), fps)
        if p == "slow":
            txt += ": TOO SLOW. Nothing is lost, the raw files wait on the disk"
            if hours:
                late = hours * (fps / m["fps"] - 1.0)
                txt += "; after %.1f h the encoder needs %.1f h more" % (hours, late)
                if rate_gb_h:
                    txt += ", and about %.0f GB of raw files wait" % (hours * rate_gb_h * (1.0 - m["fps"] / fps))
            quick = [s for s in encode.SPEEDS if (x := measured(k, dict(codec, speed=s), want)) and pace(x, fps) != "slow"]
            txt += ". %s" % ("It holds with %s" % " or ".join(quick) if quick else "A faster speed takes less time" if codec["speed"] != encode.SPEEDS[0] else "The other codec may hold")
        elif p == "tight":
            txt += ": it just holds. The detection and the driver take their part of the processor: it may fall behind, and nothing is lost then"
        out.append(("Codec: speed", "ok" if p == "ok" else "warn", txt))
    if rate_gb_h and keep_gb is not None:
        seg = rate_gb_h * (segment_s or SEGMENT_S) / 3600.0
        # (the driver looks at the room when it opens a segment: it stops with one segment less than what is kept, and the
        # encoder needs the room of a video then, a quarter of the raw file when none was made: encoder.FIRST_SHARE)
        if keep_gb < (1 + encoder.FIRST_SHARE) * seg + 0.3:
            out.append(("Codec: room", "warn", "%.0f GB are kept free on the disk, and a raw segment takes %.0f GB: on a disk that fills, the encoder and the "
                        "recording could wait for each other's room. Keep more free, or make the segments shorter" % (keep_gb, seg)))
    return out


# ---- the measure -------------------------------------------------------------------------------------------------------- #

def recording():
    from meteorlink.campaign.night import current_nights
    return any(n["running"] for n, _, _ in current_nights())


def state():
    """GET /api/codec/measure: the measure that runs or the last one, and what was measured of each camera."""
    return dict(_JOB, busy=bool(_JOB.get("busy")), known=known())


def measure(p):
    """POST /api/codec/measure {camera, quality}: starts the measure of a codec at each speed, on the frames the preview of
    this camera gives now. 200 once they are taken (the preview may be stopped then); state() says the rest."""
    camera, q = p.get("camera"), p.get("quality")
    if not isinstance(camera, str) or not camera or q not in encode.QUALITIES:
        return 400, {"error": "camera, quality: %s" % ", ".join(encode.QUALITIES)}
    why = encode.available()
    if why:
        return 409, {"error": why}
    if recording():
        return 409, {"error": "a camera records: the encoder is measured when none does (it takes every core for half a minute)"}
    if not _LOCK.acquire(blocking=False):
        return 409, {"error": "a measure of the encoder runs already"}
    folder, started = None, False
    try:
        from meteorlink.campaign import live
        try:
            got = live.newest_frames(camera, FRAMES, FRAMES_BYTES)
        except LookupError as e:
            return 409, {"error": str(e), "idle": True}
        except ValueError as e:
            return 409, {"error": str(e), "wait": True}
        why = encode.refusal(got["fmt"])
        if why:
            return 409, {"error": why}
        need = max(2, min(FRAMES_LEAST, int(2 * got["fps"]), int(FRAMES_BYTES // len(got["frames"][0]))))
        if len(got["frames"]) < need:
            return 409, {"error": "%d frames so far, %d needed" % (len(got["frames"]), need), "wait": True}
        sweep()
        folder = tempfile.mkdtemp(prefix="%s%d-" % (PREFIX, os.getpid()), dir=RAM if os.access(RAM, os.W_OK) else None)
        path = _segment(folder, got)
        _JOB.clear()
        _JOB.update(camera=camera, quality=q, busy=True, step="", error=None)
        n = len(got.pop("frames"))   # (hundreds of MB: they are in the segment now)
        threading.Thread(target=_work, args=(folder, path, camera, q, got), daemon=True, name="codec-measure").start()
        started = True
        return 200, {"ok": True, "frames": n}
    except (OSError, segz.SegzError) as e:
        return 500, {"error": "the frames could not be written in RAM: %s" % e}
    finally:
        if not started:
            if folder:
                shutil.rmtree(folder, ignore_errors=True)
            _LOCK.release()


def sweep():
    """Removes what a measure left in RAM when Campaign was stopped under it (called when it starts, and before a measure)."""
    try:
        for name in os.listdir(RAM):
            p, pid = os.path.join(RAM, name), name[len(PREFIX):].partition("-")[0]
            if not name.startswith(PREFIX) or not pid.isdigit() or os.path.islink(p) or os.stat(p).st_uid != os.getuid():
                continue
            try:
                os.kill(int(pid), 0)   # (the program that made it lives: it removes it itself, unless its number was given again)
                left = time.time() - os.stat(p).st_mtime > 2 * MOST_S
            except ProcessLookupError:
                left = True
            if left:
                shutil.rmtree(p, ignore_errors=True)
    except (OSError, OverflowError):
        pass


def _segment(folder, got):
    """A closed segment, as a driver writes it, made of these frames there and back until there are enough."""
    fr, fb = got["frames"], len(got["frames"][0])
    n = max(2, min(FRAMES, int(FRAMES_BYTES // fb)))
    there = list(range(len(fr))) + list(range(len(fr) - 2, 0, -1))
    path = os.path.join(folder, "seg_20260101_000000.000000" + segz.EXT)
    w = segz.Writer(path, got["w"], got["h"], got["fmt"], fb, codec="zstd" if segz.codec_available(segz.CODEC_ZSTD)[0] else "none")
    try:
        for k in range(n):
            w.write(fr[there[k % len(there)]])
    finally:
        w.close()
    with open(segz.csv_path(path), "wb") as f:
        f.write(events.CSV_HEADER)
        for k in range(n):
            s, us = divmod(int(k * 1e6 / got["fps"]), 10 ** 6)
            f.write(b"20260101_00%02d%02d.%06d,%d,OK,%d,%d\n" % (s // 60 % 60, s % 60, us, k, k, k))
    return path


def _work(folder, path, camera, q, got):
    """The measure itself, in a process of its own: as the encoder of a night, not in the threads of the page."""
    proc, res = None, {}
    try:
        cmd = [sys.executable, "-B", "-m", "meteorlink.recording.encode", path, q, "--fps", "%g" % got["fps"], "--with-parent", str(os.getpid())] + list(encode.SPEEDS)
        proc = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        over = threading.Event()

        def guard():
            t0 = time.monotonic()
            while not over.wait(1.0):
                try:
                    why = "stopped: it took too long" if time.monotonic() - t0 > MOST_S else "stopped: a night started" if recording() else None
                except Exception as e:   # noqa: BLE001 (nothing says that no night starts)
                    why = "stopped: whether a night records cannot be told (%s)" % e
                if why:
                    _JOB["error"] = why
                    _kill(proc)
                    return
        g = threading.Thread(target=guard, daemon=True)
        g.start()
        try:
            for line in proc.stdout:
                x = json.loads(line)
                if x.get("start"):
                    _JOB["step"] = x["start"]
                elif x.get("speed"):
                    res[x["speed"]] = {"fps": round(x["frames"] / max(x["seconds"], 0.01), 1), "kb": round(x["bytes"] / x["frames"] / 1e3, 1), "t": iso(time.time())}
                    _keep(camera, q, got, res)
            err = proc.stderr.read()
            rc = proc.wait()
        finally:
            over.set()
            g.join()
        if rc and not _JOB.get("error"):
            _JOB["error"] = " ".join(err.split())[-300:] or "the encoder ended with %d" % rc
    except Exception as e:   # noqa: BLE001 (said on the page)
        _JOB["error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        if proc is not None:
            _kill(proc)
            proc.wait()
            proc.stdout.close()
            proc.stderr.close()
        shutil.rmtree(folder, ignore_errors=True)
        _JOB.update(busy=False, step="")
        _LOCK.release()


def _kill(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)   # (its session: the ffmpeg it runs too)
    except OSError:
        pass


def _keep(camera, q, got, res):
    """What was measured so far, in the store: with what was measured before of the same frames, else in its place."""
    j = known()
    old = j.pop(camera, {})
    new = {"w": got["w"], "h": got["h"], "fmt": got["fmt"], "fps": got["fps"], "real": got["real"]}
    speeds = old.get("speeds", {}) if all(old.get(k) == new[k] for k in ("w", "h", "fmt")) else {}
    j[camera] = dict(new, speeds=dict(speeds, **{q: dict(speeds.get(q) or {}, **res)}))
    while len(j) > KEPT:
        j.pop(next(iter(j)))
    write_json(STORE, j)
