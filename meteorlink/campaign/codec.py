"""Codec: what the frames a night keeps are written in, as the Start form asks it for each camera.

    raw         the files of the camera driver, .bin or .binz (the default; nothing here is used)
    lossless    8-bit lossless: the 8 high bits of every pixel in an H.264 video, back bit for bit
    high        8-bit high quality: the same, a few gray levels away at most, several times smaller
    ...         the other names of encode.QUALITIES: H.264, H.265 or FFV1, on 8, 10 or 12 bits

The driver records as always. The encoder of the night (recording/encoder.py) then replaces each raw file, an event when
the night keeps its meteors only, a segment when it is recorded in full, by a video that was compared with it. THE LOW BITS
ARE THEN GONE (on 12 bits, of a camera of 12, none is). What Start sends: codec ("raw" or one of encode.QUALITIES) and codec_speed (one of encode.speeds(quality)); the plan holds

    "codec": {"quality": one of encode.QUALITIES, "speed": ...}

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
from meteorlink.recording import encode, encoder, events, launches, layout, segz

RAW = "raw"
SPEED = "superfast"        # when Start gives none
MARGIN = 2.0               # with the camera and the detection beside it the encoder does about half of what was measured alone
                           # (Raspberry Pi 5, 2048 x 1536, high, superfast: 12 frames/s before the night, 6.6 during it)
SEGMENT_S = 120            # the length of a segment when Start gives none (the driver's)
FRAMES = 150               # encoded at each speed ...
FRAMES_SLOW = 50           # ... by libx265, several times slower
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
    offered = encode.speeds(q)
    speed = str(p.get("codec_speed") or SPEED).strip().lower() if len(offered) > 1 else offered[0]   # (some have one only)
    if speed not in offered:
        return None, "speed of the codec: %s" % ", ".join(offered)
    return {"quality": q, "speed": speed}, None


def qualities():
    """What the form offers: {name: {"codec", "bits", "lossless", "speeds", "why" (why this machine cannot, None when it can)}}."""
    return {k: {"codec": encode.CODECS[q.codec], "bits": q.bits, "lossless": q.lossless, "speeds": list(encode.speeds(k)), "why": encode.lacks(k)}
            for k, q in encode.QUALITIES.items()}


def refusal(pixel_format, features, full, codec=None):
    """Why the frames of a night cannot be encoded, None when they can. pixel_format: None when it is not known (the
    encoder then leaves raw what it cannot encode); features: what the driver said it does; full: recorded in full; codec:
    what is asked ("codec" of the plan)."""
    q = (codec or {}).get("quality")
    why = encode.available()
    if why:
        return "video: %s. Choose Raw" % why
    why = encode.lacks(q) if q else None
    if why:
        return "video: %s. Choose Raw, or another codec" % why
    why = encode.refusal(pixel_format, q) if pixel_format else None
    if why:
        return "video: %s. Choose Raw%s" % (why, ", or fewer bits" if not encode.refusal(pixel_format) else "")
    if full and "segment_lines" not in (features or []):
        return "video: the driver of this camera does not announce its segments: nothing says which ones may be replaced. Choose Raw"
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
    """"ok", "tight" (alone it holds the rate, during a night it may not), "slow"."""
    return "slow" if m["fps"] < fps else "tight" if m["fps"] < MARGIN * fps else "ok"


def rate_left(rate_gb_h, m, fps):
    """GB per hour that stay on the disk while the night records in full: the videos of what is encoded, the raw files of
    what is not yet (rate_gb_h as the camera gives them: a compression makes them smaller)."""
    done = min(1.0, m["fps"] / (MARGIN * fps))
    return rate_gb_h * (1.0 - done) + done * m["kb"] * 1e3 * fps * 3600 / 1e9


def say(codec, full, k, want, rate_gb_h=None, hours=None, segment_s=None, keep_gb=None):
    """The checks of a night whose frames are encoded, once refusal() found nothing: [(name, level, what)]."""
    q, offered = encode.QUALITIES[codec["quality"]], encode.speeds(codec["quality"])
    name = "Codec: %s%s" % (encode.title(codec["quality"]), ", " + codec["speed"] if len(offered) > 1 else "")
    had = encode.BITS.get(want[0])
    gone = "the raw files are REMOVED once their video was compared with them: " + (
        "every bit of the camera stays" if q.lossless and had == q.bits else "%d bits stay, the low bits cannot be brought back" % q.bits)
    if not full:
        return [(name, "ok", "each event kept is encoded after it is written; %s" % gone)]
    out = [(name, "ok", "each segment is encoded during the night; %s" % gone)]
    fps, m, large = want[3] or k.get("fps"), measured(k, codec, want), None
    if not m or not fps:
        out.append(("Codec: speed", "warn", "not measured for this camera as it is set (Start, Measure the encoder). A machine that is too slow "
                    "loses nothing while the disk has room: the raw files wait there and are encoded after the night"))
    else:
        p = pace(m, fps)
        txt = "%.0f frames/s measured here with nothing else running, on frames of %s x %s; the camera gives %.0f" % (m["fps"], k.get("w"), k.get("h"), fps)
        if p != "ok":
            txt += (": TOO SLOW" if p == "slow" else "") + (". With the camera and the detection beside it, the encoder does about half of that during a night: "
                                                            "it falls behind. Nothing is lost while the disk has room, the raw files wait there")
            if hours:   # half of its speed during the night, all of it after
                txt += "; after %.1f h the encoder needs about %.1f h more" % (hours, hours * (fps / m["fps"] - 1.0 / MARGIN))
                if rate_gb_h:
                    txt += ", and about %.0f GB of raw files wait (fewer when they are compressed)" % (hours * rate_gb_h * (1.0 - m["fps"] / (MARGIN * fps)))
            other = {s: x for s in offered if (x := measured(k, dict(codec, speed=s), want))}
            holds, quick = [s for s, x in other.items() if pace(x, fps) == "ok"], [s for s, x in other.items() if x["fps"] > 1.1 * m["fps"]]
            if holds or quick:
                txt += ". %s" % ("It holds with %s" % " or ".join(holds) if holds else "Less late with %s" % " or ".join(quick))
        out.append(("Codec: speed", "ok" if p == "ok" else "warn", txt))
        if rate_gb_h and m["kb"] * 1e3 * fps * 3600 / 1e9 > rate_gb_h:
            large = "%.0f kB a frame measured here: these videos take MORE room than the raw files, compressed or not" % m["kb"]
    if q.lossless and q.bits == 12 and not large:   # (how much the compression of the driver gains is not known here)
        large = "without loss on 12 bits, the videos of the night skies measured were a third LARGER than the raw files compressed with zstd"
    if large:
        out.append(("Codec: size", "warn", large))
    if rate_gb_h and keep_gb is not None:
        seg = rate_gb_h * (segment_s or SEGMENT_S) / 3600.0
        # (the driver looks at the room when it opens a segment: it stops with one segment less than what is kept, and the
        # encoder needs the room of a video then, a part of the raw file when none was made: encoder.first_share)
        share = encoder.first_share(codec["quality"])
        if keep_gb < (1 + share) * seg + (encoder.GROWS_LEFT / 1e9 if share > 1 else 0.3):
            out.append(("Codec: room", "warn", "%.0f GB are kept free on the disk, and a raw segment takes %.0f GB: on a disk that fills, the encoder and the "
                        "recording could wait for each other's room. Keep more free, or make the segments shorter" % (keep_gb, seg)))
    return out


# ---- the encoder of a night, for Monitor --------------------------------------------------------------------------------- #

QUIET_S = 180.0            # an encoder writes its state every 30 s: without news for that long, it is stuck


def _num(v):
    return v if type(v) in (int, float) and math.isfinite(v) and v >= 0 else None


def info(out, plan, run, now, running=True):
    """The encoder of the night, for Monitor: None when no codec was asked. running: the night records. {"codec", "mode", "why" (why
    there is none), "phase", "waiting", "waiting_bytes", "late_s" (since when the oldest segment waits), "late_for" (the same, from the start of
    the encoder at most: what a night resumed finds is not late yet), "late" (longer than usual), "rate" and "fps" (frames per second
    encoded, given by the camera), "share" (a video over its raw file), "files", "raw_bytes", "bytes" (since the beginning of the night),
    "failed", "failure", "lack", "age_s", "starts"}. Never raises. phase:

        off         it does not run while the night records: why
        starting    just started, or about to be started again
        encoding, idle, blocked (lack: no room, no ffmpeg, another encoder there)    it works
        silent      it runs, and says nothing any more
        finishing   the night is over, what is left is being encoded
        done, left  ... it is over: everything is encoded, or some raw files stay
    """
    try:
        want, r = plan.get("codec"), run.get("encoder")
        r = r if isinstance(r, dict) else {}
        if not plan.get("codec_why") and not r and not (want and running):   # (no codec; or nothing was written of its encoder)
            return None
        st = read_json(os.path.join(layout.Paths(out).events, encoder.STATE), None)
        st = st if isinstance(st, dict) else {}
        pid, t, total = r.get("pid"), _num(st.get("t")), st.get("total") if isinstance(st.get("total"), dict) else {}
        age = max(0.0, now - t) if t is not None else None
        # its state file: the one of the process the runner started, else of its launch
        mine = st.get("pid") == pid if pid and running else r.get("n") is not None and st.get("launch") == r["n"]
        after = _num(st.get("late_after")) or encoder.LATE_S
        fresh = mine and age is not None and age < max(QUIET_S, after / 10)   # (a video of an hour is read again without a word)
        over = r.get("off") == "the launch is over" or not running
        why = r.get("why") or plan.get("codec_why") or (None if over else r.get("off"))
        ended = mine and bool(st.get("ended"))
        told = bool(pid) and st.get("pid") == pid   # (the process that was just started has written its state)
        lack = r.get("wait") if not told and not over else st.get("why") if mine and isinstance(st.get("why"), str) and not ended else None
        left = (_num(st.get("waiting")) or 0) + (_num(st.get("failed")) or 0)
        if why:
            phase = "off"
        elif over:
            phase = "finishing" if fresh and not ended else "done" if ended and not left and st.get("waiting") is not None else "left"
        elif pid and not ended:
            phase = ("blocked" if lack else "encoding" if st.get("busy") else "idle") if fresh else \
                "blocked" if lack and not told else "starting" if now - (_num(r.get("t")) or 0) < QUIET_S else "silent"
        else:   # (it ended: the runner starts it again)
            phase = "blocked" if lack else "starting"
        since = _num(st.get("since")) if mine and not ended else None
        late = max(0.0, now - since) if since is not None else None
        late_for = min(late, max(0.0, now - (_num(st.get("began")) or 0))) if late is not None else None
        fail = st.get("last_failure") if isinstance(st.get("last_failure"), dict) else {}
        say = lambda k: _num(st.get(k)) if mine else None
        asks = r.get("codec") or want
        q = asks.get("quality") if isinstance(asks, dict) else None
        return {"codec": asks, "title": encode.title(q) if q in encode.QUALITIES else None, "mode": r.get("mode"), "why": why, "phase": phase, "lack": lack, "age_s": age if mine else None,
                "starts": r.get("starts"), "waiting": say("waiting"), "waiting_bytes": say("waiting_bytes"), "late_s": late, "late_for": late_for,
                "late": late_for is not None and late_for >= after, "late_after": after, "rate": say("rate"), "fps": say("fps"), "share": say("share"),
                "files": _num(total.get("files")), "raw_bytes": _num(total.get("raw_bytes")), "bytes": _num(total.get("bytes")),
                "failed": int(say("failed") or 0), "failure": "%s: %s" % (fail.get("name"), fail.get("why")) if mine and fail else None}
    except Exception as e:   # noqa: BLE001
        return {"phase": "error", "why": "%s: %s" % (type(e).__name__, e)}


def span(s):
    return "%d min" % round(s / 60) if s < 5400 else "%.1f h" % (s / 3600)


def alerts(i, running, alert):
    """What Monitor warns of. i: info(); alert(level, text, key=): a key that changes flashes again."""
    if not i or not (running or i["phase"] == "finishing"):
        return
    p = i["phase"]
    if p == "error":   # (what Monitor could not read says nothing of the encoder)
        return
    if p == "off":
        alert("warn", "videos were asked, and nothing is encoded (%s): the files stay raw, and the disk fills at the rate of the camera" % i["why"], key="encoder-off")
        return
    if p == "silent":
        alert("warn", "the encoder has given no news for %s: the files wait raw; nothing is lost" % (span(i["age_s"]) if i["age_s"] is not None else "a while"), key="encoder-silent")
    elif p == "blocked":
        alert("warn", "the encoder waits (%s): the files stay raw meanwhile, and take their room" % i["lack"], key="encoder-blocked")
    if i["late"] and running:
        step = 0
        while i["late_for"] >= i["late_after"] * 2 ** (step + 1):
            step += 1
        gb = i["waiting_bytes"]
        speed = " It encodes %.0f frames/s, the camera gives %.0f: a faster speed, or another codec, in the next Start." % (i["rate"], i["fps"]) \
            if i["rate"] and i["fps"] and i["rate"] < i["fps"] else ""
        alert("warn", "the encoder is late: %d segment(s) wait%s, the oldest for %s. Nothing is lost: they are encoded after the night.%s"
              % (i["waiting"] or 1, " (%.0f GB)" % (gb / 1e9) if gb else "", span(i["late_s"]), speed), key="encoder-late|%d" % step)
    if i["failed"]:
        alert("warn", "%d file(s) could not be encoded, their raw file stays: %s" % (i["failed"], i["failure"] or "see the log of the encoder"), key="encoder-failed|%d" % i["failed"])


def stays(rate_gb_h, i):
    """GB per hour that stay on the disk while the encoder of a full recording works, None when that is not known yet. rate_gb_h: what
    the driver writes."""
    if not i or i["phase"] not in ("encoding", "idle") or i["mode"] != launches.FULL or not i["rate"] or not i["fps"] or i["share"] is None:
        return None
    done = min(1.0, i["rate"] / i["fps"])
    return rate_gb_h * (1.0 - done + done * i["share"])


def log_lines(data):
    """The journal of the encoder (events/encoder.jsonl), a line of words for each of its lines."""
    out = []
    for raw in data:
        try:
            x = json.loads(raw)
            t = "[%s] " % x.get("t", "?")
            name = x.get("segment") or x.get("event")
            if x.get("encoded"):
                out.append(t + "(II) %s: %.1f MB -> %.1f MB (%s, %s), %d frames in %.0f s%s%s" % (
                    name, x["raw_bytes"] / 1e6, x["bytes"] / 1e6, encode.title(x["quality"]) if x.get("quality") in encode.QUALITIES else x.get("quality"), x.get("speed"), x["frames"], x["seconds"],
                    "" if x.get("again") else ", %.0f frames/s" % (x["frames"] / max(x["seconds"], 0.1)),
                    ", compared: at most %d gray levels away" % x["max_diff"] if x.get("max_diff") else ", compared: identical" if x.get("max_diff") == 0 else ""))
            elif x.get("failed") and name:
                out.append(t + "(%s) %s: not encoded, its raw file stays (try %s): %s" % ("EE" if (x.get("tries") or 0) >= encoder.TRIES else "WW", name, x.get("tries"), x["failed"]))
            elif x.get("not_smaller") and name:
                out.append(t + "(II) %s: its raw file stays (%.1f MB): a video takes %.1f MB" % (name, x["raw_bytes"] / 1e6, x["bytes"] / 1e6))
            elif "late_s" in x:
                out.append(t + ("(WW) late: %s segment(s) wait, the oldest for %s" % (x.get("waiting"), span(x["late_s"])) if x["late_s"] else "(II) no longer late"))
            elif x.get("encoder") == "started":
                out.append(t + "(II) encoder started (launch %s)" % x.get("launch"))
            elif x.get("encoder") == "ended":
                out.append(t + "(II) encoder ended%s: %s done, %s given up" % (" (%s)" % x["why"] if x.get("why") else "", x.get("done"), x.get("failed")))
            else:
                out.append(raw)
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            out.append(raw)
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
    why = encode.available() or encode.lacks(q)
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
        why = encode.refusal(got["fmt"], q)
        if why:
            return 409, {"error": why}
        need = max(2, min(FRAMES_LEAST, int(2 * got["fps"]), int(FRAMES_BYTES // len(got["frames"][0]))))
        if len(got["frames"]) < need:
            return 409, {"error": "%d frames so far, %d needed" % (len(got["frames"]), need), "wait": True}
        sweep()
        folder = tempfile.mkdtemp(prefix="%s%d-" % (PREFIX, os.getpid()), dir=RAM if os.access(RAM, os.W_OK) else None)
        path = _segment(folder, got, FRAMES_SLOW if encode.QUALITIES[q].codec == "hevc" else FRAMES)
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


def _segment(folder, got, most=FRAMES):
    """A closed segment, as a driver writes it, made of these frames there and back until there are enough."""
    fr, fb = got["frames"], len(got["frames"][0])
    n = max(2, min(most, int(FRAMES_BYTES // fb)))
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
        cmd = [sys.executable, "-B", "-m", "meteorlink.recording.encode", path, q, "--fps", "%g" % got["fps"], "--with-parent", str(os.getpid())] + list(encode.speeds(q))
        proc = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        over = threading.Event()

        def guard():
            t0 = time.monotonic()
            while not over.wait(1.0):
                try:
                    why = "stopped: it took too long (what was measured is kept)" if time.monotonic() - t0 > MOST_S else "stopped: a night started" if recording() else None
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
