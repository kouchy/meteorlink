"""Shared state and small helpers of the dashboard: configuration, state folder, JSON files, commands."""

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the folder of the dashboard: campaign.py, static/


STATE_DIR = os.path.expanduser("~/.local/state/meteorlink")   # labels, presets, password...
SHARE_DIR = os.path.expanduser("~/.local/share/meteorlink")   # FMDT per-frame logs of the nights
STATUS_PERIOD_S = 10
# raw data rate at 1920x1200, 24.8 fps (GB/h): what the disk plan assumes when the driver gives no rate
GB_PER_HOUR = {"Mono8": 206, "Mono12p": 308, "Mono12": 411, "Mono16": 411}

CFG = {}  # filled by main()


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
                         "nights. Stop it first (systemctl --user stop meteorlink-campaign), or use another user." % (other, path))
    os.ftruncate(fd, 0)
    os.pwrite(fd, b"%d\n" % os.getpid(), 0)
    return fd


def utc_now():
    """The current time as an aware datetime in UTC: the folders of the previews are named from it."""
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


class Server(ThreadingHTTPServer):
    """The web server of a program: one thread per connection, which ends with the program. Up to 128 connections wait
    to be taken. The 5 of the standard library are not enough: a page opens 6 connections at once, and several pages
    do; when the thread that takes them was late (a machine busy with a night), the system dropped the next ones,
    and the browser asked again one second later."""
    daemon_threads = True
    request_queue_size = 128

    def handle_error(self, request, client_address):
        """A browser that goes away in the middle (a phone put to sleep, a page closed) is no error of the program: the
        25 lines the standard library writes of each one hid all the rest of the journal."""
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


class Cached:
    """Value recomputed at most every `ttl` seconds (thread safe)."""

    def __init__(self, ttl, fn):
        self.ttl, self.fn, self.t, self.v, self.lock = ttl, fn, 0.0, None, threading.Lock()

    def get(self, ttl=None):
        """The value, computed again by fn() when older than ttl seconds: always with a ttl of 0, and when the clock
        of the machine stepped back meanwhile (the age is then negative)."""
        ttl = self.ttl if ttl is None else ttl
        with self.lock:
            if ttl <= 0 or not 0 <= time.time() - self.t <= ttl:
                self.v = self.fn()
                self.t = time.time()
            return self.v

    def recent(self):
        """The value at once, for a slow fn(): when it is older than ttl it is computed again in the background, for the
        next time. Waits only for the first value, or when the last one is much too old (3 ttl)."""
        age = time.time() - self.t
        if not self.t or not 0 <= age <= 3 * self.ttl:
            return self.get()
        if age > self.ttl and not self.lock.locked():
            threading.Thread(target=self.get, daemon=True).start()
        return self.v
