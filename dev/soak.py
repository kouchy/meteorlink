#!/usr/bin/env python3
"""The endurance bench of MeteorLink Campaign: many short nights in a row, and what grows from one to the next.

The real server (campaign.py serve) is started in a folder of its own, with a home of its own (its state, its
configuration, the per-frame logs of FMDT) and a PATH that holds only the few programs listed in PROGRAMS: no systemd,
no pkexec, no udisks, so that nothing of the machine is started, mounted or set. Then, N times: a night is started
through /api/start as the Start tab does (a camera of the bench, or a real driver with --drivers-dir and --camera),
runs --night-s seconds while a thread asks what a page asks during a night (the status, the list of the nights, the
timeline of the night, its newest frame), ends by itself, and the bench notes one row of soak.csv: the memory, the open
files and the threads of the server, the processes of the bench left, the size and the number of files of each folder,
the answer times.

At the end, the verdict: each quantity is bounded, or grows (its slope per night, after the first nights). The folder
of the nights grows by design (one folder per night): it is said apart.

    python3 -B dev/soak.py --nights 200                      # the camera and the stand-in for FMDT of the bench
    python3 -B dev/soak.py --nights 100 --fmdt-bin ~/software/fmdt/build/bin/fmdt-detect-opt-no-fail
    python3 -B dev/soak.py --nights 20 --night-s 46 --keeper --meteor-every-s 23   # each night with a keeper in witness mode, judged
    python3 -B dev/soak.py --nights 50 --dir ~/soak --nights-dir /mnt/disk/soak   # where to work, and the nights on a disk
                                                                                  # (both kept; a temporary folder is removed)

Exit code: 2 when a night did not finish; else, with --strict, 1 when a quantity that should be bounded grows or
something went wrong (a request of the page failed, a run of FMDT left unpacked, a Traceback of the server); else 0.
Standard library only. The bench signals only its server and the processes whose command names its folders.

Beside an installed Campaign of the same user, one thing is shared and said in docs/dev/testing.md: the installed
one sees a night of the bench as a night of the machine (its processor mode "performance during nights" follows it).
"""

import argparse
import datetime as dt
import http.client
import json
import os
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE_FMDT = os.path.join(ROOT, "dev", "fake_fmdt.py")
# The only programs the server and the nights of the bench find: readers and encoders. Nothing that starts a unit,
# mounts a disk or sets the machine (systemctl, udisksctl, pkexec, nmcli... are left out on purpose).
PROGRAMS = ("ffmpeg", "ffprobe", "stdbuf", "nice", "ionice", "sh", "ps", "df", "lsblk", "chronyc")

MANIFEST = '''contract = 1
name = "soak"
label = "Bench camera"
description = "The camera of dev/soak.py: 8-bit frames with a point that crosses the sky now and then."
binary = "meteorlink-soak"
platforms = ["linux", "darwin"]
kind = "frames"
simulated = true
pixel_formats = ["Mono8"]
fmdt = true
codecs = ["none", "zstd"]
ram_mb = 32

[frame]
size = "settings"
min = [%(w)d, %(h)d]
max = [%(w)d, %(h)d]

[[rates]]
pixel_format = "Mono8"
width = %(w)d
height = %(h)d
fps = %(fps)d
gb_per_hour = %(gbh).3f

[[settings]]
name = "pixel_format"
label = "Pixel format"
type = "enum"
choices = ["Mono8"]
default = "Mono8"
applies = "start"
help = "8 bits."
'''

# A driver of contract 1 on drivers/common/mldriver.py (the writer of the segments, the feed of FMDT: the real ones).
DRIVER = '''#!/usr/bin/env python3
import os, sys, time
sys.path.insert(0, %(common)r)
import mldriver
W, H, FPS, EVERY = %(w)d, %(h)d, %(fps)d, %(every)d
class Cam(mldriver.Camera):
    model, simulated = "Bench camera", True
    def __init__(self):
        self.k, self.t = 0, None
        self.sky = bytes((3 + (i * 7) %% 3) for i in range(W * H))
    def open(self):
        return {"width": W, "height": H, "pixel_format": "Mono8", "fps": float(FPS)}
    def read(self, timeout):
        self.t = (self.t or time.monotonic()) + 1.0 / FPS
        time.sleep(max(0.0, self.t - time.monotonic()))
        k, self.k = self.k, self.k + 1
        ph = (k + EVERY // 2) %% EVERY   # every EVERY frames (2 s unless asked), a point crosses for 12 frames; the
                                         # first one half a period in: FMDT has started to read by then
        if ph >= 12:
            return self.sky, None, None
        f = bytearray(self.sky)
        x, y = 8 + 3 * ph, 10 + ((k + EVERY // 2) // EVERY) %% (H - 24) + ph
        for dy in range(3):
            o = (y + dy) * W + x
            f[o:o + 3] = b"\\xdc\\xdc\\xdc"
        return bytes(f), None, None
class Soak(mldriver.Driver):
    def probe(self, args): return [{"id": "cam0", "model": "Bench camera", "serial": "1"}]
    def camera(self, cam_id, settings, stop): return Cam()
sys.exit(mldriver.main(os.path.join(os.path.dirname(os.path.abspath(__file__)), "driver.toml"), Soak()))
'''

PRESET = {"format": 1, "name": "fmdt_soak", "label": "Bench", "description": "The preset of dev/soak.py.", "camera": "Bench camera",
          "lens": "", "params": {"hyst_lo": "12", "hyst_hi": "22", "knn_d": "40", "trk_ddev": "7"}, "more": {}, "options": "--trk-all",   # (what a keeper needs)
          "ext_margin": 15, "clips": False, "fmdt_shift": "auto", "fmdt_black": "0"}

# What is noted after each night: (column, what it is, how it should behave, its noise: the growth over the nights
# judged that says nothing, in its unit).
# bounded: must not grow with the number of nights. grows: one more night, one more folder (said, not blamed).
COLUMNS = (
    ("srv_rss_mb", "memory of the server (MB)", "bounded", 3.0),
    ("srv_fds", "open files of the server", "bounded", 2.0),
    ("srv_threads", "threads of the server", "bounded", 2.0),
    ("procs", "processes of the bench left after the night", "bounded", 1.0),
    ("procs_rss_mb", "memory of all the processes of the bench (MB)", "bounded", 4.0),
    ("state_files", "files of the state folder", "bounded", 2.0),
    ("state_kb", "size of the state folder (kB)", "bounded", 64.0),
    ("share_files", "files of the per-frame logs of FMDT (internal disk)", "bounded", 2.0),
    ("share_kb", "size of the per-frame logs of FMDT (kB)", "bounded", 64.0),
    ("config_files", "files of the configuration folder", "bounded", 2.0),
    ("runtime_files", "files of the runtime folder (FIFOs)", "bounded", 2.0),
    ("srv_log_kb", "log of the server (kB)", "bounded", 64.0),
    ("status_ms", "/api/status, median (ms)", "bounded", 15.0),
    ("sources_ms", "/api/replay/sources, median (ms)", "bounded", 15.0),
    ("storage_ms", "/api/storage, median (ms)", "bounded", 15.0),
    ("info_ms", "/api/replay/info of the night running, median (ms)", "bounded", 15.0),
    ("frame_ms", "/api/replay/frame.png, newest frame, median (ms)", "bounded", 15.0),
    ("night_s", "a night, from its start to the next one (s)", "bounded", 3.0),
    ("nights_files", "files of the folder of the nights", "grows", 0.0),
    ("nights_kb", "size of the folder of the nights (kB)", "grows", 0.0),
)
EXTRA = ("night", "t", "status", "unpacked_runs", "status_max_ms", "sources_max_ms", "info_max_ms", "frame_max_ms", "errors",
         "meteors", "events", "live_events", "would_remove", "removed", "keeper")   # (with --keeper)


# ------------------------------------------------------------------------------------------------------------------ #
# The verdict
# ------------------------------------------------------------------------------------------------------------------ #
def slope(values):
    """The slope of a series per step, robust to a few outliers: the median of the slopes of all the pairs
    (Theil-Sen). None with fewer than 2 values."""
    pts = [(i, v) for i, v in enumerate(values) if v is not None]
    if len(pts) < 2:
        return None
    if len(pts) > 400:   # pairs of a sample: enough for a median, and bounded
        step = len(pts) / 400.0
        pts = [pts[int(i * step)] for i in range(400)]
    return statistics.median((b[1] - a[1]) / (b[0] - a[0]) for k, a in enumerate(pts) for b in pts[k + 1:])


def warmup(n):
    """The first nights left out of the verdict: the caches fill, the memory of Python settles."""
    return min(max(3, n // 5), max(0, n - 3))


def _grows(vals, noise):
    """(grows, slope, growth over the span) of a series that may have holes (None)."""
    seen = [i for i, v in enumerate(vals) if v is not None]
    s = slope(vals)
    if s is None or len(seen) < 4:
        return False, s, 0.0
    total = s * (seen[-1] - seen[0])
    real = [vals[i] for i in seen]
    half = len(real) // 2
    return total > noise and statistics.median(real[half:]) > statistics.median(real[:half]), s, total


def verdict(values, noise):
    """(grows, slope per night, growth over the nights judged) of one quantity. It grows when its robust slope, over
    the nights after the warm-up, adds up to more than `noise` (in its unit) and the second half of these nights is
    above the first (a slope, not a step that came once). The last third of the run is judged alone as well: a leak
    that starts late is a leak. The nights without a measure keep their place (the slope is per night)."""
    vals = list(values[warmup(len(values)):])
    whole = _grows(vals, noise)
    late = _grows(vals[len(vals) - len(vals) // 3:], noise) if len(vals) >= 30 else (False, None, 0.0)
    return late if late[0] and (not whole[0] or late[1] > whole[1]) else whole   # the steeper of the two is said


def troubles(rows):
    """What went wrong during the run, apart from what grows: the nights that did not finish, the requests of the
    page that failed, the runs of FMDT left unpacked, the answer times missing (the thread that asks ended)."""
    out = []
    bad = [r for r in rows if r.get("status") != "finished"]
    if bad:
        out.append("%d night(s) did not finish: %s" % (len(bad), "; ".join("%s (%s)" % (r.get("night"), r.get("status")) for r in bad[:5])))
    n = sum(int(r.get("errors") or 0) for r in rows)
    if n:
        out.append("%d request(s) of the page failed" % n)
    n = sum(int(r.get("unpacked_runs") or 0) for r in rows)
    if n:
        out.append("%d run(s) of FMDT left unpacked" % n)
    n = sum(1 for r in rows if r.get("status") == "finished" and r.get("status_ms") is None)
    if n:
        out.append("%d night(s) without answer times" % n)
    bad = [r for r in rows if r.get("keeper") not in (None, "", "ok")]
    if bad:
        out.append("the keeper of %d night(s) did not do what the night asked: %s"
                   % (len(bad), "; ".join("%s (%s)" % (r.get("night"), r.get("keeper")) for r in bad[:5])))
    return out


def _column(path, name):
    """The whole numbers of one column of a .csv with a header line (the lines that are not a row are left out)."""
    out = []
    with open(path, errors="replace") as f:
        head = f.readline().strip().split(",")
        if name not in head:
            return out
        i = head.index(name)
        for line in f:
            c = line.rstrip("\n").split(",")
            if len(c) == len(head) and c[i].isdigit():
                out.append(int(c[i]))
    return out


def keeper_check(out, margin_s, fps):
    """What the keeper of a night did, judged WITHOUT its code, from what the night left: the final tracks table of
    each run of FMDT (tracks.txt, which the keeper never reads to decide: it follows the per-frame logs), the index
    of FMDT, the .csv of the segments and of the events, and the journal of the keeper.

    Returns {"meteors", "events", "would_remove", "keeper"}: keeper is "ok", or what is wrong. Wrong: a frame of a
    meteor of FMDT, or one within the margin around it, that is recorded and in no event; a segment the keeper would
    remove while such a frame of it was in no event yet (not judged: the frames FMDT never looked at, which a keeper
    keeps too); a frame in two events; no meteor at all (the scenario of the bench has some); a launch whose last
    turn did not end well. A night has several launches when its runner was started again: each numbers its frames
    from 0, so a frame is (the number of its launch, its Frame_Index) everywhere here. A segment, a run or a part of
    the index that the records of the launches give to no launch is of launch 0."""
    import bisect
    import re
    sys.path.insert(0, ROOT)
    from meteorlink.recording import launches, replay
    j = os.path.join
    rec, ev, margin = j(out, "recording"), j(out, "events"), int(round(margin_s * fps))
    lines = []
    try:
        with open(j(ev, "keeper.jsonl")) as f:
            lines = [json.loads(x) for x in f if x.strip()]
    except (OSError, ValueError) as e:
        return {"meteors": None, "events": None, "live_events": None, "would_remove": None, "keeper": "no journal (%s)" % e}
    if not any(x.get("keeper") == "started" for x in lines):
        return {"meteors": None, "events": None, "live_events": None, "would_remove": None, "keeper": "its journal has no start"}
    told_l = launches.Launches(j(out, "acquisition")).refresh()
    recs = [e["record"] for e in told_l.list if not e["record"].get("unreadable")]
    by_name = {r["launch"]: r["n"] for r in recs}
    seg = {}
    for n in sorted(os.listdir(rec)):
        if n.endswith(".csv"):
            L = (told_l.of(n) or (0,))[0]
            seg[n[:-4]] = [(L, x) for x in _column(j(rec, n), "Frame_Index")]
    stored = sorted(x for v in seg.values() for x in v)
    index, pos, L = {}, 0, 0
    with open(j(out, "fmdt", "live", "fmdt_index.csv"), "rb") as f:
        for raw in f:
            if b"FMDT_Session" in raw:   # the part of a launch starts where its record noted the size of the index
                at = pos + raw.index(b"FMDT_Session")   # (after a power cut a header may follow half a row on its line)
                L = max((r["n"] for r in recs if r["index_size"] <= at), default=0)
            pos += len(raw)
            c = raw.decode(errors="replace").split(",")
            if len(c) >= 3 and c[0].isdigit() and c[1].isdigit() and c[2].isdigit():
                index[(L, int(c[0]), int(c[1]))] = int(c[2])
    need, meteors, lost = [], 0, 0
    live = j(out, "fmdt", "live")
    for d in sorted(os.listdir(live) if os.path.isdir(live) else []):
        name, _, run = d.rpartition("_run_")
        L = by_name.get(name, 0)
        for t in replay.parse_tracks(j(live, d, "tracks.txt")) if run.isdigit() else []:
            if t["type"] != "meteor":
                continue
            a, b = index.get((L, int(run), t["fbeg"])), index.get((L, int(run), t["fend"]))
            if a is None or b is None:
                lost += 1
                continue
            meteors += 1
            need.append(((L, a - margin), (L, b + margin)))
    names = sorted(n[:-4] for n in os.listdir(ev) if n.startswith("evt_") and n.endswith(".csv"))
    of = {}
    for n in names:   # (the name of an event says its launch: evt_<time>_L<launch>_F<first Frame_Index>)
        m = re.search(r"_L(\d+)_F\d+$", n)
        of[n] = [(int(m.group(1)) if m else 0, x) for x in _column(j(ev, n + ".csv"), "Frame_Index")]
    kept = [x for n in names for x in of[n]]
    twice, kept = len(kept) - len(set(kept)), set(kept)
    wanted = set()
    for a, b in need:
        wanted.update(stored[bisect.bisect_left(stored, a):bisect.bisect_right(stored, b)])
    # a segment may go once what is to be kept of it is in an event: judged line by line, with the events the
    # journal had told BEFORE the line (an event written after it would not have saved the frames)
    # (a keeper stopped between the writing of an event and its line leaves an event without a line: the keeper
    # that starts after it finds it on the disk, so it counts from that start on)
    would, went, hit, safe, live = set(), set(), [], set(), set()
    told = {x["event"] for x in lines if x.get("event")}
    starts = [i for i, x in enumerate(lines) if x.get("keeper") == "started" and not x.get("after")]
    for i, x in enumerate(lines):
        if x.get("keeper") == "started" and i != starts[0]:
            for n in names:
                if n not in told:
                    safe.update(of[n])
        if x.get("event"):
            safe.update(of.get(x["event"], ()))
            if i < starts[-1]:
                live.add(x["event"])   # written while the night ran, not by the last turn handed over at its end
        elif (x.get("would_remove") is True or x.get("removed") is True) and x.get("segment"):
            (went if x.get("removed") else would).add(x["segment"])   # (in the mode that removes: said when it is gone)
            if wanted.intersection(seg.get(x["segment"], ())) - safe:
                hit.append(x["segment"])
    wrong = []
    # the segments whose images are not there: each was said by the keeper, and is in the register of the night
    absent = {s for s in seg if not any(os.path.exists(j(rec, s + e)) for e in (".bin", ".binz"))}
    try:
        with open(j(ev, "removed.jsonl")) as f:
            reg = {os.path.splitext(json.loads(x)["segment"])[0] for x in f.read().splitlines() if x.strip()}
    except (OSError, ValueError, KeyError, TypeError):
        reg = set()
    if absent - went or absent - reg:
        wrong.append("%d segment(s) without images that the keeper did not say it removed, or that are not in the register: %s"
                     % (len((absent - went) | (absent - reg)), sorted((absent - went) | (absent - reg))[0]))
    if went - absent:
        wrong.append("%d segment(s) the keeper says it removed are there" % len(went - absent))
    for L in sorted({x.get("launch") for x in lines if x.get("keeper") == "started"}, key=str):
        ended = [x for x in lines if x.get("keeper") == "ended" and x.get("launch") == L]
        if not ended:
            wrong.append("launch %s: it never ended" % L)
        elif not ended[-1].get("ok") or not ended[-1].get("over") or ended[-1].get("why") or ended[-1].get("missing") or ended[-1].get("unread"):
            wrong.append("launch %s: its last turn: %s" % (L, ended[-1].get("why") or ("the launch is not over" if not ended[-1].get("over")
                                                           else "frames to keep in no event, or files not read")))
    for r in recs:   # a launch no keeper ever looked at (the runner was started again, and the one after it did not)
        if not any(x.get("keeper") == "started" and x.get("launch") == r["n"] for x in lines):
            wrong.append("launch %d: no keeper" % r["n"])
    if not meteors:
        wrong.append("FMDT found no meteor")
    nobody = [n for n, v in seg.items() if v and v[0][0] == 0]
    if recs and nobody:   # (their meteors would be looked for in no stored frame: never taken for kept)
        wrong.append("%d segment(s) the records give to no launch: %s" % (len(nobody), nobody[0]))
    if lost:
        wrong.append("%d meteor(s) of FMDT are not in its index" % lost)
    if wanted - kept:
        wrong.append("%d frame(s) of a meteor or of its margin in no event (from Frame_Index %d)" % (len(wanted - kept), min(wanted - kept)[1]))
    if hit:
        wrong.append("%d time(s) it would remove a segment that holds a frame of a meteor or of its margin not yet in an event: %s" % (len(hit), hit[0]))
    if twice:
        wrong.append("%d frame(s) in two events" % twice)
    if kept - set(stored):
        wrong.append("%d frame(s) of the events are in no segment" % len(kept - set(stored)))
    def of_meteor(n):   # (an event may also hold frames FMDT did not look at: a short hole, kept as it is)
        try:
            with open(j(ev, n + ".json")) as f:
                return "meteor" in (json.load(f).get("why") or [])
        except (OSError, ValueError, AttributeError):
            return True
    return {"meteors": meteors, "events": sum(of_meteor(n) for n in names), "live_events": len(live), "would_remove": len(would),
            "removed": len(absent), "keeper": "; ".join(wrong) or "ok"}


def report(rows, out=sys.stdout):
    """Prints the verdict of each quantity; returns the columns that should be bounded and grow."""
    bad = []
    n = len(rows)
    judged = max(1, n - warmup(n) - 1)
    out.write("\n%d night(s), the first %d left out of the verdict (warm-up). A quantity grows when it takes more than its\n"
              "noise over the nights judged: a leak slower than noise / %d per night is not seen by a run this long.\n"
              % (n, warmup(n), judged))
    out.write("%-58s %10s %10s %12s %12s  %s\n" % ("quantity", "first", "last", "per night", "per 365", "verdict"))
    for col, what, kind, noise in COLUMNS:
        vals = [r.get(col) for r in rows]
        seen = [v for v in vals if v is not None]
        if not seen:
            continue
        grows, s, total = verdict(vals, noise)
        year = "%+.4g" % (s * 365) if s is not None else "-"
        if kind == "grows":
            word = "grows by design"
        elif grows:
            word = "GROWS (+%.4g over the nights judged)" % total
            bad.append(col)
        else:
            word = "bounded"
        out.write("%-58s %10.4g %10.4g %12s %12s  %s\n" % (what, seen[0], seen[-1], "%+.4g" % s if s is not None else "-", year, word))
    return bad


# ------------------------------------------------------------------------------------------------------------------ #
# Measures
# ------------------------------------------------------------------------------------------------------------------ #
def tree(path):
    """(files, kB) of a folder, 0 when it is not there. Sizes as written (not the blocks of the disk)."""
    files = size = 0
    for d, dirs, names in os.walk(path):
        files += len(names) + len(dirs)
        for n in names:
            try:
                size += os.lstat(os.path.join(d, n)).st_size
            except OSError:
                pass
    return files, size / 1024.0


def ps_rows():
    """[(pid, rss kB, command)] of every process this user can see."""
    try:
        out = subprocess.run(["ps", "-axo", "pid=,rss=,command="], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in out.splitlines():
        p = line.split(None, 2)
        if len(p) == 3 and p[0].isdigit() and p[1].isdigit():
            rows.append((int(p[0]), int(p[1]), p[2]))
    return rows


def of_bench(rows, *folders):
    """The processes whose command names a folder of the bench (the server, the runners, the drivers, FMDT, the
    packing of the logs), this program left out."""
    return [r for r in rows if any(f in r[2] for f in folders) and r[0] != os.getpid() and "soak.py" not in r[2]]


def fds_threads(pid):
    """(open files, threads) of a process, None for what this system does not tell."""
    try:
        fds = len(os.listdir("/proc/%d/fd" % pid))
        with open("/proc/%d/status" % pid) as f:
            th = next((int(x.split()[1]) for x in f if x.startswith("Threads:")), None)
        return fds, th
    except OSError:
        pass
    fds = th = None
    try:   # macOS
        out = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "0-9999"], capture_output=True, text=True, timeout=20).stdout
        fds = max(0, len(out.splitlines()) - 1)
        out = subprocess.run(["ps", "-M", "-p", str(pid)], capture_output=True, text=True, timeout=20).stdout
        th = max(0, len(out.splitlines()) - 1)
    except (OSError, subprocess.SubprocessError):
        pass
    return fds, th


class Poller(threading.Thread):
    """Asks the server what a page asks, every period seconds; the answer times, per path, since the last take()."""

    def __init__(self, call, period):
        super().__init__(daemon=True)
        self.call, self.period = call, period
        self.night = None            # the folder of the night running (None between two nights)
        self.lock = threading.Lock()
        self.ms, self.errors = {}, 0
        self.stop = threading.Event()

    def ask(self, name, path):
        t0 = time.monotonic()
        code = self.call(path, raw=True)[0]
        with self.lock:
            if code == 200:
                self.ms.setdefault(name, []).append((time.monotonic() - t0) * 1000.0)
            elif not (name in ("info", "frame") and code in (404, 409, 503)):   # a night that has no frame yet
                self.errors += 1

    def run(self):
        while not self.stop.is_set():
            t0 = time.monotonic()
            self.ask("status", "/api/status?every=2")
            self.ask("sources", "/api/replay/sources")
            self.ask("storage", "/api/storage")
            night = self.night
            if night:
                q = urllib.parse.urlencode({"folder": night})
                self.ask("info", "/api/replay/info?%s&all=0&since=0" % q)
                self.ask("frame", "/api/replay/frame.png?%s&g=-1" % q)
            self.stop.wait(max(0.05, self.period - (time.monotonic() - t0)))

    def take(self):
        with self.lock:
            ms, self.ms, err, self.errors = self.ms, {}, self.errors, 0
        out = {"errors": err}
        for k in ("status", "sources", "storage", "info", "frame"):
            v = ms.get(k) or []
            out[k + "_ms"] = round(statistics.median(v), 2) if v else None
            out[k + "_max_ms"] = round(max(v), 1) if v else None
        return out


# ------------------------------------------------------------------------------------------------------------------ #
# The bench
# ------------------------------------------------------------------------------------------------------------------ #
class Bench:
    def __init__(self, a, work):
        self.a, self.work = a, os.path.realpath(work)
        j = lambda *p: os.path.join(self.work, *p)   # noqa: E731
        self.bin, self.home, self.runtime, self.log = j("bin"), j("home"), j("run"), j("campaign.log")
        self.nights = os.path.realpath(a.nights_dir) if a.nights_dir else j("nights")
        self.drivers = os.path.abspath(a.drivers_dir) if a.drivers_dir else j("drivers")
        self.state = os.path.join(self.home, ".local", "state", "meteorlink")
        self.share = os.path.join(self.home, ".local", "share", "meteorlink")
        self.config = os.path.join(self.home, ".config", "meteorlink")
        self.csv = a.csv or j("soak.csv")
        self.srv = self.port = None
        self.rid = None              # the runner of the night this bench started last
        self.compress = a.compress

    def setup(self):
        for d in (self.bin, self.home, self.nights, self.runtime, os.path.join(self.config, "fmdt_presets")):
            os.makedirs(d, exist_ok=True)
        os.chmod(self.runtime, 0o700)
        if not os.path.lexists(os.path.join(self.bin, "python3")):
            os.symlink(sys.executable, os.path.join(self.bin, "python3"))
        for prog in PROGRAMS:
            path = shutil.which(prog)
            if path and not os.path.lexists(os.path.join(self.bin, prog)):
                os.symlink(path, os.path.join(self.bin, prog))
        if not self.a.drivers_dir:
            d = os.path.join(self.drivers, "soak")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "driver.toml"), "w") as f:
                w, h = self.a.size
                f.write(MANIFEST % {"w": w, "h": h, "fps": self.a.fps, "gbh": w * h * self.a.fps * 3600 / 1e9})
            with open(os.path.join(d, "meteorlink-soak"), "w") as f:
                f.write(DRIVER % {"common": os.path.join(ROOT, "drivers", "common"), "w": w, "h": h, "fps": self.a.fps,
                                  "every": max(13, int(round(self.a.meteor_every_s * self.a.fps)))})
            os.chmod(os.path.join(d, "meteorlink-soak"), 0o755)
        with open(os.path.join(self.config, "fmdt_presets", "fmdt_soak.json"), "w") as f:
            json.dump(PRESET, f)
        if self.a.keeper and not self.a.keeper_removes:   # the trial key (campaign/keepkey.py): the nights of this camera, here, are given a witness keeper
            with open(os.path.join(self.config, "keeper_trial.json"), "w") as f:
                json.dump({"camera": self.a.camera, "folder": self.nights, "mode": "witness", "margin_s": self.a.keeper_margin_s, "buffer_s": 0}, f)

    def env(self):
        return {"PATH": self.bin, "HOME": self.home, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": self.runtime}

    def start_server(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        cmd = [sys.executable, "-B", os.path.join(ROOT, "campaign.py"), "serve", "--port", str(self.port), "--bind", "127.0.0.1",
               "--base", self.nights, "--drivers-dir", self.drivers, "--fmdt-bin", self.a.fmdt_bin,
               "--preview-root", os.path.join(self.work, "preview"), "--no-net-watch"]
        self.srv = subprocess.Popen(cmd, env=self.env(), stdout=open(self.log, "a"), stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, cwd=self.work)
        code = self.call("/api/status", tries=120)[0]
        if code != 200:
            raise RuntimeError("the server did not start (see %s)" % self.log)

    def call(self, path, body=None, tries=1, raw=False):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json"} if body is not None else {})
        for _ in range(tries):
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
                    return r.status, data if raw else json.loads(data)
            except urllib.error.HTTPError as e:
                data = e.read()
                try:
                    return e.code, data if raw else json.loads(data or b"{}")
                except ValueError:
                    return e.code, {"error": data[:300].decode("utf-8", "replace")}
            except (OSError, ValueError, http.client.HTTPException):
                time.sleep(0.25)
        return 0, b"" if raw else {}

    def runs(self):
        out = []
        d = os.path.join(self.state, "nights")
        try:
            names = os.listdir(d)
        except OSError:
            names = []
        for n in names:
            try:
                with open(os.path.join(d, n, "run.json")) as f:
                    out.append(json.load(f))
            except (OSError, ValueError):
                pass
        return out

    def alive(self, pid):
        try:
            os.kill(int(pid), 0)
            return True
        except (OSError, ValueError, TypeError):
            return False

    def night(self, k, poller):
        """One night: started as Start does, followed to its end. Returns the row of soak.csv."""
        a = self.a
        name = (dt.date(2031, 1, 1) + dt.timedelta(days=k)).isoformat()
        t0 = time.monotonic()
        body = {"camera": a.camera, "night": name, "settings": {}, "compress": self.compress, "fmdt_preset": "fmdt_soak",
                "fmdt_off": bool(a.no_fmdt), "time_log": True, "segment_s": a.segment_s, "min_free_gb": 0}
        if a.keeper and a.keeper_removes:   # Keep = Meteors only, as Start asks it (the shortest buffer it takes: a night
            # shorter than it removes nothing while it records, and its last turn empties its buffer when it reaches its end)
            body.update(keep="meteors", keep_margin_s=a.keeper_margin_s, keep_buffer_min=a.keeper_buffer_min)
        row = {"night": name, "t": round(time.time(), 1), "status": "not started"}
        for _ in range(3):
            body["until"] = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=a.night_s + 2)).strftime("%Y-%m-%dT%H:%M:%S")
            code, r = self.call("/api/start", body)
            if code == 400 and "compression" in str(r.get("error")) and self.compress != "none":
                self.compress = body["compress"] = "none"   # this Python has no zstd: raw segments
                continue
            if code != 409:
                break
            time.sleep(1.0)   # the night before, not quite over for the server
        if code != 200:
            row["status"] = "start refused: %s" % str(r.get("error"))[:200]
            return row
        out, rid = r.get("out") or "", r.get("runner")
        self.rid = rid
        poller.night = out
        limit = time.monotonic() + a.night_s + a.end_wait_s
        run = {}
        while time.monotonic() < limit:
            run = next((x for x in self.runs() if x.get("out") == out), {})
            if run.get("status") in ("finished", "refused", "failed") and not self.alive((run.get("pids") or {}).get("runner")):
                break
            time.sleep(0.5)
        poller.night = None
        row["status"] = run.get("status") or "no answer of its runner (%s)" % rid
        if row["status"] != "finished":
            row["status"] += ": %s" % str(run.get("error") or "not over %d s after its end" % a.end_wait_s)[:200]
            self.end_nights(30)   # a night that hangs must not make every night after it be refused
        # the logs of FMDT are packed after the night, then removed from the internal disk, by a process of its own:
        # waited for, so that it is not counted. A run is done when its packed file is there and its log folder is not.
        runs_dir = os.path.join(out, "fmdt", "live")
        limit = time.monotonic() + a.pack_wait_s

        def left(d):
            try:
                with open(os.path.join(runs_dir, d, "log_path.txt")) as f:
                    folder = f.read().strip()
            except OSError:
                return False
            return not os.path.isfile(os.path.join(runs_dir, d, "frame_logs.logz")) or os.path.isdir(folder)
        while True:
            unpacked = [d for d in (os.listdir(runs_dir) if os.path.isdir(runs_dir) else []) if left(d)]
            if not unpacked or time.monotonic() >= limit:
                break
            time.sleep(0.5)
        row["unpacked_runs"] = len(unpacked)
        if a.keeper:   # the last turn of the keeper, handed over at the end of the night as the packing is: waited for
            limit, jl = time.monotonic() + a.pack_wait_s, os.path.join(out, "events", "keeper.jsonl")
            while time.monotonic() < limit:
                try:
                    with open(jl) as f:
                        last = f.read().strip().splitlines()[-1:]
                    if last and json.loads(last[0]).get("keeper") == "ended" and not any("keeper.py" in r[2] for r in self.ours()):
                        break
                except (OSError, ValueError):
                    pass
                time.sleep(0.5)
            try:
                row.update(keeper_check(out, a.keeper_margin_s, a.fps))
            except Exception as e:   # noqa: BLE001
                row["keeper"] = "not checked (%s: %s)" % (type(e).__name__, e)
            row["keeper"] = str(row.get("keeper") or "").replace(",", ";").replace("\n", " ")[:300]   # (one cell of soak.csv)
        time.sleep(a.settle_s)
        row.update(self.measure())
        row.update(poller.take())
        row["night_s"] = round(time.monotonic() - t0, 2)
        return row

    def measure(self):
        rows = ps_rows()
        ours = of_bench(rows, self.work, self.nights)
        srv = next((r for r in rows if r[0] == self.srv.pid), None)
        fds, th = fds_threads(self.srv.pid)
        m = {"srv_rss_mb": round(srv[1] / 1024.0, 2) if srv else None, "srv_fds": fds, "srv_threads": th,
             "procs": len(ours), "procs_rss_mb": round(sum(r[1] for r in ours) / 1024.0, 2)}
        for key, path in (("state", self.state), ("share", self.share), ("config", self.config), ("runtime", self.runtime),
                          ("nights", self.nights)):
            files, kb = tree(path)
            m[key + "_files"] = files
            if key not in ("config", "runtime"):
                m[key + "_kb"] = round(kb, 1)
        try:
            m["srv_log_kb"] = round(os.path.getsize(self.log) / 1024.0, 1)
        except OSError:
            pass
        return m

    def ours(self):
        """The processes of the bench now, the server left out: [(pid, rss, command)]."""
        return [r for r in of_bench(ps_rows(), self.work, self.nights) if not (self.srv and r[0] == self.srv.pid)]

    def end_nights(self, wait_s):
        """The nights of the bench still running are asked to stop, through the server as the page does; then what is
        left of them is signalled. A process is signalled only when its command names a folder of the bench, looked at
        just before: never a pid kept from an earlier night. True when nothing of them is left."""
        if self.srv and self.srv.poll() is None and self.rid:
            self.call("/api/stop", {"runner": self.rid})
        t0 = time.monotonic()
        while time.monotonic() - t0 < wait_s:
            if not self.ours():
                return True
            time.sleep(0.5)
        for sig, wait in ((signal.SIGTERM, 15), (signal.SIGKILL, 5)):
            for pid, _, _ in self.ours():
                try:
                    os.kill(pid, sig)
                except OSError:
                    pass
            t0 = time.monotonic()
            while time.monotonic() - t0 < wait and self.ours():
                time.sleep(0.5)
        return not self.ours()

    def stop(self):
        """The nights of the bench, then its server: asked to end, then killed. Returns True when nothing of the bench
        runs any more (its folder may be removed)."""
        clean = self.end_nights(60)
        if self.srv and self.srv.poll() is None:
            self.srv.terminate()
            try:
                self.srv.wait(20)
            except subprocess.TimeoutExpired:
                self.srv.kill()
                self.srv.wait(10)
        return clean and not self.ours()


def write_csv(path, rows):
    cols = list(EXTRA[:3]) + [c[0] for c in COLUMNS] + list(EXTRA[3:])
    with open(path + ".tmp", "w") as f:
        f.write(",".join(cols) + "\n")
        for r in rows:
            f.write(",".join("" if r.get(c) is None else str(r[c]).replace(",", ";").replace("\n", " ") for c in cols) + "\n")
    os.replace(path + ".tmp", path)


def read_csv(path):
    """The rows of a soak.csv, numbers as numbers (to give the verdict of a run again: --report)."""
    with open(path) as f:
        cols = f.readline().rstrip("\n").split(",")
        rows = []
        for line in f:
            r = {}
            for c, v in zip(cols, line.rstrip("\n").split(",")):
                try:
                    r[c] = float(v) if v != "" and c not in ("night", "status") else (v or None)
                except ValueError:
                    r[c] = v
            rows.append(r)
    return rows


def size_of(text):
    w, h = (int(x) for x in text.lower().split("x"))
    if not (16 <= w <= 4096 and 32 <= h <= 4096):
        raise argparse.ArgumentTypeError("the size of the frames: WxH, 16x32 to 4096x4096")
    return w, h


def arguments(argv=None):
    """(the parser, the options): what the bench is asked (another test that needs a bench takes them from here)."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--nights", type=int, default=20, help="how many nights (default 20)")
    ap.add_argument("--night-s", type=float, default=25.0, help="how long a night records, in seconds (default 25: three segments)")
    ap.add_argument("--dir", help="where to work: kept at the end; without it a temporary folder, removed")
    ap.add_argument("--nights-dir", help="the folder of the nights, when it is not in the folder of the bench (another disk); kept")
    ap.add_argument("--csv", help="the table of the measures (default: soak.csv in the folder of the bench)")
    ap.add_argument("--report", metavar="CSV", help="give the verdict of a table written before, run nothing")
    ap.add_argument("--fmdt-bin", default=FAKE_FMDT, help="the FMDT to run (default: the stand-in dev/fake_fmdt.py)")
    ap.add_argument("--no-fmdt", action="store_true", help="nights without detection")
    ap.add_argument("--drivers-dir", help="real camera drivers instead of the camera of the bench (with --camera)")
    ap.add_argument("--camera", default="soak:cam0", help="the camera, as Start names it (default: the one of the bench)")
    ap.add_argument("--size", type=size_of, default=(160, 120), help="frames of the camera of the bench (default 160x120)")
    ap.add_argument("--fps", type=int, default=25)
    ap.add_argument("--segment-s", type=int, default=10, help="seconds per segment (default 10, the shortest Start takes)")
    ap.add_argument("--compress", default="zstd", help="zstd (raw when this Python cannot) or none")
    ap.add_argument("--poll-s", type=float, default=1.0, help="how often the server is asked what a page asks (default 1)")
    ap.add_argument("--end-wait-s", type=float, default=120.0, help="time left to a night to end after its end")
    ap.add_argument("--pack-wait-s", type=float, default=60.0, help="time left to the packing of the logs of FMDT")
    ap.add_argument("--settle-s", type=float, default=1.0, help="wait before the measures of a night")
    ap.add_argument("--keeper", action="store_true", help="each night with a keeper in witness mode (a trial key), judged after the night: "
                    "every meteor of FMDT is in an event with its margin, no segment it would remove holds one")
    ap.add_argument("--keeper-removes", action="store_true", help="with --keeper: Keep = Meteors only, asked as Start does (no trial key): the keeper "
                    "removes; the judge then also asks that each segment without images was said by the keeper and is in the register")
    ap.add_argument("--keeper-buffer-min", type=float, default=5.0, help="the buffer, with --keeper-removes (default 5, the least Start takes)")
    ap.add_argument("--keeper-margin-s", type=float, default=2.0, help="the margin around a meteor, with --keeper (default 2)")
    ap.add_argument("--meteor-every-s", type=float, default=2.0, help="the camera of the bench: a point crosses every that many seconds (default 2)")
    ap.add_argument("--strict", action="store_true", help="exit code 1 when a quantity that should be bounded grows, or something went wrong")
    return ap, ap.parse_args(argv)


def main(argv=None):
    ap, a = arguments(argv)
    if a.report:
        rows = read_csv(a.report)
        bad, wrong = report(rows), troubles(rows)
        for w in wrong:
            print("\n" + w)
        if any(r.get("status") != "finished" for r in rows):
            return 2
        return 1 if (bad or wrong) and a.strict else 0
    if a.nights < 1 or a.night_s < 3:
        ap.error("--nights: 1 or more; --night-s: 3 or more")
    temp = None if a.dir else tempfile.mkdtemp(prefix="mlsoak.")
    work = a.dir or temp
    os.makedirs(work, exist_ok=True)
    b = Bench(a, work)
    rows, poller, clean = [], None, False

    def interrupt(signum, frame):   # a terminal closed, a kill: the nights and the server are stopped all the same
        raise KeyboardInterrupt
    old = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        b.setup()
        b.start_server()
        print("bench in %s, server on port %d (pid %d), table %s" % (b.work, b.port, b.srv.pid, b.csv), flush=True)
        poller = Poller(b.call, a.poll_s)
        poller.start()
        for k in range(a.nights):
            row = b.night(k, poller)
            rows.append(row)
            write_csv(b.csv, rows)
            print("night %d/%d %s: %s, %s s, server %s MB, %s fds, %s process(es), internal logs %s files, sources %s ms"
                  % (k + 1, a.nights, row["night"], row["status"], row.get("night_s"), row.get("srv_rss_mb"), row.get("srv_fds"),
                     row.get("procs"), row.get("share_files"), row.get("sources_ms")), flush=True)
            if b.srv.poll() is not None:
                print("the server ended (exit code %s): see %s" % (b.srv.returncode, b.log), flush=True)
                break
    except KeyboardInterrupt:
        print("interrupted: the nights and the server of the bench are stopped", flush=True)
    finally:
        for sig in old:
            signal.signal(sig, signal.SIG_IGN)   # the cleaning is not interrupted
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if poller:
            poller.stop.set()
        clean = b.stop()
    bad = report(rows) if rows else []
    wrong = troubles(rows)
    if os.path.exists(b.log) and "Traceback" in open(b.log, errors="replace").read():
        wrong.append("the server wrote a Traceback: %s" % b.log)
    if not clean:
        wrong.append("processes of the bench still run: %s" % ", ".join(str(r[0]) for r in b.ours()))
    for w in wrong:
        print("\n" + w)
    if temp:
        keep = os.path.join(tempfile.gettempdir(), "mlsoak-last.csv")
        if os.path.exists(b.csv) and not a.csv:
            shutil.copyfile(b.csv, keep)
            print("\ntable kept in %s" % keep)
        if clean:
            shutil.rmtree(temp, ignore_errors=True)
        else:
            print("\n%s is kept: something still writes into it" % temp)
    if any(r.get("status") != "finished" for r in rows):
        return 2
    return 1 if (bad or wrong) and a.strict else 0


if __name__ == "__main__":
    sys.exit(main())
