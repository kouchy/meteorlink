"""Shared state and small helpers of the dashboard: configuration, state folder, JSON files, commands."""

import datetime as dt
import json
import os
import shutil
import subprocess
import threading
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the folder of the dashboard: campaign.py, static/


def first_install(new, old):
    """The new name of a folder, unless only its old name is there: a machine installed by the first versions (2026,
    when the dashboard was "meteor_dashboard") keeps its folders where they are. Nothing is ever moved."""
    new, old = os.path.expanduser(new), os.path.expanduser(old)
    return old if os.path.exists(old) and not os.path.exists(new) else new


STATE_DIR = first_install("~/.local/state/meteorlink", "~/.local/state/meteor_dashboard")   # labels, presets, password...
SHARE_DIR = first_install("~/.local/share/meteorlink", "~/.local/share/meteor_dashboard")   # frames prepared for the demo
STATE_FILE = os.path.join(STATE_DIR, "current.json")
PFS_DIR = os.path.join(STATE_DIR, "pfs")
STATUS_PERIOD_S = 10
# raw data rate at 1920x1200, 24.8 fps (GB/h), used before the acquisition gives a real rate
GB_PER_HOUR = {"Mono8": 206, "Mono12p": 308, "Mono12": 411, "Mono16": 411}

CFG = {}  # filled by main()
DEMO = {}  # demo mode objects (library, analyzer, frame preparation), filled by main()
DEMO_MAX_MIN = 30.0
RAW_FORMATS = {"Mono12p": "12-bit (Mono12p, ~311 GB/h)", "Mono8": "8-bit (Mono8, ~207 GB/h)"}  # a demo night writes ~80 MB/s of raw data: keep it short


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


def hold_lock(path):
    """Take the lock file `path` for the life of this process, or raise SystemExit when another process holds it.

    One MeteorLink Campaign per user: two would share the state folder and write the same nights, and the locks that
    keep the ground truth of a night consistent hold within one process only. flock goes with the process: a crash or
    a kill never leaves a stale lock. Returns the open descriptor: keep it.
    """
    import fcntl
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        try:
            other = os.pread(fd, 32, 0).decode(errors="replace").strip() or "?"
        except OSError:
            other = "?"
        os.close(fd)
        raise SystemExit("MeteorLink Campaign already runs for this user (pid %s, lock %s): two would write the same "
                         "nights. Stop it first (systemctl --user stop meteorlink-campaign, or meteor-dashboard on a machine installed in "
                         "2026), or use another user." % (other, path))
    os.ftruncate(fd, 0)
    os.pwrite(fd, b"%d\n" % os.getpid(), 0)
    return fd


def utc_now():
    """The current time as an aware datetime in UTC: the folders of previews and demo nights are named from it."""
    return dt.datetime.now(dt.timezone.utc)


def iso(t):
    """A Unix time as ISO 8601 UTC to the second ("2026-12-14T02:13:05Z"); None stays None."""
    if t is None:
        return None
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tail_lines(path, n=50, max_bytes=256 * 1024):
    """The last n lines of a text file, read from its last max_bytes only (a log of a night grows to many MB);
    [] when it cannot be read."""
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
    """The JSON content of path, or default when the file is missing or not valid JSON (never raises)."""
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    """Write obj as JSON through a temporary file and a rename, so that a reader never sees half a file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)


def is_mountpoint(path):
    """True when a file system is mounted at path (a data disk that is not mounted leaves an empty folder)."""
    return os.path.ismount(path)


def disk_free_gb(path):
    """(free, total) in GB of the file system of path, or of its nearest existing parent (a night folder not made
    yet); (None, None) when it cannot be read."""
    p = path
    while p and not os.path.exists(p):
        p = os.path.dirname(p)
    try:
        u = shutil.disk_usage(p or "/")
        return u.free / 1e9, u.total / 1e9
    except OSError:
        return None, None


class Cached:
    """Value recomputed at most every `ttl` seconds (thread safe)."""

    def __init__(self, ttl, fn):
        self.ttl, self.fn, self.t, self.v, self.lock = ttl, fn, 0.0, None, threading.Lock()

    def get(self):
        """The value, computed again by fn() when older than ttl seconds."""
        with self.lock:
            if time.time() - self.t > self.ttl:
                self.v = self.fn()
                self.t = time.time()
            return self.v
