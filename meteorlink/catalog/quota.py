"""What one place has used today (a UTC day): bytes downloaded, proposals of labels sent, videos asked (KINDS). The
limits are the settings of the catalog (settings.py); here only the counting.

- A place is what proposals.place_of makes of an address (IPv4; the /56 of an IPv6), kept as a keyed hash
  (the secret of the proposals): the file never holds an address. The proposals and the videos of a signed-in
  account are counted by account instead (web.py, prop_key), the same way.
- Kept in cache/quota.json of the catalog folder, written at most every WRITE_S seconds and when the day changes:
  a restart of the server does not give the day again. Forgotten at 00:00 UTC.
- At most PLACES places a day (the most used are kept when there are more: a crawler of many addresses cannot fill
  the memory, and the one that used the most is still counted).
"""

import hashlib
import hmac
import json
import os
import tempfile
import threading
import time

from meteorlink.catalog import proposals

FILE = "quota.json"
WRITE_S = 30
PLACES = 20000
KINDS = ("bytes", "proposals", "videos")


def today():
    return time.strftime("%Y-%m-%d", time.gmtime())


def resets_utc():
    """The time the counts start again: next 00:00 UTC, as an ISO text."""
    t = time.time()
    return time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(t - t % 86400 + 86400))


class Daily:
    """The counts of one catalog folder (its cache folder holds the file)."""

    def __init__(self, folder, cache):
        self.folder, self.path = folder, os.path.join(cache, FILE)
        self.lock = threading.Lock()
        self.day, self.counts, self.dirty, self.written = today(), {k: {} for k in KINDS}, False, 0.0
        self.key = None
        try:
            with open(self.path, encoding="utf-8") as f:
                j = json.load(f)
            if isinstance(j, dict) and j.get("day") == self.day:
                for k in KINDS:
                    v = j.get(k)
                    if isinstance(v, dict):
                        self.counts[k] = {p: n for p, n in v.items() if isinstance(p, str) and isinstance(n, (int, float)) and n >= 0}
        except (OSError, ValueError):
            pass

    def place(self, address):
        if self.key is None:
            try:
                self.key = proposals.secret(self.folder)
            except OSError:   # a folder the site cannot write: a key of this run (the counts start again with the server)
                self.key = os.urandom(32)
        return hmac.new(self.key, proposals.place_of(address).encode(), hashlib.sha256).hexdigest()[:16]

    def _day(self):
        d = today()
        if d != self.day:
            self.day, self.counts, self.dirty = d, {k: {} for k in KINDS}, True

    def used(self, kind, address):
        p = self.place(address)
        with self.lock:
            self._day()
            return self.counts[kind].get(p, 0)

    def add(self, kind, address, n):
        """n more (a negative n gives back what was held and not used: never below 0)."""
        if n == 0:
            return
        p = self.place(address)
        with self.lock:
            self._day()
            c = self.counts[kind]
            c[p] = max(0, c.get(p, 0) + n)
            if len(c) > PLACES:   # the least used go: the one that used the most is still counted
                keep = sorted(c, key=c.get)[-(PLACES // 2):]
                self.counts[kind] = {k: c[k] for k in keep}
            self.dirty = True
        self.save()

    def save(self, now=False):
        with self.lock:
            if not self.dirty or (not now and time.monotonic() - self.written < WRITE_S):
                return
            data = json.dumps(dict(day=self.day, **self.counts), separators=(",", ":"))
            self.dirty, self.written = False, time.monotonic()
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".quota.", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)
            os.replace(tmp, self.path)
        except OSError:
            with self.lock:
                self.dirty = True   # tried again with the next count


def left(used, limit):
    """What is left of a limit (None: no limit)."""
    return None if not limit else max(0, limit - used)
