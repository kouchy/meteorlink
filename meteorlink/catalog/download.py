"""What a visitor of the catalog takes away (docs/dev/catalog-internals.md).

A night weighs terabytes: it is never made into an archive on demand. Instead:

- an extract: the frames of a range of a session (an object and its margin, or a range chosen), at most
  EXTRACT_MAX_BYTES, as a ZIP holding a session folder that formats.open_session reads like the original: the
  segments (raw .bin, or .binz compressed without loss), their times (.csv), a session_*.json with the image size and
  format only, the labels of the range, a README and the SHA-256 of every file;
- the files of a session one by one, at their own address (/f/<dataset>/<session>/<file>), with byte ranges so that
  a download tool resumes where it stopped, and a manifest that lists them for such a tool;
- the small files: FMDT detections (CSV), published ground truth (JSON), the fmdt-check file.

Nothing here names a path of the server: a file is asked by its dataset, its session and its own name, and the name
is looked up among the files of that session, never joined to a folder.
"""

import csv
import hashlib
import importlib
import io
import json
import math
import contextlib
import os
import re
import shutil
import stat
import tempfile
import threading
import time
import zipfile

from meteorlink.catalog import runner   # the 8-bit frames as FMDT got them (black level, shift): the RMS extract
from meteorlink.recording import layout
from meteorlink.recording import replay
from meteorlink.recording.formats import rms
from meteorlink.recording.formats import rms_write
from meteorlink.recording.formats import video
from meteorlink.recording import segz
from meteorlink.recording import vidseg
from meteorlink.recording.frames import frame_to_hi_lo

EXTRACT_MAX_BYTES = 2 * 10 ** 9      # frames of one extract, as the camera gave them
EXTRACTS = threading.BoundedSemaphore(2)   # extracts being made at the same time: each one reads and writes as fast as it can
SENDING = threading.BoundedSemaphore(4)    # extracts made or being sent: each one holds a temporary file until it is sent
FILES = threading.BoundedSemaphore(16)     # files of sessions sent at the same time (a slow reader holds one)
SLOW_AFTER, SLOW_RATE = 300, 32 * 1024     # a download still under 32 KB/s on average after 5 min is cut (wget -c resumes a file of /f/)
SEND_BLOCK = 64 * 1024                     # bytes written at a time: a reader that takes none for the socket timeout is let go
LOG_MAX = 10 * 2 ** 20                     # a log of the catalog is renamed .1 past this size (one old copy kept)
CHUNK = 1 << 20
FILE_RE = re.compile(r"seg_\d{8}_\d{6}\.\d+\.(binz?|mkv|csv)")   # what /f/ serves: the segments and their times
SESSION_KEYS = ("width", "height", "pixel_format", "frame_bytes", "resulting_frame_rate", "exposure_us")   # what an extract tells of the camera
LABEL_KEYS = ("id", "num", "class", "note", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend", "utc")
CSV_HEAD = "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp"   # as the acquisition writes it: its rows are copied as they are


class DownloadError(ValueError):
    """What the visitor asked cannot be made (a range out of the session, too heavy...): its message is for them. Any
    other error of the readers may name a path of the server: it is never sent."""


class Limits:
    """At most n requests per address in a window of s seconds (extracts, files): a crawler does not get a night
    decoded. Kept in memory only, forgotten when the server stops; at most ADDRESSES addresses, the oldest go."""
    ADDRESSES = 10000

    def __init__(self, n, s):
        self.n, self.s, self.seen, self.lock = n, s, {}, threading.Lock()
        self.busy = set()   # addresses with an extract being made or sent: one at a time each

    def allow(self, who):
        now = time.monotonic()
        with self.lock:
            if len(self.seen) > self.ADDRESSES:   # many addresses: the expired ones go, then the oldest half
                self.seen = {k: v for k, v in self.seen.items() if v and now - v[-1] < self.s}
                if len(self.seen) > self.ADDRESSES // 2:
                    keep = sorted(self.seen, key=lambda k: self.seen[k][-1])[-(self.ADDRESSES // 2):]
                    self.seen = {k: self.seen[k] for k in keep}
            t = [x for x in self.seen.get(who, []) if now - x < self.s]
            if len(t) >= self.n:
                self.seen[who] = t
                return False
            t.append(now)
            self.seen[who] = t
            return True


EXTRACT_LIMIT = Limits(20, 600)
FILE_LIMIT = Limits(600, 600)


def log_file(path):
    """A log of the catalog opened to append: logs/ is 0750 and a new log 0640 (names of the team, of visitors who
    proposed, places: for the catalog and its group only, never the other accounts of the machine)."""
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d, mode=0o750, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(d, 0o750)
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o640), "a", encoding="utf-8")


def append(path, line, lock):
    """One line at the end of a log of the catalog; past LOG_MAX the log becomes <name>.1 (the one before goes)."""
    with lock:
        try:
            if os.path.getsize(path) > LOG_MAX:
                os.replace(path, path + ".1")
        except OSError:
            pass
        with log_file(path) as f:
            f.write(line + "\n")


class Log:
    """What was taken away, one JSON line per download, in the folder of the catalog (logs/downloads.jsonl): what
    is used. No address and no name of a visitor in it."""

    def __init__(self):
        self.lock = threading.Lock()

    def add(self, catalog_dir, **what):
        try:
            line = json.dumps(dict(utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **what), separators=(",", ":"))
            append(os.path.join(catalog_dir, "logs", "downloads.jsonl"), line, self.lock)
        except OSError:
            pass   # a log that cannot be written does not stop a download


LOG = Log()


def _split_us(t):
    """(whole seconds, microseconds) of a time, rounded to the microsecond first: 59.9999997 is 60.000000."""
    us = round(t * 1e6)
    return us // 1000000, us % 1000000


def utc_name(t):
    """Seconds since 1970 -> 20261213_200000.250000, as the acquisition names its files."""
    s, us = _split_us(t)
    return time.strftime("%Y%m%d_%H%M%S", time.gmtime(s)) + ".%06d" % us


def _csv_rows(seg):
    """The lines of the times of a segment, one per frame (as replay.Night reads them), or None without the file."""
    try:
        with open(segz.csv_path(seg.path), errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    rows = []
    for line in text.split("\n")[1:-1]:   # the lines replay.Night reads, and only those: one per frame
        p = line.split(",")
        if len(p) < 5 or not p[4].strip():
            continue
        try:
            replay.ut_to_ts(p[0]), int(p[3])
        except (ValueError, IndexError):
            continue
        rows.append(line)
    return rows


NUM_RE = re.compile(r"[0-9]{1,9}(\.[0-9]{1,6})?")
FORMAT_RE = re.compile(r"[A-Za-z0-9]{1,16}")


def session_files(folder):
    """The session_*.json of a session, in time order: one per start of the acquisition (each describes the segments
    written after it, until the next one). Only their names: /f/ serves what session_json() keeps of them. They are
    in acquisition/ of a night of layout 2 (session_path finds them again)."""
    return [os.path.basename(p) for p in layout.Paths(folder).sessions()
            if replay.SESSION_RE.fullmatch(os.path.basename(p))]


def session_path(folder, name):
    """The path of the session file called name (one of session_files: compared, never joined from outside)."""
    return os.path.join(layout.Paths(folder).acquisition, name) if name in session_files(folder) else None


def session_json(path):
    """What an extract or /f/ gives of a session_*.json: the image and the camera, each value checked, nothing of
    the machine. DownloadError when it does not describe the frames."""
    j = replay.read_json(path)
    if not isinstance(j, dict):
        raise DownloadError("this session has no description of its frames")
    j = dict({"pixel_format": "Mono8"}, **j)   # as replay.Night reads it
    out = {k: str(j.get(k)).strip() for k in SESSION_KEYS if j.get(k) is not None}
    out = {k: v for k, v in out.items() if (FORMAT_RE if k == "pixel_format" else NUM_RE).fullmatch(v)}
    if not {"width", "height", "pixel_format", "frame_bytes"} <= set(out):
        raise DownloadError("this session has no description of its frames")
    return out


def session_for(folder, utc0):
    """The path of the session_*.json that describes a segment starting at utc0 (the last one written before it, as
    replay.Night reads them), None when there is none."""
    best = None
    for n in session_files(folder):
        try:   # a file the reader does not take (damaged, of something else) describes nothing, as for the reader
            session_json(session_path(folder, n))
        except (DownloadError, OSError):
            continue
        m = replay.SESSION_RE.fullmatch(n)
        if replay.ut_to_ts("%s_%s.%s" % m.groups()) <= utc0 + 5:
            best = n
        elif best is None:
            best = n   # the reader falls back on the first one
    return session_path(folder, best) if best else None


def plan(night, a, b):
    """The pieces of the frames a..b (included): [(segment, first frame in it, number of frames)], and the bytes."""
    night.refresh()
    if not night.total:
        raise DownloadError("no frame in this session")
    a, b = max(0, int(a)), min(night.total - 1, int(b))
    if b < a:
        raise DownloadError("the range is empty")
    out, g, size = [], a, 0
    while g <= b:
        i, s, k = night.locate(g)
        n = min(s.n - k, b - g + 1)
        out.append((s, k, n))
        size += n * s.fb
        g += n
    return a, b, out, size


# ---- FITS: the frames as one cube, for the tools of astronomy (astropy, ds9, SAOImage) ----
FITS_BLOCK = 2880


def fits_card(key, value=None, comment=""):
    """One card of a FITS header, 80 ASCII characters."""
    ascii_ = lambda t: "".join(c if 32 <= ord(c) < 127 else "?" for c in str(t))
    comment = ascii_(comment)
    if value is None:   # COMMENT: its text in columns 9 to 80
        return ((key.ljust(8) + comment[:72]) if key in ("COMMENT", "HISTORY") else key).ljust(80)
    if isinstance(value, bool):
        v = ("T" if value else "F").rjust(20)
    elif isinstance(value, int):
        v = str(value).rjust(20)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("a FITS value must be finite")
        r = repr(value)
        v = (r if value == 0 or (1e-4 <= abs(value) < 1e15 and "e" not in r) else "%.9E" % value).rjust(20)   # always a point, E upper case
    else:
        txt = ascii_(value)[:68]
        while len(txt.replace("'", "''")) > 68:   # the quotes are doubled: never cut a pair
            txt = txt[:-1]
        v = ("'" + txt.replace("'", "''").ljust(8) + "'").ljust(20)
    return (key.ljust(8) + "= " + v + (" / " + comment if comment else ""))[:80].ljust(80)


def fits_header(w, h, n, cards):
    """The primary header of a cube of n frames of w x h pixels on 16 bits, then the cards given, padded."""
    text = [fits_card("SIMPLE", True, "conforms to FITS standard"), fits_card("BITPIX", 16, "16-bit signed integers"),
            fits_card("NAXIS", 3), fits_card("NAXIS1", w, "width"), fits_card("NAXIS2", h, "height"), fits_card("NAXIS3", n, "frames")]
    text += cards + [fits_card("END")]
    raw = "".join(text).encode("ascii")
    return raw + b" " * (-len(raw) % FITS_BLOCK)


def fits_frame(data, w, h, fmt):
    """One frame as FITS wants it: one big-endian 16-bit value per pixel, rows from the bottom (FITS counts rows
    upwards), each value as MeteorLink reads it (12 bits: top 8 then next 4; 8 bits as they are)."""
    hi, lo = frame_to_hi_lo(data, w, h, fmt)
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None:
        v = np.frombuffer(hi, np.uint8).astype(np.int16)
        if lo is not None:
            v = (v << 4) | np.frombuffer(lo, np.uint8)
        return v.reshape(h, w)[::-1].astype(">i2").tobytes()   # big-endian at the end: an operation gives the native order
    import array
    import sys
    v = array.array("h", list(hi)) if lo is None else array.array("h", ((x << 4) | y for x, y in zip(hi, lo)))
    if sys.byteorder == "little":
        v.byteswap()
    rows = [v[r * w:(r + 1) * w].tobytes() for r in range(h)]
    return b"".join(reversed(rows))


FITS_FORMATS = ("Mono8", "Mono12p", "Mono12", "Mono16")   # what frame_to_hi_lo reads (Mono16: its top 12 bits)
FITS_HEAD = FITS_BLOCK   # the header written by extract: 6 + 15 cards at most, one block


def fits_bytes(w, h, n):
    """The size of the FITS cube of n frames."""
    data = 2 * w * h * n
    return FITS_HEAD + data + (-data % FITS_BLOCK)


def _as_recorded(night, g, fb):
    """The bytes of frame g when they are what the session file of the extract describes; DownloadError for a frame
    read in a video (encoded since the extract was prepared) or of another size."""
    data, meta = night.frame(g)
    if meta.get("encoded") or len(data) != fb:
        raise DownloadError("frame %d is not as the camera gave it any more%s" % (g, " (kept as an 8-bit video)" if meta.get("encoded") else ""))
    return data


def prepare(night, a, b, fmt, max_read=None):
    """What an extract of the frames a..b would be, refused (DownloadError) before anything is made when it cannot:
    (first, last, pieces, bytes of frames, the description of its frames)."""
    a, b, pieces, size = plan(night, a, b)
    if any(night.video_frames(s, k, n) for s, k, n in pieces):
        # (only their 8 high bits are left: neither the frames the session file describes nor what FMDT was given)
        raise DownloadError("these frames are kept as an 8-bit video (H.264): no extract is made of them yet")
    if len({(s.w, s.h, s.fmt, s.fb) for s, _, _ in pieces}) > 1:   # one extract, one description of its frames
        raise DownloadError("these frames were recorded with two settings of the camera: extract them apart")
    desc = session_for(night.folder, pieces[0][0].utc0)
    if not desc:
        raise DownloadError("this session has no description of its frames")
    desc = session_json(desc)
    s0 = pieces[0][0]
    if fmt == "fits":
        if s0.fmt not in FITS_FORMATS:
            raise DownloadError("frames in %s cannot be written as FITS yet: take the .bin or .binz extract" % s0.fmt)
        size = fits_bytes(s0.w, s0.h, b - a + 1)
    if fmt == "rms":
        if s0.fmt not in RMS_FORMATS:
            raise DownloadError("frames in %s cannot be written for RMS yet: take the .bin or .binz extract" % s0.fmt)
        try:
            importlib.import_module("numpy")   # the FF files are summed with it
        except ImportError:
            raise DownloadError("an extract for RMS needs numpy on this server: take another format")
        most = min(RMS_READ_MAX, max_read or RMS_READ_MAX)   # the frames read count, not the small FF files made of them
        if size > most:   # what is read and summed, before the first byte is sent: the FF files weigh 1/64 of it
            raise DownloadError("%d frames: at most %d in one extract for RMS (%.1f GB of frames read)"
                                % (b - a + 1, most // max(1, s0.fb), most / 1e9))
        size = rms_bytes(s0.w, s0.h, b - a + 1)
    return a, b, pieces, size, desc


# ---- RMS (the Global Meteor Network): FF files of 256 frames on 8 bits, and the labels as an FTPdetectinfo ----
RMS_READ_MAX = 8 * 10 ** 9   # frames read for one extract for RMS (about 2 min at 1920x1200, a few minutes of work)
RMS_FORMATS = ("Mono8", "Mono12p", "Mono12")   # what runner.gray8 makes 8-bit, as FMDT got them during the night


def rms_bytes(w, h, n):
    """The size of the FF files of n frames (one per 256): a primary header, then four images each with its header."""
    plane = w * h + (-(w * h) % FITS_BLOCK)
    return -(-n // rms_write.FRAMES) * (FITS_BLOCK + 4 * (FITS_BLOCK + plane))


def rms_station(dataset):
    """The station code of the FF names: RMS's own is a country and four characters (FR0001); ours, from the id of the
    dataset, letters and digits, six at most (the names say where the frames come from, not an RMS station)."""
    code = re.sub(r"[^A-Za-z0-9]", "", dataset).upper()[:6]
    return code or "ML0001"


def rms_meteors(labels, a, b, blocks, station_names):
    """The labels of class meteor with their two points, on the frames a..b, as FTPdetectinfo meteors: one per FF file
    they cross (RMS counts frames within an FF file), their points one per frame along the line from the first point
    to the last. blocks: [first frame of each FF file]; station_names: their names."""
    out = []
    for m in labels:
        try:   # a label written by hand may hold anything: one that is not numbers is left out
            if m.get("class") != "meteor":
                continue
            x0, y0, x1, y1 = (float(m[k]) for k in ("xbeg", "ybeg", "xend", "yend"))
            gb, ge = int(m["gbeg"]), int(m["gend"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(v) for v in (x0, y0, x1, y1)):
            continue
        if ge < a or gb > b:
            continue
        span = max(1, ge - gb)
        for i, g0 in enumerate(blocks):
            g1 = min(b, g0 + rms_write.FRAMES - 1)
            lo, hi = max(gb, g0, a), min(ge, g1)
            if lo > hi:
                continue
            pts = []
            for g in range(lo, hi + 1):
                t = (g - gb) / span
                pts.append((float(g - g0), x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, 0))
            out.append((station_names[i], len(out) + 1, pts))
    return out


def extract(night, a, b, fmt, labels, about, out, tmpdir=None, max_bytes=None):
    """Write the ZIP of the frames a..b into the file object out (seekable). fmt: 'bin' (raw) or 'binz'
    (compressed without loss, zstd when the server has it). labels: the published labels of the session (frames of
    its timeline). about: {dataset, session, title, citation, license, url}. tmpdir: where the compressed pieces are
    made (the cache of the catalog). fmt 'fits': the frames as one FITS cube (frames.fits) and their times
    (frames.csv) instead of a session folder. Returns (name, frames, bytes of frames)."""
    a, b, pieces, size, desc = prepare(night, a, b, fmt)
    s0 = pieces[0][0]
    most = EXTRACT_MAX_BYTES if max_bytes is None else max_bytes   # the settings of the catalog (web.py) give it
    if size > most:
        raise DownloadError("%d frames weigh %.1f GB: at most %.1f GB in one extract" % (b - a + 1, size / 1e9, most / 1e9))
    top = "%s_%s_%d-%d" % (about["dataset"], about["session"], a, b)
    sums = []
    codec = "zstd" if segz.codec_available("zstd") else "none"
    tmp = tempfile.mkdtemp(prefix="catalog_extract_", dir=tmpdir)
    try:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            def put(name, data):
                z.writestr(top + "/" + name, data)
                sums.append((hashlib.sha256(data).hexdigest(), name))

            def put_file(name, path):
                h = hashlib.sha256()
                with open(path, "rb") as f, z.open(top + "/" + name, "w", force_zip64=True) as w:
                    for blk in iter(lambda: f.read(CHUNK), b""):
                        h.update(blk)
                        w.write(blk)
                sums.append((h.hexdigest(), name))

            first = None
            g = a
            if fmt == "rms":
                pieces_ = []   # FF files: the loop below writes nothing more
                levels, per_seg = runner.frames8(night, s0.fmt)
                station = rms_station(about["dataset"])
                blocks = list(range(a, b + 1, rms_write.FRAMES))
                names = []
                for g0 in blocks:
                    n = min(rms_write.FRAMES, b - g0 + 1)
                    blk = rms_write.FFBlock(s0.w, s0.h)
                    for g in range(g0, g0 + n):
                        try:
                            blk.add(runner.frame8(night, g, levels, per_seg, s0.w, s0.h, s0.fmt)[0])
                        except runner.RunError as e:   # (a frame encoded since the extract was prepared)
                            raise DownloadError(str(e))
                    t0 = night.frame_utc(*night.locate(g0)[1:])
                    name = rms_write.ff_name(station, t0, g0 - a)
                    names.append(name)
                    put(name, rms_write.ff_fits_bytes(s0.w, s0.h, blk.planes(), float(s0.fps or 25.0), nframes=n, first=g0 - a,
                                                      date_obs=rms_write.date_obs(t0), cards=[
                        rms_write.card("ORIGIN", "MeteorLink Catalog"), rms_write.card("DATASET", about["dataset"]),
                        rms_write.card("SESSION", about["session"]), rms_write.card("FRAME0", g0, "first frame, in the session")]))
                t0 = night.frame_utc(*night.locate(a)[1:])
                ftp = "FTPdetectinfo_%s_%s.txt" % (station, time.strftime("%Y%m%d_%H%M%S", time.gmtime(int(t0))))
                put(ftp, rms_write.ftpdetectinfo_text([(nm, station, num, pts) for nm, num, pts in rms_meteors(labels, a, b, blocks, names)],
                                                      top, float(s0.fps or 25.0), "MeteorLink Catalog, the published ground truth").encode())
                rows = ["%d,%s,%.6f" % (j, utc_name(night.frame_utc(*night.locate(a + j)[1:])), night.frame_utc(*night.locate(a + j)[1:]))
                        for j in range(b - a + 1)]
                put("frames.csv", ("frame,utc,utc_s\n" + "\n".join(rows) + "\n").encode())
            elif fmt == "fits":
                pieces_ = []   # one cube: the loop below writes nothing more
                t0 = night.frame_utc(s0, pieces[0][1])
                exp = desc.get("exposure_us")
                sec, us = _split_us(t0)
                cards = [fits_card("BUNIT", "ADU", "on 12 bits (or 8), as MeteorLink reads them"),
                         fits_card("DATE-OBS", time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(sec)) + ".%06d" % us, "UTC of the first frame"),
                         fits_card("PIXFMT", s0.fmt, "pixel format of the camera"),
                         fits_card("FPS", float(s0.fps or 25.0), "frames per second"),
                         fits_card("FRAME0", a, "first frame, in the session"),
                         fits_card("DATASET", about["dataset"]), fits_card("SESSION", about["session"]),
                         fits_card("ORIGIN", "MeteorLink Catalog"), fits_card("LICENSE", about["license"])]
                if exp:
                    cards.append(fits_card("EXPTIME", float(exp) / 1e6, "seconds"))
                cards += [fits_card("COMMENT", comment=c) for c in (
                    "The UTC time of every frame is in frames.csv (the frames are not evenly spaced",
                    "when the camera lost some). Rows count upwards, as FITS does: row 1 is the bottom",
                    "of the image the camera gave. Values on 12 bits (or 8) as MeteorLink reads them.",
                    "From " + about["url"])]
                h = hashlib.sha256()
                with z.open(top + "/frames.fits", "w", force_zip64=True) as w:
                    head = fits_header(s0.w, s0.h, b - a + 1, cards)
                    assert len(head) == FITS_HEAD, "the header must weigh what fits_bytes says"
                    h.update(head)
                    w.write(head)
                    total = 0
                    for j in range(b - a + 1):
                        blk = fits_frame(_as_recorded(night, a + j, s0.fb), s0.w, s0.h, s0.fmt)
                        h.update(blk)
                        w.write(blk)
                        total += len(blk)
                    pad = b"\0" * (-total % FITS_BLOCK)
                    h.update(pad)
                    w.write(pad)
                sums.append((h.hexdigest(), "frames.fits"))
                rows = ["%d,%s,%.6f" % (j, utc_name(night.frame_utc(*night.locate(a + j)[1:])), night.frame_utc(*night.locate(a + j)[1:]))
                        for j in range(b - a + 1)]
                put("frames.csv", ("frame,utc,utc_s\n" + "\n".join(rows) + "\n").encode())
            else:
                pieces_ = pieces
            for s, k, n in pieces_:
                rows = _csv_rows(s)
                t0 = night.frame_utc(s, k)
                first_ut = rows[k].split(",")[0] if rows and k < len(rows) else ""
                stem = "seg_" + (first_ut if re.fullmatch(r"\d{8}_\d{6}\.\d{1,9}", first_ut) else utc_name(t0))
                first = first or stem[4:]
                if fmt == "binz":
                    p = os.path.join(tmp, stem + ".binz")
                    with segz.Writer(p, s.w, s.h, s.fmt, s.fb, codec=codec) as w:
                        for j in range(n):
                            w.write(_as_recorded(night, g + j, s.fb))
                    put_file(stem + ".binz", p)
                    os.remove(p)
                else:
                    h = hashlib.sha256()
                    with z.open(top + "/" + stem + ".bin", "w", force_zip64=True) as w:
                        for j in range(n):
                            data = _as_recorded(night, g + j, s.fb)
                            h.update(data)
                            w.write(data)
                    sums.append((h.hexdigest(), stem + ".bin"))
                lines = rows[k:k + n] if rows and len(rows) >= k + n else \
                    ["%s,%d,ok,%d,0" % (utc_name(night.frame_utc(s, k + j)), g + j, g + j) for j in range(n)]
                put(stem + ".csv", (CSV_HEAD + "\n" + "\n".join(lines) + "\n").encode())
                g += n
            if first:
                put("session_%s.json" % first, json.dumps(desc, indent=1).encode())
            mine = [dict({k: m.get(k) for k in LABEL_KEYS if k in m}, gbeg=m["gbeg"] - a, gend=m["gend"] - a)
                    for m in labels if m.get("gend", -1) >= a and m.get("gbeg", 1 << 60) <= b]
            put("labels.json", json.dumps({"note": "labels of the published ground truth that overlap these frames; "
                                                   "gbeg and gend count from the first frame of this extract (frame %d of the session)" % a,
                                           "labels": mine}, indent=1).encode())
            put("README.txt", readme(about, a, b, fmt, codec).encode())
            z.writestr(top + "/SHA256SUMS", "".join("%s  %s\n" % x for x in sums))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return top + ".zip", b - a + 1, size


def readme(about, a, b, fmt, codec):
    return """%(title)s
%(line)s

Frames %(a)d to %(b)d of the session %(session)s of the dataset %(dataset)s (%(n)d frames),
taken from %(url)s

Licence: %(license)s
How to cite: %(citation)s

%(body)s""" % dict(about, a=a, b=b, n=b - a + 1, line="=" * len(about["title"]), body=FITS_README if fmt == "fits" else RMS_README if fmt == "rms" else SESSION_README % (
        "raw .bin files" if fmt == "bin" else ".binz files, compressed without loss (%s)" % codec))


SESSION_README = """This folder is a session as MeteorLink writes them: the frames as the camera gave them (%s), the UTC time of
every frame (.csv), the image size and format (session_*.json). labels.json holds the labels of the published ground
truth that overlap these frames. SHA256SUMS lets you check every file (sha256sum -c SHA256SUMS).

To read it with the MeteorLink Python package:

    from meteorlink.recording import formats
    s = formats.open_session("<this folder>", "meteorlink-segments")
    pixels = s.pixels(0)        # first frame of the extract, one value per pixel
    utc = s.time_of(0)          # its UTC time, seconds since 1970
"""
RMS_README = """The FF files and the FTPdetectinfo file are in the formats of RMS, the software of the Global Meteor Network: its
tools (SkyFit2, the viewers of FF files) open them as they are. Each FF file summarises 256 frames (the last one
fewer) in four 8-bit images: the largest value of each pixel, the frame where it came, the mean and the standard
deviation of the others (as RMS defines them; ties give the first frame). The 8-bit frames are those FMDT got during the night (the black level and the shift of the
acquisition). FTPdetectinfo holds the meteors of the published ground truth (their first and last points; the points
between are on the line), uncalibrated; the station code of the names comes from the id of the dataset, it is not an
RMS station. frames.csv gives the UTC time of every frame; labels.json the labels that overlap these frames (every
class). SHA256SUMS lets you check every file (sha256sum -c SHA256SUMS).

To read it with the MeteorLink Python package:

    from meteorlink.recording import formats
    s = formats.open_session("<this folder>", "rms-ff")
    s.frame(0), s.tracks()
"""
FITS_README = """frames.fits holds the frames as one cube (width x height x frames, 16-bit integers; rows count upwards, as FITS
does). frames.csv gives the UTC time of every frame: they are not evenly spaced when the camera lost some.
labels.json holds the labels of the published ground truth that overlap these frames (y counted from the top of the
image the camera gave). SHA256SUMS lets you check every file (sha256sum -c SHA256SUMS).

To read it with astropy:

    from astropy.io import fits
    cube = fits.getdata("frames.fits")    # cube[i] is frame i, cube[i][::-1] as the camera gave it
"""


SEGMENTS = "meteorlink-segments"


# the formats whose files are the data, served one by one: which names are theirs
OWN_FILES = {"rms-ff": lambda n: bool(rms.FF_RE.match(n) or rms.FTP_RE.match(n)),
             "video": lambda n: bool(video.EXT_RE.match(n))}


def _rms_names(folder, match=OWN_FILES["rms-ff"]):
    """The files of a session that /f/ serves for a format of OWN_FILES (RMS: its FF files and FTPdetectinfo files;
    videos: its video files), plain files, no link."""
    out = []
    for n in sorted(os.listdir(folder)):
        p = os.path.join(folder, n)
        if match(n) and os.path.isfile(p) and not os.path.islink(p):
            out.append((n, os.path.getsize(p)))
    return out


def files(folder, fmt=SEGMENTS):
    """The files of a session that /f/ serves: [(name, bytes)]: its session_*.json (bytes None: made from them), its
    segments (the raw one when a segment is there twice, as the readers do) and their times, in time order. Only
    what file_path() finds again. Listed from the folder: no night is opened. RMS: its FF and FTPdetectinfo files."""
    if fmt in OWN_FILES:
        try:
            return _rms_names(folder, OWN_FILES[fmt])
        except OSError:
            return []
    out = []
    for n in session_files(folder):
        try:
            session_json(session_path(folder, n))
        except (DownloadError, OSError):
            continue
        out.append((n, None))
    for p in vidseg.list_segments(layout.Paths(folder).recording):   # (a segment encoded: its video, docs/video-format.md)
        for q in (p, segz.csv_path(p)):
            if not FILE_RE.fullmatch(os.path.basename(q)):
                continue
            try:
                if not os.path.islink(q):
                    out.append((os.path.basename(q), os.path.getsize(q)))
            except OSError:
                pass
    return out


def open_plain(path):
    """The file at path, opened to be read, when it is a plain file and not a link (one put there since the listing
    is not followed, a named pipe does not block). OSError otherwise."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("%s: not a plain file" % os.path.basename(path))
        os.set_blocking(fd, True)
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def file_path(folder, name, fmt=SEGMENTS):
    """The path of the file of this session called name, None when it has none: the name is compared, never joined."""
    if fmt in OWN_FILES:   # the name of one of its files (no "/" can match): only that one is looked at
        if not OWN_FILES[fmt](name or "") or "/" in name or "\\" in name:
            return None
        p = os.path.join(folder, name)
        return p if os.path.isfile(p) and not os.path.islink(p) else None   # opened with open_plain() all the same
    if not FILE_RE.fullmatch(name or ""):
        return None
    for p in vidseg.list_segments(layout.Paths(folder).recording):
        for q in (p, segz.csv_path(p)):
            if os.path.basename(q) == name and os.path.isfile(q) and not os.path.islink(q):   # a link put there since the index: not served
                return q
    return None


def detections_csv(tracks, fps):
    """The FMDT tracks of a session as CSV: what FMDT saw, where and when (frames of the session timeline)."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["type", "track", "first_frame", "last_frame", "duration_s", "x_first", "y_first", "x_last", "y_last", "launch", "run"])
    for t in sorted(tracks, key=lambda t: (t.get("gbeg", 0), t.get("tid", 0))):
        w.writerow([t.get("type"), t.get("tid"), t.get("gbeg"), t.get("gend"), round((t.get("gend", 0) - t.get("gbeg", 0) + 1) / (fps or 25), 3),
                    t.get("xbeg"), t.get("ybeg"), t.get("xend"), t.get("yend"), t.get("launch"), t.get("run")])
    return out.getvalue()


def parse_range(header, size):
    """'bytes=a-b' (one range) -> (start, end included); None: the whole file (no range, or one this server does not
    read: several ranges, a range written wrong; RFC 7233 says to ignore it); False: a range past the end (416)."""
    if not header:
        return None
    m = re.fullmatch(r"bytes=(\d{0,19})-(\d{0,19})", header.strip())
    if not m or not (m.group(1) or m.group(2)) or (m.group(1) and m.group(2) and int(m.group(2)) < int(m.group(1))):
        return None
    if m.group(1):
        a = int(m.group(1))
        b = min(size - 1, int(m.group(2))) if m.group(2) else size - 1
    else:   # the last n bytes
        if not int(m.group(2)):
            return False
        a, b = max(0, size - int(m.group(2))), size - 1
    return (a, b) if a < size else False
