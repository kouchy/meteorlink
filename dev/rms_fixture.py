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
import struct
import time

BLOCK = 2880


def card(key, value=None, comment=""):
    if value is None:
        return ("%-8s" % key).ljust(80)
    if isinstance(value, bool):
        v = "%20s" % ("T" if value else "F")
    elif isinstance(value, int):
        v = "%20d" % value
    elif isinstance(value, float):
        v = "%20s" % repr(value)
    else:
        v = ("'%s'" % str(value).replace("'", "''")).ljust(20)
    return ("%-8s= %s%s" % (key, v, (" / " + comment) if comment else ""))[:80].ljust(80)


def header(cards):
    text = "".join(cards) + card("END")
    text += " " * (-len(text) % BLOCK)
    return text.encode("ascii")


def pad(data):
    return data + b"\0" * (-len(data) % BLOCK)


def write_ff_fits(path, w, h, planes, fps=25.0, nframes=256, first=0, camno=1, date_obs="2026-12-13T21:00:00.000000"):
    out = header([card("SIMPLE", True), card("BITPIX", 8), card("NAXIS", 0), card("EXTEND", True),
                  card("NROWS", h), card("NCOLS", w), card("NBITS", 8), card("NFRAMES", nframes), card("FIRST", first),
                  card("CAMNO", camno), card("FPS", float(fps)), card("DATE-OBS", date_obs)])
    for name in ("MAXPIXEL", "MAXFRAME", "AVEPIXEL", "STDPIXEL"):
        out += header([card("XTENSION", "IMAGE"), card("BITPIX", 8), card("NAXIS", 2), card("NAXIS1", w), card("NAXIS2", h),
                       card("PCOUNT", 0), card("GCOUNT", 1), card("EXTNAME", name)])
        out += pad(planes[name.lower()])
    with open(path, "wb") as f:
        f.write(out)


def write_ff_bin(path, w, h, planes, fps=25.0, nframes=256, first=0, camno=1):
    head = struct.pack("<i8I", -1, h, w, nframes, first, camno, 1, 0, int(round(fps * 1000)))
    with open(path, "wb") as f:
        f.write(head + b"".join(planes[k] for k in ("maxpixel", "maxframe", "avepixel", "stdpixel")))


def ff_name(station, t, counter, ext="fits"):
    ms = int(round((t - int(t)) * 1000)) % 1000
    return "FF_%s_%s_%03d_%07d.%s" % (station, time.strftime("%Y%m%d_%H%M%S", time.gmtime(int(t))), ms, counter, ext)


def write_ftpdetectinfo(path, ff_dir, meteors, fps=25.0):
    """meteors: [(ff name, cam code, meteor number, [(frame, x, y, intensity)])], in RMS's own format strings."""
    L = ["Meteor Count = " + str(len(meteors)).zfill(6), "-" * 53, "Processed with RMS 1.0 (made up by MeteorLink for its tests) on 2026-12-19 UTC",
         "-" * 53, "FF  folder = " + ff_dir, "CAL folder = " + ff_dir, "-" * 53, "FF  file processed", "CAL file processed",
         "Cam# Meteor# #Segments fps hnr mle bin Pix/fm Rho Phi", "Per segment:  Frame# Col Row RA Dec Azim Elev Inten Mag Bcknd SNR NSatPx"]
    for ff, cam, num, pts in meteors:
        (f0, x0, y0, _), (f1, x1, y1, _) = pts[0], pts[-1]
        vel = math.hypot(x1 - x0, y1 - y0) / (f1 - f0) if f1 != f0 else 0.0
        L += ["-" * 53, ff, "Uncalibrated",
              "{:>4s} {:0>4d} {:0>4d} {:07.2f} 000.0 000.0  00.0 {:>5.1f} {:06.1f} {:06.1f}".format(cam, num, len(pts), round(fps, 2), round(vel, 1), 0.0, 0.0)]
        for fr, x, y, inten in pts:
            L.append("{:09.4f} {:07.2f} {:07.2f} {:010.6f} {:+010.6f} {:010.6f} {:+010.6f} {:09d} {:+06.2f} {:06d} {:05.2f} {:06d}".format(
                fr, x, y, 0.0, 0.0, 0.0, 0.0, inten, 0.0, 0, 5.0, 0))
    with open(path, "w") as f:
        f.write("\n".join(L) + "\n")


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
