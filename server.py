#!/usr/bin/env python3
"""MeteorLink · night control and review: web dashboard of the whole-night meteor acquisition on `meteor`.

Standard library only (Python >= 3.8). Serves a single page (static/index.html) and a small JSON API:
  - pre-flight checks (disks, clock/chrony, GPS, camera, Pylon Viewer, binaries, usbfs)
  - start a night: run_night.sh is launched inside a dedicated tmux server (`tmux -L geminids`), so closing the
    dashboard, the browser, the RDP or SSH link never stops the acquisition; the dashboard is stateless and
    re-attaches to a running night by scanning /proc
  - monitor: parses acquisition.log status lines, FMDT runs, meteor clips, disk autonomy, clock and GPS
  - stop: SIGTERM to run_night.sh (clean shutdown), then shows the final summary
  - camera: `basler_meteor_night --configure-only`, and a live view (latest frame of the raw segment being written,
    or a short RAM preview acquisition when no night is running)

Usage: python3 server.py [--port 8765] [--bind 0.0.0.0]
"""

import argparse
import datetime as dt
import glob
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import struct
import subprocess
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import demo
import groundtruth
import machine
import sounds
import replay
import roles
import segz

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.expanduser("~/.local/state/meteor_dashboard")
STATE_FILE = os.path.join(STATE_DIR, "current.json")
PFS_DIR = os.path.join(STATE_DIR, "pfs")
ROLES = roles.Roles(os.path.join(STATE_DIR, "operator_password.json"))   # operator / observer, people connected (roles.py)
TMUX = ["tmux", "-L", "geminids"]
TMUX_SESSION = "night"

DEFAULT_CAM_OPTS = "--exposure-us 40000 --gain max --gamma 1 --fps 25 --pixel-format Mono12p"
DEFAULT_FMDT_OPTS = "--mtn-no-reg"
EMULATOR_SERIAL = "0815-0000"  # with PYLON_CAMEMU=1 the real camera is still listed first: select the emulator
STATUS_PERIOD_S = 10
# raw data rate at 1920x1200, 24.8 fps (GB/h), used before the acquisition gives a real rate
GB_PER_HOUR = {"Mono8": 206, "Mono12p": 308, "Mono12": 411, "Mono16": 411}

CFG = {}  # filled by main()
DEMO = {}  # demo mode objects (library, analyzer, frame preparation), filled by main()
DEMO_MAX_MIN = 30.0
RAW_FORMATS = {"Mono12p": "12-bit (Mono12p, ~311 GB/h)", "Mono8": "8-bit (Mono8, ~207 GB/h)"}  # a demo night writes ~80 MB/s of raw data: keep it short


# ------------------------------------------------------------------------------------------------------------------ #
# Small helpers
# ------------------------------------------------------------------------------------------------------------------ #

def run(cmd, timeout=10, env=None):
    """Run a command, return (rc, combined output). Never raises."""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, env=env,
                           text=True, errors="replace")
        return p.returncode, p.stdout
    except FileNotFoundError:
        return 127, "%s: not found" % cmd[0]
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return 124, out + "\n(timeout after %ss)" % timeout


def utc_now():
    return dt.datetime.now(dt.timezone.utc)


def iso(t):
    if t is None:
        return None
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tail_lines(path, n=50, max_bytes=256 * 1024):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read().decode(errors="replace")
    except OSError:
        return []
    lines = data.split("\n")  # not splitlines(): a lone \r is not a new line (see terminal_lines)
    if lines and lines[-1] == "":
        lines.pop()
    return lines[-n:]


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)


def is_mountpoint(path):
    return os.path.ismount(path)


def disk_free_gb(path):
    p = path
    while p and not os.path.exists(p):
        p = os.path.dirname(p)
    try:
        u = shutil.disk_usage(p or "/")
        return u.free / 1e9, u.total / 1e9
    except OSError:
        return None, None


# ------------------------------------------------------------------------------------------------------------------ #
# External disks: the night can be recorded on any mounted external disk (SSD, HDD...)
# ------------------------------------------------------------------------------------------------------------------ #

SUBDIR = "meteors/Geminids_2026/ground/basler_1920_12mm"  # folder of the night folders, on every disk


def _unescape_mount(p):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), p)   # /proc/mounts writes a space as \040


def mounted_disks():
    """External disks: the default disk (CFG disk, listed even when not mounted) + every block device mounted under
    /run/media/<user>/ or /media/<user>/ (where the desktop / udisks mounts removable disks)."""
    user = os.environ.get("USER") or os.path.basename(os.path.expanduser("~"))
    roots = ("/run/media/%s/" % user, "/media/%s/" % user)
    found = {}
    try:
        with open("/proc/self/mounts") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3 or not parts[0].startswith("/dev/"):
                    continue
                mnt = _unescape_mount(parts[1])
                if mnt.startswith(roots) or mnt == CFG["disk"]:
                    found[mnt] = {"dev": parts[0], "fs": parts[2], "ro": "ro" in parts[3].split(",") if len(parts) > 3 else False}
    except OSError:
        pass
    out = []
    for mnt in [CFG["disk"]] + sorted(m for m in found if m != CFG["disk"]):
        free, total = disk_free_gb(mnt) if mnt in found else (None, None)
        out.append({"mount": mnt, "name": os.path.basename(mnt), "mounted": mnt in found, "default": mnt == CFG["disk"],
                    "fs": found.get(mnt, {}).get("fs"), "ro": found.get(mnt, {}).get("ro", False),
                    "free_gb": free, "total_gb": total,
                    "base": os.path.join(mnt, SUBDIR)})
    return out


def disk_of(path):
    """Mount point (in mounted_disks) holding `path`, else None."""
    rp = os.path.realpath(path or "")
    best = None
    for d in mounted_disks():
        m = os.path.realpath(d["mount"])
        if d["mounted"] and (rp == m or rp.startswith(m + os.sep)) and (best is None or len(m) > len(best)):
            best = d["mount"]
    return best


def night_bases():
    """Folders holding the night folders: one per mounted disk (the default one first)."""
    return [d["base"] for d in mounted_disks() if d["mounted"] or d["default"]]


DEMO_DIRNAME = "dashboard_demo"   # demo nights: <disk>/dashboard_demo/<UTC start>, on whichever disk was chosen


def demo_root(disk=None):
    return os.path.join(disk or CFG["disk"], DEMO_DIRNAME)


def demo_roots():
    """Folders holding the demo nights: one per mounted disk (the default one first), like night_bases()."""
    return [demo_root(d["mount"]) for d in mounted_disks() if d["mounted"] or d["default"]]


def is_demo_folder(folder):
    rp = os.path.realpath(folder)
    return any(rp.startswith(os.path.realpath(r) + os.sep) for r in demo_roots())


def mission_nights():
    """Night numbers offered by Start: the night folders already on any mounted disk, and the night of today."""
    found = set()
    for b in night_bases():
        for d in glob.glob(os.path.join(b, "*")):
            if os.path.isdir(d) and re.fullmatch(r"\d{1,2}", os.path.basename(d)):
                found.add(os.path.basename(d).zfill(2))
    found.add(default_night())
    return sorted(found)


class Cached:
    """Value recomputed at most every `ttl` seconds (thread safe)."""

    def __init__(self, ttl, fn):
        self.ttl, self.fn, self.t, self.v, self.lock = ttl, fn, 0.0, None, threading.Lock()

    def get(self):
        with self.lock:
            if time.time() - self.t > self.ttl:
                self.v = self.fn()
                self.t = time.time()
            return self.v


# ------------------------------------------------------------------------------------------------------------------ #
# Processes (scan /proc: works whoever started the night, dashboard or a terminal)
# ------------------------------------------------------------------------------------------------------------------ #

try:
    CLK_TCK = os.sysconf("SC_CLK_TCK")
    with open("/proc/stat") as _f:
        BOOT_TIME = next(int(l.split()[1]) for l in _f if l.startswith("btime"))
except (OSError, ValueError, StopIteration, AttributeError):
    CLK_TCK, BOOT_TIME = 100, 0


def proc_start(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            fields = f.read().rsplit(")", 1)[1].split()
        return BOOT_TIME + int(fields[19]) / CLK_TCK
    except (OSError, ValueError, IndexError):
        return None


def proc_ppid(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return int(f.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def proc_env(pid):
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            items = f.read().split(b"\0")
    except OSError:
        return {}
    env = {}
    for it in items:
        if b"=" in it:
            k, v = it.split(b"=", 1)
            env[k.decode(errors="replace")] = v.decode(errors="replace")
    return env


def scan_procs():
    """Return the processes of interest: run_night, acq, preview, configure, fmdt, gps, viewer."""
    res = {k: [] for k in ("run_night", "acq", "preview", "configure", "fmdt", "gps", "viewer")}
    me = os.getpid()
    for d in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if not d.isdigit() or int(d) == me:
            continue
        pid = int(d)
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        if not argv:
            continue
        b0 = os.path.basename(argv[0])
        info = {"pid": pid, "argv": argv, "start": proc_start(pid)}
        if b0 in ("bash", "sh", "run_night.sh") and any(os.path.basename(a) == "run_night.sh" for a in argv[:3]):
            info["env"] = proc_env(pid)
            info["ppid"] = proc_ppid(pid)
            res["run_night"].append(info)
        elif b0 == "basler_meteor_night":
            if "--configure-only" in argv:
                res["configure"].append(info)
            elif any(a.startswith(CFG.get("preview_root", "/dev/shm/meteor_preview")) for a in argv):
                info["env"] = proc_env(pid)
                res["preview"].append(info)
            else:
                res["acq"].append(info)
        elif b0.startswith("fmdt-detect"):
            res["fmdt"].append(info)
        elif b0 == "gpspipe" and "-n" not in argv:
            res["gps"].append(info)
        else:
            low = " ".join(argv[:2]).lower()
            if "pylonviewer" in low or "pylon viewer" in low or b0.lower().startswith("pylonviewer"):
                res["viewer"].append(info)
    # run_night.sh forks subshells (FIFO watcher) with the same command line: keep the top-level script only
    rn_pids = {p["pid"] for p in res["run_night"]}
    res["run_night"] = [p for p in res["run_night"] if p.get("ppid") not in rn_pids]
    return res


def arg_value(argv, name):
    for i, a in enumerate(argv[:-1]):
        if a == name:
            return argv[i + 1]
    return None


# ------------------------------------------------------------------------------------------------------------------ #
# Clock / GPS / camera checks
# ------------------------------------------------------------------------------------------------------------------ #

def check_clock():
    rc, out = run(["chronyc", "tracking"], timeout=5)
    tr = {}
    for line in out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            tr[k.strip()] = v.strip()
    rc2, src = run(["chronyc", "-n", "sources"], timeout=5)
    selected = None
    for line in src.splitlines():
        if len(line) > 2 and line[1] == "*":
            selected = line[2:].split()[0]
    offset = None
    m = re.match(r"([\d.]+) seconds (fast|slow)", tr.get("System time", ""))
    if m:
        offset = float(m.group(1)) * (1 if m.group(2) == "fast" else -1)
    leap = tr.get("Leap status", "?")
    return {
        "ok": rc == 0 and leap == "Normal",
        "available": rc == 0,
        "leap": leap,
        "reference": tr.get("Reference ID", "?"),
        "stratum": tr.get("Stratum"),
        "offset_s": offset,
        "selected_source": selected,
        "gps_selected": selected == "GPS",
        "tracking": out.strip(),
        "sources": src.strip(),
    }


def check_gps():
    rc, out = run(["gpspipe", "-w", "-n", "12"], timeout=6)
    tpv, sky = None, None
    for line in out.splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("class") == "TPV":
            tpv = o
        elif o.get("class") == "SKY" and ("satellites" in o or "nSat" in o or sky is None):
            sky = o
    r = {"available": rc in (0, 124) and tpv is not None, "mode": 0, "fix": "no data"}
    if tpv:
        mode = int(tpv.get("mode", 0))
        r.update(mode=mode, fix={0: "unknown", 1: "no fix", 2: "2D fix", 3: "3D fix"}.get(mode, str(mode)),
                 lat=tpv.get("lat"), lon=tpv.get("lon"), alt=tpv.get("altMSL", tpv.get("alt")),
                 time=tpv.get("time"))
    if sky:
        sats = sky.get("satellites") or []
        r["sats_seen"] = sky.get("nSat", len(sats) if sats else None)
        r["sats_used"] = sky.get("uSat", sum(1 for s in sats if s.get("used")) if sats else None)
    if rc not in (0, 124):
        r["error"] = out.strip()[-300:]
    r["ok"] = r["mode"] >= 2
    return r


def check_camera_usb():
    rc, out = run(["lsusb"], timeout=5)
    lines = [l for l in out.splitlines() if "2676:" in l]
    return {"ok": any("2676:ba02" in l for l in lines), "devices": lines}


CLOCK = Cached(10, check_clock)
CAM_USB = Cached(4, check_camera_usb)
NO_CAMERA = "camera 2676:ba02 not seen on USB: plug it in (or tick the Pylon camera emulator)"
GPS = Cached(20, check_gps)


# ------------------------------------------------------------------------------------------------------------------ #
# acquisition.log parsing (incremental)
# ------------------------------------------------------------------------------------------------------------------ #

STATUS_RE = re.compile(
    r"^\[(?P<ts>[0-9T:\-]+Z)\] grabbed=(?P<grabbed>\d+) gaps=(?P<gaps>\d+) err=(?P<err>\d+) "
    r"overflow=(?P<overflow>\d+) \| disk: written=(?P<written>\d+) \((?P<disk_fps>[\d.]+) fps\) "
    r"(?P<disabled>DISABLED )?free=(?P<free_gb>[-\d.]+)GB pool_free=(?P<pool_free>\d+)/(?P<pool>\d+)"
    r"(?: \| fmdt: (?P<fmdt>on|OFF) sent=(?P<sent>\d+) dropped=(?P<dropped>\d+) queue=(?P<queue>\d+)"
    r"(?: black=(?P<black>-?\d+)(?P<black_auto>\(auto\))?)?(?: noise=(?P<noise>[\d.]+))?)?")
MSG_RE = re.compile(r"^\[(?P<ts>[0-9T:\-]+Z)\] (?P<msg>\((?:II|WW|EE)\).*)$")


def parse_ts(s):
    try:
        return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return None


class LogParser:
    def __init__(self):
        self.lock = threading.Lock()
        self.path, self.offset, self.ino = None, 0, None
        self.status, self.msgs, self.partial = [], [], b""

    def update(self, path):
        with self.lock:
            try:
                st = os.stat(path)
            except OSError:
                self.path, self.status, self.msgs = path, [], []
                return
            if path != self.path or st.st_ino != self.ino or st.st_size < self.offset:
                self.path, self.ino, self.offset, self.status, self.msgs, self.partial = path, st.st_ino, 0, [], [], b""
            if st.st_size == self.offset:
                return
            with open(path, "rb") as f:
                f.seek(self.offset)
                data = self.partial + f.read(64 * 1024 * 1024)
                self.offset = f.tell()
            lines = data.split(b"\n")
            self.partial = lines.pop()
            for raw in lines:
                line = raw.decode(errors="replace")
                m = STATUS_RE.match(line)
                if m:
                    d = m.groupdict()
                    s = {"t": parse_ts(d["ts"]), "raw_disabled": bool(d["disabled"]), "fmdt": d["fmdt"]}
                    s["black_auto"] = bool(d.get("black_auto"))
                    s["noise"] = float(d["noise"]) if d.get("noise") else None  # background robust std (raw units)
                    for k in ("grabbed", "gaps", "err", "overflow", "written", "pool_free", "pool", "sent", "dropped",
                              "queue", "black"):
                        s[k] = int(d[k]) if d[k] is not None else None
                    s["disk_fps"] = float(d["disk_fps"])
                    s["free_gb"] = float(d["free_gb"])
                    self.status.append(s)
                    continue
                m = MSG_RE.match(line)
                if m:
                    self.msgs.append({"t": parse_ts(m.group("ts")), "msg": m.group("msg")})
                elif line.strip() and not line.startswith("["):
                    self.msgs.append({"t": None, "msg": line})  # summary block, Pylon messages...

    def since(self, t0):
        with self.lock:
            st = [s for s in self.status if s["t"] is None or t0 is None or s["t"] >= t0 - 2]
            ms = [m for m in self.msgs if t0 is None or m["t"] is None or m["t"] >= t0 - 2]
            return st, ms


ACQ_LOG = LogParser()


# ------------------------------------------------------------------------------------------------------------------ #
# Night state
# ------------------------------------------------------------------------------------------------------------------ #

def night_dir(night, disk=None):
    base = os.path.join(disk, SUBDIR) if disk and disk != CFG["disk"] else CFG["base"]
    return os.path.join(base, str(night))


def newest(pattern):
    files = glob.glob(pattern)
    return max(files, key=lambda p: os.path.getmtime(p)) if files else None


def session_info(out):
    """Latest session_*.json of the night folder (frame size, pixel format)."""
    p = newest(os.path.join(out, "session_*.json"))
    return read_json(p, {}) if p else {}


def current_night():
    """Describe the running night (if any) or the last one started from the dashboard."""
    procs = scan_procs()
    state = read_json(STATE_FILE, {}) or {}
    rn = procs["run_night"][0] if procs["run_night"] else None
    acq = procs["acq"][0] if procs["acq"] else None
    night = {"running": bool(rn or acq), "from_dashboard": False}
    out = None
    if rn:
        env = rn["env"]
        out = env.get("OUT")
        night["run_night_pid"] = rn["pid"]
        night["started"] = rn["start"]
        night["from_dashboard"] = bool(state.get("tag")) and env.get("DASHBOARD_LAUNCH") == state.get("tag")
        night["until"] = arg_value(rn["argv"], "--until")
        night["duration_min"] = arg_value(rn["argv"], "--duration-min")
        night["emulator"] = env.get("PYLON_CAMEMU") is not None
        night["demo"] = env.get("DASHBOARD_DEMO") == "1"
    if acq:
        out = out or arg_value(acq["argv"], "--out-dir")
        night["acq_pid"] = acq["pid"]
        night["acq_started"] = acq["start"]
        night.setdefault("started", acq["start"])
        if not night.get("until"):
            night["until"] = arg_value(acq["argv"], "--until")
        if not night.get("duration_min"):
            night["duration_min"] = arg_value(acq["argv"], "--duration-min")
    if not night["running"] and state:
        out = state.get("out")
        night["from_dashboard"] = True
        night.update(started=state.get("started"), until=state.get("until"), duration_min=state.get("duration_min"),
                     emulator=state.get("emulator", False))
    if night["running"] and night["from_dashboard"]:
        night["console_log"] = state.get("console_log")
    elif not night["running"] and state:
        night["console_log"] = state.get("console_log")
    night["out"] = out
    night["stopping"] = bool(state.get("stop_requested") and night["running"]
                             and state.get("stop_requested", 0) >= (night.get("started") or 0))
    # end time
    end = None
    if night.get("until"):
        try:
            end = dt.datetime.strptime(night["until"], "%Y-%m-%dT%H:%M:%S").replace(
                tzinfo=dt.timezone.utc).timestamp()
        except ValueError:
            pass
    elif night.get("duration_min") and night.get("started"):
        try:
            end = night["started"] + float(night["duration_min"]) * 60
        except ValueError:
            pass
    # end moved EARLIER from the dashboard (Monitor): valid for this acquisition process only
    night["end_planned"] = end
    ov = state.get("end_override") or {}
    if night["running"] and acq and ov.get("acq_pid") == acq["pid"] and ov.get("t") and (end is None or ov["t"] < end):
        end = ov["t"]
        night["end_override"] = True
    night["end"] = end
    return night, procs, state


def parse_fmdt_params(path):
    """fmdt_params.txt written by run_night.sh: 'hyst=55/80 knn=10 ddev=4 margin=15'."""
    try:
        with open(path) as f:
            txt = f.read()
    except OSError:
        return None
    m = re.search(r"hyst=([\d.]+)/([\d.]+)\s+knn=([\d.]+)\s+ddev=([\d.]+)", txt)
    if not m:
        return None
    o = re.search(r"\sopts=(.*)$", txt.strip())
    return {"hyst_lo": m.group(1), "hyst_hi": m.group(2), "knn_d": m.group(3), "trk_ddev": m.group(4),
            "opts": o.group(1).strip() if o else "", "raw": txt.strip()}


FMDT_CMD_DIR = os.path.join(STATE_DIR, "fmdt_cmd")
FMDT_PAUSE = os.path.join(STATE_DIR, "fmdt_paused")   # exists = FMDT stopped from the dashboard (see fmdt_pause)


def fmdt_live_wrapper(real):
    """run_night.sh sends the stdout of FMDT to tracks.txt: a file, so FMDT keeps its header and parameters in its
    buffer until the run ends. This small launcher (given to run_night.sh as FMDT_BIN) starts the same program with a
    line-buffered stdout (stdbuf -oL), so the FMDT console of the Logs tab shows them at once. Same process (exec),
    same arguments, same output files."""
    real = os.path.realpath(real)
    if not shutil.which("stdbuf") or not os.access(real, os.X_OK):
        return None
    path = os.path.join(STATE_DIR, "fmdt_live_stdout.sh")
    _, pidf = live_files()
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = path + ".tmp"   # new file then rename: a copy of the script still running keeps reading the old one
        with open(tmp, "w") as f:
            f.write("#!/bin/sh\n# written by the dashboard: FMDT with a line-buffered stdout (live console)\n"
                    "# FMDT stopped from the dashboard: while %s exists, wait here (the FIFO is not opened, the\n"
                    "# acquisition goes on without FMDT); leave when the acquisition is gone\n"
                    "P=%s; A=\"${ACQ_PIDFILE:-%s}\"\n"
                    "while [ -e \"$P\" ]; do\n"
                    "    pid=$(cat \"$A\" 2>/dev/null); [ -n \"$pid\" ] && kill -0 \"$pid\" 2>/dev/null || exit 0\n"
                    "    sleep 1\n"
                    "done\n"
                    "exec stdbuf -oL %s \"$@\"\n" % (os.path.basename(FMDT_PAUSE), shlex.quote(FMDT_PAUSE),
                                                    pidf, shlex.quote(real)))
        os.chmod(tmp, 0o755)
        os.replace(tmp, path)
    except OSError:
        return None
    return path


def fmdt_pause(p):
    """Stop / start FMDT during the night, the acquisition and the raw recording going on. Stop: create FMDT_PAUSE, then
    SIGUSR1 to basler_meteor_night (FIFO closed: FMDT ends cleanly); run_night.sh restarts the launcher, which waits
    while FMDT_PAUSE exists. Start: remove FMDT_PAUSE, the launcher starts FMDT within a second."""
    paused = bool(p.get("paused"))
    night, procs, state = current_night()
    if not night["running"] or not procs["run_night"] or not procs["acq"]:
        return 409, {"error": "no night running"}
    env = procs["run_night"][0]["env"]
    path = os.path.join(STATE_DIR, "fmdt_live_stdout.sh")
    if os.path.realpath(env.get("FMDT_BIN", "")) != os.path.realpath(path):
        return 409, {"error": "this night was not started from the dashboard (FMDT_BIN is not its launcher)"}
    with open(path) as f:
        cur = f.read()
    if os.path.basename(FMDT_PAUSE) not in cur:   # night started before this feature: same launcher + the wait
        m = re.search(r"exec stdbuf -oL (\S+)", cur)
        if not m or not fmdt_live_wrapper(shlex.split(m.group(1))[0]):
            return 500, {"error": "cannot update the FMDT launcher %s" % path}
    if not paused:
        try:
            os.remove(FMDT_PAUSE)
        except FileNotFoundError:
            pass
        return 200, {"ok": True, "paused": False}
    _, pidf = live_files(env)
    try:
        with open(pidf) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return 409, {"error": "no acquisition pid file %s" % pidf}
    if pid not in [a["pid"] for a in procs["acq"]]:
        return 409, {"error": "pid %d in %s is not the running basler_meteor_night" % (pid, pidf)}
    with open(FMDT_PAUSE, "w") as f:
        f.write(iso(time.time()) + "\n")
    if procs["fmdt"]:
        os.kill(pid, signal.SIGUSR1)   # FMDT ends cleanly (tracks written); its restart waits
    if state and state.get("tag") == env.get("DASHBOARD_LAUNCH"):
        state.setdefault("fmdt_applied", []).append({"t": iso(time.time()), "paused": True})   # not a crash
        write_json(STATE_FILE, state)
    return 200, {"ok": True, "paused": True}


def remember_fmdt_cmd(procs):
    """The command line of each running FMDT, kept by run name: shown at the top of the FMDT console, also after the run."""
    for pr in procs.get("fmdt", []):
        argv = pr.get("argv") or []
        if "--trk-roi-path" not in argv[:-1]:
            continue
        run = os.path.basename(os.path.dirname(argv[argv.index("--trk-roi-path") + 1]))
        path = os.path.join(FMDT_CMD_DIR, run + ".txt")
        if re.match(r"\d{8}_\d{6}_run_\d+$", run) and not os.path.exists(path):
            try:
                os.makedirs(FMDT_CMD_DIR, exist_ok=True)
                with open(path, "w") as f:
                    f.write(" ".join(shlex.quote(a) for a in argv) + "\n")
            except OSError:
                pass


class TermFile:
    """A growing text file read as a terminal would show it: only the new bytes are read at each call, a carriage
    return rewrites the current line (FMDT prints its progress that way), a line feed ends it."""
    CACHE = {}

    def __init__(self):
        self.pos, self.lines, self.cur = 0, [], ""

    @classmethod
    def read(cls, path, keep=5000):
        t = cls.CACHE.setdefault(path, cls())
        try:
            size = os.path.getsize(path)
            if size < t.pos:
                t.pos, t.lines, t.cur = 0, [], ""
            with open(path, "rb") as f:
                f.seek(t.pos)
                data = f.read(64 * 1024 * 1024)
                t.pos += len(data)
        except OSError:
            return []
        parts = data.decode(errors="replace").split("\n")
        for i, part in enumerate(parts):
            if "\r" in part:
                segs = part.split("\r")
                last = next((x for x in reversed(segs) if x), "")
                t.cur = last if segs[0] == "" or len(segs) > 1 else t.cur + last
            else:
                t.cur += part
            if i < len(parts) - 1:
                t.lines.append(t.cur)
                t.cur = ""
        del t.lines[:-keep]
        if len(cls.CACHE) > 8:
            for k in list(cls.CACHE)[:-8]:
                del cls.CACHE[k]
        return t.lines + ([t.cur] if t.cur else [])


def fmdt_info(out, started, procs):
    remember_fmdt_cmd(procs)
    runs = []
    for d in glob.glob(os.path.join(out, "fmdt", "*_run_*")):
        m = re.match(r"(\d{8}_\d{6})_run_(\d+)$", os.path.basename(d))
        if not m:
            continue
        t = dt.datetime.strptime(m.group(1), "%Y%m%d_%H%M%S").replace(tzinfo=dt.timezone.utc).timestamp()
        runs.append((t, m.group(1), int(m.group(2)), d))
    launch = None
    if runs:
        cand = [r for r in runs if started is None or r[0] >= started - 5]
        if cand:
            launch = max(cand)[1]
    mine = sorted([r for r in runs if r[1] == launch], key=lambda r: r[2])
    info = {"launch": launch, "runs": len(mine), "restarts": max(0, len(mine) - 1),
            "running": bool(procs["fmdt"]), "pids": [p["pid"] for p in procs["fmdt"]]}
    if mine:
        last = mine[-1][3]
        info["current_dir"] = last
        info["stderr_tail"] = terminal_lines(tail_lines(os.path.join(last, "stderr.log"), 15, 64 * 1024))
        try:
            info["tracks_bytes"] = os.path.getsize(os.path.join(last, "tracks.txt"))
        except OSError:
            pass
        cur = parse_fmdt_params(os.path.join(last, "fmdt_params.txt"))
        if cur:
            info["params"] = cur
    if procs["fmdt"]:   # options of the running FMDT, without the program and the paths set by run_night.sh
        argv, opts, skip = procs["fmdt"][0]["argv"][1:], [], False
        for i, a in enumerate(argv):
            if skip:
                skip = False
                continue
            if a in FMDT_SCRIPT_OPTS and a not in ("--log-trk-end",):
                skip = i + 1 < len(argv) and not argv[i + 1].startswith("--")
                continue
            if a != "--log-trk-end":
                opts.append(a)
        info["cmd_opts"] = " ".join(opts)
    return info


def meteors_info(out, launch, n=12):
    files = glob.glob(os.path.join(out, "meteors", "*.mp4"))
    items = []
    for p in files:
        try:
            st = os.stat(p)
        except OSError:
            continue
        items.append((st.st_mtime, p, st.st_size))
    items.sort(reverse=True)
    now = time.time()
    mine = [i for i in items if launch and os.path.basename(i[1]).startswith(launch)]
    return {
        "total": len(items),
        "this_launch": len(mine),
        "last_hour": sum(1 for i in items if now - i[0] < 3600),
        "last_10min": sum(1 for i in items if now - i[0] < 600),
        "latest": [{"name": os.path.basename(p), "path": p, "mtime": iso(t), "size": s} for t, p, s in items[:n]],
    }


def history(status, max_points=600):
    """Per-interval rates for the charts (decimated)."""
    pts = []
    for a, b in zip(status, status[1:]):
        if a["t"] is None or b["t"] is None or b["t"] <= a["t"] or b["grabbed"] < a["grabbed"]:
            continue
        dtt = b["t"] - a["t"]
        pts.append({
            "t": b["t"],
            "grab_fps": round((b["grabbed"] - a["grabbed"]) / dtt, 2),
            "disk_fps": b["disk_fps"],
            "free_gb": b["free_gb"],
            "pool_used": round(100.0 * (1 - b["pool_free"] / max(1, b["pool"])), 1),
            "dropped": (b["dropped"] or 0) - (a["dropped"] or 0),
            "gaps": b["gaps"] - a["gaps"],
            "queue": b["queue"] or 0,
            "black": b.get("black"),
            "noise": b.get("noise"),
        })
    if len(pts) > max_points:
        step = len(pts) / max_points
        pts = [pts[int(i * step)] for i in range(max_points)]
    return pts


def delta_since(status, key, seconds):
    """Increase of a cumulative counter during the last `seconds` (within the same acquisition process)."""
    if not status:
        return 0
    last = status[-1]
    ref = None
    for s in reversed(status):
        if s["t"] is not None and last["t"] is not None and last["t"] - s["t"] > seconds:
            break
        if s[key] is not None and s[key] <= (last[key] or 0):
            ref = s
    if ref is None or last[key] is None:
        return 0
    return last[key] - (ref[key] or 0)


def dir_summary(pattern):
    n, size = 0, 0
    for p in glob.glob(pattern):
        try:
            size += os.path.getsize(p)
            n += 1
        except OSError:
            pass
    return n, size


def paths_info(night, procs, fmdt):
    """Where the night reads and writes (for the Files & folders panel)."""
    out = night.get("out")
    rnd = run_night_defaults()
    rn = procs["run_night"][0] if procs["run_night"] else None
    env = rn["env"] if rn else (read_json(STATE_FILE, {}) or {}).get("env", {})
    planned = not out
    if planned:  # nothing started yet: show where the next night would go
        env = {}
        out = night_dir(default_night())
    nightn = env.get("NIGHT") or os.path.basename(out)
    get = lambda var: env.get(var) or expand_rn(rnd.get(var, ""), nightn)
    w, r = [], []
    if out:
        n, size = dir_summary(os.path.join(out, "seg_*.bin"))
        nz, zsize = dir_summary(os.path.join(out, "seg_*" + segz.EXT))   # compressed segments (docs/segment-format.md)
        w.append(("Night folder (%s)" % os.path.basename(disk_of(out) or "disk"), out, ""))
        w.append(("Raw video segments", os.path.join(out, "seg_<UTC>.bin + .csv"), "%d files, %.1f GB" % (n, size / 1e9)))
        if nz:
            w.append(("Compressed video segments", os.path.join(out, "seg_<UTC>%s + .csv" % segz.EXT), "%d files, %.1f GB" % (nz, zsize / 1e9)))
        n, size = dir_summary(os.path.join(out, "meteors", "*.mp4"))
        w.append(("Meteor clips (mp4)", os.path.join(out, "meteors"), "%d clips, %.1f MB" % (n, size / 1e6)))
        if fmdt and fmdt.get("current_dir"):
            w.append(("FMDT tracks (current run)", os.path.join(fmdt["current_dir"], "tracks.txt"), ""))
            try:
                with open(os.path.join(fmdt["current_dir"], "log_path.txt")) as f:
                    w.append(("FMDT per-frame logs (internal disk)", f.read().strip(), ""))
            except OSError:
                pass
        else:
            w.append(("FMDT tracks", os.path.join(out, "fmdt", "<launch>_run_<N>", "tracks.txt"), ""))
            w.append(("FMDT per-frame logs (internal disk)", os.path.join(get("LOGS"), "<launch>_run_<N>", "log"), ""))
        w.append(("FMDT frame -> UTC index", os.path.join(out, "fmdt_index.csv"), ""))
        gtf = gt_file(out)
        ngt = "%d labels" % gt_count(gtf)
        w.append(("Ground truth (labels made by hand in Camera / Replay)", gtf,
                  ngt if os.path.exists(gtf) else "created with the first label"))
        w.append(("Acquisition log", os.path.join(out, "acquisition.log"), ""))
        w.append(("Final summaries", os.path.join(out, "summary_<UTC>.txt"), ""))
        w.append(("Camera settings applied", os.path.join(out, "session_<UTC>.json, camera_config*.pfs"), ""))
        w.append(("Clock / GPS", os.path.join(out, "clock_sync.csv, gps_<launch>.json, chrony_*.txt"), ""))
    if night.get("console_log"):
        w.append(("run_night.sh console (internal disk)", night["console_log"], ""))
    if planned:
        fpv, src = preset_values(MISSION_PRESET), "mission preset (next start)"
    else:
        rnp = rn_fmdt_params()
        fpv = {k: env.get(var) or rnp.get(k) for k, var, _, _, _ in FMDT_PARAMS}
        if fmdt and fmdt.get("params"):  # values really used by the current FMDT run (fmdt_params.txt)
            fpv = fmdt["params"]
        st = read_json(STATE_FILE, {}) or {}
        mine = env.get("DASHBOARD_LAUNCH") == st.get("tag")
        src = "preset %s" % st["fmdt_preset"] if st.get("fmdt_preset") and mine else "run_night.sh"
        if mine and st.get("fmdt_applied"):
            src = "applied live at %s" % st["fmdt_applied"][-1]["t"][11:19]
    r.append(("FMDT detection settings", " ".join("%s %s" % (o, fpv.get(k)) for k, _, o, _, _ in FMDT_PARAMS), src))
    r.append(("FMDT presets (dashboard)", PRESETS_FILE,
              "saved presets: " + (", ".join(sorted((read_json(PRESETS_FILE, {}) or {}).keys())) or "none")
              if os.path.exists(PRESETS_FILE) else "not created yet: built-in values"))
    live, _ = live_files(env)
    r.append(("FMDT values applied live", live, "present (read at each FMDT start)" if os.path.exists(live)
              else "none"))
    r.append(("Camera .pfs loaded first", get("CAM_PFS"), ""))
    r.append(("Acquisition script", os.path.join(CFG["acq_dir"], "run_night.sh"), ""))
    r.append(("Acquisition program", get("ACQ_BIN"), ""))
    r.append(("FMDT program", get("FMDT_BIN"), ""))
    r.append(("Camera -> FMDT pipe (FIFO)", get("FIFO"), ""))
    fmt = lambda rows: [{"what": a, "path": b, "info": c} for a, b, c in rows]
    return {"write": fmt(w), "read": fmt(r), "base": CFG["base"], "planned": planned, "night": nightn}


# ------------------------------------------------------------------------------------------------------------------ #
# Machine load: CPU and RAM, sampled every 5 s in the background (machine + acquisition + FMDT)
# ------------------------------------------------------------------------------------------------------------------ #

class SysMonitor:
    PERIOD = 5.0

    def __init__(self):
        self.lock = threading.Lock()
        self.last, self.history = {}, []
        self._cpu0, self._proc0, self._sw0, self._swin0, self._swin_since = None, {}, None, None, None
        self._temps = []   # (t, °C) every second over the last 30 s: the CPU package jumps to ~90 °C for < 0.5 s
                           # on turbo bursts, so a single reading every 5 s raised false "temperature high" alerts

    @staticmethod
    def _cpu_times():
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:]]
        idle = v[3] + (v[4] if len(v) > 4 else 0)  # idle + iowait
        return sum(v[:8]), idle, v[4] if len(v) > 4 else 0

    @staticmethod
    def _meminfo():
        m = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, _, rest = line.partition(":")
                m[k] = int(rest.split()[0]) * 1024
        return m

    @staticmethod
    def _proc(pid):
        try:
            with open("/proc/%d/stat" % pid) as f:
                fields = f.read().rsplit(")", 1)[1].split()
            with open("/proc/%d/statm" % pid) as f:
                rss = int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
            return (int(fields[11]) + int(fields[12])) / CLK_TCK, rss
        except (OSError, ValueError, IndexError):
            return None

    @staticmethod
    def _temp():
        """CPU package temperature (x86_pkg_temp), else the hottest thermal zone."""
        temps = {}
        for z in glob.glob("/sys/class/thermal/thermal_zone*"):
            try:
                with open(z + "/type") as f:
                    typ = f.read().strip()
                with open(z + "/temp") as f:
                    temps[typ] = max(temps.get(typ, -1e9), int(f.read()) / 1000.0)
            except (OSError, ValueError):
                continue
        if not temps:
            return None
        return temps.get("x86_pkg_temp", max(temps.values()))

    def sample(self):
        now = time.time()
        tot, idle, iow = self._cpu_times()
        mem = self._meminfo()
        procs = scan_procs()
        groups = {"acq": procs["acq"] + procs["preview"], "fmdt": procs["fmdt"], "dashboard": [{"pid": os.getpid()}]}
        cur = {}
        for g, lst in groups.items():
            for p in lst:
                v = self._proc(p["pid"])
                if v:
                    cur[(g, p["pid"])] = v
        snap = {"t": now, "cores": os.cpu_count(), "load": os.getloadavg()[0] if hasattr(os, "getloadavg") else None,
                "temp_c": self._temp(), **self._temp_stats(), "ram_total_gb": mem.get("MemTotal", 0) / 1e9,
                "ram_avail_gb": mem.get("MemAvailable", 0) / 1e9,
                "swap_used_gb": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) / 1e9,
                "shm_gb": mem.get("Shmem", 0) / 1e9}
        snap["ram_used_gb"] = snap["ram_total_gb"] - snap["ram_avail_gb"]
        try:  # swap activity (pages/s): a big swap *usage* with no activity is just old pages, not memory pressure
            with open("/proc/vmstat") as f:
                vm = dict(l.split() for l in f if l.startswith(("pswpin ", "pswpout ")))
            sw = int(vm.get("pswpin", 0)) + int(vm.get("pswpout", 0))
            swin = int(vm.get("pswpin", 0))
        except (OSError, ValueError):
            sw = swin = None
        try:  # kernel memory pressure (PSI): % of the last 10 s some task waited for memory
            with open("/proc/pressure/memory") as f:
                snap["mem_psi_some10"] = float(f.readline().split()[1].split("=")[1])
        except (OSError, ValueError, IndexError):
            pass
        if self._cpu0:
            dt_tot = tot - self._cpu0[0]
            if dt_tot > 0:
                snap["cpu_pct"] = 100.0 * (1 - (idle - self._cpu0[1]) / dt_tot)
                snap["iowait_pct"] = 100.0 * (iow - self._cpu0[2]) / dt_tot
            dt = now - self._cpu0[3]
            for g in groups:
                cpu, rss, n = 0.0, 0, 0
                for (gg, pid), (ct, r) in cur.items():
                    if gg != g:
                        continue
                    n += 1
                    rss += r
                    if (gg, pid) in self._proc0:
                        cpu += 100.0 * (ct - self._proc0[(gg, pid)][0]) / dt  # % of ONE core
                snap[g] = {"cpu_pct_core": cpu if n else None, "rss_gb": rss / 1e9 if n else None}
            if sw is not None and self._sw0 is not None:
                snap["swap_pages_s"] = (sw - self._sw0) / dt
                snap["swap_in_s"] = (swin - self._swin0) / dt
        # Real memory pressure, not the kernel's routine swap-out of idle pages (swappiness 60 swaps cold pages out
        # in bursts to keep the page cache even with GBs available): sustained swap-IN (active programs waiting for
        # their pages back) for >= 30 s, or a kernel memory pressure (PSI some avg10) above 10 %.
        if (snap.get("swap_in_s") or 0) > 100:
            self._swin_since = self._swin_since or now
        else:
            self._swin_since = None
        snap["swap_in_sustained_s"] = now - self._swin_since if self._swin_since else 0
        snap["mem_pressure"] = snap["swap_in_sustained_s"] >= 30 or (snap.get("mem_psi_some10") or 0) > 10
        self._cpu0, self._proc0, self._sw0, self._swin0 = (tot, idle, iow, now), cur, sw, swin
        with self.lock:
            self.last = snap
            if "cpu_pct" in snap:
                self.history.append({"t": now, "cpu": round(snap["cpu_pct"], 1), "ram": round(snap["ram_used_gb"], 2),
                                     "fmdt_cpu": round((snap.get("fmdt") or {}).get("cpu_pct_core") or 0, 1),
                                     "iowait": round(snap.get("iowait_pct", 0), 1)})
                del self.history[:-4320]  # 6 h

    def _temp_tick(self):
        tc, now = self._temp(), time.time()
        with self.lock:
            if tc is not None:
                self._temps.append((now, tc))
            self._temps = [x for x in self._temps if x[0] > now - 30]

    def _temp_stats(self):
        with self.lock:
            v = [c for _, c in self._temps]
        return {"temp_avg30_c": sum(v) / len(v), "temp_max30_c": max(v)} if v else {}

    def loop(self):
        n = 0
        while True:
            try:
                self._temp_tick()
                if n % int(self.PERIOD) == 0:
                    self.sample()
            except Exception as e:  # keep sampling whatever happens
                print("sysmon:", e, flush=True)
            n += 1
            time.sleep(1.0)

    def status(self, max_points=360):
        with self.lock:
            h = self.history
            if len(h) > max_points:
                step = len(h) / max_points
                h = [h[int(i * step)] for i in range(max_points)]
            return dict(self.last, history=list(h))


SYSMON = SysMonitor()
GPS_TRACK = {"last_ok": None, "lost_since": None}
TEMP_HOT = {"on": False, "max": None}   # CPU temperature alert state (hysteresis)   # GPS fix history while the dashboard runs (alerts "lost since")


def fmt_left(h):
    """Hours -> '2 h 05 min' / '25 min'."""
    m = int(round(h * 60))
    return "%d h %02d min" % (m // 60, m % 60) if m >= 60 else "%d min" % m


def newest_segment(out):
    """(path, mtime) of the newest seg_*.bin / .binz in the night folder, else (None, None). Names sort by time."""
    best = None
    try:
        with os.scandir(out) as it:
            for e in it:
                if e.name.startswith("seg_") and e.name.endswith((".bin", segz.EXT)) and (best is None or e.name > best.name):
                    best = e
        return (best.path, best.stat().st_mtime) if best else (None, None)
    except OSError:
        return None, None


def build_status():
    now = time.time()
    night, procs, state = current_night()
    out = night.get("out")
    alerts = []
    if not night["running"] and not procs["run_night"]:
        # live FMDT values only make sense during a night: never let them leak into a later (manual) run_night.sh
        live, _ = live_files()
        if os.path.exists(live) and not (state.get("started") and now - state["started"] < START_GRACE_S):
            try:
                os.remove(live)
            except OSError:
                pass

    def alert(level, msg, key=None):   # key: stable id of the condition (the page flashes when a new one appears)
        alerts.append({"level": level, "msg": msg, "key": key or msg})

    r = {"now": iso(now), "now_epoch": now, "night": night, "preview": preview_state(procs),
         "procs": {k: [{"pid": p["pid"], "argv": " ".join(p["argv"])[:400], "start": iso(p["start"])} for p in v]
                   for k, v in procs.items()}}
    started = night.get("acq_started") or night.get("started")
    r["night"]["started_iso"] = iso(night.get("started"))
    r["night"]["end_iso"] = iso(night.get("end"))
    r["night"]["end_planned_iso"] = iso(night.get("end_planned"))
    r["night"]["elapsed_s"] = now - night["started"] if night.get("started") and night["running"] else None
    r["night"]["remaining_s"] = night["end"] - now if night.get("end") else None

    acq = {}
    if out:
        log = os.path.join(out, "acquisition.log")
        ACQ_LOG.update(log)
        status, msgs = ACQ_LOG.since(night.get("started"))
        acq["log"] = log
        if status:
            last = status[-1]
            acq["last"] = last
            acq["age_s"] = now - last["t"] if last["t"] else None
            if len(status) >= 2 and status[-1]["t"] and status[-2]["t"] and status[-1]["t"] > status[-2]["t"] \
                    and status[-1]["grabbed"] >= status[-2]["grabbed"]:
                acq["grab_fps"] = (status[-1]["grabbed"] - status[-2]["grabbed"]) / (status[-1]["t"] - status[-2]["t"])
            acq["gaps_5min"] = delta_since(status, "gaps", 300)
            acq["err_5min"] = delta_since(status, "err", 300)
            acq["overflow_5min"] = delta_since(status, "overflow", 300)
            acq["dropped_5min"] = delta_since(status, "dropped", 300)
            acq["sent_5min"] = delta_since(status, "sent", 300)
        acq["history"] = history(status)
        acq["messages"] = [{"t": iso(m["t"]), "msg": m["msg"]} for m in msgs if not m["msg"].startswith("grabbed=")][-40:]
        settings = [m for m in msgs if m["msg"].startswith("(II) camera settings")]
        acq["camera_settings"] = settings[-1]["msg"] if settings else None
        recent_err = [m for m in msgs if m["msg"].startswith("(EE)") and m["t"] and now - m["t"] < 600]
        acq["recent_errors"] = [m["msg"] for m in recent_err[-5:]]
        sess = session_info(out)
        acq["session"] = sess
        r["fmdt"] = fmdt_info(out, night.get("started"), procs)
        r["meteors"] = meteors_info(out, r["fmdt"]["launch"])
        summ = newest(os.path.join(out, "summary_*.txt"))
        if summ and (not night.get("started") or os.path.getmtime(summ) >= night["started"]):
            with open(summ, errors="replace") as f:
                r["summary"] = {"path": summ, "text": f.read()}
    r["acq"] = acq
    r["paths"] = paths_info(night, procs, r.get("fmdt"))
    if night.get("console_log"):
        r["console_tail"] = tail_lines(night["console_log"], 40)

    # disk
    dmount = (disk_of(out) if out else None) or CFG["disk"]
    disk = {"mount": dmount, "name": os.path.basename(dmount), "label": os.path.basename(dmount.rstrip("/")) or dmount,
            "mounted": is_mountpoint(dmount)}
    free, total = disk_free_gb(out or CFG["base"])
    disk.update(free_gb=free, total_gb=total)
    ifree, itotal = disk_free_gb(os.path.expanduser("~"))  # internal disk: FMDT per-frame logs, dashboard state, console logs
    disk.update(int_free_gb=ifree, int_total_gb=itotal)
    rate = None
    last = acq.get("last")
    try:
        fb = int(acq.get("session", {}).get("frame_bytes", 0))
    except (TypeError, ValueError):
        fb = 0
    if night["running"] and last and fb and last["disk_fps"] > 0:
        rate = last["disk_fps"] * fb * 3600 / 1e9
        if str(acq.get("session", {}).get("compression") or "none") != "none":   # compressed segments: what is really written
            ratio = recent_ratio(out, fb)
            if ratio:
                disk.update(rate_raw_gb_h=rate, compress_ratio=round(ratio, 2), compression=acq["session"]["compression"])
                rate /= ratio
    disk["rate_gb_h"] = rate
    disks = mounted_disks()
    for d in disks:   # hours of recording each disk can still hold (at the current rate, else Mono12p)
        d["current"] = d["mount"] == dmount
        r_ = rate or GB_PER_HOUR["Mono12p"]
        d["hours_left"] = max(0.0, d["free_gb"] - 20.0) / r_ if d["free_gb"] is not None else None
    disk["disks"] = disks
    if rate and free is not None:
        usable = max(0.0, free - 20.0)  # --min-free-gb default
        disk["hours_left"] = usable / rate
        if night.get("end"):
            disk["enough_until_end"] = now + disk["hours_left"] * 3600 >= night["end"]
    r["disk"] = disk

    clock = CLOCK.get()
    r["clock"] = {k: v for k, v in clock.items() if k not in ("tracking", "sources")}
    sysm = SYSMON.status()
    r["sys"] = sysm
    r["camera_usb"] = CAM_USB.get()["ok"]
    if sysm.get("ram_avail_gb") is not None and sysm.get("ram_total_gb"):
        if sysm["ram_avail_gb"] < 1.0:
            alert("error", "RAM almost exhausted: %.1f GB available" % sysm["ram_avail_gb"], key="ram|1")
        elif sysm["ram_avail_gb"] < 2.0:
            alert("warn", "RAM low: %.1f GB available" % sysm["ram_avail_gb"], key="ram|2")
    if sysm.get("mem_pressure"):
        alert("warn", "memory pressure: swapping in %.0f pages/s for %.0f s, kernel memory stall %.0f %%"
              % (sysm.get("swap_in_s") or 0, sysm.get("swap_in_sustained_s") or 0, sysm.get("mem_psi_some10") or 0),
              key="swap")
    hist = sysm.get("history") or []
    recent = [x["cpu"] for x in hist if x["t"] > now - 60]
    if recent and min(recent) > 90:
        alert("warn", "CPU above 90 %% for a minute (%.0f %%)" % recent[-1], key="cpu")
    # 30 s average (sampled every second), not one reading: turbo bursts give < 0.5 s peaks at ~90 °C.
    # Hysteresis: on above 90 °C, off below 85 °C; error at an average >= 100 °C or any peak >= 105 °C (Tjmax 110).
    tc, pk = sysm.get("temp_avg30_c"), sysm.get("temp_max30_c")
    if tc:
        TEMP_HOT["on"] = tc > 90 or (TEMP_HOT["on"] and tc >= 85) or pk >= 105
        if TEMP_HOT["on"]:
            TEMP_HOT["max"] = max(TEMP_HOT.get("max") or 0, pk)
            err = tc >= 100 or pk >= 105
            alert("error" if err else "warn", "CPU temperature high: %.0f °C over 30 s (peak %.0f °C; warning above 90 °C, "
                  "until below 85 °C)" % (tc, TEMP_HOT["max"]), key="temp|%s" % ("100" if err else "90"))
        else:
            TEMP_HOT["max"] = None
    gps = GPS.get()
    r["gps"] = gps

    # --- alerts -------------------------------------------------------------------------------------------------
    running = night["running"]
    paused_fmdt = running and os.path.exists(FMDT_PAUSE)
    if "fmdt" in r:
        r["fmdt"]["paused"] = paused_fmdt
    if paused_fmdt:
        alert("warn", "FMDT stopped from the dashboard since %s: no detection (the raw recording goes on); Start FMDT in Monitor"
              % (open(FMDT_PAUSE).read().strip()[11:16] + " UTC"), key="fmdt-paused")
    if running:
        if procs["run_night"] and not procs["acq"]:
            alert("error" if night.get("elapsed_s", 0) and night["elapsed_s"] > 30 else "warn",
                  "run_night.sh is running but basler_meteor_night is not")
        if procs["acq"] and not procs["run_night"]:
            alert("warn", "basler_meteor_night runs without run_night.sh (FMDT will not be restarted)")
        if last is None:
            if night.get("elapsed_s") and night["elapsed_s"] > 40:
                alert("error", "no status line in acquisition.log yet")
        else:
            if acq.get("age_s") is not None and acq["age_s"] > 3 * STATUS_PERIOD_S + 5:
                alert("error", "no status line for %d s (camera lost? acquisition stuck?)" % acq["age_s"], key="nostatus")
            if acq["gaps_5min"] > 0:
                alert("error", "camera frame gaps: +%d in the last 5 min (total %d)" % (acq["gaps_5min"], last["gaps"]), key="gaps|5")
            elif last["gaps"] > 0:
                alert("warn", "camera frame gaps since start: %d" % last["gaps"], key="gaps|all")
            if acq["overflow_5min"] > 0:
                alert("error", "RAM pool overflow: +%d frames lost in the last 5 min" % acq["overflow_5min"], key="ovf|5")
            elif last["overflow"] > 0:
                alert("warn", "RAM pool overflows since start: %d" % last["overflow"], key="ovf|all")
            if acq["err_5min"] > 0:
                alert("warn", "grab errors: +%d in the last 5 min" % acq["err_5min"], key="graberr")
            if last["raw_disabled"]:
                alert("error", "RAW RECORDING DISABLED (disk full or write error), FMDT only")
            if last["pool_free"] < 0.5 * last["pool"]:
                alert("warn", "RAM pool half full (%d/%d free): disk too slow?" % (last["pool_free"], last["pool"]), key="pool")
            if last["fmdt"] == "OFF":
                if paused_fmdt:
                    pass
                else:
                    alert("error" if not procs["fmdt"] else "warn", "FMDT not connected to the FIFO")
            if acq["dropped_5min"] > 0:
                tot = acq["dropped_5min"] + acq["sent_5min"]
                alert("warn", "FMDT too slow: %d frames dropped in the last 5 min (%.1f%%)"
                      % (acq["dropped_5min"], 100.0 * acq["dropped_5min"] / max(1, tot)), key="fmdtdrop")
            gf = acq.get("grab_fps")
            if gf is not None and gf < 20:
                alert("warn", "low frame rate: %.1f fps" % gf, key="lowfps")
        for m in acq.get("recent_errors", [])[-2:]:
            alert("error", m)
        applied = len(state.get("fmdt_applied", [])) if state and night.get("from_dashboard") else 0
        unplanned = r.get("fmdt", {}).get("restarts", 0) - applied  # "Apply now" restarts FMDT on purpose
        if unplanned > 0:
            alert("warn", "FMDT restarted %d time(s) (crash?)" % unplanned, key="fmdtrestart|%d" % unplanned)
        hl = disk.get("hours_left")
        if hl is not None:   # one alert per threshold crossed: each new step is a new key, so the page flashes again
            full_at = time.strftime("%H:%M", time.gmtime(now + hl * 3600))
            step = next((x for x in (1 / 6, 0.5, 1, 2, 3) if hl < x), None)
            late = disk.get("enough_until_end") is False
            if step is not None or late:
                lvl = "error" if hl < 1 else "warn"
                alert(lvl, "disk %s: about %s of recording left (full at %s UTC%s)"
                      % (disk["label"], fmt_left(hl), full_at, ", BEFORE the planned end" if late else ""),
                      key="disk-left|%s-%s" % (step, late))
        rem = night["end"] - now if night.get("end") else None
        if rem is not None and rem > 0 and not night.get("stopping"):   # reminders before the planned stop
            step = next((x for x in (1, 5, 10, 30, 60) if rem < x * 60), None)
            if step is not None:
                alert("warn", "the night stops in %s, at %s UTC (%s)"
                      % (fmt_left(rem / 3600) if rem >= 60 else "%d s" % rem, time.strftime("%H:%M", time.gmtime(night["end"])),
                         "moved earlier from the dashboard" if night.get("end_override") else "--until given at the start"),
                      key="end-soon|%d" % step)
        if not night.get("emulator") and not CAM_USB.get()["ok"]:
            alert("error", "camera 2676:ba02 not seen on USB")
    if not disk["mounted"] and (running or not any(d["mounted"] for d in disk["disks"])):
        alert("error" if running else "warn", ("DISK LOST: %s is no longer mounted (%s): nothing is recorded" if running
                                                else "disk %s not mounted (%s)") % (disk["label"], dmount), key="disk-unmounted")
    if running and out:
        cur = next((d for d in disk["disks"] if d["mount"] == dmount), None)
        if disk["mounted"] and cur and cur.get("ro"):
            alert("error", "DISK READ-ONLY: %s was remounted read-only (write error?): nothing is recorded" % disk["label"],
                  key="disk-ro")
        if disk["mounted"] and not os.path.isdir(out):
            alert("error", "night folder gone: %s" % out, key="out-gone")
        elif disk["mounted"]:
            seg, mt = newest_segment(out)
            el = night.get("elapsed_s") or 0
            lr = acq.get("last") or {}
            ending = night.get("stopping") or (night.get("end") and now > night["end"] - 10)
            if not lr.get("raw_disabled") and not ending and el > 60 and (mt is None or now - mt > 30):
                alert("error", "raw segments not written for %s on %s (disk lost? write error?)"
                      % ("ever" if mt is None else "%d s" % (now - mt), disk["label"]), key="seg-stale")
    if clock.get("available"):
        if clock["leap"] != "Normal":
            alert("error" if running else "warn", "clock NOT synchronized (chrony leap status: %s)" % clock["leap"], key="clock|leap")
        elif not clock["gps_selected"]:
            alert("warn", "chrony is not locked on GPS (selected: %s)" % clock["selected_source"], key="clock|src")
        elif clock.get("offset_s") is not None and abs(clock["offset_s"]) > 0.1:
            alert("warn", "clock offset %.0f ms" % (clock["offset_s"] * 1000), key="clock|off")
    else:
        alert("warn", "chronyc not available")
    if gps.get("ok"):
        GPS_TRACK.update(last_ok=now, lost_since=None)
    elif GPS_TRACK["lost_since"] is None:
        GPS_TRACK["lost_since"] = now
    if not gps.get("ok"):
        why = "gpsd not answering" if not gps.get("available") else gps.get("fix")
        if GPS_TRACK["last_ok"]:
            ls = GPS_TRACK["lost_since"]
            alert("warn", "GPS LOST since %s UTC (%s): %s; chrony keeps the clock on its last fix (it drifts slowly)"
                  % (time.strftime("%H:%M", time.gmtime(ls)), fmt_left((now - ls) / 3600), why), key="gps-lost")
        else:
            alert("warn", "GPS: %s" % why, key="gps-none")
    if running and procs["run_night"] and not procs["gps"] and (night.get("elapsed_s") or 0) > 60 \
            and os.path.exists(os.path.join(out or "", "gps.log")):
        alert("warn", "GPS log stopped: gpspipe no longer runs (positions not recorded in gps_*.json)", key="gps-log")
    r["black"] = black = black_clip(night, procs)
    if black and black["real"] and black["clipped"]:
        alert("warn", "black level clipped: %.0f %% of the pixels are at 0 (the camera cuts the dark half of the sky noise: "
              "raise BlackLevel in its configuration)" % black["zero_pct"], key="blackclip")
    if ifree is not None:
        if ifree < 5:
            alert("error", "internal disk almost full: %.1f GB free (FMDT logs, dashboard state)" % ifree, key="int-5")
        elif ifree < 20:
            alert("warn", "internal disk low: %.0f GB free (FMDT logs, dashboard state)" % ifree, key="int-20")
    r["alerts"] = alerts
    r["phase"] = "stopping" if night.get("stopping") else ("running" if running else
                                                           ("finished" if out and r.get("summary") else "idle"))
    return r


# ------------------------------------------------------------------------------------------------------------------ #
# Pre-flight
# ------------------------------------------------------------------------------------------------------------------ #

def preflight(pixfmt="Mono12p", hours=None, disk=None, night=None):
    checks = []

    def add(name, level, detail):
        checks.append({"name": name, "level": level, "detail": detail})

    procs = scan_procs()
    disk = disk or CFG["disk"]
    rate = GB_PER_HOUR.get(pixfmt, 308)
    disks = mounted_disks()
    for dk in disks:   # the chosen disk (checked), the others for information
        chosen = dk["mount"] == disk
        if not chosen and not dk["mounted"]:
            continue
        name = "Disk %s%s" % (dk["name"], " (chosen)" if chosen else "")
        if dk["mounted"]:
            h = max(0.0, dk["free_gb"] - 20) / rate
            lvl = "ok" if (hours is None or h >= hours) and h > 2 else ("warn" if h > 1 else "error")
            add(name, lvl if chosen else "ok", "%s mounted (%s), %.0f GB free of %.0f GB -> %.1f h of %s at ~%d GB/h%s"
                % (dk["mount"], dk["fs"], dk["free_gb"], dk["total_gb"], h, pixfmt, rate,
                   "" if hours is None or not chosen else " (needed: %.1f h)" % hours))
        else:
            add(name, "error", "%s is NOT mounted (Machine -> Mount disks)" % dk["mount"])
    if disk not in [d["mount"] for d in disks]:
        add("Disk", "error", "%s is not a mounted external disk" % disk)
    # the night folder the launch would write to (Start form; by default the night of today)
    for n in [night if night and re.match(r"^[\w-]{1,32}$", night) else default_night()]:
        d = night_dir(n, disk)
        segs = len(segz.list_segments(d))
        if segs:
            add("Night folder %s" % n, "warn", "%s already contains %d raw segments (a new launch appends)" % (d, segs))
    c = check_clock()
    if not c["available"]:
        add("Clock (chrony)", "error", "chronyc not available")
    else:
        lvl = "ok" if c["ok"] and c["gps_selected"] else ("warn" if c["ok"] else "error")
        add("Clock (chrony)", lvl, "leap=%s, selected source=%s, reference=%s, offset=%s ms"
            % (c["leap"], c["selected_source"], c["reference"],
               "?" if c["offset_s"] is None else "%.1f" % (c["offset_s"] * 1000)))
    g = check_gps()
    add("GPS", "ok" if g.get("mode", 0) == 3 else ("warn" if g.get("mode", 0) == 2 else "error"),
        "%s%s%s" % (g.get("fix"),
                    ", lat %.5f lon %.5f alt %.0f m" % (g["lat"], g["lon"], g.get("alt") or 0) if g.get("lat") else "",
                    ", %s/%s satellites used/seen" % (g.get("sats_used"), g.get("sats_seen"))
                    if g.get("sats_seen") is not None else ""))
    cam = check_camera_usb()
    add("Camera USB", "ok" if cam["ok"] else "error",
        "; ".join(cam["devices"]) if cam["devices"] else "no Basler device (2676:ba02) on USB")
    add("Pylon Viewer", "error" if procs["viewer"] else "ok",
        "running (pid %s): close it, only one application can open the camera" % procs["viewer"][0]["pid"]
        if procs["viewer"] else "not running")
    busy = procs["acq"] + procs["preview"] + procs["configure"] + procs["run_night"]
    add("Camera free", "error" if busy else "ok",
        "in use by: " + ", ".join("%s (%d)" % (os.path.basename(p["argv"][0]), p["pid"]) for p in busy)
        if busy else "no acquisition running")
    acq_bin = os.path.join(CFG["acq_dir"], "basler_meteor_night")
    fmdt_bin = CFG["fmdt_bin"]
    for name, p in (("basler_meteor_night", acq_bin), ("FMDT", fmdt_bin),
                    ("run_night.sh", os.path.join(CFG["acq_dir"], "run_night.sh"))):
        add(name, "ok" if os.access(p, os.X_OK) else "error", p if os.access(p, os.X_OK) else "%s not found" % p)
    try:
        with open("/sys/module/usbcore/parameters/usbfs_memory_mb") as f:
            mb = int(f.read())
        add("usbfs memory", "ok" if mb >= 1000 or mb == 0 else "warn", "%d MB" % mb)
    except (OSError, ValueError):
        pass
    add("tmux", "ok" if shutil.which("tmux") else "error", shutil.which("tmux") or "not installed")
    rc, out = run(["loginctl", "show-user", str(os.getuid()), "-p", "Linger"], timeout=5)
    if "Linger=no" in out:
        add("Session", "warn", "linger is off: do not log out of ALL sessions (RDP + SSH) during the night "
                               "(disconnecting is fine). 'loginctl enable-linger' removes this risk")
    return checks


# ------------------------------------------------------------------------------------------------------------------ #
# Start / stop
# ------------------------------------------------------------------------------------------------------------------ #

SAFE_OPTS_RE = re.compile(r"^[A-Za-z0-9_\-.=:/ ,+]*$")


def emulator_args(args, emulator):
    if emulator and "--serial" not in args:
        return args + ["--serial", EMULATOR_SERIAL]
    return args


RN_DEFAULT_RE = re.compile(r'^([A-Z_]+)="\$\{\1:-(.*)\}"')


def run_night_defaults():
    """VAR -> default value, read from run_night.sh (the script stays the reference for every setting)."""
    d = {}
    try:
        with open(os.path.join(CFG["acq_dir"], "run_night.sh")) as f:
            for line in f:
                m = RN_DEFAULT_RE.match(line.split("  #")[0].strip())
                if m:
                    d[m.group(1)] = m.group(2)
    except OSError:
        pass
    return d


def expand_rn(value, night=None, extra=None):
    """Expand the few shell variables used in run_night.sh defaults, for display."""
    v = {"HERE": CFG["acq_dir"], "HOME": os.path.expanduser("~"), "DISK": CFG["disk"], "BASE": CFG["base"],
         "NIGHT": night or "<night>"}
    v.update(extra or {})
    value = value.replace("$(id -u)", str(os.getuid())).replace("$(date -u +%d)", utc_now().strftime("%d"))
    for _ in range(3):
        value = re.sub(r"\$\{?([A-Z_]+)\}?", lambda m: v.get(m.group(1), m.group(0)), value)
    return os.path.normpath(value) if value.startswith("/") else value


def tmux_has_session():
    rc, _ = run(TMUX + ["has-session", "-t", TMUX_SESSION], timeout=5)
    return rc == 0


START_LOCK = threading.Lock()
START_GRACE_S = 30  # a night started less than this ago may not be visible in /proc yet


# ---- options typed by hand in the Start form: what run_night.sh already sets is refused, typos are caught ----
FMDT_PRESET_OPTS = ("--ccl-hyst-lo", "--ccl-hyst-hi", "--knn-d", "--trk-ddev")
FMDT_SCRIPT_OPTS = {  # option -> why it cannot be typed
    "--vid-in-path": "run_night.sh feeds FMDT from the camera pipe",
    "--vid-in-dec": "run_night.sh feeds FMDT from the camera pipe (RAW-STREAM)",
    "--log-path": "run_night.sh sets the folder of the per-frame logs (the dashboard reads them there)",
    "--log-trk-end": "run_night.sh already passes it",
    "--trk-roi-path": "run_night.sh sets this file (the dashboard reads it)",
    "--vid-ext-path": "run_night.sh sets the folder of the meteor clips",
    "--vid-ext-margin": "set by run_night.sh (FMDT_EXT_MARGIN, 15 frames by default)",
    "--help": "FMDT would print its help and detect nothing",
    "--version": "FMDT would print its version and detect nothing",
}
FMDT_WARN_OPTS = {
    "--vid-in-start": "frame selection is meant for a video file, not for the live camera",
    "--vid-in-stop": "FMDT would stop detecting after this frame, then be restarted in a loop",
    "--vid-in-skip": "FMDT would analyse only one frame out of several: fast meteors are lost",
    "--vid-in-loop": "meant for a video file, not for the live camera",
    "--vid-in-buff": "meant for a video file: buffering a live stream fills the memory",
    "--vid-out-path": "FMDT would also encode the whole night as a video: CPU and disk load, frames may be dropped",
    "--vid-out-play": "needs a screen: without one FMDT may stop",
    "--ccl-fra-path": "writes one debug image per frame: millions of files in a night",
}
ACQ_FORM_OPTS = {  # basler_meteor_night option -> where it is really set
    "--out-dir": "use the Output folder field",
    "--config": "use the Camera .pfs field",
    "--pixel-format": "use the Raw format selector",
    "--segment-s": "set by run_night.sh (SEGMENT_S, 120 s by default)",
    "--fmdt-fifo": "run_night.sh sets the camera -> FMDT pipe",
    "--fmdt-shift": "use the FMDT_SHIFT field",
    "--fmdt-black": "use the FMDT_BLACK field",
    "--duration-min": "use the Duration field",
    "--until": "use the Stop time field",
    "--configure-only": "the camera would be configured and nothing recorded",
    "--help": "the program would print its help and record nothing",
}
ACQ_WARN_OPTS = {
    "--no-raw": "the raw frames are NOT recorded: only the FMDT clips remain, nothing to replay or re-analyse",
    "--save-pfs": "writes a camera configuration file at each start",
}
_HELP_CACHE = {}


_CODECS_CACHE = {}


def acq_codecs():
    """Codecs the acquisition program can write raw segments with (--compress), read from its --help: ['none'] for a
    program that does not know the option (older build), ['none', 'zstd', 'lz4'] when everything is built in."""
    binary = os.path.join(CFG["acq_dir"], "basler_meteor_night")
    try:
        key = (binary, os.path.getmtime(binary))
    except OSError:
        return ["none"]
    if key not in _CODECS_CACHE:
        rc, out = run([binary, "--help"], timeout=10)
        m = re.search(r"Codecs built in:\s*(.*)", out or "")
        _CODECS_CACHE.clear()
        _CODECS_CACHE[key] = [c for c in (m.group(1).split() if m else []) if c in ("none", "zstd", "lz4")] or ["none"]
    return _CODECS_CACHE[key]


def help_options(binary, kind):
    """{option: takes a value?} read from the program's own --help, None when it cannot be read."""
    try:
        key = (binary, os.path.getmtime(binary))
    except OSError:
        return None
    if key not in _HELP_CACHE:
        rc, out = run([binary, "--help"], timeout=10)
        opts = {}
        for line in (out or "").splitlines():
            m = re.match(r"\s+(--[a-z0-9-]+)(\s+<)?", line)
            if m:
                opts[m.group(1)] = bool(m.group(2)) if kind == "acq" else line.rstrip().endswith("]")
        _HELP_CACHE.clear()
        _HELP_CACHE[key] = opts if len(opts) > 5 else None
    return _HELP_CACHE[key]


def _scan_opts(text, known, add):
    """Options of one field, in order; reports unknown ones and missing / unexpected values through add(level, msg)."""
    toks, found, i = text.split(), [], 0
    while i < len(toks):
        t = toks[i]
        i += 1
        if not t.startswith("--"):
            add("error", "'%s' is not an option (options start with --)" % t)
            continue
        found.append(t)
        valued = known.get(t) if known else None
        nxt = toks[i] if i < len(toks) else None
        has_val = nxt is not None and not nxt.startswith("--")
        if known is not None and t not in known:
            add("error", "%s does not exist%s" % (t, _closest(t, known)))
            i += has_val
        elif valued is None:  # option list not available: accept "--opt value"
            i += has_val
        elif valued and not has_val:
            add("error", "%s needs a value" % t)
        elif valued:
            i += 1
        elif has_val:
            add("error", "%s takes no value: remove '%s'" % (t, nxt))
            i += 1
    return found


def _closest(opt, known):
    import difflib
    m = difflib.get_close_matches(opt, list(known), n=1, cutoff=0.7)
    return " (did you mean %s?)" % m[0] if m else ""


def check_options(p):
    """Problems in the free-text option fields of the Start form: [{level: error|warn, field, label, msg}]."""
    issues = []
    rnd = run_night_defaults()
    demo = bool(p.get("demo"))

    def field(key, label, known, forbidden, warned, what):
        text = str(p.get(key) or "").strip()

        def add(level, msg):
            issues.append({"level": level, "field": key, "label": label, "msg": msg})
        if not SAFE_OPTS_RE.match(text):
            add("error", "forbidden character (allowed: letters, digits and _ - . = : / , +)")
            return []
        found = _scan_opts(text, known, add)
        for o in dict.fromkeys(found):
            if o in forbidden:
                add("error", "%s is not allowed here: %s" % (o, forbidden[o]))
            elif o in warned:
                add("warn", "%s: %s" % (o, warned[o]))
            if found.count(o) > 1:
                add("warn", "%s is given %d times" % (o, found.count(o)))
        if known is None and text:
            add("warn", "the option names could not be checked (%s --help did not answer)" % what)
        return found

    fmdt_known = help_options(expand_rn(rnd.get("FMDT_BIN", "")), "fmdt")
    acq_known = help_options(expand_rn(rnd.get("ACQ_BIN", "")), "acq")
    if acq_known is not None:
        acq_known = dict(acq_known, **{"--out-dir": True, "--config": True, "--configure-only": False, "--help": False})
    preset = {o: "set it in the FMDT settings of this page (it can then be changed during the night with Apply now)"
              for o in FMDT_PRESET_OPTS}
    fmdt_forbidden = dict(FMDT_SCRIPT_OPTS, **preset)
    unknown_fmdt = "FMDT"
    f_opts = field("fmdt_opts", "FMDT options (FMDT_OPTS)", fmdt_known, fmdt_forbidden, FMDT_WARN_OPTS, unknown_fmdt)
    f_extra = field("fmdt_extra", "FMDT_EXTRA", fmdt_known, fmdt_forbidden, FMDT_WARN_OPTS, unknown_fmdt)
    for o in sorted(set(f_opts) & set(f_extra)):
        issues.append({"level": "warn", "field": "fmdt_extra", "label": "FMDT_EXTRA",
                       "msg": "%s is already in FMDT options" % o})
    if "fmdt_opts" in p:
        why = {"--trk-all": "FMDT then reports the meteors only: no stars and no noise in Replay",
               "--mtn-no-reg": "FMDT then compensates a camera motion: wrong for a fixed camera",
               "--vid-out-id": "the clips lose the track numbers", "--vid-out-frameid": "the clips lose the frame numbers",
               "--vid-out-legend": "the clips lose their legend"}
        for o in rnd.get("FMDT_OPTS", DEFAULT_FMDT_OPTS).split():
            if o.startswith("--") and o not in f_opts:
                issues.append({"level": "warn", "field": "fmdt_opts", "label": "FMDT options (FMDT_OPTS)",
                               "msg": "%s was removed from the default options%s" % (o, ": " + why[o] if o in why else "")})
    if "fmdt_live" in p:   # Monitor: any FMDT options applied live (they override FMDT_OPTS / FMDT_EXTRA)
        field("fmdt_live", "Other FMDT options (live)", fmdt_known, fmdt_forbidden, FMDT_WARN_OPTS, unknown_fmdt)
    a_cam = [] if demo else field("cam_opts", "Camera options (CAM_OPTS)", acq_known, ACQ_FORM_OPTS, ACQ_WARN_OPTS,
                                  "basler_meteor_night")
    a_extra = field("extra_args", "Extra basler_meteor_night arguments", acq_known, ACQ_FORM_OPTS, ACQ_WARN_OPTS,
                    "basler_meteor_night")
    for o in sorted(set(a_cam) & set(a_extra)):
        issues.append({"level": "warn", "field": "extra_args", "label": "Extra basler_meteor_night arguments",
                       "msg": "%s is also in Camera options: it is given twice" % o})
    if "--serial" in a_extra and demo:
        issues.append({"level": "error", "field": "extra_args", "label": "Extra basler_meteor_night arguments",
                       "msg": "--serial is not allowed for a demo night: it plays the demo videos, not a camera"})
    return issues


def check_options_api(p):
    return 200, {"issues": check_options(p)}


EMULATOR_PFS = """# {05D8C294-F295-4dfb-9D01-096BD04049F4}
# GenApi persistence file (version 3.0.0)
# Device = Basler::CamEmuDeviceParams
Width\t1920
Height\t1200
PixelFormat\tMono8
TestImageSelector\tTestimage2
ImageFileMode\tOff
"""


def emulator_params(p):
    """The Pylon camera emulator (test pattern) cannot load the .pfs of the real camera ('CenterX' not found) nor take
    its gain / exposure / gamma: it gets its own small .pfs (same image size as the real camera) and the frame rate only."""
    if not p.get("emulator") or p.get("demo"):
        return p
    path = os.path.join(STATE_DIR, "emulator_test.pfs")
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(path, "w") as f:
            f.write(EMULATOR_PFS)
    except OSError:
        return p
    m = re.search(r"--fps\s+(\S+)", str(p.get("cam_opts") or ""))
    return dict(p, cam_pfs=path, cam_opts="--fps %s" % (m.group(1) if m else "25"))


def start_night(p):
    night0, _, _ = current_night()
    if not night0["running"]:
        try:
            os.remove(FMDT_PAUSE)   # a new night starts with FMDT
        except FileNotFoundError:
            pass
    if not START_LOCK.acquire(blocking=False):
        return 409, {"error": "a start is already in progress"}
    try:
        return _start_night(emulator_params(p))
    finally:
        START_LOCK.release()


def _start_night(p):
    night, procs, state = current_night()
    if state.get("started") and time.time() - state["started"] < START_GRACE_S and not state.get("stop_requested"):
        return 409, {"error": "a night was started %d s ago: wait for it to appear (or stop it) before starting another"
                              % (time.time() - state["started"])}
    if night["running"]:
        return 409, {"error": "a night is already running (pid %s)" % night.get("run_night_pid", night.get("acq_pid"))}
    if procs["configure"]:
        return 409, {"error": "camera configuration in progress"}
    if procs["preview"]:
        stop_preview(wait=True)
    if p.get("demo"):  # demo night: the emulator replays the demo videos through the whole chain
        if not DEMO["prep"].ready():
            return 409, {"error": "the demo night is not prepared: Start tab -> tick Demo night -> Prepare demo night"}
        try:
            dur = min(DEMO_MAX_MIN, float(p.get("duration_min") or 5))
        except ValueError:
            return 400, {"error": "duration must be a number of minutes"}
        ddisk = (p.get("disk") or "").strip() or CFG["disk"]
        dk = next((d for d in mounted_disks() if d["mount"] == ddisk), None)
        if not dk or not dk["mounted"]:
            return 400, {"error": "disk %s is not mounted" % ddisk}
        p = dict(p, out=(p.get("out") or "").strip() or os.path.join(demo_root(ddisk), utc_now().strftime("%Y%m%d_%H%M%S")),
                 until="", duration_min="%g" % dur, cam_pfs=DEMO["prep"].pfs, cam_opts="--fps 25", fmdt_shift="", fmdt_black="",
                 pixel_format="Mono8",
                 emulator=True, force=True)
    nightn = str(p.get("night", "")).strip()
    out = (p.get("out") or "").strip()
    disk = (p.get("disk") or "").strip() or CFG["disk"]
    if not out:
        if not re.fullmatch(r"\d{1,2}", nightn):
            return 400, {"error": "night must be a day number (e.g. 12)"}
        dk = next((d for d in mounted_disks() if d["mount"] == disk), None)
        if not dk:
            return 400, {"error": "unknown disk: %s" % disk}
        if not dk["mounted"]:
            return 400, {"error": "disk %s is not mounted" % disk}
        out = night_dir(nightn, disk)
    out = os.path.abspath(os.path.expanduser(out))
    disk = disk_of(out) or disk   # run_night.sh checks itself that OUT is on an external disk
    args = []
    until = (p.get("until") or "").strip()
    dur = str(p.get("duration_min") or "").strip()
    end = None
    if until:
        try:
            end = dt.datetime.strptime(until, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
        except ValueError:
            return 400, {"error": "--until must be YYYY-mm-ddTHH:MM:SS (UTC)"}
        if end <= time.time():
            return 400, {"error": "--until is in the past"}
        args += ["--until", until]
    elif dur:
        try:
            if float(dur) <= 0:
                raise ValueError
        except ValueError:
            return 400, {"error": "duration must be a positive number of minutes"}
        args += ["--duration-min", dur]
    extra = (p.get("extra_args") or "").strip()
    for name, val in (("camera options", p.get("cam_opts", "")), ("FMDT options", p.get("fmdt_opts", "")),
                      ("extra arguments", extra)):
        if not SAFE_OPTS_RE.match(val or ""):
            return 400, {"error": "forbidden character in %s" % name}
    args = emulator_args(args + shlex.split(extra), p.get("emulator"))
    env = {
        "OUT": out,
        "NIGHT": nightn or os.path.basename(out),
        "DISK": disk,
        "GPS_LOG": "1" if p.get("gps_log", True) else "0",
        "DASHBOARD_LAUNCH": utc_now().strftime("%Y%m%d_%H%M%S"),
    }
    blk = str(p.get("fmdt_black") if p.get("fmdt_black") is not None else "").strip().lower()
    if blk and blk != "auto" and not (blk.isdigit() and int(blk) <= 65535):
        return 400, {"error": "FMDT_BLACK must be 'auto' (sky background measured every second) or an integer "
                              "(raw units, e.g. 0..4095 in 12 bits)"}
    p = dict(p, fmdt_black=blk)
    sh = str(p.get("fmdt_shift") if p.get("fmdt_shift") is not None else "").strip().lower()
    if sh and sh != "auto" and not (sh.isdigit() and int(sh) <= 16):
        return 400, {"error": "FMDT_SHIFT must be 'auto' (from the pixel format) or an integer 0..16"}
    pix = str(p.get("pixel_format") or "").strip()
    if pix and pix not in RAW_FORMATS:
        return 400, {"error": "raw format must be one of %s" % ", ".join(RAW_FORMATS)}
    if p.get("emulator") or p.get("demo"):
        pix = "Mono8"  # the Pylon camera emulator has no Mono12p
    p = dict(p, fmdt_shift=sh, pixel_format=pix)
    comp = str(p.get("compress") or "none").strip()
    if comp not in ("none", "zstd", "lz4"):
        return 400, {"error": "compression must be none, zstd or lz4"}
    if comp != "none":
        if comp not in acq_codecs():
            return 400, {"error": "the acquisition program of this machine cannot write %s segments (it knows: %s): rebuild it "
                                  "(make basler_meteor_night)" % (comp, ", ".join(acq_codecs()))}
        args += ["--compress", comp]   # run_night.sh hands its extra arguments to basler_meteor_night
    bad = [i for i in check_options(p) if i["level"] == "error"]
    if bad:
        return 400, {"error": "; ".join("%s: %s" % (i["label"], i["msg"]) for i in bad[:4])}
    # run_night.sh settings: passed only when they differ from the script's own defaults
    rnd = run_night_defaults()
    for var, key in (("CAM_OPTS", "cam_opts"), ("FMDT_OPTS", "fmdt_opts"), ("FMDT_EXTRA", "fmdt_extra"),
                     ("FMDT_SHIFT", "fmdt_shift"), ("FMDT_BLACK", "fmdt_black"), ("PIXEL_FORMAT", "pixel_format")):
        val = str(p.get(key) if p.get(key) is not None else "").strip()
        if not SAFE_OPTS_RE.match(val):
            return 400, {"error": "forbidden character in %s" % var}
        if val and val != rnd.get(var, "Mono12p" if var == "PIXEL_FORMAT" else ""):
            env[var] = val
    # FMDT detection settings: from the form, else from the camera preset
    preset = p.get("fmdt_preset") or (DEMO_PRESET if p.get("demo") else MISSION_PRESET)
    fp, err = check_fmdt_params(p.get("fmdt_params") or preset_values(preset))
    if err:
        return 400, {"error": err}
    rnp = rn_fmdt_params()
    for k, var, _, _, _ in FMDT_PARAMS:
        if fp[k] != rnp.get(k):
            env[var] = fp[k]
    p, err = with_black_level(p)
    if err:
        return 400, {"error": err}
    pfs = (p.get("cam_pfs") or "").strip()
    if pfs:
        if not os.path.isfile(pfs):
            return 400, {"error": "camera .pfs file not found: %s" % pfs}
        if pfs != expand_rn(rnd.get("CAM_PFS", "")):
            env["CAM_PFS"] = pfs
    if p.get("force"):
        env["FORCE"] = "1"
    wrapper = fmdt_live_wrapper(expand_rn(rnd.get("FMDT_BIN", "")) or CFG["fmdt_bin"])
    if wrapper:
        env["FMDT_BIN"] = wrapper
    if p.get("emulator"):
        env["PYLON_CAMEMU"] = "1"
    if p.get("demo"):
        env["DASHBOARD_DEMO"] = "1"
        env["LOGS"] = os.path.join(DEMO["logs_root"], env["DASHBOARD_LAUNCH"])  # FMDT per-frame logs, kept apart
    fifo = (p.get("fifo") or "").strip()  # optional: a separate FIFO lets a test run beside another acquisition
    if fifo:
        if not re.fullmatch(r"/[A-Za-z0-9_\-./]+", fifo):
            return 400, {"error": "bad FIFO path"}
        env["FIFO"] = fifo
    tag = env["DASHBOARD_LAUNCH"]
    os.makedirs(STATE_DIR, exist_ok=True)
    console = os.path.join(STATE_DIR, "run_night_%s.log" % tag)
    # values applied live during a previous night must not leak into this one
    live, _ = live_files(env)
    try:
        os.remove(live)
    except OSError:
        pass
    # kill the previous (finished) tmux session, if any -- never while a night process exists
    again = scan_procs()
    if again["run_night"] or again["acq"]:
        return 409, {"error": "a night is already running"}
    if tmux_has_session():
        run(TMUX + ["kill-session", "-t", TMUX_SESSION], timeout=5)
    envs = " ".join("%s=%s" % (k, shlex.quote(v)) for k, v in env.items())
    script = ("cd %s && env %s ./run_night.sh %s 2>&1 | tee -i -a %s; "
              "echo; echo '=== run_night.sh finished (this tmux window can be closed) ==='; exec bash"
              % (shlex.quote(CFG["acq_dir"]), envs, " ".join(shlex.quote(a) for a in args), shlex.quote(console)))
    with open(console, "a") as f:
        f.write("# %s started from the dashboard: %s\n" % (iso(time.time()), script))
    tmux_cmd = TMUX + ["new-session", "-d", "-s", TMUX_SESSION, "-x", "200", "-y", "50", "bash", "-c", script]
    # own systemd scope: the night does not live in the dashboard service's cgroup (stop/restart can't touch it)
    rc, outp = 1, ""
    if shutil.which("systemd-run"):
        rc, outp = run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--unit", "geminids-night-" + tag,
                        "--description", "Geminids night %s -> %s" % (tag, out)] + tmux_cmd, timeout=10)
    if rc != 0:
        rc, outp = run(tmux_cmd, timeout=10)
    if rc != 0:
        return 500, {"error": "tmux failed: " + outp}
    state = {"tag": tag, "started": time.time(), "out": out, "night": env["NIGHT"], "until": until or None,
             "duration_min": dur or None, "env": env, "args": args, "console_log": console,
             "emulator": bool(p.get("emulator")), "end": end, "fmdt_preset": preset, "fmdt_params": fp}
    write_json(STATE_FILE, state)
    return 200, {"ok": True, "out": out, "console_log": console,
                 "tmux": "tmux -L geminids attach -t %s" % TMUX_SESSION}


def set_night_end(p):
    """Monitor: new end of the running night (UTC). Earlier than the --until of the acquisition: the dashboard stops
    the night itself at that time (END_WATCH). Later: impossible, the acquisition stops itself at its --until."""
    night, procs, state = current_night()
    if not night["running"] or not procs["acq"]:
        return 409, {"error": "no night running"}
    acq_pid = procs["acq"][0]["pid"]
    if p.get("reset"):
        state.pop("end_override", None)
        write_json(STATE_FILE, state)
        return 200, {"ok": True, "end": iso(night.get("end_planned"))}
    try:
        t = dt.datetime.strptime(str(p.get("until") or "").strip(), "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return 400, {"error": "the end time must be YYYY-mm-ddTHH:MM:SS (UTC)"}
    if t < time.time() + 30:
        return 400, {"error": "the end time is in the past (or less than 30 s away): use Stop night to stop now"}
    planned = night.get("end_planned")
    if planned and t > planned:
        return 400, {"error": "the acquisition was started with --until %s UTC and stops itself then: a later end "
                              "cannot be set while it runs (it would need a restart)" % iso(planned)[:19].replace("T", " ")}
    state["end_override"] = {"t": t, "acq_pid": acq_pid, "set": time.time()}
    write_json(STATE_FILE, state)
    return 200, {"ok": True, "end": iso(t)}


def end_watch():
    """Stops the running night at the end set from Monitor (earlier than its --until)."""
    while True:
        try:
            night, procs, state = current_night()
            if (night["running"] and night.get("end_override") and night.get("end")
                    and time.time() >= night["end"] and not night.get("stopping")):
                print("end of the night set from the dashboard reached: stopping", flush=True)
                stop_night({})
        except Exception as e:  # keep watching whatever happens
            print("end_watch:", e, flush=True)
        time.sleep(2)


def stop_night(p):
    night, procs, state = current_night()
    if not night["running"]:
        return 409, {"error": "no acquisition running"}
    targets = [x["pid"] for x in procs["run_night"]]
    if p.get("escalate") or not targets:
        targets += [x["pid"] for x in procs["acq"]]
    for pid in targets:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if state:
        state["stop_requested"] = time.time()
        write_json(STATE_FILE, state)
    return 200, {"ok": True, "signalled": targets}


# ------------------------------------------------------------------------------------------------------------------ #
# Camera configuration (--configure-only)
# ------------------------------------------------------------------------------------------------------------------ #

def configure_camera(p):
    p = emulator_params(p)
    p, err = with_black_level(p)
    if err:
        return 400, {"error": err}
    _, procs, _ = current_night()
    if procs["acq"] or procs["run_night"] or procs["configure"]:
        return 409, {"error": "camera busy: an acquisition is running"}
    if not p.get("emulator") and not check_camera_usb()["ok"]:
        return 409, {"error": NO_CAMERA}
    if procs["preview"]:
        stop_preview(wait=True)
    opts = p.get("cam_opts") or ""
    if not SAFE_OPTS_RE.match(opts):
        return 400, {"error": "forbidden character in camera options"}
    cmd = [os.path.join(CFG["acq_dir"], "basler_meteor_night"), "--configure-only"]
    pfs = (p.get("cam_pfs") or "").strip()
    if pfs:
        cmd += ["--config", pfs]
    cmd += emulator_args(shlex.split(opts), p.get("emulator"))
    save = (p.get("save_name") or "").strip()
    if save:
        if not re.fullmatch(r"[A-Za-z0-9_\-.]+", save):
            return 400, {"error": "bad file name"}
        if not save.endswith(".pfs"):
            save += ".pfs"
        os.makedirs(PFS_DIR, exist_ok=True)
        save = os.path.join(PFS_DIR, save)
        cmd += ["--save-pfs", save]
    env = dict(os.environ)
    if p.get("emulator"):
        env["PYLON_CAMEMU"] = "1"
    rc, out = run(cmd, timeout=90, env=env)
    return 200, {"ok": rc == 0, "rc": rc, "cmd": " ".join(shlex.quote(c) for c in cmd), "output": out,
                 "saved": save if rc == 0 and save else None}


DISK_LABELS = ["ExtremePro", "HDD Backup"]  # file system labels of the mission disks (polkit-meteor-disks.rules)


def label_dev(label):
    """/dev/disk/by-label/ path of a file system label, escaped as udev does: "HDD Backup" -> "HDD\\x20Backup"
    (a space, like any character outside [A-Za-z0-9#+-.:=@_], becomes \\xHH)."""
    safe = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789#+-.:=@_")
    return "/dev/disk/by-label/" + "".join(c if c in safe else "\\x%02x" % ord(c) for c in label)


def mount_ssd(p=None):
    """Mount the mission disks (SSD, HDD) through udisks (same mount points as the GNOME automount). Needs the polkit
    rule when no desktop session is open (polkit-meteor-disks.rules, see README)."""
    labels = [os.path.basename(CFG["disk"])] + [l for l in DISK_LABELS if l != os.path.basename(CFG["disk"])]
    lines, ok_all, any_plugged = [], True, False
    mounted = {d["name"] for d in mounted_disks() if d["mounted"]}
    for label in labels:
        if label in mounted:
            lines.append("%s already mounted" % label)
            any_plugged = True
            continue
        dev = label_dev(label)
        if not os.path.exists(dev):
            lines.append("%s not plugged in" % label)
            continue
        any_plugged = True
        rc, out = run(["udisksctl", "mount", "--no-user-interaction", "-b", dev], timeout=30)
        if rc != 0:
            ok_all = False
            if "NotAuthorized" in out:
                out += " (not authorized without a desktop session: install the polkit rule, README)"
        lines.append("%s: %s" % (label, out.strip()))
    if not any_plugged:
        return 404, {"error": "no mission disk plugged in (%s)" % ", ".join(labels)}
    if ok_all:
        return 200, {"ok": True, "output": "\n".join(lines)}
    return 500, {"error": "\n".join(lines)}


BLACK_LINE_RE = re.compile(r"^(BlackLevel\t(?:\{[^}\n]*\}\t)?)(\S+)[ \t]*$", re.M)   # "BlackLevel<TAB>{BlackLevelSelector=All}<TAB>0.00000"


def pfs_black(path):
    """Black level written in a camera .pfs file (grey levels of the sensor), None when it has none or cannot be read."""
    try:
        with open(path, errors="replace") as f:
            m = BLACK_LINE_RE.search(f.read())
        return float(m.group(2)) if m else None
    except (OSError, ValueError):
        return None


def with_black_level(p):
    """A black level given in the form (black_level, empty = the value of the .pfs). The acquisition program has no
    option for it: the .pfs is copied in the state directory with its BlackLevel lines replaced, and that copy is loaded
    instead. Returns (p, error). Not for the emulator nor the demo videos, which load their own .pfs."""
    v = str(p.get("black_level") if p.get("black_level") is not None else "").strip()
    if not v or p.get("demo") or p.get("emulator"):
        return p, None
    try:
        b = float(v)
    except ValueError:
        return p, "black level: not a number (%s)" % v[:20]
    if not (0 <= b <= 65535) or b != b:
        return p, "black level out of range: %s" % v[:20]
    pfs = (p.get("cam_pfs") or "").strip()
    if not pfs or not os.path.isfile(pfs):
        return p, "a black level needs a camera .pfs file: it is written in a copy of it"
    try:
        with open(pfs, errors="replace") as f:
            txt = f.read()
        try:
            if [float(m.group(2)) for m in BLACK_LINE_RE.finditer(txt)].count(b) == len(BLACK_LINE_RE.findall(txt)) > 0:
                return p, None   # every BlackLevel line of the file already has this value: the file is used as it is
        except ValueError:
            pass
        new, n = BLACK_LINE_RE.subn(lambda m: m.group(1) + "%.5f" % b, txt)
        if not n:
            return p, "no BlackLevel line in %s: set it in the camera options or in another .pfs" % os.path.basename(pfs)
        folder = os.path.join(STATE_DIR, "pfs_black")
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, "%s.black%g.pfs" % (os.path.splitext(os.path.basename(pfs))[0], b))
        with open(out + ".tmp", "w") as f:
            f.write(new)
        os.replace(out + ".tmp", out)
    except OSError as e:
        return p, "black level: cannot write the copy of the .pfs (%s)" % e
    return dict(p, cam_pfs=out), None


def list_pfs():
    files = sorted(glob.glob(os.path.join(CFG["acq_dir"], "*.pfs")) + glob.glob(os.path.join(PFS_DIR, "*.pfs")))
    return files


# ------------------------------------------------------------------------------------------------------------------ #
# Live view: latest complete frame of the raw segment being written
# ------------------------------------------------------------------------------------------------------------------ #

_MASKS = {}


def _mask(n, byte):
    k = (n, byte)
    if k not in _MASKS:
        if len(_MASKS) > 8:
            _MASKS.clear()
        _MASKS[k] = int.from_bytes(bytes([byte]) * n, "big")
    return _MASKS[k]


def frame_to_hi_lo(data, w, h, fmt):
    """Return (hi, lo): top 8 bits and next 4 bits of every pixel (lo may be None). Pure Python, big-int tricks."""
    n = w * h
    if fmt == "Mono8":
        return data[:n], None
    if fmt == "Mono12p":  # PFNC: p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4
        b0, b1, b2 = data[0:3 * n // 2:3], data[1:3 * n // 2:3], data[2:3 * n // 2:3]
        m = len(b0)
        F = _mask(m, 0x0F)
        x0, x1 = int.from_bytes(b0, "big"), int.from_bytes(b1, "big")
        p0h = (((x0 >> 4) & F) | ((x1 & F) << 4)).to_bytes(m, "big")
        p0l = (x0 & F).to_bytes(m, "big")
        p1l = ((x1 >> 4) & F).to_bytes(m, "big")
        hi, lo = bytearray(n), bytearray(n)
        hi[0::2], hi[1::2] = p0h, b2
        lo[0::2], lo[1::2] = p0l, p1l
        return bytes(hi), bytes(lo)
    if fmt in ("Mono12", "Mono16"):  # little endian 16-bit container
        l8, h8 = data[0:2 * n:2], data[1:2 * n:2]
        if fmt == "Mono16":
            m = len(l8)
            return h8, ((int.from_bytes(l8, "big") >> 4) & _mask(m, 0x0F)).to_bytes(m, "big")
        m = len(l8)
        F = _mask(m, 0x0F)
        x, y = int.from_bytes(l8, "big"), int.from_bytes(h8, "big")
        return (((x >> 4) & F) | ((y & F) << 4)).to_bytes(m, "big"), (x & F).to_bytes(m, "big")
    raise ValueError("pixel format %s not supported by the live view" % fmt)


def to_display(hi, lo, gain_pow, black, white, auto, stretch):
    """8-bit display image: digital gain 2^k (k=0..4, uses the low bits), then black/white levels."""
    n = len(hi)
    g = 1 << gain_pow
    if gain_pow:
        lut = bytes(min(255, v * g) if v * g + g - 1 <= 255 else 255 for v in range(256))
        img = hi.translate(lut)
        if lo is not None:
            low = (int.from_bytes(lo, "big") >> (4 - gain_pow)) & _mask(n, 0x0F >> (4 - gain_pow))
            img = (int.from_bytes(img, "big") | low).to_bytes(n, "big")
    else:
        img = hi
    sample = sorted(img[::max(1, n // 20000)])
    p = lambda q: sample[min(len(sample) - 1, int(q * len(sample)))]
    stats = {"p01": p(0.01), "p50": p(0.5), "p99": p(0.99), "p999": p(0.999), "max": sample[-1],
             "saturated_pct": round(100.0 * sample.count(255) / len(sample), 3)}
    if auto:
        black, white = p(0.005), max(p(0.998), p(0.005) + 8)
    black, white = max(0, min(254, int(black))), max(1, min(255, int(white)))
    if white <= black:
        white = black + 1
    lut = []
    for v in range(256):
        x = min(1.0, max(0.0, (v - black) / (white - black)))
        if stretch == "sqrt":
            x = x ** 0.5
        elif stretch == "log":
            x = math.log10(1 + 99 * x) / 2
        lut.append(int(round(255 * x)))
    stats.update(black=black, white=white)
    return img.translate(bytes(lut)), stats


def png_gray8(w, h, data):
    raw = b"".join(b"\x00" + data[y * w:(y + 1) * w] for y in range(h))

    def chunk(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


def downscale(img, w, h, f):
    if f <= 1:
        return img, w, h
    rows = [img[y * w:(y + 1) * w:f] for y in range(0, h, f)]
    nw = len(rows[0])
    return b"".join(rows), nw, len(rows)


def latest_frame(folder):
    """Read the latest complete frame of the newest seg_*.bin / .binz in folder. Returns (data, meta) or raises."""
    sess = session_info(folder)
    if not sess:
        raise ValueError("no session_*.json in %s yet" % folder)
    w, h = int(sess["width"]), int(sess["height"])
    fb = int(sess["frame_bytes"])
    fmt = sess.get("pixel_format", "Mono8")
    segs = segz.list_segments(folder)
    for seg in reversed(segs[-3:]):
        if segz.is_compressed(seg):   # the newest record that is entirely written and whose CRC is right
            try:
                k, data = segz.latest_frame(seg)
            except (OSError, ValueError):
                continue
            return data, {"w": w, "h": h, "fmt": fmt, "segment": os.path.basename(seg), "frame_in_segment": k,
                          "mtime": iso(os.path.getmtime(seg))}
        try:
            size = os.path.getsize(seg)
        except OSError:
            continue
        k = size // fb
        if k == 0:
            continue
        with open(seg, "rb") as f:
            f.seek((k - 1) * fb)
            data = f.read(fb)
        if len(data) == fb:
            return data, {"w": w, "h": h, "fmt": fmt, "segment": os.path.basename(seg), "frame_in_segment": k - 1,
                          "mtime": iso(os.path.getmtime(seg))}
    raise ValueError("no complete frame yet in %s" % folder)


def live_source(night, procs):
    """(folder, source, label) of the frames being acquired (preview first, then the night), None when nothing runs."""
    if procs["preview"]:
        source, label = preview_kind(procs["preview"][0])
        return preview_folder(procs), "preview-" + source, label
    if night["running"] and night.get("out"):
        return night["out"], "demo-night" if night.get("demo") else "night", night_source_label(night)
    return None


def frame_zero_pct(data, w, h, fmt):
    """zero_pct of a raw frame. Mono16 is counted on its 16 bits: (hi, lo) keep the top 12 only, where a pixel of 1 to
    15 would read as 0."""
    if fmt == "Mono16":
        n = w * h
        lo8, hi8 = int.from_bytes(data[0:2 * n:2], "big"), int.from_bytes(data[1:2 * n:2], "big")
        return 100.0 * (lo8 | hi8).to_bytes(n, "big").count(0) / n
    return zero_pct(*frame_to_hi_lo(data, w, h, fmt))


def zero_pct(hi, lo):
    """Share (%) of the pixels that are exactly 0. A sensor whose black level sits above zero has none: a sky at 0
    means the camera clips the dark half of the noise (BlackLevel too low), which loses the sky background."""
    n = len(hi)
    if lo is not None:
        hi = (int.from_bytes(hi, "big") | int.from_bytes(lo, "big")).to_bytes(n, "big")
    return 100.0 * hi.count(0) / n


BLACK_CLIP_PCT = 1.0   # above this share of pixels at 0 the black level is reported as clipped
BLACK_PERIOD_S = 20    # one frame is measured at most this often
BLACK = {"lock": threading.Lock(), "t": 0.0, "folder": None, "v": None}


def black_clip(night, procs):
    """Pixels at 0 in the latest frame of the running acquisition (night or preview), None when nothing runs or no
    frame is written yet. 'real' is False for the emulator and the demo videos: their black says nothing of a camera."""
    src = live_source(night, procs)
    if not src:
        return None
    folder, source, _ = src
    with BLACK["lock"]:
        if folder == BLACK["folder"] and time.time() - BLACK["t"] < BLACK_PERIOD_S:
            return BLACK["v"]
        try:
            data, meta = latest_frame(folder)
            z = frame_zero_pct(data, meta["w"], meta["h"], meta["fmt"])
            v = {"zero_pct": round(z, 2), "clipped": z >= BLACK_CLIP_PCT, "limit_pct": BLACK_CLIP_PCT, "source": source,
                 "real": source == "preview-camera" or (source == "night" and not night.get("emulator")),
                 "segment": meta["segment"], "frame_in_segment": meta["frame_in_segment"], "time": meta["mtime"]}
        except (OSError, ValueError, KeyError):
            v = None
        BLACK.update(t=time.time() if v else 0.0, folder=folder, v=v)   # no frame yet: asked again at the next status
        return v


def black_measure():
    """Where the dark pixels of the frames being acquired sit, in 12-bit grey levels of the sensor: what the page needs
    to calibrate the black level of the camera (Start). Read-only, one pixel in 17 of the latest frame."""
    night, procs, _ = current_night()
    src = live_source(night, procs)
    if not src:
        return 409, {"error": "no acquisition running"}
    folder, source, _ = src
    try:
        data, meta = latest_frame(folder)
    except (OSError, ValueError, KeyError) as e:
        return 409, {"error": "no frame yet: %s" % e}
    w, h, fmt = meta["w"], meta["h"], meta["fmt"]
    hi, lo = frame_to_hi_lo(data, w, h, fmt)
    v = sorted((a << 4) | b for a, b in zip(hi[::17], lo[::17])) if lo is not None else sorted(a << 4 for a in hi[::17])
    n = len(v)
    return 200, {"source": source, "real": source == "preview-camera" or (source == "night" and not night.get("emulator")),
                 "folder": folder, "segment": meta["segment"], "frame": meta["frame_in_segment"], "pixel_format": fmt,
                 "zero_pct": round(frame_zero_pct(data, w, h, fmt), 4), "low": v[n // 2000], "median": v[n // 2],
                 "high": v[n - 1 - n // 2000], "step": 16 if lo is None else 1, "samples": n}


def compress_estimate():
    """What the lossless codecs of segz.py do on the frames being acquired (preview or night): ratio and speeds, measured
    on the latest complete frame and its neighbours. Read-only. The speeds are those of this Python on one core, lower
    than a native writer's: they bound from below what the machine can do."""
    night, procs, _ = current_night()
    src = live_source(night, procs)
    if not src:
        return 409, {"error": "no acquisition running: start a camera preview, the estimate is measured on its frames"}
    folder, source, label = src
    sess = session_info(folder)
    try:
        fb, fmt = int(sess["frame_bytes"]), sess.get("pixel_format", "Mono8")
        fps = float(str(sess.get("resulting_frame_rate") or sess.get("frame_rate") or 25).split()[0])
    except (KeyError, ValueError):
        return 409, {"error": "no session file yet in %s" % folder}
    frames = []
    for seg in reversed(segz.list_segments(folder)[-3:]):
        try:
            if segz.is_compressed(seg):
                k = segz.frame_count(seg)
                frames = [segz.read_frame(seg, i) for i in range(max(0, k - 4), k)]
            else:
                k = os.path.getsize(seg) // fb
                with open(seg, "rb") as f:
                    f.seek(max(0, k - 4) * fb)
                    frames = [f.read(fb) for _ in range(min(4, k))]
        except (OSError, ValueError):
            frames = []
        frames = [d for d in frames if len(d) == fb]
        if frames:
            break
    if not frames:
        return 409, {"error": "no complete frame yet in %s" % folder}
    raw = len(frames) * fb
    out = {}
    for codec, cid in (("zstd", segz.CODEC_ZSTD), ("lz4", segz.CODEC_LZ4)):
        can, _, lib = segz.codec_available(cid)
        if not can:
            out[codec] = {"available": False, "why": "not installed on this machine" + (" (python3-lz4)" if codec == "lz4" else "")}
            continue
        tr = segz.default_transform(cid, fmt, fb)
        try:
            t = time.perf_counter()
            packed = [segz.compress(cid, segz.forward(tr, d)) for d in frames]
            tc = time.perf_counter() - t
            t = time.perf_counter()
            back = [segz.inverse(tr, segz.decompress(cid, z, fb)) for z in packed]
            td = time.perf_counter() - t
        except segz.SegzError as e:
            out[codec] = {"available": False, "why": str(e)}
            continue
        size = sum(map(len, packed))
        out[codec] = {"available": True, "library": lib, "ratio": round(raw / size, 2), "exact": back == frames,
                      "comp_mbps": round(raw / 1e6 / tc), "dec_mbps": round(raw / 1e6 / td)}
    z = frame_zero_pct(frames[-1], int(sess["width"]), int(sess["height"]), fmt)
    return 200, {"source": source, "source_label": label, "real": source == "preview-camera" or (source == "night" and not night.get("emulator")),
                 "pixel_format": fmt, "frame_bytes": fb, "fps": fps, "frames": len(frames), "need_mbps": round(fb * fps / 1e6, 1),
                 "zero_pct": round(z, 2), "codecs": out}


def recent_ratio(folder, fb):
    """Compression ratio of the two newest compressed segments of a night being written (frames x frame size over the
    bytes on the disk), None when it cannot be told yet."""
    raw = size = 0
    for p in [s for s in segz.list_segments(folder) if segz.is_compressed(s)][-2:]:
        try:
            n = segz.frame_count(p)
            if n:
                raw += n * fb
                size += os.path.getsize(p)
        except (OSError, ValueError):
            pass
    return raw / size if raw and size else None


def live_frame(q):
    night, procs, _ = current_night()
    src = live_source(night, procs)
    if not src:
        raise ValueError("no acquisition running: start a night or a preview")
    folder, source, label = src
    data, meta = latest_frame(folder)
    hi, lo = frame_to_hi_lo(data, meta["w"], meta["h"], meta["fmt"])
    meta["zero_pct"] = round(frame_zero_pct(data, meta["w"], meta["h"], meta["fmt"]) if meta["fmt"] == "Mono16" else zero_pct(hi, lo), 2)
    gain = max(0, min(4, int(q.get("gain", ["0"])[0])))
    auto = q.get("auto", ["1"])[0] == "1"
    img, stats = to_display(hi, lo, gain, float(q.get("black", ["0"])[0]), float(q.get("white", ["255"])[0]), auto,
                            q.get("stretch", ["linear"])[0])
    f = max(1, min(8, int(q.get("scale", ["2"])[0])))
    img, w, h = downscale(img, meta["w"], meta["h"], f)
    meta.update(stats, source=source, source_label=label, scale=f)
    return png_gray8(w, h, img), meta


# ------------------------------------------------------------------------------------------------------------------ #
# Preview acquisition (camera view when no night is running): RAM only, short segments pruned continuously
# ------------------------------------------------------------------------------------------------------------------ #

PREVIEW = {"lock": threading.Lock(), "thread": None}


def preview_folder(procs):
    for pr in procs["preview"]:
        d = arg_value(pr["argv"], "--out-dir")
        if d:
            return d
    return None


def preview_kind(pr):
    """What a preview shows: the demo videos, the emulator test pattern or the real camera."""
    if DEMO and arg_value(pr["argv"], "--config") == DEMO["prep"].pfs:
        return "demo", "preview: demo videos (camera emulator, camera not used)"
    if "PYLON_CAMEMU" in pr.get("env", {}):
        return "emulator", "preview: camera emulator test pattern (camera not used)"
    return "camera", "preview: REAL CAMERA"


def night_source_label(night):
    if night.get("demo"):
        return "demo night: recorded videos (camera emulator), read from the raw files"
    if night.get("emulator"):
        return "night: camera emulator, read from the raw files"
    return "night: real camera, latest frame written on the disk (camera not disturbed)"


def preview_state(procs):
    if not procs["preview"]:
        return {"running": False}
    pr = procs["preview"][0]
    dur = arg_value(pr["argv"], "--duration-min")
    end = pr["start"] + float(dur) * 60 if dur and pr["start"] else None
    kind, label = preview_kind(pr)
    return {"running": True, "pid": pr["pid"], "folder": preview_folder(procs), "end": iso(end),
            "remaining_s": end - time.time() if end else None, "kind": kind, "label": label}


def _prune_preview(proc, folder):
    """Keep only the 2 newest segments while the preview runs, delete the preview folder at the end."""
    while proc.poll() is None:
        segs = segz.list_segments(folder)   # compressed or not
        for s in segs[:-2]:
            for p in (os.path.splitext(s)[0] + ".bin", os.path.splitext(s)[0] + segz.EXT, segz.csv_path(s)):
                try:
                    os.remove(p)
                except OSError:
                    pass
        time.sleep(1)
    # only our own RAM folder under preview_root
    if os.path.realpath(folder).startswith(os.path.realpath(CFG["preview_root"]) + os.sep):
        shutil.rmtree(folder, ignore_errors=True)


def start_preview(p):
    p = emulator_params(p)
    p, err = with_black_level(p)
    if err:
        return 400, {"error": err}
    night, procs, _ = current_night()
    if night["running"]:
        return 409, {"error": "a night is running: the live view reads its raw segments, no preview needed"}
    if procs["preview"] or procs["configure"]:
        return 409, {"error": "camera busy (preview or configuration running)"}
    if p.get("demo"):  # the demo videos through the camera emulator (RAM only, nothing on the disk)
        if not DEMO["prep"].ready():
            return 409, {"error": "the demo night is not prepared: Start tab -> tick Demo night -> Prepare demo night"}
        p = dict(p, cam_pfs=DEMO["prep"].pfs, cam_opts="--fps 25", emulator=True)
    if procs["viewer"] and not p.get("emulator"):
        return 409, {"error": "Pylon Viewer is running: close it first"}
    if not p.get("emulator") and not check_camera_usb()["ok"]:
        return 409, {"error": NO_CAMERA}
    opts = p.get("cam_opts") or DEFAULT_CAM_OPTS
    if not SAFE_OPTS_RE.match(opts):
        return 400, {"error": "forbidden character in camera options"}
    minutes = max(0.5, min(30.0, float(p.get("minutes", 10))))
    folder = os.path.join(CFG["preview_root"], utc_now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(folder, exist_ok=True)
    free, _ = disk_free_gb(folder)
    cmd = [os.path.join(CFG["acq_dir"], "basler_meteor_night")]
    pfs = (p.get("cam_pfs") or "").strip()
    if pfs:
        cmd += ["--config", pfs]
    if "--pixel-format" not in opts:  # run_night.sh no longer puts it in CAM_OPTS
        opts += " --pixel-format " + ("Mono8" if p.get("emulator") else (p.get("pixel_format") or "Mono12p"))
    cmd += emulator_args(shlex.split(opts), p.get("emulator")) + ["--out-dir", folder, "--segment-s", "2", "--duration-min", str(minutes),
                                "--ram-mb", "512", "--status-s", "5",
                                "--min-free-gb", "%.1f" % max(0.5, (free or 2) - 1.5)]
    comp = str(p.get("compress") or "none").strip()   # the preview can write compressed segments too: a way to try it
    if comp in ("zstd", "lz4"):
        if comp not in acq_codecs():
            return 400, {"error": "the acquisition program of this machine cannot write %s segments" % comp}
        cmd += ["--compress", comp]
    elif comp != "none":
        return 400, {"error": "compression must be none, zstd or lz4"}
    env = dict(os.environ)
    if p.get("emulator"):
        env["PYLON_CAMEMU"] = "1"
    log = open(os.path.join(folder, "acquisition.log"), "ab")
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True,
                            cwd=CFG["acq_dir"])
    t = threading.Thread(target=_prune_preview, args=(proc, folder), daemon=True)
    t.start()
    PREVIEW["thread"] = t
    return 200, {"ok": True, "pid": proc.pid, "folder": folder, "cmd": " ".join(shlex.quote(c) for c in cmd)}


def stop_preview(wait=False):
    procs = scan_procs()
    pids = [pr["pid"] for pr in procs["preview"]]
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if wait:
        for _ in range(100):
            if not scan_procs()["preview"]:
                break
            time.sleep(0.1)
    return 200, {"ok": True, "signalled": pids}


# ------------------------------------------------------------------------------------------------------------------ #
# HTTP
# ------------------------------------------------------------------------------------------------------------------ #

def default_day():
    """Day of the evening (UTC) of the night to propose: until the end of a night (05:45 UTC) it is the night that
    started the day before, after that the coming one."""
    now = utc_now()
    return now - dt.timedelta(days=1) if (now.hour, now.minute) < (5, 45) else now


def default_night():
    return default_day().strftime("%d")


# ------------------------------------------------------------------------------------------------------------------ #
# FMDT detection presets (one per camera); only these 4 settings are editable from the dashboard
# ------------------------------------------------------------------------------------------------------------------ #

FMDT_PARAMS = [  # key, run_night.sh variable, FMDT option, (min, max), integer?
    ("hyst_lo", "FMDT_HYST_LO", "--ccl-hyst-lo", (0, 255), True),
    ("hyst_hi", "FMDT_HYST_HI", "--ccl-hyst-hi", (0, 255), True),
    ("knn_d", "FMDT_KNN_D", "--knn-d", (1, 1000), False),
    ("trk_ddev", "FMDT_TRK_DDEV", "--trk-ddev", (0.1, 100), False),
]
PRESETS_FILE = os.path.join(STATE_DIR, "fmdt_presets.json")
MISSION_PRESET, DEMO_PRESET = "acA1920-40um", "acA2040-55um"
PRESET_DEFS = {
    # mission camera: follows run_night.sh until values are saved from the dashboard
    MISSION_PRESET: {"label": "acA1920-40um · mission · 1920×1200", "follow": True},
    # demo videos: the settings calibrated on them (2026-12-10: 12/22 finds 8/8 meteors, 30/50 only 4/8)
    DEMO_PRESET: {"label": "acA2040-55um · demo · 2048×1536", "follow": False,
                  "values": {"hyst_lo": "12", "hyst_hi": "22", "knn_d": "40", "trk_ddev": "7"}},
}
PRESETS_LOCK = threading.Lock()


def rn_fmdt_params():
    rnd = run_night_defaults()
    return {k: expand_rn(rnd.get(var, "")) for k, var, _, _, _ in FMDT_PARAMS}


def check_fmdt_params(d):
    """Validate the 4 settings; returns (values as strings, error)."""
    out = {}
    for k, var, opt, (lo, hi), integer in FMDT_PARAMS:
        try:
            v = float(str(d.get(k, "")).strip())
        except ValueError:
            return None, "%s: not a number" % opt
        if not lo <= v <= hi or (integer and v != int(v)):
            return None, "%s must be %s between %g and %g" % (opt, "an integer" if integer else "a number", lo, hi)
        out[k] = "%d" % v if integer else "%g" % v
    if int(out["hyst_lo"]) > int(out["hyst_hi"]):
        return None, "--ccl-hyst-lo must be <= --ccl-hyst-hi"
    return out, None


def load_presets():
    saved = read_json(PRESETS_FILE, {}) or {}
    rn = rn_fmdt_params()
    res = {}
    for pid, d in PRESET_DEFS.items():
        cur = dict(d, **saved.get(pid, {}))
        if cur.get("follow"):
            cur["values"] = rn
        res[pid] = {"id": pid, "label": d["label"], "follow": bool(cur.get("follow")), "values": cur["values"],
                    "saved": cur.get("saved")}
    return res


def preset_values(pid):
    return load_presets().get(pid, {}).get("values") or rn_fmdt_params()


def live_files(env=None):
    """fmdt_live.env (re-read by run_night.sh at each FMDT start) and the acquisition pid file."""
    env = env or {}
    rnd = run_night_defaults()
    live = env.get("FMDT_LIVE") or expand_rn(rnd.get("FMDT_LIVE", "$HOME/.local/state/meteor_dashboard/fmdt_live.env"))
    pidf = env.get("ACQ_PIDFILE") or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid(),
                                                  "meteor_acq.pid")
    return live, pidf


def apply_fmdt_live(p):
    """Change the 4 FMDT settings (+ any other FMDT options, `opts`) of the running night without stopping the acquisition: write fmdt_live.env, then
    SIGUSR1 to basler_meteor_night, which closes the FIFO; FMDT ends cleanly and run_night.sh restarts it with them."""
    night, procs, state = current_night()
    if not night["running"] or not procs["run_night"] or not procs["acq"]:
        return 409, {"error": "no night running"}
    vals, err = check_fmdt_params(p.get("values") or {})
    if err:
        return 400, {"error": err}
    opts = " ".join(str(p.get("opts") or "").split())
    bad = [i for i in check_options({"fmdt_live": opts}) if i["field"] == "fmdt_live" and i["level"] == "error"]
    if bad:
        return 400, {"error": "; ".join(i["msg"] for i in bad)}
    env = procs["run_night"][0]["env"]
    live, pidf = live_files(env)
    try:
        with open(pidf) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return 409, {"error": "no acquisition pid file %s (run_night.sh too old?)" % pidf}
    if pid not in [a["pid"] for a in procs["acq"]]:
        return 409, {"error": "pid %d in %s is not the running basler_meteor_night" % (pid, pidf)}
    os.makedirs(os.path.dirname(live), exist_ok=True)
    tmp = live + ".tmp"
    with open(tmp, "w") as f:
        f.write("# written by the meteor dashboard %s (preset %s), re-read by run_night.sh at each FMDT start\n"
                % (iso(time.time()), p.get("preset") or "-"))
        for k, var, _, _, _ in FMDT_PARAMS:
            f.write("%s=%s\n" % (var, vals[k]))
        f.write("FMDT_LIVE_OPTS=%s\n" % opts)   # any other options (run_night.sh: safe characters only)
    os.replace(tmp, live)
    os.kill(pid, signal.SIGUSR1)
    if state and state.get("tag") == env.get("DASHBOARD_LAUNCH"):
        state.setdefault("fmdt_applied", []).append({"t": iso(time.time()), "values": vals, "opts": opts,
                                                      "preset": p.get("preset")})
        write_json(STATE_FILE, state)
    return 200, {"ok": True, "pid": pid, "file": live, "values": vals, "opts": opts}


def save_preset(p):
    pid = p.get("id")
    if pid not in PRESET_DEFS:
        return 400, {"error": "unknown preset"}
    with PRESETS_LOCK:
        saved = read_json(PRESETS_FILE, {}) or {}
        if p.get("reset"):
            saved.pop(pid, None)  # back to the built-in definition
        else:
            vals, err = check_fmdt_params(p.get("values") or {})
            if err:
                return 400, {"error": err}
            saved[pid] = {"follow": False, "values": vals, "saved": iso(time.time())}
        write_json(PRESETS_FILE, saved)
    return 200, {"ok": True, "presets": load_presets()}


# ------------------------------------------------------------------------------------------------------------------ #
# Demo mode
# ------------------------------------------------------------------------------------------------------------------ #

def demo_fmdt_cmd(params=None):
    """FMDT command for the timeline markers: the 4 detection settings given (default: demo preset), the other
    options as in run_night.sh."""
    rnd = run_night_defaults()
    v = lambda k, d: expand_rn(rnd.get(k, d))
    params = params or preset_values(DEMO_PRESET)
    opts = [o for o in shlex.split(v("FMDT_OPTS", "--mtn-no-reg")) if not o.startswith("--vid-out")]
    cmd = [CFG["fmdt_bin"]]
    for k, _, opt, _, _ in FMDT_PARAMS:
        cmd += [opt, params[k]]
    return cmd + opts + shlex.split(v("FMDT_EXTRA", ""))


def params_from_query(q):
    d = {k: q[k][0] for k, _, _, _, _ in FMDT_PARAMS if k in q}
    if len(d) != len(FMDT_PARAMS):
        return None
    vals, err = check_fmdt_params(d)
    return vals


def demo_info(q=None):
    lib, an, prep = DEMO["lib"], DEMO["analyzer"], DEMO["prep"]
    params = params_from_query(q or {}) or preset_values(DEMO_PRESET)
    cmd = demo_fmdt_cmd(params)
    done, total = an.analyzed(cmd)
    n, size = 0, 0
    roots = [r for r in demo_roots() if os.path.isdir(r)]
    for root, _, files in (w for r in roots for w in os.walk(r)):
        for f in files:
            try:
                size += os.path.getsize(os.path.join(root, f))
                n += 1
            except OSError:
                pass
    return {"folder": lib.folder, "error": lib.error, "fps": demo.FPS, "videos": lib.summary(), "total": lib.total,
            "tracks": an.tracks(cmd), "analysis": an.state, "analyzed": done, "analyzable": total,
            "fmdt_cmd": " ".join(shlex.quote(c) for c in cmd), "frames_ready": prep.ready(), "prep": prep.state,
            "frames_dir": prep.dir, "night_out": ", ".join(roots) or demo_root(), "night_outs": roots,
            "night_data_gb": size / 1e9, "night_files": n,
            "max_min": DEMO_MAX_MIN, "params": params}


def demo_analyze(p):
    if not DEMO["lib"].summary():
        return 404, {"error": DEMO["lib"].error or "no video in %s" % DEMO["lib"].folder}
    params = None
    if p.get("fmdt_params"):
        params, err = check_fmdt_params(p["fmdt_params"])
        if err:
            return 400, {"error": err}
    if not DEMO["analyzer"].start(demo_fmdt_cmd(params), force=bool(p.get("force"))):
        return 409, {"error": "analysis already running"}
    return 200, {"ok": True}


def demo_prepare(p):
    if not DEMO["lib"].summary():
        return 404, {"error": DEMO["lib"].error or "no video in %s" % DEMO["lib"].folder}
    if not shutil.which("ffmpeg"):
        return 500, {"error": "ffmpeg not installed"}
    if not DEMO["prep"].start():
        return 409, {"error": "preparation already running"}
    return 200, {"ok": True}


def demo_cleanup(p):
    """Delete the data written by demo nights (only the dashboard's own demo folders)."""
    night, _, _ = current_night()
    if night["running"] and night.get("demo"):
        return 409, {"error": "a demo night is running: stop it first"}
    removed = []
    for root in demo_roots() + [DEMO["logs_root"]]:
        if os.path.isdir(root) and os.path.basename(root) in (DEMO_DIRNAME, "demo_night_logs"):
            shutil.rmtree(root, ignore_errors=True)
            removed.append(root)
    return 200, {"ok": True, "removed": removed}


# ------------------------------------------------------------------------------------------------------------------ #
# Replay: any night folder (running or recorded, real or demo) or the demo videos
# ------------------------------------------------------------------------------------------------------------------ #

NIGHTS = {}  # folder -> replay.Night
NIGHTS_LOCK = threading.Lock()
DET_CACHE = {}  # folder -> (time, detections)
DET_LOCK = threading.Lock()  # one detections() pass at a time: concurrent requests wait for it, then use its result


def night_allowed(folder):
    rp = os.path.realpath(folder)
    roots = [os.path.realpath(b) for b in night_bases() + demo_roots()]
    if any(rp.startswith(r + os.sep) for r in roots):
        return os.path.isdir(rp)
    cur = current_night()[0].get("out")  # a night started with a custom output folder: viewable too
    return bool(cur) and os.path.realpath(cur) == rp and os.path.isdir(rp)


def get_night(folder):
    if not night_allowed(folder):
        raise ValueError("folder not allowed: %s" % folder)
    with NIGHTS_LOCK:
        if folder not in NIGHTS:
            if len(NIGHTS) > 6:
                NIGHTS.clear()
            NIGHTS[folder] = replay.Night(folder)
        return NIGHTS[folder]


def replay_sources(q):
    night, _, _ = current_night()
    rec = []
    for root, kind in [(b, "night") for b in night_bases()] + [(r, "demo night") for r in demo_roots()]:
        for d in sorted(glob.glob(os.path.join(root, "*"))):
            if os.path.isdir(d):
                sm = replay.night_summary(d)
                if sm:
                    sm.update(labels=gt_count(gt_file(d)) if kind == "night" else 0)
                    sm.update(disk=os.path.basename(disk_of(d) or "") or None)
                    sm.update(kind=kind, name=os.path.basename(d), running=bool(night["running"]) and
                              os.path.realpath(d) == os.path.realpath(night.get("out") or ""))
                    rec.append(sm)
    rec.sort(key=lambda x: x.get("start") or 0, reverse=True)
    return {"running": night.get("out") if night["running"] else None,
            "running_demo": bool(night.get("demo")), "nights": rec,
            "demo_videos": {"folder": DEMO["lib"].folder, "labels": gt_count(GT_DEMO_FILE), "videos": len(DEMO["lib"].summary()), "frames": DEMO["lib"].total}}


def replay_info(q):
    folder = q.get("folder", [""])[0]
    n = get_night(folder)
    n.refresh(max_age=0)
    night, _, _ = current_night()
    live = bool(night["running"]) and os.path.realpath(folder) == os.path.realpath(night.get("out") or "")
    # recomputed as soon as a tracks.txt (end of an FMDT run) or a clip appears
    sig = (tuple(sorted((p, os.path.getsize(p)) for p in glob.glob(os.path.join(folder, "fmdt", "*", "tracks.txt")))),
           # ... or trajectories have been read again from the frame logs (surfaces of the tracks)
           (len(glob.glob(os.path.join(folder, "meteors", "*.mp4"))), replay.UPGRADE["done"]),
           int(time.time() / 5) if live else 0)  # running night: tracks finish in the per-frame logs at any time
    c = DET_CACHE.get(folder)
    if not c or c[0] != sig:
        with DET_LOCK:
            c = DET_CACHE.get(folder)
            if not c or c[0][:2] != sig[:2] or c[0][2] < sig[2]:   # not already done by a request we waited for
                c = (sig, replay.detections(n, int(expand_rn(run_night_defaults().get("FMDT_EXT_MARGIN", "15")) or 15)))
                DET_CACHE[folder] = c
    det = c[1] if q.get("all", ["0"])[0] == "1" else [t for t in c[1] if t["type"] == "meteor"]
    exp, exp_note = [], None
    if is_demo_folder(folder):
        cmd = demo_fmdt_cmd(preset_values(DEMO_PRESET))
        dm = [t for t in DEMO["analyzer"].tracks(cmd) if t["type"] == "meteor"]
        if not dm:
            exp_note = "no expected meteors: analyze the demo videos with the demo preset first"
        else:
            try:
                exp = replay.expected_demo(n, DEMO["fp"], dm, DEMO["lib"].total)
            except Exception as e:  # never break the replay for the blue markers
                exp_note = "expected meteors unavailable: %s: %s" % (type(e).__name__, e)
    seg0 = n.segs[0] if n.segs else None
    return {"kind": "night", "folder": folder, "name": os.path.basename(folder), "total": n.total,
            "fps": seg0.fps if seg0 else 25.0, "w": seg0.w if seg0 else 0, "h": seg0.h if seg0 else 0,
            "fmt": seg0.fmt if seg0 else None, "bands": n.bands(), "live": live, "detected": det, "expected": exp,
            "expected_note": exp_note, "demo": bool(exp) or is_demo_folder(folder)}


def display_png(hi, lo, meta, q):
    gain = max(0, min(4, int(q.get("gain", ["0"])[0])))
    img, stats = to_display(hi, lo, gain, float(q.get("black", ["0"])[0]), float(q.get("white", ["255"])[0]),
                            q.get("auto", ["1"])[0] == "1", q.get("stretch", ["linear"])[0])
    f = max(1, min(8, int(q.get("scale", ["2"])[0])))
    img, w, h = downscale(img, meta["w"], meta["h"], f)
    meta.update(stats, scale=f)
    return png_gray8(w, h, img), meta


def replay_frame(q):
    n = get_night(q.get("folder", [""])[0])
    g = int(q.get("g", ["0"])[0])
    if g < 0:  # newest frame (live follow)
        n.refresh(max_age=0.3)
        g = n.total - 1
    data, meta = n.frame(g)
    meta["total"] = n.total
    hi, lo = frame_to_hi_lo(data, meta["w"], meta["h"], meta["fmt"])
    return display_png(hi, lo, meta, q)


def demo_frame(q):
    g = int(q.get("g", ["0"])[0])
    data, meta = DEMO["lib"].frame(g)
    gain = max(0, min(4, int(q.get("gain", ["0"])[0])))
    img, stats = to_display(data, None, gain, float(q.get("black", ["0"])[0]), float(q.get("white", ["255"])[0]),
                            q.get("auto", ["1"])[0] == "1", q.get("stretch", ["linear"])[0])
    f = max(1, min(8, int(q.get("scale", ["2"])[0])))
    img, w, h = downscale(img, meta["w"], meta["h"], f)
    meta.update(stats, scale=f)
    return png_gray8(w, h, img), meta


# ------------------------------------------------------------------------------------------------------------------ #
# Ground truth: objects labelled by hand on the replay timeline
# ------------------------------------------------------------------------------------------------------------------ #

GT_DIR = os.path.join(STATE_DIR, "ground_truth")
GT_DEMO_FILE = os.path.join(GT_DIR, "demo_videos.json")
GT_PASSES = {}  # demo night folder -> (signature, emulator loop positions)


def gt_count(path):
    j = read_json(path, {})
    return len(j.get("entries", [])) if isinstance(j, dict) else 0


def gt_file(folder):
    """Ground truth file used for a night folder (a demo night uses the ground truth of the demo videos)."""
    return GT_DEMO_FILE if is_demo_folder(folder) else os.path.join(folder, "ground_truth.json")


class GtContext:
    """Ground truth of one replay source, seen in the frames of its timeline (global frame g).
    kind 'night': a real night, its own file. 'videos': the demo videos. 'demo night': the ground truth of the demo
    videos, shown at every pass of the emulator loop."""

    def __init__(self, a):
        get = lambda k: (a.get(k)[0] if isinstance(a.get(k), list) else a.get(k)) or ""
        self.folder = get("folder")
        if get("src") == "demo":
            self.kind, self.night = "videos", None
        else:
            self.night = get_night(self.folder)
            self.night.refresh(max_age=0)
            self.kind = "demo night" if is_demo_folder(self.folder) else "night"
        if self.kind == "night":
            name = os.path.basename(os.path.normpath(self.folder))
            self.store = groundtruth.store(os.path.join(self.folder, "ground_truth.json"),
                                           os.path.join(GT_DIR, "night_%s.json" % name),
                                           {"scope": "night", "night": name, "folder": self.folder})
            self.total = self.night.total
        else:
            self.store = groundtruth.store(GT_DEMO_FILE, None, {"scope": "videos", "folder": DEMO["lib"].folder})
            self.lib = DEMO["lib"]
            self.lib.refresh()
            self.total = self.lib.total if self.kind == "videos" else self.night.total
        if self.kind == "demo night":
            sig = (self.night.total, len(self.night.launches()))
            c = GT_PASSES.get(self.folder)
            if not c or c[0] != sig:
                c = GT_PASSES[self.folder] = (sig, replay.demo_passes(self.night, DEMO["fp"]))
            self.passes = c[1]

    def size(self):
        if self.kind == "videos":
            v = self.lib.videos[0] if self.lib.videos else None
            return (v["w"], v["h"]) if v else (0, 0)
        s = self.night.segs[0] if self.night.segs else None
        return (s.w, s.h) if s else (0, 0)

    # --- stored entry -> markers of the timeline ------------------------------------------------------------------ #
    def _night_g(self, seg, k, utc):
        for i, s in enumerate(self.night.segs):
            if segz.stem(s.path) == segz.stem(seg or "") and 0 <= k < s.n:   # the label survives .bin -> .binz
                return self.night.starts[i] + k
        # Segment gone or renamed: from the time, but only when a segment of the folder holds that time. A label whose
        # frames are not here (night being copied or compressed, segments removed) has no place on the timeline: it
        # must not land on the nearest frame.
        if not utc:
            return None
        for s in self.night.segs:
            if s.utc0 - 0.5 <= utc <= s.utc0 + s.n / (s.fps or 25.0) + 0.5:
                return self.night.g_from_utc(utc)
        return None

    def markers(self):
        """Labels as timeline markers. The number shown to the user (G1, G2, ...) follows the time: it is the rank of
        the label by its first frame (position in the demo videos for the shared demo labels, so that an object keeps
        its number from one demo night to the next); the order of creation separates objects that start together.
        The stored id never changes: it is what the history, the undo and the links rely on."""
        out, when = [], {}
        self.absent = 0   # labels whose frames are not in the folder: kept in the file, not shown
        for e in self.store.load():
            base = {k: e.get(k) for k in ("id", "num", "class", "note", "origin", "fmdt", "links", "unlinks", "xbeg", "ybeg", "xend", "yend",
                                           "modified_utc", "author", "created_by")}
            if self.kind == "night":
                gb = self._night_g(e.get("seg_beg"), e.get("k_beg", -1), e.get("utc_beg"))
                ge = self._night_g(e.get("seg_end"), e.get("k_end", -1), e.get("utc_end"))
                if gb is None:
                    self.absent += 1
                    continue
                when[e["id"]] = (gb, e.get("num") or 0)
                out.append(dict(base, gbeg=gb, gend=max(gb, ge if ge is not None else gb), utc=e.get("utc_beg")))
                continue
            v = next((v for v in self.lib.videos if v["name"] == e.get("video")), None)
            if not v:
                continue  # label of a video that is not in the demo folder any more: kept in the file
            d, dur = v["start"] + e["fbeg"], max(0, e["fend"] - e["fbeg"])
            utc = v["utc"] + e["fbeg"] / demo.FPS if v["utc"] else None
            when[e["id"]] = (d, e.get("num") or 0)
            if self.kind == "videos":
                out.append(dict(base, gbeg=d, gend=d + dur, video=v["name"], utc=utc))
            else:
                for g in replay.demo_frame_to_g(self.night, self.passes, d, self.lib.total):
                    out.append(dict(base, gbeg=g, gend=min(self.total - 1, g + dur), video=v["name"]))
        rank = {i: n + 1 for n, i in enumerate(sorted(when, key=when.get))}
        for m in out:
            m["num"] = rank[m["id"]]
        return sorted(out, key=lambda m: m["gbeg"])

    # --- frames of the timeline -> what is stored ----------------------------------------------------------------- #
    def native(self, gbeg, gend):
        if self.kind == "night":
            out = {}
            for tag, g in (("beg", gbeg), ("end", gend)):
                _, s, k = self.night.locate(g)
                utc = self.night.frame_utc(s, k)
                out.update({"seg_" + tag: os.path.basename(s.path), "k_" + tag: k, "utc_" + tag: round(utc, 6),
                            "time_" + tag: dt.datetime.fromtimestamp(utc, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                            "frame_" + tag: g})
            return out
        d = gbeg
        if self.kind == "demo night":
            d = replay.demo_frame_of(self.night, self.passes, gbeg, self.lib.total)
            if d is None:
                raise ValueError("this frame does not come from the demo videos")
        v, k = self.lib.locate(d)
        return {"video": v["name"], "fbeg": k, "fend": min(v["frames"] - 1, k + (gend - gbeg))}


def gt_list(a):
    c = GtContext(a)
    w, h = c.size()
    entries = c.markers()
    return {"kind": c.kind, "entries": entries, "absent": getattr(c, "absent", 0), "file": c.store.path, "backup": c.store.backup,
            "history": c.store.history, "classes": groundtruth.CLASSES, "can_undo": c.store.can_undo(),
            "can_redo": c.store.can_redo(),
            "shared": c.kind != "night", "w": w, "h": h}


GT_LINK_RE = re.compile(r"^[nv]:[A-Za-z0-9_.:\- ]{1,200}$")


def gt_save(p):
    c = GtContext(p)
    e = p.get("entry") or {}
    if e.get("class") not in groundtruth.CLASSES:
        return 400, {"error": "class must be one of: %s" % ", ".join(groundtruth.CLASSES)}
    try:
        gb, ge = int(e["gbeg"]), int(e["gend"])
    except (KeyError, TypeError, ValueError):
        return 400, {"error": "gbeg and gend (frames of the timeline) are required"}
    if not 0 <= gb <= ge < c.total:
        return 400, {"error": "frames out of the timeline: %d-%d (0-%d)" % (gb, ge, c.total - 1)}
    w, h = c.size()
    rec = {"class": e["class"], "note": str(e.get("note") or "")[:500]}
    for k, lim in (("xbeg", w), ("ybeg", h), ("xend", w), ("yend", h)):
        v = e.get(k)
        if v is not None:
            try:
                v = round(max(0.0, min(float(lim), float(v))), 1)
            except (TypeError, ValueError):
                return 400, {"error": "bad %s" % k}
        rec[k] = v
    try:
        rec.update(c.native(gb, ge))
    except ValueError as ex:
        return 400, {"error": str(ex)}
    for k in ("links", "unlinks"):  # FMDT tracks tied to (or kept away from) this object by hand: "n:launch:run:tid", "v:video:tid"
        v = e.get(k)
        if v is None:
            continue
        if not (isinstance(v, list) and len(v) <= 500 and all(isinstance(x, str) and GT_LINK_RE.match(x) for x in v)):
            return 400, {"error": "bad %s" % k}
        rec[k] = sorted(set(v))
    old = c.store.get(e["id"]) if e.get("id") else None
    if e.get("id") and not old:
        return 404, {"error": "this ground truth entry does not exist any more"}
    if old:  # where it comes from never changes
        rec.update(id=old["id"], origin=old.get("origin"), fmdt=old.get("fmdt"))
        for k in ("links", "unlinks"):
            rec.setdefault(k, old.get(k) or [])
    else:
        o = e.get("origin") if isinstance(e.get("origin"), dict) else {}
        rec["origin"] = {k: o[k] for k in ("kind", "launch", "run", "tid", "night") if o.get(k) is not None} or {"kind": "manual"}
        f = e.get("fmdt") if isinstance(e.get("fmdt"), dict) else None
        if f:  # what FMDT said, kept as it was when the label was made
            rec["fmdt"] = {k: f.get(k) for k in ("type", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend")}
    saved = c.store.put(rec, p.get("author"))   # author: set by the HTTP handler (the operator's name), never taken as sent
    return 200, {"ok": True, "id": saved["id"], "seq": c.store.last_seq, "gt": gt_list(p)}


def gt_delete(p):
    c = GtContext(p)
    try:
        c.store.delete(str(p.get("id") or ""), p.get("author"))
    except KeyError as ex:
        return 404, {"error": str(ex.args[0])}
    return 200, {"ok": True, "seq": c.store.last_seq, "gt": gt_list(p)}


def _gt_step(p, redo):
    """Undo / redo one change. seq (optional): the change the page means, refused if it is not the next one."""
    c = GtContext(p)
    seq = p.get("seq")
    try:
        r = (c.store.redo if redo else c.store.undo)(int(seq) if seq is not None else None, p.get("author"))
    except (TypeError, ValueError):
        return 400, {"error": "bad seq"}
    except KeyError as ex:
        return 400, {"error": str(ex.args[0])}
    e = (r.get("after") if redo else r.get("before")) or {}   # the entry as it is now (none: it is gone)
    return 200, {"ok": True, "redone" if redo else "undone": r.get("action"), "seq": r.get("seq"), "id": e.get("id"),
                 "gt": gt_list(p)}


def gt_undo(p):
    return _gt_step(p, False)


def gt_redo(p):
    return _gt_step(p, True)


def gt_export(q):
    """Ground truth as an fmdt-check / fmdt-visu --gt-path file. A night: frames of the night timeline (0 = first
    stored frame). The demo videos: one video (frames of that video)."""
    c = GtContext(q)
    video = q.get("video", [""])[0]
    if c.kind == "videos":
        if not video:
            raise ValueError("video=<file name> is required for the demo videos")
        objs = [dict(e, fbeg=e["fbeg"], fend=e["fend"]) for e in c.store.load() if e.get("video") == video]
        name = os.path.splitext(video)[0] + "_gt.txt"
    else:
        objs = [dict(m, fbeg=m["gbeg"], fend=m["gend"]) for m in c.markers()]
        name = "%s_gt.txt" % os.path.basename(os.path.normpath(c.folder))
    return groundtruth.fmdt_lines(objs), name


# ------------------------------------------------------------------------------------------------------------------ #
# Logs
# ------------------------------------------------------------------------------------------------------------------ #

def terminal_lines(lines):
    """As a terminal shows them: a carriage return (\\r) brings the cursor back, the following text overwrites the line
    (FMDT prints its progress on stderr as one line rewritten with \\r at every frame)."""
    out = []
    for line in lines:
        if "\r" in line:
            segs = [x for x in line.split("\r") if x]
            line = segs[-1] if segs else ""
        out.append(line)
    return out


def fmdt_runs(out):
    """FMDT run folders of a night, oldest first: [(name, path)]."""
    runs = []
    for d in glob.glob(os.path.join(out, "fmdt", "*_run_*")):
        m = re.match(r"(\d{8}_\d{6})_run_(\d+)$", os.path.basename(d))
        if m:
            runs.append((m.group(1), int(m.group(2)), d))
    return [(os.path.basename(d), d) for _, _, d in sorted(runs)]


def log_view(which, n, run=""):
    night, procs, _ = current_night()
    res = {"path": None, "lines": [], "runs": []}
    out = night.get("out")
    if which == "acq" and out:
        res["path"] = os.path.join(out, "acquisition.log")
    elif which == "console":
        res["path"] = night.get("console_log")
    elif which == "preview" and procs["preview"]:
        res["path"] = os.path.join(preview_folder(procs), "acquisition.log")
    elif which.startswith("fmdt") and out:
        runs = fmdt_runs(out)
        res["runs"] = [r[0] for r in runs]
        d = dict(runs).get(run) or (runs[-1][1] if runs else None)
        if not d:
            return res
        res["run"] = os.path.basename(d)
        err, std = os.path.join(d, "stderr.log"), os.path.join(d, "tracks.txt")
        remember_fmdt_cmd(procs)
        res["running"] = any(d in " ".join(pr.get("argv") or []) for pr in procs["fmdt"])
        if which == "fmdt_err":
            res["path"], lines = err, TermFile.read(err)
        elif which == "fmdt_out":
            res["path"], lines = std, terminal_lines(tail_lines(std, 100000, 8 * 1024 * 1024))
        else:
            # What a terminal would show: the command, then stdout and stderr together. stdout (header, parameters, and
            # at the end the tracks table) goes to a file, so FMDT keeps it in its buffer until the run ends: while it
            # runs only stderr (the progress line) exists. Terminal order once it is all there: header and parameters,
            # progress, then tracks and statistics.
            e = TermFile.read(err)
            o = terminal_lines(tail_lines(std, 100000, 8 * 1024 * 1024))
            cut = next((i + 1 for i, l in enumerate(o) if "program is running" in l), 0)
            res["path"] = "%s + %s" % (std, err)
            try:
                with open(os.path.join(FMDT_CMD_DIR, os.path.basename(d) + ".txt")) as f:
                    cmd = ["$ " + f.read().strip(), ""]
            except OSError:
                cmd = []
            res["stdout_pending"] = not o
            lines = cmd + o[:cut] + e + o[cut:]
        res["lines"] = lines[-n:]
        return res
    if res["path"]:
        res["lines"] = terminal_lines(tail_lines(res["path"], n, 4 * 1024 * 1024))
    return res


def defaults():
    day = default_day()
    nightn = day.strftime("%d")
    end = (day + dt.timedelta(days=1)).strftime("%Y-%m-%dT05:45:00")
    rnd = run_night_defaults()
    return {"night": nightn, "nights": mission_nights(), "base": CFG["base"], "until": end,
            "cam_opts": rnd.get("CAM_OPTS", DEFAULT_CAM_OPTS), "fmdt_opts": rnd.get("FMDT_OPTS", DEFAULT_FMDT_OPTS),
            "fmdt_extra": rnd.get("FMDT_EXTRA", ""), "fmdt_shift": rnd.get("FMDT_SHIFT", "auto"),
            "pixel_format": rnd.get("PIXEL_FORMAT", "Mono12p"), "raw_formats": RAW_FORMATS,
            "fmdt_black": rnd.get("FMDT_BLACK", "auto"),
            "demo_dirname": DEMO_DIRNAME,
            "demo_format": ("%dx%d Mono8" % (DEMO["lib"].videos[0]["w"], DEMO["lib"].videos[0]["h"])
                            if DEMO and DEMO["lib"].summary() else None),
            "cam_pfs": expand_rn(rnd.get("CAM_PFS", "$HERE/acA1920-40um_meteor.pfs")), "pfs_files": list_pfs(),
            "pfs_black": {f: pfs_black(f) for f in list_pfs()},
            "compress_codecs": acq_codecs(),
            "run_night_vars": [{"name": k, "default": v, "value": expand_rn(v)} for k, v in rnd.items()],
            "logs_base": expand_rn(rnd.get("LOGS", "$HOME/workspace/mission/output/$NIGHT")),
            "state_dir": STATE_DIR, "acq_dir": CFG["acq_dir"],
            "pfs_dir": PFS_DIR, "disk": CFG["disk"], "disks": mounted_disks(), "subdir": SUBDIR, "tmux": "tmux -L geminids attach -t %s" % TMUX_SESSION}


CLIP_LOCK = threading.Lock()


def web_clip(path):
    """Browser-playable copy of a meteor clip. FMDT writes H.264 4:4:4 (yuv444p), which browsers do not decode:
    re-encode once to H.264 4:2:0, cached in STATE_DIR/clip_cache (the original is left untouched)."""
    st = os.stat(path)
    if time.time() - st.st_mtime < 2:
        raise RuntimeError("clip still being written, try again in a few seconds")
    cache = os.path.join(STATE_DIR, "clip_cache")
    os.makedirs(cache, exist_ok=True)
    key = hashlib.sha1(("%s|%d|%d" % (path, st.st_size, int(st.st_mtime))).encode()).hexdigest()[:20]
    out = os.path.join(cache, key + ".mp4")
    with CLIP_LOCK:
        if os.path.exists(out):
            return out
        files = sorted(glob.glob(os.path.join(cache, "*.mp4")), key=os.path.getmtime)
        for old in files[:-400]:  # keep the cache small
            try:
                os.remove(old)
            except OSError:
                pass
        tmp = out[:-4] + ".tmp.mp4"
        rc, msg = run(["ffmpeg", "-v", "error", "-y", "-i", path, "-an", "-c:v", "libx264", "-preset", "veryfast",
                       "-crf", "16", "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                       "-movflags", "+faststart", "-threads", "2", tmp], timeout=60)
        if rc != 0:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise RuntimeError("ffmpeg failed: " + msg.strip()[-300:])
        os.replace(tmp, out)
    return out


def clip_allowed(path):
    rp = os.path.realpath(path)
    roots = [os.path.realpath(b) for b in night_bases() + demo_roots()]
    night, _, _ = current_night()
    if night.get("out"):
        roots.append(os.path.realpath(night["out"]))
    return rp.endswith(".mp4") and any(rp.startswith(r + os.sep) for r in roots) and os.path.isfile(rp)


class Handler(BaseHTTPRequestHandler):
    server_version = "MeteorDashboard/1.0"
    auth_cookie = None

    def log_message(self, fmt, *args):
        if CFG.get("verbose"):
            super().log_message(fmt, *args)

    def send_json(self, code, obj):
        body = json.dumps(obj, default=str, separators=(",", ":")).encode()
        gz = len(body) > 65536 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:  # big lists (stars & noise of a whole night: ~6 MB): ~6x smaller on the Wi-Fi, ~50 ms of CPU
            c = zlib.compressobj(1, zlib.DEFLATED, 31)
            body = c.compress(body) + c.flush()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        if self.auth_cookie:   # the token of this browser: first visit, login, logout (roles.py)
            self.send_header("Set-Cookie", self.auth_cookie)
        self.end_headers()
        self.wfile.write(body)

    def identify(self):
        """Who sends this request (roles.py): operator or observer, its name. A browser seen for the first time gets
        its cookie with the answer."""
        who = ROLES.identify(self.headers.get("Cookie"))
        if who["new"]:
            self.auth_cookie = ROLES.cookie(who["sid"])
        return who

    def send_file(self, path, ctype, extra=None):
        """Static file with HTTP Range support (Safari needs it to play a video)."""
        size = os.path.getsize(path)
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", "").strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(size - 1, int(m.group(2))) if m.group(2) else size - 1
            else:  # suffix range: the last N bytes
                start = max(0, size - int(m.group(2)))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def send_bytes(self, body, ctype, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    STATIC_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                    ".svg": "image/svg+xml", ".json": "application/json", ".png": "image/png"}

    def send_static(self, path):
        """A file of static/ui (nothing else: no '..', no other folder, known types only)."""
        root = os.path.realpath(os.path.join(HERE, "static", "ui"))
        p = os.path.realpath(os.path.join(HERE, "static", path.lstrip("/")))
        ctype = self.STATIC_TYPES.get(os.path.splitext(p)[1])
        if not ctype or not p.startswith(root + os.sep) or not os.path.isfile(p):
            return self.send_json(404, {"error": "not found"})
        with open(p, "rb") as f:
            return self.send_bytes(f.read(), ctype)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                with open(os.path.join(HERE, "static", "index.html"), "rb") as f:
                    return self.send_bytes(f.read(), "text/html; charset=utf-8")
            if u.path.startswith("/ui/"):   # the components of the page: style sheets and JavaScript modules
                return self.send_static(u.path)
            if u.path == "/api/status":   # also the heartbeat of the page: who is connected is counted from it
                return self.send_json(200, dict(build_status(), presence=ROLES.presence(self.identify())))
            if u.path == "/api/defaults":
                return self.send_json(200, defaults())
            if u.path == "/api/preflight":
                hours = q.get("hours", [None])[0]
                try:
                    float(hours or 0)
                except ValueError:
                    hours = None
                return self.send_json(200, {"checks": preflight(q.get("pixfmt", ["Mono12p"])[0],
                                                                float(hours) if hours else None,
                                                                q.get("disk", [None])[0] or None,
                                                                q.get("night", [None])[0] or None)})
            if u.path == "/api/machine":
                return self.send_json(200, machine.status())
            if u.path == "/api/sounds":
                return self.send_json(200, sounds.api_get())
            m = re.match(r"^/api/sounds/([a-z_]+)\.wav$", u.path)
            if m:
                b = sounds.wav_bytes(m.group(1))
                if b is None:
                    return self.send_json(404, {"error": "no such sound"})
                return self.send_bytes(b, "audio/wav")
            if u.path == "/api/machine/checks":
                return self.send_json(200, {"checks": machine.checks()})
            if u.path == "/api/black/measure":   # dark end of the frames being acquired (black level calibration)
                return self.send_json(*black_measure())
            if u.path == "/api/compress/estimate":   # ratio and speed of the lossless codecs on the frames being acquired
                return self.send_json(*compress_estimate())
            if u.path == "/api/machine/net":   # Wi-Fi access point and RDP server, read-only
                return self.send_json(200, machine.net_status(self.client_address[0], self.headers.get("Host")))
            if u.path == "/api/clock":
                return self.send_json(200, check_clock())
            if u.path == "/api/log":
                return self.send_json(200, log_view(q.get("which", ["acq"])[0], min(5000, int(q.get("n", ["200"])[0])),
                                                    q.get("run", [""])[0]))
            if u.path == "/api/fmdt/presets":
                return self.send_json(200, {"presets": load_presets(), "run_night": rn_fmdt_params(),
                                            "mission": MISSION_PRESET, "demo": DEMO_PRESET, "file": PRESETS_FILE,
                                            "params": [{"key": k, "var": v, "opt": o, "min": r[0], "max": r[1]}
                                                       for k, v, o, r, _ in FMDT_PARAMS]})
            if u.path == "/api/demo/info":
                return self.send_json(200, demo_info(q))
            if u.path == "/api/replay/sources":
                return self.send_json(200, replay_sources(q))
            if u.path == "/api/replay/progress":   # how far the opening of a night is (asked while info is awaited)
                return self.send_json(200, replay.progress(q.get("folder", [""])[0]) or {"frac": None})
            if u.path == "/api/replay/info":
                try:
                    return self.send_json(200, replay_info(q))
                except ValueError as e:
                    return self.send_json(404, {"error": str(e)})
            if u.path == "/api/gt":
                try:
                    return self.send_json(200, gt_list(q))
                except ValueError as e:
                    return self.send_json(404, {"error": str(e)})
            if u.path == "/api/gt/export":
                try:
                    text, name = gt_export(q)
                except ValueError as e:
                    return self.send_json(404, {"error": str(e)})
                return self.send_bytes(text.encode(), "text/plain; charset=utf-8",
                                       {"Content-Disposition": 'attachment; filename="%s"' % name})
            if u.path == "/api/replay/frame.png":
                try:
                    png, meta = replay_frame(q)
                except (ValueError, OSError) as e:
                    return self.send_json(404, {"error": str(e)})
                return self.send_bytes(png, "image/png", {"X-Frame-Meta": json.dumps(meta)})
            if u.path == "/api/demo/frame.png":
                try:
                    png, meta = demo_frame(q)
                except (ValueError, OSError) as e:
                    return self.send_json(404, {"error": str(e)})
                return self.send_bytes(png, "image/png", {"X-Frame-Meta": json.dumps(meta)})
            if u.path == "/api/frame.png":
                try:
                    png, meta = live_frame(q)
                except (ValueError, KeyError, OSError) as e:
                    return self.send_json(404, {"error": str(e)})
                return self.send_bytes(png, "image/png", {"X-Frame-Meta": json.dumps(meta)})
            if u.path == "/api/clip":
                path = q.get("path", [""])[0]
                if not clip_allowed(path):
                    return self.send_json(403, {"error": "not allowed"})
                name = os.path.basename(path)
                if q.get("fmt", ["web"])[0] == "orig":  # the file written by FMDT, as is
                    return self.send_file(path, "video/mp4", {"Content-Disposition": 'attachment; filename="%s"' % name})
                try:
                    web = web_clip(path)
                except (OSError, RuntimeError) as e:
                    return self.send_json(500, {"error": str(e)})
                return self.send_file(web, "video/mp4", {"Content-Disposition": 'inline; filename="%s"' % name})
            return self.send_json(404, {"error": "not found"})
        except BrokenPipeError:
            pass
        except Exception as e:  # keep serving whatever happens
            return self.send_json(500, {"error": "%s: %s" % (type(e).__name__, e)})

    def do_POST(self):
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            p = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.send_json(400, {"error": "bad JSON"})
        if not isinstance(p, dict):
            return self.send_json(400, {"error": "bad JSON: an object is expected"})
        # Roles. Default-deny: every POST is for operators, unless its path is in roles.OPEN_POST (login, logout, a
        # check that changes nothing): a route added to the table below is protected without anything to remember.
        # The GET routes only read (frames, clips, logs, downloads): they stay open to the observers.
        who = self.identify()
        if not ROLES.may(who, "POST", u.path):
            return self.send_json(403, roles.DENIED)
        try:
            auth = ROLES.post(u.path, who, self.client_address[0], p)
        except (OSError, ValueError) as e:   # the password file cannot be written (disk full, rights)
            return self.send_json(500, {"error": "the operator password was not changed: %s" % e})
        if auth:
            if auth[2]:
                self.auth_cookie = ROLES.cookie(auth[2])
            return self.send_json(auth[0], auth[1])
        if u.path.startswith("/api/gt/"):
            p["author"] = ROLES.author(who, p.get("author"))   # who signs a ground truth change: never the name as sent
        routes = {"/api/start": start_night, "/api/start/check": check_options_api, "/api/stop": stop_night, "/api/configure": configure_camera,
                  "/api/preview/start": start_preview, "/api/mount": mount_ssd,
                  "/api/fmdt/preset": save_preset, "/api/fmdt/apply": apply_fmdt_live, "/api/fmdt/pause": fmdt_pause, "/api/night/end": set_night_end, "/api/demo/analyze": demo_analyze, "/api/demo/prepare": demo_prepare, "/api/demo/cleanup": demo_cleanup,
                  "/api/gt/save": gt_save, "/api/gt/delete": gt_delete, "/api/gt/undo": gt_undo, "/api/gt/redo": gt_redo, "/api/preview/stop": lambda p: stop_preview(),
                  "/api/machine/indexer": machine.indexer_set, "/api/machine/indexer/flush": machine.indexer_flush,
                  "/api/machine/bt/scan": machine.bt_scan, "/api/machine/bt": machine.bt_action,
                  "/api/machine/audio": machine.audio_set,
                  "/api/sounds": sounds.api_set, "/api/sounds/test": sounds.api_test, "/api/sounds/ack": sounds.acknowledge}
        fn = routes.get(u.path)
        if not fn:
            return self.send_json(404, {"error": "not found"})
        try:
            code, obj = fn(p)
        except Exception as e:
            code, obj = 500, {"error": "%s: %s" % (type(e).__name__, e)}
        return self.send_json(code, obj)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--disk", default=os.environ.get("DISK", "/run/media/%s/ExtremePro" % os.environ.get("USER", "")))
    ap.add_argument("--base", default=None, help="folder holding the night folders (default: <disk>/meteors/...)")
    ap.add_argument("--acq-dir", default=os.path.join(os.path.dirname(HERE), "basleracq"),
                    help="basleracq folder holding run_night.sh (default: ../basleracq)")
    ap.add_argument("--fmdt-bin", default=None)
    ap.add_argument("--preview-root", default="/dev/shm/meteor_preview")
    ap.add_argument("--demo-videos", default=os.path.expanduser("~/Videos/meteors/basler_acA2040-55um"),
                    help="folder of the demo videos (uncompressed gray8 AVI)")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--set-operator-password", action="store_true",
                    help="define the operator password (asked on the terminal, or read from the standard input; empty: remove it) "
                         "and exit. Without a password everybody who opens the page can do everything")
    a = ap.parse_args()
    if a.set_operator_password:
        raise SystemExit(roles.set_password_cli(ROLES.path))
    CFG.update(disk=a.disk, base=a.base or os.path.join(a.disk, "meteors/Geminids_2026/ground/basler_1920_12mm"),
               acq_dir=os.path.abspath(a.acq_dir), preview_root=a.preview_root, verbose=a.verbose,
               fmdt_bin=a.fmdt_bin or os.path.normpath(os.path.join(os.path.abspath(a.acq_dir), "..", "fmdt", "build", "bin",
                                                                    "fmdt-detect-opt-no-fail")))
    os.makedirs(STATE_DIR, exist_ok=True)
    lib = demo.Library(a.demo_videos)
    DEMO.update(lib=lib, analyzer=demo.Analyzer(lib, os.path.join(STATE_DIR, "demo", "fmdt")),
                prep=demo.FramePrep(lib, os.path.expanduser("~/.local/share/meteor_dashboard/demo_frames"),
                                    os.path.join(STATE_DIR, "demo", "demo_emulator.pfs")),
                fp=replay.DemoFingerprints(lib, os.path.join(STATE_DIR, "demo", "fingerprints.json")),
                logs_root=os.path.join(STATE_DIR, "demo", "demo_night_logs"))
    os.makedirs(os.path.join(STATE_DIR, "demo"), exist_ok=True)
    threading.Thread(target=SYSMON.loop, daemon=True).start()
    threading.Thread(target=end_watch, daemon=True).start()
    machine.night_running = lambda: bool(scan_procs()["acq"])
    machine.start()
    sounds.status_fn = build_status
    sounds.keep_awake_period, sounds.keep_awake_wanted = machine.keep_awake_period, machine.battery_output
    machine.keep_awake_state = lambda: dict(sounds.KEEP_AWAKE)
    sounds.start()
    if not all(d["mounted"] for d in mounted_disks()) or len(mounted_disks()) < len(DISK_LABELS):
        code, r = mount_ssd()  # at boot no desktop session has automounted the disks yet
        print("disk mount attempt: %s" % (r.get("output") or r.get("error")), flush=True)
    srv = ThreadingHTTPServer((a.bind, a.port), Handler)
    srv.daemon_threads = True
    print("Meteor dashboard on http://%s:%d/  (acq dir %s, nights in %s)" % (a.bind, a.port, CFG["acq_dir"],
                                                                         CFG["base"]), flush=True)
    print("roles: %s" % ("operator password defined, the others only read" if ROLES.enabled() else
                         "OPEN MODE, no operator password: everybody can do everything (page: header, or --set-operator-password)"), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
