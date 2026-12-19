"""The runner of the requests of computation (design, section 14.4): FMDT again on a session of a dataset, with the
four settings an admin chose on the site. The site never runs a command: it only puts requests in requests/ of the
catalog folder. This program, started apart (`catalog.py run-requests`), runs them one at a time.

On a public site it runs under an account of its own, which reads the data and writes only in runs/ and requests/ of
the catalog folder: a compromised site gets no more than the right to put valid requests in the queue.

What a run is. The frames of the session, every one, in their order, converted to 8 bits as the acquisition converted
them for FMDT during the night (basler_meteor_night.cpp, to_gray8: value minus the black level, shifted to 8 bits,
kept within 0..255), sent to FMDT through a named pipe in its RAW-STREAM format; FMDT writes its tracks on its output.
The black level of each frame is the one the acquisition used (fmdt_index.csv, column FMDT_Black, found by the time
of the frame); a frame FMDT did not get during the night takes the level of the frame before it. A session without
those levels takes the median of each frame, and run.json says the run is then not the same as the night's.
FMDT's frame numbers are the frames of the session (0 = its first frame): its tracks need no index.

Results, in runs/<request id>/ (nothing overwritten; removing a run touches nothing else):
    tracks.txt        what FMDT wrote (the format of the tracks of a night)
    stderr.log        what FMDT said
    fmdt_params.txt   the settings, written as run_night.sh writes them for a run of the night
    run.json          the request, the command, the black level, frames sent, times, exit code, sha256 of tracks.txt

A request goes waiting -> running -> done | failed (with the reason). One found running when the runner starts
(it stopped during that run) becomes failed, "interrupted": never run twice without somebody asking again.
Standard library; numpy makes the conversion fast (without it, only for small frames: tests, demonstrations).
"""

import array
import bisect
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import shlex
import signal
import struct
import subprocess
import time

from meteorlink.catalog import admin
from meteorlink.catalog import index as cindex
from meteorlink.review import replay
from meteorlink.review.fmdtparams import FMDT_PARAMS, check_fmdt_params
from meteorlink.review.frames import frame_to_hi_lo

SHIFT = {"Mono8": 0, "Mono12": 4, "Mono12p": 4}   # what the acquisition shifts to get 8 bits (Mono16: not exact here)
DEFAULT_OPTS = "--mtn-no-reg --trk-all --trk-angle 10 --mrp-s-min 6"   # FMDT_OPTS of run_night.sh, without the videos
RAW_MAGIC = b"FMDTRAW1"
OPEN_WAIT = 30.0          # seconds for FMDT to open the pipe
PROGRESS_EVERY = 20.0     # seconds between two progress notes in the request


class RunError(Exception):
    """A run that cannot go on: the reason is written in the request (for the admin)."""


# ---- the 8-bit frames FMDT got during the night ----
def black_levels(folder):
    """(times, levels): the black level the acquisition used for each frame it sent to FMDT (fmdt_index.csv), sorted
    by time. Empty when the night has no index, or an index written before the level was logged."""
    pts = []
    try:
        f = open(os.path.join(folder, "fmdt_index.csv"), errors="replace")
    except OSError:
        return [], []
    with f:
        cols = None
        for line in f:
            parts = line.rstrip("\n").split(",")
            if parts and parts[0] == "FMDT_Session":   # a header line per acquisition process
                cols = (parts.index("Local_UT"), parts.index("FMDT_Black")) if "Local_UT" in parts and "FMDT_Black" in parts else None
                continue
            if cols is None or len(parts) <= max(cols):
                continue
            try:
                pts.append((replay.ut_to_ts(parts[cols[0]]), int(parts[cols[1]])))
            except (ValueError, IndexError):
                continue
    pts.sort()
    return [p[0] for p in pts], [p[1] for p in pts]


def black_at(levels, utc):
    """The level used at this time: that of the last frame sent at or before it (the first one before them all)."""
    times, vals = levels
    i = bisect.bisect_right(times, utc + 1e-4) - 1
    return vals[max(0, i)]


def gray8(data, w, h, fmt, black):
    """One frame as FMDT got it: (value - black) >> shift, within 0..255, one byte per pixel. black None: the median
    of the frame. Returns (bytes, the black level used)."""
    hi, lo = frame_to_hi_lo(data, w, h, fmt)
    shift = SHIFT[fmt]
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None:
        v = np.frombuffer(hi, np.uint8).astype(np.int32)
        if lo is not None:
            v = (v << 4) | np.frombuffer(lo, np.uint8)
        if black is None:
            black = int(np.median(v))
        return np.clip((v - black) >> shift, 0, 255).astype(np.uint8).tobytes(), black
    v = array.array("i", list(hi)) if lo is None else array.array("i", ((a << 4) | b for a, b in zip(hi, lo)))
    if black is None:
        black = sorted(v)[len(v) // 2]
    return bytes(min(255, max(0, (x - black) >> shift)) for x in v), black


# ---- the queue: shared with the site (admin.py) ----
def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            r = json.load(f)
        return r if isinstance(r, dict) else None
    except (OSError, ValueError):
        return None


def update(folder, rid, **changes):
    """Change one request, within the lock of the queue; returns it as written."""
    with admin.queue_lock(folder):
        r = _read(os.path.join(admin._qdir(folder), rid + ".json"))
        if r is None:
            raise RunError("the request %s is gone" % rid)
        r.update(changes)
        admin.write_request(folder, r)
        return r


def interrupted(folder):
    """The requests left running by a runner that stopped: failed, never run again by themselves."""
    out = []
    with admin.queue_lock(folder):
        for r in admin.requests(folder):
            if r.get("state") == "running":
                r.update(state="failed", ended_utc=admin._now(), error="interrupted: the runner stopped during this run")
                admin.write_request(folder, r)
                out.append(r["id"])
    return out


def claim(folder):
    """The oldest waiting request, now running; None when none waits."""
    with admin.queue_lock(folder):
        waiting = sorted((r for r in admin.requests(folder) if r.get("state") == "waiting"), key=lambda r: (str(r.get("utc", "")), r.get("created_ns") if isinstance(r.get("created_ns"), int) else 0, str(r.get("id", ""))))
        if not waiting:
            return None
        r = waiting[0]
        r.update(state="running", started_utc=admin._now(), progress=0)
        admin.write_request(folder, r)
        return r


# ---- one run ----
def session_folder(catalog, r):
    """The folder of the session a request names, from the index (a request never carries a path)."""
    idx, _ = cindex.read(catalog)
    d = idx["datasets"].get(r.get("dataset"))
    s = next((s for s in d["sessions"] if s["id"] == r.get("session")), None) if d else None
    if not s or s.get("error"):
        raise RunError("no readable session %s / %s in the index" % (r.get("dataset"), r.get("session")))
    if d.get("format") != "meteorlink-segments":
        raise RunError("FMDT runs on the segments of MeteorLink only (this dataset is %s)" % d.get("format"))
    if os.path.realpath(s["folder"]) != s["folder"]:
        raise RunError("the folder of this session was replaced by a link since the index: not read")
    return s["folder"]


def command(fmdt, vals, pipe, opts):
    """FMDT's command line: a list, never a shell; the values are those check_fmdt_params let through (numbers)."""
    cmd = [fmdt, "--vid-in-dec", "RAW-STREAM", "--vid-in-path", pipe]
    for k, _, opt, _, _ in FMDT_PARAMS:
        cmd += [opt, vals[k]]
    return cmd + list(opts)


def _open_pipe(path, proc, wait=OPEN_WAIT):
    """The writing end of the pipe, once FMDT has opened it (ENXIO until then); RunError when FMDT exits first."""
    end = time.monotonic() + wait
    while True:
        try:
            fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
            fl = fcntl.fcntl(fd, fcntl.F_GETFL)
            fcntl.fcntl(fd, fcntl.F_SETFL, fl & ~os.O_NONBLOCK)
            return fd
        except OSError as e:
            if e.errno != errno.ENXIO:
                raise
        if proc.poll() is not None:
            raise RunError("FMDT ended before reading the frames (exit %s): see stderr.log" % proc.returncode)
        if time.monotonic() > end:
            raise RunError("FMDT did not open its input within %d s" % wait)
        time.sleep(0.05)


def _write_all(fd, b):
    v = memoryview(b)
    while v:
        n = os.write(fd, v)
        v = v[n:]


def run(catalog, r, fmdt, opts, max_s, say=lambda m: None):
    """Run one claimed request. Returns the changes of the request (state done or failed, and what to say)."""
    out = os.path.join(catalog, "runs", r["id"])
    vals, err = check_fmdt_params(r.get("fmdt") or {})   # checked again: the file of the queue is only a file
    if err:
        return {"state": "failed", "error": "settings: " + err}
    try:
        os.makedirs(out)
    except FileExistsError:
        return {"state": "failed", "error": "runs/%s exists already: nothing overwritten" % r["id"]}
    os.chmod(out, 0o755)
    t0, pipe, proc, fd = time.time(), os.path.join(out, ".frames"), None, None
    info = {"request": r["id"], "dataset": r["dataset"], "session": r["session"], "fmdt": vals, "started_utc": admin._now()}
    try:
        folder = session_folder(catalog, r)
        night = replay.Night(folder)
        night.refresh(max_age=0)
        if not night.segs:
            raise RunError("no frame in this session")
        shapes = {(s.w, s.h, s.fmt) for s in night.segs}
        if len(shapes) > 1:
            raise RunError("frames of several sizes or formats in this session: %s" % sorted(shapes))
        w, h, fmt = shapes.pop()
        if fmt not in SHIFT:
            raise RunError("frames in %s: not converted to 8 bits as the acquisition did (Mono8, Mono12, Mono12p)" % fmt)
        levels = black_levels(folder)
        info.update(frames=night.total, width=w, height=h, pixel_format=fmt, shift=SHIFT[fmt],
                    black="fmdt_index.csv of the night (FMDT_Black, by the time of each frame)" if levels[0]
                    else "median of each frame: the night left no black levels, so this run is NOT the input FMDT had during the night")
        cmd = command(fmdt, vals, pipe, opts)
        info["command"] = " ".join(shlex.quote(c) for c in cmd)
        with open(os.path.join(out, "fmdt_params.txt"), "w") as f:
            f.write("hyst=%s/%s knn=%s ddev=%s" % (vals["hyst_lo"], vals["hyst_hi"], vals["knn_d"], vals["trk_ddev"])
                    + (" opts=%s" % " ".join(opts) if opts else "") + "\n")
        os.mkfifo(pipe, 0o600)
        say("%s: %s / %s, %d frames %dx%d %s -> FMDT" % (r["id"], r["dataset"], r["session"], night.total, w, h, fmt))
        with open(os.path.join(out, "tracks.txt.part"), "w") as fo, open(os.path.join(out, "stderr.log"), "w") as fe:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe, cwd=out, start_new_session=True)
        fd = _open_pipe(pipe, proc)
        _write_all(fd, RAW_MAGIC + struct.pack("<II", w, h))
        last, blacks = time.monotonic(), set()
        for g in range(night.total):
            data, meta = night.frame(g)
            b8, used = gray8(data, w, h, fmt, black_at(levels, meta["utc"]) if levels[0] else None)
            blacks.add(used)
            try:
                _write_all(fd, b8)
            except BrokenPipeError:
                raise RunError("FMDT stopped reading at frame %d of %d (exit %s): see stderr.log" % (g, night.total, proc.poll()))
            if time.time() - t0 > max_s:
                raise RunError("longer than %g h: stopped at frame %d of %d" % (max_s / 3600, g, night.total))
            if time.monotonic() - last > PROGRESS_EVERY:
                last = time.monotonic()
                update(catalog, r["id"], progress=round(100.0 * g / night.total, 1))
        os.close(fd)
        fd = None
        try:
            rc = proc.wait(timeout=max(60.0, max_s - (time.time() - t0)))
        except subprocess.TimeoutExpired:
            raise RunError("FMDT did not end after its last frame")
        info.update(exit=rc, black_levels=[min(blacks), max(blacks)] if blacks else None)
        if rc != 0:
            raise RunError("FMDT ended with exit code %d: see stderr.log" % rc)
        os.replace(os.path.join(out, "tracks.txt.part"), os.path.join(out, "tracks.txt"))
        with open(os.path.join(out, "tracks.txt"), "rb") as f:
            info["tracks_sha256"] = hashlib.sha256(f.read()).hexdigest()
        tr = replay.parse_tracks(os.path.join(out, "tracks.txt"))
        info.update(tracks=len(tr), meteors=sum(1 for t in tr if t["type"] == "meteor"), ended_utc=admin._now(),
                    seconds=round(time.time() - t0, 1))
        return {"state": "done", "progress": 100, "tracks": info["tracks"], "meteors": info["meteors"], "seconds": info["seconds"]}
    except (RunError, OSError, ValueError) as e:
        info.update(error=str(e), ended_utc=admin._now())
        return {"state": "failed", "error": str(e)}
    finally:
        if fd is not None:
            os.close(fd)
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(OSError):
                os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        with contextlib.suppress(OSError):
            os.remove(pipe)
        with open(os.path.join(out, "run.json"), "w") as f:
            json.dump(info, f, indent=1)
        for n in os.listdir(out):
            with contextlib.suppress(OSError):
                os.chmod(os.path.join(out, n), 0o644)


def serve(catalog, fmdt, opts=None, once=False, max_hours=12.0, poll=30.0, say=print):
    """Run the requests as they come (once: those waiting now, then stop). Returns the number run."""
    opts = shlex.split(DEFAULT_OPTS if opts is None else opts)
    if not (os.path.isfile(fmdt) and os.access(fmdt, os.X_OK)):
        raise RunError("FMDT not found or not executable: %s" % fmdt)
    for rid in interrupted(catalog):
        say("%s: was running when the runner stopped: failed (interrupted)" % rid)
    stop = []

    def ask_stop(sig, frame):
        stop.append(sig)
        raise KeyboardInterrupt

    old = signal.signal(signal.SIGTERM, ask_stop)
    n = 0
    try:
        while True:
            r = claim(catalog)
            if r is None:
                if once:
                    return n
                time.sleep(poll)
                continue
            try:
                ch = run(catalog, r, fmdt, opts, max_hours * 3600, say)
            except KeyboardInterrupt:
                update(catalog, r["id"], state="failed", ended_utc=admin._now(), error="interrupted: the runner was stopped")
                raise
            update(catalog, r["id"], ended_utc=admin._now(), **ch)
            say("%s: %s%s" % (r["id"], ch["state"], (": " + ch["error"]) if ch.get("error") else
                               " (%d tracks, %d meteors, %.0f s)" % (ch["tracks"], ch["meteors"], ch["seconds"])))
            n += 1
    except KeyboardInterrupt:
        say("stopped")
        return n
    finally:
        signal.signal(signal.SIGTERM, old)


def results(catalog, rid):
    """The files of a run (name -> size), {} when it has none."""
    d = os.path.join(catalog, "runs", rid)
    try:
        return {n: os.path.getsize(os.path.join(d, n)) for n in sorted(os.listdir(d))
                if n in RESULT_FILES and os.path.isfile(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n))}
    except OSError:
        return {}


RESULT_FILES = ("tracks.txt", "stderr.log", "fmdt_params.txt", "run.json")
