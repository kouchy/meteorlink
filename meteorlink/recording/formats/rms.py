"""Reader of the recordings of RMS, the software of the Global Meteor Network: a folder of FF files (FF_*.fits, or
the older FF*.bin), each the summary of a block of frames (256 by default) in four images of 8 bits:

    maxpixel   the largest value of each pixel over the block
    maxframe   the frame of the block (0..255) in which that largest value came
    avepixel   the mean of each pixel over the block, without its largest value
    stdpixel   their standard deviation

and FTPdetectinfo_*.txt, the meteors RMS detected in them. The layout of these files is that of RMS's own readers
and writers (RMS/Formats/FFfits.py, FFbin.py, FFfile.py, FTPdetectinfo.py, GPL-3.0): this reader shares no code with
them, only the layout.

What a summary keeps, and what it does not: frame k of a block is rebuilt as RMS rebuilds it (FFfile.reconstructFrame):
the largest value where maxframe is k, and here the mean elsewhere (RMS leaves it black, or the mean when asked), so
that the sky shows. A meteor is where it was, at the frames where it was the brightest; the rest of each frame is not
in the file. This format is one to read and to exchange, never to keep recordings in.

Times: the start of a block is in its file name (FF_<station>_<YYYYMMDD>_<HHMMSS>_<ms>_<7 digits>.fits, UTC), its
frame rate in its header (FPS, 25 when not given); frame k of a block is at start + k / fps. The frames of
FTPdetectinfo are counted within the FF file named above them (as the frames of maxframe).

The fingerprint of the catalog reads one record per FF file: its four images, as written.
Standard library only; FITS files of 8 or 16 bits per value, without compression.
"""

import bisect
import calendar
import math
import os
import re
import struct
import time

BLOCK = 2880
FF_RE = re.compile(r"^FF_?([A-Za-z0-9]+)_(\d{8})_(\d{6})_(\d{3,6})_(\d+)\.(fits|bin)$")
FTP_RE = re.compile(r"^FTPdetectinfo_[A-Za-z0-9_.-]+\.txt$")
# the one RMS writes at the end of the night: FTPdetectinfo_<station>_<date>_<time>_<fraction>.txt; the others of the
# folder (_uncalibrated, _unfiltered, before the confirmation...) hold the same meteors again
FTP_MAIN_RE = re.compile(r"^FTPdetectinfo_[A-Za-z0-9]+_\d{8}_\d{6}(_\d{3,6})?\.txt$")
PLANES = ("maxpixel", "maxframe", "avepixel", "stdpixel")
MAX_SIDE = 16384


# ---- FITS, as RMS writes it: a primary header, then four image extensions ----
def _value(raw):
    raw = raw.strip()
    if raw.startswith("'"):
        end = raw.find("'", 1)
        while end != -1 and raw[end + 1:end + 2] == "'":   # '' is a quote inside the string
            end = raw.find("'", end + 2)
        return raw[1:end if end != -1 else None].replace("''", "'").rstrip()
    v = raw.split("/", 1)[0].strip()
    if v in ("T", "F"):
        return v == "T"
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return v


SETTLED_S = 300          # an FF file that cannot be read and changed less than this ago is being written: wait for it
MAX_HEADER_BLOCKS = 36   # 36 x 2880 bytes: far more than the header of an FF file


def _header(f, name):
    """The header of the HDU at the position of f: {key: value}; f is left at the start of its data."""
    head = {}
    for _ in range(MAX_HEADER_BLOCKS):
        block = f.read(BLOCK)
        if len(block) < BLOCK:
            raise ValueError("%s: a header is cut short" % name)
        for i in range(0, BLOCK, 80):
            card = block[i:i + 80].decode("ascii", "replace")
            key = card[:8].strip()
            if key == "END":
                return head
            if card[8:10] == "= ":
                head[key] = _value(card[10:])
    raise ValueError("%s: a header without its END" % name)


def _data_size(head, name):
    bitpix, naxis = head.get("BITPIX"), head.get("NAXIS", 0)
    if not isinstance(bitpix, int) or bitpix not in (8, 16, 32, -32, -64) or not isinstance(naxis, int) or not 0 <= naxis <= 3:
        raise ValueError("%s: not a FITS image of this reader" % name)
    n = abs(bitpix) // 8 if naxis else 0
    for k in range(1, naxis + 1):
        d = head.get("NAXIS%d" % k)
        if not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= MAX_SIDE:
            raise ValueError("%s: a size of %r" % (name, d))
        n *= d
    return n


def fits_layout(path, hdus=None):
    """[(header, position of its data, bytes of its data)] of the first `hdus` HDUs of a FITS file (all: None),
    reading the headers only."""
    name, out = os.path.basename(path), []
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        while f.tell() < size and (hdus is None or len(out) < hdus):
            head = _header(f, name)
            pos, n = f.tell(), _data_size(head, name)
            if pos + n > size:
                raise ValueError("%s: the data are cut short" % name)
            out.append((head, pos, n))
            f.seek(pos + -(-n // BLOCK) * BLOCK)
    return out


def read_fits(path):
    """[(header dict, bytes of its data)] of every HDU of a FITS file."""
    out = []
    with open(path, "rb") as f:
        for head, pos, n in fits_layout(path):
            f.seek(pos)
            out.append((head, f.read(n)))
    return out


def _plane8(head, data, w, h, name):
    """One image of an FF file as w*h bytes (8 bits a value, as RMS keeps them)."""
    bp = head.get("BITPIX")
    if (head.get("NAXIS1"), head.get("NAXIS2")) != (w, h):
        raise ValueError("%s: %sx%s, not %dx%d" % (name, head.get("NAXIS1"), head.get("NAXIS2"), w, h))
    if bp == 8:
        return data
    if bp == 16:   # 16-bit values (BZERO 32768 for unsigned ones): kept within 0..255
        z = head.get("BZERO", 0)
        z = int(z) if isinstance(z, (int, float)) and math.isfinite(z) and abs(z) < 1e6 else 0
        vals = struct.unpack(">%dh" % (w * h), data)
        return bytes(min(255, max(0, v + z)) for v in vals)
    raise ValueError("%s: %d bits a value, not read" % (name, bp))


class FF:
    """One FF file: its size, frames, frame rate, start (UTC); its four images (bytes, row after row) are read when
    asked, never kept (a night is thousands of files)."""

    def __init__(self, path):
        self.path, self.name = path, os.path.basename(path)
        m = FF_RE.match(self.name)
        if not m:
            raise ValueError("%s: not the name of an FF file" % self.name)
        self.station = m.group(1)
        day, hms, frac = m.group(2), m.group(3), m.group(4)
        t = calendar.timegm((int(day[:4]), int(day[4:6]), int(day[6:]), int(hms[:2]), int(hms[2:4]), int(hms[4:]), 0, 0, 0))
        self.start = t + int(frac) / 10.0 ** len(frac)   # ms (3 digits) or µs (6), as RMS writes it
        self.counter = int(m.group(5))
        self.fits = m.group(6) == "fits"
        if self.fits:   # the primary header only: the images are found when they are read
            with open(path, "rb") as f:
                h0 = _header(f, self.name)
            self.h, self.w = h0.get("NROWS"), h0.get("NCOLS")
            nf, fps, self.first = h0.get("NFRAMES", -1), h0.get("FPS", -1), h0.get("FIRST", 0)
        else:
            with open(path, "rb") as f:
                head = f.read(36)
            if len(head) < 20:
                raise ValueError("%s: a header is cut short" % self.name)
            (flag,) = struct.unpack("<i", head[:4])
            if flag == -1:   # the newer .bin: nrows ncols nframes first camno decimation interleave fps*1000
                if len(head) < 36:
                    raise ValueError("%s: a header is cut short" % self.name)
                self.h, self.w, nf, self.first, _, _, _, fps1000 = struct.unpack("<8I", head[4:36])
                fps, self._off = fps1000 / 1000.0, 36
            else:            # the older one: nrows ncols nbits first camno, 2^nbits frames
                self.h = flag
                self.w, nbits, self.first, _ = struct.unpack("<4I", head[4:20])
                nf, fps, self._off = 2 ** nbits if nbits < 16 else -1, -1, 20
        if not (isinstance(self.w, int) and isinstance(self.h, int) and 0 < self.w <= MAX_SIDE and 0 < self.h <= MAX_SIDE):
            raise ValueError("%s: a size of %rx%r" % (self.name, self.w, self.h))
        # maxframe is 8 bits: a block holds 256 frames at most, whatever its header says
        self.frames = nf if isinstance(nf, int) and not isinstance(nf, bool) and 0 < nf <= 256 else 256
        self.fps = float(fps) if isinstance(fps, (int, float)) and math.isfinite(fps) and 0 < fps < 10000 else 25.0
        if self.fits:
            self.planes_at()   # the four images are where they should be, else the file is set aside

    def planes_at(self):
        """The headers and places of the four images of a FITS FF file (its first five HDUs, headers read only)."""
        lay = fits_layout(self.path, 5)[1:]
        if len(lay) < 4:
            raise ValueError("%s: %d images, not 4" % (self.name, len(lay)))
        for (hd, _, _), k in zip(lay, PLANES):
            if hd.get("BITPIX") not in (8, 16):
                raise ValueError("%s %s: %s bits a value, not read" % (self.name, k, hd.get("BITPIX")))
            if (hd.get("NAXIS1"), hd.get("NAXIS2")) != (self.w, self.h):
                raise ValueError("%s %s: %sx%s, not %dx%d" % (self.name, k, hd.get("NAXIS1"), hd.get("NAXIS2"), self.w, self.h))
        return lay

    def planes(self):
        """{maxpixel, maxframe, avepixel, stdpixel}: w*h bytes each, read now."""
        n = self.w * self.h
        if self.fits:
            out = {}
            with open(self.path, "rb") as f:
                for (hd, pos, size), k in zip(self.planes_at(), PLANES):
                    f.seek(pos)
                    out[k] = _plane8(hd, f.read(size), self.w, self.h, "%s %s" % (self.name, k))
            return out
        with open(self.path, "rb") as f:
            f.seek(self._off)
            data = f.read(4 * n)
        if len(data) != 4 * n:
            raise ValueError("%s: the images are cut short" % self.name)
        return {k: data[i * n:(i + 1) * n] for i, k in enumerate(PLANES)}

    def record(self):
        """What the fingerprint reads of this file: its four images, as written."""
        p = self.planes()
        return b"".join(p[k] for k in PLANES)

    def frame(self, k, p=None):
        """Frame k of the block, rebuilt: the largest value where it came at frame k, the mean elsewhere. p: its
        images when they are read already."""
        p = p or self.planes()
        mx, mf, av = p["maxpixel"], p["maxframe"], p["avepixel"]
        try:
            import numpy as np
        except ImportError:
            np = None
        if np is not None:
            a, f, m = (np.frombuffer(x, np.uint8) for x in (av, mf, mx))
            return np.where(f == (k & 0xFF), m, a).astype(np.uint8).tobytes()
        kk = k & 0xFF
        return bytes(m if f == kk else a for m, f, a in zip(mx, mf, av))


def parse_ftpdetectinfo(path):
    """{FF file name: [meteor]} of an FTPdetectinfo file; a meteor: {num, fps, points: [(frame, x, y, intensity,
    magnitude)]} with its frames counted within its FF file. Lines that cannot be read are left out."""
    out = {}
    with open(path, errors="replace") as f:
        lines = [x.rstrip("\n") for x in f]
    i, dash = 0, lambda s: s.startswith("-----") and set(s.strip()) == {"-"}
    while i < len(lines) and not lines[i].startswith("Per segment"):   # the header ends with this line
        i += 1
    i += 1
    while i < len(lines):
        if not dash(lines[i]):
            i += 1
            continue
        if i + 3 >= len(lines):
            break
        ff, head = lines[i + 1].strip(), lines[i + 3].split()
        i += 4
        pts = []
        while i < len(lines) and not dash(lines[i]):
            v = lines[i].split()
            i += 1
            if len(v) < 8 or "nan" in lines[i - 1].lower():
                continue
            try:
                fr, x, y, iv = float(v[0]), float(v[1]), float(v[2]), float(v[7])
                mag = float(v[8]) if len(v) > 8 else None
            except ValueError:
                continue
            if all(math.isfinite(t) and abs(t) < 1e9 for t in (fr, x, y, iv)):
                pts.append((fr, x, y, int(iv), mag if mag is not None and math.isfinite(mag) else None))
        try:
            num, fps = int(head[1]), float(head[3])
        except (IndexError, ValueError):
            num, fps = len(out.get(ff, [])) + 1, None
        if FF_RE.match(ff) and pts:
            out.setdefault(ff, []).append({"num": num, "fps": fps, "points": pts})
    return out


class Session:
    kind = "frames"
    pixel_format = "Mono8"
    bit_depth = 8

    def __init__(self, path):
        self.path = path
        names = sorted(n for n in os.listdir(path) if FF_RE.match(n))
        if not names:
            raise ValueError("no FF file in %s" % path)
        ffs, self.skipped = [], []   # skipped: [(name, why)]: a file cut short, damaged, of another size
        for n in names:
            try:
                ffs.append(FF(os.path.join(path, n)))
            except (OSError, ValueError, struct.error, OverflowError) as e:
                try:
                    age = time.time() - os.lstat(os.path.join(path, n)).st_mtime
                    fresh = -60 <= age < SETTLED_S   # a date in the future (a clock wrong when it was copied): not being written
                except OSError:
                    fresh = False
                if fresh:   # being written, most likely: the night is read later, whole, never without it
                    raise ValueError("%s changed less than %d min ago and cannot be read yet: %s" % (n, SETTLED_S // 60, e))
                self.skipped.append((n, str(e)))
        if not ffs:
            raise ValueError("no readable FF file in %s%s" % (path, ": " + self.skipped[0][1] if self.skipped else ""))
        sizes = {}
        for x in ffs:
            sizes[(x.w, x.h)] = sizes.get((x.w, x.h), 0) + 1
        size = max(sizes, key=lambda k: sizes[k])
        self.skipped += [(x.name, "%dx%d, not %dx%d as the others" % ((x.w, x.h) + size)) for x in ffs if (x.w, x.h) != size]
        self.skipped.sort()
        ffs = sorted((x for x in ffs if (x.w, x.h) == size), key=lambda x: x.start)
        self.ffs, self._last = ffs, (None, None)
        self.width, self.height = ffs[0].w, ffs[0].h
        self.fps = ffs[0].fps
        self.starts, n = [], 0
        for x in ffs:
            self.starts.append(n)
            n += x.frames
        self.frames = n
        self.start_utc = ffs[0].start
        self.end_utc = self.time_of(self.frames - 1)

    def locate(self, i):
        self._check(i)
        b = bisect.bisect_right(self.starts, i) - 1
        return self.ffs[b], i - self.starts[b]

    @property
    def pieces(self):   # the files of the session, in order (recording/rmsnight.py)
        return self.ffs

    piece_of = locate

    def frame(self, i):
        """Frame i rebuilt from the summary of its block (Mono8, width * height bytes). The images of the last block
        read are kept: the frames of one block are read one after the other."""
        x, k = self.locate(i)
        last = self._last   # one read of it: another thread may replace it meanwhile
        if last[0] is not x:
            last = self._last = (x, x.planes())
        return x.frame(k, last[1])

    def pixels(self, i):
        data = self.frame(i)
        try:
            import numpy as np
            return np.frombuffer(data, np.uint8).astype(np.uint16).reshape(self.height, self.width)
        except ImportError:
            import array
            return array.array("H", list(data))   # list: bytes would be read as 16-bit words

    def time_of(self, i):
        x, k = self.locate(i)
        return x.start + k / x.fps

    def index_at(self, utc):
        b = max(0, bisect.bisect_right([x.start for x in self.ffs], utc + 0.5 / self.fps) - 1)
        x = self.ffs[b]
        return self.starts[b] + max(0, min(x.frames - 1, round((utc - x.start) * x.fps)))

    def tracks(self):
        """The meteors RMS detected (FTPdetectinfo_*.txt), placed on the frames of this session, in the form of the
        detections of MeteorLink: [{tid, type, gbeg, gend, pts: [[g, x, y]], xbeg, ybeg, xend, yend, source}]."""
        by = {x.name: (b, x) for b, x in enumerate(self.ffs)}
        out, seen = [], set()
        for n in self.detect_files():
            for ff, meteors in parse_ftpdetectinfo(os.path.join(self.path, n)).items():
                if ff not in by:
                    continue
                b, x = by[ff]
                for m in meteors:
                    if (ff, m["num"]) in seen:   # the same meteor in another file of the folder
                        continue
                    seen.add((ff, m["num"]))
                    pts = [[self.starts[b] + min(x.frames - 1, max(0, int(round(fr)))), round(px, 2), round(py, 2)] for fr, px, py, _, _ in m["points"]]
                    pts.sort()
                    out.append({"tid": len(out) + 1, "type": "meteor", "gbeg": pts[0][0], "gend": pts[-1][0], "pts": pts,
                                "xbeg": pts[0][1], "ybeg": pts[0][2], "xend": pts[-1][1], "yend": pts[-1][2],
                                "source": "RMS %s, meteor %d" % (n, m["num"]), "approx": False})
        return sorted(out, key=lambda t: t["gbeg"])

    def detect_files(self):
        """The FTPdetectinfo files whose meteors are taken: the final one(s) of RMS when the folder has them, else every
        one (their meteors are then taken once by FF file and number)."""
        names = sorted(n for n in os.listdir(self.path) if FTP_RE.match(n) and os.path.isfile(os.path.join(self.path, n)))
        main = [n for n in names if FTP_MAIN_RE.match(n)]
        return main or names

    def summary_image(self):
        """(width, height, bytes): the maxpixel image of the FF file with the most meteors detected, else of the
        middle one: what RMS itself shows of a block (the whole trail of a meteor in one image)."""
        counts = {}
        for t in self.tracks():
            b = bisect.bisect_right(self.starts, t["gbeg"]) - 1
            counts[b] = counts.get(b, 0) + 1
        b = max(counts, key=lambda k: (counts[k], -k)) if counts else len(self.ffs) // 2
        return self.width, self.height, self.ffs[b].planes()["maxpixel"]

    def ground_truth(self):
        return []   # RMS keeps detections, not labels made by hand

    def chunks(self):
        """One piece per FF file, read as one record (its four images): [(name, first frame, 1, [path])]."""
        return [(x.name, self.starts[b], 1, [x.path]) for b, x in enumerate(self.ffs)]

    def chunk_frames(self, name):
        x = next(x for x in self.ffs if x.name == name)
        yield x.start, x.record()

    def files(self):
        """[(name, bytes)]: the FF files (those set aside too: they are served as they are) and the FTPdetectinfo
        files, plain files only, as /f/ serves them."""
        out = []
        for n in sorted(os.listdir(self.path)):
            p = os.path.join(self.path, n)
            if (FF_RE.match(n) or FTP_RE.match(n)) and os.path.isfile(p) and not os.path.islink(p):
                out.append((n, os.path.getsize(p)))
        return out

    def _check(self, i):
        if not (isinstance(i, int) and 0 <= i < self.frames):
            raise IndexError("frame %r out of 0..%d" % (i, self.frames - 1))


class Reader:
    name = "rms-ff"
    description = "RMS (Global Meteor Network): FF files, a summary of each block of frames in four images, and FTPdetectinfo"

    @staticmethod
    def probe(path):
        try:
            return os.path.isdir(path) and any(FF_RE.match(n) for n in os.listdir(path))
        except OSError:
            return False

    @staticmethod
    def open(path):
        return Session(path)
