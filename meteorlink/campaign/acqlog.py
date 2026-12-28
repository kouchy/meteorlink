"""Incremental reading of acquisition.log: status lines and messages of the acquisition program."""

import datetime as dt
import os
import re
import threading

STATUS_RE = re.compile(
    r"^\[(?P<ts>[0-9T:\-]+Z)\] grabbed=(?P<grabbed>\d+) gaps=(?P<gaps>\d+) err=(?P<err>\d+) "
    r"overflow=(?P<overflow>\d+) \| disk: written=(?P<written>\d+) \((?P<disk_fps>[\d.]+) fps\) "
    r"(?P<disabled>DISABLED |PAUSED )?free=(?P<free_gb>[-\d.]+)GB pool_free=(?P<pool_free>\d+)/(?P<pool>\d+)"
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
                    s = {"t": parse_ts(d["ts"]), "raw_disabled": bool(d["disabled"]), "raw_paused": d["disabled"] == "PAUSED ", "fmdt": d["fmdt"]}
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
