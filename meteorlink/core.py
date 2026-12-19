"""Shared state and small helpers of the dashboard: configuration, state folder, JSON files, commands."""

import datetime as dt
import json
import os
import shutil
import subprocess
import threading
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the folder of the dashboard: campaign.py, static/
STATE_DIR = os.path.expanduser("~/.local/state/meteor_dashboard")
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
