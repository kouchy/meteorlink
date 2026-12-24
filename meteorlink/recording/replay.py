"""Replay of recorded nights for the meteor dashboard: index the raw segments of a night folder, read any frame,
and place FMDT detections on the night timeline.

The folder of a camera (<night>/<camera> in layout 3, the night itself in layout 2: docs/users/night-layout.md;
layout.Paths says where each file is) holds:
  recording/seg_<UTC>.bin / .csv      raw frames (frame_bytes each) + one CSV row per frame, with the columns
                            Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp; only Local_UT (column 0)
                            and Frame_Index (column 3) are read, a row without its fifth column is not complete yet
  recording/seg_<UTC>.binz  the same frames compressed without loss (tools/segz.py, docs/segment-format.md), read the same way
  acquisition/session_<UTC>.json  width, height, pixel format, frame_bytes (one per acquisition start)
  fmdt/live/<launch>_run_<N>/  tracks.txt (written when the FMDT run ends), fmdt_params.txt
  fmdt/live/fmdt_index.csv  FMDT_Session,FMDT_Frame,Frame_Index,... (a header line per acquisition process)
  fmdt/meteor_clips/<launch>_run<N>_meteor_<mid>_track_<tid>.mp4   clips, written during the night

Global frame number g: the frames of all segments, end to end, in time order. Standard library only.
"""

import array
import bisect
import datetime as dt
import hashlib
import json
import os
import re
import threading
import time

from meteorlink.recording import host
from meteorlink.recording import layout
from meteorlink.recording import logz
from meteorlink.recording import segz

SEG_RE = re.compile(r"seg_(\d{8})_(\d{6})\.(\d+)\.binz?$")
SESSION_RE = re.compile(r"session_(\d{8})_(\d{6})\.(\d+)\.json$")
LAUNCH_RE = re.compile(r"(\d{8})_(\d{6})_run_(\d+)$")
CLIP_RE = re.compile(r"(\d{8}_\d{6})_run(\d+)_meteor_(\d+)_track_(\d+)\.mp4$")
TRACK_RE = re.compile(r"^\s*(\d+)\s*\|\|\s*(\d+)\s*\|\s*([-\d.]+)\s*\|\s*([-\d.]+)\s*\|\|\s*(\d+)\s*\|\s*([-\d.]+)\s*\|"
                      r"\s*([-\d.]+)\s*\|\|\s*(\w+)")


DAY_TS = {}   # 'YYYYMMDD' -> epoch seconds of its midnight UTC


def ts(day, hms, frac="0"):
    """Called once per frame of a night (a million times): no strptime, which took most of the opening time."""
    d = DAY_TS.get(day)
    if d is None:
        d = dt.datetime.strptime(day, "%Y%m%d").replace(tzinfo=dt.timezone.utc).timestamp()
        if len(DAY_TS) > 1000:
            DAY_TS.clear()
        DAY_TS[day] = d
    h, m, sec = int(hms[:2]), int(hms[2:4]), int(hms[4:6])
    if len(hms) != 6 or h > 23 or m > 59 or sec > 60:
        raise ValueError("bad time: %s" % hms)
    return d + h * 3600 + m * 60 + sec + float("0." + frac)


def ut_to_ts(s):
    """'20261210_214659.431647' -> epoch seconds."""
    d, rest = s.split("_", 1)
    hms, _, frac = rest.partition(".")
    return ts(d, hms, frac or "0")


def read_json(p):
    try:
        with open(p) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class Segment:
    __slots__ = ("path", "utc0", "size", "fb", "n", "w", "h", "fmt", "fps", "first_fi", "fis", "uts", "csv_size", "csv_t", "csv_pos")

    def __init__(self, path, utc0):
        self.path, self.utc0 = path, utc0
        self.size, self.fb, self.n, self.first_fi = -1, 0, 0, None
        self.fis, self.uts, self.csv_size, self.csv_t, self.csv_pos = None, None, -1, 0.0, 0


def _by_stem(night):
    """(segs, {stem: the indexes in segs of the segments of that name, in order}) of a night, kept until its segments are
    listed again. The page asks for the labels of a night at every refresh: looking for the segment of each label through
    the whole list took 0.2 s for a night of 335 segments and 269 labels on a small machine, during which no image left."""
    memo = getattr(night, "_stems", None)
    if memo is None or memo[0] is not night.segs:
        segs, by = night.segs, {}
        for i, s in enumerate(segs):
            by.setdefault(segz.stem(s.path), []).append(i)
        memo = night._stems = (segs, by)
    return memo


def session_info(j):
    """{w, h, fmt, fb, fps} of a session_*.json as read (a dict), None when it is not the file of an acquisition: the
    one rule of what a session file is (the reader of the night, the runner of the catalog)."""
    try:
        return {"w": int(j["width"]), "h": int(j["height"]), "fmt": j.get("pixel_format", "Mono8"),
                "fb": int(j["frame_bytes"]), "fps": float(str(j.get("resulting_frame_rate") or 25).split()[0])}
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OverflowError):
        return None


class Night:
    """Index of one night folder; refreshed cheaply (only the last segment grows)."""

    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()
        self.segs, self.starts, self.total, self.t = [], [], 0, 0.0
        self.sessions = []  # (utc, info)
        self.paths = layout.Paths(folder)
        self.fidx = FmdtIndex(self.paths.fmdt_index)

    def _paths(self):
        """The folders of the night, looked at again: a night that starts gets its folders of layout 2 then."""
        if not self.paths.layout == layout.LAYOUT:
            self.paths = layout.Paths(self.folder)
            if self.fidx.path != self.paths.fmdt_index:
                self.fidx = FmdtIndex(self.paths.fmdt_index)
        return self.paths

    def _sessions(self):   # [(utc, session_info)] of the session files of the night, in time order
        out = []
        for p in self._paths().sessions():
            m = SESSION_RE.search(p)
            if not m:
                continue
            info = session_info(read_json(p))
            if info:
                out.append((ts(*m.groups()), info))
        return sorted(out, key=lambda x: x[0])

    def refresh(self, max_age=1.0):
        with self.lock:
            if time.time() - self.t < max_age and self.segs:
                return
            self.sessions = self._sessions()
            if not self.sessions:
                self.segs, self.starts, self.total, self.t = [], [], 0, time.time()
                return
            known = {s.path: s for s in self.segs}
            segs = []
            for p in segz.list_segments(self.paths.recording):   # .bin or .binz, the raw one when both exist
                m = SEG_RE.search(p)
                if not m:
                    continue
                s = known.get(p) or Segment(p, ts(*m.groups()))
                try:
                    size = os.path.getsize(p)
                except OSError:
                    continue
                if size != s.size:
                    info = self.sessions[0][1]
                    for t0, inf in self.sessions:  # the acquisition start that wrote this segment
                        if t0 <= s.utc0 + 5:
                            info = inf
                    s.size, s.fb, s.w, s.h, s.fmt, s.fps = size, info["fb"], info["w"], info["h"], info["fmt"], info["fps"]
                    s.n = segz.frame_count(p) if segz.is_compressed(p) else (size // s.fb if s.fb else 0)
                if s.n:
                    segs.append(s)
            starts, g = [], 0
            for s in segs:
                starts.append(g)
                g += s.n
            self.segs, self.starts, self.total, self.t = segs, starts, g, time.time()

    def refresh_tail(self, full_age=0.1):
        """The newest frames of a night being written, at the price of one stat: only its last segment is looked at
        again, which is where the frames come. When it did not grow (a new segment may have started, or nothing is
        written), the whole night is looked at again, at most every full_age seconds. For the live image, asked up to
        the frame rate of the camera: refresh() reads every session file and stats every segment."""
        with self.lock:
            s = self.segs[-1] if self.segs else None
            if s is not None:
                try:
                    size = os.path.getsize(s.path)
                    n = s.n if size == s.size else segz.frame_count(s.path) if segz.is_compressed(s.path) else (size // s.fb if s.fb else 0)
                except OSError:
                    n = -1
                if n > s.n:   # (the same Segment as in self.segs: its start does not move, the total grows)
                    self.total += n - s.n
                    s.size, s.n = size, n
                    return
        self.refresh(max_age=full_age)

    def locate(self, g):
        self.refresh()
        if not self.total:
            raise ValueError("no raw frame in %s" % self.folder)
        g = max(0, min(self.total - 1, int(g)))
        i = bisect.bisect_right(self.starts, g) - 1
        return i, self.segs[i], g - self.starts[i]

    def frame(self, g):
        """(bytes, meta) of frame g."""
        return self._frame(g, segz.read_frame)

    def view(self, g):
        """As frame(), for display_image only: the bytes may be a segz.View, faster to make."""
        return self._frame(g, segz.view_frame)

    def _frame(self, g, read):
        i, s, k = self.locate(g)
        if segz.is_compressed(s.path):
            data = read(s.path, k)
        else:
            with open(s.path, "rb") as f:
                f.seek(k * s.fb)
                data = f.read(s.fb)
        utc = self.frame_utc(s, k)
        return data, {"g": self.starts[i] + k, "w": s.w, "h": s.h, "fmt": s.fmt, "segment": os.path.basename(s.path),
                      "frame": k, "frames": s.n, "utc": utc}

    # --- per-frame CSV (UTC, Frame_Index) ----------------------------------------------------------------------- #
    def _load_csv(self, s):
        if s.fis is not None and time.time() - s.csv_t < 1.0:
            return  # checked less than 1 s ago: no stat per call (thousands of calls per detections() pass)
        p = segz.csv_path(s.path)
        s.csv_t = time.time()
        try:
            size = os.path.getsize(p)
        except OSError:
            return
        if size == s.csv_size and s.fis is not None:
            return
        # The CSV of the segment being written grows: only its new lines are read (the whole file each second, up to
        # 3000 lines, took 10 to 20 ms of every second of a live view on a Raspberry Pi 5). One reader at a time for
        # a night (the lock is the night's: a slow disk under another night makes nobody wait here), and the arrays
        # are replaced, not changed: who holds the ones of before reads them whole.
        with self.__dict__.setdefault("csv_lock", threading.Lock()):
            # first reading, or a file that got shorter: another one in its place, read from its start. (A longer
            # file written in its place is not told apart: the driver never writes a segment twice, and the number
            # of a file is no proof on exFAT, where it changes when the system forgets the file.)
            if s.fis is None or size < s.csv_size:
                fis, uts, pos = array.array("q"), array.array("d"), 0
            else:
                fis, uts, pos = array.array("q", s.fis), array.array("d", s.uts), s.csv_pos
            with open(p, "rb") as f:
                f.seek(pos)
                data = f.read()
            # flushed by blocks, its last line is often cut in the middle (a Frame_Index '7489' read as '74'): only
            # complete lines are used, the rest is read again with what follows
            end = data.rfind(b"\n") + 1
            lines = data[:end].decode(errors="replace").split("\n")[:-1]
            for line in lines[1:] if pos == 0 else lines:   # (the first line of the file: the names of the columns)
                parts = line.split(",")
                if len(parts) < 5 or not parts[4].strip():
                    continue
                try:
                    u, fi = ut_to_ts(parts[0]), int(parts[3])
                except (ValueError, IndexError):
                    continue
                uts.append(u)
                fis.append(fi)
            s.fis, s.uts, s.csv_size, s.csv_pos = fis, uts, size, pos + end
            if fis:
                s.first_fi = fis[0]

    def frame_utc(self, s, k):
        self._load_csv(s)
        if s.uts is not None and k < len(s.uts):
            return s.uts[k]
        return s.utc0 + k / (s.fps or 25.0)

    def first_fi(self, s):
        if s.first_fi is None:
            try:
                with open(segz.csv_path(s.path), errors="replace") as f:
                    next(f, None)
                    line = next(f, "")
                parts = line.split(",")
                if not line.endswith("\n") or len(parts) < 5:
                    return None  # first data line not completely written yet
                s.first_fi = int(parts[3])
            except (OSError, ValueError, IndexError):
                return None
        return s.first_fi

    def _launch_index(self, launch_utc, next_launch_utc):
        """[(first Frame_Index, segment number)] of the segments written by one launch (cached)."""
        key = (launch_utc, next_launch_utc, len(self.segs), self.segs[-1].n if self.segs else 0)
        c = getattr(self, "_li_cache", {})
        if key not in c:
            lst = []
            for i, s in enumerate(self.segs):
                if s.utc0 >= launch_utc - 1 and (next_launch_utc is None or s.utc0 < next_launch_utc - 1):
                    f0 = self.first_fi(s)
                    if f0 is not None:
                        lst.append((f0, i))
            c = {k: v for k, v in c.items() if k[:2] != key[:2]}
            c[key] = lst
            self._li_cache = c
        return c[key]

    def g_from_fi(self, launch_utc, next_launch_utc, fi):
        """Global frame of the acquisition frame index fi of the launch started at launch_utc (None if not stored)."""
        self.refresh()
        lst = self._launch_index(launch_utc, next_launch_utc)
        j = bisect.bisect_right(lst, (fi, 1 << 60)) - 1
        if j < 0:
            return None
        i = lst[j][1]
        s = self.segs[i]
        self._load_csv(s)
        if s.fis:
            k = bisect.bisect_left(s.fis, fi)
            if k < len(s.fis) and s.fis[k] == fi:
                return self.starts[i] + k
            return None
        k = fi - (s.first_fi or 0)
        return self.starts[i] + k if 0 <= k < s.n else None

    def label_g(self, seg, k, utc):
        """The frame of the timeline of a labelled frame: its segment and index, else its time when a segment of the
        folder holds that time, else None. A label survives .bin -> .binz; a label whose frames are not here (night
        being copied or compressed, segments removed) has no place: it must not land on the nearest frame."""
        self.refresh()
        try:
            k = int(k)
        except (TypeError, ValueError, OverflowError):   # missing, written wrong, infinite
            k = -1
        seg = seg if isinstance(seg, str) else ""
        segs, by = _by_stem(self)
        for i in by.get(segz.stem(seg), ()):
            if 0 <= k < segs[i].n:
                return self.starts[i] + k
        if not isinstance(utc, (int, float)) or not utc or utc != utc or utc in (float("inf"), float("-inf")):
            return None
        for s in self.segs:
            if s.utc0 - 0.5 <= utc <= s.utc0 + s.n / (s.fps or 25.0) + 0.5:
                return self.g_from_utc(utc)
        return None

    def g_from_utc(self, utc):
        self.refresh()
        if not self.segs:
            return None
        i = max(0, bisect.bisect_right([s.utc0 for s in self.segs], utc) - 1)
        s = self.segs[i]
        k = int((utc - s.utc0) * (s.fps or 25.0) + 1e-3)   # the exact time of a frame is that frame, not the one before (epoch floats)
        return self.starts[i] + max(0, min(s.n - 1, k))

    def bands(self):
        """Segments as [start, frames, utc0] for the timeline."""
        self.refresh()
        return [[self.starts[i], s.n, round(s.utc0, 3)] for i, s in enumerate(self.segs)]

    def launches(self):
        """Launch ids of the night (from the FMDT run folders), sorted, with their UTC."""
        out = {}
        for d in self._paths().run_dirs():
            m = LAUNCH_RE.search(os.path.basename(d))
            if m:
                out[m.group(1) + "_" + m.group(2)] = ts(m.group(1), m.group(2))
        return sorted(out.items(), key=lambda x: x[1])

    def fi_range(self, launch_utc, next_launch_utc):
        self.refresh()
        lst = self._launch_index(launch_utc, next_launch_utc)
        if not lst:
            return None
        last_seg = self.segs[lst[-1][1]]
        self._load_csv(last_seg)
        last = last_seg.fis[-1] if last_seg.fis else None
        return (lst[0][0], last) if last is not None else None


class FmdtIndex:
    """fmdt_index.csv, parsed incrementally: (block, session) -> Frame_Index of each FMDT frame."""

    def __init__(self, path):
        self.path = path
        self.offset, self.block, self.partial = 0, -1, b""
        self.data = {}
        self.lock = threading.Lock()
        self.checked = 0.0

    def update(self, max_age=0.0):
        if max_age and time.time() - self.checked < max_age:
            return  # checked recently: no stat per call
        with self.lock:
            self.checked = time.time()
            try:
                size = os.path.getsize(self.path)
            except OSError:
                return
            if size < self.offset:
                self.offset, self.block, self.partial, self.data = 0, -1, b"", {}
            if size == self.offset:
                return
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                buf = self.partial + f.read()
                self.offset = f.tell()
            lines = buf.split(b"\n")
            self.partial = lines.pop()
            for line in lines:
                if line.startswith(b"FMDT_Session"):
                    self.block += 1
                    continue
                parts = line.split(b",", 3)
                if len(parts) < 3:
                    continue
                try:
                    sess, fr, fi = int(parts[0]), int(parts[1]), int(parts[2])
                except ValueError:
                    continue
                a = self.data.setdefault((max(0, self.block), sess), array.array("q"))
                if fr == len(a):
                    a.append(fi)

    def fi(self, block, session, frame):
        self.update(max_age=1.0)
        a = self.data.get((block, session))
        return a[frame] if a is not None and 0 <= frame < len(a) else None


def parse_tracks(path):
    tracks = []
    try:
        with open(path, errors="replace") as f:
            for line in f:
                m = TRACK_RE.match(line)
                if m:
                    tracks.append({"tid": int(m.group(1)), "fbeg": int(m.group(2)), "xbeg": float(m.group(3)),
                                   "ybeg": float(m.group(4)), "fend": int(m.group(5)), "xend": float(m.group(6)),
                                   "yend": float(m.group(7)), "type": m.group(8)})
    except OSError:
        pass
    return tracks


CLIP_LAG_S = 5.5  # a clip file is last written ~5.5 s after the end of its meteor (measured on demo nights)
METEOR_DONE_AFTER = 15  # without clips: a meteor not seen for 15 frames is finished (the margin a clip waits for)
FINISHED_AFTER = 75  # a star/noise track not seen for 75 frames (3 s) is considered finished
PTS_FULL = 300      # first points of a track kept at every frame (a meteor lasts a few dozen frames)
PTS_MAX = 1500      # beyond, long tracks (stars followed for hours) keep a thinned trajectory: one point every
                    # `step` frames, the step doubling each time the list reaches PTS_MAX; the last point is always kept


PTS_SENT = 40       # points of a star / noise trajectory sent to the page (first and last included)


def add_point(t, frame, cx, cy):
    t["last"] = (frame, cx, cy)
    pts = t["pts"]
    if len(pts) < PTS_FULL or frame - pts[-1][0] >= t.get("step", 25):
        pts.append((frame, cx, cy))
        if len(pts) >= PTS_MAX:
            t["pts"] = pts[:PTS_FULL] + pts[PTS_FULL::2]
            t["step"] = t.get("step", 25) * 2


def add_measure(t, surf, mag):
    """Smallest / largest surface (pixels) and largest magnitude of a track over its frames (mag: None when FMDT
    does not compute it)."""
    t["smin"] = surf if t["smin"] is None else min(t["smin"], surf)
    t["smax"] = surf if t["smax"] is None else max(t["smax"], surf)
    if mag is not None:
        t["mag"] = mag if t["mag"] is None else max(t["mag"], mag)


MEASURES = ("smin", "smax", "mag")


def track_points(t):
    """The kept points of a track, ending with its last position."""
    pts = list(t["pts"])
    last = t.get("last")
    if last and (not pts or pts[-1][0] != last[0]):
        pts.append(last)
    return pts


class FrameLogReader:
    """Reads the per-frame FMDT logs of a run (--log-path: one NNNNN.txt per FMDT frame, on the internal disk) while
    the run goes on, in a background thread. Keeps, for every track, its frames, its type at each frame and its
    centre: enough to place a track exactly on the night timeline as soon as it is finished, long before tracks.txt
    (written only when the run ends).

    Once the run has ended, the same frames are read from its packed logs (frame_logs.logz in the run folder,
    tools/logz.py) when the frame files are not there any more: the night went to another disk or machine. The packed
    file holds the same bytes, so the trajectories are the same."""

    def __init__(self, run_dir):
        self.run_dir = run_dir
        try:
            with open(os.path.join(run_dir, "log_path.txt")) as f:
                self.log_dir = f.read().strip()
        except OSError:
            self.log_dir = None
        self.packed = None        # the packed logs (logz.Reader), once they are what is read: see _packed
        self.bad = None           # why the packed logs cannot be read (damaged): not tried again
        self.from_packed = 0      # frames read from the packed logs
        self.next = 0             # next frame to read
        self.tracks = {}          # tid -> {"f0", "f1", "type", "pts": [(frame, x, y)]}
        self.window = {}          # last frames: frame -> (RoIs, associations), to find where a new track started
        self.lock = threading.Lock()
        self.last_seen = time.time()
        self.thread = None
        self.complete = False     # every frame file of an ENDED run has been read
        self.low = False          # background reading of a finished run: low priority, small steps
        self.stop = False         # set when the reader leaves READERS: its thread ends

    def run_ended(self):
        return run_ended(self.run_dir)

    def _parse(self, path, frame):
        try:
            with open(path, errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            return False
        return self._parse_lines(lines, frame)

    def _parse_lines(self, lines, frame):
        """RoIs of frame t (track id, type, centre) and associations RoI(t-1) -> RoI(t)."""
        section, rois, assoc = None, {}, {}
        for line in lines:
            if line.startswith("# Frame n"):
                section = "t" if ("(t)" in line and "(t-1)" not in line) else None
                continue
            if line.startswith("# Associations"):
                section = "assoc"
                continue
            if line.startswith("# Motion") or line.startswith("# Tracks"):
                section = None
                continue
            if not section or line.startswith("#") or not line.strip():
                continue
            parts = line.split("||")
            try:
                if section == "t" and len(parts) >= 5:
                    rid = int(parts[0])
                    tid_s, typ = [x.strip() for x in parts[1].split("|")[:2]]
                    cx, cy = [float(x) for x in parts[4].split("|")[:2]]
                    surf = int(parts[3].split("|")[0])
                    try:   # "-" when FMDT does not compute it
                        mag = float(parts[5]) if len(parts) > 5 else None
                    except ValueError:
                        mag = None
                    rois[rid] = (int(tid_s) if tid_s.isdigit() else 0, typ, cx, cy, surf, mag)
                elif section == "assoc" and len(parts) >= 2:
                    prev, cur = [int(x) for x in parts[0].split("|")[:2]]
                    assoc[cur] = prev
            except (ValueError, IndexError):
                continue
        self.window[frame] = (rois, assoc)
        self.window.pop(frame - 32, None)
        for rid, (tid, typ, cx, cy, surf, mag) in rois.items():
            if not tid:
                continue  # RoI not (yet) in a track
            t = self.tracks.get(tid)
            if t is None:
                # FMDT gives an id to a track only once confirmed, a few frames after its start: walk back the
                # associations to its first RoI
                pts, r, f = [], rid, frame
                t = {"type": typ, "smin": None, "smax": None, "mag": None}
                while f - 1 in self.window and len(pts) < 30:
                    prev = self.window[f][1].get(r)
                    if prev is None or prev not in self.window[f - 1][0]:
                        break
                    p = self.window[f - 1][0][prev]
                    pts.insert(0, (f - 1, p[2], p[3]))
                    add_measure(t, p[4], p[5])
                    r, f = prev, f - 1
                t.update(f0=f, f1=frame, pts=pts)
                self.tracks[tid] = t
            t["f1"], t["type"] = frame, typ
            add_measure(t, surf, mag)
            add_point(t, frame, cx, cy)
        return True

    def _packed(self):
        """The packed logs of the run, when they are what is to be read: the next frame file is not there and the run
        has ended. Only a closed file (its footer says how many frames it holds): one being written, or cut, would
        give trajectories that stop early and would be saved as those of the whole run. None otherwise."""
        if self.bad or (self.log_dir and os.path.exists(os.path.join(self.log_dir, "%05d.txt" % self.next))):
            return None
        if self.packed is None:
            path = os.path.join(self.run_dir, logz.NAME)
            if not os.path.isfile(path) or not self.run_ended():
                return None
            try:
                z = logz.Reader(path)
            except logz.LogzError as e:
                self.bad = str(e)
                return None
            except OSError:
                return None
            if not z.complete:
                return None
            self.packed = z
        return self.packed

    def _step_packed(self, z, budget):
        """Same reading as the frame files, from the packed logs: the frames in order from self.next, up to the first
        one that is missing. A block that cannot be read (damaged, disk gone) leaves the reading where it is: never
        marked complete, nothing saved."""
        n = 0
        k = max(0, bisect.bisect_right([b[1] for b in z.blocks], self.next) - 1)
        try:
            while k < len(z.blocks) and n < budget:
                for frame, text in z.block(k):
                    if frame < self.next:
                        continue
                    if frame > self.next or n >= budget:
                        break
                    lines = text.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n").split("\n")
                    with self.lock:
                        self._parse_lines(lines, frame)
                        self.next += 1
                    n += 1
                    self.from_packed += 1
                else:
                    k += 1
                    continue
                break
        except logz.LogzError as e:
            self.bad = str(e)
            return n
        except OSError:
            return n
        if n < budget:   # stopped before the budget: the end of the file, or a frame that is missing
            self.complete = True
        return n

    def step(self, budget=20000):
        """Read the frame files that are complete (the next one exists, or the run has ended); the packed logs of an
        ended run when its frame files are not there."""
        z = self._packed()
        if z is not None:
            return self._step_packed(z, budget)
        if not self.log_dir:
            return 0
        n = 0
        ended = None
        while n < budget:
            p = os.path.join(self.log_dir, "%05d.txt" % self.next)
            if not os.path.exists(p):
                if ended is None:
                    ended = self.run_ended()
                if ended and os.path.isdir(self.log_dir):
                    z = self._packed()   # frame files gone since they were packed: the packed logs have the others
                    if z is not None:
                        return n + self._step_packed(z, budget - n)
                    self.complete = True
                break
            if not os.path.exists(os.path.join(self.log_dir, "%05d.txt" % (self.next + 1))):
                if ended is None:
                    ended = self.run_ended()
                if not ended:
                    break  # file being written
            with self.lock:
                self._parse(p, self.next)
                self.next += 1
            n += 1
        return n

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        if self.low:   # a finished run read again (after a dashboard restart): never compete with the night
            try:
                os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 19)
            except (AttributeError, OSError):
                pass
        idle = 0
        while idle < 600 and not self.stop:  # stops after 10 min without new frame (run over, dashboard not looking)
            n = self.step(500 if self.low else 20000)
            if self.complete:
                _save_trajectories(self.run_dir, self)   # kept on disk: a dashboard restart does not lose them
                break
            if n:
                idle = 0
                if self.low:
                    time.sleep(0.02)   # let the dashboard threads run (GIL)
            else:
                idle += 1
                time.sleep(1)
            if time.time() - self.last_seen > 1800 and not self.low:
                break  # nobody asked for 30 min

    def finished(self, clip_tids, min_len=FINISHED_AFTER, no_clips=False):
        """Finished tracks: meteors that have their clip (final classification), other tracks not seen for a while.
        Star / noise tracks still followed by FMDT are given too (ongoing=True, up to the last frame read) once they
        last `min_len` frames: a bright star can be followed for the whole run. no_clips: a run that writes no clip;
        a meteor is then finished once FMDT has not seen it for METEOR_DONE_AFTER frames."""
        self.last_seen = time.time()
        with self.lock:
            last = self.next - 1
            out = []
            for tid, t in self.tracks.items():
                if tid in clip_tids:
                    if last > t["f1"]:
                        out.append(dict(t, tid=tid, type="meteor", pts=track_points(t)))
                elif no_clips and t["type"] == "meteor":
                    if last - t["f1"] >= METEOR_DONE_AFTER:
                        out.append(dict(t, tid=tid, pts=track_points(t)))
                elif t["type"] != "meteor" and last - t["f1"] >= FINISHED_AFTER:
                    out.append(dict(t, tid=tid, pts=track_points(t)))
                elif t["type"] != "meteor" and t["f1"] - t["f0"] >= min_len:
                    out.append(dict(t, tid=tid, pts=track_points(t), ongoing=True))
            return out, last


def run_ended(run_dir):
    """The FMDT run has ended: its tracks.txt ends with FMDT's closing lines. (Not "tracks.txt is not empty": FMDT
    writes its header there as soon as it starts, line-buffered by the dashboard launcher.) Or the next run of the same
    launch exists: the night runner (nightrun.py) starts run N+1 only once run N has exited (a crashed run never writes its closing lines)."""
    m = re.match(r"(.*_run_)(\d+)$", run_dir.rstrip("/"))
    if m and os.path.isdir(m.group(1) + str(int(m.group(2)) + 1)):
        return True
    try:
        with open(os.path.join(run_dir, "tracks.txt"), "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 4096))
            tail = f.read()
    except OSError:
        return False
    return b"End of the program" in tail or b"Tracks statistics" in tail


READERS = {}
READERS_LOCK = threading.Lock()


class NoTracks:
    """What stands for the frame logs of a run when they are not followed: nothing known from them."""
    complete, measured, tracks = False, True, {}

    def finished(self, clip_tids, min_len=None, no_clips=False):
        return [], -1


def frame_log_reader(run_dir, low=False):
    if not FOLLOW[0]:
        return NoTracks()
    with READERS_LOCK:
        r = READERS.get(run_dir)
        if r is not None and not isinstance(r, FrameLogReader) and not run_ended(run_dir):
            r = None   # saved trajectories of a run that is still going on: never valid, read it again
        if r is None:
            if len(READERS) > 400:   # many runs (FMDT crashing in a loop): stop the old readers' threads too
                for old in READERS.values():
                    if isinstance(old, FrameLogReader):
                        old.stop = True
                READERS.clear()
            r = READERS[run_dir] = FrameLogReader(run_dir)
            r.low = low
        if isinstance(r, FrameLogReader):
            r.start()
        return r


TRAJ_FILE = "trajectories.json"   # in the run folder: trajectories of a finished run, read once from its frame logs
TRAJ_IN_RUN = "<run folder>"
TRAJ_DIR = [None]   # where the trajectories read from the frame logs are saved. None (default): nowhere, a reader
                    # never writes. TRAJ_IN_RUN: next to the run, in the night (the application that records the
                    # nights). A folder: there. The file of the run folder is read in every case when it exists.
FOLLOW = [False]    # read the per-frame logs of FMDT (and keep reading those of a run in progress): only the
                    # application that records nights. Off, the tracks come from tracks.txt and saved trajectories.


def set_traj_dir(folder):
    TRAJ_DIR[0] = folder


def set_follow(on):
    FOLLOW[0] = bool(on)


def _traj_cache(run_dir):
    return os.path.join(TRAJ_DIR[0], hashlib.sha1(os.path.realpath(run_dir).encode()).hexdigest()[:24] + ".json")


class SavedTracks:
    """Trajectories of a finished run, loaded from TRAJ_FILE (same .tracks / .next as a FrameLogReader)."""
    complete = True

    def __init__(self, tracks):
        self.tracks, self.next = tracks, -2
        # False: file written before the surfaces were kept (read again once, in the background: see upgrade_measures)
        self.measured = not tracks or any("smax" in t for t in tracks.values())

    def finished(self, clip_tids, min_len=None, no_clips=False):
        """Same as FrameLogReader.finished, for a run that has ended (e.g. FMDT crashed: no tracks in tracks.txt)."""
        out = [dict(t, tid=tid, type="meteor" if tid in clip_tids else t["type"], pts=list(t["pts"]))
               for tid, t in self.tracks.items()]
        return out, max((t["f1"] for t in self.tracks.values()), default=-1)


def _save_trajectories(run_dir, reader):
    """Write the trajectories of a finished run (meteors: every kept point; stars / noise: PTS_SENT points, all
    the page uses) and replace the reader by them in READERS (the reader holds far more points)."""
    try:
        with reader.lock:
            data = {}
            for tid, t in reader.tracks.items():
                pts = track_points(t)
                if t["type"] != "meteor":
                    pts = _thin(pts, PTS_SENT)
                data[str(tid)] = {"type": t["type"], "f0": t["f0"], "f1": t["f1"], "pts": [list(p) for p in pts],
                                  "smin": t["smin"], "smax": t["smax"], "mag": t["mag"]}
        if not TRAJ_DIR[0]:
            return
        path = os.path.join(run_dir, TRAJ_FILE)
        if TRAJ_DIR[0] != TRAJ_IN_RUN:
            os.makedirs(TRAJ_DIR[0], exist_ok=True)
            path = _traj_cache(run_dir)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp, path)
        saved = _load_trajectories(run_dir)
    except (OSError, ValueError):
        return
    with READERS_LOCK:
        cur = READERS.get(run_dir)   # replaces the reader, or older saved trajectories (without the surfaces)
        if saved is not None and (cur is reader or (cur is not None and not isinstance(cur, FrameLogReader))):
            READERS[run_dir] = saved


def _load_trajectories(run_dir):
    path = os.path.join(run_dir, TRAJ_FILE)
    if TRAJ_DIR[0] not in (None, TRAJ_IN_RUN) and not os.path.exists(path):
        path = _traj_cache(run_dir)
    try:
        with open(path) as f:
            data = json.load(f)
        return SavedTracks({int(k): dict({m: v[m] for m in MEASURES if m in v}, type=v["type"], f0=v["f0"],
                                         f1=v["f1"], pts=[tuple(p) for p in v["pts"]]) for k, v in data.items()})
    except (OSError, ValueError, KeyError, TypeError):
        return None


def run_trajectories(run_dir):
    """Trajectories of a finished run, or None while they are not all known: in memory, else from TRAJ_FILE, else
    the frame logs (the frame files, else the packed logs of the run: frame_logs.logz) are read again in the
    background (low priority) and saved to TRAJ_FILE."""
    with READERS_LOCK:
        r = READERS.get(run_dir)
    if r is not None:
        if r.complete:
            if not getattr(r, "measured", True):
                upgrade_measures(run_dir)
            return r
        frame_log_reader(run_dir)   # (re)start its thread
        return None
    saved = _load_trajectories(run_dir) if run_ended(run_dir) else None
    if saved is not None:
        with READERS_LOCK:
            READERS.setdefault(run_dir, saved)
        if not saved.measured:
            upgrade_measures(run_dir)
        return saved
    if os.path.exists(os.path.join(run_dir, "log_path.txt")) or os.path.isfile(os.path.join(run_dir, logz.NAME)):
        frame_log_reader(run_dir, low=True)
    return None


# Trajectories saved before the surfaces were kept: their frame logs are read once more, one run at a time, in ONE
# low priority thread (a night has ~150 runs and ~1 million frame files), never while a night is running. The old
# trajectories stay in use meanwhile; a run whose frame logs are gone keeps them (no surface for its tracks).
UPGRADE = {"queue": [], "seen": set(), "thread": None, "done": 0, "lock": threading.Lock()}


def night_running():
    """A night is being recorded, as the application says (recording/host.py). It used to look for the process name
    basler_meteor, which never matched: the kernel cuts basler_meteor_night to basler_meteor_n."""
    try:
        return bool(host.host().running_night().get("running"))
    except (OSError, AttributeError):
        return False


def upgrade_measures(run_dir):
    if not FOLLOW[0]:
        return
    with UPGRADE["lock"]:
        if run_dir in UPGRADE["seen"]:
            return
        UPGRADE["seen"].add(run_dir)
        UPGRADE["queue"].append(run_dir)
        if UPGRADE["thread"] is None or not UPGRADE["thread"].is_alive():
            UPGRADE["thread"] = threading.Thread(target=_upgrade_loop, daemon=True)
            UPGRADE["thread"].start()


def _upgrade_loop():
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 19)
    except (AttributeError, OSError):
        pass
    while True:
        with UPGRADE["lock"]:
            if not UPGRADE["queue"]:
                UPGRADE["thread"] = None
                return
            run_dir = UPGRADE["queue"].pop(0)
        r = FrameLogReader(run_dir)
        if not r.log_dir or not os.path.isdir(r.log_dir):
            continue
        while not r.complete:
            if night_running():
                time.sleep(30)
                continue
            if not r.step(500):
                break   # nothing more to read and not complete: left as it is
            time.sleep(0.02)   # let the dashboard threads run (GIL)
        if r.complete:
            _save_trajectories(run_dir, r)
            UPGRADE["done"] += 1


def _thin(pts, n):
    """At most n points of a trajectory, evenly spread IN TIME (pts[i][0] = frame), first and last kept. The kept
    points of a long track are dense at its start (every frame) then sparse: an even spread by index would put most
    of them in its first seconds."""
    if len(pts) <= n:
        return pts
    f0, f1 = pts[0][0], pts[-1][0]
    frames = [p[0] for p in pts]
    out, last = [], -1
    for i in range(n):
        j = bisect.bisect_left(frames, f0 + (f1 - f0) * i / (n - 1))
        j = min(len(pts) - 1, max(j, last + 1)) if last + 1 < len(pts) else len(pts) - 1
        if j != last:
            out.append(pts[j])
            last = j
    if out[-1] is not pts[-1]:
        out[-1] = pts[-1]
    return out


EXACT_CACHE = {}   # run folder -> (key, tracks): a finished FMDT run does not change any more
EXACT_LOCK = threading.Lock()


def _exact_run(night, li, launch, lutc, nxt, d, run, clip_of):
    """Tracks of a finished FMDT run (tracks.txt), placed on the timeline. Computed once, then cached: before, the
    ~20 000 tracks of a long night were converted point by point every 5 s (about 3 min per pass)."""
    tp = os.path.join(d, "tracks.txt")
    try:
        size = os.path.getsize(tp)
    except OSError:
        return None
    if not size:
        return None
    rd = run_trajectories(d)  # trajectories from the per-frame logs once ALL are known (else: begin -> end only)
    night.fidx.update()
    fa = night.fidx.data.get((li, run))
    key = (size, lutc, nxt, len(fa) if fa is not None else -1, rd.next if rd else -1, id(rd))
    with EXACT_LOCK:
        c = EXACT_CACHE.get(d)
        if c and c[0] == key:
            return c[1]   # same run state (new segments do not move the frames of a finished run)
    tracks = parse_tracks(tp)
    if not tracks:
        return None
    out = []
    for t in tracks:
        fb = night.fidx.fi(li, run, t["fbeg"])
        fe = night.fidx.fi(li, run, t["fend"])
        gb = night.g_from_fi(lutc, nxt, fb) if fb is not None else None
        ge = night.g_from_fi(lutc, nxt, fe) if fe is not None else gb
        if gb is None:
            continue
        t.update(gbeg=gb, gend=ge if ge is not None else gb, launch=launch, run=run, approx=False)
        lt = rd.tracks.get(t["tid"]) if rd else None
        if lt:   # meteors, and stars followed for a long time: their real trajectory
            src = track_points(lt)
            if t["type"] != "meteor":
                src = _thin(src, PTS_SENT)   # only PTS_SENT points are sent: do not convert thousands
            pts = []
            for f, x, y in src:
                fi = night.fidx.fi(li, run, f)
                g = night.g_from_fi(lutc, nxt, fi) if fi is not None else None
                if g is not None:
                    pts.append([g, round(x, 1), round(y, 1)])
            if t["type"] != "meteor":
                pts = _thin(pts, PTS_SENT)
            t["pts"] = pts
            t.update({m: lt[m] for m in MEASURES if lt.get(m) is not None})
        if t["type"] == "meteor":
            c = clip_of.get((launch, run, t["tid"]))
            if c:
                t["clip"] = c
        out.append(t)
    with EXACT_LOCK:
        if len(EXACT_CACHE) > 40:
            EXACT_CACHE.clear()
        EXACT_CACHE[d] = (key, out)
    return out


PROGRESS = {}   # night folder -> (fraction done 0..1, what is being read, time): opening a night for the first time


def _progress(night, frac, what):
    PROGRESS[night.folder] = (round(min(1.0, frac), 3), what, time.time())


def progress(folder):
    """What the opening of this night is doing right now (None: nothing going on)."""
    p = PROGRESS.get(folder)
    return {"frac": p[0], "what": p[1]} if p and time.time() - p[2] < 30 else None


def _place(night, li, lutc, nxt, launch, run, t):
    """One track read from the per-frame logs of a run still going on, placed on the timeline of the night: (track,
    whole), or (None, False) when its first frame is not stored. whole: its end and every one of its points were found
    (the last frames of a track may not be in the index of FMDT or in the segments yet: it is placed again later)."""
    fb, fe = night.fidx.fi(li, run, t["f0"]), night.fidx.fi(li, run, t["f1"])
    gb = night.g_from_fi(lutc, nxt, fb) if fb is not None else None
    ge = night.g_from_fi(lutc, nxt, fe) if fe is not None else gb
    if gb is None:
        return None, False
    end_found = fe is not None and ge is not None
    src = t["pts"] if t["type"] == "meteor" else _thin(t["pts"], PTS_SENT * 2)
    pts = []
    for f, x, y in src:
        fi = night.fidx.fi(li, run, f)
        g = night.g_from_fi(lutc, nxt, fi) if fi is not None else None
        if g is not None:
            pts.append([g, round(x, 1), round(y, 1)])
    whole = end_found and len(pts) == len(src) and not (pts and pts[-1][0] > ge)
    if ge is None or (pts and pts[-1][0] > ge):   # last frames not yet in the FMDT index: last point
        ge = pts[-1][0] if pts else gb
    tr = {"tid": t["tid"], "type": t["type"], "gbeg": gb, "gend": ge,
          "launch": launch, "run": run, "approx": False, "source": "frame logs", "pts": pts,
          "fbeg": t["f0"], "fend": t["f1"]}
    tr.update({m: t[m] for m in MEASURES if t.get(m) is not None})
    if t.get("ongoing"):
        tr["ongoing"] = True
    if pts:
        tr.update(xbeg=pts[0][1], ybeg=pts[0][2], xend=pts[-1][1], yend=pts[-1][2])
    if tr["type"] != "meteor" and len(pts) > PTS_SENT:   # as the end of _detections does: done once for a kept track
        tr["pts"] = _thin(pts, PTS_SENT)
    return tr, whole


def detections(night, ext_margin=15):
    try:
        return _detections(night, ext_margin)
    finally:
        PROGRESS.pop(night.folder, None)


def _detections(night, ext_margin=15):
    """FMDT detections of a night, placed on its timeline.
    Exact for the FMDT runs that ended (tracks.txt + fmdt_index.csv); approximate (from the clip file time) for the
    meteors of a run still going on."""
    night.refresh()
    # the times of every frame (one CSV per segment): most of the time of a first opening, so read here, one segment
    # after the other, to tell how far it is (they were read anyway, when the tracks are placed on the timeline)
    todo = [s for s in night.segs if s.fis is None]
    for i, s in enumerate(todo):
        if i % 4 == 0:
            _progress(night, 0.85 * i / len(todo), "frame times: segment %d / %d" % (i + 1, len(todo)))
        night._load_csv(s)
    launches = night.launches()
    nruns = max(1, len(night.paths.run_dirs()))
    kruns = 0
    out = []
    clip_of = {}   # (launch, run, tid) -> clip file name: one glob instead of one per meteor
    for p in night.paths.clip_files():
        m = CLIP_RE.search(os.path.basename(p))
        if m:
            clip_of.setdefault((m.group(1), int(m.group(2)), int(m.group(4))), os.path.basename(p))
    for li, (launch, lutc) in enumerate(launches):
        nxt = launches[li + 1][1] if li + 1 < len(launches) else None
        runs = sorted(night.paths.run_dirs(launch),
                      key=lambda d: int(d.rsplit("_", 1)[1]))
        exact_runs = set()
        for d in runs:
            run = int(d.rsplit("_", 1)[1])
            if todo:   # first opening only: not during the 5 s refresh of a running night
                _progress(night, 0.85 + 0.15 * kruns / nruns, "FMDT tracks: run %d / %d" % (kruns + 1, nruns))
            kruns += 1
            ex = _exact_run(night, li, launch, lutc, nxt, d, run, clip_of)
            if ex is None:
                continue
            exact_runs.add(run)
            out.extend(dict(t) for t in ex)   # copies: the cached list is never modified
        # runs still going on: finished tracks from the per-frame logs (exact), else from the clips (approximate)
        clips = {}
        for p in night.paths.clip_files(launch + "_run*_meteor_*.mp4"):
            m = CLIP_RE.search(os.path.basename(p))
            if m:
                clips.setdefault(int(m.group(2)), {})[int(m.group(4))] = (p, int(m.group(3)))
        from_logs = set()
        for d in runs:
            run = int(d.rsplit("_", 1)[1])
            if run in exact_runs:
                continue
            rd = frame_log_reader(d)
            done, _ = rd.finished(set(clips.get(run, {})), no_clips=not layout.run_writes_clips(d))
            # A track that has ended is placed on the timeline once: the page asks this list again every 5 s during a
            # night, and placing every point of every track each time took longer and longer (and kept the images of
            # the live view waiting). Kept with the night, as long as the track read from the logs stays the same.
            placed = night.__dict__.setdefault("_placed", {})
            for t in done:
                key, same = (launch, run, t["tid"]), (t["f0"], t["f1"], t["type"], len(t["pts"]))
                kept = placed.get(key)
                if kept and kept[0] == same:
                    tr = dict(kept[1])
                else:
                    tr, whole = _place(night, li, lutc, nxt, launch, run, t)
                    if tr is None:
                        continue
                    if whole and not t.get("ongoing"):
                        placed[key] = (same, dict(tr))
                c = clips.get(run, {}).get(t["tid"])
                if c:
                    tr.update(clip=os.path.basename(c[0]), mid=c[1])
                    from_logs.add((run, t["tid"]))
                out.append(tr)
        for p in night.paths.clip_files(launch + "_run*_meteor_*.mp4"):
            m = CLIP_RE.search(os.path.basename(p))
            if not m or int(m.group(2)) in exact_runs or (int(m.group(2)), int(m.group(4))) in from_logs:
                continue
            try:
                mt = os.path.getmtime(p)
            except OSError:
                continue
            ge = night.g_from_utc(mt - CLIP_LAG_S)
            if ge is None:
                continue
            out.append({"tid": int(m.group(4)), "mid": int(m.group(3)), "type": "meteor", "gbeg": max(0, ge - 10),
                        "gend": ge, "launch": launch, "run": int(m.group(2)), "approx": True,
                        "clip": os.path.basename(p)})
    for t in out:
        if t["type"] == "meteor" and "clip" not in t:
            c = clip_of.get((t["launch"], t["run"], t["tid"]))
            if c:
                t["clip"] = c
    for t in out:   # stars and noise: a light trajectory is enough to draw them (the page reloads this list every 5 s)
        if t["type"] != "meteor" and len(t.get("pts") or []) > PTS_SENT:
            t["pts"] = _thin(t["pts"], PTS_SENT)
    return sorted(out, key=lambda t: t["gbeg"])


def night_summary(folder):
    """Short description of a night folder for the source list."""
    paths = layout.Paths(folder)
    segs = segz.list_segments(paths.recording)
    if not segs:
        return None
    size, raw, zraw, zdisk, nz = 0, 0, 0, 0, 0   # on disk (every file); of the frames once decoded; compressed ones only
    for p in segz.list_segments(paths.recording, both=True):
        try:
            size += os.path.getsize(p)
        except OSError:
            pass
    for p in segs:
        try:
            if segz.is_compressed(p):
                nz += 1
                zraw += segz.raw_size(p)
                zdisk += os.path.getsize(p)
            else:
                raw += os.path.getsize(p)
        except OSError:
            pass
    m0, m1 = SEG_RE.search(segs[0]), SEG_RE.search(segs[-1])
    out = {"folder": folder, "segments": len(segs), "gb": round(size / 1e9, 1),
           "start": ts(*m0.groups()) if m0 else None, "end": (ts(*m1.groups()) + 60) if m1 else None,
           "clips": len(paths.clip_files()), "clips_dir": paths.clips, "compressed": nz, "layout": paths.layout}
    if nz and zdisk:   # what the compressed segments would take raw, for the ratio shown next to the size on disk
        out.update(ratio=round(zraw / zdisk, 2))
    sess = paths.sessions()
    j = read_json(sess[0]) if sess else None
    out["simulated"] = any(bool((read_json(s) or {}).get("simulated")) for s in sess[-3:])   # a simulated camera (demo)
    out["camera"] = (j or {}).get("camera_model") or None
    try:   # image size, raw format, number of frames and recorded duration (frames / fps)
        fb = int(j["frame_bytes"])
        fps = float(str(j.get("resulting_frame_rate") or 25).split()[0]) or 25.0
        frames = (raw + zraw) // fb
        out.update(w=int(j["width"]), h=int(j["height"]), fmt=j.get("pixel_format", "Mono8"), frames=frames,
                   hours=round(frames / fps / 3600, 3))
    except (TypeError, KeyError, ValueError, ZeroDivisionError):
        pass
    return out
