"""Writing in the formats of RMS (the software of the Global Meteor Network), so that its tools open our frames and
our labels without a conversion: FF files (a block of frames summarised in four 8-bit images, MAXPIXEL MAXFRAME
AVEPIXEL STDPIXEL) and an FTPdetectinfo file (the meteors, their points frame by frame).

The layout is the one rms.py reads (taken from RMS's own files; no code of RMS, GPL-3.0, is used): a primary FITS
header with NROWS NCOLS NBITS NFRAMES FIRST CAMNO FPS DATE-OBS, then four image extensions; the FTPdetectinfo lines
written with the format strings of RMS's writer. The four images follow RMS's definitions, for each pixel over the
frames of the block: its largest value, the frame where it came, the mean and the standard deviation of the other
values. Not bit for bit RMS's own: a tie gives the first frame (RMS picks one at random), the mean is rounded (RMS
truncates), a constant pixel has a deviation of 0 (RMS may write 1). numpy is needed to summarise frames (FFBlock); the rest is standard library only.
"""

import math
import struct
import time

BLOCK = 2880
PLANES = ("maxpixel", "maxframe", "avepixel", "stdpixel")
FRAMES = 256   # frames of one FF file: MAXFRAME is 8 bits


def card(key, value=None, comment=""):
    """One card of a FITS header, 80 ASCII characters."""
    if value is None:
        return ("%-8s" % key).ljust(80)
    if isinstance(value, bool):
        v = "%20s" % ("T" if value else "F")
    elif isinstance(value, int):
        v = "%20d" % value
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("a FITS value must be finite")
        r = repr(value)
        v = "%20s" % (r if "e" not in r and "." in r else "%.9E" % value)   # a point, an upper case exponent
    else:
        txt = "".join(c if 32 <= ord(c) < 127 else "?" for c in str(value))[:60]
        while len(txt.replace("'", "''")) > 60:   # the quotes are doubled: never cut the closing one
            txt = txt[:-1]
        v = ("'%s'" % txt.replace("'", "''").ljust(8)).ljust(20)   # a string of 8 characters at least (XTENSION = 'IMAGE   ')
    return ("%-8s= %s%s" % (key, v, (" / " + comment) if comment else ""))[:80].ljust(80)


def header(cards):
    text = "".join(cards) + card("END")
    text += " " * (-len(text) % BLOCK)
    return text.encode("ascii")


def pad(data):
    return data + b"\0" * (-len(data) % BLOCK)


def ff_fits_bytes(w, h, planes, fps=25.0, nframes=FRAMES, first=0, camno=1, date_obs="2026-12-13T21:00:00.000000", cards=()):
    """An FF file in the FITS layout of RMS. planes: {maxpixel, maxframe, avepixel, stdpixel}: w*h bytes each, rows
    from the top. cards: more cards of the primary header (where the frames come from)."""
    out = header([card("SIMPLE", True), card("BITPIX", 8), card("NAXIS", 0), card("EXTEND", True),
                  card("NROWS", h), card("NCOLS", w), card("NBITS", 8), card("NFRAMES", nframes), card("FIRST", first),
                  card("CAMNO", camno), card("FPS", float(fps)), card("DATE-OBS", date_obs)] + list(cards))
    for name in PLANES:
        if len(planes[name]) != w * h:
            raise ValueError("%s: %d bytes, not %d x %d" % (name, len(planes[name]), w, h))
        out += header([card("XTENSION", "IMAGE"), card("BITPIX", 8), card("NAXIS", 2), card("NAXIS1", w), card("NAXIS2", h),
                       card("PCOUNT", 0), card("GCOUNT", 1), card("EXTNAME", name.upper())])
        out += pad(planes[name])
    return out


def write_ff_fits(path, w, h, planes, fps=25.0, **kw):
    with open(path, "wb") as f:
        f.write(ff_fits_bytes(w, h, planes, fps, **kw))


def write_ff_bin(path, w, h, planes, fps=25.0, nframes=FRAMES, first=0, camno=1):
    """An FF file in the newer .bin layout of RMS."""
    head = struct.pack("<i8I", -1, h, w, nframes, first, camno, 1, 0, int(round(fps * 1000)))
    with open(path, "wb") as f:
        f.write(head + b"".join(planes[k] for k in PLANES))


def ff_name(station, t, counter, ext="fits"):
    """FF_<station>_<YYYYMMDD_HHMMSS>_<ms>_<counter>.fits: the name RMS gives a block that starts at t (UTC)."""
    ms = int(round(t * 1000)) % 1000
    sec = int(round(t * 1000)) // 1000
    return "FF_%s_%s_%03d_%07d.%s" % (station, time.strftime("%Y%m%d_%H%M%S", time.gmtime(sec)), ms, counter, ext)


def date_obs(t):
    us = int(round(t * 1e6))
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(us // 1000000)) + ".%06d" % (us % 1000000)


def ftpdetectinfo_text(meteors, ff_dir, fps=25.0, made_by="MeteorLink"):
    """An FTPdetectinfo file: meteors [(ff name, camera code, meteor number, [(frame in the FF file, x, y, intensity)])],
    with RMS's own format strings (uncalibrated: no RA, Dec, azimuth, elevation nor magnitude)."""
    L = ["Meteor Count = " + str(len(meteors)).zfill(6), "-" * 53,
         "Processed with RMS 1.0 (written by %s) on %s UTC" % (made_by, time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())),
         "-" * 53, "FF  folder = " + ff_dir, "CAL folder = " + ff_dir, "-" * 53, "FF  file processed", "CAL file processed",
         "Cam# Meteor# #Segments fps hnr mle bin Pix/fm Rho Phi", "Per segment:  Frame# Col Row RA Dec Azim Elev Inten Mag Bcknd SNR NSatPx"]
    for ff, cam, num, pts in meteors:
        (f0, x0, y0, _), (f1, x1, y1, _) = pts[0], pts[-1]
        vel = math.hypot(x1 - x0, y1 - y0) / (f1 - f0) if f1 != f0 else 0.0
        L += ["-" * 53, ff, "Uncalibrated",
              "{:>4s} {:0>4d} {:0>4d} {:07.2f} 000.0 000.0  00.0 {:>5.1f} {:06.1f} {:06.1f}".format(str(cam)[:16], num, len(pts), round(fps, 2), round(vel, 1), 0.0, 0.0)]
        for fr, x, y, inten in pts:
            L.append("{:09.4f} {:07.2f} {:07.2f} {:010.6f} {:+010.6f} {:010.6f} {:+010.6f} {:09d} {:+06.2f} {:06d} {:05.2f} {:06d}".format(
                fr, x, y, 0.0, 0.0, 0.0, 0.0, int(inten), 0.0, 0, 5.0, 0))
    return "\n".join(L) + "\n"


def write_ftpdetectinfo(path, ff_dir, meteors, fps=25.0):
    with open(path, "w") as f:
        f.write(ftpdetectinfo_text(meteors, ff_dir, fps))


class FFBlock:
    """The four images of a block of frames, summed as they come (never all the frames in memory): add() each 8-bit
    frame (w*h bytes, rows from the top), then planes(). As RMS: MAXFRAME the first frame of the largest value,
    AVEPIXEL and STDPIXEL the mean and the standard deviation without that value."""

    def __init__(self, w, h):
        import numpy as np   # ImportError: said by the caller (an RMS extract needs numpy)
        self.np, self.w, self.h, self.n = np, w, h, 0
        self.max = np.zeros(w * h, np.uint8)
        self.arg = np.zeros(w * h, np.uint8)
        self.sum = np.zeros(w * h, np.uint32)
        self.sq = np.zeros(w * h, np.uint64)

    def add(self, frame):
        np = self.np
        if self.n >= FRAMES:
            raise ValueError("an FF file holds %d frames at most" % FRAMES)
        v = np.frombuffer(frame, np.uint8)
        if v.size != self.w * self.h:
            raise ValueError("a frame of %d bytes, not %d x %d" % (v.size, self.w, self.h))
        up = v > self.max
        if self.n == 0:
            up[:] = True
        self.max[up] = v[up]
        self.arg[up] = self.n
        self.sum += v
        self.sq += v.astype(np.uint64) ** 2
        self.n += 1

    def planes(self):
        np = self.np
        if not self.n:
            raise ValueError("no frame in this block")
        m = self.max.astype(np.float64)
        k = max(1, self.n - 1)
        ave = (self.sum - m) / k if self.n > 1 else m
        var = (self.sq - m * m) / k - ave * ave if self.n > 1 else np.zeros_like(m)
        std = np.sqrt(np.clip(var, 0, None))
        to8 = lambda a: np.clip(np.rint(a), 0, 255).astype(np.uint8).tobytes()
        return {"maxpixel": self.max.tobytes(), "maxframe": self.arg.tobytes(), "avepixel": to8(ave), "stdpixel": to8(std)}
