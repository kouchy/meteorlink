#!/usr/bin/env python3
"""Small RMS recordings made up, for the tests and the demonstrations of the reader of RMS (meteorlink/review/formats/
rms.py): FF files written in the layout of RMS (a primary FITS header with NROWS NCOLS NBITS NFRAMES FIRST CAMNO FPS
DATE-OBS, then four 8-bit images MAXPIXEL MAXFRAME AVEPIXEL STDPIXEL; or the newer .bin), and an FTPdetectinfo file
with the format strings of RMS's writer. A sky with stars, and meteors crossing it.

    python3 dev/rms_fixture.py FOLDER [--files 6] [--size 320x240]   # writes a night of RMS in FOLDER (new folder)
"""

import argparse
import math
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from meteorlink.review.formats.rms_write import (  # noqa: E402,F401  (the writers of the package: one copy)
    card, ff_name, header, pad, write_ff_bin, write_ff_fits, write_ftpdetectinfo,
)


def block(w, h, rnd, stars, meteor=None, nframes=256):
    """The four images of one block: a sky with stars (each its own brightest frame by chance), and a meteor crossing
    frames a..b from (x0, y0) to (x1, y1). Returns (planes, points of the meteor [(frame, x, y, intensity)])."""
    n = w * h
    av = bytearray(min(255, 18 + rnd.randrange(6)) for _ in range(n))
    sd = bytearray(2 + rnd.randrange(3) for _ in range(n))
    mx = bytearray(min(255, a + 6 + rnd.randrange(8)) for a in av)
    mf = bytearray(rnd.randrange(nframes) for _ in range(n))
    for sx, sy, b in stars:
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                i = (sy + dy) * w + sx + dx
                if 0 <= sx + dx < w and 0 <= sy + dy < h:
                    v = b if dx == dy == 0 else b // 3
                    av[i] = max(av[i], v - 4)
                    mx[i] = max(mx[i], v)
    pts = []
    if meteor:
        a, b, x0, y0, x1, y1 = meteor
        for k in range(a, b + 1):
            t = (k - a) / max(1, b - a)
            x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            inten = 900 + int(400 * math.sin(math.pi * t))
            pts.append((k, x, y, inten))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    px, py = int(round(x)) + dx, int(round(y)) + dy
                    if 0 <= px < w and 0 <= py < h:
                        i = py * w + px
                        v = 230 if dx == dy == 0 else 150
                        if v > mx[i]:
                            mx[i], mf[i] = v, k
    return {"maxpixel": bytes(mx), "maxframe": bytes(mf), "avepixel": bytes(av), "stdpixel": bytes(sd)}, pts


def night(folder, files=6, w=320, h=240, station="FR0001", start=1797195600.0, fps=25.0, seed=12, bins=0):
    """A night of RMS in folder: `files` FF files of 256 frames one after the other (the last `bins` of them in the
    .bin format), a meteor in every other one, and its FTPdetectinfo. Returns [(ff name, meteor points)]."""
    os.makedirs(folder)
    rnd = random.Random(seed)
    stars = [(rnd.randrange(4, w - 4), rnd.randrange(4, h - 4), 80 + rnd.randrange(170)) for _ in range(max(8, w * h // 2000))]
    out, meteors = [], []
    for i in range(files):
        t = start + i * 256 / fps
        m = None
        if i % 2 == 1:
            a = 40 + rnd.randrange(150)
            m = (a, a + 12 + rnd.randrange(20), rnd.randrange(20, w // 2), rnd.randrange(20, h // 2), rnd.randrange(w // 2, w - 20), rnd.randrange(h // 2, h - 20))
        planes, pts = block(w, h, rnd, stars, m)
        ext = "bin" if i >= files - bins else "fits"
        name = ff_name(station, t, i * 256, ext)
        if ext == "fits":
            write_ff_fits(os.path.join(folder, name), w, h, planes, fps,
                          date_obs=time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(int(t))) + ".%06d" % int(round((t % 1) * 1e6)))
        else:
            write_ff_bin(os.path.join(folder, name), w, h, planes, fps)
        out.append((name, pts))
        if pts:
            meteors.append((name, station, len(meteors) + 1, pts))
    write_ftpdetectinfo(os.path.join(folder, "FTPdetectinfo_%s_%s.txt" % (station, time.strftime("%Y%m%d_%H%M%S", time.gmtime(int(start))))), folder, meteors, fps)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder")
    ap.add_argument("--files", type=int, default=6)
    ap.add_argument("--size", default="320x240")
    ap.add_argument("--start", type=float, default=1797195600.0, help="UTC of the first frame (seconds since 1970)")
    ap.add_argument("--station", default="FR0001")
    a = ap.parse_args()
    w, h = (int(x) for x in a.size.split("x"))
    got = night(a.folder, a.files, w, h, a.station, a.start)
    print("%d FF files, %d meteors in %s" % (len(got), sum(1 for _, p in got if p), a.folder))
