"""The runner of the requests of computation (docs/dev/catalog-internals.md): FMDT again on a session
of a dataset, with the settings the team (a validator or an admin) chose on the site. The site never runs a
command: it only puts requests in requests/ of the catalog folder. This program, started apart (`catalog.py
run-requests`), runs them one at a time, one runner at a time (a lock in runs/).

On a public site it runs under an account of its own, which reads the data and writes only in runs/ and requests/ of
the catalog folder: a compromised site gets no more than the right to put valid requests in the queue. For that, the
runner trusts nothing the site writes beyond the request itself: a session folder must be under the data root the
runner was given (--data-root), the entries of the queue are checked one by one, and at most QUEUE_MAX of them are
looked at, the oldest first (by their id, which carries their time).

What a run is. The frames of the session, every one, in their order, converted to 8 bits as the acquisition converted
them for FMDT during the night (basler_meteor_night.cpp, to_gray8: value minus the black level, shifted right, kept
within 0..255), sent to FMDT through a named pipe in its RAW-STREAM format; FMDT writes its tracks on its output.
  - the shift is the one the acquisition wrote in the session_*.json in force for each segment (fmdt_shift; the night
    runner gives 2 for Mono12 and Mono12p since 12 December 2026); -1: the table of the acquisition (AUTO_SHIFT:
    Mono8 0, Mono12 and Mono12p 4; a session in another format is refused); nothing written: the same table, and
    run.json says it was assumed;
  - the black level of each frame is the one the acquisition used (fmdt_index.csv, column FMDT_Black, found by the
    time of the frame); a frame FMDT did not get during the night takes the level of the frame before it, a frame
    before the first level the first one (run.json counts each case). Without those levels: the fixed level of the
    session file when it has one, else the median of each frame, and run.json says the run is then not the input FMDT
    had during the night.
What is not reproduced: the options changed live during the night (opts= of its fmdt_params.txt) and its restarts of
FMDT (each one started its tracking again); this run is one FMDT over the whole session.
FMDT's frame numbers are the frames of the session (0 = its first frame): its tracks need no index.

Results, in runs/<request id>/ (nothing overwritten; removing a run touches nothing else):
    tracks.txt        what FMDT wrote (the format of the tracks of a night)
    stderr.log        what FMDT said
    fmdt_params.txt   the settings, written as the night runner (nightrun.py) writes them for a run of the night
    run.json          the request, the command, the shift and black levels used, frames sent, times, exit code,
                      sha256 of tracks.txt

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
import re
import shlex
import signal
import struct
import subprocess
import threading
import time

from meteorlink.catalog import admin
from meteorlink.catalog import index as cindex
from meteorlink.catalog import model
from meteorlink.recording import layout
from meteorlink.recording import replay
from meteorlink.recording.fmdtparams import FMDT_MORE, FMDT_PARAMS, check_fmdt_extra, check_fmdt_more, check_fmdt_params, field_options, parse_fmdt_help
from meteorlink.recording.frames import frame_to_hi_lo

AUTO_SHIFT = {"Mono8": 0, "Mono12": 4, "Mono12p": 4}   # basler_meteor_night.cpp auto_shift, for the formats read here
DEFAULT_OPTS = "--mtn-no-reg --trk-all --trk-angle 10 --mrp-s-min 6"   # FMDT_OPTS of the night runner, without the videos
RAW_MAGIC = b"FMDTRAW1"
OPEN_WAIT = 30.0          # seconds for FMDT to open the pipe
PROGRESS_EVERY = 20.0     # seconds between two progress notes in the request
MAX_SIDE = 16384          # pixels: a width or height beyond this is not a camera of ours
SLOW_PIXELS = 640 * 480   # without numpy, larger frames convert far slower than real time: refused
RESULT_FILES = ("tracks.txt", "stderr.log", "fmdt_params.txt", "run.json")
LIVE_DIR = ".live"        # in the folder of a run: the logs FMDT writes for each frame (--log-path), read and removed as it goes
LIVE_FILE = "live.json"   # what FMDT found so far (the tracks table of its newest log), for the viewer, while it runs
LIVE_EVERY = 2.0          # seconds between two readings of the logs
LIVE_TRACKS = 2000        # meteors written at most in live.json (the newest)
STDERR_RE = re.compile(r"\(II\) Frame n\D{0,3}\s*(\d+)(?:.*?'meteor':\s*(\d+))?")
LOG_RE = re.compile(r"(\d{1,9})\.txt")
RUNNER_FILE = "runner.json"   # in runs/: the FMDT this runner runs (its version, its options), its fixed options, when it last looked
VERSION_RE = re.compile(r"\b(v\d+\.\d+\.\d+)(?:-(\d+)-g([0-9a-f]{4,40}))?")


class RunError(Exception):
    """A run that cannot go on: the reason is written in the request (for the admin)."""


def _plain(text):
    """A message for the terminal: no control character (a field of a request could carry escape sequences)."""
    return re.sub(r"[\x00-\x1f\x7f]", "?", str(text))


# ---- the 8-bit frames FMDT got during the night ----
def black_levels(folder):
    """(times, levels): the black level the acquisition used for each frame it sent to FMDT (fmdt_index.csv), sorted
    by time. Empty when the night has no index, or an index written before the level was logged."""
    pts = []
    try:
        f = open(layout.Paths(folder).fmdt_index, errors="replace")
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


def black_at(levels, utc, since=float("-inf"), until=float("inf")):
    """(level, how): the level used at this time: that of the frame sent at it ('exact'), else of the last one before
    ('before'), else the first one after ('first'); (None, None) when there is none. Only the levels logged in
    [since, until): the run of the acquisition the frame belongs to (another one may have had another level)."""
    times, vals = levels
    i = bisect.bisect_right(times, utc + 1e-4) - 1
    if i >= 0 and times[i] >= since:
        return vals[i], "exact" if abs(times[i] - utc) <= 1e-4 else "before"
    j = bisect.bisect_left(times, max(since, utc))
    if j < len(times) and times[j] < until:
        return vals[j], "first"
    return None, None


def session_files(folder):
    """[(utc, the session_*.json as written)] of a night, sorted: one per start of the acquisition."""
    out = []
    for p in layout.Paths(folder).sessions():
        m = replay.SESSION_RE.search(p)
        if not m:
            continue
        try:
            with open(p) as f:
                j = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(j, dict) and replay.session_info(j):   # the files the reader of the night keeps, no other
            out.append((replay.ts(*m.groups()), j))
    return sorted(out, key=lambda x: x[0])


def settings_of(sessions, utc0, fmt):
    """{shift, black (fixed level or None), written (the acquisition wrote the shift: a number, or -1 for its own
    table), since, until (the run of the acquisition: from its session file to the next one)} for a segment that starts
    at utc0, from the session file in force then (the rule of the reader of the night: the last one started at most
    5 s after it, else the first one)."""
    k = 0
    for i, (t0, _) in enumerate(sessions):
        if t0 <= utc0 + 5:
            k = i
    j = sessions[k][1] if sessions else {}
    # from the start of this segment when the session file came a little after it (its levels are of this run)
    since = min(sessions[k][0], utc0) if sessions else float("-inf")
    until = sessions[k + 1][0] if k + 1 < len(sessions) else float("inf")
    sh, written = j.get("fmdt_shift"), True
    if isinstance(sh, bool) or not isinstance(sh, int) or sh < -1 or sh > 16:
        sh, written = AUTO_SHIFT[fmt], False
    elif sh == -1:   # auto: the table of the acquisition
        sh = AUTO_SHIFT[fmt]
    b = j.get("fmdt_black")
    black = b if isinstance(b, int) and not isinstance(b, bool) and 0 <= b < 65536 else None
    return {"shift": sh, "black": black, "written": written, "since": since if sessions else float("-inf"), "until": until}


def _numpy():
    try:
        import numpy as np
        return np
    except ImportError:
        return None


def values(data, w, h, fmt):
    """The pixels of a frame as integers (numpy int32 array, or array.array without numpy), as the acquisition reads
    them: Mono12p unpacked (PFNC: p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4), Mono12 the 12 bits of each
    16-bit word, Mono8 as it is."""
    np = _numpy()
    if np is not None:
        b = np.frombuffer(data, np.uint8)
        if fmt == "Mono8":
            return b[:w * h].astype(np.int32)
        if fmt == "Mono12":
            return (np.frombuffer(data, "<u2")[:w * h] & 0x0FFF).astype(np.int32)
        t = b[:(w * h // 2) * 3].reshape(-1, 3).astype(np.int32)
        v = np.empty(t.shape[0] * 2, np.int32)
        v[0::2] = t[:, 0] | ((t[:, 1] & 0x0F) << 8)
        v[1::2] = (t[:, 1] >> 4) | (t[:, 2] << 4)
        return v
    hi, lo = frame_to_hi_lo(data, w, h, fmt)
    return array.array("i", list(hi)) if lo is None else array.array("i", ((a << 4) | b for a, b in zip(hi, lo)))   # list: bytes would be read as machine words


def frame8(night, g, levels, per_seg, w, h, fmt):
    """Frame g of the night on 8 bits as FMDT got it during the night: (bytes, black level used, how it was found:
    exact / before / first (the log of FMDT), fixed (the session file), median (none: this is not FMDT's input)).
    levels: black_levels(folder); per_seg: settings_of() of each segment of the night."""
    i, _, _ = night.locate(g)
    p = per_seg[i]
    data, meta = night.frame(g)
    if meta.get("encoded"):   # (encoded since the run was prepared: not what the acquisition gave to FMDT)
        raise RunError("frame %d is kept as an 8-bit video (%s)" % (g, meta["encoded"]))
    black, hw = black_at(levels, meta["utc"], p["since"], p["until"]) if levels[0] else (None, None)
    if black is None:   # this run of the acquisition logged no level: its fixed one, else the median
        black, hw = p["black"], ("fixed" if p["black"] is not None else "median")
    b8, used = gray8(data, w, h, fmt, black, p["shift"])
    return b8, used, hw


def frames8(night, fmt):
    """What frame8() needs for this night: (levels, per_seg), read once."""
    night.refresh()
    sessions = session_files(night.folder)
    return black_levels(night.folder), [settings_of(sessions, s.utc0, fmt) for s in night.segs]


def gray8(data, w, h, fmt, black, shift=None):
    """One frame as FMDT got it: (value - black) >> shift, within 0..255, one byte per pixel. black None: the median
    of the frame; shift None: the table of the acquisition. Returns (bytes, the black level used)."""
    shift = AUTO_SHIFT[fmt] if shift is None else shift
    v = values(data, w, h, fmt)
    np = _numpy()
    if np is not None:
        if black is None:   # the upper of the two middle values, as the acquisition takes it (nth_element of n/2)
            black = int(np.partition(v, len(v) // 2)[len(v) // 2])
        return np.clip((v - black) >> shift, 0, 255).astype(np.uint8).tobytes(), black
    if black is None:
        black = sorted(v)[len(v) // 2]
    return bytes(min(255, max(0, (x - black) >> shift)) for x in v), black


# ---- the queue: shared with the site (admin.py) ----
def _read(path):
    return admin.read_request(path)   # never a link, a pipe, a huge or too deep file


def update(folder, rid, **changes):
    """Change one request, within the lock of the queue; returns it as written."""
    with admin.queue_lock(folder):
        r = _read(os.path.join(admin._qdir(folder), rid + ".json"))
        if r is None:
            raise RunError("the request %s is gone" % rid)
        r.update(changes, id=rid)
        admin.write_request(folder, r)
        return r


def _entries(folder):
    """[(id, request)] of the queue, the id taken from the file name (never from the content), sorted by it."""
    out = []
    try:
        names = os.listdir(admin._qdir(folder))
    except OSError:
        return out
    for n in sorted(names):
        if n.endswith(".json") and admin.RID_RE.fullmatch(n[:-5]):
            r = _read(os.path.join(admin._qdir(folder), n))
            if r is not None:
                out.append((n[:-5], r))
    return out


def _bad(r, rid):
    """Why a request cannot be run as it is written (None: it can). The site writes each one under its own id."""
    if r.get("id") != rid:
        return "its id is not the name of its file"
    if not isinstance(r.get("dataset"), str) or not isinstance(r.get("session"), str):
        return "dataset and session must be names"
    if not isinstance(r.get("fmdt"), dict):
        return "settings: not given"
    return None


def interrupted(folder):
    """The requests left running by a runner that stopped: failed, never run again by themselves."""
    out = []
    with admin.queue_lock(folder):
        for rid, r in _entries(folder):
            if r.get("state") == "running":
                r.update(id=rid, state="failed", ended_utc=admin._now(), error="interrupted: the runner stopped during this run")
                admin.write_request(folder, r)
                out.append(rid)
                if admin.RID_RE.fullmatch(rid):   # the logs of its frames and its live.json, nothing else
                    live_end(os.path.join(folder, "runs", rid))
    return out


def _order(x):
    """The order of the queue: the time in the id, then the creation within that second, then the id."""
    rid, r = x
    return rid[1:17], r.get("created_ns") if isinstance(r.get("created_ns"), int) and not isinstance(r.get("created_ns"), bool) else 0, rid


def claim(folder):
    """The oldest waiting request (by its id, which carries its time), now running; None when none waits. An entry
    that cannot be run as written fails at once, and the next one is looked at."""
    while True:
        with admin.queue_lock(folder):
            waiting = [(rid, r) for rid, r in _entries(folder) if r.get("state") == "waiting"]
            if not waiting:
                return None
            waiting.sort(key=_order)
            rid, r = waiting[0]
            why = _bad(r, rid)
            r = dict(r, id=rid)
            if why:
                r.update(state="failed", ended_utc=admin._now(), error=why)
            else:
                r.update(state="running", started_utc=admin._now(), progress=0)
            admin.write_request(folder, r)
            if not why:
                return r


def queue_beyond(folder):
    """Waiting requests beyond the QUEUE_MAX oldest: failed (the site never makes that many)."""
    with admin.queue_lock(folder):
        waiting = [rid for rid, _ in sorted(((rid, r) for rid, r in _entries(folder) if r.get("state") == "waiting"), key=_order)]
        for rid in waiting[admin.QUEUE_MAX:]:
            r = _read(os.path.join(admin._qdir(folder), rid + ".json")) or {}
            r.update(id=rid, state="failed", ended_utc=admin._now(), error="more than %d requests waiting: not run" % admin.QUEUE_MAX)
            admin.write_request(folder, r)
        return waiting[admin.QUEUE_MAX:]


# ---- one run ----
def session_folder(catalog, r, data_roots):
    """The folder of the session a request names, from the index (a request never carries a path), under a data
    root of the runner (the index is written by the site: it is not trusted to name any folder)."""
    idx, _ = cindex.read(catalog)
    d = idx["datasets"].get(r["dataset"])
    s = next((s for s in d["sessions"] if s.get("id") == r["session"]), None) if isinstance(d, dict) else None
    if not s or s.get("error") or not isinstance(s.get("folder"), str):
        raise RunError("no readable session %s / %s in the index" % (r["dataset"], r["session"]))
    if d.get("format") != "meteorlink-segments":
        raise RunError("FMDT runs on the segments of MeteorLink only (this dataset is %s)" % d.get("format"))
    real = os.path.realpath(s["folder"])
    if real != s["folder"]:
        raise RunError("the folder of this session was replaced by a link since the index: not read")
    if real in data_roots or not model.under(real, data_roots):
        raise RunError("the folder of this session is under no data root of the runner: not read")
    return real


def probe(fmdt):
    """What the FMDT of this runner says of itself: its version (fmdt-detect --version: "fmdt-detect-opt-no-fail (...)
    v1.0.0-365-g0dd90916 (0dd90916)": the tag, the commits since, the commit) and its options (--help), the sha256 of
    the program. Shown on the site to the team before they ask for a run; the options check FMDT_EXTRA."""
    def out(arg):
        try:
            p = subprocess.run([fmdt, arg], stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
            return (p.stdout + p.stderr).decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            return ""
    first = next((ln.strip() for ln in out("--version").splitlines() if ln.strip()), "")
    m = VERSION_RE.search(first)
    h = hashlib.sha256()
    try:
        with open(fmdt, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
    except OSError:
        pass
    return {"program": os.path.basename(fmdt), "version_line": _plain(first)[:300] or None,
            "tag": m.group(1) if m else None, "since_tag": int(m.group(2)) if m and m.group(2) else (0 if m else None),
            "commit": m.group(3) if m and m.group(3) else None, "sha256": h.hexdigest(), "options": parse_fmdt_help(out("--help"))}


def say_runner(catalog, info, opts):
    """runs/runner.json: what the site shows of the runner (and checks FMDT_EXTRA with); its time says it is alive."""
    d = os.path.join(catalog, "runs")
    with contextlib.suppress(OSError):
        admin.write_json(d, RUNNER_FILE, dict(info, opts=list(opts), seen_utc=admin._now(), pid=os.getpid()), indent=None)


def command(fmdt, vals, pipe, opts, extra=None, live=None, more_opts=None):
    """FMDT's command line: a list, never a shell; the values are those check_fmdt_params and check_fmdt_more let
    through (numbers), the more settings before the fixed options (FMDT keeps the first occurrence of an option). live:
    the folder of its logs, one per frame (--log-path), read while it runs."""
    cmd = [fmdt, "--vid-in-dec", "RAW-STREAM", "--vid-in-path", pipe]
    for k, _, opt, _, _ in FMDT_PARAMS:
        cmd += [opt, vals[k]]
    for k, opt, *_ in FMDT_MORE:
        if extra and k in extra:
            cmd += [opt, extra[k]]
    cmd += list(more_opts or [])   # FMDT_EXTRA, checked against the --help of this FMDT
    if live:
        cmd += ["--log-path", live]
    return cmd + list(opts)


def parse_log_tracks(text):
    """The tracks table that FMDT writes at the end of the log of a frame (tracking_tracks_write_full: id | state ||
    first frame | x | y || last frame | x | y || type || reason), as [{id, type, fbeg, xbeg, ybeg, fend, xend, yend}];
    [] when the log has none. Frames: those of FMDT, from 0."""
    at = text.rfind("# Tracks [")
    if at < 0:
        return []
    out = []
    for line in text[at:].split("\n")[1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = [p.strip() for p in line.split("||")]
        if len(parts) < 4:
            continue
        try:
            tid = int(parts[0].split("|")[0])
            b, e = [x.strip() for x in parts[1].split("|")], [x.strip() for x in parts[2].split("|")]
            o = {"id": tid, "type": parts[3].strip().lower(), "fbeg": int(b[0]), "xbeg": round(float(b[1]), 1), "ybeg": round(float(b[2]), 1),
                 "fend": int(e[0]), "xend": round(float(e[1]), 1), "yend": round(float(e[2]), 1)}
        except (ValueError, IndexError):
            continue
        if o["type"] and re.fullmatch(r"[a-z]{1,16}", o["type"]):
            out.append(o)
    return out


def stderr_progress(out):
    """(frame, meteors) from the end of the stderr of FMDT: each frame it writes "(II) Frame n°N ... 'meteor': M"
    (fmdt-detect, overwritten with \r): how far it went and how many meteors it has, at no cost. (None, None) else."""
    try:
        with open(os.path.join(out, "stderr.log"), "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 4096))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return None, None
    found = [m for m in STDERR_RE.finditer(tail)]
    frame = int(found[-1].group(1)) if found else None
    meteors = next((int(m.group(2)) for m in reversed(found) if m.group(2)), None)
    return frame, meteors


def live_step(out, total, done, before=None):
    """What FMDT found so far, in live.json (for the visitors of the session): how far it went and its meteors from its
    stderr; with the logs of the frames (a request with live tracks: --log-path), the meteors of the newest complete
    log (the one before the newest: the newest may be being written), and the older logs removed (a night would leave
    a million files). done: frames sent so far. before: what the last step wrote (kept when a log has no table)."""
    frame, meteors = stderr_progress(out)
    j = {"frame": frame, "sent": done, "total": total, "utc": admin._now(), "meteors": meteors,
         "tracks": (before or {}).get("tracks", []), "live_tracks": os.path.isdir(os.path.join(out, LIVE_DIR))}
    d = os.path.join(out, LIVE_DIR)
    names = []
    with contextlib.suppress(OSError):
        names = sorted((int(m.group(1)), n) for n in os.listdir(d) for m in [LOG_RE.fullmatch(n)] if m)
    if len(names) >= 2:
        lf, name = names[-2]
        text = ""
        with contextlib.suppress(OSError), open(os.path.join(d, name), encoding="utf-8", errors="replace") as f:
            text = f.read(64 * 2 ** 20)
        if "# Tracks [" in text:   # else (a log cut, or none yet): the tracks of the step before stay
            met = [t for t in parse_log_tracks(text) if t["type"] == "meteor"]
            j.update(tracks=met[-LIVE_TRACKS:], frame=lf if frame is None else frame, meteors=len(met) if meteors is None else meteors)
        for _, n in names[:-2]:
            with contextlib.suppress(OSError):
                os.remove(os.path.join(d, n))
    with contextlib.suppress(OSError):
        admin.write_json(out, LIVE_FILE, j, indent=None)
    return j


def live_end(out):
    """The logs of a run that ended (well or not) and its live.json: removed, tracks.txt is what stays."""
    d = os.path.join(out, LIVE_DIR)
    with contextlib.suppress(OSError):
        for n in os.listdir(d):
            if LOG_RE.fullmatch(n) or n.endswith("_hexa.txt"):
                os.remove(os.path.join(d, n))
        os.rmdir(d)
    with contextlib.suppress(OSError):
        os.remove(os.path.join(out, LIVE_FILE))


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


def _kill(proc):
    if proc is not None and proc.poll() is None:
        with contextlib.suppress(OSError):
            os.killpg(proc.pid, signal.SIGKILL)


def run(catalog, r, fmdt, opts, max_s, say=lambda m: None, data_roots=None, known=None):
    """Run one claimed request. Returns the changes of the request (state done or failed, and what to say).
    max_s None: twice the duration of the session, and an hour."""
    out = os.path.join(catalog, "runs", r["id"])
    vals, err = check_fmdt_params(r.get("fmdt") if isinstance(r.get("fmdt"), dict) else {})   # checked again: the file of the queue is only a file
    if err:
        return {"state": "failed", "error": "settings: " + err}
    extra, err = check_fmdt_more(r.get("fmdt_more"))
    if err:
        return {"state": "failed", "error": "settings: " + err}
    more_opts, err = check_fmdt_extra(r.get("fmdt_extra") or "", known, field_options(extra))   # against the --help of this FMDT
    if err:
        return {"state": "failed", "error": "settings: " + err}
    try:
        os.makedirs(out)
        os.chmod(out, 0o755)
    except FileExistsError:
        return {"state": "failed", "error": "runs/%s exists already: nothing overwritten" % r["id"]}
    except OSError as e:
        return {"state": "failed", "error": "runs/%s cannot be made: %s" % (r["id"], e.strerror or e)}
    t0, pipe, proc, fd, timer, expired = time.time(), os.path.join(out, ".frames"), None, None, None, []
    info = {"request": r["id"], "dataset": r["dataset"], "session": r["session"], "fmdt": vals, "started_utc": admin._now()}
    if extra:
        info["fmdt_more"] = extra
    if more_opts:
        info["fmdt_extra"] = " ".join(more_opts)
    try:
        folder = session_folder(catalog, r, data_roots or model_roots(catalog))
        night = replay.Night(folder)
        night.refresh(max_age=0)
        if not night.segs:
            raise RunError("no frame in this session")
        if night.has_video():
            # (the black level and the shift of the acquisition are for the frames of the camera, which are gone)
            raise RunError("frames kept as an 8-bit video (H.264) in this session: they are not what the acquisition gave to FMDT")
        shapes = {(s.w, s.h, s.fmt) for s in night.segs}
        if len(shapes) > 1:
            raise RunError("frames of several sizes or formats in this session: %s" % sorted(shapes))
        w, h, fmt = shapes.pop()
        if fmt not in AUTO_SHIFT:
            raise RunError("frames in %s: not converted to 8 bits as the acquisition did (Mono8, Mono12, Mono12p)" % fmt)
        if not (0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE):
            raise RunError("frames of %d x %d: not a camera of ours" % (w, h))
        if fmt == "Mono12p" and (w * h) % 2:
            raise RunError("Mono12p frames of an odd number of pixels: the acquisition never sent those to FMDT")
        if _numpy() is None and w * h > SLOW_PIXELS:
            raise RunError("numpy is not installed: frames of %d x %d would take about ten times the length of the night "
                           "(requirements.txt)" % (w, h))
        sessions, levels = session_files(folder), black_levels(folder)
        per_seg = [settings_of(sessions, s.utc0, fmt) for s in night.segs]
        assumed = sum(not p["written"] for p in per_seg)
        fps = night.segs[0].fps or 25.0
        if max_s is None:
            max_s = 2 * night.total / fps + 3600
        info.update(frames=night.total, width=w, height=h, pixel_format=fmt,
                    shift=sorted({p["shift"] for p in per_seg}), shift_from="the session files of the acquisition (-1: its own table)" if not assumed
                    else "ASSUMED for %d of %d segments (the acquisition did not write it): the table of basler_meteor_night" % (assumed, len(per_seg)),
                    black="fmdt_index.csv of the night (FMDT_Black, by the time of each frame, within its run of the acquisition)" if levels[0]
                    else "the fixed level of the session files" if all(p["black"] is not None for p in per_seg)
                    else "median of each frame: the night left no black levels, so this run is NOT the input FMDT had during the night",
                    not_reproduced="the options changed live during the night and its restarts of FMDT: this is one FMDT over the whole session",
                    max_hours=round(max_s / 3600, 2))
        live_tracks = r.get("live_tracks") is True   # the tracks drawn live: FMDT writes a log per frame (slower)
        if live_tracks:
            os.makedirs(os.path.join(out, LIVE_DIR), exist_ok=True)
        cmd = command(fmdt, vals, pipe, opts, extra, os.path.join(out, LIVE_DIR) if live_tracks else None, more_opts)
        info["command"] = " ".join(shlex.quote(c) for c in cmd)
        with open(os.path.join(out, "fmdt_params.txt"), "w") as f:
            f.write("hyst=%s/%s knn=%s ddev=%s" % (vals["hyst_lo"], vals["hyst_hi"], vals["knn_d"], vals["trk_ddev"])
                    + "".join(" %s=%s" % (k, v) for k, v in (extra or {}).items())
                    + (" extra=%s" % " ".join(more_opts) if more_opts else "")
                    + (" opts=%s" % " ".join(opts) if opts else "") + "\n")
        os.mkfifo(pipe, 0o600)
        say("%s: %s / %s, %d frames %dx%d %s -> FMDT" % (r["id"], _plain(r["dataset"]), _plain(r["session"]), night.total, w, h, fmt))
        with open(os.path.join(out, "tracks.txt.part"), "w") as fo, open(os.path.join(out, "stderr.log"), "w") as fe:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe, cwd=out, start_new_session=True)
        # the bound holds even when FMDT stops reading (a write would wait for ever): FMDT is ended, the write fails
        timer = threading.Timer(max(1.0, max_s - (time.time() - t0)), lambda: (expired.append(1), _kill(proc)))
        timer.daemon = True
        timer.start()
        fd = _open_pipe(pipe, proc)
        _write_all(fd, RAW_MAGIC + struct.pack("<II", w, h))
        last, blacks, how = time.monotonic(), set(), {"exact": 0, "before": 0, "first": 0, "fixed": 0, "median": 0}
        seen, lj = time.monotonic(), None
        for g in range(night.total):
            b8, used, hw = frame8(night, g, levels, per_seg, w, h, fmt)
            how[hw] += 1
            if len(b8) != w * h:
                raise RunError("frame %d is %d bytes, not %d x %d: its segment is not the size of its session file" % (g, len(b8), w, h))
            blacks.add(used)
            try:
                _write_all(fd, b8)
            except BrokenPipeError:
                if expired:
                    raise RunError("longer than %g h: stopped at frame %d of %d" % (max_s / 3600, g, night.total))
                raise RunError("FMDT stopped reading at frame %d of %d (exit %s): see stderr.log" % (g, night.total, proc.poll()))
            if expired:
                raise RunError("longer than %g h: stopped at frame %d of %d" % (max_s / 3600, g, night.total))
            if time.monotonic() - seen > LIVE_EVERY:   # what FMDT found so far, for the viewers of the session
                seen = time.monotonic()
                lj = live_step(out, night.total, g + 1, lj)
            if time.monotonic() - last > PROGRESS_EVERY:
                last = time.monotonic()
                update(catalog, r["id"], progress=round(100.0 * g / night.total, 1))
        os.close(fd)
        fd = None
        info.update(black_levels=[min(blacks), max(blacks)] if blacks else None, black_frames={k: v for k, v in how.items() if v})
        try:
            rc = proc.wait(timeout=max(60.0, max_s - (time.time() - t0)))
        except subprocess.TimeoutExpired:
            raise RunError("FMDT did not end after its last frame")
        if expired:
            raise RunError("longer than %g h: FMDT was stopped after its last frame" % (max_s / 3600))
        info["exit"] = rc
        if rc != 0:
            raise RunError("FMDT ended with exit code %d: see stderr.log" % rc)
        os.replace(os.path.join(out, "tracks.txt.part"), os.path.join(out, "tracks.txt"))
        with open(os.path.join(out, "tracks.txt"), "rb") as f:
            info["tracks_sha256"] = hashlib.sha256(f.read()).hexdigest()
        tr = replay.parse_tracks(os.path.join(out, "tracks.txt"))
        info.update(tracks=len(tr), meteors=sum(1 for t in tr if t["type"] == "meteor"), ended_utc=admin._now(),
                    seconds=round(time.time() - t0, 1))
        return {"state": "done", "progress": 100, "tracks": info["tracks"], "meteors": info["meteors"], "seconds": info["seconds"]}
    except Exception as e:   # whatever the data or FMDT do, the request fails with the reason; the runner goes on
        msg = str(e) if isinstance(e, (RunError, OSError, ValueError)) else "%s: %s" % (type(e).__name__, e)
        info.update(error=msg, ended_utc=admin._now())
        return {"state": "failed", "error": msg}
    finally:
        if timer is not None:
            timer.cancel()
        if fd is not None:
            os.close(fd)
        if proc is not None:
            _kill(proc)
            proc.wait()
        with contextlib.suppress(OSError):
            os.remove(pipe)
        with contextlib.suppress(OSError):
            os.remove(os.path.join(out, "tracks.txt.part"))
        live_end(out)   # the logs read while it ran: tracks.txt is what stays
        with contextlib.suppress(OSError):   # a full disk here must not stop the runner: the request says what happened
            with open(os.path.join(out, "run.json"), "w") as f:
                json.dump(info, f, indent=1)
        for n in (os.listdir(out) if os.path.isdir(out) else []):
            if os.path.isfile(os.path.join(out, n)) and not os.path.islink(os.path.join(out, n)):
                with contextlib.suppress(OSError):
                    os.chmod(os.path.join(out, n), 0o644)


def model_roots(catalog):
    """The data roots catalog.toml names (when the runner is given none)."""
    return model.load(catalog)["catalog"]["data_roots"]


@contextlib.contextmanager
def only_runner(catalog):
    """One runner at a time on a catalog: a lock held while it runs (runs/.runner.lock)."""
    d = os.path.join(catalog, "runs")
    os.makedirs(d, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(d, 0o755)
    fd = admin.lock_file(os.path.join(d, ".runner.lock"), 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RunError("another runner is running on this catalog")
        yield
    finally:
        os.close(fd)


def serve(catalog, fmdt, opts=None, once=False, max_hours=None, poll=30.0, say=print, data_roots=None):
    """Run the requests as they come (once: those waiting now, then stop). Returns the number run.
    max_hours None: twice the duration of each session, and an hour."""
    opts = shlex.split(DEFAULT_OPTS if opts is None else opts)
    if not (os.path.isfile(fmdt) and os.access(fmdt, os.X_OK)):
        raise RunError("FMDT not found or not executable: %s" % fmdt)
    roots = [os.path.realpath(r) for r in data_roots] if data_roots else model_roots(catalog)
    for r in roots:
        if not os.path.isdir(r) or r == os.sep:
            raise RunError("data root %s: not a folder of data" % r)
    with only_runner(catalog):
        for rid in interrupted(catalog):
            say("%s: was running when the runner stopped: failed (interrupted)" % rid)
        me = probe(fmdt)
        say("FMDT: %s" % (me["version_line"] or "no version said (--version)"))
        if not me["options"]:
            say("FMDT: its --help lists no options: requests with FMDT_EXTRA will fail")

        def ask_stop(sig, frame):
            raise KeyboardInterrupt

        old = signal.signal(signal.SIGTERM, ask_stop)
        n = 0
        try:
            while True:
                for rid in queue_beyond(catalog):
                    say("%s: beyond the %d oldest waiting: failed" % (rid, admin.QUEUE_MAX))
                say_runner(catalog, me, opts)   # alive, and what it runs
                r = claim(catalog)
                if r is None:
                    if once:
                        return n
                    time.sleep(poll)
                    continue
                try:
                    ch = run(catalog, r, fmdt, opts, None if max_hours is None else max_hours * 3600, say, roots, me["options"])
                except KeyboardInterrupt:
                    update(catalog, r["id"], state="failed", ended_utc=admin._now(), error="interrupted: the runner was stopped")
                    raise
                try:
                    update(catalog, r["id"], ended_utc=admin._now(), **ch)
                except RunError as e:   # the file of the request went away meanwhile
                    say(_plain(e))
                say("%s: %s%s" % (r["id"], ch["state"], (": " + _plain(ch["error"])) if ch.get("error") else
                                   " (%d tracks, %d meteors, %.0f s)" % (ch["tracks"], ch["meteors"], ch["seconds"])))
                n += 1
        except KeyboardInterrupt:
            say("stopped")
            return n
        finally:
            signal.signal(signal.SIGTERM, old)


def run_tracks(catalog, rid, dataset, session, total, size=None):
    """(what the run was, its tracks placed on the frames of the session) for a run of this session that ended well,
    None otherwise. FMDT's frames are the session's: no index. The tracks are those the run wrote (sha256 of run.json):
    a tracks.txt changed since is not shown as the run's."""
    d = os.path.join(catalog, "runs", rid)
    if not admin.RID_RE.fullmatch(rid) or os.path.islink(d):
        return None
    info = _read(os.path.join(d, "run.json"))
    if not info or info.get("dataset") != dataset or info.get("session") != session or not info.get("tracks_sha256"):
        return None
    if info.get("frames") != total or (size and (info.get("width"), info.get("height")) != size):
        return None   # the session changed since the run: its frame n may not be FMDT's frame n any more
    tp = os.path.join(d, "tracks.txt")
    try:
        with open(tp, "rb") as f:
            if os.path.islink(tp) or hashlib.sha256(f.read()).hexdigest() != info["tracks_sha256"]:
                return None
    except OSError:
        return None
    out = []
    for t in replay.parse_tracks(tp):
        if not 0 <= t["fbeg"] < total:
            continue
        gb, ge = t["fbeg"], min(max(t["fend"], t["fbeg"]), total - 1)
        out.append(dict(t, gbeg=gb, gend=ge, launch=rid, run=1, approx=False, source="run " + rid,
                        pts=[[gb, t["xbeg"], t["ybeg"]], [ge, t["xend"], t["yend"]]]))
    what = {"id": rid, "utc": info.get("started_utc"), "fmdt": info.get("fmdt"), "black": info.get("black"),
            "shift_from": info.get("shift_from"), "tracks": len(out), "meteors": sum(1 for t in out if t["type"] == "meteor")}
    return what, sorted(out, key=lambda t: t["gbeg"])


def session_runs(catalog, dataset, session):
    """The runs of a session that ended well, the newest first: what a viewer can show next to the night's tracks."""
    out = []
    for r in admin.requests(catalog):
        rid = str(r.get("id", ""))
        if r.get("state") == "done" and r.get("dataset") == dataset and r.get("session") == session and admin.RID_RE.fullmatch(rid) \
                and "tracks.txt" in results(catalog, rid):
            out.append({"id": rid, "utc": r.get("utc"), "fmdt": r.get("fmdt"), "note": r.get("note"),
                        "tracks": r.get("tracks"), "meteors": r.get("meteors")})
    return sorted(out, key=lambda r: r["id"][1:17], reverse=True)


def results(catalog, rid):
    """The files of a run (name -> size), {} when it has none."""
    d = os.path.join(catalog, "runs", rid)
    try:
        return {n: os.path.getsize(os.path.join(d, n)) for n in sorted(os.listdir(d))
                if n in RESULT_FILES and os.path.isfile(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n))}
    except OSError:
        return {}
