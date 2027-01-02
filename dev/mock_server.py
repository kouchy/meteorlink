#!/usr/bin/env python3
"""Local demo server of MeteorLink, the night control and review dashboard (UI / ergonomics work without the acquisition machine).

Serves ../static/ like the real campaign.py ("/" -> static/index.html, other static files next to it) and answers
every /api/* endpoint of the page with simulated data of the same JSON shape as the real server. Nothing touches
the real system: no subprocess, no file outside a temporary folder (the ground truth files of the demo).

Python 3 standard library only. Deterministic (seeded): the demo looks the same at each start.

    python3 dev/mock_server.py [--port 8765] [--bind 127.0.0.1] [--scenario finished|idle|running|problems]

Scenarios can be switched while it runs:  GET or POST /api/_demo/scenario?name=running   (list: /api/_demo/scenarios)
A power cut of the demo machine, which has no battery for its clock:  GET /api/_demo/powercut   (its clock goes back:
in manual mode, Machine > Time, it is to be set again)
"""

import argparse
import bisect
import calendar
import datetime as dt
import hashlib
import io
import json
import math
import mimetypes
import os
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import wave
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STATIC = os.path.join(ROOT, "static")
sys.path.insert(0, ROOT)
from meteorlink import roles  # noqa: E402  (the real roles: operator / observer, login, people connected)
from meteorlink.recording import groundtruth  # noqa: E402  (standard library only: the real store, so save / delete / undo / redo are the real ones)
from meteorlink.recording import proposal     # noqa: E402  (the real comparison of a proposal of labels with the ground truth)
from meteorlink.recording import video        # noqa: E402  (the real videos, made by ffmpeg when this machine has it)
from meteorlink.recording import replay       # noqa: E402  (what a frame that was not kept answers, and from when a time missing is a hole)
from meteorlink.recording import review       # noqa: E402  (the real list of the detections a page follows: only what changed is sent)
from meteorlink.recording import frames       # noqa: E402  (the real compact form of a frame, planes_of, with numpy)
from meteorlink.machine import machine      # noqa: E402  (standard library only: the real parsers of the network section, fed with recorded outputs)
from meteorlink.machine import netconf      # noqa: E402  (the real checks of a change of the network)
from meteorlink.machine import timesource   # noqa: E402  (the real check of the server addresses and the names of the states)
from meteorlink.campaign import ageing      # noqa: E402  (what its form offers; nothing is encoded)
from meteorlink.campaign import codec       # noqa: E402  (the real texts and choices of the codec; no video is made)
from meteorlink.campaign import units       # noqa: E402  (which log each program of a night writes)
from meteorlink.campaign import drivers     # noqa: E402  (the real manifests of drivers/: their settings, rates, codecs; no driver is run)
from meteorlink.campaign import making      # noqa: E402  (the real making of a video, in the temporary folder)
from meteorlink.campaign import presets     # noqa: E402  (the real check of an FMDT preset; the presets of the user stay in memory)
sys.path.insert(0, HERE)
import net_samples  # noqa: E402

# ------------------------------------------------------------------------------------------------------------------ #
# The simulated machine (generic names and paths only)
# ------------------------------------------------------------------------------------------------------------------ #

HOME = "/demo/home"
STATE_DIR = HOME + "/.local/state/meteorlink"
ACQ_DIR = HOME + "/workspace/meteorlink/drivers/basler"
DRIVERS_DIR = HOME + "/workspace/meteorlink/drivers"
NIGHT_UNIT = "meteorlink-night.service"
FMDT_BIN = HOME + "/workspace/fmdt/build/bin/fmdt-detect-opt-no-fail"
DISK = "/demo/media/ExtremePro"
DISK2 = "/demo/media/HDD Backup"
SUBDIR = "meteors/demo_mission/ground/camera_1920_12mm"
BASE = DISK + "/" + SUBDIR
DEMO_VIDEOS_DIR = HOME + "/workspace/meteorlink/drivers/demo/playlists"
USER_PRESETS = HOME + "/.config/meteorlink/fmdt_presets"
FPS = 24.77578            # campaign camera (resulting frame rate)
DEMO_FPS = 25.0
W, H = 1920, 1200
DW, DH = 2048, 1536       # demo videos
FRAME_BYTES = {"Mono12p": W * H * 3 // 2, "Mono8": W * H, "Mono12": W * H * 2, "Mono16": W * H * 2}
GB_PER_HOUR = {"Mono8": 206, "Mono12p": 308, "Mono12": 411, "Mono16": 411}
STATUS_PERIOD_S = 10
SCENARIOS = {
    "finished": "a night is over: summary, recorded nights, everything green (one warning)",
    "idle": "nothing ran since the dashboard started",
    "running": "a night in progress: counters, charts, live replay and meteors move with the clock",
    "problems": "a night in progress with an error, warnings, dropped frames, disk nearly full, GPS lost",
}
SEED = 20261213
TMP = None   # temporary folder of the ground truth files, created by main()


def iso(t):
    if t is None:
        return None
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ut(t, fmt):
    return time.strftime(fmt, time.gmtime(t))


def epoch(y, mo, d, h=0, mi=0, s=0.0):
    return calendar.timegm((y, mo, d, h, mi, 0)) + s


def hrand(*keys):
    """Deterministic pseudo-random float in [0, 1) from integers (noise of the simulated curves)."""
    h = 2166136261
    for k in keys:
        h = ((h ^ (int(k) & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    h ^= h >> 15
    h = (h * 0x2C1B3C6D) & 0xFFFFFFFF
    h ^= h >> 12
    h = (h * 0x297A2D39) & 0xFFFFFFFF
    h ^= h >> 15
    return h / 4294967296.0


def fmt_left(h):
    m = int(round(h * 60))
    return "%d h %02d min" % (m // 60, m % 60) if m >= 60 else "%d min" % m


SITE_TZ = "Europe/Paris"   # the time zone of the site of the simulation (Machine > Site)


def default_day(now=None):
    """The evening of the night, local time of the site: before 08:00, the evening before (runnight.default_day)."""
    from zoneinfo import ZoneInfo
    n = dt.datetime.fromtimestamp(now or time.time(), ZoneInfo(SITE_TZ))
    return n - dt.timedelta(days=1) if n.hour < 8 else n


# ------------------------------------------------------------------------------------------------------------------ #
# Simulated nights: timeline (segments), FMDT tracks, objects drawn in the frames
# ------------------------------------------------------------------------------------------------------------------ #

def seg_name(utc0):
    return "seg_%s.%06d.bin" % (ut(utc0, "%Y%m%d_%H%M%S"), int(round((utc0 % 1) * 1e6)) % 1000000)


def thin(pts, n):
    if len(pts) <= n:
        return pts
    return [pts[int(round(i * (len(pts) - 1) / (n - 1)))] for i in range(n)]


def make_meteor(rng, g0, w, h, faint=False):
    """One meteor: a straight line, one point per frame. Most of them come from the same radiant."""
    rad = (w * 1.3, -h * 0.35)
    for _ in range(60):
        dur = rng.randint(6, 34)
        speed = rng.uniform(5.0, 24.0)
        x0, y0 = rng.uniform(60, w - 60), rng.uniform(60, h - 60)
        ang = math.atan2(y0 - rad[1], x0 - rad[0]) + rng.gauss(0, 0.06) if rng.random() < 0.85 else rng.uniform(0, 6.2832)
        x1, y1 = x0 + math.cos(ang) * speed * dur, y0 + math.sin(ang) * speed * dur
        if 12 <= x1 <= w - 12 and 12 <= y1 <= h - 12:
            break
    else:
        dur, x1, y1 = 6, min(w - 12.0, x0 + 40), min(h - 12.0, y0 + 25)
    pts = [[g0 + i, round(x0 + (x1 - x0) * i / dur + rng.uniform(-0.3, 0.3), 1),
            round(y0 + (y1 - y0) * i / dur + rng.uniform(-0.3, 0.3), 1)] for i in range(dur + 1)]
    smax = rng.randint(14, 40) if faint else rng.randint(60, 420)
    return {"type": "meteor", "gbeg": g0, "gend": g0 + dur, "pts": pts, "smin": rng.randint(8, 14) if faint else rng.randint(18, 58),
            "smax": smax}


def make_star(rng, g0, w, h, max_dur=4200):
    """A star followed by FMDT: slow drift around the celestial pole, trajectory thinned to 40 points."""
    dur = int(min(max_dur, 300 + rng.expovariate(1 / 900.0)))
    pole = (w * 0.45, -h * 2.2)
    x0, y0 = rng.uniform(30, w - 30), rng.uniform(30, h - 30)
    r, a0 = math.hypot(x0 - pole[0], y0 - pole[1]), math.atan2(y0 - pole[1], x0 - pole[0])
    om = 2 * math.pi / 86164.0 / FPS
    full = [[g0 + i, round(pole[0] + r * math.cos(a0 - om * i), 1), round(pole[1] + r * math.sin(a0 - om * i), 1)]
            for i in range(0, dur + 1, max(1, dur // 39))]
    if full[-1][0] != g0 + dur:
        full.append([g0 + dur, round(pole[0] + r * math.cos(a0 - om * dur), 1), round(pole[1] + r * math.sin(a0 - om * dur), 1)])
    return {"type": "star", "gbeg": g0, "gend": g0 + dur, "pts": thin(full, 40), "smin": rng.randint(6, 8), "smax": rng.randint(11, 19)}


def make_noise(rng, g0, w, h):
    dur = rng.randint(3, 8)
    x, y = rng.uniform(10, w - 10), rng.uniform(10, h - 10)
    pts = [[g0 + i, round(x + rng.uniform(-2, 2), 1), round(y + rng.uniform(-2, 2), 1)] for i in range(dur + 1)]
    return {"type": "noise", "gbeg": g0, "gend": g0 + dur, "pts": pts, "smin": 6, "smax": rng.randint(7, 10)}


def finish_track(t, tid, launch, run, mid=None):
    """Fields of a detection as replay.detections() gives them."""
    p = t["pts"]
    out = {"tid": tid, "fbeg": t["gbeg"], "xbeg": p[0][1], "ybeg": p[0][2], "fend": t["gend"], "xend": p[-1][1], "yend": p[-1][2],
           "type": t["type"], "gbeg": t["gbeg"], "gend": t["gend"], "launch": launch, "run": run, "approx": False, "pts": p,
           "smin": t["smin"], "smax": t["smax"]}
    if mid is not None:
        out["clip"] = "%s_run%d_meteor_%d_track_%04d.mp4" % (launch, run, mid, tid)
    return out


class SimNight:
    """A night folder: recorded (fixed number of frames) or live (grows with the clock until `end`)."""
    B = 2000   # frames per bucket of the index of the objects to draw

    def __init__(self, name, folder, start, kind="night", total=None, seg_frames=2974, fps=FPS, w=W, h=H, fmt="Mono12p",
                 disk=DISK, seed=1, sky=1):
        self.name, self.folder, self.start, self.kind, self.fps = name, folder, start, kind, fps
        self.w, self.h, self.fmt, self.disk, self.seed, self.sky = w, h, fmt, disk, seed, sky
        self.fixed, self.L, self.end = total, seg_frames, None
        self.ratio = None          # a night whose segments were compressed (seg_*.binz): raw bytes / bytes on disk
        self.launch = ut(start - 2, "%Y%m%d_%H%M%S")
        self.tracks_all = []       # recorded night: every FMDT track, sorted by first frame
        self.extra = []            # objects of the sky FMDT did not see (drawn in the frames; labelled by hand or not)
        self.index = {}            # bucket -> objects to draw
        self.segcache = {}         # live night: segment -> its tracks
        self.lock = threading.Lock()
        self.info_cache = {}
        self.pauses = {}           # segment -> seconds: the recording was stopped that long before it, then started again
        self.gone = set()          # segments whose images were not kept (only their numbers and times are)
        self.kept = []             # [first, last] frames of those segments that an event holds: shown as any other

    def shift(self, i):
        """The time missing before segment i since the start of the night."""
        return sum(v for k, v in self.pauses.items() if k <= i)

    def holes(self, now):
        n = self.nseg(self.total(now))
        return [[i * self.L, round(v, 3), 1] for i, v in sorted(self.pauses.items()) if 0 < i < n]

    @property
    def live(self):
        return self.fixed is None

    def frame_bytes(self):
        px = self.w * self.h
        return px * 3 // 2 if self.fmt == "Mono12p" else px if self.fmt == "Mono8" else px * 2

    def total(self, now):
        if self.fixed is not None:
            return self.fixed
        return max(0, int((min(now, self.end or now) - self.start) * self.fps))

    def nseg(self, total):
        return (total + self.L - 1) // self.L

    def bands(self, now):
        tot = self.total(now)
        return [[i * self.L, min(self.L, tot - i * self.L), round(self.start + self.shift(i) + i * self.L / self.fps, 3)] + ([1] if i in self.gone else [])
                for i in range(self.nseg(tot))]

    def utc_of(self, g):
        return self.start + self.shift(int(g) // self.L) + g / self.fps

    def locate(self, g, now):
        tot = self.total(now)
        if not tot:
            raise ValueError("no raw frame in %s" % self.folder)
        g = max(0, min(tot - 1, int(g)))
        i = g // self.L
        return g, seg_name(self.start + self.shift(i) + i * self.L / self.fps), g - i * self.L, min(self.L, tot - i * self.L)

    # --- recorded night: everything generated once ------------------------------------------------------------------ #
    def generate(self, n_meteors, n_stars, n_noise, split=0):
        rng = random.Random(self.seed)
        tot, raw = self.fixed, []
        for _ in range(n_meteors):   # more meteors around the middle of the night
            u = rng.random() if rng.random() < 0.45 else min(0.999, max(0.0, rng.gauss(0.58, 0.17)))
            raw.append(make_meteor(rng, int(u * (tot - 60)), self.w, self.h))
        cut, pool = 0, [m for m in raw if m["gbeg"] < 0.8 * tot]
        rng.shuffle(pool)
        for m in pool:   # a meteor FMDT cut in two pieces: a second track on the same line
            if cut >= split:
                break
            p, d = m["pts"], m["gend"] - m["gbeg"]
            vx, vy = (p[-1][1] - p[0][1]) / d, (p[-1][2] - p[0][2]) / d
            n2, g2 = rng.randint(4, 8), m["gend"] + 3
            pts = [[g2 + i, round(p[-1][1] + vx * (3 + i), 1), round(p[-1][2] + vy * (3 + i), 1)] for i in range(n2 + 1)]
            if all(5 < q[1] < self.w - 5 and 5 < q[2] < self.h - 5 for q in pts):
                raw.append({"type": "meteor", "gbeg": g2, "gend": g2 + n2, "pts": pts, "smin": 12, "smax": 40, "piece_of": m})
                cut += 1
        for _ in range(n_stars):
            raw.append(make_star(rng, rng.randrange(0, tot - 400), self.w, self.h))
        for _ in range(n_noise):
            raw.append(make_noise(rng, rng.randrange(0, tot - 20), self.w, self.h))
        raw.sort(key=lambda t: t["gbeg"])
        mid = 0
        for i, t in enumerate(raw):
            t["gend"] = min(t["gend"], tot - 1)
            if t["type"] == "meteor":
                mid += 1
            t["out"] = finish_track(t, i + 1, self.launch, 1, mid if t["type"] == "meteor" else None)
        for t in raw:
            if t.get("piece_of"):
                t["out"]["_piece_of"] = t["piece_of"]["out"]["tid"]
        self.tracks_all = [t["out"] for t in raw]
        for t in self.tracks_all:
            self._index(t)
        self.meteor_list = [t for t in self.tracks_all if t["type"] == "meteor"]
        self.clip_times = [self.utc_of(t["gend"] + 50) for t in self.meteor_list]

    def _index(self, o):
        for b in range(o["gbeg"] // self.B, o["gend"] // self.B + 1):
            self.index.setdefault(b, []).append(o)

    def add_extra(self, kind, gbeg, gend, xbeg, ybeg, xend, yend):
        o = {"type": kind, "gbeg": gbeg, "gend": gend, "xbeg": xbeg, "ybeg": ybeg, "xend": xend, "yend": yend, "tid": len(self.extra) + 1}
        self.extra.append(o)
        self._index(o)
        return o

    # --- live night: tracks generated segment by segment, when asked ------------------------------------------------ #
    def seg_tracks(self, i):
        with self.lock:
            c = self.segcache.get(i)
            if c is None:
                rng = random.Random(self.seed * 100003 + i)
                slot = int(30 * self.fps)   # one meteor per 30 s slot, 5 to 15 s after its start: one every 20-40 s
                c = []
                for j in range(max(1, self.L // slot)):
                    m = make_meteor(rng, i * self.L + j * slot + int(rng.uniform(5, 15) * self.fps), self.w, self.h)
                    c.append(finish_track(m, i * 100 + j + 1, self.launch, 1, i * 4 + j + 1))
                for j in range(4):
                    c.append(finish_track(make_star(rng, i * self.L + rng.randrange(self.L), self.w, self.h, 2 * self.L - 200),
                                          i * 100 + 20 + j, self.launch, 1))
                for j in range(6):
                    c.append(finish_track(make_noise(rng, i * self.L + rng.randrange(self.L), self.w, self.h), i * 100 + 40 + j,
                                          self.launch, 1))
                for t in c:
                    if "clip" in t:
                        t["mid"] = int(t["clip"].split("_meteor_")[1].split("_")[0])
                    t["source"] = "frame logs"
                self.segcache[i] = c
            return c

    def tracks(self, now):
        """FMDT tracks known at `now` (a track appears once it is over: 2 s for a meteor, 3 s for the others)."""
        if not self.live:
            return self.tracks_all
        tot, out = self.total(now), []
        for i in range(self.nseg(tot)):
            out.extend(t for t in self.seg_tracks(i) if t["gend"] + (50 if t["type"] == "meteor" else 75) <= tot)
        return sorted(out, key=lambda t: t["gbeg"])

    def meteors(self, now):
        """[(clip time, track)] of the meteor clips written at `now`, oldest first."""
        if not self.live:
            return list(zip(self.clip_times, self.meteor_list))
        return [(self.utc_of(t["gend"] + 50), t) for t in self.tracks(now) if t["type"] == "meteor"]

    def active(self, g):
        """Objects of the sky at frame g (seen by FMDT or not)."""
        if self.live:
            i, cand = g // self.L, []
            for k in (i - 2, i - 1, i):
                if k >= 0:
                    cand.extend(self.seg_tracks(k))
        else:
            cand = self.index.get(g // self.B, ())
        return [o for o in cand if o["gbeg"] <= g <= o["gend"]]

    def clip_path(self, t):
        return "%s/fmdt/meteor_clips/%s" % (self.folder, t["clip"])


class DemoLibrary:
    """The demo videos put end to end, their offline FMDT tracks (begin and end only, no trajectory)."""

    def __init__(self):
        rng = random.Random(SEED + 7)
        self.folder, self.videos, self.tracks_all, g = DEMO_VIDEOS_DIR, [], [], 0
        day = epoch(2025, 12, 13, 21, 5)
        for i in range(8):
            n = rng.randint(900, 2100)
            utc = day + i * 1730 + rng.randint(0, 600)
            stem = "meteor_%s" % ut(utc, "%Y%m%d_%H%M%S")
            self.videos.append({"name": stem + ".avi", "stem": stem, "start": g, "frames": n, "utc": float(utc), "w": DW, "h": DH})
            tid = 0
            ev = [make_meteor(rng, rng.randint(150, n - 150), DW, DH)]
            ev += [dict(make_star(rng, rng.randrange(0, n - 320), DW, DH, n - 1), type="star") for _ in range(5)]
            ev += [make_noise(rng, rng.randrange(0, n - 20), DW, DH) for _ in range(4)]
            for t in sorted(ev, key=lambda t: t["gbeg"]):
                tid += 1
                p, fe = t["pts"], min(t["gend"], n - 1)
                self.tracks_all.append({"tid": tid, "fbeg": t["gbeg"], "xbeg": p[0][1], "ybeg": p[0][2], "fend": fe, "xend": p[-1][1],
                                        "yend": p[-1][2], "type": t["type"], "video": stem + ".avi", "gbeg": g + t["gbeg"],
                                        "gend": g + fe, "utc": utc + t["gbeg"] / DEMO_FPS, "_faint": t["type"] == "meteor" and i % 2 == 1,
                                        "_vi": i})
            g += n
        self.total = g
        self.extra = []   # objects labelled by hand that FMDT did not see

    def summary(self):
        return [dict(v) for v in self.videos]

    def locate(self, g):
        g = max(0, min(self.total - 1, int(g)))
        for v in self.videos:
            if v["start"] <= g < v["start"] + v["frames"]:
                return v, g - v["start"]
        raise ValueError("no video")

    def tracks(self, params, videos=None):
        """What FMDT finds with these 4 settings: thresholds too high lose the faint meteors."""
        hi, lo = float(params["hyst_hi"]), float(params["hyst_lo"])
        out = []
        for t in self.tracks_all:
            if videos is not None and t["_vi"] >= videos:
                continue
            if t["type"] == "meteor" and (hi > 60 or (t["_faint"] and hi > 30)):
                continue
            if t["type"] == "noise" and lo > 20:
                continue
            out.append({k: v for k, v in t.items() if not k.startswith("_")})
        return out

    def active(self, g):
        return [t for t in self.tracks_all + self.extra if t["gbeg"] <= g <= t["gend"]]


# ------------------------------------------------------------------------------------------------------------------ #
# Frames: a dark sky with a fixed star field, the objects of the frame drawn where their tracks say
# ------------------------------------------------------------------------------------------------------------------ #

SKY = {}   # (sky seed, w, h, scale, variant) -> bytes
SKY_LOCK = threading.Lock()
NOISE_LUT = bytes(0 if v < 226 else (1 if v < 251 else 2) for v in range(256))
VARIANTS = 4   # different noise, same stars: the image lives a little from one frame to the next


def blob(buf, w, h, x, y, v, r):
    xi, yi = int(x), int(y)
    for dy in range(-r, r + 1):
        yy = yi + dy
        if not 0 <= yy < h:
            continue
        for dx in range(-r, r + 1):
            xx = xi + dx
            if not 0 <= xx < w:
                continue
            d2 = dx * dx + dy * dy
            val = int(v if d2 == 0 else v * 0.5 if d2 <= 1 else v * 0.22 if d2 <= 2 else v * 0.08)
            i = yy * w + xx
            if buf[i] < val:
                buf[i] = min(255, val)


def sky(seed, w, h, f, variant):
    key = (seed, w, h, f, variant)
    with SKY_LOCK:
        img = SKY.get(key)
        if img is not None:
            return img
        nw, nh = len(range(0, w, f)), len(range(0, h, f))
        buf = bytearray(hashlib.shake_256(b"sky%d-%d-%d" % (seed, f, variant)).digest(nw * nh).translate(NOISE_LUT))
        rng = random.Random(seed * 7919 + 13)
        for _ in range(int(380 * w * h / (W * H))):
            x, y, u = rng.uniform(0, w), rng.uniform(0, h), rng.random()
            v = 3 + 230 * u ** 7
            blob(buf, nw, nh, x / f, y / f, v, (2 if v > 110 else 1 if v > 9 else 0) if f == 1 else (1 if v > 60 and f < 4 else 0))
        if len(SKY) > 40:
            SKY.clear()
        img = SKY[key] = bytes(buf)
        return img


def obj_pos(o, g):
    pts = o.get("pts")
    if pts:
        if len(pts) == o["gend"] - o["gbeg"] + 1:
            p = pts[g - o["gbeg"]]
            return p[1], p[2]
        lo, hi = 0, len(pts) - 1
        while hi - lo > 1:
            m = (lo + hi) // 2
            if pts[m][0] <= g:
                lo = m
            else:
                hi = m
        a, b = pts[lo], pts[hi]
        k = max(0.0, min(1.0, (g - a[0]) / (b[0] - a[0]))) if b[0] > a[0] else 0.0
        return a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k
    k = (g - o["gbeg"]) / (o["gend"] - o["gbeg"]) if o["gend"] > o["gbeg"] else 0.0
    return o["xbeg"] + (o["xend"] - o["xbeg"]) * k, o["ybeg"] + (o["yend"] - o["ybeg"]) * k


def draw_objects(buf, nw, nh, f, objs, g):
    for o in objs:
        x, y = obj_pos(o, g)
        typ, dur = o["type"], max(1, o["gend"] - o["gbeg"])
        if typ in ("meteor", "missed"):   # a streak as long as the move during one frame, brighter in the middle of its life
            vx, vy = (o["xend"] - o["xbeg"]) / dur, (o["yend"] - o["ybeg"]) / dur
            a = math.sin(math.pi * (g - o["gbeg"] + 0.5) / (dur + 1))
            peak = 7 + 4 * a if typ == "missed" else 25 + (40 + 190 * hrand(o["tid"], o["gbeg"])) * a
            n = max(2, int(math.hypot(vx, vy) / f * 1.5))
            for i in range(n + 1):
                k = i / n - 0.5
                blob(buf, nw, nh, (x + vx * k) / f, (y + vy * k) / f, peak * (1 - 0.5 * abs(k)), 1 if f <= 2 else 0)
        elif typ == "star":
            blob(buf, nw, nh, x / f, y / f, 60 + 150 * hrand(o["tid"], 3), 2 if f == 1 else 1 if f == 2 else 0)
        elif typ == "plane":   # a steady light and a flash every second
            blob(buf, nw, nh, x / f, y / f, 255 if g % 25 < 3 else 14, 2 if f <= 2 else 1)
        elif typ == "satellite":
            blob(buf, nw, nh, x / f, y / f, 16, 1 if f <= 2 else 0)
        elif typ == "other":
            blob(buf, nw, nh, x / f, y / f, 30, 3 if f <= 2 else 1)
        else:   # noise
            blob(buf, nw, nh, x / f, y / f, 9, 0)


def to_display(img, q):
    """8-bit display image (digital gain, black / white levels, stretch) and its statistics, as server.to_display."""
    n = len(img)
    gain = max(0, min(4, int(q.get("gain", ["0"])[0])))
    auto, stretch = q.get("auto", ["1"])[0] == "1", q.get("stretch", ["linear"])[0]
    black, white = float(q.get("black", ["0"])[0]), float(q.get("white", ["255"])[0])
    glut = [min(255, v << gain) for v in range(256)]
    sample = sorted(glut[v] for v in img[::max(1, n // 20000)])
    p = lambda x: sample[min(len(sample) - 1, int(x * len(sample)))]
    stats = {"p01": p(0.01), "p50": p(0.5), "p99": p(0.99), "p999": p(0.999), "max": sample[-1],
             "saturated_pct": round(100.0 * sample.count(255) / len(sample), 3)}
    if auto:
        black, white = p(0.005), max(p(0.998), p(0.005) + 8)
    black, white = max(0, min(254, int(black))), max(1, min(255, int(white)))
    if white <= black:
        white = black + 1
    lut = []
    for v in range(256):
        x = min(1.0, max(0.0, (glut[v] - black) / (white - black)))
        if stretch == "sqrt":
            x = x ** 0.5
        elif stretch == "log":
            x = math.log10(1 + 99 * x) / 2
        lut.append(int(round(255 * x)))
    stats.update(black=black, white=white)
    return img.translate(bytes(lut)), stats, bytes(lut)


def png_gray8(w, h, data):
    raw = b"".join(b"\x00" + data[y * w:(y + 1) * w] for y in range(h))

    def chunk(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


def render(seed, w, h, objs, g, q, meta):
    f = max(1, min(8, int(q.get("scale", ["2"])[0])))
    t0 = time.perf_counter()
    base = sky(seed, w, h, f, (g * 7 + g // 3) % VARIANTS)
    nw, nh = len(range(0, w, f)), len(range(0, h, f))
    buf = bytearray(base)
    draw_objects(buf, nw, nh, f, objs, g)
    img, stats, lut = to_display(bytes(buf), q)
    meta.update(stats, scale=f)
    t1 = time.perf_counter()
    srv = meta.setdefault("srv", {"read": 0.3, "disk": 0.1})   # the time of each step, as the real server says it (read: made up, nothing is read)
    srv["image"] = round(1000 * (t1 - t0), 2)
    pk = q.get("pack", [""])[0]
    if pk in frames.PACKS and frames.np is not None:   # the compact form (deflate, zstd), made by the real planes_of
        meta.update(pack=pk, dw=nw, dh=nh)
        body = frames.planes_of(frames.np.frombuffer(bytes(buf), frames.np.uint8).reshape(nh, nw), lut, pk, srv)
    else:
        body = png_gray8(nw, nh, img)
    srv["pack"] = frames.ms_since(t1)
    return body, meta


# ------------------------------------------------------------------------------------------------------------------ #
# The world: nights, scenario, in-memory settings
# ------------------------------------------------------------------------------------------------------------------ #

class World:
    def __init__(self):
        self.lock = threading.RLock()
        self.t0 = time.time()
        self.scenario = "finished"
        self.problems, self.psince = False, None
        self.run = None        # the running night: {started, until, duration_min, end, end_planned, emulator, demo, ...}
        self.last = None       # (night, run dict) of the last night, shown when nothing runs
        self.live = None       # SimNight of the running (or last stopped) live night
        self.preview = None    # {start, end, pid, kind}
        self.cam_presets = {}  # {driver: {name: preset}}: the camera presets (campresets.py), in memory
        self.fmdt_paused = None
        self.fmdt_params = {"hyst_lo": "12", "hyst_hi": "22", "knn_d": "40", "trk_ddev": "7"}
        self.fmdt_live_opts, self.fmdt_applied = "", []
        self.user_presets = {}   # name -> preset made in Start (in memory)
        self.sound_settings = {"master": {"on": True, "volume": 0.84, "night_only": True, "repeat_min": 5},
                               "rows": {"meteor": {"on": True, "sound": "cucaracha", "volume": 0.8},
                                        "error": {"on": True, "sound": "alarm", "volume": 1.0},
                                        "warning": {"on": True, "sound": "warning", "volume": 0.6},
                                        "reminder": {"on": True, "sound": "bell", "volume": 0.6}}}
        self.sound_events, self.sound_acked, self.sound_playing_until = [], set(), 0
        self.machine = {
            "cpu": {"mode": "automatic", "max_khz": None, "kept": None},
            "cores": ("off", []),   # (mode, cores chosen)
            "timesource": {"mode": "gps", "servers": None},   # what the root program of the real machine would have set
            "prefs": {"bt_preferred": "AA:BB:CC:11:22:33", "auto_reconnect": True, "auto_output": True,
                      "order": ["bluetooth", "jack", "hdmi"], "keep_awake": True, "keep_awake_min": 5},
            "sinks": [
                {"id": 58, "name": "bluez_output.AA_BB_CC_11_22_33.1", "desc": "Demo Speaker", "kind": "bluetooth",
                 "state": "suspended", "default": True, "volume": 0.8, "muted": False, "codec": "sbc", "address": "AA:BB:CC:11:22:33"},
                {"id": 47, "name": "alsa_output.pci-0000_00_1f.3.analog-stereo", "desc": "Built-in Audio Analog Stereo", "kind": "jack",
                 "state": "suspended", "default": False, "volume": 0.6, "muted": False, "codec": None, "address": None},
                {"id": 49, "name": "alsa_output.pci-0000_00_1f.3.hdmi-stereo", "desc": "Built-in Audio Digital Stereo (HDMI)",
                 "kind": "hdmi", "state": "suspended", "default": False, "volume": 1.0, "muted": False, "codec": None, "address": None}],
            "devices": [
                {"mac": "AA:BB:CC:11:22:33", "name": "Demo Speaker", "icon": "audio-card", "paired": True, "trusted": True,
                 "connected": True, "rssi": None, "audio": True},
                {"mac": "AA:BB:CC:44:55:66", "name": "Demo Headphones", "icon": "audio-headphones", "paired": True, "trusted": True,
                 "connected": False, "rssi": None, "audio": True}],
            "indexer": {"enabled": False, "unit_state": "masked", "running": False, "cache_bytes": 48 * 1024 * 1024,
                        "cache": HOME + "/.cache/tracker3"},
            "job": {"busy": None, "started": None, "last": None}, "job_until": 0, "job_next": None,
            "events": [], "paused_until": 0}
        self.nights = {}       # folder -> SimNight (recorded nights + the live one)
        self.lib = DemoLibrary()
        self.build_nights()

    # --- recorded nights ------------------------------------------------------------------------------------------ #
    def build_nights(self):
        n13 = SimNight("2026-12-13", BASE + "/2026-12-13", 1797184193.501646, total=1120914, seg_frames=2958, seed=SEED)
        n13.generate(402, 1500, 2300, split=3)
        n12 = SimNight("2026-12-12", DISK2 + "/" + SUBDIR + "/2026-12-12", epoch(2026, 12, 12, 18, 15, 42.218904), total=731406, seed=SEED + 1, disk=DISK2)
        n12.generate(188, 500, 700)
        n12.ratio = 3.9            # compressed afterwards with tools/segz.py: the size shown is the one on disk
        nd = SimNight("2026-12-11", BASE + "/2026-12-11", epoch(2026, 12, 11, 20, 30, 2.004417),
                      kind="demo night", total=30000, seg_frames=3000, fps=DEMO_FPS, w=DW, h=DH, fmt="Mono8", seed=SEED + 2, sky=2)
        self.demo_loop(nd)
        nd.pauses = {4: 23 * 60 + 12.4}   # stopped and started again 23 minutes later: a hole on the timeline
        nd.gone = {7}                     # and a segment whose images were not kept, but for an event in its middle
        nd.kept = [[7 * nd.L + nd.L // 3, 7 * nd.L + nd.L // 2]]
        self.n13, self.n12, self.ndemo = n13, n12, nd
        self.nights = {n.folder: n for n in (n13, n12, nd)}
        self.last = (n13, self.run_of(n13))

    def demo_loop(self, nd):
        """A simulated night (the demo camera) plays the demo videos in a loop: FMDT finds their meteors at every pass."""
        T, out, mid = self.lib.total, [], 0
        for k in range(nd.fixed // T + 1):
            for t in self.lib.tracks(self.fmdt_params):
                gb, ge = k * T + t["gbeg"], k * T + t["gend"]
                if ge >= nd.fixed:
                    continue
                n = max(1, ge - gb)
                pts = [[gb + i, round(t["xbeg"] + (t["xend"] - t["xbeg"]) * i / n, 1), round(t["ybeg"] + (t["yend"] - t["ybeg"]) * i / n, 1)]
                       for i in range(ge - gb + 1)]
                raw = {"type": t["type"], "gbeg": gb, "gend": ge, "pts": pts if t["type"] != "star" else thin(pts, 40),
                       "smin": 8, "smax": 180 if t["type"] == "meteor" else 14}
                if t["type"] == "meteor":
                    mid += 1
                out.append(finish_track(raw, len(out) + 1, nd.launch, 1, mid if t["type"] == "meteor" else None))
        nd.tracks_all = sorted(out, key=lambda t: t["gbeg"])
        for t in nd.tracks_all:
            nd._index(t)
        nd.meteor_list = [t for t in nd.tracks_all if t["type"] == "meteor"]
        nd.clip_times = [nd.utc_of(t["gend"] + 50) for t in nd.meteor_list]

    def run_of(self, n):
        """The launch of a recorded night, as the dashboard state file remembers it."""
        end = n.start + n.fixed / n.fps
        return {"started": n.start - 3, "until": ut(end + 4, "%Y-%m-%dT%H:%M:00"), "duration_min": None, "emulator": False, "demo": False,
                "driver": "basler", "cam_id": "40000000", "camera_label": "acA1920-40um SN 40000000", "preset": SHIPPED_BASLER,
                "end": end, "end_planned": end + 4, "pixel_format": n.fmt, "free0": 3620.0 + n.fixed * 3456000 / 1e9,
                "console_log": "%s/console_%s.log" % (STATE_DIR, n.launch)}

    # --- scenario ------------------------------------------------------------------------------------------------- #
    def set_scenario(self, name, now=None):
        now = now or time.time()
        with self.lock:
            if name not in SCENARIOS:
                raise ValueError("unknown scenario %s (one of: %s)" % (name, ", ".join(SCENARIOS)))
            if self.live:
                self.nights.pop(self.live.folder, None)
            self.scenario, self.run, self.live, self.preview, self.fmdt_paused = name, None, None, None, None
            self.problems, self.psince, self.fmdt_applied, self.fmdt_live_opts = False, None, [], ""
            self.sound_acked = set()
            self.last = (self.n13, self.run_of(self.n13)) if name != "idle" else None
            if name in ("running", "problems"):
                end = math.floor((now + 4.3 * 3600) / 60) * 60
                self.start_run(now - 7800, ut(end, "%Y-%m-%dT%H:%M:%S"), None, free0=843.0 if name == "problems" else 3620.0)
                if name == "problems":
                    self.problems, self.psince = True, now - 12 * 60
                self.scenario = name

    def start_run(self, started, until, duration_min, name=None, emulator=False, demo=False, disk=DISK, free0=3620.0, pixfmt="Mono12p", base=None):
        name = name or default_day(started).strftime("%Y-%m-%d")
        base = base or "%s/%s" % (disk, SUBDIR)
        folder = "%s/%s" % (base, name)
        if folder in self.nights and not self.nights[folder].live:   # never replace a recorded sample night
            folder = "%s/%s" % (base, "20" if name != "20" else "21")
        if demo:   # the demo camera: the demo videos played as a camera
            n = SimNight(os.path.basename(folder), folder, started + 3, kind="demo night", seg_frames=3000, fps=DEMO_FPS, w=DW, h=DH,
                         fmt="Mono8", seed=SEED + 5, sky=2, disk=disk)
        else:
            n = SimNight(os.path.basename(folder), folder, started + 3, seed=SEED + 4, disk=disk, fmt=pixfmt)
        end = None
        if until:
            end = calendar.timegm(time.strptime(until, "%Y-%m-%dT%H:%M:%S"))
        elif duration_min:
            end = started + float(duration_min) * 60
        if self.live:
            self.nights.pop(self.live.folder, None)
        self.live = n
        self.nights[n.folder] = n
        self.run = {"started": started, "until": until, "duration_min": duration_min, "emulator": emulator or demo, "demo": demo,
                    "end": end, "end_planned": end, "pixel_format": n.fmt, "free0": free0, "pid": 41200 + int(started) % 500,
                    "console_log": "%s/console_%s.log" % (STATE_DIR, n.launch), "stop_at": None,
                    "driver": "demo" if demo else "basler", "cam_id": "emulator" if emulator else "40000000",
                    "camera_label": "Demo camera SN geminids_2025" if demo else "pylon camera emulator" if emulator else "acA1920-40um SN 40000000",
                    "preset": "fmdt_demo_videos" if demo else SHIPPED_BASLER, "restart_after_reboot": True}
        self.last = (n, self.run)
        self.scenario = "problems" if self.problems else "running"
        return n

    def tick(self, now):
        """Things that end by themselves: the night (planned end, or a few seconds after Stop), the preview, jobs."""
        with self.lock:
            r = self.run
            if r:
                t = r["stop_at"] if r.get("stop_at") and now >= r["stop_at"] else (r["end"] if r.get("end") and now >= r["end"] else None)
                if t is not None:
                    self.live.end = t
                    r["ended"] = t
                    self.run, self.problems, self.fmdt_paused, self.scenario = None, False, None, "finished"
            if self.preview and now >= self.preview["end"]:
                self.preview = None
            m = self.machine
            if m["job"]["busy"] and now >= m["job_until"]:
                last = m["job_next"] or {"label": m["job"]["busy"], "ok": True, "msg": ""}
                m["job"] = {"busy": None, "started": m["job"]["started"], "last": dict(last, t=now)}
                self.machine_event(("✔ " if last["ok"] else "✘ ") + last["label"] + (": " + last["msg"] if last["msg"] else ""), now)

    def machine_event(self, msg, now):
        self.machine["events"] = (self.machine["events"] + [{"t": now, "msg": msg}])[-20:]


WORLD = None


# ------------------------------------------------------------------------------------------------------------------ #
# Acquisition counters of a night (one status line every 10 s), from the clock
# ------------------------------------------------------------------------------------------------------------------ #

class Acq:
    """Counters of acquisition.log for a launch: line k is written at started + 10 (k + 1) seconds."""
    POOL = 512

    def __init__(self, night, run, now, psince=None, paused=None):
        self.n, self.run, self.ps, self.paused = night, run, psince, paused
        self.t0 = night.start
        self.end = run.get("ended") or (run["end"] if not night.live else None) or (night.end if night.live else None)
        self.rate = GB_PER_HOUR.get(night.fmt, 308) if night.kind == "night" else 80 * 3.6
        stop = min(now, self.end) if self.end else now
        self.count = max(0, int((stop - self.t0) / STATUS_PERIOD_S))

    def line(self, k):
        t = self.t0 + STATUS_PERIOD_S * (k + 1)
        el, n = t - self.t0, self.n
        grabbed = int(el * n.fps)
        pe = max(0.0, t - self.ps) if self.ps else 0.0   # seconds of trouble so far
        dropped, gaps, err = int(pe * 0.8), int(pe / 100) * 3, int(pe / 240)
        off = bool(self.paused and t >= self.paused)
        return {"t": float(int(t)), "raw_disabled": False, "fmdt": "OFF" if off else "on", "black_auto": True,
                "noise": round(2.05 + 0.25 * hrand(k, 11) + 0.2 * math.sin(k / 400.0), 2), "grabbed": grabbed, "gaps": gaps, "err": err,
                "overflow": 0, "written": max(0, grabbed - 2 - int(3 * hrand(k, 5))), "pool_free": self.POOL - int((60 if pe else 3) * hrand(k, 7)) - (180 if pe else 0),
                "pool": self.POOL, "sent": grabbed - dropped, "dropped": dropped, "queue": int((9 if pe else 2) * hrand(k, 9)),
                "black": 37 + int(2 * hrand(k // 30, 13)), "disk_fps": round(n.fps + 0.04 * (hrand(k, 17) - 0.5), 2),
                "free_gb": round(self.run["free0"] - self.rate * el / 3600.0, 1)}

    def history(self, max_points=600):
        m = self.count - 1
        if m <= 0:
            return []
        idx = range(1, self.count) if m <= max_points else [1 + int(i * m / max_points) for i in range(max_points)]
        pts = []
        for k in idx:
            a, b = self.line(k - 1), self.line(k)
            pts.append({"t": b["t"], "grab_fps": round((b["grabbed"] - a["grabbed"]) / STATUS_PERIOD_S, 2), "disk_fps": b["disk_fps"],
                        "free_gb": b["free_gb"], "pool_used": round(100.0 * (1 - b["pool_free"] / b["pool"]), 1),
                        "dropped": b["dropped"] - a["dropped"], "gaps": b["gaps"] - a["gaps"], "queue": b["queue"], "black": b["black"],
                        "noise": b["noise"]})
        return pts

    def delta(self, key, seconds):
        if not self.count:
            return 0
        k0 = max(0, self.count - 1 - int(seconds / STATUS_PERIOD_S))
        return self.line(self.count - 1)[key] - self.line(k0)[key]

    def text(self, k):
        s = self.line(k)
        return ("[%s] grabbed=%d gaps=%d err=%d overflow=%d | disk: written=%d (%.2f fps) free=%.1fGB pool_free=%d/%d | fmdt: %s "
                "sent=%d dropped=%d queue=%d black=%d(auto) noise=%.2f" % (iso(s["t"]), s["grabbed"], s["gaps"], s["err"], s["overflow"],
                                                                         s["written"], s["disk_fps"], s["free_gb"], s["pool_free"],
                                                                         s["pool"], s["fmdt"], s["sent"], s["dropped"], s["queue"],
                                                                         s["black"], s["noise"]))

    def messages(self):
        n, t = self.n, self.t0
        cam = "acA2040-55um" if n.kind == "demo night" else "acA1920-40um"
        ms = [(t - 2, "(II) camera %s SN 40000000 opened" % cam),
              (t - 2, self.camera_settings()),
              (t - 1, "(II) allocating RAM pool: %d frames of %d bytes (%.1f GB)" % (self.POOL, n.frame_bytes(), self.POOL * n.frame_bytes() / 1e9)),
              (t, "(II) FMDT connected on /run/user/1000/fmdt_meteor.fifo (session 1)"),
              (t + 1, "(II) FMDT auto black level: median=37 noise=2.1 -> black=37")]
        if self.ps:
            ms += [(self.ps + 5, "(WW) no frame for 2 s"),
                   (self.ps + 400, "(EE) grab failed: The buffer was incompletely grabbed (0xE1000014)")]
        if self.end:
            ms.append((self.end, "(II) stopping, flushing queues..."))
        return ms

    def camera_settings(self):
        n = self.n
        return ("(II) camera settings: %s SN 40000000 | %dx%d %s | exposure=40000.0 us (auto Off) | gain=%s (auto Off) | gamma=1.0 "
                "| fps=25.0 (resulting %.5f)" % ("acA2040-55um" if n.kind == "demo night" else "acA1920-40um", n.w, n.h, n.fmt,
                                                 "0.0" if n.kind == "demo night" else "36.0", n.fps))

    def summary(self):
        if not self.end or not self.count:
            return None
        s, el = self.line(self.count - 1), self.end - self.t0
        g = int(el * self.n.fps)
        return ("\n========================================\nACQUISITION SUMMARY\n----------------------------------------\n"
                "Duration:             %.2f s\nFrames grabbed:       %d (%.2f fps)\nCamera gaps (BlockID):%d\nGrab errors:          %d\n"
                "RAM pool overflows:   0\nFrames written:       %d (%.2f GB)\nFrames not written:   0\nCamera reconnections: 0\n"
                "FMDT frames sent:     %d\nFMDT frames dropped:  %d (FMDT too slow)\nFMDT frames offline:  0 (no FMDT reader)\n"
                "========================================\n" % (el, g, g / el, s["gaps"], s["err"], g, g * self.n.frame_bytes() / 1e9,
                                                                g - s["dropped"], s["dropped"]))


# ------------------------------------------------------------------------------------------------------------------ #
# /api/status
# ------------------------------------------------------------------------------------------------------------------ #

def disks(w, now, acq=None):
    """The disks holding a writable folder of the nights, as the Monitor shows them, and the mount of the night."""
    df = next((f for f in STOR["folders"] if f["default"] and f["write"]), None)
    cur = (w.last[0].disk if w.last else None) or ((stor_mount_of(df["disk"]) if df["disk"] else HOME) if df else None) or DISK
    free = stor_free(w, now, acq)
    out, seen = [], set()
    for f in stor_folders(w, now, acq):
        if not f["write"]:
            continue
        if f["state"] == "ok":
            at = f["at"] if f["disk"] else HOME   # a folder that is on no external disk is on the internal one
            if at in seen:
                continue
            seen.add(at)
            out.append({"mount": at, "name": f["label"] if f["disk"] else "Internal", "mounted": True, "fs": "exfat" if f["disk"] else "ext4",
                        "ro": False, "free_gb": free.get(at), "total_gb": f["total_gb"], "internal": not f["disk"]})
        else:
            out.append({"mount": f["name"], "name": f["label"], "mounted": False, "free_gb": None, "state": f["state"]})
    return out, cur


# ---- the disks and the folders of the nights (Machine > Disks and folders), as meteorlink/campaign/disks.py ----
SDISKS = {   # uuid -> a simulated external file system
    "5E2C-91A0": {"label": "ExtremePro", "dev": "/dev/sda1", "fs": "exfat", "size_gb": 7681.4, "at": DISK},
    "7A1F-0C33": {"label": "HDD Backup", "dev": "/dev/sdb1", "fs": "exfat", "size_gb": 16000.9, "at": DISK2},
    "3C9D-55E1": {"label": "KINGSTON", "dev": "/dev/sdc1", "fs": "vfat", "size_gb": 31.9, "at": "/demo/media/KINGSTON"},
}
STOR = {"mounted": {"5E2C-91A0", "7A1F-0C33"}, "held": set(), "made": set(), "last": {},
        "folders": [{"disk": "5E2C-91A0", "path": SUBDIR, "write": True, "default": True},
                    {"disk": "7A1F-0C33", "path": SUBDIR, "write": True, "default": False}],
        "cut": {"3C9D-55E1"},   # not properly unmounted: mounted read-only
        "disks": [{"uuid": "5E2C-91A0", "label": "ExtremePro", "automount": True},
                  {"uuid": "7A1F-0C33", "label": "HDD Backup", "automount": True}]}
CONFIG_FILE = HOME + "/.config/meteorlink/campaign.toml"


def stor_key(f):
    return "%s:%s" % (f["disk"], f["path"]) if f["disk"] else f["path"]


def stor_mount_of(uuid):
    return SDISKS[uuid]["at"] if uuid in SDISKS and uuid in STOR["mounted"] else None


def stor_free(w, now, acq=None):
    free = {DISK: 3620.0, DISK2: 12950.0, "/demo/media/KINGSTON": 28.4, HOME: 17.6 if w.scenario == "finished" else 61.3}
    if acq and acq.count and acq.n.live:
        free[acq.n.disk] = acq.line(acq.count - 1)["free_gb"]
    elif w.live and not w.run and w.last and w.last[0] is w.live:   # the night that was stopped: its data stays on the disk
        free[w.live.disk] = w.last[1]["free0"] - w.live.total(now) * w.live.frame_bytes() / 1e9
    return free


def stor_dirs(w):
    """Every folder of the simulated machine: those of the nights and their parents, the home folder, the ones made."""
    s = {HOME + "/Videos", HOME + "/workspace/meteorlink", HOME + "/workspace/fmdt", HOME + "/workspace/mission/output"}
    s |= {n.folder for n in w.nights.values() if any(n.folder.startswith(stor_mount_of(u) or "\0") for u in SDISKS)}
    s |= {stor_mount_of(u) for u in SDISKS if stor_mount_of(u)}
    s |= {d for d in STOR["made"] if any(d.startswith((stor_mount_of(u) or "\0") + "/") for u in SDISKS) or d.startswith(HOME + "/")}
    for f in STOR["folders"]:
        m = stor_mount_of(f["disk"]) if f["disk"] else ""
        if m or not f["disk"]:
            s.add((m + "/" + f["path"]).rstrip("/") if f["disk"] else f["path"])
    out = set()
    for d in s:
        while d and d != "/":
            out.add(d)
            d = os.path.dirname(d)
    return out


def stor_folders(w, now, acq=None):
    free = stor_free(w, now, acq)
    res = []
    for f in STOR["folders"]:
        d = SDISKS.get(f["disk"]) if f["disk"] else None
        at = stor_mount_of(f["disk"]) if f["disk"] else os.path.dirname(f["path"])
        if f["disk"]:
            path = (at + "/" + f["path"]).rstrip("/") if at else None
            state = "ok" if at else "not mounted"
            label, name = d["label"], (d["label"] + "/" + f["path"]).rstrip("/")
        else:
            path, state, label, name = f["path"], "ok", "", f["path"]
        if path and path not in stor_dirs(w):
            state = "missing"
        nights = len({n.folder for n in w.nights.values() if path and os.path.dirname(n.folder) == path})
        root = at if f["disk"] else HOME
        res.append({"key": stor_key(f), "path": path, "name": name, "disk": f["disk"], "label": label, "write": f["write"],
                    "default": f["default"], "state": state, "free_gb": free.get(root) if state == "ok" else None,
                    "total_gb": (d or {}).get("size_gb", 467.9) if state == "ok" else None, "nights": nights + len(
                        [m for m in STOR["made"] if path and os.path.dirname(m) == path]) if state == "ok" else 0,
                    "source": "file", "at": at})
    return res


def stor_default(w=None, now=None):
    if w is None:
        f = next((f for f in STOR["folders"] if f["default"] and f["write"]), None)
        return {"at": stor_mount_of(f["disk"])} if f and f["disk"] else None
    ok = [f for f in stor_folders(w, now) if f["write"] and f["state"] == "ok"]
    return next((f for f in ok if f["default"]), ok[0] if ok else None)


def stor_disks(w, now):
    free = stor_free(w, now)
    known = {d["uuid"]: d for d in STOR["disks"]}
    out = []
    for u, d in SDISKS.items():
        at = stor_mount_of(u)
        k = known.get(u)
        out.append({"uuid": u, "label": d["label"], "dev": d["dev"], "fs": d["fs"], "size_gb": d["size_gb"], "mount": at, "ro": False,
                    "mount_ro": bool(at) and u in STOR["cut"], "unclean": bool(at) and u in STOR["cut"],
                    "present": True, "known": bool(k), "automount": bool(k and k["automount"]), "held": u in STOR["held"],
                    "folders": sum(1 for f in STOR["folders"] if f["disk"] == u), "free_gb": free.get(at) if at else None,
                    "total_gb": d["size_gb"] if at else None, "last": STOR["last"].get(u)})
    return out


def storage_get(w, now):
    return {"disks": stor_disks(w, now), "folders": stor_folders(w, now), "config": CONFIG_FILE, "config_error": None,
            "cli": None, "lsblk": True, "time_zone": STOR.get("tz", SITE_TZ), "time_zone_used": STOR.get("tz") or SITE_TZ,
            "night_today": default_day(now).strftime("%Y-%m-%d")}


def stor_timezone(w, now, p):
    """The time zone of the site: only the name is kept (the simulation names its nights in Europe/Paris)."""
    tz = str(p.get("tz") or "").strip()
    if tz:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError):
            return 400, {"error": "unknown time zone: %s" % tz}
    STOR["tz"] = tz
    return 200, {"ok": True, "night_today": default_day(now).strftime("%Y-%m-%d")}


def stor_mount(w, now, p):
    u = str(p.get("uuid") or "")
    if u not in SDISKS:
        return 404, {"error": "no external disk with this UUID is plugged in"}
    if p.get("write") is True:
        STOR["cut"].discard(u)
    elif u in STOR["mounted"]:
        return 200, {"ok": True, "output": "%s is already mounted on %s" % (SDISKS[u]["label"], SDISKS[u]["at"])}
    STOR["mounted"].add(u)
    STOR["held"].discard(u)
    out = "Mounted %s at %s" % (SDISKS[u]["dev"], SDISKS[u]["at"])
    STOR["last"][u] = {"t": now, "ok": True, "msg": out}
    return 200, {"ok": True, "output": out}


def stor_unmount(w, now, p):
    u = str(p.get("uuid") or "")
    if u not in STOR["mounted"]:
        return 404, {"error": "this disk is not mounted"}
    if w.run and w.live and w.live.disk == SDISKS[u]["at"]:
        return 409, {"error": "the night running records on this disk: stop it first"}
    STOR["mounted"].discard(u)
    STOR["held"].add(u)
    STOR["last"][u] = {"t": now, "ok": True, "msg": "Unmounted %s." % SDISKS[u]["dev"]}
    return 200, {"ok": True, "output": "Unmounted %s." % SDISKS[u]["dev"]}


def stor_mount_known(w, now, p):
    todo = [d["uuid"] for d in STOR["disks"] if d["uuid"] in SDISKS and d["uuid"] not in STOR["mounted"]]
    if not STOR["disks"]:
        return 404, {"error": "no disk is known yet: add one in Machine, Disks and folders"}
    if not todo:
        return 200, {"ok": True, "output": "every known disk plugged in is already mounted"}
    return 200, {"ok": True, "output": "\n".join("%s: %s" % (SDISKS[u]["label"], stor_mount(w, now, {"uuid": u})[1]["output"]) for u in todo)}


def stor_disk(w, now, p):
    u = str(p.get("uuid") or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}", u):
        return 400, {"error": "bad UUID"}
    k = next((d for d in STOR["disks"] if d["uuid"] == u), None)
    if p.get("forget"):
        if any(f["disk"] == u for f in STOR["folders"]):
            return 409, {"error": "folders of the nights are on this disk: remove them first"}
        STOR["disks"] = [d for d in STOR["disks"] if d["uuid"] != u]
        return 200, {"ok": True}
    if not k:
        if u not in SDISKS:
            return 404, {"error": "no external disk with this UUID is plugged in"}
        k = {"uuid": u, "label": SDISKS[u]["label"], "automount": False}
        STOR["disks"].append(k)
    k["automount"] = p.get("automount") is True
    return 200, {"ok": True}


def stor_folder(w, now, p):
    act, F = p.get("action"), STOR["folders"]
    if act == "add":
        path = os.path.normpath(str(p.get("path") or "/x/"))
        if not path.startswith("/"):
            return 400, {"error": "an absolute path is expected"}
        if path not in stor_dirs(w):
            return 404, {"error": "%s is not a folder" % path}
        u = next((u for u in SDISKS if stor_mount_of(u) and (path == stor_mount_of(u) or path.startswith(stor_mount_of(u) + "/"))), None)
        disk, sub = (u, path[len(stor_mount_of(u)):].strip("/")) if u else ("", path)
        if any(stor_key(f) == stor_key({"disk": disk, "path": sub}) for f in F):
            return 409, {"error": "this folder is already in the list"}
        writable = bool(u) or path.startswith(HOME + "/")
        F.append({"disk": disk, "path": sub, "write": writable, "default": writable and not any(f["default"] and f["write"] for f in F)})
        if u and not any(d["uuid"] == u for d in STOR["disks"]):
            STOR["disks"].append({"uuid": u, "label": SDISKS[u]["label"], "automount": True})
        return 200, {"ok": True, "key": stor_key(F[-1])}
    f = next((x for x in F if stor_key(x) == str(p.get("key") or "")), None)
    if not f:
        return 404, {"error": "no such folder in the list"}
    if act == "remove":
        now_f = next((x for x in stor_folders(w, now) if x["key"] == stor_key(f)), {})
        if w.run and w.live and now_f.get("path") and w.live.folder.startswith(now_f["path"] + "/"):
            return 409, {"error": "the night running records in this folder: stop it first"}
        F.remove(f)
    elif act == "write":
        f["write"] = p.get("value") is True
        if not f["write"]:
            f["default"] = False
    elif act == "default":
        if not f["write"]:
            return 409, {"error": "Start records only in a folder it may write: tick “write” first"}
        for x in F:
            x["default"] = x is f
    else:
        return 400, {"error": "action: add, remove, write or default"}
    if not any(x["default"] for x in F):
        nxt = next((x for x in F if x["write"]), None)
        if nxt:
            nxt["default"] = True
    return 200, {"ok": True}


def stor_browse(w, now, p):
    roots = [{"path": HOME, "name": "Home folder"}] + \
        [{"path": stor_mount_of(u), "name": "%s (external disk)" % SDISKS[u]["label"]} for u in SDISKS if stor_mount_of(u)] + \
        [{"path": "/", "name": "Whole machine"}]
    path = str(p.get("path") or "")
    if not path:
        return 200, {"path": None, "roots": roots}
    path = os.path.normpath(path)
    dirs = stor_dirs(w)
    if path != "/" and path not in dirs:
        return 404, {"error": "%s cannot be read: No such file or directory" % path}
    names = sorted({d[len(path):].strip("/").split("/")[0] for d in dirs if d.startswith(path.rstrip("/") + "/")}, key=str.lower)
    u = next((u for u in SDISKS if stor_mount_of(u) and (path == stor_mount_of(u) or path.startswith(stor_mount_of(u) + "/"))), None)
    free = stor_free(w, now)
    return 200, {"path": path, "parent": os.path.dirname(path) if path != "/" else None, "roots": roots, "dirs": names, "more": 0,
                 "writable": bool(u) or path.startswith(HOME), "disk": SDISKS[u]["label"] if u else None,
                 "free_gb": free.get(stor_mount_of(u)) if u else free[HOME], "total_gb": SDISKS[u]["size_gb"] if u else 467.9}


def stor_mkdir(w, now, p):
    path, name = os.path.normpath(str(p.get("path") or "")), str(p.get("name") or "").strip()
    if not path.startswith("/") or not name or "/" in name or name in (".", "..") or re.search(r"[\x00-\x1f\x7f]", name):
        return 400, {"error": "a name without a slash is expected"}
    new = path.rstrip("/") + "/" + name
    if new in stor_dirs(w):
        return 409, {"error": "%s already exists" % new}
    if not stor_browse(w, now, {"path": path})[1].get("writable"):
        return 403, {"error": "%s cannot be made: Permission denied" % new}
    STOR["made"].add(new)
    return 200, {"ok": True, "path": new}


UBUNTU_NTP = ["1.ntp.ubuntu.com", "2.ntp.ubuntu.com", "3.ntp.ubuntu.com", "4.ntp.ubuntu.com", "ntp-bootstrap.ubuntu.com"]
UBUNTU_NTP_IP = ["185.125.190.122", "185.125.190.123", "91.189.91.112"]


def cpu_state(w, now):
    """Same answer as meteorlink.machine.cpu.state(), for a small PC."""
    c, top = w.machine["cpu"], 5100000
    limit = c["max_khz"] or top
    cur = [limit, limit] if c["mode"] == "performance" else [min(limit, 1200000), min(limit, 1700000 + int(now) % 7 * 300000)]
    return {"model": "Simulated Processor 8-Core", "cores": 16, "temp_c": 58.0 if c["mode"] == "performance" else 49.0, "available": True,
            "can_change": True, "why_not": "", "mode": c["mode"], "governors": ["performance" if c["mode"] == "performance" else "powersave"],
            "drivers": ["amd-pstate-epp"], "cur_khz": cur, "min_khz": 400000, "max_khz": top, "limit_khz": limit,
            "freqs": list(range(400000, top + 1, 100000)), "kept": c["kept"], "night": bool(w.run), "nights": bool(c.get("nights"))}


def cpu_change(w, now, p):
    st, khz = cpu_state(w, now), p.get("max_khz")
    if p.get("mode") not in ("automatic", "performance", "nights") or khz is not None and khz not in st["freqs"]:
        return 400, {"error": "mode: automatic, performance or nights; max_khz: null or one of the frequencies offered"}
    if st["night"] and (p["mode"] == "automatic" or khz is not None):
        return 409, {"error": "a night is running: the processor is not slowed down during a night"}
    mode = ("performance" if st["night"] else "automatic") if p["mode"] == "nights" else p["mode"]   # (as cpu.change: the mode of now)
    w.machine["cpu"] = {"mode": mode, "max_khz": khz, "kept": {"mode": mode, "max_khz": khz}, "nights": p["mode"] == "nights"}
    return 200, cpu_state(w, now)


def cores_state(w, now):
    """Same answer as meteorlink.machine.cores.state(), for a PC with 8 cores of two processors each."""
    mode, chosen = w.machine["cores"]
    auto = [7, 6, 5, 4, 3, 2]
    return {"cores": [{"id": i, "cpus": [i, i + 8], "slow": False} for i in range(8)], "mode": mode, "chosen": chosen, "most": 6,
            "why_not": "", "next": {"off": [], "automatic": auto, "manual": chosen}[mode], "automatic": auto,
            "used": [{"id": 7, "cpus": [7, 15], "camera": "cam1"}] if w.run and mode != "off" else []}


def cores_change(w, now, p):
    mode, ids = p.get("mode"), p.get("cores") or []
    if mode not in ("off", "automatic", "manual") or any(i not in range(8) for i in ids) or mode == "manual" and not 1 <= len(ids) <= 6:
        return 400, {"error": "mode: off, automatic or manual, with 1 to 6 cores"}
    w.machine["cores"] = (mode, ids if mode == "manual" else [])
    return 200, cores_state(w, now)


def manual_demo(w):
    """The clock of the demo machine when it is set by hand: off, what it says minus the real time (everything else in
    the demo runs on the real time); note, as meteorlink.machine.timesource.read_note() gives it; boot and started name
    this run of the machine (/api/_demo/powercut starts another one, with a clock that went back)."""
    return w.machine.setdefault("clock", {"off": 0.0, "note": {}, "boot": "demo-1", "started": time.time() - 9 * 86400, "stale": -1.0})


def manual_clock_demo(w, now):
    """meteorlink.machine.timesource.manual_clock() of the demo machine, without "lose"."""
    mk = manual_demo(w)
    clock = timesource.manual_clock(w.machine["timesource"]["mode"], mk["note"], now=now + mk["off"], boot=mk["boot"], uptime=now - mk["started"], rtc=True)
    if clock.pop("lose"):   # (what the watch of the real dashboard writes: wrong until the clock is set again)
        mk["note"]["lost"] = clock["why"]
    return clock


def timesource_state(w, now):
    """Same answer as meteorlink.machine.timesource.state(); in the problem scenario the GPS is lost."""
    ts, bad, mk = w.machine["timesource"], w.problems, manual_demo(w)
    manual = ts["mode"] == "manual"
    names = ts["servers"] or UBUNTU_NTP_IP
    if manual:
        followed = None   # every source is only watched: what they measure is how far the clock set by hand is
    elif ts["mode"] == "internet":
        followed = {"kind": "ntp", "name": names[0]}
    else:
        followed = {"kind": "ntp", "name": "10.42.0.1"} if bad else {"kind": "gps", "name": "GPS"}
    ntp = []
    for i, n in enumerate(names):
        st = "*" if followed and followed["name"] == n else "+" if ts["mode"] == "internet" else "?"
        ntp.append({"kind": "ntp", "name": n, "state": st, "state_text": timesource.STATES[st], "stratum": 2, "reach": 255,
                    "reachable": True, "last_rx_s": 40 + 7 * i, "offset_s": (mk["off"] if manual else 0.0) - 0.00191 - 0.0003 * i, "error_s": 0.0054 + 0.002 * i})
    running = bool(w.run)
    clock = manual_clock_demo(w, now)
    seen = {k: ntp[0][k] for k in ("name", "kind", "offset_s", "error_s")} if manual else None   # the best source that is only watched
    why_set = None if manual else timesource.NOT_MANUAL
    if running:
        why_set = "a night is running: the clock is not set during a night"
    return {"mode": ts["mode"], "ubuntu": ts["servers"] is None, "ubuntu_there": True, "servers": ts["servers"] or [],
            "ubuntu_servers": UBUNTU_NTP, "dhcp": [{"name": "172.20.10.1", "selectable": not ts.get("dhcp_watched")}], "dhcp_selectable": not ts.get("dhcp_watched"), "chrony": True, "helper": True, "can_change": not running,
            "why_not": "a night is running: the time source is not changed during a night" if running else None,
            "helper_level": timesource.NEEDS, "helper_old": False, "can_set": why_set is None, "why_not_set": why_set,
            "rtc_kept": True, "chrony_conf": "/etc/chrony/chrony.conf",
            "clock": dict(clock, rtc=True, battery=False, rtc_set={"ok": True if mk["note"] else None, "error": None},
                          history=mk["note"].get("history", []), watched=seen, far=timesource.far_off(seen), far_s=timesource.WATCH_OFF_S),
            "gps": {"configured": True, "reachable": not bad, "offset_s": None if bad else (mk["off"] if manual else 0.0) + 0.000012, "error_s": None if bad else 0.1,
                    "state": "?" if bad or ts["mode"] != "gps" else "*"},
            "internet": {"reachable": len(ntp), "sources": ntp, "best_error_s": min(s["error_s"] for s in ntp)},
            "followed": followed}


def timesource_change(w, now, p):
    if p.get("mode") not in ("gps", "internet", "manual"):
        return 400, {"error": "mode: gps, internet or manual"}
    try:
        servers = timesource.check_servers(p.get("servers"))
    except ValueError as e:
        return 400, {"error": str(e)}
    if w.run:
        return 409, {"error": "a night is running: the time source is not changed during a night"}
    before, mk = timesource_state(w, now), manual_demo(w)
    if p["mode"] == "manual" and before["mode"] != "manual":   # chrony was synchronized: the clock is noted as set by it, now
        entry = {"at": now + mk["off"], "by": "chrony", "source": before["followed"]["name"], "moved_s": None, "uncertainty_s": 0.0061, "boot": mk["boot"]}
        mk["note"] = timesource.new_setting(mk["note"], entry, True)
    elif p["mode"] != "manual" and before["mode"] == "manual":   # a source is followed again: what was set by hand is over
        if mk["note"]:
            mk["note"]["lost"] = timesource.LEFT_MANUAL
        mk["off"] = 0.0
    mk["stale"] = time.monotonic()
    w.machine["timesource"] = {"mode": p["mode"], "servers": servers, "dhcp_watched": True}   # (written before the install step: selectable)
    return 200, dict(timesource_state(w, now), changed=["etc/chrony/conf.d/gps.conf"], restarted=True)


def machine_clock(w, now):
    """GET /api/machine/clock, as meteorlink.machine.timesource.clock_now()."""
    return {"utc": now + manual_demo(w)["off"], "token": "demo:%r" % time.monotonic()}


def machine_clock_set(w, now, p):
    """POST /api/machine/clock, with the refusals of meteorlink.machine.timesource.set_clock() that a page can meet."""
    off, unc, mk = p.get("offset_s"), p.get("uncertainty_s"), manual_demo(w)
    if not timesource._num(off) or abs(off) >= 5e9:
        return 400, {"error": "offset_s: a number of seconds"}
    if not timesource._num(unc) or not 0 <= unc <= timesource.MAX_UNCERTAINTY_S:
        return 400, {"error": "uncertainty_s: 0 to %d s (the machine answers this page too slowly to measure its clock: measure again)" % timesource.MAX_UNCERTAINTY_S}
    nonce, _, mono = p["token"].partition(":") if isinstance(p.get("token"), str) else ("", "", "")
    try:
        mono = float(mono)
    except ValueError:
        mono = None
    if p.get("by") not in ("device", "typed") or not nonce or mono is None:
        return 400, {"error": "by: device or typed; token: the one of /api/machine/clock"}
    if nonce != "demo" or not 0 <= time.monotonic() - mono <= timesource.MEASURE_MAX_S:
        return 409, {"error": "this measure of the clock is too old, or from before a restart of the dashboard: measure again"}
    if mono <= mk["stale"]:
        return 409, {"error": "the clock was set, or its source changed, after this measure: measure again"}
    st = timesource_state(w, now)
    if not st["can_set"]:
        return 409, {"error": st["why_not_set"]}
    mk["off"] += off
    mk["stale"] = time.monotonic()
    entry = {"at": now + mk["off"], "by": p["by"], "moved_s": off, "uncertainty_s": unc, "boot": mk["boot"]}
    mk["note"] = timesource.new_setting(mk["note"], entry, True)
    return 200, dict(timesource_state(w, now), moved_s=off, rtc=True, rtc_error=None)


def demo_powercut(w, now):
    """/api/_demo/powercut: the demo machine lost its power and has no battery for its clock: it starts again with a
    clock that is behind (2 h 17 min 05 s), as a Raspberry Pi does. A source that is followed corrects it at once; set
    by hand (manual mode), the clock is to be set again."""
    mk, manual = manual_demo(w), w.machine["timesource"]["mode"] == "manual"
    if manual and mk["note"] and not mk["note"].get("lost"):   # what the watch of the real dashboard noted before the cut
        mk["note"]["seen"] = {"at": now + mk["off"], "boot": mk["boot"]}
    mk.update(off=mk["off"] - 8225.0 if manual else 0.0, boot="demo-%d" % (int(mk["boot"].split("-")[1]) + 1), started=now - 95,
              stale=time.monotonic())
    return {"ok": True, "clock_behind_s": -mk["off"], "mode": w.machine["timesource"]["mode"]}


def clock_state(w, now=None):
    """Same answer as meteorlink.campaign.checks.check_clock()."""
    if w.machine["timesource"]["mode"] == "manual":   # chrony follows nothing and says so (what the real one answers)
        now = time.time() if now is None else now
        hand, off = manual_clock_demo(w, now), manual_demo(w)["off"]
        seen = {"name": (w.machine["timesource"]["servers"] or UBUNTU_NTP_IP)[0], "kind": "ntp", "offset_s": off - 0.00191, "error_s": 0.0054}
        hand.update(old=bool(hand["valid"] and hand["age_s"] > timesource.OLD_S), watched=seen, far=timesource.far_off(seen), rtc=True, battery=False)
        tracking = ("Reference ID    : 00000000 ()\nStratum         : 0\nRef time (UTC)  : Thu Jan 01 00:00:00 1970\n"
                    "System time     : 0.000000000 seconds fast of NTP time\nLast offset     : +0.000000000 seconds\n"
                    "RMS offset      : 0.000000000 seconds\nFrequency       : 4.217 ppm slow\nResidual freq   : +0.000 ppm\n"
                    "Skew            : 0.000 ppm\nRoot delay      : 1.000000000 seconds\nRoot dispersion : 1.000000000 seconds\n"
                    "Update interval : 0.0 seconds\nLeap status     : Not synchronised")
        sources = ("MS Name/IP address         Stratum Poll Reach LastRx Last sample\n"
                   "===============================================================================\n"
                   "#? GPS                           0   4   377    13    +12us[  +15us] +/-   18us\n"
                   "^? 10.42.0.1                     2   6   377    41   +310us[ +322us] +/-   14ms")
        return {"ok": False, "good": hand["valid"], "by": "manual" if hand["valid"] else None, "why": hand["why"], "manual": hand,
                "available": True, "installed": True, "system_sync": None, "leap": "Not synchronised", "reference": "00000000 ()", "stratum": "0", "offset_s": 0.0,
                "selected_source": None, "gps_selected": False, "tracking": tracking, "sources": sources, "chosen": "manual", "follows_choice": None,
                "rtc_kept": True, "chrony_conf": "/etc/chrony/chrony.conf"}
    bad = w.problems or w.machine["timesource"]["mode"] == "internet"
    tracking = ("Reference ID    : %s\nStratum         : %d\nRef time (UTC)  : %s\nSystem time     : 0.000012431 seconds fast of NTP time\n"
                "Last offset     : +0.000003112 seconds\nRMS offset      : 0.000021874 seconds\nFrequency       : 4.217 ppm slow\n"
                "Residual freq   : +0.001 ppm\nSkew            : 0.021 ppm\nRoot delay      : 0.000000001 seconds\n"
                "Root dispersion : 0.000018442 seconds\nUpdate interval : 16.0 seconds\nLeap status     : Normal"
                % ("0A2A0001 (10.42.0.1)" if bad else "47505300 (GPS)", 3 if bad else 1, time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime())))
    sources = ("MS Name/IP address         Stratum Poll Reach LastRx Last sample\n"
               "===============================================================================\n"
               "#%s GPS                           0   4   %s    %s    +12us[  +15us] +/-   18us\n"
               "^%s 10.42.0.1                     2   6   377    41   +310us[ +322us] +/-   14ms"
               % ("?" if bad else "*", "0" if bad else "377", "-" if bad else "13", "*" if bad else "-"))
    return {"ok": True, "good": True, "by": "chrony", "why": None, "manual": None, "available": True, "installed": True, "system_sync": None,
            "leap": "Normal", "reference": "0A2A0001 (10.42.0.1)" if bad else "47505300 (GPS)",
            "stratum": "3" if bad else "1", "offset_s": 0.000012431, "selected_source": "10.42.0.1" if bad else "GPS",
            "gps_selected": not bad, "tracking": tracking, "sources": sources,
            "chosen": w.machine["timesource"]["mode"], "follows_choice": not w.problems, "rtc_kept": True, "chrony_conf": "/etc/chrony/chrony.conf"}


def gps_state(w, now):
    if w.problems:
        return {"available": True, "mode": 1, "fix": "no fix", "lat": None, "lon": None, "alt": None, "time": iso(now),
                "sats_seen": 4, "sats_used": 0, "ok": False}
    return {"available": True, "mode": 3, "fix": "3D fix", "lat": 45.0, "lon": 5.0, "alt": 1250.0,
            "time": ut(now, "%Y-%m-%dT%H:%M:%S.000Z"), "sats_seen": 14, "sats_used": 9, "ok": True}


def sys_state(w, now):
    def at(t):   # load of the machine at time t: an acquisition + FMDT, or nothing
        on = bool(w.run and w.run["started"] <= t) or bool(w.preview and w.preview["start"] <= t)
        k = int(t / 5)
        heavy = bool(w.problems and w.psince and t >= w.psince)
        cpu = (34 if on else 3.5) + (22 if heavy else 0) + 6 * hrand(k, 1) + 3 * math.sin(k / 23.0)
        fm = (310 if heavy else 185) + 40 * hrand(k, 2) if on and w.run and not (w.fmdt_paused and t >= w.fmdt_paused) else 0.0
        return on, cpu, (13.8 if on else 6.2) + 0.4 * hrand(k // 12, 3) + (3.5 if heavy else 0), fm, (1.8 if on else 0.1) * hrand(k, 4)

    on, cpu, ram, fm, iow = at(now)
    temp = (61 if on else 41) + 4 * hrand(int(now / 5), 6) + (9 if w.problems else 0)
    t5 = math.floor(now / 5) * 5
    hist = []
    for i in range(359, -1, -1):
        t = t5 - 5 * i
        _, c, r, f, io = at(t)
        hist.append({"t": float(t), "cpu": round(c, 1), "ram": round(r, 2), "fmdt_cpu": round(f, 1), "iowait": round(io, 1)})
    night_on = bool(w.run)
    watts = (lambda c: 4.6 + c * 0.05) if w.problems else (lambda c: 12 + c * 0.6)   # a Raspberry Pi 5, or the processor (RAPL)
    t15 = math.floor(now / 15) * 15
    power_hour = {"t0": float(t15 - 15 * 239), "step": 15, "watts": [round(watts(at(t15 - 15 * i)[1]), 2) for i in range(239, -1, -1)]}
    return {"t": now, "cores": 16, "load": round(cpu * 16 / 100 * 0.9, 2), "temp_c": round(temp, 1), "temp_avg30_c": round(temp - 0.8, 2),
            "temp_max30_c": round(temp + 6.0, 1),
            "speed": {k: v for k, v in cpu_state(w, now).items() if k in ("mode", "governors", "cur_khz", "max_khz", "limit_khz")},
            "power": {"watts": round(watts(cpu), 1), "source": "RAPL", "covers": "the processor only", "supply_v": None, "low_supply": False,
                      "note": "", "usb": None} if not w.problems else
                     {"watts": round(watts(cpu), 1), "source": "Raspberry Pi 5 (power chip)", "covers": "the board, without the USB ports", "supply_v": 5.02,
                      "low_supply": False, "note": "", "usb": {"asked_ma": 1892, "given_ma": 1600, "devices": [["camera", 896], ["disk", 896], ["GPS", 100]]}},
            "ram_total_gb": 62.5, "ram_avail_gb": 62.5 - ram, "swap_used_gb": 0.21, "shm_gb": 0.35,
            "ram_used_gb": ram, "mem_psi_some10": 0.0, "cpu_pct": cpu, "iowait_pct": iow, "cpu_max_pct": min(100.0, cpu * 3.1 + 8), "cpu_max_core": 2, "cpu_window_s": 10.0,
            "acq": {"cpu_pct_core": 46.0 + 5 * hrand(int(now / 5), 8) if on else None, "rss_gb": 2.31 if on else None},
            "fmdt": {"cpu_pct_core": fm if night_on and fm else None, "rss_gb": 1.74 if night_on and fm else None},
            "dashboard": {"cpu_pct_core": 1.5 + 2 * hrand(int(now / 5), 10), "rss_gb": 0.21},
            "swap_pages_s": 0.0, "swap_in_s": 0.0, "swap_in_sustained_s": 0, "mem_pressure": False, "history": hist, "power_hour": power_hour}


def fmdt_cmd_opts(w):
    p = w.fmdt_params
    return ("--vid-in-buff --vid-in-path /run/user/1000/fmdt_meteor.fifo --ccl-hyst-lo %s --ccl-hyst-hi %s --knn-d %s --trk-ddev %s "
            "--mtn-no-reg --trk-all --vid-out-id --vid-out-frameid --vid-out-legend --trk-angle 10 --mrp-s-min 6%s"
            % (p["hyst_lo"], p["hyst_hi"], p["knn_d"], p["trk_ddev"], " " + w.fmdt_live_opts if w.fmdt_live_opts else ""))


def fmdt_run_dir(n, w=None):
    return "%s/fmdt/live/%s_run_%d" % (n.folder, n.launch, 1 + (len(w.fmdt_applied) if w and n.live else 0))


def progress_line(n, now, tracks):
    tot = n.total(now)
    c = {"meteor": 0, "star": 0, "noise": 0}
    for t in tracks:
        c[t["type"]] += 1
    return ("(II) Frame n°%7d -- Tracks = ['meteor': %3d, 'star': %4d, 'noise': %4d, 'total': %5d]"
            % (max(0, tot - 1), c["meteor"], c["star"], c["noise"], sum(c.values())))


def night_dict(w, now):
    if not w.last:
        return {"running": False, "from_dashboard": False, "out": None, "stopping": False, "end_planned": None, "end": None}
    n, r = w.last
    running = w.run is r and w.run is not None
    d = {"running": running, "from_dashboard": True}
    if running:
        d.update(run_night_pid=r["pid"], started=r["started"], until=r["until"], duration_min=r["duration_min"],
                 acq_pid=r["pid"] + 88, acq_started=r["started"] + 3, status="stopping" if r.get("stop_at") else "running")
    else:
        d.update(started=r["started"], until=r["until"], duration_min=r["duration_min"], status="finished")
    d.update(driver=r.get("driver", "basler"), camera=r.get("camera_label", "acA1920-40um SN 40000000"), simulated=bool(r.get("demo")),
             restart_after_reboot=bool(r.get("restart_after_reboot")), fmdt_enabled=not r.get("fmdt_off"),
             fmdt_why_off="detection off at the start" if r.get("fmdt_off") else None, fmdt_preset=r.get("preset") or SHIPPED_BASLER,
             night_started=r["started"], launch=n.launch, resumes=0, events=[],
             camera_name=(camera_of("%s:%s" % (r.get("driver", "basler"), r.get("cam_id", "40000000"))) or {}).get("name"),
             fmdt_state=("off" if r.get("fmdt_off") else "running") if running else "ended", fmdt_error=None, fmdt_error_id=None,
             error=None, error_id=None, waiting=None, runner_lost=False)
    d.update(console_log=r["console_log"], out=n.folder, stopping=bool(running and r.get("stop_at")), end_planned=r["end_planned"])
    if running and r.get("end_override"):
        d["end_override"] = "later" if r["end_planned"] is not None and r["end"] > r["end_planned"] else "earlier"
    d["end"] = r["end"]
    return d


def build_status(w, now):
    night = night_dict(w, now)
    running, out = night["running"], night.get("out")
    n, run = w.last if w.last else (None, None)
    alerts = []

    def alert(level, msg, key=None):
        alerts.append({"level": level, "msg": msg, "key": key or msg})

    pv = {"running": False, "list": []}
    procs = {k: [] for k in ("run_night", "acq", "preview", "configure", "fmdt", "gps", "viewer")}
    if w.preview:
        p = w.preview
        pv = {"running": True, "pid": p["pid"], "folder": "/dev/shm/meteor_preview/live", "end": iso(p["end"]),
              "remaining_s": p["end"] - now, "kind": p["kind"], "label": p["label"], "camera": p.get("key"),
              "camera_name": p.get("name")}
        pv["list"] = [dict(pv)]
        procs["preview"] = [{"pid": p["pid"], "argv": "%s/%s/meteorlink-%s preview --camera %s --settings %s/preview_settings.toml "
                             "--out /dev/shm/meteorlink_preview/live --duration-min %g" % (DRIVERS_DIR, p["driver"], p["driver"], p["cam_id"],
                                                                                          STATE_DIR, p["minutes"]),
                             "start": iso(p["start"])}]
    paused = running and bool(w.fmdt_paused)
    if running:
        s0 = iso(run["started"])
        procs["run_night"] = [{"pid": run["pid"], "argv": "/usr/bin/python3 %s/workspace/meteorlink/nightrun.py run --state-dir %s"
                               % (HOME, STATE_DIR), "start": s0}]
        procs["acq"] = [{"pid": run["pid"] + 88, "argv": "%s/%s/meteorlink-%s acquire --out %s --settings %s/night/camera_settings.toml "
                         "--camera %s --until %s --compress none --fmdt-fifo /run/user/1000/meteorlink_fmdt.fifo --fmdt-black auto"
                         % (DRIVERS_DIR, run["driver"], run["driver"], out, STATE_DIR, run["cam_id"], run["until"] or ""),
                         "start": iso(run["started"] + 3)}]
        if not paused:
            procs["fmdt"] = [{"pid": run["pid"] + 95 + len(w.fmdt_applied), "argv": FMDT_BIN + " " + fmdt_cmd_opts(w), "start": iso(run["started"] + 3)}]
        procs["gps"] = [{"pid": run["pid"] + 60, "argv": "gpspipe -w -o %s/gps_%s.json" % (out, n.launch), "start": s0}]
    r = {"now": iso(now), "now_epoch": now, "night": night, "preview": pv, "procs": procs}
    night["started_iso"] = iso(night.get("started"))
    night["end_iso"] = iso(night.get("end"))
    night["end_planned_iso"] = iso(night.get("end_planned"))
    night["elapsed_s"] = now - night["started"] if night.get("started") and running else None
    night["remaining_s"] = night["end"] - now if night.get("end") else None

    acq, a, last = {}, None, None
    if out:
        a = Acq(n, run, now, w.psince if running else None, w.fmdt_paused if running else None)
        acq["log"] = out + "/acquisition/acquisition.log"
        if a.count:
            last = a.line(a.count - 1)
            acq["last"] = last
            acq["age_s"] = now - last["t"]
            if a.count >= 2:
                acq["grab_fps"] = (last["grabbed"] - a.line(a.count - 2)["grabbed"]) / STATUS_PERIOD_S
            for k in ("gaps", "err", "overflow", "dropped", "sent"):
                acq[k + "_5min"] = a.delta(k, 300)
        acq["history"] = a.history()
        msgs = [(t, m) for t, m in a.messages() if t <= now]
        acq["messages"] = [{"t": iso(t), "msg": m} for t, m in msgs][-40:]
        acq["camera_settings"] = a.camera_settings()
        acq["recent_errors"] = [m for t, m in msgs if m.startswith("(EE)") and now - t < 600][-5:]
        fb = n.frame_bytes()
        acq["session"] = {"start_utc": iso(n.start - 1), "camera_model": "acA2040-55um" if n.kind == "demo night" else "acA1920-40um",
                          "camera_serial": "40000000", "config": ACQ_DIR + "/acA1920-40um_meteor.pfs", "width": str(n.w),
                          "height": str(n.h), "pixel_format": n.fmt, "frame_bytes": fb, "exposure_us": "40000.0", "gain": "36.0",
                          "gamma": "1.0", "gamma_enable": "", "frame_rate": "25.0", "resulting_frame_rate": "%.5f" % n.fps,
                          "timestamp_tick_frequency": "1000000000", "segment_s": 120, "fmdt_fifo": "/run/user/1000/fmdt_meteor.fifo",
                          "fmdt_shift": 4, "fmdt_black": "auto", "fmdt_black_offset": 0, "fmdt_black_period_s": 1,
                          "fmdt_black_sigma": 0, "fmdt_black_noise_free": 0, "ram_pool_frames": Acq.POOL}
        trk = n.tracks(now)
        mets = n.meteors(now)
        applied = len(w.fmdt_applied) if n.live else 0
        fm = {"launch": n.launch, "runs": 1 + applied, "restarts": applied, "running": bool(procs["fmdt"]),
              "pids": [p["pid"] for p in procs["fmdt"]], "current_dir": fmdt_run_dir(n, w),
              "stderr_tail": [progress_line(n, now, trk)], "tracks_bytes": 0 if running else 96 * len(trk) + 2100,
              "params": dict(w.fmdt_params if n.live else {"hyst_lo": "12", "hyst_hi": "22", "knn_d": "40", "trk_ddev": "7"})}
        fm["params"]["opts"] = w.fmdt_live_opts if n.live else ""
        fm["params"]["raw"] = "hyst=%s/%s knn=%s ddev=%s margin=15 opts=%s" % (fm["params"]["hyst_lo"], fm["params"]["hyst_hi"],
                                                                                 fm["params"]["knn_d"], fm["params"]["trk_ddev"],
                                                                                 fm["params"]["opts"])
        if procs["fmdt"]:
            fm["cmd_opts"] = fmdt_cmd_opts(w)
        r["fmdt"] = fm
        times = [t for t, _ in mets]
        r["meteors"] = {"total": len(mets), "this_launch": len(mets),
                        "last_hour": len(times) - bisect.bisect_left(times, now - 3600),
                        "last_10min": len(times) - bisect.bisect_left(times, now - 600),
                        "latest": [{"name": t["clip"], "path": n.clip_path(t), "mtime": iso(ct),
                                    "size": 180000 + int(900000 * hrand(t["tid"], 21))} for ct, t in reversed(mets[-12:])]}
        summ = a.summary() if not running else None
        if summ:
            r["summary"] = {"path": "%s/summary_%s.txt" % (out, ut(a.end, "%Y%m%d_%H%M%S")), "text": summ.strip("\n")}
    r["acq"] = acq
    r["paths"] = paths_info(w, n, run, r.get("fmdt"), now)
    r["paths_machine"] = machine_paths(w, now)
    if night.get("console_log"):
        r["console_tail"] = console_lines(w, n, run, now)[-40:]

    dl, dmount = disks(w, now, a if running else None)
    cur = next((d for d in dl if d["mount"] == dmount), {"free_gb": None, "total_gb": None})
    dname = "Internal" if dmount == HOME else os.path.basename(dmount)
    disk = {"mount": dmount, "name": dname, "label": dname, "mounted": True, "internal": dmount == HOME,
            "free_gb": cur["free_gb"], "total_gb": cur["total_gb"], "int_free_gb": stor_free(w, now, a if running else None)[HOME],
            "int_total_gb": 467.9, "folders": stor_folders(w, now, a if running else None)}
    rate = last["disk_fps"] * n.frame_bytes() * 3600 / 1e9 if running and last and last["disk_fps"] > 0 else None
    disk["rate_gb_h"] = rate
    r["encoder"] = enc = encoder_demo(run, now) if run else None
    left = codec.stays(rate, enc) if rate else None
    disk["encoded"], rate = bool(left), left or rate
    for d in dl:
        d["current"] = d["mount"] == dmount
        d["hours_left"] = max(0.0, d["free_gb"] - 20.0) / rate if rate and d["current"] and d["free_gb"] is not None else None
        d["speed"] = disk_speed(d["mount"], d.get("internal")) if d.get("mounted") else None
    disk["disks"] = dl
    disk["int_speed"] = disk_speed(HOME, True)
    if rate and cur["free_gb"] is not None:
        disk["hours_left"] = max(0.0, cur["free_gb"] - 20.0) / rate
        if night.get("end"):
            disk["enough_until_end"] = now + disk["hours_left"] * 3600 >= night["end"]
    r["disk"] = disk
    clock = clock_state(w, now)
    r["clock"] = {k: v for k, v in clock.items() if k not in ("tracking", "sources")}
    sysm = sys_state(w, now)
    r["sys"] = sysm
    r["camera_usb"] = True
    gps = gps_state(w, now)
    r["gps"] = gps

    # --- alerts: the rules of server.build_status, on the simulated values ---------------------------------------- #
    recent = [x["cpu"] for x in sysm["history"] if x["t"] > now - 60]
    if recent and min(recent) > 90:
        alert("warn", "CPU above 90 %% for a minute (%.0f %%)" % recent[-1], key="cpu")
    if "fmdt" in r:
        r["fmdt"]["paused"] = paused
    if paused:
        alert("warn", "FMDT stopped from the dashboard since %s: no detection (the raw recording goes on); Start FMDT in Monitor"
              % (iso(w.fmdt_paused)[11:16] + " UTC"), key="fmdt-paused")
    codec.alerts(enc, running, alert)
    if running:
        if last is None:
            if night["elapsed_s"] > 40:
                alert("error", "no status line in acquisition.log yet")
        else:
            if acq["gaps_5min"] > 0:
                alert("error", "camera frame gaps: +%d in the last 5 min (total %d)" % (acq["gaps_5min"], last["gaps"]), key="gaps|5")
            elif last["gaps"] > 0:
                alert("warn", "camera frame gaps since start: %d" % last["gaps"], key="gaps|all")
            if acq["err_5min"] > 0:
                alert("warn", "grab errors: +%d in the last 5 min" % acq["err_5min"], key="graberr")
            if last["pool_free"] < 0.5 * last["pool"]:
                alert("warn", "RAM pool half full (%d/%d free): disk too slow?" % (last["pool_free"], last["pool"]), key="pool")
            if last["fmdt"] == "OFF" and not paused:
                alert("error", "FMDT not connected to the FIFO")
            if acq["dropped_5min"] > 0:
                tot = acq["dropped_5min"] + acq["sent_5min"]
                alert("warn", "FMDT too slow: %d frames dropped in the last 5 min (%.1f%%)"
                      % (acq["dropped_5min"], 100.0 * acq["dropped_5min"] / max(1, tot)), key="fmdtdrop")
        for m in acq.get("recent_errors", [])[-2:]:
            alert("error", m)
        hl = disk.get("hours_left")
        if hl is not None:
            full_at = ut(now + hl * 3600, "%H:%M")
            step = next((x for x in (1 / 6, 0.5, 1, 2, 3) if hl < x), None)
            late = disk.get("enough_until_end") is False
            if step is not None or late:
                alert("error" if hl < 1 else "warn", "disk %s: about %s of recording left (full at %s UTC%s)"
                      % (disk["label"], fmt_left(hl), full_at, ", BEFORE the planned end" if late else ""),
                      key="disk-left|%s-%s" % (step, late))
        rem = night["remaining_s"]
        if rem is not None and rem > 0 and not night.get("stopping"):
            step = next((x for x in (1, 5, 10, 30, 60) if rem < x * 60), None)
            if step is not None:
                alert("warn", "the night stops in %s, at %s UTC (%s)"
                      % (fmt_left(rem / 3600) if rem >= 60 else "%d s" % rem, ut(night["end"], "%H:%M"),
                         "moved %s from the dashboard" % night["end_override"] if night.get("end_override") else "end set at the start"),
                      key="end-soon|%d" % step)
    if clock["manual"]:   # as status.py: the clock set by hand, with the words of the real server
        for a in timesource.hand_alerts(clock["manual"], bool(w.run)):
            alert(*a[:2], key=a[2])
    elif clock["follows_choice"] is False:
        alert("warn", "chrony does not follow the chosen time source, %s (selected: %s)"
              % ("the GPS" if clock["chosen"] == "gps" else "Internet", clock["selected_source"]), key="clock|src")
    elif w.run and clock["chosen"] == "internet":
        alert("warn", "the clock follows Internet time servers during this night, not the GPS", key="clock|internet")
    if not gps["ok"] and clock["chosen"] not in ("internet", "manual"):   # as status.py: Internet chosen or the clock set by hand, the clock does not need the GPS
        ls = (w.psince or now) - 180
        alert("warn", "GPS LOST since %s UTC (%s): %s; chrony keeps the clock on its last fix (it drifts slowly)"
              % (ut(ls, "%H:%M"), fmt_left((now - ls) / 3600), gps["fix"]), key="gps-lost")
    r["black"] = black = demo_black(w, now)
    if black and black["real"] and black["clipped"]:
        alert("warn", "black level clipped: %.0f %% of the pixels are at 0 (the camera cuts the dark half of the sky noise: "
              "raise BlackLevel in its configuration)" % black["zero_pct"], key="blackclip")
    np = (getattr(w, "netcfg", None) or {}).get("pending")
    if np and now <= np["deadline"]:   # as netconf.inet_alerts: a change of the network that waits, seen from every tab
        alert("warn", "Network: “%s” waits to be kept (Machine tab, Network): undone by itself at %s UTC" % (np["what"], ut(np["deadline"], "%H:%M:%S")), key="net-pending")
    if disk["int_free_gb"] < 20:
        alert("warn", "internal disk low: %.0f GB free (FMDT logs, dashboard state)" % disk["int_free_gb"], key="int-20")
    r["ageing"] = ageing_demo(w, now, running)
    r["alerts"] = alerts
    r["phase"] = "stopping" if night.get("stopping") else ("running" if running else ("finished" if out and r.get("summary") else "idle"))
    # as Campaign: a block per camera Monitor shows (the demo has one camera at a time)
    night.update(runner="demo", camera_key="%s:%s" % (night.get("driver"), (w.last[1] or {}).get("cam_id")) if w.last else None)
    r["cameras"] = [dict({k: r[k] for k in ("night", "acq", "fmdt", "meteors", "summary", "paths", "console_tail", "disk",
                                            "black", "phase", "encoder") if k in r}, runner="demo", name=night.get("camera_name"))]
    r["recording"] = 1 if running else 0
    return r


AGEING = {"paused": False}


def ageing_demo(w, now, running):
    """The old events as campaign/ageing.py says them: waiting for the camera, else one encoded every 20 s."""
    k = int(now / 20) % 30
    r = {"t": now - 200, "clock": None, "folders": 6, "raw": 212, "raw_bytes": int(21.6e9), "took_s": 0.4, "waiting": "a camera records" if running else None, "looking": None,
         "todo": {"events": 31, "age": 31, "room": 0, "bytes": int(31 * 102e6), "gain": int(31 * 89e6)}, "left": [], "left_count": 0, "work": None,
         "total": {"done": 148 + k, "raw_bytes": int((148 + k) * 102e6), "bytes": int((148 + k) * 13e6)}, "paused": AGEING["paused"], "ruled": 4,
         "nights": [{"folder": DISK + "/meteors/demo_mission/ground/camera_1920_12mm/2026-11-29", "rules": [{"days": 30.0, "free_gb": None, "quality": "h264_10_high"}], "videos": 148 + k, "raw": 31, "may": 31, "undated": 0, "raw_bytes": int(31 * 102e6), "left": None,
                     "now": 31, "gain": int(31 * 89e6)},
                    {"folder": DISK + "/meteors/demo_mission/ground/camera_1920_12mm/2026-12-13", "rules": [{"days": 30.0, "free_gb": 200.0, "quality": "h264_10_high"}], "videos": 0, "raw": 120, "may": 120, "undated": 0, "raw_bytes": int(120 * 102e6), "left": None,
                     "next_t": now + 8.4 * 86400},
                    {"folder": DISK + "/meteors/demo_mission/ground/camera_1920_12mm/2026-12-11", "rules": [{"days": None, "free_gb": 200.0, "quality": "h264_10_high"}], "videos": 0, "raw": 61, "may": 61, "undated": 0, "raw_bytes": int(61 * 102e6), "left": None},
                    {"folder": DISK + "/meteors/demo_mission/ground/camera_1920_12mm/2026-11-20", "rules": [{"days": 30.0, "free_gb": None, "quality": "high"}], "videos": 81, "raw": 6, "may": 0, "undated": 0, "raw_bytes": 0, "left": None}],
         "first": [{"folder": DISK + "/meteors/demo_mission/ground/camera_1920_12mm/2026-11-29", "event": "evt_0001_%06d" % (4100 + 37 * (k + i)), "why": "age", "days": 34.2, "bytes": int(102e6), "gain": int(89e6), "quality": "h264_10_high"} for i in range(10)]}
    if not running and not AGEING["paused"]:
        r["work"] = {"since": now - 20 * k - 5, "busy": "evt_0001_%06d" % (4100 + 37 * k), "folder": DISK + "/meteors/demo_mission/ground/camera_1920_12mm/2026-11-29", "done": k, "failed": 0, "raw_bytes": int(k * 102e6), "bytes": int(k * 13e6),
                     "last_failure": None, "ended": None}
    return r


def ageing_pause(w, now, p):
    if not isinstance(p.get("paused"), bool):
        return 400, {"error": "paused: true or false"}
    AGEING["paused"] = p["paused"]
    return 200, dict(ageing_demo(w, now, False))


def paths_info(w, n, run, fmdt, now):
    planned = n is None
    df = stor_default(w, now)
    out = n.folder if n else "%s/%s" % (df["path"] if df else "(no folder of the nights)", default_day(now).strftime("%Y-%m-%d"))
    nightn = os.path.basename(out)
    wr = [("Night folder (%s)" % os.path.basename(n.disk if n else DISK), out, "")]
    if n:
        tot, mets = n.total(now), n.meteors(now)
        wr.append(("Raw video segments", out + "/recording/seg_<UTC>.bin + .csv", "%d files, %.1f GB" % (2 * n.nseg(tot), tot * n.frame_bytes() / 1e9)))
        wr.append(("Meteor clips (mp4)", out + "/fmdt/meteor_clips", "%d clips, %.1f MB" % (len(mets), len(mets) * 0.62)))
    else:
        wr.append(("Raw video segments", out + "/recording/seg_<UTC>.bin + .csv", "0 files, 0.0 GB"))
        wr.append(("Meteor clips (mp4)", out + "/fmdt/meteor_clips", "0 clips, 0.0 MB"))
    if fmdt and fmdt.get("current_dir"):
        wr.append(("FMDT tracks (current run)", fmdt["current_dir"] + "/tracks.txt", ""))
        wr.append(("FMDT per-frame logs (internal disk)", "%s/workspace/mission/output/%s/%s/log"
                   % (HOME, nightn, os.path.basename(fmdt["current_dir"])), ""))
    else:
        wr.append(("FMDT tracks", out + "/fmdt/live/<launch>_run_<N>/tracks.txt", ""))
        wr.append(("FMDT per-frame logs (internal disk)", "%s/workspace/mission/output/%s/<launch>_run_<N>/log" % (HOME, nightn), ""))
    wr.append(("FMDT per-frame logs, packed", out + "/fmdt/live/<launch>_run_<N>/frame_logs.logz", "1 run packed" if n and not n.live else "once a run has ended" if planned else "0 runs packed"))
    wr.append(("FMDT frame -> UTC index", out + "/fmdt/live/fmdt_index.csv", ""))
    ngt = gt_count_folder(out) if n else 0
    wr.append(("Ground truth (labels made by hand in the Viewer)", out + "/ground_truth/ground_truth.json",
               "%d labels" % ngt if ngt else "created with the first label"))
    wr.append(("Acquisition log", out + "/acquisition/acquisition.log", ""))
    wr.append(("Final summaries", out + "/acquisition/summary_<UTC>.txt", ""))
    wr.append(("Camera settings applied", out + "/acquisition/session_<UTC>.json, " + out + "/config/camera_config*.pfs", ""))
    wr.append(("Time: clock of the frames, clock of the machine, GPS",
               out + "/time/clock_sync.csv, chrony_start_<launch>.txt, chrony_end_<launch>.txt, chrony_<launch>.csv, gps_<launch>.json", "the last two with the option Time log"))
    if run and run.get("console_log"):
        wr.append(("Night runner log", out + "/acquisition/night_runner.log", ""))
    wr.append(("FMDT preset of the night (a copy)", out + "/config/fmdt_preset.json", ""))
    p = fmdt["params"] if fmdt and fmdt.get("params") else dict(RN_FMDT)
    src = "preset of the next start" if planned else ("applied live at %s" % w.fmdt_applied[-1]["t"][11:19]
                                                      if w.fmdt_applied and n.live else "preset %s" % ((run or {}).get("preset") or SHIPPED_BASLER))
    rd = [("FMDT detection settings", "--ccl-hyst-lo %s --ccl-hyst-hi %s --knn-d %s --trk-ddev %s"
           % (p["hyst_lo"], p["hyst_hi"], p["knn_d"], p["trk_ddev"]), src),
          ("FMDT values applied live", STATE_DIR + "/night/fmdt_live.json", "present (read at each FMDT start)" if w.fmdt_applied and w.run else "none"),
          ("Plan of the night (night runner)", STATE_DIR + "/night/plan.json", "-" if planned else "running" if n.live else "finished")]
    if not planned:
        rd += [("Camera driver", DRIVERS_DIR + "/basler/meteorlink-basler", "camera acA1920-40um SN 40000000"),
               ("Camera settings", STATE_DIR + "/night/camera_settings.toml", ""),
               ("FMDT program", FMDT_BIN, "")]
        if n.live:
            rd.append(("Camera -> FMDT pipe (FIFO)", "/run/user/1000/meteorlink_fmdt.fifo", ""))
    fmt = lambda rows: [{"what": a, "path": b, "info": c} for a, b, c in rows]
    return {"write": fmt(wr), "read": fmt(rd), "base": df["path"] if df else None, "planned": planned, "night": nightn, "folder": out,
            "camera": None if planned else "acA1920-40um 40000000", "status": None if planned else "running" if n.live else "finished"}


def machine_paths(w, now):
    """As status.machine_paths: what does not depend on the acquisition."""
    rows = [("Folder of the nights", f["path"] or f["name"], ", ".join(x for x in (f.get("label") or f.get("disk") or "", "written by Start" if f["write"] else "read only",
                                                                                  "the default" if f.get("default") else "", f["state"] if f.get("state") not in (None, "ok") else "") if x))
            for f in stor_folders(w, now)]
    rows += [("Configuration: disks, folders, time zone", HOME + "/.config/meteorlink/campaign.toml", "written by the Machine tab"),
             ("Names given to the cameras", HOME + "/.config/meteorlink/camera_names.json", "the folder of each camera in a night"),
             ("Camera presets", HOME + "/.config/meteorlink/camera_presets", "made in Start, one folder per driver"),
             ("FMDT presets", "%s/workspace/meteorlink/presets/fmdt, %s" % (HOME, USER_PRESETS), "shipped with MeteorLink, made in Start"),
             ("Camera drivers", DRIVERS_DIR, ""),
             ("FMDT program", FMDT_BIN, ""),
             ("Night runners: one folder per camera", STATE_DIR + "/nights/<runner>", "plan.json, run.json, camera_settings.toml, fmdt_live.json"),
             ("FMDT per-frame logs (internal disk)", HOME + "/.local/share/meteorlink/fmdt_logs/<night>/<camera>", "packed into the night once a run has ended"),
             ("State of Campaign", STATE_DIR, "preferences, camera previews, sounds, operator password"),
             ("Units of the night runners (systemd, user)", HOME + "/.config/systemd/user/meteorlink-night@.service", "one instance per camera that records"),
             ("MeteorLink (this copy)", HOME + "/workspace/meteorlink", "")]
    return [{"what": a, "path": b, "info": c} for a, b, c in rows]


# ------------------------------------------------------------------------------------------------------------------ #
# Logs
# ------------------------------------------------------------------------------------------------------------------ #

def console_lines(w, n, run, now):
    if not n:
        return []
    a = Acq(n, run, now, w.psince if w.run is run else None)
    t0 = iso(run["started"])
    lines = ["[%s] (II) night runner: night %s, plan %s" % (t0, n.name, n.launch),
             "[%s] (II) output folder: %s" % (t0, n.folder),
             "[%s] (II) clock: chrony locked on GPS (offset +0.012 ms)" % t0,
             "[%s] (II) starting FMDT run 1 (hyst=12/22 knn=40 ddev=7 margin=15)" % t0,
             "[%s] (II) camera driver: %s acquire (until %s UTC)" % (t0, run.get("driver", "basler"), run["until"] or "-")]
    lines += ["[%s] %s" % (iso(t), m) for t, m in a.messages() if t <= now and not m.startswith("(II) stopping")]
    for i, ap in enumerate(w.fmdt_applied if n.live else []):
        lines.append("[%s] FMDT ended (rc=0); restarting: run %d" % (ap["t"], i + 2))
    lines += [a.text(k) for k in range(max(0, a.count - 30), a.count)]
    if a.end and now >= a.end:
        lines += ["[%s] (II) stopping, flushing queues..." % iso(a.end)] + (a.summary() or "").split("\n") + \
                 ["[%s] (II) FMDT run ended (exit code 0)" % iso(a.end), "[%s] (II) night finished: its end time" % iso(a.end)]
    return lines


FMDT_HEADER = """# ---------------------
# ----    FMDT     ----
# --- (fmdt-detect) ---
# ---------------------
#
# Parameters:
# -----------
#  * vid-in-path     = /run/user/1000/fmdt_meteor.fifo
#  * vid-in-buff     = true
#  * ccl-impl        = LSLH
#  * ccl-hyst-lo     = %(hyst_lo)s
#  * ccl-hyst-hi     = %(hyst_hi)s
#  * mrp-s-min       = 6
#  * mrp-s-max       = 1000
#  * knn-k           = 3
#  * knn-d           = %(knn_d)s
#  * trk-ext-d       = 10
#  * trk-ext-o       = 3
#  * trk-angle       = 10.0
#  * trk-star-min    = 15
#  * trk-meteor-min  = 3
#  * trk-meteor-max  = 100
#  * trk-ddev        = %(trk_ddev)s
#  * trk-all         = true
#  * mtn-no-reg      = true
#
# The program is running..."""


def tracks_table(tracks, n):
    head = ["# -------||---------------------------||---------------------------||---------",
            "#  Track ||           Begin           ||            End            ||  Object ",
            "# -------||---------------------------||---------------------------||---------",
            "# -------||---------|--------|--------||---------|--------|--------||---------",
            "#     Id || Frame # |      x |      y || Frame # |      x |      y ||    Type ",
            "# -------||---------|--------|--------||---------|--------|--------||---------"]
    rows = ["   %5d || %7d | %6.1f | %6.1f || %7d | %6.1f | %6.1f || %7s " % (t["tid"], t["fbeg"], t["xbeg"], t["ybeg"], t["fend"],
                                                                         t["xend"], t["yend"], t["type"]) for t in tracks[-n:]]
    c = {k: sum(1 for t in tracks if t["type"] == k) for k in ("meteor", "star", "noise")}
    return head + rows + ["# Tracks statistics:", "# -> Processed frames = %d" % (tracks[-1]["fend"] + 1 if tracks else 0),
                          "# -> Detected tracks = ['meteor': %d, 'star': %d, 'noise': %d, 'total': %d]"
                          % (c["meteor"], c["star"], c["noise"], sum(c.values())), "# End of the program, exiting."]


def units_view(w, now):
    u = lambda unit, what, active, sub, since, user=True, enabled="enabled": {
        "unit": unit, "user": user, "what": what, "active": active, "sub": sub, "result": "success", "enabled": enabled,
        "restarts": 2 if w.scenario == "problems" and unit == "gpsd.service" else 0, "level": "ok" if active == "active" else "", "since": now - since, "journal": unit != "NetworkManager.service"}
    on = bool(w.run)
    night = u("meteorlink-night@demo.service", "night of the demo camera", *(("active", "running", 8000) if on else ("inactive", "dead", 30000)))
    if on:   # a night that runs says its programs
        night["procs"] = [{"pid": 4100 + i, "what": what, "log": units.LOG_OF.get(what.split(" (")[0]), "since": now - 8000 + late, "cpu": cpu, "mem": mem}
                          for i, (what, late, cpu, mem) in enumerate((("night runner", 0, 1.2, 38 << 20), ("camera driver", 3, 41.0, 310 << 20),
                                                                      ("FMDT (run 1)", 5, 163.0, 980 << 20), ("GPS log", 2, 0.0, 3 << 20)))]
    n, run = w.last if w.last else (None, None)
    if n:   # the logs of the last night, its end come or not (units.night_logs)
        night.update(runner="demo", last=True, log="console" if run else None, logs=[
            {"log": units.LOG_OF[x], "what": x} for x in ("camera driver", "FMDT") + (("encoder",) if run and run.get("codec") else ())])
    dash = u("meteorlink-campaign.service", "dashboard", "active", "running", 86400)
    if w.preview:
        dash["logs"] = [{"log": "preview", "camera": w.preview.get("camera"), "what": "preview of the demo camera"}]
    return {"systemd": True, "units": [
        dash, night,
        u("gpsd.service", "GPS receiver", "active", "running", 90000, False), u("chrony.service", "clock", "active", "running", 90000, False),
        u("NetworkManager.service", "network", "active", "running", 90000, False)]}


def journal_lines(now):
    """The journal of a systemd service, as journalctl -o short-iso prints it."""
    said = [(90000, "systemd[1389]", "Started meteorlink-campaign.service - MeteorLink Campaign, the dashboard of the night (http://0.0.0.0:8765/)."),
            (89990, "python3[1913682]", "MeteorLink Campaign: http://0.0.0.0:8765/ (state in /home/observer/.local/state/meteorlink)"),
            (4000, None, "-- Boot 8319700eabf6464fb28a27960c646464 --"),
            (3990, "systemd[1389]", "Started meteorlink-campaign.service - MeteorLink Campaign, the dashboard of the night (http://0.0.0.0:8765/)."),
            (3989, "python3[45411]", "[%s] (II) sounds: played by the audio output of the machine, volume=60 %%"),
            (3500, "python3[45411]", "[%s] (WW) disk ExtremePro: 95.2 GB free, 3 h left at 31 GB/h"),
            (3400, "chronyd[948]", "Selected source 192.0.2.10 (1.ntp.example.org)"), (3300, "chronyd[948]", "System clock wrong by 1.925686 seconds")]
    said += [(3000 - k, "gpsd[1083]", "gpsd:ERROR: SER: stat(/dev/serial/by-id/usb-GPS) failed: No such file or directory(2)") for k in range(3)]
    said += [(2000, "python3[45411]", x) for x in (
        "-" * 40, "Exception occurred during processing of request from ('192.0.2.77', 51812)", "Traceback (most recent call last):",
        '  File "/usr/lib/python3.14/socketserver.py", line 697, in process_request_thread', "    self.finish_request(request, client_address)",
        "    ~~~~~~~~~~~~~~~~~~~^^^^^^^^^^^^^^^^^^^^^^^^^", "ConnectionResetError: [Errno 104] Connection reset by peer", "-" * 40)]
    said += [(600, "python3[45411]", "[%s] (II) night runner east: started, pid=48211, plan 'plan.json' read in 0.4 s"),
             (60, "python3[45411]", "[%s] (EE) camera driver: ended with exit code 3, started again in 30 s")]
    out = []
    for ago, who, text in said:
        t = iso(now - ago)
        out.append(text if who is None else "%s meteorlink %s: %s" % (t.replace("Z", "+00:00"), who, text.replace("%s", t).replace("%%", "%")))
    return out


def log_view(w, now, which, n_lines, run_name=""):
    res = {"path": None, "lines": [], "runs": []}
    n, run = w.last if w.last else (None, None)
    out = n.folder if n else None
    if which in ("unit", "schedule"):   # the journal of a service, whatever it is: what one looks like, a trace included
        res.update(path="journalctl --user -u meteorlink-campaign.service", active="active", unit="meteorlink-campaign.service", lines=journal_lines(now)[-n_lines:])
    elif which == "acq" and out:
        a = Acq(n, run, now, w.psince if w.run is run else None, w.fmdt_paused if w.run is run else None)
        res["path"] = out + "/acquisition/acquisition.log"
        lines = ["[%s] %s" % (iso(t), m) for t, m in a.messages() if t <= now and not m.startswith("(II) stopping")]
        lines += [a.text(k) for k in range(max(0, a.count - n_lines), a.count)]
        if a.end and now >= a.end:
            lines += ["[%s] (II) stopping, flushing queues..." % iso(a.end)] + (a.summary() or "").split("\n")
            if a.summary():
                res["summary"] = {"path": "%s/summary_%s.txt" % (out, ut(a.end, "%Y%m%d_%H%M%S")), "text": a.summary().strip("\n")}
        res["lines"] = lines[-n_lines:]
    elif which == "encoder" and out:
        e = encoder_demo(run, now)
        res["path"] = out + "/events/encoder.jsonl"
        if e:
            res["lines"] = codec.log_lines([json.dumps({"t": iso(run["t0"] + 1), "encoder": "started", "launch": 1})] + [json.dumps(
                {"t": iso(run["t0"] + 120 * (k + 2)), "segment": "seg_" + ut(run["t0"] + 120 * k, "%Y%m%d_%H%M%S") + ".000000", "encoded": True, "raw_bytes": 2.65e9, "bytes": e["share"] * 2.65e9,
                 "frames": 2974, "seconds": 2974 / e["rate"], "max_diff": 5 if e["codec"]["quality"].endswith("high") else 0, **e["codec"]}) for k in range(e["files"])])[-n_lines:]
    elif which == "console" and run:
        res["path"] = run["console_log"]
        res["lines"] = console_lines(w, n, run, now)[-n_lines:]
    elif which == "preview" and w.preview:
        res["path"] = "/dev/shm/meteor_preview/live/acquisition.log"
        el = now - w.preview["start"]
        res["lines"] = (["[%s] (II) camera acA1920-40um SN 40000000 opened" % iso(w.preview["start"])] +
                        ["[%s] grabbed=%d gaps=0 err=0 overflow=0 | disk: written=%d (24.78 fps) free=31.2GB pool_free=64/64"
                         % (iso(w.preview["start"] + 10 * (k + 1)), int(10 * (k + 1) * FPS), int(10 * (k + 1) * FPS) - 2)
                         for k in range(int(el / 10))])[-n_lines:]
    elif which.startswith("fmdt") and out:
        nruns = 1 + (len(w.fmdt_applied) if n.live else 0)
        runs = ["%s_run_%d" % (n.launch, i + 1) for i in range(nruns)]
        res["runs"] = runs
        name = run_name if run_name in runs else runs[-1]
        d = "%s/fmdt/%s" % (out, name)
        res["run"] = name
        is_last = name == runs[-1]
        res["running"] = bool(w.run is run and w.run and is_last and not w.fmdt_paused)
        trk = n.tracks(now)
        over = not res["running"]
        p = dict(w.fmdt_params) if n.live else {"hyst_lo": "12", "hyst_hi": "22", "knn_d": "40", "trk_ddev": "7"}
        head = (FMDT_HEADER % p).split("\n")
        err = [progress_line(n, now, trk)]
        table = tracks_table(trk, max(50, n_lines)) if over else []
        if which == "fmdt_err":
            res["path"], lines = d + "/stderr.log", err
        elif which == "fmdt_out":
            res["path"], lines = d + "/tracks.txt", head + table
        else:
            res["path"] = "%s/tracks.txt + %s/stderr.log" % (d, d)
            res["stdout_pending"] = False
            lines = ["$ " + FMDT_BIN + " " + fmdt_cmd_opts(w), ""] + head + err + table
        res["lines"] = lines[-n_lines:]
    return res


# ------------------------------------------------------------------------------------------------------------------ #
# Start form: defaults, pre-flight, option checks, start / stop
# ------------------------------------------------------------------------------------------------------------------ #

SHIPPED_BASLER = "fmdt_sen_acA1920-40um_lens_12_5mm_1_4f"
CAMERAS = [   # what the drivers see on the simulated machine (probe)
    {"id": "40000000", "model": "acA1920-40um", "serial": "40000000", "port": "USB 3 (SuperSpeed)", "driver": "basler",
     "limits": {"exposure_us": {"min": 27, "max": 10000000, "step": 1}, "gain": {"min": 0, "max": 24},   # as its --limits
                "pixel_format": {"choices": ["Mono8", "Mono12p", "Mono12"]},
                "black_level": {"by": {"pixel_format": {"Mono8": {"min": 0, "max": 31.9375, "step": 0.0625},
                                                        "Mono12p": {"min": 0, "max": 511, "step": 1}, "Mono12": {"min": 0, "max": 511, "step": 1}}}}}},
    {"id": "emulator", "model": "pylon camera emulator (test pattern)", "serial": "0815-0000", "simulated": True, "driver": "basler"},
    {"id": DEMO_VIDEOS_DIR + "/geminids_2025.toml#Geminids 2025", "name": "Geminids 2025", "model": "Demo camera", "serial": "Geminids 2025", "simulated": True, "driver": "demo",
     "note": "8 videos of the Geminids 2025, %dx%d" % (DW, DH)},
    # the two nodes of the webcam of an AtomMan, with what their probe says of their controls (limits)
    {"id": "/dev/v4l/by-path/pci-0000:00:14.0-usb-0:6:1.0-video-index0", "model": "FHD Webcam: FHD Webcam", "serial": "01.00.00",
     "pixel_formats": ["Mono8"], "detail": "video0, USB port pci-0000:00:14.0-usb-0:6:1.0", "driver": "v4l2",
     "limits": {"exposure_us": {"min": 200, "max": 125000, "step": 100}, "gain": {"off": True, "why": "this camera has no gain control"},
                "controls": {"names": ["backlight_compensation", "brightness", "contrast", "exposure_dynamic_framerate", "gamma", "hue",
                                       "power_line_frequency", "saturation", "sharpness", "white_balance_automatic", "white_balance_temperature"]},
                "fps": {"min": 5, "max": 30, "values": [5, 10, 15, 30], "note": "it offers MJPG 1280x720, 1920x1080, 960x540, 640x480, 640x360: 30 fps; YUYV 1280x720: 10, 1920x1080: 5, 960x540: 15, 640x480: 30, 640x360: 30 (another rate: the nearest one)"},
                "width": {"min": 320, "max": 1920}, "height": {"min": 180, "max": 1080}}},
    {"id": "/dev/v4l/by-path/pci-0000:00:14.0-usb-0:6:1.2-video-index0", "model": "FHD Webcam: IR Camera", "serial": "01.00.00",
     "pixel_formats": ["Mono8"], "detail": "video2, USB port pci-0000:00:14.0-usb-0:6:1.2", "driver": "v4l2",
     "limits": dict({k: {"off": True, "why": w} for k, w in (("exposure_us", "this camera has no exposure control (exposure_time_absolute or exposure_absolute)"),
                                                             ("gain", "this camera has no gain control"), ("controls", "this camera has no other control"))},
                    fps={"min": 15, "max": 30, "values": [15, 30], "note": "it offers GREY 640x360: 15, 30 fps (another rate: the nearest one)"},
                    width={"min": 640, "max": 640}, height={"min": 360, "max": 360})},
]


SAVED_FILES = {}   # driver -> [path] of the files saved from the page (configure --save), in memory


def manifests():
    """The real manifests of drivers/ (read only: no driver is run here); the files saved are those of this run."""
    res = {}
    for n, d in drivers.manifests().items():
        if not d["manifest"]:
            continue
        v = drivers.view(d)
        for s, files in v["files"].items():
            v["files"][s] = [f for f in files if f["source"] == "driver"] + [
                {"value": f, "label": os.path.basename(f) + " (saved from this page)", "source": "saved"} for f in SAVED_FILES.get(n, [])]
        res[n] = v
    return res


CAMERA_NAMES = {}   # key -> the name given in the page (this run only)


def cameras():
    ms = manifests()
    res = []
    for c in CAMERAS:
        if c["driver"] not in ms:
            continue
        key = "%s:%s" % (c["driver"], c["id"])
        res.append(dict(c, key=key, driver_label=ms[c["driver"]]["label"],
                        simulated=bool(c.get("simulated", ms[c["driver"]]["simulated"]))))
    from meteorlink.campaign import camnames
    return camnames.name_all(res, dict(CAMERA_NAMES))   # as Campaign: every camera has a name


def set_camera_name(w, now, p):
    """As camnames.set_name, in memory."""
    from meteorlink.campaign import camnames
    key, name = p.get("key"), (p.get("name") or "").strip()
    if not name:
        CAMERA_NAMES.pop(key, None)
        return 200, {"ok": True, "key": key, "name": None}
    why = camnames.check_name(name)
    if why:
        return 400, {"error": "camera name %r: %s" % (name, why)}
    other = next((c["key"] for c in cameras() if c["key"] != key and c["name_from"] != "default"
                  and (c.get("name") or "").lower() == name.lower()), None)
    if other:
        return 400, {"error": "the name %s is already the one of the camera %s" % (name, other)}
    CAMERA_NAMES[key] = name
    return 200, {"ok": True, "key": key, "name": name}


def camera_of(key):
    return next((c for c in cameras() if c["key"] == key), None)


def shipped_presets():
    d = os.path.join(ROOT, "presets", "fmdt")
    out = {}
    for f in sorted(os.listdir(d)):
        if f.endswith(".json"):
            with open(os.path.join(d, f)) as fh:
                p = json.load(fh)
            name = f[:-5]
            out[name] = dict(p, name=name, source="shipped", path=HOME + "/workspace/meteorlink/presets/fmdt/" + f)
    return out


def all_presets(w):
    res = shipped_presets()
    for name, p in sorted(w.user_presets.items()):
        res.setdefault(name, dict(p, source="user", path="%s/%s.json" % (USER_PRESETS, name)))
    return res


def presets_api(w):
    from meteorlink.recording.fmdtparams import FMDT_MORE
    return {"presets": list(all_presets(w).values()), "shipped_dir": HOME + "/workspace/meteorlink/presets/fmdt", "user_dir": USER_PRESETS,
            "params": [{"key": k, "opt": o, "min": r[0], "max": r[1], "int": i} for k, _, o, r, i in FMDT_PARAMS],
            "more": [{"key": k, "opt": o, "min": r[0], "max": r[1], "int": i, "help": h} for k, o, r, i, h in FMDT_MORE]}


def save_preset(w, now, p):
    clean, err = presets.check(p.get("preset") or {}, known=FMDT_KNOWN)
    if err:
        return 400, {"error": err}
    old = all_presets(w).get(clean["name"])
    if old and old["source"] == "shipped":
        return 409, {"error": "%s is a preset shipped with MeteorLink: save it under another name" % clean["name"]}
    if old and not p.get("overwrite"):
        return 409, {"error": "a preset %s exists: overwrite it?" % clean["name"], "exists": True}
    clean["saved"] = iso(now)
    w.user_presets[clean["name"]] = clean
    return 200, {"ok": True, "name": clean["name"], "path": "%s/%s.json" % (USER_PRESETS, clean["name"]), "presets": presets_api(w)}


def delete_preset(w, now, p):
    old = all_presets(w).get(str(p.get("name") or ""))
    if not old:
        return 404, {"error": "no such preset"}
    if old["source"] != "user":
        return 409, {"error": "a preset shipped with MeteorLink cannot be deleted"}
    del w.user_presets[old["name"]]
    return 200, {"ok": True, "presets": presets_api(w)}


def preset_for(model):
    ps = [p for p in shipped_presets().values()]
    hit = next((p for p in ps if p.get("camera") and model and p["camera"].lower() in model.lower()), None)
    return (hit or ps[0])["name"]


def defaults(w, now):
    day = default_day(now)
    nights = sorted({os.path.basename(n.folder) for n in w.nights.values()} | {day.strftime("%Y-%m-%d")})
    df = stor_default(w, now)
    cams = cameras()
    return {"night": day.strftime("%Y-%m-%d"), "nights": nights, "base": df["path"] if df else None,
            "until": (day.date() + dt.timedelta(days=1)).strftime("%Y-%m-%dT05:45:00"),
            "cameras": cams, "drivers": manifests(), "presets": presets_api(w),
            "preset_for": {c["key"]: preset_for(c.get("model")) for c in cams},
            "codec": {"why": None, "formats": ["Mono10", "Mono12", "Mono12p", "Mono16", "Mono8"], "speeds": ["ultrafast", "superfast", "veryfast", "fast"], "speed": codec.SPEED,
                      "qualities": {k: dict(q, why=None) for k, q in codec.qualities().items()},
                      "margin": codec.MARGIN, "known": codec_known(w, now)},
            "ageing": ageing.offers(),
            "last": {"camera": "basler:40000000", "settings": {}, "compress": "none", "restart_after_reboot": True, "time_log": True},
            "last_preset": SHIPPED_BASLER, "mem_mb": 8064, "fmdt_bin": FMDT_BIN, "fmdt_built": True, "systemd": True, "unit": NIGHT_UNIT,
            "state_dir": STATE_DIR, "folders": stor_folders(w, now)}


def rate_of(key, settings):
    c = camera_of(key)
    m = manifests().get(c["driver"]) if c else None
    if not m:
        return None
    eff = {s["name"]: settings.get(s["name"], s["default"]) for s in m["settings"]}
    pix = eff.get("pixel_format") or m["pixel_formats"][0]
    r = next((r for r in m["rates"] if r["pixel_format"] == pix), None)
    return r["gb_per_hour"] if r else None


def preflight(w, now, q):
    checks = []
    add = lambda name, level, detail: checks.append({"name": name, "level": level, "detail": detail})
    key = q.get("camera", [""])[0]
    try:
        settings = json.loads(q.get("settings", ["{}"])[0] or "{}")
    except ValueError:
        settings = {}
    try:
        hours = float(q.get("hours", [""])[0] or 0) or None
    except ValueError:
        hours = None
    want = q.get("folder", [""])[0]
    night = q.get("night", [""])[0] or default_day(now).strftime("%Y-%m-%d")
    cam = camera_of(key)
    sim = bool(cam and cam["simulated"])
    rate = rate_of(key, settings if isinstance(settings, dict) else {}) or 308
    a = Acq(w.live, w.run, now, w.psince) if w.run else None
    out = q.get("out", [""])[0]
    if out.startswith("/") or out == "~" or out.startswith("~/"):   # as custom_out of disks.py
        add("Output folder", "error", "the custom output folder %s is a path: it is a name inside the folder of the nights of the camera. "
            "To record somewhere else, add that folder in Machine > Disks and folders" % out)
    elif out:
        add("Output folder", "ok", "%s, on the disk mounted at /, 400 GB free of 900 GB -> %.1f h of raw at ~%d GB/h" % (out, 380 / rate, rate))
    fl = [] if out else [f for f in stor_folders(w, now, a) if f["write"]]
    chosen = None if out else next((f for f in fl if f["state"] == "ok" and f["path"] == want), None) if want else stor_default(w, now)
    for f in fl:
        is_chosen = bool(chosen) and f["key"] == chosen["key"]
        name = "Folder %s%s" % (f["name"], " (chosen)" if is_chosen else "")
        if f["state"] == "ok":
            h = max(0.0, f["free_gb"] - 20) / rate
            lvl = "ok" if (hours is None or h >= hours) and h > 2 else ("warn" if h > 1 else "error")
            add(name, lvl if is_chosen else "ok", "%s, %.0f GB free of %.0f GB -> %.1f h of raw at ~%d GB/h%s"
                % (f["path"], f["free_gb"], f["total_gb"], h, rate, "" if hours is None or not is_chosen else " (needed: %.1f h)" % hours))
        elif f["default"] or f["path"] == want:
            add(name, "error", "%s (Machine > Disks and folders)" % f["state"])
    if out:
        pass
    elif not fl:
        add("Folder of the nights", "error", "none can be written: choose one in Machine > Disks and folders")
    elif not chosen:
        add("Folder of the nights", "error", "%s cannot be written now" % (want or "the default folder"))
    nf = w.nights.get("%s/%s" % (chosen["path"], night)) if chosen else None
    if nf:
        checks.append({"name": "Night folder %s" % night, "level": "warn", "appends": nf.folder, "detail":
                       "%s already contains %d raw segments: a new launch adds its files to this recording" % (nf.folder, nf.nseg(nf.total(now)))})
    c, g = clock_state(w, now), gps_state(w, now)
    ok_clock = c["follows_choice"] and c["chosen"] == "gps"
    if c["manual"]:   # as checks.py: the clock set by hand, with the words of the real server
        add("Clock (set by hand)", *timesource.hand_check(c["manual"], True, sim))
    else:
        add("Clock (chrony)", "ok" if ok_clock else "warn", "%sleap=%s, selected source=%s, reference=%s, offset=%.1f ms"
            % ("" if c["chosen"] == "gps" or c["follows_choice"] is False else "Internet chosen as the time source: in the field choose the GPS (Machine tab, Time); ",
               c["leap"], c["selected_source"], c["reference"], c["offset_s"] * 1000))
    add("GPS", "ok" if g["mode"] == 3 else ("warn" if sim else "error"), g["fix"] + (", lat %.5f lon %.5f alt %.0f m" % (g["lat"], g["lon"], g["alt"]) if g["lat"] else "")
        + ", %s/%s satellites used/seen" % (g["sats_used"], g["sats_seen"]) + (" (a simulated camera: not needed)" if sim and g["mode"] != 3 else ""))
    if not cam:
        add("Camera", "error", "%s: no driver sees this camera now" % (key or "no camera chosen"))
    else:
        add("Camera", "warn" if sim else "ok", "%s SN %s (driver %s)%s" % (cam["model"], cam["serial"], cam["driver"],
                                                                         ": SIMULATED, not an observation" if sim else ""))
        if cam["driver"] == "basler":
            add("Camera: program", "ok", ACQ_DIR + "/basler_acquire")
            if not sim:
                add("Camera: camera", "ok", "Bus 002 Device 003: ID 2676:ba02 Basler AG ace")
                add("Camera: usb3", "ok", "5000 Mb/s")
                add("Camera: usbfs", "ok", "usbfs_memory_mb = 1000")
        else:
            add("Camera: ffmpeg", "ok", "/usr/bin/ffmpeg")
            add("Camera: playlist", "ok", "%s: 8 videos of %dx%d" % (cam["id"], DW, DH))
        co = codec.asked({k: v[0] for k, v in q.items()})[0]
        if co:
            m = manifests()[cam["driver"]]
            for name, level, text in codec.say(co, q.get("keep", [""])[0] != "meteors", codec_known(w, now).get(key, {}), codec.shape(m, settings, cam), rate, hours, 120, 20):
                add(name, level, text)
    busy = [("nightrun.py", w.run["pid"]), ("meteorlink-" + w.run.get("driver", "basler"), w.run["pid"] + 88)] if w.run else \
        ([("meteorlink-" + w.preview["driver"], w.preview["pid"])] if w.preview else [])
    add("Camera free", "error" if busy else "ok", "in use by: " + ", ".join("%s (%d)" % b for b in busy) if busy else "no acquisition running")
    add("FMDT", "ok", FMDT_BIN)
    add("Night runner", "ok", "systemd user unit %s (linger on: it runs without a session open)" % NIGHT_UNIT)
    return checks


FMDT_KNOWN = {"--mtn-no-reg": False, "--trk-all": False, "--vid-out-id": False, "--vid-out-frameid": False, "--vid-out-legend": False,
              "--trk-angle": True, "--mrp-s-min": True, "--mrp-s-max": True, "--knn-k": True, "--trk-ext-d": True, "--trk-ext-o": True,
              "--trk-star-min": True, "--trk-meteor-min": True, "--trk-meteor-max": True, "--ccl-impl": True, "--cca-mag": False,
              "--trk-ell-min": True, "--trk-roi-path": True, "--log-path": True, "--vid-in-path": True, "--vid-out-path": True,
              "--ccl-hyst-lo": True, "--ccl-hyst-hi": True, "--knn-d": True, "--trk-ddev": True}


def check_options(p):
    """Problems of FMDT options typed in the page (presets.check_fmdt_options, with a fixed list instead of --help)."""
    issues = []
    for key, label in (("options", "Other FMDT options"), ("fmdt_live", "Other FMDT options (live)")):
        if key in p and str(p[key] or "").strip():
            _, err = presets.check_fmdt_options(p[key], FMDT_KNOWN, p.get("more"))
            if err:
                issues.append({"level": "error", "field": key, "label": label, "msg": err})
    return issues


def start_night(w, now, p):
    if isinstance(p.get("cameras"), list) and len(p["cameras"]) > 1:
        return 400, {"error": "the mock records one camera at a time: keep one tab in Start"}
    if w.run:
        return 409, {"error": "a night is already running (pid %s)" % w.run["pid"]}
    if w.preview:
        w.preview = None
    cam = camera_of(p.get("camera"))
    if not cam:
        return 400, {"error": "camera %s: no driver sees it now" % p.get("camera")}
    hand = clock_state(w, now)["manual"]
    if hand and not hand["valid"] and not p.get("force") and not cam["simulated"]:   # as the night runner: a clock set by hand that
        # cannot be trusted, the night is refused unless it is made to start
        return 400, {"error": "%s, or start with the clock not checked" % hand["why"], "refused": True}
    demo = cam["driver"] == "demo"
    until, dur = str(p.get("until") or "").strip(), p.get("duration_min")
    night = str(p.get("night") or default_day(now).strftime("%Y-%m-%d")).strip()
    want = str(p.get("folder") or "").strip()
    fold = next((f for f in stor_folders(w, now) if f["write"] and f["state"] == "ok" and f["path"] == want), None) if want else stor_default(w, now)
    if not fold:
        return 400, {"error": "no folder of the nights yet: choose one in Machine > Disks and folders" if not STOR["folders"] else
                     "the chosen folder of the nights cannot be written now (Machine > Disks and folders)"}
    disk = fold["at"] if fold["disk"] else HOME
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", night):
        return 400, {"error": "night must be the date of its evening, YYYY-MM-DD (e.g. 2026-12-13)"}
    if until:
        try:
            end = calendar.timegm(time.strptime(until, "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            return 400, {"error": "--until must be YYYY-mm-ddTHH:MM:SS (UTC)"}
        if end <= now:
            return 400, {"error": "--until is in the past"}
        dur = None
    elif dur not in (None, ""):
        try:
            dur = float(dur)
        except (TypeError, ValueError):
            return 400, {"error": "duration must be a number of minutes"}
        if dur <= 0:
            return 400, {"error": "duration must be a positive number of minutes"}
    else:
        dur = None
    m = manifests()[cam["driver"]]
    settings = p.get("settings") or {}
    known = {s["name"]: s for s in m["settings"]}
    bad = [k for k in settings if k not in known]
    if bad:
        return 400, {"error": "unknown setting %r of the %s driver" % (bad[0], cam["driver"])}
    if codec.asked(p)[1]:
        return 400, {"error": codec.asked(p)[1]}
    comp = str(p.get("compress") or "none")
    if comp not in m["codecs"]:
        return 400, {"error": "compression %s: the %s driver writes %s" % (comp, cam["driver"], ", ".join(m["codecs"]))}
    fmdt_off = bool(p.get("fmdt_off")) or m["fmdt"] is False
    pre = None
    if not fmdt_off:
        pre = all_presets(w).get(str(p.get("fmdt_preset") or ""))
        if not pre:
            return 400, {"error": "choose an FMDT preset (or no detection)"}
        w.fmdt_params = dict(pre["params"])
    w.problems, w.psince, w.fmdt_applied, w.fmdt_live_opts, w.fmdt_paused = False, None, [], "", None
    pix = str(settings.get("pixel_format") or next((s["default"] for s in m["settings"] if s["name"] == "pixel_format"), "Mono8"))
    n = w.start_run(now, until or None, dur, name=night, emulator=cam["id"] == "emulator", demo=demo, disk=disk, base=fold["path"],
                    free0=fold["free_gb"], pixfmt=pix if pix in FRAME_BYTES else "Mono8")
    w.run.update(driver=cam["driver"], cam_id=cam["id"], camera_label="%s SN %s" % (cam["model"], cam["serial"]), fmdt_off=fmdt_off,
                 codec=codec.asked(p)[0], t0=now, preset=pre["name"] if pre else None, restart_after_reboot=bool(p.get("restart_after_reboot")))
    return 200, {"ok": True, "out": n.folder, "status": "running", "waiting": None, "fmdt": not fmdt_off,
                 "fmdt_why_off": None if not fmdt_off else ("the %s driver cannot feed FMDT" % cam["driver"] if m["fmdt"] is False else "detection off at the start"),
                 "console_log": n.folder + "/acquisition/night_runner.log"}


def stop_night(w, now, p):
    if not w.run:
        return 409, {"error": "no acquisition running"}
    if not w.run.get("stop_at"):
        w.run["stop_at"] = now + 4   # the queues are flushed, FMDT writes its tracks: the night is over a few seconds later
    return 200, {"ok": True, "signalled": [w.run["pid"] + 88]}


def set_night_end(w, now, p):
    r = w.run
    if not r:
        return 409, {"error": "no night running"}
    if p.get("reset"):
        r["end"] = r["end_planned"]
        r.pop("end_override", None)
        return 200, {"ok": True, "end": iso(r["end_planned"])}
    try:
        t = calendar.timegm(time.strptime(str(p.get("until") or ""), "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return 400, {"error": "the end time must be YYYY-mm-ddTHH:MM:SS (UTC)"}
    if t < now + 30:
        return 400, {"error": "the end time is in the past (or less than 30 s away): use Stop night to stop now"}
    r["end"], r["end_override"] = t, True
    return 200, {"ok": True, "end": iso(t)}


def configure_camera(w, now, p):
    if w.run or w.preview:
        return 409, {"error": "camera busy: an acquisition is running"}
    cam = camera_of(p.get("camera"))
    if not cam:
        return 400, {"error": "camera %s: no driver sees it now" % p.get("camera")}
    m = manifests()[cam["driver"]]
    eff = {s["name"]: (p.get("settings") or {}).get(s["name"], s["default"]) for s in m["settings"] if s.get("applies") == "camera"}
    cmd = "%s/%s/meteorlink-%s configure --camera %s --settings %s/configure_settings.toml" % (DRIVERS_DIR, cam["driver"], cam["driver"], cam["id"], STATE_DIR)
    save = None
    if str(p.get("save_name") or "").strip():
        name = p["save_name"].strip()
        if not m.get("save_file"):
            return 400, {"error": "the %s driver writes no file of settings" % cam["driver"]}
        if not drivers.SAVE_NAME_RE.fullmatch(name):
            return 400, {"error": "file name: letters, digits, _ . - only (80 at most)"}
        save = "%s/drivers/%s/%s" % (os.path.dirname(USER_PRESETS), cam["driver"], name if name.endswith(".pfs") else name + ".pfs")
        if save not in SAVED_FILES.setdefault(cam["driver"], []):
            SAVED_FILES[cam["driver"]].append(save)
        cmd += " --save " + save
    if p.get("reset"):
        if not m.get("reset"):
            return 400, {"error": "the %s driver has no reset" % cam["driver"]}
        cmd += " --reset"
        eff = dict({"reset: auto_exposure": 3, "reset: exposure_time_absolute": 156}, **eff)   # as the webcam of meteor
    return 200, {"ok": True, "applied": eff, "output": "\n".join("%s = %s" % kv for kv in eff.items()) or "(nothing to write into this camera)", "cmd": cmd,
                 "saved": save, "save_setting": m.get("save_file") if save else None, "files": manifests()[cam["driver"]]["files"] if save else None}


def start_preview(w, now, p):
    if w.run:
        return 409, {"error": "a night is running: the live view reads its raw segments, no preview needed"}
    if w.preview and w.preview.get("key") != p.get("camera"):
        return 409, {"error": "the mock previews one camera at a time: stop the other preview first"}
    cam = camera_of(p.get("camera"))
    if not cam:
        return 400, {"error": "camera %s: no driver sees it now" % p.get("camera")}
    try:
        minutes = max(0.2, min(30.0, float(p.get("minutes") or 5)))
    except (TypeError, ValueError):
        minutes = 5.0
    try:
        black = float((p.get("settings") or {}).get("black_level") or 0)
    except (TypeError, ValueError):
        return 400, {"error": "black level: not a number"}
    sim = cam["simulated"]
    w.preview = {"black": max(0.0, black), "start": now, "end": now + minutes * 60, "minutes": minutes, "pid": 52100 + int(now) % 300,
                 "kind": "simulated" if sim else "camera", "driver": cam["driver"], "cam_id": cam["id"],
                 "key": p.get("camera"), "name": cam.get("name"),
                 "label": "preview: %s (simulated)" % cam["model"] if sim else "preview: REAL CAMERA %s SN %s" % (cam["model"], cam["serial"])}
    return 200, {"ok": True, "pid": w.preview["pid"], "folder": "/dev/shm/meteorlink_preview/live",
                 "cmd": "%s/%s/meteorlink-%s preview --camera %s --duration-min %g" % (DRIVERS_DIR, cam["driver"], cam["driver"], cam["id"], minutes)}


def camera_presets_api(w, now=None, p=None):
    return 200, {"presets": {d: sorted(L.values(), key=lambda x: x["name"].lower()) for d, L in w.cam_presets.items()},
                 "user_dir": os.path.join(HOME, ".config/meteorlink/camera_presets")}


def save_camera_preset(w, now, p):
    name, drv = str(p.get("name") or "").strip(), str(p.get("driver") or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,59}", name):
        return 400, {"error": "a name of 1 to 60 letters, digits, space _ . - (starting with a letter or a digit)"}
    L = w.cam_presets.setdefault(drv, {})
    if name in L and not p.get("overwrite"):
        return 409, {"error": "a preset %s exists for the %s driver: overwrite it?" % (name, drv), "exists": True}
    L[name] = {"name": name, "driver": drv, "model": p.get("model") or "", "settings": dict(p.get("settings") or {}),
               "dropped": [], "saved": iso(now)}
    return 200, {"ok": True, "name": name, "presets": camera_presets_api(w)[1]["presets"]}


def delete_camera_preset(w, now, p):
    if not w.cam_presets.get(str(p.get("driver") or ""), {}).pop(str(p.get("name") or ""), None):
        return 404, {"error": "no such preset"}
    return 200, {"ok": True, "presets": camera_presets_api(w)[1]["presets"]}


DISK_SPEEDS = {}   # mount -> what was measured of each disk, as when it is mounted (meteorlink/campaign/diskspeed.py)


def disk_speed(mount, internal):
    """As measured when the disk was mounted (made up), until "Measure the speeds again" of Machine."""
    return DISK_SPEEDS.setdefault(mount, dict({"read_mbs": 88.6, "write_mbs": 44.1} if internal else {"read_mbs": 405.0, "write_mbs": 371.2},
                                              bytes=256 * 2 ** 20, when="2026-12-13T16:02:11Z"))


def disks_speed(w, now, p):
    if w.run:
        return 409, {"error": "a night is recording: the disks are measured when nothing records"}
    time.sleep(1.5)
    out = []
    want = p.get("mount")
    for d in disks(w, now)[0] + ([] if any(d.get("internal") for d in disks(w, now)[0]) else [{"mount": HOME, "name": "Internal", "mounted": True, "internal": True}]):
        if d.get("mounted") and want in (None, d["mount"]):
            DISK_SPEEDS[d["mount"]] = dict({"read_mbs": 91.3, "write_mbs": 46.8} if d.get("internal") else {"read_mbs": 412.0, "write_mbs": 377.5},
                                           bytes=256 * 2 ** 20, when=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)))
            out.append({"mount": d["mount"], "name": d["name"], "speed": DISK_SPEEDS[d["mount"]]})
    return 200, {"disks": out}


def stop_preview(w, now, p):
    pids = [w.preview["pid"]] if w.preview else []
    w.preview = None
    return 200, {"ok": True, "signalled": pids}


def live_frame(w, now, q):
    if w.preview:
        source, label = "preview-" + w.preview["kind"], w.preview["label"]
        g, fmt, n = int((now - w.preview["start"]) * FPS), "Mono12p", None
        objs, seg, k, wd, hg, seed = [], seg_name(math.floor(now / 2) * 2), g % 50, W, H, 1
    elif w.run and w.live and w.live.total(now):
        n = w.live
        source = "simulated-night" if w.run["emulator"] else "night"
        label = ("simulated night: %s, read from the raw files" % w.run.get("camera_label", "") if w.run["emulator"] else
                 "night: real camera, latest frame written on the disk (camera not disturbed)")
        g, seg, k, _ = n.locate(n.total(now) - 1, now)
        objs, fmt, wd, hg, seed = n.active(g), n.fmt, n.w, n.h, n.sky
    else:
        raise ValueError("no acquisition running: start a night or a preview")
    meta = {"w": wd, "h": hg, "fmt": fmt, "segment": seg, "frame_in_segment": k, "mtime": iso(now), "fps": FPS, "srv": {"read": 0.3, "zero": 0.4}}
    png, meta = render(seed, wd, hg, objs, g, q, meta)
    meta.update(source=source, source_label=label, zero_pct=demo_zero_pct(w, now))
    return png, meta


def demo_zero_pct(w, now):
    """Pixels at 0 of the demo camera: a clipped black (as the Geminids 2026 nights) in the scenario 'problems'."""
    if w.preview:   # the camera as it is: a noise of 7.3 levels around the black level asked in the form (0 in the .pfs)
        return round(50.0 * math.erfc(w.preview.get("black", 0.0) / (7.3 * math.sqrt(2))) * (1 + 0.04 * hrand(int(now / 20), 9)), 2)
    return round((53.1 if w.problems else 0.02) + 0.3 * hrand(int(now / 20), 9), 2)


def black_measure(w, now):
    """As the real server: a noise of 7.3 levels around the black level of the preview, cut at 0."""
    if not (w.preview or w.run):
        return 409, {"error": "no acquisition running"}
    if w.preview and now - w.preview["start"] < 2:
        return 409, {"error": "no frame yet: no session_*.json"}
    b = w.preview.get("black", 0.0) if w.preview else (0.0 if w.problems else 48.0)
    return 200, {"source": "preview-" + w.preview["kind"] if w.preview else "night", "real": True, "folder": "/dev/shm/meteor_preview/live",
                 "segment": "seg_demo.bin", "frame": int(now * 25) % 2974, "pixel_format": "Mono12p", "zero_pct": demo_zero_pct(w, now),
                 "low": max(0, round(b - 24)), "median": max(0, round(b)), "high": round(b + 24), "step": 1, "samples": 135530}


def compress_estimate(w, now):
    """As the real server: measured values of the Geminids 2026 camera, a clipped sky compresses much better."""
    if not (w.preview or w.run):
        return 409, {"error": "no acquisition running: start a camera preview, the estimate is measured on its frames"}
    z = demo_zero_pct(w, now)
    clipped = z >= 1.0
    source = "preview-" + w.preview["kind"] if w.preview else "simulated-night" if w.run["emulator"] else "night"
    return 200, {"source": source, "source_label": "", "real": source in ("preview-camera", "night"),
                 "pixel_format": "Mono12p", "frame_bytes": 3456000, "fps": 24.78, "frames": 4, "need_mbps": 85.6, "zero_pct": z,
                 "codecs": {"zstd": {"available": True, "library": "compression.zstd", "ratio": 3.86 if clipped else 2.05, "exact": True,
                                     "comp_mbps": 377, "dec_mbps": 359},
                            "lz4": {"available": True, "library": "lz4", "ratio": 2.72 if clipped else 1.78, "exact": True,
                                    "comp_mbps": 166, "dec_mbps": 151}}}


# as measured on a Raspberry Pi 5, 1920 x 1200 Mono12p, compared (frames per second, kB per frame)
CODEC_RUN = {}   # the measure of this mock: {"camera", "quality", "t"}
CODEC_KNOWN = {}
CODEC_DEMO = {"high": {"ultrafast": (32, 23), "superfast": (24, 16), "veryfast": (24, 11), "fast": (20, 11)},
              "lossless": {"ultrafast": (50, 84), "superfast": (30, 61), "veryfast": (25, 59), "fast": (16, 58)},
              "h264_10_lossless": {"ultrafast": (30, 694), "superfast": (15, 592), "veryfast": (12, 585), "fast": (8, 580)},
              "h264_10_high": {"ultrafast": (26, 126)},
              "h265_8_lossless": {"ultrafast": (14, 80), "superfast": (11, 76), "veryfast": (7, 74), "fast": (5, 73)},
              "h265_10_lossless": {"ultrafast": (6, 666), "superfast": (5, 650), "veryfast": (3, 640), "fast": (2, 630)},
              "h265_12_lossless": {"ultrafast": (4, 1303), "superfast": (3, 1290), "veryfast": (2, 1280), "fast": (1.5, 1270)},
              "h265_8_high": {"superfast": (8, 9)}, "h265_10_high": {"superfast": (2, 102)}, "h265_12_high": {"superfast": (2, 100)},
              "ffv1_8": {"standard": (110, 106)}, "ffv1_10": {"standard": (45, 726)}, "ffv1_12": {"standard": (28, 1181)}}


def codec_known(w, now):
    r = CODEC_RUN
    if r:
        k = CODEC_KNOWN.setdefault(r["camera"], {"w": 1920, "h": 1200, "fmt": "Mono12p", "fps": 24.78, "real": True, "speeds": {}})
        for i, (s, (fps, kb)) in enumerate(CODEC_DEMO[r["quality"]].items()):
            if now - r["t"] > 1.5 * (i + 1):
                k["speeds"].setdefault(r["quality"], {})[s] = {"fps": fps, "kb": kb, "t": iso(now)}
        if now - r["t"] > 6:
            r.clear()
    return CODEC_KNOWN


def codec_state(w, now):
    known, r = codec_known(w, now), CODEC_RUN
    return {"camera": r.get("camera"), "quality": r.get("quality"), "busy": bool(r), "step": ["ultrafast", "superfast", "veryfast", "fast"][min(3, int((now - r["t"]) / 1.5))] if r else "",
            "error": None, "known": known}


def codec_measure(w, now, p):
    if w.run:
        return 409, {"error": "a camera records: the encoder is measured when none does (it takes every core for half a minute)"}
    if CODEC_RUN:
        return 409, {"error": "a measure of the encoder runs already"}
    if not w.preview:
        return 409, {"error": "this camera is not previewed", "idle": True}
    CODEC_RUN.update(camera=p.get("camera"), quality=p.get("quality"), t=now)
    return 200, {"ok": True, "frames": 50}


def encoder_demo(run, now):
    """The encoder of the night of this mock, as codec.info says it: a segment of 2 min every 2 min, encoded at the speed of CODEC_DEMO."""
    c = run.get("codec")
    if not c:
        return None
    live, t = not run.get("stop_at"), min(now, run.get("stop_at") or now) - run["t0"]
    rate, kb = CODEC_DEMO[c["quality"]][c["speed"]]
    raw, done = 2.65e9, int(max(0.0, min(t - 120, (t - 120) * rate / 24.78)) // 120) if live else int(t // 120)
    closed = int(t // 120)
    wait = closed - done
    return {"codec": c, "mode": "full", "why": None, "phase": "starting" if t < 5 else "encoding" if wait else "idle" if live else "done", "lack": None, "age_s": 2.0, "starts": 1,
            "waiting": wait, "waiting_bytes": wait * raw, "late_s": t - 120 * (done + 1) if wait else None, "late_for": t - 120 * (done + 1) if wait else None, "late": wait > 0 and t - 120 * (done + 1) > 600, "late_after": 600.0,
            "rate": float(rate) if done else None, "fps": 24.78, "share": kb * 1e3 * 2974 / raw, "files": done, "raw_bytes": done * raw, "bytes": done * kb * 1e3 * 2974,
            "failed": 0, "failure": None}


def demo_black(w, now):
    if not (w.preview or w.run):
        return None
    z = demo_zero_pct(w, now)
    source = "preview-" + w.preview["kind"] if w.preview else "simulated-night" if w.run["emulator"] else "night"
    return {"zero_pct": z, "clipped": z >= 1.0, "limit_pct": 1.0, "source": source,
            "real": source in ("preview-camera", "night"),
            "segment": seg_name(math.floor(now / 2) * 2), "frame_in_segment": 0, "time": iso(now)}


# ------------------------------------------------------------------------------------------------------------------ #
# FMDT presets, live settings
# ------------------------------------------------------------------------------------------------------------------ #

FMDT_PARAMS = [("hyst_lo", "FMDT_HYST_LO", "--ccl-hyst-lo", (0, 255), True), ("hyst_hi", "FMDT_HYST_HI", "--ccl-hyst-hi", (0, 255), True),
               ("knn_d", "FMDT_KNN_D", "--knn-d", (1, 1000), False), ("trk_ddev", "FMDT_TRK_DDEV", "--trk-ddev", (0.1, 100), False)]
RN_FMDT = {"hyst_lo": "12", "hyst_hi": "22", "knn_d": "40", "trk_ddev": "7"}


def check_fmdt_params(d):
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


def apply_fmdt_live(w, now, p):
    if not w.run:
        return 409, {"error": "no night running"}
    vals, err = check_fmdt_params(p.get("values") or {})
    if err:
        return 400, {"error": err}
    opts = " ".join(str(p.get("opts") or "").split())
    bad = [i for i in check_options({"fmdt_live": opts}) if i["level"] == "error"]
    if bad:
        return 400, {"error": "; ".join(i["msg"] for i in bad)}
    w.fmdt_params, w.fmdt_live_opts = vals, opts
    w.fmdt_applied.append({"t": iso(now), "values": vals, "opts": opts, "preset": p.get("preset")})
    return 200, {"ok": True, "pid": w.run["pid"] + 88, "file": STATE_DIR + "/fmdt_live.env", "values": vals, "opts": opts}


def fmdt_pause(w, now, p):
    if not w.run:
        return 409, {"error": "no night running"}
    paused = bool(p.get("paused"))
    w.fmdt_paused = (w.fmdt_paused or now) if paused else None
    return 200, {"ok": True, "paused": paused}


# ------------------------------------------------------------------------------------------------------------------ #
# Replay
# ------------------------------------------------------------------------------------------------------------------ #

def get_night(w, folder):
    n = w.nights.get(folder)
    if not n:
        raise ValueError("folder not allowed: %s" % folder)
    return n


def replay_sources(w, now):
    rec = []
    for n in w.nights.values():
        tot = n.total(now)
        if not tot:
            continue
        nseg = n.nseg(tot)
        live = bool(w.run) and n is w.live
        rec.append({"folder": n.folder, "segments": nseg, "gb": round(tot * n.frame_bytes() / (n.ratio or 1) / 1e9, 1), "start": n.start,
                    "compressed": nseg if n.ratio else 0, **({"ratio": n.ratio} if n.ratio else {}),
                    "end": n.start + n.shift(nseg - 1) + (nseg - 1) * n.L / n.fps + 60, "clips": len(n.meteors(now)), "w": n.w, "h": n.h, "fmt": n.fmt,
                    "frames": tot, "hours": round(tot / n.fps / 3600, 3), "labels": gt_count_folder(n.folder),
                    "disk": os.path.basename(n.disk), "kind": "night", "name": n.name, "running": live,
                    "simulated": n.kind == "demo night", "camera": "Demo camera" if n.kind == "demo night" else "acA1920-40um"})
    rec.sort(key=lambda x: x["start"], reverse=True)
    cur = w.live.folder if w.run and w.live else None
    return {"running": cur, "running_all": [cur] if cur else [], "nights": rec}


FOLLOW_LOCK = threading.Lock()


def gen_of(n, now):
    """What names the numbers of the frames of a night (replay.Index.gen): here the segments never move."""
    return "%d.%012x.%d" % (len(n.bands(now)), 0, n.total(now))


def replay_info(w, now, q):
    n = get_night(w, q.get("folder", [""])[0])
    live = bool(w.run) and n is w.live
    allt = q.get("all", ["0"])[0] == "1"
    if not n.live and allt in n.info_cache:
        return n.info_cache[allt]
    trk = n.tracks(now)
    det = [{k: v for k, v in t.items() if k[0] != "_"} for t in trk if allt or t["type"] == "meteor"]
    res = {"kind": "night", "folder": n.folder, "name": n.name, "total": n.total(now), "fps": n.fps, "w": n.w, "h": n.h, "fmt": n.fmt,
           "bands": n.bands(now), "kept": n.kept, "holes": n.holes(now), "live": live, "detected": det, "simulated": n.kind == "demo night", "detector": "FMDT",
           "gen": gen_of(n, now)}
    if n.live:
        if "since" in q:   # as the real dashboard: the page that follows the night is sent what changed (review.Followed)
            with FOLLOW_LOCK:
                fol = n.__dict__.setdefault("followed", review.Followed())
                fol.update([{k: v for k, v in t.items() if k[0] != "_"} for t in trk])
                res.update(fol.answer(q["since"][0], allt))
        return res
    body = json.dumps(res, separators=(",", ":")).encode()   # a recorded night never changes: encoded once
    n.info_cache[allt] = body
    return body


def replay_frame(w, now, q):
    n = get_night(w, q.get("folder", [""])[0])
    g = int(q.get("g", ["0"])[0])
    tot = n.total(now)
    if g < 0:
        g = tot - 1
    g, seg, k, frames = n.locate(g, now)
    event = any(a <= g <= b for a, b in n.kept)
    if g // n.L in n.gone and not event:
        raise replay.NotKept("frame %d was not kept: only the frames around the meteors of this night were (segment %s)" % (g, seg))
    meta = {"g": g, "w": n.w, "h": n.h, "fmt": n.fmt, "segment": seg, "frame": k, "frames": frames, "utc": n.utc_of(g), "total": tot}
    if event:
        meta["event"] = "evt_demo_L1_F%d" % n.kept[0][0]
    return render(n.sky, n.w, n.h, n.active(g), g, q, meta)


class VideoNight:
    """A night of the demo as video.py reads one: its frames at full size, 8 bits (the sky and the objects drawn)."""

    def __init__(self, n, now):
        self.n, self.total = n, n.total(now)
        self.segs = [types.SimpleNamespace(fps=25.0)]

    def frame(self, g):
        n = self.n
        buf = bytearray(sky(n.sky, n.w, n.h, 1, (g * 7 + g // 3) % VARIANTS))
        draw_objects(buf, n.w, n.h, 1, n.active(g), g)
        return bytes(buf), {"w": n.w, "h": n.h, "fmt": "Mono8", "utc": n.utc_of(g)}


VIDEO_LOCK = threading.Lock()


def replay_video(w, now, q, out=None, say=None, most=None):
    """The real video of meteorlink/recording/video.py, of the frames of a demo night (as review.replay_video)."""
    codec = video.available()
    if not codec:
        raise video.VideoError("no video on this machine: ffmpeg is not installed")
    try:
        a, b = int(q.get("a", [""])[0]), int(q.get("b", [""])[0])
    except ValueError:
        raise video.VideoError("bad parameter")
    folder = q.get("folder", [""])[0]
    n = VideoNight(get_night(w, folder), now)
    s = video.settings(q)
    a0, b0, vw, vh, _ = video.plan(n, a, b, s, most)
    sim = get_night(w, folder)   # (as review.replay_video: no video through a hole, nor of frames that were not kept)
    for g, sec, _new in sim.holes(now):
        if a0 < g <= b0 and sec >= replay.HOLE_S:
            raise video.VideoError("nothing was recorded for %s between frames %d and %d: make a video of one side" % (review._span(sec), g, g + 1))
    if any(g // sim.L in sim.gone and not any(x <= g <= y for x, y in sim.kept) for g in (a0, b0)):
        raise video.VideoError("frames of this range were not kept: only the frames around the meteors of this night were")
    if out is None:
        return {"first": a0, "last": b0, "frames": b0 - a0 + 1, "width": vw, "height": vh, "codec": codec, "max_frames": most}
    info = video.make(n, a0, b0, s, out, say=say, most=most, about={"title": "Night %s (demo): frames %d to %d" % (os.path.basename(folder), a0 + 1, b0 + 1)})
    info["name"] = "night_%s_%d-%d.mp4" % (re.sub(r"[^\w.-]", "_", os.path.basename(folder), flags=re.ASCII), a0 + 1, b0 + 1)
    return info


# ------------------------------------------------------------------------------------------------------------------ #
# Ground truth: the real groundtruth.Store, files in the temporary folder
# ------------------------------------------------------------------------------------------------------------------ #

def gt_path_folder(folder):
    return os.path.join(TMP, "nights", re.sub(r"[^\w.-]", "_", folder.strip("/")), "ground_truth.json")


def _gt_count(path):
    try:
        with open(path) as f:
            return len(json.load(f).get("entries", []))
    except (OSError, ValueError):
        return 0


def gt_count_folder(folder):
    return _gt_count(gt_path_folder(folder))


class GtContext:
    """As review.GtContext: the labels of one night, its own file. Simplification: a label is located by its frame of
    the timeline."""

    def __init__(self, w, a, now):
        get = lambda k: (a.get(k)[0] if isinstance(a.get(k), list) else a.get(k)) or ""
        self.w, self.now, self.folder = w, now, get("folder")
        self.night = get_night(w, self.folder)
        self.kind = "night"
        name = self.night.name
        self.store = groundtruth.store(gt_path_folder(self.folder), os.path.join(TMP, "backup", "night_%s.json" % name),
                                       {"scope": "night", "night": name, "folder": self.folder})
        self.total = self.night.total(now)

    def size(self):
        return (self.night.w, self.night.h)

    def markers(self):
        out, when = [], {}
        for e in self.store.load():
            base = {k: e.get(k) for k in ("id", "num", "class", "note", "origin", "fmdt", "links", "unlinks", "xbeg", "ybeg", "xend", "yend",
                                           "modified_utc", "author", "created_by")}
            gb, ge = e.get("frame_beg"), e.get("frame_end")
            if gb is None:
                continue
            when[e["id"]] = (gb, e.get("num") or 0)
            out.append(dict(base, gbeg=gb, gend=max(gb, ge if ge is not None else gb), utc=e.get("utc_beg")))
        rank = {i: n + 1 for n, i in enumerate(sorted(when, key=when.get))}
        for m in out:
            m["num"] = rank[m["id"]]
        return sorted(out, key=lambda m: m["gbeg"])

    def native(self, gbeg, gend):
        return night_native(self.night, gbeg, gend, self.now)


def night_native(n, gbeg, gend, now):
    out = {}
    for tag, g in (("beg", gbeg), ("end", gend)):
        g, seg, k, _ = n.locate(g, now)
        utc = n.utc_of(g)
        out.update({"seg_" + tag: seg, "k_" + tag: k, "utc_" + tag: round(utc, 6),
                    "time_" + tag: dt.datetime.fromtimestamp(utc, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                    "frame_" + tag: g})
    return out


def gt_list(w, a, now):
    c = GtContext(w, a, now)
    wd, hg = c.size()
    return {"kind": c.kind, "entries": c.markers(), "file": c.store.path, "backup": c.store.backup, "history": c.store.history,
            "classes": groundtruth.CLASSES, "can_undo": c.store.can_undo(), "can_redo": c.store.can_redo(), "shared": False,
            "w": wd, "h": hg, "gen": gen_of(c.night, now)}


GT_LINK_RE = re.compile(r"^[nv]:[A-Za-z0-9_.:\- ]{1,200}$")


def gt_save(w, now, p):
    c = GtContext(w, p, now)
    e = p.get("entry") or {}
    if e.get("class") not in groundtruth.CLASSES:
        return 400, {"error": "class must be one of: %s" % ", ".join(groundtruth.CLASSES)}
    try:
        gb, ge = int(e["gbeg"]), int(e["gend"])
    except (KeyError, TypeError, ValueError):
        return 400, {"error": "gbeg and gend (frames of the timeline) are required"}
    gens = p.get("gen") if isinstance(p.get("gen"), list) else [p.get("gen")]
    if not gens or not all(isinstance(g, str) and review.replay.GEN_RE.fullmatch(g) for g in gens):   # as the real dashboard (review.gt_save)
        return 400, {"error": "gen is required: the state of the night the frames were read in, as /api/replay/info and /api/gt give it"}
    if not 0 <= gb <= ge < c.total:
        return 400, {"error": "frames out of the timeline: %d-%d (0-%d)" % (gb, ge, c.total - 1)}
    wd, hg = c.size()
    rec = {"class": e["class"], "note": str(e.get("note") or "")[:500]}
    for k, lim in (("xbeg", wd), ("ybeg", hg), ("xend", wd), ("yend", hg)):
        v = e.get(k)
        if v is not None:
            try:
                v = round(max(0.0, min(float(lim), float(v))), 1)
            except (TypeError, ValueError):
                return 400, {"error": "bad %s" % k}
        rec[k] = v
    rec.update(c.native(gb, ge))
    for k in ("links", "unlinks"):
        v = e.get(k)
        if v is None:
            continue
        if not (isinstance(v, list) and len(v) <= 500 and all(isinstance(x, str) and GT_LINK_RE.match(x) for x in v)):
            return 400, {"error": "bad %s" % k}
        rec[k] = sorted(set(v))
    old = c.store.get(e["id"]) if e.get("id") else None
    if e.get("id") and not old:
        return 404, {"error": "this ground truth entry does not exist any more"}
    if old:
        rec.update(id=old["id"], origin=old.get("origin"), fmdt=old.get("fmdt"))
        for k in ("links", "unlinks"):
            rec.setdefault(k, old.get(k) or [])
    else:
        o = e.get("origin") if isinstance(e.get("origin"), dict) else {}
        rec["origin"] = {k: o[k] for k in ("kind", "launch", "run", "tid", "night") if o.get(k) is not None} or {"kind": "manual"}
        f = e.get("fmdt") if isinstance(e.get("fmdt"), dict) else None
        if f:
            rec["fmdt"] = {k: f.get(k) for k in ("type", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend")}
    saved = c.store.put(rec, p.get("author"))
    return 200, {"ok": True, "id": saved["id"], "seq": c.store.last_seq, "gt": gt_list(w, p, now)}


def gt_delete(w, now, p):
    c = GtContext(w, p, now)
    try:
        c.store.delete(str(p.get("id") or ""), p.get("author"))
    except KeyError as ex:
        return 404, {"error": str(ex.args[0])}
    return 200, {"ok": True, "seq": c.store.last_seq, "gt": gt_list(w, p, now)}


def gt_step(w, now, p, redo):
    c = GtContext(w, p, now)
    seq = p.get("seq")
    try:
        r = (c.store.redo if redo else c.store.undo)(int(seq) if seq is not None else None, p.get("author"))
    except (TypeError, ValueError):
        return 400, {"error": "bad seq"}
    except KeyError as ex:
        return 400, {"error": str(ex.args[0])}
    e = (r.get("after") if redo else r.get("before")) or {}
    return 200, {"ok": True, "redone" if redo else "undone": r.get("action"), "seq": r.get("seq"), "id": e.get("id"),
                 "gt": gt_list(w, p, now)}


class PropNight:
    """What proposal.py reads of a night (its segments: start, frames, rate), from the timeline of a simulated one.
    Simplification: a label of another ground truth is placed by its time only."""
    def __init__(self, n, now):
        B = n.bands(now)
        self.segs = [types.SimpleNamespace(path="seg_%d" % i, utc0=b[2], n=b[1], fps=n.fps) for i, b in enumerate(B)]
        self.starts = [b[0] for b in B]

    def refresh(self, max_age=1.0):
        pass

    def label_g(self, seg, k, utc, idx=None):
        return proposal.g_of_utc(self, utc)


def gt_proposal(w, now, p):
    c = GtContext(w, p, now)
    if c.kind != "night":
        return 400, {"error": "a proposal is compared with the ground truth of a recorded night, not of the demo videos"}
    try:
        return 200, proposal.proposal(p.get("file"), PropNight(c.night, now), c.markers(), c.size())
    except proposal.ProposalError as ex:
        return 400, {"error": str(ex)}


def gt_export(w, now, q):
    c = GtContext(w, q, now)
    video = q.get("video", [""])[0]
    if c.kind == "videos":
        if not video:
            raise ValueError("video=<file name> is required for the demo videos")
        objs = [dict(e) for e in c.store.load() if e.get("video") == video]
        name = os.path.splitext(video)[0] + "_gt.txt"
    else:
        objs = [dict(m, fbeg=m["gbeg"], fend=m["gend"]) for m in c.markers()]
        name = "%s_gt.txt" % os.path.basename(os.path.normpath(c.folder))
    return groundtruth.fmdt_lines(objs), name


def write_store(path, header, entries):
    """A ground truth file as groundtruth.Store writes it (no history: these labels were 'made before')."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    doc = {"format": groundtruth.FORMAT, "version": 1, "classes": groundtruth.CLASSES}
    doc.update(header)
    doc.update(modified_utc=entries[-1]["modified_utc"] if entries else iso(0), next_num=len(entries) + 1, entries=entries)
    with open(path, "w") as f:
        json.dump(doc, f, indent=1)


def seed_ground_truth(w):
    """Night 13: most FMDT meteors reviewed (meteor / false positive), the end of the night not reviewed yet, a few
    objects FMDT did not see (satellites, planes, faint meteors). Night 12: only its first meteors."""
    rng = random.Random(SEED + 99)
    hexid = lambda: "%08x" % rng.getrandbits(32)

    def from_track(n, t, cls, when, links=None, gend=None, pend=None, note=""):
        ge = gend if gend is not None else t["gend"]
        xe, ye = pend if pend else (t["xend"], t["yend"])
        e = {"class": cls, "note": note, "xbeg": t["xbeg"], "ybeg": t["ybeg"], "xend": xe, "yend": ye}
        e.update(night_native(n, t["gbeg"], ge, 0))
        e.update(links=links or [], unlinks=[], origin={"kind": "fmdt", "launch": t["launch"], "run": t["run"], "tid": t["tid"], "night": n.name},
                 fmdt={k: t[k] for k in ("type", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend")}, modified_utc=iso(when), id=hexid(),
                 created_utc=iso(when))
        return e

    def manual(n, cls, gb, ge, xb, yb, xe, ye, when, note=""):
        e = {"class": cls, "note": note, "xbeg": xb, "ybeg": yb, "xend": xe, "yend": ye}
        e.update(night_native(n, gb, ge, 0))
        e.update(links=[], unlinks=[], origin={"kind": "manual"}, fmdt=None, modified_utc=iso(when), id=hexid(), created_utc=iso(when))
        return e

    for n, reviewed_until, n_manual in ((w.n13, 0.86, True), (w.n12, 0.07, False)):
        t0, entries = n.start + n.fixed / n.fps + 7 * 3600, []
        by_tid = {t["tid"]: t for t in n.meteor_list}
        pieces = {t["_piece_of"]: t for t in n.meteor_list if t.get("_piece_of")}
        for i, t in enumerate(n.meteor_list):
            if t.get("_piece_of") in by_tid or t["gbeg"] > reviewed_until * n.fixed or (rng.random() < 0.035 and t["tid"] not in pieces):
                continue   # second piece of a cut meteor (tied to the first one), or not reviewed yet
            when = t0 + i * 9
            if t["tid"] in pieces:   # one object, two FMDT tracks: the label covers both, the second one is linked by hand
                p2 = pieces[t["tid"]]
                entries.append(from_track(n, t, "meteor", when, ["n:%s:%d:%d" % (p2["launch"], p2["run"], p2["tid"])], p2["gend"],
                                          (p2["xend"], p2["yend"]), "cut in two tracks by FMDT"))
            else:
                fp = rng.random() < 0.09
                entries.append(from_track(n, t, "false positive" if fp else "meteor", when,
                                          note=rng.choice(["", "", "plane light", "hot pixels", "cloud edge"]) if fp else ""))
        if n_manual:
            when = t0 + 4000
            for k in range(6):   # satellites: slow, long, faint
                gb = int((0.05 + 0.13 * k) * n.fixed) + rng.randint(0, 4000)
                dur = rng.randint(1500, 2600)
                xb, yb = rng.uniform(100, 700), rng.uniform(80, n.h - 80)
                xe, ye = xb + rng.uniform(900, 1150), min(n.h - 20.0, max(20.0, yb + rng.uniform(-300, 300)))
                o = n.add_extra("satellite", gb, gb + dur, round(xb, 1), round(yb, 1), round(xe, 1), round(ye, 1))
                entries.append(manual(n, "satellite", o["gbeg"], o["gend"], o["xbeg"], o["ybeg"], o["xend"], o["yend"], when + k))
            for k in range(4):   # planes: a flashing light crossing the image
                gb = int((0.12 + 0.2 * k) * n.fixed) + rng.randint(0, 3000)
                dur = rng.randint(500, 900)
                yb = rng.uniform(200, n.h - 200)
                o = n.add_extra("plane", gb, gb + dur, 30.0 if k % 2 else n.w - 30.0, round(yb, 1), n.w - 30.0 if k % 2 else 30.0,
                                round(yb + rng.uniform(-150, 150), 1))
                entries.append(manual(n, "plane", o["gbeg"], o["gend"], o["xbeg"], o["ybeg"], o["xend"], o["yend"], when + 10 + k,
                                      "flashing light" if k == 0 else ""))
            for k in range(5):   # meteors too faint for FMDT
                m = make_meteor(rng, int((0.1 + 0.15 * k) * n.fixed) + rng.randint(0, 2000), n.w, n.h, faint=True)
                p = m["pts"]
                o = n.add_extra("missed", m["gbeg"], m["gend"], p[0][1], p[0][2], p[-1][1], p[-1][2])
                entries.append(manual(n, "meteor", o["gbeg"], o["gend"], o["xbeg"], o["ybeg"], o["xend"], o["yend"], when + 20 + k, "faint"))
            gb = int(0.41 * n.fixed)
            o = n.add_extra("other", gb, gb + 220, 1502.0, 310.0, 1502.0, 310.0)
            entries.append(manual(n, "other", o["gbeg"], o["gend"], o["xbeg"], o["ybeg"], o["xend"], o["yend"], when + 30, "reflection?"))
            st = next(t for t in n.tracks_all if t["type"] == "star" and t["gbeg"] > 0.3 * n.fixed)
            entries.append(from_track(n, st, "star", when + 31))
        entries.sort(key=lambda e: e["modified_utc"])
        for i, e in enumerate(entries):
            e["num"] = i + 1
            if n_manual and i >= len(entries) // 3:   # who made it: the first third dates from before the names (no author)
                e["author"] = e["created_by"] = "Alice" if i < 2 * len(entries) // 3 else "Bob"
        write_store(gt_path_folder(n.folder), {"scope": "night", "night": n.name, "folder": n.folder}, entries)


# ------------------------------------------------------------------------------------------------------------------ #
# Sounds
# ------------------------------------------------------------------------------------------------------------------ #

N = {"C4": 261.6, "D4": 293.7, "E4": 329.6, "F4": 349.2, "G4": 392.0, "A4": 440.0, "B4": 493.9, "C5": 523.3, "D5": 587.3, "E5": 659.3,
     "F5": 698.5, "G5": 784.0, "A5": 880.0, "C6": 1046.5, "G3": 196.0, "D#5": 622.3, "A3": 220.0}
CATALOG = [   # id, label, notes [(frequency Hz or 0 for a rest, seconds)]: simple sine notes, one tune per id
    ("chime", "chime", [(N["E5"], 0.2), (N["A5"], 0.3)]),
    ("duck", "duck (coin coin)", [(N["A3"], 0.16), (0, 0.08), (N["A3"], 0.16)]),
    ("cucaracha", "La Cucaracha (trumpets, 7 s)",
     [(N["G4"], 0.2), (N["G4"], 0.2), (N["G4"], 0.2), (N["C5"], 0.6), (N["E5"], 0.4), (N["G4"], 0.2), (N["G4"], 0.2), (N["G4"], 0.2),
      (N["C5"], 0.6), (N["E5"], 0.6), (0, 0.2), (N["C5"], 0.2), (N["C5"], 0.2), (N["B4"], 0.2), (N["B4"], 0.2), (N["A4"], 0.2),
      (N["A4"], 0.2), (N["G4"], 0.8), (0, 0.2), (N["G4"], 0.2), (N["G4"], 0.2), (N["G4"], 0.2), (N["B4"], 0.6), (N["D5"], 0.4)]),
    ("cucaracha_horn", "La Cucaracha car horn (short)",
     [(N["G4"], 0.15), (N["G4"], 0.15), (N["G4"], 0.15), (N["C5"], 0.4), (N["E5"], 0.35), (N["G4"], 0.15), (N["G4"], 0.15),
      (N["G4"], 0.15), (N["C5"], 0.4), (N["E5"], 0.5)]),
    ("alarm", "alarm (two tones, urgent)", [(N["A5"], 0.25), (N["D#5"], 0.25)] * 3),
    ("beeps", "three low beeps", [(N["A4"], 0.18), (0, 0.1)] * 3),
    ("warning", "two soft falling notes", [(N["E5"], 0.3), (N["C5"], 0.4)]),
    ("bell", "soft bell", [(N["C6"], 1.4)]),
]
WAVS = {}
SR = 22050
REAL = {"dir": None, "dur": {}}   # the bank of sounds.py, rendered once when an interpreter with numpy is found


def render_real_bank():
    """The demo plays the same sounds as meteor: sounds.py renders its bank into a temporary folder. It needs numpy,
    which this server does not: the first interpreter that has it does the job; with none, the sine tunes below stay."""
    out = os.path.join(TMP, "sounds")   # removed with the rest of the demo when the server stops
    code = "import sys; sys.path.insert(0, sys.argv[1]); from meteorlink.machine import sounds; sounds.BANK_DIR = sys.argv[2]; sounds.build_bank()"
    for exe in [sys.executable, "/usr/bin/python3"] + ["python3.%d" % v for v in range(15, 8, -1)]:
        try:
            subprocess.run([exe, "-c", code, os.path.dirname(HERE), out], timeout=180, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            continue
        dur = {}
        for c in CATALOG:
            try:
                with wave.open(os.path.join(out, c[0] + ".wav")) as wv:
                    dur[c[0]] = round(wv.getnframes() / wv.getframerate(), 2)
            except (OSError, wave.Error, EOFError):
                pass
        if dur:
            REAL["dur"], REAL["dir"] = dur, out
            print("sounds: the bank of sounds.py, rendered by %s" % exe, flush=True)
            return
    print("sounds: no interpreter with numpy, simple sine tunes instead of the bank of sounds.py", flush=True)


def sound_dur(c):
    return REAL["dur"].get(c[0], round(sum(d for _, d in c[2]), 2))


def wav_bytes(sid):
    notes = next((c[2] for c in CATALOG if c[0] == sid), None)
    if notes is None:
        return None
    if sid in REAL["dur"]:
        with open(os.path.join(REAL["dir"], sid + ".wav"), "rb") as f:
            return f.read()
    if sid not in WAVS:
        fr = []
        for f, d in notes:
            n, fade = int(SR * d), int(SR * 0.012)
            long_decay = sid == "bell"
            for i in range(n):
                env = min(1.0, i / fade, (n - 1 - i) / fade) * (math.exp(-3.0 * i / n) if long_decay else 1.0)
                fr.append(0.45 * env * (math.sin(2 * math.pi * f * i / SR) + 0.25 * math.sin(4 * math.pi * f * i / SR)) if f else 0.0)
        b = io.BytesIO()
        with wave.open(b, "wb") as wv:
            wv.setnchannels(1)
            wv.setsampwidth(2)
            wv.setframerate(SR)
            wv.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, x)) * 32767)) for x in fr))
        WAVS[sid] = b.getvalue()
    return WAVS[sid]


def sounds_get(w, now, st=None):
    st = st or build_status(w, now)
    errs = sorted(a["key"] for a in st["alerts"] if a["level"] == "error")
    ev = list(w.sound_events)
    if w.run and w.live:   # what the machine itself played: the last meteors of the running night
        ev += [{"t": ct, "msg": "meteor: " + t["clip"]} for ct, t in w.live.meteors(now)[-6:]]
    ev.sort(key=lambda e: e["t"])
    return {"settings": w.sound_settings, "catalog": [{"id": c[0], "label": c[1], "dur": sound_dur(c)} for c in CATALOG],
            "player": {"open": now < w.sound_playing_until, "playing": 1 if now < w.sound_playing_until else 0, "error": None},
            "events": ev[-30:], "errors_active": errs, "acked": sorted(w.sound_acked & set(errs)), "night_running": bool(w.run)}


def sounds_set(w, now, p):
    s, ids = w.sound_settings, {c[0] for c in CATALOG}
    try:
        for k, v in (p.get("master") or {}).items():
            if k in ("on", "night_only"):
                s["master"][k] = bool(v)
            elif k == "volume":
                s["master"][k] = max(0.0, min(1.0, float(v)))
            elif k == "repeat_min":
                s["master"][k] = max(0, min(120, int(v)))
        for r, d in (p.get("rows") or {}).items():
            if r not in s["rows"]:
                continue
            for k, v in d.items():
                if k == "on":
                    s["rows"][r][k] = bool(v)
                elif k == "volume":
                    s["rows"][r][k] = max(0.0, min(1.0, float(v)))
                elif k == "sound" and v in ids:
                    s["rows"][r][k] = v
    except (TypeError, ValueError, AttributeError) as e:
        return 500, {"error": "%s: %s" % (type(e).__name__, e)}
    return 200, sounds_get(w, now)


def sounds_test(w, now, p):
    sid = p.get("sound")
    c = next((c for c in CATALOG if c[0] == sid), None)
    if not c:
        return 404, {"error": "no such sound: %s" % sid}
    w.sound_playing_until = now + sound_dur(c)
    w.sound_events = (w.sound_events + [{"t": now, "msg": "test: %s" % sid}])[-30:]
    return 200, {"ok": True}


def sounds_ack(w, now, p):
    w.sound_acked = set(sounds_get(w, now)["errors_active"])
    return 200, {"ok": True, "acked": sorted(w.sound_acked)}


# ------------------------------------------------------------------------------------------------------------------ #
# Machine tab: indexer, audio outputs, Bluetooth
# ------------------------------------------------------------------------------------------------------------------ #

def machine_status(w, now):
    m = w.machine
    default = next((s["name"] for s in m["sinks"] if s["default"]), None)
    return {"desktop": True, "audio": True, "bluetooth": True, "indexer": dict(m["indexer"]), "sinks": [dict(s) for s in m["sinks"]], "default_sink": default,
            "adapter": {"present": True, "address": "AA:BB:CC:00:00:01", "powered": True, "discovering": m["job"]["busy"] == "scan"},
            "devices": [dict(d) for d in m["devices"]], "prefs": dict(m["prefs"]), "job": dict(m["job"]), "events": list(m["events"]),
            "reconnect": {"fails": 0, "last_msg": None, "paused": m["paused_until"] > now}, "night_running": bool(w.run),
            "keep_awake": {"last": math.floor(now / 300) * 300 if m["prefs"]["keep_awake"] else None, "count": int((now - w.t0) / 300) + 12}}


def machine_checks(w):
    c = []
    add = lambda name, ok, detail, fix=None, before=None, after=None: c.append({"name": name, "ok": ok, "detail": detail, "fix": fix, "fix_check": fix and fix.replace(" --profile ", " --check --profile ", 1), "fix_before": before, "fix_after": after})
    step = lambda *st: "~/meteorlink/install/install.sh --profile campaign --only " + ",".join(st)   # as machine.install_step()
    add("Sleep disabled", True, "sleep/suspend/hibernate targets: masked masked masked masked", step("sleep-off"))
    add("Linger (user services at boot)", True, "/var/lib/systemd/linger/user", step("linger"))
    add("Dashboard service enabled", True, "meteorlink-campaign: enabled", step("service"))
    ts = w.machine["timesource"]   # (as the real one: what chrony says it goes by, against the source chosen)
    net = (ts["servers"] or UBUNTU_NTP_IP)[0]
    ref, by = {"manual": ("00000000 ()", None), "internet": ("%s (%s)" % ("".join("%02X" % int(x) for x in net.split(".")) if net.replace(".", "").isdigit() else "C0000207", net), net)}.get(
        ts["mode"], ("47505300 (GPS)", "GPS") if not w.problems else ("0A2A0001 (10.42.0.1)", "10.42.0.1"))
    ok, detail, before = timesource.choice_check(ts["mode"], 0, ref, by)
    add("Clock on the chosen source", ok, detail, step("timesource"), before=before)
    add("Disk mounting without a desktop session", None, "rule not readable without sudo; mounted now: %s, %s" % (DISK, DISK2),
        step("polkit-disks"))
    add("Bluetooth panel in remote sessions (rfkill)", True, "/dev/rfkill group: plugdev",
        step("rfkill-udev"))
    add("Bluetooth audio without a local seat", True, HOME + "/.config/wireplumber/wireplumber.conf.d/51-bluez-no-seat.conf",
        step("bt-audio-user"))
    add("Bluetooth audio not held by the login screen", True, "no profile conflict since WirePlumber started",
        step("audio-greeter"))
    add("Jack / HDMI usable (group audio)", False, "groups: user sudo plugdev dialout",
        step("audio-group", "audio-greeter"), after="then reboot the machine (not during a night)")
    ix = w.machine["indexer"]
    add("File indexer disabled", not ix["enabled"], "localsearch-3: " + ix["unit_state"],
        step("indexer-off"), after="or the switch of the Indexer section above")
    return c


def machine_net(w, now):
    """The interfaces, the Wi-Fi access point and the RDP server: the recorded outputs of the tools go through the real
    machine.net_gather / net_view, so the shape is the real one. finished / running: the machine as it is (Internet by
    the Ethernet of a box, the access point with 3 devices, the browser being the second one); problems: no Internet
    (the cable of the box unplugged), the access point does not start at boot, the RDP service is active but nothing
    listens; idle: GNOME Remote Desktop is not installed."""
    S, over = net_samples, {}
    no_rdp = "".join(l + "\n" for l in S.SS.splitlines() if ":3389 " not in l)
    if w.scenario == "problems":
        over = {"nm_conn": S.NM_CONN.replace("autoconnect:yes", "autoconnect:no"), "ss": no_rdp}
    elif w.scenario == "idle":
        over = {"grdctl_bin": S.MISSING, "ss": no_rdp, "system_unit": (3, "inactive\n"), "system_enabled": (1, "not-found\n")}
    age = int(now - w.t0)   # the devices stay connected while the demo runs
    over["stations"] = S.station("a4:83:e7:12:9c:05", -48, "144.4", 5234 + age) + S.station("f0:18:98:3b:77:d2", -52 - int(now / 7) % 3, "144.4", 1234 + age) + \
        S.station("3c:22:fb:a0:41:6e", -67, "72.2", 311 + age, 4120)
    if w.scenario == "problems":   # no Internet: the Ethernet cable of the box unplugged
        over.update(routes="", connectivity="none\n", nm_device=S.NM_DEVICE.replace("enp86s0:ethernet:connected:netplan-enp86s0", "enp86s0:ethernet:unavailable:"),
                    ip_link=S.IP_LINK.replace("<BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP", "<NO-CARRIER,BROADCAST,MULTICAST,UP> mtu 1500 qdisc fq_codel state DOWN"))
    over = net_roles_over(w, over)
    rn = S.runner(**over)
    v = machine.net_view(machine.net_gather(rn), S.YOU, "10.42.0.1:8080", machine.client_iface(rn, S.YOU))
    v["change"] = net_change_state(w, now)
    return v


# ---- changing the role of an interface: the real checks (netconf.validate); the change waits ROLLBACK_S to be kept,
# then it is written into the recorded outputs (the way back in of the demo: none, every interface can be changed) ----
def net_cfg(w):
    if not hasattr(w, "netcfg"):
        w.netcfg = {"roles": {}, "pending": None, "last": None}
    return w.netcfg


def net_roles_over(w, over):
    """The recorded outputs with the roles kept in the demo: an Ethernet port gets the connection meteorlink-<port>."""
    S, roles = net_samples, net_cfg(w)["roles"]
    p = net_cfg(w)["pending"]
    roles = dict(roles, **({p["clean"]["iface"]: p["clean"]} if p else {}))   # a change waiting is in place already
    if not roles:
        return over
    dev, act, addrs = over.get("nm_device", S.NM_DEVICE), S.NM_ACTIVE, S.IP_ADDRS
    for ifc, c in roles.items():
        if c["kind"] == "wifi":
            dev, act, addrs = wifi_over(over, c, dev, act, addrs)
            continue
        name, uuid = netconf.PREFIX + ifc, "demo-" + ifc
        dev = "".join(("%s:ethernet:connected:%s\n" % (ifc, name)) if l.split(":")[0] == ifc else l + "\n" for l in dev.splitlines())
        act = "".join(l + "\n" for l in act.splitlines() if l.split(":")[-1] != ifc) + "%s:%s:802-3-ethernet:%s\n" % (name, uuid, ifc)
        method = "shared" if c["role"] == "server" else "auto" if c["method"] == "dhcp" else "manual"
        over["nm_iface:" + uuid] = "connection.id:%s\nconnection.type:802-3-ethernet\nconnection.autoconnect-priority:100\nipv4.method:%s\nipv4.addresses:%s\n" % (
            name, method, c.get("address", ""))
        if c.get("address"):
            keep = [l for l in addrs.splitlines() if l.split()[1:2] != [ifc]]
            addrs = "".join(l + "\n" for l in keep) + "3: %s    inet %s brd 0.0.0.0 scope global noprefixroute %s\n" % (ifc, c["address"], ifc)
        if c["role"] == "server":
            over["neigh:" + ifc] = ""
    over.update(nm_device=dev, nm_active=act, ip_addrs=addrs)
    return over


def wifi_over(over, c, dev, act, addrs):
    """The Wi-Fi of the demo as access point with other settings, or as client of another network."""
    S, ifc = net_samples, c["iface"]
    ch = c.get("channel") or (6 if c["role"] == "client" else 13)
    iw = "Interface %s\n\taddr 02:00:5e:20:10:3e\n\tssid %s\n\ttype %s\n\tchannel %d (%d MHz), width: %s MHz, center1: %d MHz\n\ttxpower 22.00 dBm\n" % (
        ifc, c["ssid"], "AP" if c["role"] == "ap" else "managed", ch, 2407 + 5 * ch, "40" if c.get("width") == "40" else "20", 2407 + 5 * ch)
    over["iw_info"] = iw
    if c["role"] == "ap":
        over["nm_conn"] = S.NM_CONN.replace("ssid:meteor", "ssid:" + c["ssid"]).replace("channel:0", "channel:%d" % c["channel"]).replace(
            "10.42.0.1/24", c["address"])
        return dev, act, "".join(l + "\n" for l in addrs.splitlines() if l.split()[1:2] != [ifc]) + \
            "4: %s    inet %s brd 0.0.0.0 scope global noprefixroute %s\n" % (ifc, c["address"], ifc)
    name = netconf.PREFIX + "wifi-" + netconf.safe_name(c["ssid"])
    dev = "".join(("%s:wifi:connected:%s\n" % (ifc, name)) if l.split(":")[0] == ifc else l + "\n" for l in dev.splitlines())
    act = "".join(l + "\n" for l in act.splitlines() if l.split(":")[-1] != ifc) + "%s:demo-wifi:802-11-wireless:%s\n" % (name, ifc)
    over["nm_conn"] = "connection.id:%s\nconnection.autoconnect:yes\n802-11-wireless.mode:infrastructure\n802-11-wireless.ssid:%s\nipv4.method:auto\nipv4.addresses:\n" % (name, c["ssid"])
    over["nm_iface:demo-wifi"] = "connection.id:%s\nconnection.type:802-11-wireless\nconnection.autoconnect-priority:100\nipv4.method:auto\n" % name
    over.update(stations="", neigh="")
    return dev, act, "".join(l + "\n" for l in addrs.splitlines() if l.split()[1:2] != [ifc]) + \
        "4: %s    inet 192.168.50.23/24 brd 192.168.50.255 scope global dynamic noprefixroute %s\n" % (ifc, ifc)


def net_scan(w, now, q):
    """The networks around, as the demo has them: the access point sees only itself, as on meteor; a client sees more."""
    c = net_cfg(w)["roles"].get("wlp88s0f0") or {"role": "ap", "ssid": "meteor"}
    kd = c.get("security") or "psk" if c["role"] == "client" else "psk"
    nets = [{"ssid": c["ssid"], "signal": 100, "security": {"open": "", "sae": "WPA3"}.get(kd, "WPA2"), "channel": 13, "in_use": True, "kind": kd}]
    if c["role"] == "client":
        nets += [n for n in ({"ssid": "meteor-field", "signal": 71, "security": "WPA2", "channel": 1, "in_use": False, "kind": "psk"},
                             {"ssid": "Obs-WPA3", "signal": 55, "security": "WPA3", "channel": 6, "in_use": False, "kind": "sae"},
                             {"ssid": "Lab-Guest", "signal": 38, "security": "", "channel": 11, "in_use": False, "kind": "open"}) if n["ssid"] != c["ssid"]]
    return 200, {"networks": nets}


def net_known(w, now, p):
    k = net_cfg(w).setdefault("known", {})
    name = p.get("connection") or ""
    if name not in k:
        return 404, {"error": "no known network %r" % name}
    if p.get("delete"):
        r = net_cfg(w)["roles"].get("wlp88s0f0")
        if r and r["role"] == "client" and netconf.PREFIX + "wifi-" + netconf.safe_name(r["ssid"]) == name:
            return 409, {"error": "this network is in use: set the Wi-Fi to the access point first"}
        del k[name]
        return 200, {"connection": name, "done": "removed"}
    try:
        prio = int(p.get("priority"))
        assert 1 <= prio <= 999
    except (TypeError, ValueError, AssertionError):
        return 400, {"error": "priority: a whole number from 1 to 999"}
    k[name]["priority"] = prio
    return 200, {"connection": name, "done": "priority %d" % prio}


def net_change_state(w, now):
    cfg = net_cfg(w)
    p = cfg["pending"]
    if p and now > p["deadline"]:
        cfg["last"], cfg["pending"] = {"what": p["what"], "outcome": "undone by NetworkManager: not confirmed in time", "t_end": now}, None
        w.machine_event("network: change undone (not confirmed in time)", now)
        p = None
    pv = {k: p[k] for k in ("id", "iface", "what", "through_you", "started", "deadline")} | {"remaining_s": max(0, int(p["deadline"] - now))} if p else None
    known = sorted(cfg.setdefault("known", {}).values(), key=lambda k: (-k["priority"], k["ssid"]))
    inet = {"iface": "enp86s0", "ok": True, "since": w.t0, "lost_since": None, "was": None, "fallback_since": None, "prefer": "enp86s0"}
    if w.scenario == "problems":
        inet.update(iface=None, ok=False, lost_since=w.t0, was="enp86s0")
    a = net_ap_set(cfg)
    last = cfg["last"] and dict(cfg["last"], age_s=max(0, int(now - cfg["last"]["t_end"])))
    return {"pending": pv, "last": last, "rescue": None, "rollback_s": netconf.ROLLBACK_S, "known": known, "ap": a,
            "radio": {a["iface"]: netconf.radio(net_samples.runner(), a["iface"])},
            "order": cfg.setdefault("order", ["enp86s0", "wlp88s0f0"]), "inet": inet}


def net_ap_set(cfg):
    return cfg.get("ap_set") or {"connection": "ap-ssh", "iface": "wlp88s0f0", "ssid": "meteor", "channel": 13, "width": "20", "band": "bg", "address": "10.42.0.1/24"}


def net_order(w, now, p):
    try:
        o = p.get("order")
        if not isinstance(o, list) or len(o) > 12 or len(set(o)) != len(o) or not all(isinstance(x, str) and re.fullmatch(r"usb|[A-Za-z0-9._-]{1,15}", x) for x in o):
            raise ValueError
    except (ValueError, TypeError):
        return 400, {"error": "order: a list of interface names (and usb for a phone), each once"}
    net_cfg(w)["order"] = o
    w.machine_event("network: order of the Internet sources: %s" % (", ".join(o) or "the one of NetworkManager"), now)
    return 200, {"order": o, "applied": []}


def net_apply(w, now, p):
    cfg = net_cfg(w)
    if net_change_state(w, now)["pending"]:
        return 409, {"error": "a change waits for its confirmation: keep it or undo it first"}
    rn = net_samples.runner(**net_roles_over(w, {}))
    try:
        c = netconf.validate(p, machine.ifaces_gather(rn), None)
    except netconf.NetError as e:
        return e.code, {"error": str(e)}
    name = netconf.PREFIX + "wifi-" + netconf.safe_name(c.get("ssid") or "")
    kn = cfg.setdefault("known", {}).get(name)
    if c["kind"] == "wifi" and c["role"] == "client":   # as netconf.commands(): the security not said is that of the known profile
        sec = c.get("security") or ("psk" if c["psk"] or not kn else kn.get("kind", "psk"))
        if sec != "open" and not c["psk"] and not kn:
            return 400, {"error": "%s is not a known network: give its passphrase" % c["ssid"]}
        if sec != "open" and not c["psk"] and not kn["secured"]:
            return 400, {"error": "%s is known as an open network: give its passphrase, or choose open" % c["ssid"]}
        c["security"] = sec
    if c["kind"] == "wifi" and c["role"] == "ap":   # channel, width not said: those of the profile are kept
        cur = net_ap_set(cfg)
        try:   # as netconf.commands(): what the radio forbids on 5 GHz is refused unless forced
            band, width = netconf.ap_radio_check(c, cur, lambda: netconf.radio(net_samples.runner(), c["iface"]))
        except netconf.NetError as e:
            return e.code, {"error": str(e)}
        c.update(channel=cur["channel"] if c["channel"] is None else c["channel"], width=cur["width"] if width is None else width, band=band)
    c = dict(c, psk=None)   # the demo keeps no passphrase
    cfg["pending"] = {"id": "%x" % int(now * 1000), "iface": c["iface"], "what": netconf.describe(c), "clean": c,
                      "through_you": machine.client_iface(rn, net_samples.YOU) == c["iface"], "started": now, "deadline": now + netconf.ROLLBACK_S}
    w.machine_event("network: %s (to confirm within %d s)" % (cfg["pending"]["what"], netconf.ROLLBACK_S), now)
    return 200, net_change_state(w, now)["pending"]


def net_end(w, now, keep, q=None):
    cfg = net_cfg(w)
    p = cfg["pending"] if net_change_state(w, now)["pending"] else None
    if not p:
        return 409, {"error": "no change waits for its confirmation"}
    if isinstance(q, dict) and isinstance(q.get("id"), str) and q["id"] != p["id"]:
        return 409, {"error": "this is not the change that waits now (another one was made since): look at the page again"}
    if keep:
        cfg["roles"][p["iface"]] = c = p["clean"]
        if c["kind"] == "wifi" and c["role"] == "client":
            name = netconf.PREFIX + "wifi-" + netconf.safe_name(c["ssid"])
            k = cfg["known"].setdefault(name, {"connection": name, "ssid": c["ssid"], "priority": 100})
            k.update(secured=c.get("security") != "open", kind=c.get("security") or "psk")
        if c["kind"] == "wifi" and c["role"] == "ap":
            cfg["ap_set"] = {"connection": "ap-ssh", "iface": c["iface"], "ssid": c["ssid"], "channel": c["channel"], "width": c["width"], "band": c.get("band") or net_ap_set(cfg)["band"], "address": c["address"]}
    cfg["last"], cfg["pending"] = {"what": p["what"], "outcome": "kept" if keep else "undone from the page", "t_end": now}, None
    w.machine_event("network: %s, %s" % (p["what"], "kept" if keep else "undone"), now)
    return 200, {"kept" if keep else "undone": p["what"]}


def machine_job(w, now, label, secs, ok=True, msg=""):
    m = w.machine
    if m["job"]["busy"]:
        return 409, {"error": "busy: " + m["job"]["busy"]}
    m["job"] = {"busy": label, "started": now, "last": m["job"]["last"]}
    m["job_until"], m["job_next"] = now + secs, {"label": label, "ok": ok, "msg": msg}
    return 200, {"started": label}


def enforce_output(w, now):
    m = w.machine
    if not m["prefs"]["auto_output"]:
        return
    for k in m["prefs"]["order"]:
        cand = [s for s in m["sinks"] if s["kind"] == k]
        if cand:
            if not cand[0]["default"]:
                for s in m["sinks"]:
                    s["default"] = s is cand[0]
                w.machine_event("audio output → %s (%s)" % (cand[0]["desc"], k), now)
            return


BT_SINK = {"id": 58, "name": "bluez_output.AA_BB_CC_11_22_33.1", "desc": "Demo Speaker", "kind": "bluetooth", "state": "suspended",
           "default": False, "volume": 0.8, "muted": False, "codec": "sbc", "address": "AA:BB:CC:11:22:33"}


def bt_sink_sync(w, now):
    """The Bluetooth output exists while its speaker is connected."""
    m = w.machine
    for d in m["devices"]:
        if not d["audio"]:
            continue
        has = any(s.get("address") == d["mac"] for s in m["sinks"])
        if d["connected"] and not has:
            m["sinks"].insert(0, dict(BT_SINK, id=58 + int(d["mac"][-2:], 16) % 7, desc=d["name"], address=d["mac"],
                                      name="bluez_output.%s.1" % d["mac"].replace(":", "_")))
        elif not d["connected"] and has:
            was = [s for s in m["sinks"] if s.get("address") == d["mac"]][0]
            m["sinks"].remove(was)
            if was["default"] and m["sinks"]:
                m["sinks"][0]["default"] = True
    enforce_output(w, now)


def bt_scan(w, now, p):
    if w.run and not p.get("force"):
        return 409, {"error": "a night is running: a Bluetooth scan shares the radio with the Wi-Fi access point", "need_force": True}
    m = w.machine
    if not any(d["mac"] == "AA:BB:CC:77:88:99" for d in m["devices"]):
        m["devices"].append({"mac": "AA:BB:CC:77:88:99", "name": "Demo Soundbar", "icon": "audio-card", "paired": False, "trusted": False,
                             "connected": False, "rssi": -58, "audio": True})
        m["devices"].append({"mac": "AA:BB:CC:AA:00:10", "name": "Demo Keyboard", "icon": "input-keyboard", "paired": False,
                             "trusted": False, "connected": False, "rssi": -71, "audio": False})
    return machine_job(w, now, "scan", 3, True, "2 device(s) seen in 15 s")


def bt_action(w, now, p):
    mac, act = (p.get("mac") or "").upper(), p.get("action")
    m = w.machine
    if not re.match(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$", mac):
        return 400, {"error": "bad address"}
    if act == "prefer":
        m["prefs"]["bt_preferred"] = mac
        return 200, {"ok": True}
    if act not in ("pair", "connect", "disconnect", "remove"):
        return 400, {"error": "unknown action"}
    d = next((d for d in m["devices"] if d["mac"] == mac), None)
    if not d:
        return 400, {"error": "unknown device"}
    code, r = machine_job(w, now, "%s %s" % (act, d["name"]), 2, True,
                          {"pair": "Pairing successful / trust succeeded / Connection successful", "connect": "Connection successful",
                           "disconnect": "Successful disconnected", "remove": "Device has been removed"}[act])
    if code != 200:
        return code, r
    if act == "pair":
        d.update(paired=True, trusted=True, connected=True, rssi=None)
        m["prefs"]["bt_preferred"] = m["prefs"]["bt_preferred"] or mac
    elif act == "connect":
        d["connected"], m["paused_until"] = True, 0
    elif act == "disconnect":
        d["connected"], m["paused_until"] = False, now + 600
    else:
        d["connected"] = False
        bt_sink_sync(w, now)
        m["devices"].remove(d)
        if m["prefs"]["bt_preferred"] == mac:
            m["prefs"]["bt_preferred"] = None
    bt_sink_sync(w, now)
    return code, r


def audio_set(w, now, p):
    m, act = w.machine, p.get("action")
    pr = m["prefs"]
    if act == "order":
        order = [k for k in p.get("order") or [] if k in ("bluetooth", "jack", "hdmi")]
        pr["order"] = order + [k for k in ("bluetooth", "jack", "hdmi") if k not in order]
        if "auto_output" in p:
            pr["auto_output"] = bool(p["auto_output"])
        enforce_output(w, now)
        return 200, {"ok": True}
    if act == "auto_reconnect":
        pr["auto_reconnect"] = bool(p.get("on"))
        return 200, {"ok": True}
    if act == "keep_awake":
        if "on" in p:
            pr["keep_awake"] = bool(p["on"])
        if "minutes" in p:
            try:
                pr["keep_awake_min"] = max(0.5, min(60.0, float(p["minutes"])))
            except (TypeError, ValueError):
                return 400, {"error": "bad period"}
        return 200, {"ok": True}
    try:
        sid = int(p.get("id"))
    except (TypeError, ValueError):
        return 400, {"error": "bad sink id"}
    s = next((x for x in m["sinks"] if x["id"] == sid), None)
    if not s:
        return 404, {"error": "no such output"}
    if act == "default":
        for x in m["sinks"]:
            x["default"] = x is s
        return 200, {"ok": True}
    if act == "volume":
        s["volume"] = round(max(0.0, min(1.0, float(p.get("volume") or 0))), 2)
        return 200, {"ok": True}
    if act == "test":
        return 200, {"ok": True}
    return 400, {"error": "unknown action"}


def indexer_set(w, now, p):
    on = bool(p.get("enable"))
    if on and w.run and not p.get("force"):
        return 409, {"error": "a night is running: the indexer can use a full core and write a lot to the internal disk", "need_force": True}
    w.machine["indexer"].update(enabled=on, unit_state="enabled" if on else "masked", running=on)
    if on and not w.machine["indexer"]["cache_bytes"]:   # a running indexer builds its cache again
        w.machine["indexer"]["cache_bytes"] = 48 * 1024 * 1024
    return 200, dict(w.machine["indexer"])


def indexer_flush(w, now, p):
    if w.run and not p.get("force"):
        return 409, {"error": "a night is running: deleting a large cache writes to the internal disk", "need_force": True}
    ix = w.machine["indexer"]
    freed = ix["cache_bytes"]
    ix["cache_bytes"] = 0
    return 200, dict(ix, freed_bytes=freed)


# ------------------------------------------------------------------------------------------------------------------ #
# HTTP
# ------------------------------------------------------------------------------------------------------------------ #

POST_ROUTES = {
    "/api/start": start_night, "/api/start/check": lambda w, now, p: (200, {"issues": check_options(p)}), "/api/stop": stop_night,
    "/api/configure": configure_camera, "/api/camera/name": set_camera_name, "/api/preview/start": start_preview, "/api/preview/stop": stop_preview,
    "/api/camera/preset": save_camera_preset, "/api/camera/preset/delete": delete_camera_preset, "/api/mount": stor_mount_known,
    "/api/codec/measure": codec_measure, "/api/disks/speed": disks_speed, "/api/storage/mount": stor_mount, "/api/storage/unmount": stor_unmount, "/api/storage/disk": stor_disk,
    "/api/ageing": ageing_pause, "/api/storage/folder": stor_folder, "/api/storage/browse": stor_browse, "/api/storage/mkdir": stor_mkdir,
    "/api/storage/timezone": stor_timezone,
    "/api/fmdt/preset": save_preset, "/api/fmdt/preset/delete": delete_preset, "/api/fmdt/apply": apply_fmdt_live,
    "/api/fmdt/pause": fmdt_pause, "/api/fmdt/retry": lambda w, now, p: (200, {"ok": True}), "/api/keeper/drain": lambda w, now, p: (200, {"ok": True, "unit": None}), "/api/night/end": set_night_end,
    "/api/gt/save": gt_save, "/api/gt/delete": gt_delete, "/api/gt/undo": lambda w, now, p: gt_step(w, now, p, False),
    "/api/gt/redo": lambda w, now, p: gt_step(w, now, p, True), "/api/gt/proposal": gt_proposal,
    "/api/machine/indexer": indexer_set, "/api/machine/indexer/flush": indexer_flush, "/api/machine/bt/scan": bt_scan,
    "/api/machine/bt": bt_action, "/api/machine/audio": audio_set, "/api/machine/timesource": timesource_change, "/api/machine/clock": machine_clock_set, "/api/machine/cpu": cpu_change, "/api/machine/cores": cores_change,
    "/api/machine/net/apply": net_apply, "/api/machine/net/confirm": lambda w, now, p: net_end(w, now, True, p),
    "/api/machine/net/undo": lambda w, now, p: net_end(w, now, False, p), "/api/machine/net/known": net_known, "/api/machine/net/order": net_order,
    "/api/sounds": sounds_set, "/api/sounds/test": sounds_test, "/api/sounds/ack": sounds_ack,
}


ROLES = roles.Roles()   # the password is kept in memory (--operator-password; none: open mode)
# the other people of the demo, per scenario (shown by the people counter of the header; "Alice" and "Bob" are names
# already taken at the login)
FAKE_PEOPLE = {"running": (["Alice", "Bob"], 2), "problems": (["Alice", "Bob"], 2), "finished": (["Alice"], 1), "idle": ([], 0)}


def fake_people(scenario, now):
    ops, obs = FAKE_PEOPLE.get(scenario, ([], 0))
    ROLES.fake = {"operators": [{"name": n, "since": int(now) - 3600 * (i + 1) - 420} for i, n in enumerate(ops)], "observers": obs}


class Handler(BaseHTTPRequestHandler):
    server_version = "MeteorDashboardDemo/1.0"
    verbose = False
    auth_cookie = None

    def identify(self):
        who = ROLES.identify(self.headers.get("Cookie"))
        if who["new"]:
            self.auth_cookie = ROLES.cookie(who["sid"])
        return who

    def log_message(self, fmt, *args):
        if self.verbose:
            super().log_message(fmt, *args)

    def send_json(self, code, obj):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, default=str, separators=(",", ":")).encode()
        gz = len(body) > 65536 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:
            c = zlib.compressobj(1, zlib.DEFLATED, 31)
            body = c.compress(body) + c.flush()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        if self.auth_cookie:
            self.send_header("Set-Cookie", self.auth_cookie)
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, body, ctype, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def unknown(self, method, path):
        print("UNKNOWN API  %s %s  (not simulated by dev/mock_server.py)" % (method, path), flush=True)
        return self.send_json(404, {"error": "not found: %s is not simulated by the local demo" % path})

    def scenario(self, q, body=None):
        name = q.get("name", [""])[0] or (body or {}).get("name") or ""
        w = WORLD
        if name:
            if not self.identify()["operator"]:   # the only GET that changes something: for operators, as the POST routes
                return self.send_json(403, roles.DENIED)
            try:
                w.set_scenario(name)
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            fake_people(name, time.time())
            print("scenario -> %s" % name, flush=True)
        return self.send_json(200, {"ok": True, "scenario": w.scenario, "scenarios": list(SCENARIOS)})

    def static(self, path):
        rel = "index.html" if path in ("/", "/index.html") else path.lstrip("/")
        full = os.path.realpath(os.path.join(STATIC, rel))
        if not full.startswith(os.path.realpath(STATIC) + os.sep) or not os.path.isfile(full):
            return self.send_json(404, {"error": "not found"})
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            return self.send_bytes(f.read(), ctype)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        w, now, path = WORLD, time.time(), u.path
        try:
            if not path.startswith("/api/"):
                return self.static(path)
            if path == "/api/_demo/scenario":
                return self.scenario(q)
            if path == "/api/_demo/powercut":
                if not self.identify()["operator"]:   # (it changes something: for operators, as the switch of scenario)
                    return self.send_json(403, roles.DENIED)
                with w.lock:
                    return self.send_json(200, demo_powercut(w, now))
            if path == "/api/_demo/scenarios":
                return self.send_json(200, {"current": w.scenario, "scenarios": [{"name": k, "description": v} for k, v in SCENARIOS.items()]})
            if path in ("/api/replay/frame.png", "/api/frame.png"):   # no lock: frames are drawn in parallel
                w.tick(now)
                fn = {"/api/replay/frame.png": replay_frame, "/api/frame.png": live_frame}[path]
                try:
                    png, meta = fn(w, now, q)
                except (ValueError, KeyError, OSError) as e:
                    return self.send_json(404, dict({"error": str(e)}, **({"not_kept": True} if isinstance(e, replay.NotKept) else {})))
                return self.send_bytes(png, "application/octet-stream" if meta.get("pack") else "image/png",
                                       {"X-Frame-Meta": json.dumps(meta)})
            if path == "/api/replay/extract.zip":   # the demo says what it would be, and makes none
                try:
                    a, b = int(q["a"][0]), int(q["b"][0])
                    fb = 1920 * 1200 * (2 if q.get("fmt") == ["fits"] else 1.5)
                    if b < a:
                        return self.send_json(400, {"error": "%d frames weigh %.1f GB: at most 2.0 GB in one extract" % (b - a + 1, (b - a + 1) * fb / 1e9)})
                except (KeyError, ValueError):
                    return self.send_json(400, {"error": "bad parameter"})
                if q.get("check") != ["1"]:
                    return self.send_json(503, {"error": "the demo gives no frames"})
                r = {"first": a, "last": b, "frames": b - a + 1, "bytes": int((b - a + 1) * fb), "max_bytes": None, "kept": None}
                if q.get("fmt") == ["mkv"]:
                    size, s = making.estimate("", b - a + 1, 1920, 1200, (q["quality"][0], q["speed"][0]))
                    r.update(packed=size, seconds=round(s, 1))
                elif q.get("fmt") == ["binz"]:
                    r["packed"] = int(r["bytes"] * 0.27)
                return self.send_json(200, r)
            if path == "/api/replay/make":   # (the demo makes videos, no ZIP)
                try:
                    if q.get("kind") != ["video"]:
                        return self.send_json(503, {"error": "the demo gives no frames"})
                    i, night = replay_video(w, now, q), q.get("folder", [""])[0]
                    return self.send_json(200, {"id": making.start("video", i["frames"], VIDEO_LOCK, lambda p, _d, say: replay_video(w, now, q, p, say), "video/mp4",
                                                                   lambda s, n: making.learn(night, i["frames"], i["width"], i["height"], n, s))})
                except (ValueError, OSError) as e:
                    return self.send_json(400, {"error": str(e)})
            if path == "/api/replay/making":
                return self.send_json(200, making.state(q.get("id", [""])[0]))
            if path == "/api/replay/unmake":
                making.stop(q.get("id", [""])[0])
                return self.send_json(200, {"ok": True})
            if path == "/api/replay/made":
                got = making.path_of(q.get("id", [""])[0])
                if got is None:
                    return self.send_json(404, {"error": "this file is not there any more: ask it again"})
                with open(got[0], "rb") as f:
                    return self.send_bytes(f.read(), got[2], {"Content-Disposition": 'attachment; filename="%s"' % got[1]})
            if path in ("/api/replay/labels.json", "/api/replay/passage.json"):
                return self.send_bytes(b'{"format": "the demo gives no file"}\n', "application/json", {"Content-Disposition": 'attachment; filename="demo.json"'})
            if path == "/api/replay/place":
                return self.send_json(200, {"known": True})
            if path == "/api/replay/latest":
                j = replay_info(w, now, {"folder": q.get("folder", [""])})
                j = json.loads(j) if isinstance(j, bytes) else j
                L = sorted((t for t in j["detected"] if t["type"] == "meteor"), key=lambda t: t["gend"], reverse=True)[:int(q.get("n", ["12"])[0])]
                n = get_night(w, j["folder"])
                return self.send_json(200, {"folder": j["folder"], "gen": j["gen"], "fps": j["fps"], "clips_dir": j["folder"] + "/fmdt/meteor_clips", "meteors": [dict(t, utc=n.utc_of(t["gbeg"])) for t in L]})
            if path == "/api/replay/clip.mp4":   # (always the whole image)
                try:
                    a, b = int(q["g0"][0]), int(q["g1"][0])
                except (KeyError, ValueError):
                    return self.send_json(400, {"error": "bad parameter"})
                path, q = "/api/replay/video.mp4", {"folder": q.get("folder", [""]), "a": [str(max(0, a - 25))], "b": [str(b + 25)], "scale": ["2"], "ov": q.get("ov", [""])}
            if path == "/api/replay/video.mp4":   # no lock: made apart, one at a time
                try:
                    if q.get("check") == ["1"]:
                        i = replay_video(w, now, q)
                        size, s = making.estimate(q.get("folder", [""])[0], i["frames"], i["width"], i["height"], q.get("codec", ["h264"])[0])
                        return self.send_json(200, dict(i, bytes=size, seconds=round(s, 1), room=making.room() >= size))
                    if not VIDEO_LOCK.acquire(blocking=False):
                        return self.send_json(503, {"error": "another video is being made: try again in a moment"})
                    try:
                        fd, out = tempfile.mkstemp(dir=TMP, suffix=".mp4")
                        os.close(fd)
                        try:
                            info = replay_video(w, now, q, out)
                            with open(out, "rb") as f:
                                body = f.read()
                        finally:
                            os.remove(out)
                    finally:
                        VIDEO_LOCK.release()
                    return self.send_bytes(body, "video/mp4", {"Content-Disposition": 'attachment; filename="%s"' % info["name"]})
                except (ValueError, OSError, RuntimeError) as e:
                    return self.send_json(400, {"error": str(e)})
            m = re.match(r"^/api/sounds/([a-z_]+)\.wav$", path)
            if m:
                b = wav_bytes(m.group(1))
                return self.send_bytes(b, "audio/wav") if b else self.send_json(404, {"error": "no such sound"})
            with w.lock:
                w.tick(now)
                if path == "/api/status":
                    return self.send_json(200, dict(build_status(w, now), presence=ROLES.presence(self.identify()), site_demo=True))
                if path == "/api/defaults":
                    return self.send_json(200, defaults(w, now))
                if path == "/api/preflight":
                    return self.send_json(200, {"checks": preflight(w, now, q)})
                if path == "/api/machine":
                    return self.send_json(200, machine_status(w, now))
                if path == "/api/storage":
                    return self.send_json(200, storage_get(w, now))
                if path == "/api/machine/checks":
                    return self.send_json(200, {"checks": machine_checks(w)})
                if path == "/api/black/measure":
                    return self.send_json(*black_measure(w, now))
                if path == "/api/codec/measure":
                    return self.send_json(200, codec_state(w, now))
                if path == "/api/compress/estimate":
                    return self.send_json(*compress_estimate(w, now))
                if path == "/api/machine/net":
                    return self.send_json(200, machine_net(w, now))
                if path == "/api/machine/net/scan":
                    return self.send_json(*net_scan(w, now, q))
                if path == "/api/sounds":
                    return self.send_json(200, sounds_get(w, now))
                if path == "/api/machine/cpu":
                    return self.send_json(200, cpu_state(w, now))
                if path == "/api/machine/cores":
                    return self.send_json(200, cores_state(w, now))
                if path == "/api/machine/timesource":
                    return self.send_json(200, timesource_state(w, now))
                if path == "/api/machine/clock":
                    return self.send_json(200, machine_clock(w, now))
                if path == "/api/clock":
                    return self.send_json(200, clock_state(w))
                if path == "/api/units":
                    return self.send_json(200, units_view(w, now))
                if path == "/api/log":
                    return self.send_json(200, log_view(w, now, q.get("which", ["acq"])[0], min(5000, int(q.get("n", ["200"])[0])),
                                                        q.get("run", [""])[0]))
                if path == "/api/camera/presets":
                    return self.send_json(*camera_presets_api(w))
                if path == "/api/fmdt/presets":
                    return self.send_json(200, presets_api(w))
                if path == "/api/cameras":
                    return self.send_json(200, {"cameras": cameras(), "drivers": manifests(), "broken": {}})
                if path == "/api/replay/sources":
                    return self.send_json(200, replay_sources(w, now))
                if path == "/api/replay/ready":
                    return self.send_json(200, {"ready": 1.0})
                if path == "/api/replay/progress":
                    return self.send_json(200, {"frac": None})
                if path == "/api/paths":   # the files of an acquisition of before (Monitor, Files & folders)
                    try:
                        n = get_night(w, q.get("folder", [""])[0])
                    except (KeyError, ValueError):
                        return self.send_json(400, {"error": "folder not allowed: %s" % q.get("folder", [""])[0]})
                    p = paths_info(w, n, None, None, now)
                    drop = ("FMDT per-frame logs (internal disk)",)
                    return self.send_json(200, {"write": [x for x in p["write"] if x["what"] not in drop], "read": [], "past": True,
                                                "planned": False, "folder": n.folder, "night": p["night"]})
                if path in ("/api/replay/info", "/api/gt"):
                    try:
                        return self.send_json(200, replay_info(w, now, q) if path == "/api/replay/info" else gt_list(w, q, now))
                    except ValueError as e:
                        return self.send_json(404, {"error": str(e)})
                if path == "/api/gt/export":
                    try:
                        text, name = gt_export(w, now, q)
                    except ValueError as e:
                        return self.send_json(404, {"error": str(e)})
                    return self.send_bytes(text.encode(), "text/plain; charset=utf-8", {"Content-Disposition": 'attachment; filename="%s"' % name})
                if path == "/api/clip":   # no encoder here: the page shows this message in its clip player
                    return self.send_json(404, {"error": "no video clip in the local demo"})
            return self.unknown("GET", path)
        except BrokenPipeError:
            pass
        except Exception as e:
            import traceback
            traceback.print_exc()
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
        who = self.identify()   # as campaign.py: every POST is for operators unless it is in roles.OPEN_POST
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
        if u.path == "/api/_demo/scenario":
            return self.scenario(parse_qs(u.query), p)
        fn = POST_ROUTES.get(u.path)
        if not fn:
            return self.unknown("POST", u.path)
        if u.path.startswith("/api/gt/"):
            p["author"] = ROLES.author(who, p.get("author"))
        w, now = WORLD, time.time()
        try:
            with w.lock:
                w.tick(now)
                code, obj = fn(w, now, p)
        except Exception as e:
            if not isinstance(e, ValueError):   # a ValueError is an answer of the real server too (e.g. folder not allowed)
                import traceback
                traceback.print_exc()
            code, obj = 500, {"error": "%s: %s" % (type(e).__name__, e)}
        return self.send_json(code, obj)


def main():
    global WORLD, TMP
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--scenario", default="finished", choices=list(SCENARIOS))
    ap.add_argument("-v", "--verbose", action="store_true", help="print every request")
    ap.add_argument("--operator-password", default=None,
                    help="operator password of the demo, kept in memory (default: none = open mode, everybody can do everything)")
    a = ap.parse_args()
    if a.operator_password:
        if roles.password_error(a.operator_password):
            ap.error(roles.password_error(a.operator_password))
        ROLES.rec = roles.hash_password(a.operator_password)
    Handler.verbose = a.verbose
    TMP = tempfile.mkdtemp(prefix="meteor_demo_")
    making.STATE_DIR = TMP
    t0 = time.time()
    WORLD = World()
    seed_ground_truth(WORLD)
    WORLD.set_scenario(a.scenario)
    fake_people(a.scenario, time.time())
    for f in (1, 2, 4):   # the skies of the default scales, so that the first frame is as fast as the others
        for v in range(VARIANTS):
            sky(1, W, H, f, v)
    threading.Thread(target=render_real_bank, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))   # "kill <pid>": leave through the finally below (temporary folder removed)
    srv = ThreadingHTTPServer((a.bind, a.port), Handler)
    srv.daemon_threads = True
    print("MeteorLink Campaign LOCAL DEMO on http://%s:%d/  (scenario %s, simulated data ready in %.1f s, ground truth files in %s)"
          % (a.bind, a.port, a.scenario, time.time() - t0, TMP), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    main()
