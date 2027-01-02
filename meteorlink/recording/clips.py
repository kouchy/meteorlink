"""The clip of an object of a night: its frames with a second before and after, in a small MP4 that is played in the page.

Made when it is opened, by video.py, from the frames of the night (raw or kept in a video), then kept in
STATE_DIR/clip_cache, which is bounded: nothing is ever written in a night, and a night that is read only has its clips too. FMDT
made such clips while it detected, and read no frame meanwhile; those of the nights of before are still there (review.web_clip).
"""

import glob
import hashlib
import json
import math
import os
import tempfile
import time

from meteorlink.recording import overlay
from meteorlink.recording import replay
from meteorlink.recording import video

MARGIN_S = 1.0        # before and after the object
WIDE = 1000           # the whole image is reduced to this width at most
KEEP, KEEP_BYTES = 400, 400 * 10 ** 6   # the clips kept: the ones played last
STALE_S = 3600        # a clip being made that is as old as that was left by a server that was killed
PARTS = ("whole", "object")


def span(night, idx, g0, g1):
    """(first, last) frames of the clip of an object of frames g0..g1: a second on each side, or as far as the recording goes
    without a stop and its images were kept. VideoError when the object itself cannot be shown."""
    if not (0 <= g0 <= g1 < idx.total):
        raise video.VideoError("these frames are not in this night")
    absent = (lambda a, b: night.absent(a, b, idx) if a <= b else None) if hasattr(night, "absent") else (lambda a, b: None)
    if absent(g0, g1):
        raise video.VideoError("the images of this object were not kept")
    m = int(round(video.fps_of(night) * MARGIN_S))
    a, b = max(0, g0 - m), min(idx.total - 1, g1 + m)
    for g, sec, new in night.holes(idx):
        if (sec >= replay.HOLE_S or new) and a < g <= b:
            if g <= g0:
                a = g
            elif g <= g1:
                raise video.VideoError("the recording stopped while this object was followed: see it in the Viewer")
            else:
                b = g - 1
                break
    z = absent(a, g0 - 1)
    while z:
        a = z[1] + 1
        z = absent(a, g0 - 1)
    z = absent(g1 + 1, b)
    return a, z[0] - 1 if z else b


def crop_of(box, W, H, margin=None):
    """The part of the image around an object: box = its first and last points (x0, y0, x1, y1). margin: pixels on each side
    (32 wide and high at least); None: 80, then made 4:3, 320 wide at least. As videoCrop of the page."""
    if margin is not None:
        def side(p, q, size):
            c, half = (p + q) / 2, max(abs(p - q) + 2 * margin, 32) / 2
            lo = max(0, min(size - 32, math.floor(c - half)))
            return lo, min(size, max(lo + 32, math.ceil(c + half))) - lo
        (x, w), (y, h) = side(box[0], box[2], W), side(box[1], box[3], H)
        return [x, y, w, h]
    m = 80
    x0, x1, y0, y1 = min(box[0], box[2]) - m, max(box[0], box[2]) + m, min(box[1], box[3]) - m, max(box[1], box[3]) + m
    w = max(x1 - x0, (y1 - y0) * 4 / 3, 320)
    h = w * 3 / 4
    if w > W:
        w, h = W, min(H, W * 3 / 4)
    if h > H:
        w, h = min(W, H * 4 / 3), H
    x, y = max(0, min(W - w, (x0 + x1) / 2 - w / 2)), max(0, min(H - h, (y0 + y1) / 2 - h / 2))
    w, h = int(w), int(h)
    return [max(0, min(W - w, int(round(x)))), max(0, min(H - h, int(round(y)))), w, h]


def settings(q, W, H):
    """(settings of video.make, overlays) of a request: part, box, margin, ov."""
    one = lambda k, d="": (q.get(k) or [d])[0]
    part = one("part", "whole")
    try:
        ov = overlay.parse(one("ov"))
    except ValueError as e:
        raise video.VideoError(str(e))
    if part not in PARTS:
        raise video.VideoError("bad parameter")
    if ov and not overlay.available():
        raise video.VideoError("nothing can be drawn on this machine: numpy is not installed")
    s = {"gain": 0, "black": 0.0, "white": 255.0, "auto": True, "stretch": "linear", "speed": 1.0, "crop": None}
    if part == "object":
        try:
            box = [float(v) for v in one("box").split(",")]
        except ValueError:
            box = []
        if len(box) != 4 or not all(math.isfinite(v) and abs(v) < 1e6 for v in box):
            raise video.VideoError("this object has no position: it is shown in the whole image")
        margin = one("margin")
        if margin and not (margin.isascii() and margin.isdigit() and int(margin[:6]) <= 2000):
            raise video.VideoError("margin: 0 to 2000 pixels")
        s["crop"] = crop_of(box, W, H, int(margin) if margin else None)
        W, H = s["crop"][2:]
    s["scale"] = next((f for f in range(1, 9) if W // f <= WIDE), 8)
    while s["scale"] > 1 and min(W, H) // s["scale"] < 16:   # (a long and thin part: no side under what video.plan takes)
        s["scale"] -= 1
    return s, ov


def path_of(cache, folder, times, s, objs, show_time):
    """Where the clip is kept: its name says the night, the moment (not the numbers of the frames, which may change) and the look."""
    what = [os.path.realpath(folder), times, s, sorted(json.dumps(o, sort_keys=True) for o in objs), show_time, video.LIGHT_CRF]
    return os.path.join(cache, "c_" + hashlib.sha1(json.dumps(what, sort_keys=True).encode()).hexdigest()[:24] + ".mp4")


def trim(cache, keep=KEEP, most=KEEP_BYTES):
    """The cache brought under its bounds, the clip played last kept first; what a server that was killed left goes."""
    files, size = [], 0
    for p in glob.glob(os.path.join(cache, "*.mp4")):
        try:
            st = os.stat(p)
            if p.endswith(".tmp.mp4"):
                if time.time() - st.st_mtime > STALE_S:
                    os.remove(p)
                continue
        except OSError:
            continue
        files.append((st.st_mtime, st.st_size, p))
    for i, (_, n, p) in enumerate(sorted(files, reverse=True)):
        size += n
        if i >= keep or size > most:
            try:
                os.remove(p)
            except OSError:
                pass


def make(night, a, b, s, objs, show_time, path):
    """Write the clip to path, whole or not at all."""
    cache = os.path.dirname(path)
    os.makedirs(cache, exist_ok=True)
    trim(cache, KEEP - 1, KEEP_BYTES - 20 * 10 ** 6)   # (room for this one)
    fd, tmp = tempfile.mkstemp(dir=cache, suffix=".tmp.mp4")
    os.close(fd)
    try:
        video.make(night, a, b, s, tmp, objs=objs, show_time=show_time, light=True)
        os.replace(tmp, path)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def played(path):
    """Whether the clip is there; it is then the one played last."""
    try:
        os.utime(path)
        return True
    except OSError:
        return False
