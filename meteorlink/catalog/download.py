"""What a visitor of the catalog takes away (docs/dev/catalog-internals.md).

A night weighs terabytes: it is never made into an archive on demand. Instead:

- an extract (recording/extract.py, and the format of RMS here): the frames of a range of a session (an object and its margin, or a range chosen), at most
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
import importlib
import io
import json
import math
import contextlib
import os
import re
import stat
import threading
import time

from meteorlink.catalog import runner   # the 8-bit frames as FMDT got them (black level, shift): the RMS extract
from meteorlink.recording import extract as frames_out   # the extracts themselves: Campaign makes the same
from meteorlink.recording import layout
from meteorlink.recording import metadata
from meteorlink.recording.formats import rms
from meteorlink.recording.formats import rms_write
from meteorlink.recording.formats import video
from meteorlink.recording import segz
from meteorlink.recording import vidseg

DownloadError, TooHeavy, FITS_BLOCK, LABEL_KEYS = frames_out.DownloadError, frames_out.TooHeavy, frames_out.FITS_BLOCK, frames_out.LABEL_KEYS
session_files, session_path, session_json = frames_out.session_files, frames_out.session_path, frames_out.session_json
EXTRACT_MAX_BYTES = 2 * 10 ** 9      # frames of one extract, as the camera gave them
EXTRACTS = threading.BoundedSemaphore(2)   # extracts being made at the same time: each one reads and writes as fast as it can
SENDING = threading.BoundedSemaphore(4)    # extracts made or being sent: each one holds a temporary file until it is sent
FILES = threading.BoundedSemaphore(16)     # files of sessions sent at the same time (a slow reader holds one)
SLOW_AFTER, SLOW_RATE = 300, 32 * 1024     # a download still under 32 KB/s on average after 5 min is cut (wget -c resumes a file of /f/)
SEND_BLOCK = 64 * 1024                     # bytes written at a time: a reader that takes none for the socket timeout is let go
LOG_MAX = 10 * 2 ** 20                     # a log of the catalog is renamed .1 past this size (one old copy kept)
FILE_RE = re.compile(r"seg_\d{8}_\d{6}\.\d+\.(binz?|mkv|csv)")   # what /f/ serves: the segments and their times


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


def prepare(night, a, b, fmt, max_read=None, max_bytes=None):
    """extract.prepare(), and the format of RMS (max_read: the bytes of frames read for it)."""
    if fmt != "rms":
        return frames_out.prepare(night, a, b, fmt, max_bytes)
    most = min(RMS_READ_MAX, max_read or RMS_READ_MAX)   # the frames read count, not the small FF files made of them
    a, b, pieces, _ = frames_out.plan(night, a, b)
    s0 = pieces[0][0]
    if (b - a + 1) * s0.w * s0.h > most:   # (said before any file is looked at; exactly, below)
        raise DownloadError("%d frames: at most %d in one extract for RMS (%.1f GB of frames read)" % (b - a + 1, most // max(1, s0.fb), most / 1e9))
    a, b, pieces, _, desc, f = frames_out.prepare(night, a, b, "bin")
    if f.codec:   # (what FMDT was given is made from the frames of the camera: its black level, its shift)
        raise DownloadError("these frames are kept as a video: an extract for RMS needs those of the camera. Take another format")
    if f.fmt not in RMS_FORMATS:
        raise DownloadError("frames in %s cannot be written for RMS yet: take the .bin or .binz extract" % f.fmt)
    try:
        importlib.import_module("numpy")   # the FF files are summed with it
    except ImportError:
        raise DownloadError("an extract for RMS needs numpy on this server: take another format")
    size = (b - a + 1) * f.fb
    if size > most:   # what is read and summed, before the first byte is sent: the FF files weigh 1/64 of it
        raise DownloadError("%d frames: at most %d in one extract for RMS (%.1f GB of frames read)"
                            % (b - a + 1, most // max(1, f.fb), most / 1e9))
    return a, b, pieces, rms_bytes(f.w, f.h, b - a + 1), desc, f


NOT_TOLD = ("model", "gain", "gamma")   # of the camera: the page of a dataset says what its owner wants known


def source_of(about):
    """What names a passage of a session in its metadata.json."""
    return {k: about.get(k) for k in ("dataset", "session", "title", "url", "license", "citation")}


def extract(night, a, b, fmt, labels, about, out, tmpdir=None, max_bytes=None, tracks=()):
    """extract.extract() of the frames a..b of a session, or the files of RMS. max_bytes: EXTRACT_MAX_BYTES when not given
    (web.py gives the one of the settings). labels, tracks: markers of the timeline, as visitors may see them."""
    most = EXTRACT_MAX_BYTES if max_bytes is None else max_bytes
    about = dict(about, origin="MeteorLink Catalog")
    meta = lambda a, b, pieces, name: metadata.dump(metadata.build(night, a, b, pieces, labels, tracks, source_of(about), name, less=NOT_TOLD))
    if fmt != "rms":
        return frames_out.extract(night, a, b, fmt, meta, about, out, tmpdir=tmpdir, max_bytes=most)
    a, b, pieces, size, _, _ = prepare(night, a, b, fmt)
    frames_out.too_heavy(a, b, size, most)
    top = "%s_%s_%d-%d" % (about["dataset"], about["session"], a, b)
    frames_out.write(out, top, meta(a, b, pieces, top + ".zip"), lambda z: _write_rms(z, night, a, b, pieces[0][0], labels, about, top),
                     frames_out.readme(about, a, b, RMS_README))
    return top + ".zip", b - a + 1, size


def _write_rms(z, night, a, b, s0, labels, about, top):
    """The FF files of the frames a..b, an FTPdetectinfo of the meteors labelled, the time of each frame."""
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
        z.put(name, rms_write.ff_fits_bytes(s0.w, s0.h, blk.planes(), float(s0.fps or 25.0), nframes=n, first=g0 - a,
                                            date_obs=rms_write.date_obs(t0), cards=[
            rms_write.card("ORIGIN", "MeteorLink Catalog"), rms_write.card("DATASET", about["dataset"]),
            rms_write.card("SESSION", about["session"]), rms_write.card("FRAME0", g0, "first frame, in the session")]))
    t0 = night.frame_utc(*night.locate(a)[1:])
    ftp = "FTPdetectinfo_%s_%s.txt" % (station, time.strftime("%Y%m%d_%H%M%S", time.gmtime(int(t0))))
    z.put(ftp, rms_write.ftpdetectinfo_text([(nm, station, num, pts) for nm, num, pts in rms_meteors(labels, a, b, blocks, names)],
                                            top, float(s0.fps or 25.0), "MeteorLink Catalog, the published ground truth").encode())
    z.put("frames.csv", frames_out.frame_times(night, a, b))


RMS_README = """The FF files and the FTPdetectinfo file are in the formats of RMS, the software of the Global Meteor Network: its
tools (SkyFit2, the viewers of FF files) open them as they are. Each FF file summarises 256 frames (the last one
fewer) in four 8-bit images: the largest value of each pixel, the frame where it came, the mean and the standard
deviation of the others (as RMS defines them; ties give the first frame). The 8-bit frames are those FMDT got during the night (the black level and the shift of the
acquisition). FTPdetectinfo holds the meteors of the published ground truth (their first and last points; the points
between are on the line), uncalibrated; the station code of the names comes from the id of the dataset, it is not an
RMS station. frames.csv gives the UTC time of every frame; metadata.json the camera and the objects of these frames (labelled,
of every class, and detected). SHA256SUMS lets you check every file (sha256sum -c SHA256SUMS).

To read it with the MeteorLink Python package:

    from meteorlink.recording import formats
    s = formats.open_session("<this folder>", "rms-ff")
    s.frame(0), s.tracks()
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
