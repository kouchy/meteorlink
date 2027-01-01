"""Replay of recorded nights for the meteor dashboard: index the raw segments of a night folder, read any frame,
and place FMDT detections on the night timeline.

The folder of a camera (<night>/<camera> in layout 3, the night itself in layout 2: docs/users/night-layout.md;
layout.Paths says where each file is) holds:
  recording/seg_<UTC>.bin / .csv      raw frames (frame_bytes each) + one CSV row per frame, with the columns
                            Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp; only Local_UT (column 0)
                            and Frame_Index (column 3) are read, a row without its fifth column is not complete yet
  recording/seg_<UTC>.binz  the same frames compressed without loss (tools/segz.py, docs/segment-format.md), read the same way
  recording/seg_<UTC>.mkv   their high bits in a video, once the raw file was encoded and removed (vidseg.py,
                            docs/video-format.md): frame k of it is row k of the same .csv, and is given as Mono8,
                            Mono10 or Mono12
  acquisition/session_<UTC>.json  width, height, pixel format, frame_bytes (one per acquisition start)
  fmdt/live/<launch>_run_<N>/  tracks.txt (written when the FMDT run ends), fmdt_params.txt
  fmdt/live/fmdt_index.csv  FMDT_Session,FMDT_Frame,Frame_Index,... (a header line per acquisition process)
  fmdt/meteor_clips/<launch>_run<N>_meteor_<mid>_track_<tid>.mp4   clips, written during the night

Global frame number g: the frames of all segments, end to end. The segments a launch of the night runner is proven
to have written (its record acquisition/launch_<n>.json, launches.py) come launch after launch, each in the order
of its Frame_Index, whatever the clock said when they were named; the others in the order of their names, as every
night recorded before the records. A segment whose images were removed and that the register of the night names
(events/removed.jsonl, removed.py) keeps its place and its numbers: its frames are "not kept" (NotKept).

The numbers are given for one state of the folder. They stand as long as segments only come after the ones that
are there: Index.gen() names the numbers a reader saw, Index.holds() says whether they still stand (a segment that
came before others, went away without the register, or lost frames: they do not). Standard library only.
"""

import array
import bisect
import collections
import datetime as dt
import hashlib
import itertools
import json
import operator
import os
import re
import threading
import time

from meteorlink.recording import encoded
from meteorlink.recording import events
from meteorlink.recording import fmdtlog
from meteorlink.recording import host
from meteorlink.recording import launches as records
from meteorlink.recording import layout
from meteorlink.recording import logz
from meteorlink.recording import removed
from meteorlink.recording import segz
from meteorlink.recording import vidseg

SEG_RE = re.compile(r"seg_(\d{8})_(\d{6})\.(\d+)\.(?:binz?|mkv)$")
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


class NotKept(ValueError):
    """A frame that was recorded and whose image is not in the folder any more: its segment is in the register of
    the segments removed (events/removed.jsonl). Its number, its time and its Frame_Index are still known."""


class Segment:
    """One segment of a night. gone: its images were removed (the register of the night says how many it held), its
    .csv is read as before. launch: the number of the launch that is proven to have written it, else None."""
    __slots__ = ("path", "stem", "utc0", "size", "fb", "n", "w", "h", "fmt", "fps", "first_fi", "fis", "uts", "csv_size", "csv_t",
                 "csv_pos", "gone", "launch", "video", "codec", "cam")

    def __init__(self, path, utc0):
        self.path, self.utc0, self.stem = path, utc0, segz.stem(path)
        self.size, self.fb, self.n, self.first_fi = -1, 0, 0, None
        self.fis, self.uts, self.csv_size, self.csv_t, self.csv_pos = None, None, -1, 0.0, 0
        self.gone, self.launch, self.video, self.codec, self.cam = False, None, False, None, None


HOLE_S = 1.0   # Night.holes(): the time missing between two frames that follow each other, from which it is a hole


GEN_RE = re.compile(r"(\d{1,7})\.([0-9a-f]{1,16})\.(\d{1,12})")
_EPOCH = itertools.count(1)   # Index.epoch: a number no other state of any night of this process has


class Index:
    """The segments of a night and the number of the first frame of each: one state of the folder, published whole
    (Night.idx) and never changed afterwards, so that who takes it once reads segments, numbers and total that go
    together. (The segments themselves are shared: the one being written grows in place.)

    epoch: the same from one Index of a night to the next as long as no frame changed its number (segments came
    after the others, the last one grew); what is kept with numbers in it (tracks placed on the timeline) is kept
    for an epoch. It is a number of this process. gen() is its like for another process or another start of this
    one: text that names the numbers of this state, and holds(text) says whether they still stand here."""
    __slots__ = ("segs", "starts", "total", "epoch", "last_n", "_chain", "_stems", "_times")

    def __init__(self, segs, starts, total, epoch):
        self.segs, self.starts, self.total, self.epoch = segs, starts, total, epoch
        self.last_n = segs[-1].n if segs else 0   # (the frames of its last segment when it was published)
        self._chain, self._stems, self._times = None, None, None

    def grown(self, total):
        """This state with more frames in its last segment: the same segments, the same numbers."""
        idx = Index(self.segs, self.starts, total, self.epoch)
        idx._chain, idx._stems, idx._times = self._chain, self._stems, self._times
        return idx

    def by_time(self):
        """[(start time, place in segs)] of the segments, by time, made once."""
        t = self._times
        if t is None:
            t = self._times = sorted((s.utc0, i) for i, s in enumerate(self.segs))
        return t

    def by_stem(self):
        """{stem: the places in segs of the segments of that name}, made once. The page asks for the labels of a night
        at every refresh: looking for the segment of each label through the whole list took 0.2 s for a night of 335
        segments and 269 labels on a small machine, during which no image left."""
        by = self._stems
        if by is None:
            by = {}
            for i, s in enumerate(self.segs):
                by.setdefault(_stem(s), []).append(i)
            self._stems = by
        return by

    def chain(self):
        """One short digest per segment: of the names and first frame numbers of all the segments up to it."""
        c = self._chain
        if c is None:
            h, c = hashlib.blake2b(digest_size=6), []
            for s, g in zip(self.segs, self.starts):
                h.update(("%s %d\n" % (_stem(s), g)).encode(errors="replace"))
                c.append(h.hexdigest())
            self._chain = c
        return c

    def gen(self):
        """What names the numbers of the frames of this state: how many segments, the digest of their names and
        first numbers, how many frames. Given to who reads numbers (the page), asked back with what it writes."""
        c = self.chain()
        return "%d.%s.%d" % (len(c), c[-1] if c else "0", self.total)

    def holds(self, gen):
        """Whether every frame numbered in the state `gen` names has the same number here: its segments are the
        first ones of this state, at the same numbers, and none of its frames is missing. Segments that came after
        them, and frames added to the last one, change nothing."""
        m = GEN_RE.fullmatch(gen) if isinstance(gen, str) else None
        if not m:
            return False
        k, total, c = int(m.group(1)), int(m.group(3)), self.chain()
        if k > len(c) or m.group(2) != (c[k - 1] if k else "0"):
            return False
        return total <= (self.starts[k] if k < len(c) else self.total)   # (where its last segment ends now)


def _stem(s):
    return getattr(s, "stem", None) or segz.stem(s.path)


def session_info(j):
    """{w, h, fmt, fb, fps} of a session_*.json as read (a dict), None when it is not the file of an acquisition: the
    one rule of what a session file is (the reader of the night, the runner of the catalog)."""
    try:
        return {"w": int(j["width"]), "h": int(j["height"]), "fmt": j.get("pixel_format", "Mono8"),
                "fb": int(j["frame_bytes"]), "fps": float(str(j.get("resulting_frame_rate") or 25).split()[0])}
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, OverflowError):
        return None


WHOLE_S = 30.0   # Night.refresh: a night is looked at whole at least this often when it is asked
RACY_S = 3.0     # ... and the date of a folder says that nothing was added to it since only when it is older than this
WATCH_MAX = 8    # ... and the most segments, besides the last two, a short look asks the size of


class Night:
    """Index of one night folder; refreshed cheaply (only the last segment grows).

    idx: its segments and their numbers as they are now (Index), replaced whole at each change. segs, starts, total
    read it: who needs two of them for one answer takes idx once (look()), or the two may be of two states."""

    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()
        self.idx, self.t = Index([], [], 0, next(_EPOCH)), 0.0
        self.whole_t, self.known = 0.0, None   # the last whole look, and the dates of the folders it can be told by
        self.watch = ()                        # (path, size) of the segments a short look asks the size of, besides the last two
        self.sessions = []  # (utc, info)
        self.session_files = None   # the session files at the last refresh: {path: its content when it was read}
        self.paths = layout.Paths(folder)
        self.fidx = FmdtIndex(self.paths.fmdt_index)
        self.recs = None            # the records of the launches of the folder (launches.Launches), read at each whole look
        self.removed = ({}, None)   # the register of the segments removed: what it says, and what it was when it was read

    segs = property(lambda self: self.idx.segs)
    starts = property(lambda self: self.idx.starts)
    total = property(lambda self: self.idx.total)

    def look(self, max_age=1.0):
        """The segments of the night and their numbers as they are now, as one object (refresh(), then idx)."""
        self.refresh(max_age=max_age)
        return self.idx

    def _publish(self, segs, starts, total):
        """The state of the night after a look (the lock is held). The epoch stays when no frame changed its number:
        every segment of before is where it was, at the same number, and no frame is missing."""
        old = self.idx
        n = len(old.segs)
        keep = total >= old.total and len(segs) >= n and starts[:n] == old.starts \
            and all(_stem(a) == _stem(b) for a, b in zip(old.segs, segs)) and (not n or segs[n - 1].n >= old.last_n)
        if keep and len(segs) == n and all(map(operator.is_, segs, old.segs)):   # the same segments: the same lists
            if total != old.total:
                self.idx = old.grown(total)
            return
        self.idx = Index(segs, starts, total, old.epoch if keep else next(_EPOCH))

    def _paths(self):
        """The folders of the night, looked at again: a night that starts gets its folders of layout 2 then."""
        if not self.paths.layout == layout.LAYOUT:
            self.paths = layout.Paths(self.folder)
            if self.fidx.path != self.paths.fmdt_index:
                self.fidx = FmdtIndex(self.paths.fmdt_index)
        return self.paths

    def _sessions(self, names=None):
        """[(utc, session_info)] of the session files of the night, in time order. names: what its acquisition folder
        holds, when it was just listed."""
        out, files = [], {}
        for p in self._paths().sessions(names):
            m = SESSION_RE.search(p)
            if not m:
                files[p] = None
                continue
            files[p] = read_json(p)
            info = session_info(files[p])
            if info:
                out.append((ts(*m.groups()), info))
        self.session_files = files
        return sorted(out, key=lambda x: x[0])

    def _dirs(self):
        """When something was last added to, removed from or renamed in the two folders a whole look lists (their
        dates, in ns); None when one cannot be read."""
        try:
            return tuple(os.stat(d).st_mtime_ns for d in (self.paths.recording, self.paths.acquisition))
        except OSError:
            return None

    @staticmethod
    def _frames(s, size):
        if vidseg.is_video(s.path):
            return vidseg.frame_count(s.path)
        return segz.frame_count(s.path) if segz.is_compressed(s.path) else (size // s.fb if s.fb else 0)

    def _session_of(self, s):
        """The image of a segment: what the acquisition start that wrote it says (the last one before its name)."""
        info = self.sessions[0][1]
        for t0, inf in self.sessions:
            if t0 <= s.utc0 + 5:
                info = inf
        s.fb, s.w, s.h, s.fmt, s.fps = info["fb"], info["w"], info["h"], info["fmt"], info["fps"]
        s.cam = s.fmt   # (the pixel format of the camera, whatever the segment is kept in)
        s.video = vidseg.is_video(s.path)
        if s.video:   # the high bits of what the camera gave: read as Mono8, Mono10 or Mono12, whatever the session says
            s.codec, bits, _ = self._kind(s.path)
            s.fb, s.fmt = vidseg.frame_size(s.w, s.h, bits), "Mono%d" % bits

    def _kind(self, path):
        """(codec, bits, quality) of the video of a segment: what the register of the encoder says (one file for the night), else the
        video itself."""
        try:
            st = os.stat(os.path.join(self.paths.recording, encoded.FILE))
            sig = (st.st_mtime_ns, st.st_size)
            if self.__dict__.get("kinds", (None,))[0] != sig:
                self.kinds = (sig, {k: (v["video"].get("codec"), v["video"].get("bits"), v["video"].get("quality")) for k, v in encoded.read(self.paths.recording).items()})
            codec, bits, quality = self.kinds[1].get(os.path.splitext(os.path.basename(path))[0]) or (None, None, None)
            if codec in vidseg.CODECS and bits in (8,) + vidseg.WORDS:
                return codec, bits, quality
        except OSError:
            pass
        try:
            return vidseg.kind(path) + (None,)
        except (OSError, vidseg.VideoError):   # (said when a frame is asked)
            return "", 8, None

    def _removed(self):
        """What the register of the segments removed says now ({stem: its line}, removed.py), read again when the
        file changed. A register that cannot be read: what it said the last time (nothing, when it was never read)."""
        path = self.paths.removed
        try:
            st = os.stat(path)
            sig = (st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            self.removed = ({}, None)
            return {}
        except OSError:
            return self.removed[0]
        if sig != self.removed[1]:
            try:
                self.removed = (removed.read(path), sig)
            except OSError:
                pass
        return self.removed[0]

    def _owners(self, names):
        """{stem: (the number of its launch, its first Frame_Index)} of the segments a launch is proven to have
        written (launches.py); {} for a night without records, and when they cannot be read. names: what the
        acquisition folder holds (None: it could not be listed)."""
        acq = self.paths.acquisition
        try:
            if self.recs is None or self.recs.acq != acq:
                self.recs = records.Launches(acq)
            return self.recs.refresh([] if names is None else names).by_name
        except (OSError, ValueError):
            return {}

    def _ordered(self, segs, gone, names):
        """The segments in the order of their frames: those of a launch that is proven to have written them, launch
        after launch and in the order of their Frame_Index (a clock put back between two starts, or during one, gives
        an older name to a newer segment); the others by name, each before the first of the former whose name comes
        after its own. A night without records: by name. gone: what the register says of the segments removed (the
        launch and the first Frame_Index it wrote stand for a record that is not proven any more)."""
        own, a, b = self._owners(names), [], []
        for s in segs:
            o = own.get(s.stem)
            if o is None and s.gone:
                r = gone.get(s.stem) or {}
                if r.get("launch") is not None and r.get("first") is not None:
                    o = (r["launch"], r["first"])
            s.launch = o[0] if o else None
            if o:
                a.append((o, s.stem, s))
            else:
                b.append(s)
        b.sort(key=operator.attrgetter("stem"))
        if not a:
            return b
        a.sort(key=operator.itemgetter(0, 1))
        out, j = [], 0
        for _, stem, s in a:
            while j < len(b) and b[j].stem < stem:
                out.append(b[j])
                j += 1
            out.append(s)
        return out + b[j:]

    def _look_tail(self):
        """The last two segments looked at again: the one being written, and the one before, which may have got its
        last frames since. False when one is gone or got shorter, or when a segment that is watched changed: a whole
        look sorts that out. (A segment whose images were removed has no file to look at: it is as it was.)"""
        for path, size in self.watch:
            try:
                if os.path.getsize(path) != size:
                    return False
            except OSError:
                return False
        idx, moved = self.idx, False
        segs = idx.segs
        for s in segs[-2:]:
            if s.gone:
                continue
            try:
                size = os.path.getsize(s.path)
            except OSError:
                return False
            if size != s.size:
                n = self._frames(s, size)
                if n < s.n:
                    return False
                moved = moved or n != s.n
                s.size, s.n = size, n
        if moved:   # (new lists: who reads the ones of before meanwhile sees them whole)
            starts = idx.starts
            if len(segs) > 1 and starts[-1] != starts[-2] + segs[-2].n:   # the one before the last grew: the last one moves
                starts = list(starts)
                starts[-1] = starts[-2] + segs[-2].n
            self._publish(segs, starts, starts[-1] + segs[-1].n)
        return True

    def refresh(self, max_age=1.0):
        """The index of the night, looked at again when it is older than max_age seconds. A whole look lists the two
        folders, reads every session file and asks the size of every segment: 30 ms for a night of 350 segments on a
        Raspberry Pi 5, where the live view asked it one to four times a second. So while the dates of the two folders say
        that nothing was added to, removed from nor renamed in them since the last whole look, only the last two
        segments are looked at (four stats). The dates are trusted only once RACY_S old (a file made in the same tick
        of the clock of the disk as the one before leaves the date as it is). What grows changes no date either:
        the segments that had no frame yet (the first frame of a new one), and those before the last two whose size
        changed at the whole look (a night being copied, a segment written under an older name after the clock
        stepped back) are watched, their size is asked too, and a change of one makes the look whole; more than
        WATCH_MAX of them, and every look is whole. A whole look is made anyway every WHOLE_S seconds (a segment that
        starts to grow again, a session file written again in place), and always with max_age=0: who asks for the
        night as it is now gets all of it.

        A whole look also reads the records of the launches (the order of the segments) and the register of the
        segments removed (those that keep their numbers without their images): a record is a file added to the
        acquisition folder, and a segment is announced, and removed, by a change of the recording folder."""
        with self.lock:
            now = time.time()
            if 0 <= now - self.t < max_age and self.idx.segs:   # (a clock that stepped back: looked at again)
                return
            if max_age > 0 and self.idx.segs and self.known is not None and 0 <= now - self.whole_t < WHOLE_S \
                    and self._dirs() == self.known and self._look_tail():
                self.t = now
                return
            self._paths()
            dirs = self._dirs()   # (before the folders are listed: what comes after changes them)
            self.whole_t, self.known = now, None
            try:   # listed once: the session files, and the records of the launches
                names = os.listdir(self.paths.acquisition)
            except OSError:
                names = None
            self.sessions = self._sessions([] if names is None else names)
            if not self.sessions:
                self._publish([], [], 0)
                self.t = time.time()
                return
            known = {s.path: s for s in self.idx.segs if not s.gone}
            was_gone = {s.stem: s for s in self.idx.segs if s.gone}
            segs, gone, watch = [], False, []   # watch: the segments whose size changed (one without a frame is new at each look)
            here = set()   # the names that have a file, whatever it holds
            for p in vidseg.list_segments(self.paths.recording):   # .bin, .binz or .mkv: the rawest one that exists
                m = SEG_RE.search(p)
                if not m:
                    continue
                s = known.get(p) or Segment(p, ts(*m.groups()))
                try:
                    size = os.path.getsize(p)
                except OSError:   # gone since the folder was listed
                    # (the raw file of a segment compressed or encoded, removed just now: its .binz or its .mkv is
                    # the segment)
                    for q in (os.path.splitext(p)[0] + e for e in (segz.EXT, vidseg.EXT)):
                        try:
                            size = os.path.getsize(q) if q != p else None
                        except OSError:
                            size = None
                        if size is not None:
                            p = q
                            s = known.get(p) or Segment(p, ts(*m.groups()))
                            break
                    else:   # what the register says of it counts
                        gone = True
                        continue
                here.add(s.stem)
                # (a video holds as many frames as its .csv has rows: a .csv that came whole after it counts too)
                if size != s.size or (vidseg.is_video(p) and vidseg.frame_count(p) != s.n):
                    watch.append(s)
                    self._session_of(s)   # the acquisition start that wrote this segment
                    s.size = size
                    s.n = self._frames(s, size)
                if s.n:
                    segs.append(s)
            said = self._removed()
            for stem, r in said.items():   # removed, and numbered as before; a file that is here is read, whatever the register says
                if stem in here:
                    continue
                s = was_gone.get(stem)
                if s is None or s.n != r["frames"]:
                    m = SEG_RE.search(r["segment"])
                    try:
                        s = Segment(os.path.join(self.paths.recording, r["segment"]), ts(*m.groups()))
                    except (AttributeError, ValueError):   # a name that is not the one of a segment, a date that is none
                        continue
                    s.gone, s.n = True, r["frames"]
                    self._session_of(s)
                segs.append(s)
            segs = self._ordered(segs, said, names)
            starts, g = [], 0
            for s in segs:
                starts.append(g)
                g += s.n
            self._publish(segs, starts, g)
            self.t = time.time()
            watch = [(s.path, s.size) for s in watch if not s.n or s not in segs[-2:]]   # (the last two are looked at anyway)
            if dirs is not None and not gone and len(watch) <= WATCH_MAX and now - max(dirs) / 1e9 > RACY_S:
                self.known, self.watch = dirs, tuple(watch)

    def refresh_tail(self, full_age=0.1):
        """The newest frames of a night being written, at the price of one stat: only its last segment is looked at
        again, which is where the frames come. When it did not grow (a new segment may have started, or nothing is
        written), the night is looked at again with refresh(), at most every full_age seconds: whole when something
        was added to its folders, else its last two segments. For the live image, asked up to the frame rate of the
        camera."""
        with self.lock:
            idx = self.idx
            s = idx.segs[-1] if idx.segs else None
            if s is not None and not s.gone:
                try:
                    size = os.path.getsize(s.path)
                    n = s.n if size == s.size else self._frames(s, size)
                except OSError:
                    n = -1
                if n > s.n:   # (the same Segment as in the lists: its start does not move, the total grows)
                    total = idx.total + n - s.n
                    s.size, s.n = size, n
                    self.idx = idx.grown(total)
                    return
        self.refresh(max_age=full_age)

    def locate(self, g, idx=None):
        """(place in idx.segs, segment, frame in the segment) of frame g. idx: the state the caller works on (look());
        default: the night as it is now."""
        idx = idx or self.look()
        if not idx.total:
            raise ValueError("no raw frame in %s" % self.folder)
        g = max(0, min(idx.total - 1, int(g)))
        i = bisect.bisect_right(idx.starts, g) - 1
        return i, idx.segs[i], g - idx.starts[i]

    def frame(self, g):
        """(bytes, meta) of frame g. NotKept: a frame whose image was removed."""
        return self._frame(g, segz.read_frame)

    def view(self, g):
        """As frame(), for display_image only: the bytes may be a segz.View, faster to make."""
        return self._frame(g, segz.view_frame)

    def _frame(self, g, read, again=True):
        try:
            return self._frame_now(g, read)
        except FileNotFoundError:   # (a raw file went just then: its video took its place, encoder.py)
            if not again:
                raise
            self.look(0)   # (a segment: its file is another one now)
            return self._frame(g, read, False)

    def _frame_now(self, g, read):
        idx = self.look()
        i, s, k = self.locate(g, idx)
        event = None
        if s.gone:
            hit = self._in_event(s, k)
            if hit is None:
                raise NotKept("frame %d was not kept: only the frames around the meteors of this night were (segment %s)"
                              % (idx.starts[i] + k, os.path.basename(s.path)))
            event, path, j, fb = hit
        else:
            path, j, fb = s.path, k, s.fb
        fmt = s.fmt
        if vidseg.is_video(path):   # (a segment, or the event that holds the frame of a segment that is gone)
            data, fmt = vidseg.read_frame(path, j, s.w, s.h), vidseg.pixel_format(path)
        elif segz.is_compressed(path):
            data = read(path, j)
        else:
            with open(path, "rb") as f:
                f.seek(j * fb)
                data = f.read(fb)
        utc = self.frame_utc(s, k)
        meta = {"g": idx.starts[i] + k, "w": s.w, "h": s.h, "fmt": fmt, "segment": os.path.basename(s.path),
                "frame": k, "frames": s.n, "utc": utc}
        if vidseg.is_video(path):
            codec, meta["bits"] = vidseg.kind(path)   # (so many bits of the camera's, kept in a video: the page says so)
            meta["encoded"] = vidseg.CODECS.get(codec, codec or "video")
        if event:
            meta["event"] = event   # (its image comes from this event: the segment itself was not kept)
        return data, meta

    def _ahead(self, g, count):
        """The blocks of frames from the one of frame g on, `count` at most: for each (path, frame in it, w, h) when
        it is in a video (vidseg.py), None when it is read as it is. They go on in the next segment; they stop at the
        end of the night, at a frame that was not kept, and after a video whose blocks are not known yet."""
        idx, out = self.look(), []
        while len(out) < count and 0 <= g < idx.total:
            i, s, k = self.locate(g, idx)
            path, j = s.path, k
            if s.gone:
                hit = self._in_event(s, k)
                if hit is None:
                    break
                _, path, j, _ = hit
            if not vidseg.is_video(path):
                out.append(None)
                g = idx.starts[i] + min(s.n, k - k % vidseg.BLOCK + vidseg.BLOCK)
                continue
            out.append((path, j, s.w, s.h))
            at = vidseg.span(path, j, s.w, s.h)
            if at is None:
                break
            g = min(idx.starts[i] + s.n, g + at[0] + at[1] - j)
        return out

    def read_ahead(self, g):
        """Frame g is being played: the three blocks of frames that follow its own are decoded meanwhile when they are
        in a video, in the next segment as well, and the one before is let go. They are asked again once the
        playback has only one left: two at a time cost less than one and one (vidseg.RUN). Nothing for the frames
        that are read as they are."""
        try:
            here, *after = self._ahead(g, 4) or [None]
            ready = [p is None or vidseg.held(*p) for p in after]
            if not all(ready[:2]):
                vidseg.read_ahead([p for p, ok in zip(after, ready) if not ok])
            at = here and vidseg.span(*here)
            back = self._ahead(g - (here[1] - at[0] if at else 0) - 1, 1)   # (the frame before this block)
            if back and back[0]:
                vidseg.played(*back[0])
        except (OSError, ValueError):   # (a help, never an error of the frame that was asked)
            pass

    def ready(self, g):
        """How far what a playback from frame g needs first is, 0 to 1, for a page that stands on it: its block and the
        two that follow, decoded meanwhile when they are in a video. 1.0 for frames that are read as they are."""
        try:
            places = [p for p in self._ahead(g, 3) if p]
            return vidseg.prepare(places) if places else 1.0
        except (OSError, ValueError):
            return 1.0

    # --- the frames of the segments that are gone, in the events of the night (events.py) ------------------------- #
    def _events(self):
        """{launch: [(first Frame_Index, last, name, bytes of a frame)] in the order of their frames} of the events of
        the folder, from their sheets; looked at again when events/ changed, once a second at most. A sheet is read
        once. Nothing here checks an event against its sheet: a reader shows what is there."""
        if getattr(self, "paths", None) is None:   # (a night that is not a folder of segments has no events)
            return {}
        with self.__dict__.setdefault("ev_lock", threading.Lock()):
            c = self.__dict__.get("ev_seen") or (-1e9, None, {}, {})   # when, what events/ was, the answer, the sheets read
            now = time.monotonic()
            if now - c[0] < 1.0:
                return c[2]
            folder = self.paths.events
            try:
                sig = os.stat(folder).st_mtime_ns
                if sig != c[1]:
                    sheets, out = {}, {}
                    for name in events.names(folder):
                        sh = c[3].get(name)
                        if sh is None:
                            try:
                                j = events.read(folder, name)
                                sh = (int(j["launch"]), int(j["first"]), int(j["last"]), int(j["frame_bytes"]))
                            except (events.EventError, KeyError, TypeError, ValueError):
                                sig = None   # (being written, or not read now: the folder is listed again at the next look)
                                continue
                        sheets[name] = sh
                        out.setdefault(sh[0], []).append((sh[1], sh[2], name, sh[3]))
                    for v in out.values():
                        v.sort()
                    c = (now, sig, out, sheets)
                    self.__dict__.pop("ev_rows", None)
                else:
                    c = (now,) + c[1:]
            except (OSError, events.EventError):
                c = (now, None, {}, {}) if not os.path.isdir(folder) else (now,) + c[1:]
            self.ev_seen = c
            return c[2]

    def _fi_range(self, s, reg):
        """(first, last) Frame_Index of a segment that is gone, or None: what its line of the register (reg) says
        (no .csv is read for it) when it says it."""
        r = reg.get(s.stem) or {}
        if s.launch is None or r.get("first") is None or r.get("last") is None:
            return None
        return r["first"], r["last"]

    def _in_event(self, s, k):
        """(name of the event, its file of frames, the place of the frame in it, the bytes of a frame) for frame k of
        a segment that is gone, None when no event of its launch holds that frame."""
        if s.launch is None:
            return None
        self._load_csv(s)
        if s.fis is None or not 0 <= k < len(s.fis):
            return None
        fi, evs = s.fis[k], self._events().get(s.launch) or []
        i = bisect.bisect_right(evs, (fi, 1 << 62)) - 1
        if i < 0 or evs[i][1] < fi:
            return None
        first, last, name, fb = evs[i]
        with self.__dict__.setdefault("ev_lock", threading.Lock()):
            rows = self.__dict__.setdefault("ev_rows", collections.OrderedDict())   # name -> its Frame_Index (a few events)
            fis = rows.get(name)
            if fis is None:
                try:
                    fis = array.array("q", (m[1] for m in events._rows(os.path.join(self.paths.events, name + ".csv"))[1]))
                except events.EventError:
                    return None
                rows[name] = fis
                while len(rows) > 16:
                    rows.popitem(last=False)
        j = bisect.bisect_left(fis, fi)
        path = events.images_path(self.paths.events, name)
        if j >= len(fis) or fis[j] != fi or path is None:
            return None
        return name, path, j, fb

    def kept(self, idx=None):
        """[[first, last]...] (numbers of frames) of the frames of the segments that are gone which an event holds, in
        order: what the timeline shows as kept inside what was not. From the register and the sheets of the events
        (an event holds every frame its segments held between its first and its last Frame_Index)."""
        idx = idx or self.look()
        evs = self._events()
        if not evs:
            return []
        reg = self._removed()
        # (the segments that are gone are part of the key: one that goes keeps the numbers, and so the epoch)
        key = (idx.epoch, idx.total, sum(1 for s in idx.segs if s.gone), id(evs), id(reg))
        c = self.__dict__.get("kept_seen")
        if c and c[0] == key and c[2] is evs and c[3] is reg:
            return c[1]
        out = []
        for i, s in enumerate(idx.segs):
            mine = evs.get(s.launch) if s.gone and s.launch is not None else None
            r = self._fi_range(s, reg) if mine else None
            if not r:
                continue
            a = max(0, bisect.bisect_right(mine, (r[0], 1 << 62)) - 1)
            exact = r[1] - r[0] + 1 == s.n   # (no frame missing inside: a Frame_Index is a place, no .csv is needed)
            for first, last, _, _ in mine[a:]:
                if first > r[1]:
                    break
                if last < r[0]:
                    continue
                if exact:
                    k0, k1 = max(first, r[0]) - r[0], min(last, r[1]) - r[0]
                else:
                    self._load_csv(s)
                    if s.fis is None:
                        continue
                    k0, k1 = bisect.bisect_left(s.fis, first), bisect.bisect_right(s.fis, last) - 1
                if k1 >= k0:
                    g0, g1 = idx.starts[i] + k0, idx.starts[i] + k1
                    if out and out[-1][1] + 1 >= g0:
                        out[-1][1] = max(out[-1][1], g1)
                    else:
                        out.append([g0, g1])
        self.kept_seen = (key, out, evs, reg)   # (the two are held: their identity is in the key)
        return out

    def absent(self, a, b, idx=None):
        """[first, last] of the first frames between a and b (numbers) whose images are in no file any more, None
        when every one can be read: a segment that is gone, but for what an event holds of it."""
        idx = idx or self.look()
        a, b = min(a, b), max(a, b)
        kept = None
        for i in range(max(0, bisect.bisect_right(idx.starts, a) - 1), len(idx.segs)):
            s, g0 = idx.segs[i], idx.starts[i]
            if g0 > b:
                break
            if not s.gone or not s.n:
                continue
            lo, hi = max(a, g0), min(b, g0 + s.n - 1)
            if kept is None:
                kept = self.kept(idx)
            j = bisect.bisect_left(kept, [lo + 1]) - 1   # the interval that starts at lo or before
            if j >= 0 and kept[j][1] >= lo:
                if kept[j][1] >= hi:
                    continue
                lo = kept[j][1] + 1
            nxt = kept[j + 1][0] if j + 1 < len(kept) else hi + 1
            return [lo, min(hi, nxt - 1)]
        return None

    # --- per-frame CSV (UTC, Frame_Index) ----------------------------------------------------------------------- #
    def video_frames(self, s, k, n=1):
        """True when one of the frames k .. k+n-1 of a segment is read in a video (vidseg.py): the segment itself,
        or the event that holds a frame of a segment that is gone. Such a frame is given on its high bits, not as the
        session file of the segment describes it."""
        if s.video:
            return True
        if not s.gone or s.launch is None or n < 1:
            return False
        self._load_csv(s)
        if s.fis is None or not 0 <= k < len(s.fis):
            return False
        lo, hi = s.fis[k], s.fis[min(k + n, len(s.fis)) - 1]
        for first, last, name, _ in self._events().get(s.launch) or []:   # (the events that hold one of these frames)
            if first <= hi and last >= lo and vidseg.is_video(events.images_path(self.paths.events, name) or ""):
                return True
        return False

    def has_video(self):
        """True when a frame of the night may be read in a video: a segment, or an event of its folder."""
        if any(s.video for s in self.idx.segs):
            return True
        # (an event is read only for a segment that is gone; a night that is not a folder of segments has none)
        if getattr(self, "paths", None) is None or not any(s.gone for s in self.idx.segs):
            return False
        try:
            return any(vidseg.is_video(events.images_path(self.paths.events, name) or "") for name in events.names(self.paths.events))
        except (events.EventError, OSError):
            return True   # (cannot be told: as if there were one)

    def _load_csv(self, s):
        if s.fis is not None and 0 <= time.time() - s.csv_t < 1.0:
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
            try:
                with open(p, "rb") as f:
                    f.seek(pos)
                    data = f.read()
            except FileNotFoundError:
                # gone since its size was asked (a preview keeps its newest segments only, their .csv removed with
                # them): as a file that is not there, what was read before is kept. (A file that is there and cannot
                # be read is an error, as before: its times are not to be made up in silence.)
                return
            # a driver of before 2027 flushed it by blocks, its last line often cut in the middle (a Frame_Index '7489'
            # read as '74'), and those nights are still read: only complete lines are used, the rest is read again
            # with what follows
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

    def _launch_index(self, launch_utc, next_launch_utc, idx):
        """[(first Frame_Index, place in idx.segs)] of the segments written by one launch (cached)."""
        key = (launch_utc, next_launch_utc, idx.epoch, len(idx.segs), idx.segs[-1].n if idx.segs else 0)
        c = getattr(self, "_li_cache", {})
        if key not in c:
            lst = []
            for i, s in enumerate(idx.segs):
                if s.utc0 >= launch_utc - 1 and (next_launch_utc is None or s.utc0 < next_launch_utc - 1):
                    f0 = self.first_fi(s)
                    if f0 is not None:
                        lst.append((f0, i))
            c = {k: v for k, v in c.items() if k[:2] != key[:2]}
            c[key] = lst
            self._li_cache = c
        return c[key]

    def g_from_fi(self, launch_utc, next_launch_utc, fi, idx=None):
        """Global frame of the acquisition frame index fi of the launch started at launch_utc (None if not stored).
        idx: the state the caller works on (every frame of one answer placed with the same numbers)."""
        idx = idx or self.look()
        lst = self._launch_index(launch_utc, next_launch_utc, idx)
        j = bisect.bisect_right(lst, (fi, 1 << 60)) - 1
        if j < 0:
            return None
        i = lst[j][1]
        s = idx.segs[i]
        self._load_csv(s)
        if s.fis:
            k = bisect.bisect_left(s.fis, fi)
            if k < len(s.fis) and s.fis[k] == fi:
                return idx.starts[i] + k
            return None
        k = fi - (s.first_fi or 0)
        return idx.starts[i] + k if 0 <= k < s.n else None

    def label_g(self, seg, k, utc, idx=None):
        """The frame of the timeline of a labelled frame: its segment and index. A label survives .bin -> .binz, and
        the removal of the images of its segment when the register of the night names it. A label whose frames are
        not here (night being copied or compressed, segments removed by hand) has no place, None: it must not land
        on the nearest frame, nor on the frame another segment has at that time (the name of a segment, or of a
        file of another kind of night, says which frames are meant; the time of a frame in a neighbour is made from
        the frame rate, a few frames off after two minutes). Only a label that names no segment is placed by its
        time, when a segment holds that time."""
        idx = idx or self.look()
        try:
            k = int(k)
        except (TypeError, ValueError, OverflowError):   # missing, written wrong, infinite
            k = -1
        seg = seg if isinstance(seg, str) else ""
        for i in idx.by_stem().get(segz.stem(seg), ()):
            if 0 <= k < idx.segs[i].n:
                return idx.starts[i] + k
        if seg:   # it names its segment, which is not here, or not that long
            return None
        if not isinstance(utc, (int, float)) or not utc or utc != utc or utc in (float("inf"), float("-inf")):
            return None
        for s in idx.segs:
            if s.utc0 - 0.5 <= utc <= s.utc0 + s.n / (s.fps or 25.0) + 0.5:
                return self.g_from_utc(utc, idx)
        return None

    def g_from_utc(self, utc, idx=None):
        """The frame of the timeline at that time: in the segment that starts last at or before it (the first one of
        the night for a time before every segment). By the times of the segments, whatever their order in the
        night: the segments of a launch that started with the clock put back come after segments named later."""
        idx = idx or self.look()
        if not idx.segs:
            return None
        times = idx.by_time()
        i = times[max(0, bisect.bisect_right(times, (utc, len(idx.segs))) - 1)][1]
        s = idx.segs[i]
        k = int((utc - s.utc0) * (s.fps or 25.0) + 1e-3)   # the exact time of a frame is that frame, not the one before (epoch floats)
        return idx.starts[i] + max(0, min(s.n - 1, k))

    def bands(self, idx=None):
        """Segments as [start, frames, utc0] for the timeline; a fourth item, 1, when the images of the segment were
        not kept."""
        idx = idx or self.look()
        return [[idx.starts[i], s.n, round(s.utc0, 3)] + ([1] if s.gone else []) for i, s in enumerate(idx.segs)]

    def holes(self, idx=None):
        """The moments of the night with no frame, from the real times of the frames (their .csv), for the timeline
        and the durations: [[g, seconds, new]...] in the order of the frames. g: the first frame after the hole.
        seconds: the time missing before it, beyond one period of the camera. new: 1 when another launch starts at
        g (then listed whatever the time missing, which a clock put back makes negative), else 0. Listed: HOLE_S
        and more (a recording stopped and started again, frames lost by the camera or by the machine), and every
        new launch. The segments whose images were not kept are no holes: their frames keep their times (bands())."""
        idx = idx or self.look()
        with self.__dict__.setdefault("holes_lock", threading.Lock()):   # (one request at a time: what is kept is shared)
            return self._holes_of(idx)

    def _holes_of(self, idx):
        last = idx.segs[-1] if idx.segs else None
        if last is not None:
            self._load_csv(last)   # (its last lines may come after its last frame: looked at, once a second at most)
        key = (idx.epoch, idx.total, len(last.uts) if last is not None and last.uts is not None else -1)
        kept = self.__dict__.get("_holes")
        if kept and kept[0] == key:
            return kept[1]
        inner = self.__dict__.setdefault("_inner", {})   # stem -> (frames looked at, holes inside the segment)
        out, prev = [], None
        for i, s in enumerate(idx.segs):
            if not s.n:
                continue
            step = 1.0 / (s.fps or 25.0)
            first = self.frame_utc(s, 0)   # (reads its .csv when it is not read yet)
            if prev is not None:
                if s.launch is not None and prev.launch is not None:
                    new = s.launch != prev.launch
                else:   # no record of the launches: Frame_Index starts again at each of them
                    new = bool(s.fis and prev.fis and s.fis[0] <= prev.fis[-1])
                gap = first - self.frame_utc(prev, prev.n - 1) - step
                # a time that is not read in a .csv is counted from the rate of the camera: over a whole segment it
                # is not sure to the second, and no hole is made of it
                real = bool(s.uts) and prev.uts is not None and len(prev.uts) >= prev.n
                if new or (gap >= HOLE_S and (real or gap >= 2 * HOLE_S + 0.01 * prev.n * step)):
                    out.append([idx.starts[i], round(gap, 3), 1 if new else 0])
            u = s.uts
            m = min(len(u), s.n) if u is not None else 0
            had = inner.get(s.stem)
            if not had or had[0] > m:
                had = (1, [])
            if had[0] < m:   # (the segment being written: only its new frames)
                lim = step + HOLE_S
                more = [[k, round(u[k] - u[k - 1] - step, 3), 0] for k in range(had[0], m) if u[k] - u[k - 1] >= lim]
                had = inner[s.stem] = (m, had[1] + more)
            out += [[idx.starts[i] + k, sec, z] for k, sec, z in had[1]]
            prev = s
        for stem in set(inner) - {s.stem for s in idx.segs}:
            del inner[stem]
        self._holes = (key, out)
        return out

    def launches(self, paths=None):
        """Launch ids of the night (from the FMDT run folders), sorted, with their UTC. paths: the folders of the night
        as the request already looked at them (layout.Paths.looked)."""
        out = {}
        for d in (paths or self._paths()).run_dirs():
            m = LAUNCH_RE.search(os.path.basename(d))
            if m:
                out[m.group(1) + "_" + m.group(2)] = ts(m.group(1), m.group(2))
        return sorted(out.items(), key=lambda x: x[1])

    def fi_range(self, launch_utc, next_launch_utc, idx=None):
        idx = idx or self.look()
        lst = self._launch_index(launch_utc, next_launch_utc, idx)
        if not lst:
            return None
        last_seg = idx.segs[lst[-1][1]]
        self._load_csv(last_seg)
        last = last_seg.fis[-1] if last_seg.fis else None
        return (lst[0][0], last) if last is not None else None


class FmdtIndex:
    """fmdt_index.csv, parsed incrementally: (block, session) -> Frame_Index of each FMDT frame. A block is what one
    start of the driver wrote (a header line each); t0: the time of its first row."""

    def __init__(self, path):
        self.path = path
        self.offset, self.block, self.partial = 0, -1, b""
        self.data = {}
        self.t0 = {}
        self.lock = threading.Lock()
        self.checked = 0.0

    def update(self, max_age=0.0):
        if max_age and 0 <= time.time() - self.checked < max_age:
            return  # checked recently: no stat per call
        with self.lock:
            self.checked = time.time()
            try:
                size = os.path.getsize(self.path)
            except OSError:
                return
            if size < self.offset:
                self.offset, self.block, self.partial, self.data, self.t0 = 0, -1, b"", {}, {}
            if size == self.offset:
                return
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                buf = self.partial + f.read()
                self.offset = f.tell()
            lines = buf.split(b"\n")
            self.partial = lines.pop()
            for line in lines:
                if b"FMDT_Session" in line:   # (not only at the start: after a power cut, a header follows half a row)
                    self.block += 1
                    continue
                parts = line.split(b",", 3)
                if len(parts) < 3:
                    continue
                try:
                    sess, fr, fi = int(parts[0]), int(parts[1]), int(parts[2])
                except ValueError:
                    continue
                b = max(0, self.block)
                a = self.data.setdefault((b, sess), array.array("q"))
                if fr == len(a):
                    a.append(fi)
                if b not in self.t0:   # once per block: Local_UT of its first row
                    try:
                        day, _, hms = parts[3].split(b",")[1].decode().partition("_")
                        self.t0[b] = ts(day, hms[:6], hms[7:] or "0")
                    except (IndexError, ValueError):
                        self.t0[b] = None

    def blocks_of(self, utcs):
        """The block of each launch of the night (utcs: their times, sorted), None for a launch that has none. A launch
        is a start of the driver and so is a block, but one can be there without the other: a launch whose camera
        never opened has run folders and no block, a driver started while FMDT was stopped wrote a block and no run
        folder. So each block that has rows goes to the last launch that began before its first row (a second of
        margin, as for the segments). By rank, as it was always done before, when the times cannot tell: a first row
        whose time cannot be read (an index from before it was logged), a block from before every launch, two blocks
        for one launch (a clock set during the night, a driver that gives times of its own)."""
        self.update(max_age=1.0)
        with self.lock:
            t0 = dict(self.t0)
        rank, out = list(range(len(utcs))), [None] * len(utcs)
        for b in sorted(t0):
            i = bisect.bisect_right(utcs, t0[b] + 1) - 1 if t0[b] is not None else -1
            if i < 0 or out[i] is not None:
                return rank
            out[i] = b
        return out if t0 else rank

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
SETTLED_AFTER = max(FINISHED_AFTER, METEOR_DONE_AFTER)  # a track not seen for that long is given the same from then on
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
        self.touched = collections.OrderedDict()   # the tids, the track seen last at the end: changed() walks it back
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
        """RoIs of frame t (track id, type, centre) and associations RoI(t-1) -> RoI(t): fmdtlog.parse_frame."""
        rois, assoc, _ = fmdtlog.parse_frame(lines)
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
            self.touched[tid] = None
            self.touched.move_to_end(tid)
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
                    lines = fmdtlog.split_text(text)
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
                    if self.bad or not os.path.isfile(os.path.join(self.run_dir, logz.NAME)):
                        self.complete = True   # (packed logs that cannot be read yet: looked at again)
                break
            if not os.path.exists(os.path.join(self.log_dir, "%05d.txt" % (self.next + 1))):
                if ended is None:
                    ended = self.run_ended()
                if not ended:
                    break  # file being written
            with self.lock:
                if self._parse(p, self.next) is False and not os.path.exists(p):
                    break   # removed meanwhile (packed): this frame is read from the packed logs at the next step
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

    def _given(self, tid, t, last, clip_tids, min_len, no_clips):
        """One track as finished() gives it, None while it is not given. last: the last frame read."""
        if tid in clip_tids:
            if last > t["f1"]:
                return dict(t, tid=tid, type="meteor", pts=track_points(t))
        elif no_clips and t["type"] == "meteor":
            if last - t["f1"] >= METEOR_DONE_AFTER:
                return dict(t, tid=tid, pts=track_points(t))
        elif t["type"] != "meteor" and last - t["f1"] >= FINISHED_AFTER:
            return dict(t, tid=tid, pts=track_points(t))
        elif t["type"] != "meteor" and t["f1"] - t["f0"] >= min_len:
            return dict(t, tid=tid, pts=track_points(t), ongoing=True)
        return None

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
                g = self._given(tid, t, last, clip_tids, min_len, no_clips)
                if g is not None:
                    out.append(g)
            return out, last

    def changed(self, since, also, clip_tids, min_len=FINISHED_AFTER, no_clips=False):
        """What finished() gives now, for the tracks it may give differently than when the last frame read was
        `since` (the second value of the call before; None: every track), as {tid: track, None while it is not
        given}, and the last frame read. A caller that keeps what it was given (Listing) then looks at a few tracks
        at each request, not at every track of the run: the list is asked every 5 s during a night, and a run can
        hold thousands of them.

        The tracks looked at are those seen after frame since - SETTLED_AFTER: a track not seen for SETTLED_AFTER
        frames is given the same whatever the last frame read, as long as its clip is the same. `also`: the tracks
        whose clip came since, which the caller knows (and any other it wants)."""
        self.last_seen = time.time()
        with self.lock:
            last = self.next - 1
            if since is None:
                tids = list(self.tracks)
            else:
                tids = set(tid for tid in also if tid in self.tracks)
                for tid in reversed(self.touched):
                    if self.tracks[tid]["f1"] <= since - SETTLED_AFTER:
                        break
                    tids.add(tid)
            return {tid: self._given(tid, self.tracks[tid], last, clip_tids, min_len, no_clips) for tid in tids}, last


def run_ended(run_dir):
    """The FMDT run has ended: its tracks.txt ends with FMDT's closing lines. (Not "tracks.txt is not empty": FMDT
    writes its header there as soon as it starts, line-buffered by the dashboard launcher.) Or the next run of the same
    launch exists: the night runner (nightrun.py) starts run N+1 only once run N has exited (a crashed run never writes its closing lines)."""
    m = re.match(r"(.*_run_)(\d+)$", run_dir.rstrip("/"))
    if m and os.path.isdir(m.group(1) + str(int(m.group(2)) + 1)):
        return True
    if logz.closed(os.path.join(run_dir, logz.NAME)):   # its logs are packed: only done once it has ended (a run that
        return True                                     # was killed, the last of its launch, shows nothing else)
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

    def changed(self, since, also, clip_tids, min_len=None, no_clips=False):
        return {}, -1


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
TRAJ_CLOSED = [None]   # with TRAJ_IN_RUN: the folder that takes the trajectories of a run the host says is read only
                       # (host.read_only: the night is in a folder marked so). None: nowhere. NOTHING is ever written
                       # in such a run. At most TRAJ_CLOSED_MAX files are kept there, the newest.
TRAJ_CLOSED_MAX = 500
TRAJ_CLOSED_RE = re.compile(r"[0-9a-f]{24}\.json")   # the files of TRAJ_CLOSED: nothing else is ever removed from it
FOLLOW = [False]    # read the per-frame logs of FMDT (and keep reading those of a run in progress): only the
                    # application that records nights. Off, the tracks come from tracks.txt and saved trajectories.


def set_traj_dir(folder, closed=None):
    TRAJ_DIR[0], TRAJ_CLOSED[0] = folder, closed


def set_follow(on):
    FOLLOW[0] = bool(on)


def _traj_cache(run_dir):
    return os.path.join(TRAJ_DIR[0], hashlib.sha1(os.path.realpath(run_dir).encode()).hexdigest()[:24] + ".json")


def _traj_closed(run_dir):
    """The file of TRAJ_CLOSED for this run, None when there is none to have. Named after the path of the run and the
    time its folder last changed: another run recorded later under the same path (a night removed and recorded
    again, another disk in the same place) never gets the trajectories of this one."""
    if not TRAJ_CLOSED[0]:
        return None
    try:
        key = "%s|%d" % (os.path.realpath(run_dir), os.stat(run_dir).st_mtime_ns)
    except OSError:
        return None
    return os.path.join(TRAJ_CLOSED[0], hashlib.sha1(key.encode()).hexdigest()[:24] + ".json")


def _traj_saved(run_dir):
    """The file to read the saved trajectories of this run from. That of TRAJ_CLOSED when it is there: it was
    written for this very run as it is now, after anything the run folder holds (a file written into the run later
    changes the time of the folder, hence the name looked for here). Else the file of the run folder, read in every
    case when it exists. The host is not asked anything: reading is always allowed."""
    path = os.path.join(run_dir, TRAJ_FILE)
    if TRAJ_DIR[0] == TRAJ_IN_RUN:
        closed = _traj_closed(run_dir)
        if closed and os.path.exists(closed):
            return closed
    if TRAJ_DIR[0] in (None, TRAJ_IN_RUN) or os.path.exists(path):
        return path
    return _traj_cache(run_dir)


def _traj_target(run_dir):
    """(the file to write the trajectories of this run to, whether it is in the run folder). (None, False): they are
    not saved. In the run folder only when the application keeps them there AND its host does not say the folder is
    read only, asked at each write: a folder may be marked read only at any time."""
    if TRAJ_DIR[0] is None:
        return None, False
    if TRAJ_DIR[0] != TRAJ_IN_RUN:
        return _traj_cache(run_dir), False
    if not host.read_only(run_dir):
        return os.path.join(run_dir, TRAJ_FILE), True
    return _traj_closed(run_dir), False


def _prune_closed():
    """Keeps the TRAJ_CLOSED_MAX newest files of TRAJ_CLOSED: a machine that runs for months opens many nights."""
    d = TRAJ_CLOSED[0]
    if not d:
        return
    try:
        files = [e for e in os.scandir(d) if TRAJ_CLOSED_RE.fullmatch(e.name) and e.is_file(follow_symlinks=False)]
        if len(files) <= TRAJ_CLOSED_MAX:
            return
        files.sort(key=lambda e: e.stat(follow_symlinks=False).st_mtime_ns)
        for e in files[:len(files) - TRAJ_CLOSED_MAX]:
            os.remove(os.path.join(d, e.name))
    except OSError:
        pass


class SavedTracks:
    """Trajectories of a finished run, loaded from TRAJ_FILE (same .tracks / .next as a FrameLogReader)."""
    complete = True

    def __init__(self, tracks):
        self.tracks, self.next, self.last = tracks, -2, None
        # False: file written before the surfaces were kept (read again once, in the background: see upgrade_measures)
        self.measured = not tracks or any("smax" in t for t in tracks.values())

    def finished(self, clip_tids, min_len=None, no_clips=False):
        """Same as FrameLogReader.finished, for a run that has ended (e.g. FMDT crashed: no tracks in tracks.txt)."""
        out = [self._given(tid, t, clip_tids) for tid, t in self.tracks.items()]
        return out, self._last()

    def _given(self, tid, t, clip_tids):
        return dict(t, tid=tid, type="meteor" if tid in clip_tids else t["type"], pts=list(t["pts"]))

    def _last(self):
        if self.last is None:   # these tracks never change: found once
            self.last = max((t["f1"] for t in self.tracks.values()), default=-1)
        return self.last

    def changed(self, since, also, clip_tids, min_len=None, no_clips=False):
        """Same as FrameLogReader.changed: these tracks never change, only their clip can come."""
        tids = self.tracks if since is None else [tid for tid in also if tid in self.tracks]
        return {tid: self._given(tid, self.tracks[tid], clip_tids) for tid in tids}, self._last()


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
        with host.writing(run_dir):   # (the folder is not marked read only between the look and the write)
            path, in_run = _traj_target(run_dir)
            if not path:
                return
            if not in_run:   # a folder of the application, made when needed; never a folder of the night
                os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f, separators=(",", ":"))
            os.replace(tmp, path)
        if not in_run and TRAJ_DIR[0] == TRAJ_IN_RUN:
            _prune_closed()
        saved = _load_trajectories(run_dir)
    except (OSError, ValueError):
        return
    with READERS_LOCK:
        cur = READERS.get(run_dir)   # replaces the reader, or older saved trajectories (without the surfaces)
        if saved is not None and (cur is reader or (cur is not None and not isinstance(cur, FrameLogReader))):
            READERS[run_dir] = saved


def _load_trajectories(run_dir):
    path = _traj_saved(run_dir)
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
EXACT_MAX = 2000   # runs: a night has about 150
EXACT_LOCK = threading.Lock()


def _exact_run(night, li, launch, lutc, nxt, d, run, clip_of, idx):
    """Tracks of a finished FMDT run (tracks.txt), placed on the timeline (idx: the state of the night they are
    placed on). Computed once, then cached: before, the ~20 000 tracks of a long night were converted point by point
    every 5 s (about 3 min per pass). Kept as long as no frame of the night changes its number (idx.epoch)."""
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
    key = (size, lutc, nxt, li, len(fa) if fa is not None else -1, rd.next if rd else -1, id(rd), idx.epoch)
    with EXACT_LOCK:
        c = EXACT_CACHE.get(d)
        if c and c[0] == key:
            return c[1]   # same run state (segments that come after the others do not move the frames of a finished run)
    tracks = parse_tracks(tp)
    if not tracks:
        return None
    out = []
    for t in tracks:
        fb = night.fidx.fi(li, run, t["fbeg"])
        fe = night.fidx.fi(li, run, t["fend"])
        gb = night.g_from_fi(lutc, nxt, fb, idx) if fb is not None else None
        ge = night.g_from_fi(lutc, nxt, fe, idx) if fe is not None else gb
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
                g = night.g_from_fi(lutc, nxt, fi, idx) if fi is not None else None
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
        EXACT_CACHE.pop(d, None)
        while len(EXACT_CACHE) >= EXACT_MAX:   # the oldest goes; emptying the cache at 40 runs made a night of 150 read them all at each request
            EXACT_CACHE.pop(next(iter(EXACT_CACHE)))
        EXACT_CACHE[d] = (key, out)
    return out


PROGRESS = {}   # night folder -> (fraction done 0..1, what is being read, time): opening a night for the first time


def _progress(night, frac, what):
    PROGRESS[night.folder] = (round(min(1.0, frac), 3), what, time.time())


def progress(folder):
    """What the opening of this night is doing right now (None: nothing going on)."""
    p = PROGRESS.get(folder)
    return {"frac": p[0], "what": p[1]} if p and time.time() - p[2] < 30 else None


def _place(night, li, lutc, nxt, launch, run, t, idx):
    """One track read from the per-frame logs of a run still going on, placed on the timeline of the night (idx: the
    state of the night it is placed on): (track,
    whole, ended), the track being None when its first frame is not stored. whole: its end and every one of its points
    were found. ended: its end is stored, or a later frame is: what is missing then (the first frame, some points, the
    end itself) is a frame that was never stored, or one of a segment whose csv was read a moment ago; the caller
    places the track again for a few seconds, then no more. Neither: the last frames of the track are not in the
    index of FMDT or in the segments yet, it is placed again later."""
    fb, fe = night.fidx.fi(li, run, t["f0"]), night.fidx.fi(li, run, t["f1"])
    gb = night.g_from_fi(lutc, nxt, fb, idx) if fb is not None else None
    ge = night.g_from_fi(lutc, nxt, fe, idx) if fe is not None else gb
    end_found = fe is not None and ge is not None
    ended = end_found
    if fe is not None and not end_found:
        stored = night.fi_range(lutc, nxt, idx)   # (first, last) Frame_Index stored of the launch
        ended = stored is not None and stored[1] > fe
    if gb is None:
        return None, False, ended
    src = t["pts"] if t["type"] == "meteor" else _thin(t["pts"], PTS_SENT * 2)
    pts = []
    for f, x, y in src:
        fi = night.fidx.fi(li, run, f)
        g = night.g_from_fi(lutc, nxt, fi, idx) if fi is not None else None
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
    return tr, whole, ended


GBEG = operator.itemgetter("gbeg")
SETTLE_S = 5   # a track whose end is stored and not every frame is placed again for that long: the csv of a segment
               # is looked at once a second at most (Night._load_csv), so its last lines can be missing for a moment


class RunList:
    """The tracks of one run in the list of a night, as they were given at the last request (see Listing)."""

    def __init__(self, src):
        self.src = src       # what they are made from: the tracks of an ended run (_exact_run), else the reader of its frame logs
        self.given = []      # ended run: its tracks
        self.listed = {}     # run going on: tid -> its track, placed on the timeline
        self.made = {}       # run going on: tid -> what its track was made from, once it is placed whole and has ended
        self.again = set()   # run going on: tracks to place again at the next request, whatever the logs say
        self.short = {}      # run going on: tid -> (what it was made from, when): ended with frames missing, placed again until SETTLE_S later
        self.no_clips = None   # run going on: as it was at the last request
        self.last = None     # run going on: last frame read by the logs at the last request


class Listing:
    """What the list of the detections of a night is made of, kept from one request to the next (with the night): the
    clips seen and the tracks of each run as they were given. During a night the list is asked every 5 s and it
    grows: making it again from nothing and comparing it with the one of before took 37 ms of processor after 48
    minutes of a simulated night on a Raspberry Pi 5 (800 tracks), 3 ms with this. A request looks only at the clips
    that came, at the tracks the frame logs saw in the last seconds and at those that are not placed whole yet; the
    others are the objects given before.

    A track given is never changed: when it changes, another object replaces it. Who follows the list (review.Followed)
    then finds what changed by looking at which objects are new, not at their content."""

    def __init__(self):
        self.lock = threading.Lock()   # one request at a time for a night
        self.epoch = None    # the numbers of the frames what is kept was placed with (Index.epoch)
        self.reset()

    def reset(self):
        self.files = set()   # the clip files seen
        self.clip_of = {}    # (launch, run, tid) -> clip file name (the first by name when several have the same)
        self.clips = {}      # launch -> {run: {tid: (clip file, meteor number)}} (the last by name)
        self.runs = {}       # run folder -> RunList
        self.approx = {}     # (launch, run, tid) -> the track given for a clip that has no track from the logs yet
        self.parts = []      # the tracks given at the last request, run after run
        self.out = []        # ... and sorted by first frame: the list given

    def see_clips(self, files):
        """The clip files of the night now. Gives {(launch, run): the tracks whose clip came since the last request}."""
        now = set(files)
        if not now >= self.files:   # a clip went away (deleted, a disk unplugged): everything is made again
            self.reset()
        fresh = {}
        for path in sorted(now - self.files):
            name = os.path.basename(path)
            m = CLIP_RE.search(name)
            if not m:
                continue
            launch, run, mid, tid = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
            fresh.setdefault((launch, run), set()).add(tid)
            had = self.clip_of.get((launch, run, tid))
            if had is None or name < had:
                self.clip_of[(launch, run, tid)] = name
            if m.start() == 0:   # named as the clips of a launch are: <launch>_run<n>_meteor_...
                of_run = self.clips.setdefault(launch, {}).setdefault(run, {})
                if tid not in of_run or name > os.path.basename(of_run[tid][0]):
                    of_run[tid] = (path, mid)
        self.files = now
        return fresh

    def ended(self, d, ex, launch, run, fresh):
        """The tracks of an ended run (ex: what _exact_run gives, the same object as long as the run is the same)."""
        st = self.runs.get(d)
        if st is None or st.src is not ex or fresh.get((launch, run)):
            had = st.given if st is not None and st.src is ex else None   # the same run, a clip came: most stay as they are
            st = self.runs[d] = RunList(ex)
            for i, t in enumerate(ex):
                more = {}
                if t["type"] == "meteor" and "clip" not in t:   # a clip written after the run was read
                    c = self.clip_of.get((launch, run, t["tid"]))
                    if c:
                        more["clip"] = c
                # stars and noise: a light trajectory is enough to draw them
                if t["type"] != "meteor" and len(t.get("pts") or []) > PTS_SENT:
                    more["pts"] = _thin(t["pts"], PTS_SENT)
                if more:
                    t = dict(t, **more)
                    if had and had[i] == t:
                        t = had[i]
                st.given.append(t)
        return st.given

    def going(self, d, rd):
        """What is kept of a run going on, as long as its frame logs are read by the same reader."""
        st = self.runs.get(d)
        if st is None or st.src is not rd:
            st = self.runs[d] = RunList(rd)
        return st


def detections(night, ext_margin=15, shared=False, paths=None, idx=None):
    """FMDT detections of a night, placed on its timeline, sorted by first frame.
    paths: the folders of the night as the request already looked at them (layout.Paths.looked), not to list them again.
    idx: the state of the night they are placed on (Night.look(); default: the night as it is now): every track of
    the list is placed with the numbers of that one state, which the caller gives with the list.
    shared: the tracks as they are kept with the night (Listing) and not copies of them: the caller reads them and
    never changes them. A track that did not change is then the object given the time before, and the list itself is
    the same object when nothing changed."""
    try:
        keep = night.__dict__.get("_listing") or night.__dict__.setdefault("_listing", Listing())
        with keep.lock:
            try:
                out = _detections(night, keep, paths, idx)
            except BaseException:
                keep.reset()   # what is kept may be half updated: the list is made from nothing the next time
                raise
        return out if shared else [dict(t) for t in out]
    finally:
        PROGRESS.pop(night.folder, None)


def _detections(night, keep, paths=None, idx=None):
    """Exact for the FMDT runs that ended (tracks.txt + fmdt_index.csv); approximate (from the clip file time) for the
    meteors of a run still going on that its frame logs do not give yet. paths: the folders of the night as the
    request already looked at them; the folder of the runs and the one of the clips are listed once."""
    idx = idx or night.look()
    if keep.epoch != idx.epoch:   # frames changed their numbers: what was placed before is placed again
        keep.reset()
        keep.epoch = idx.epoch
    own = night._paths()   # (looked at again: a night that starts gets its folders then)
    if paths is None or paths.layout != own.layout:
        paths = own.looked()
    # the times of every frame (one CSV per segment): most of the time of a first opening, so read here, one segment
    # after the other, to tell how far it is (they were read anyway, when the tracks are placed on the timeline)
    todo = [s for s in idx.segs if s.fis is None]
    for i, s in enumerate(todo):
        if i % 4 == 0:
            _progress(night, 0.85 * i / len(todo), "frame times: segment %d / %d" % (i + 1, len(todo)))
        night._load_csv(s)
    launches = night.launches(paths)
    nruns = max(1, len(paths.run_dirs()))
    kruns = 0
    out, seen, approx = [], set(), {}
    fresh = keep.see_clips(paths.clip_files())   # one listing of the clips, the new ones looked at
    blocks = night.fidx.blocks_of([u for _, u in launches])
    for i, (launch, lutc) in enumerate(launches):
        nxt = launches[i + 1][1] if i + 1 < len(launches) else None
        li = blocks[i]   # (the block of fmdt_index.csv of this launch)
        runs = sorted(paths.run_dirs(launch),
                      key=lambda d: int(d.rsplit("_", 1)[1]))
        seen.update(runs)
        exact_runs = set()
        for d in runs:
            run = int(d.rsplit("_", 1)[1])
            if todo:   # first opening only: not during the 5 s refresh of a running night
                _progress(night, 0.85 + 0.15 * kruns / nruns, "FMDT tracks: run %d / %d" % (kruns + 1, nruns))
            kruns += 1
            ex = _exact_run(night, li, launch, lutc, nxt, d, run, keep.clip_of, idx)
            if ex is None:
                continue
            exact_runs.add(run)
            out.extend(keep.ended(d, ex, launch, run, fresh))
        # runs still going on: finished tracks from the per-frame logs (exact), else from the clips (approximate)
        clips = keep.clips.get(launch, {})
        listed = {}   # run -> its tracks from the logs
        for d in runs:
            run = int(d.rsplit("_", 1)[1])
            if run in exact_runs:
                continue
            rd = frame_log_reader(d)
            st, of_run, no_clips = keep.going(d, rd), clips.get(run, {}), not layout.run_writes_clips(d)
            if st.no_clips != no_clips:   # (its command.txt could not be read before): every track is looked at
                st.no_clips, st.last = no_clips, None
            got, st.last = rd.changed(st.last, st.again | fresh.get((launch, run), set()), of_run, no_clips=no_clips)
            for tid, t in got.items():
                c = of_run.get(tid)
                clip = (os.path.basename(c[0]), c[1]) if c else (keep.clip_of.get((launch, run, tid)), None)
                # A track that has ended is placed on the timeline once: placing every point of every track at each
                # request took longer and longer (and kept the images of the live view waiting). Kept as long as
                # the track read from the logs and its clip stay the same.
                made = t and (t["f0"], t["f1"], t["type"], len(t["pts"]), clip, li)
                if t and st.made.get(tid) == made:
                    continue
                st.made.pop(tid, None)
                st.again.discard(tid)
                tr, whole, ended = _place(night, li, lutc, nxt, launch, run, t, idx) if t else (None, True, True)
                if not whole and ended:   # frames missing though its end is stored: looked for a few seconds more
                    since = st.short.get(tid)
                    if not since or since[0] != made:
                        since = st.short[tid] = (made, time.monotonic())
                    whole = time.monotonic() - since[1] >= SETTLE_S
                if not whole:
                    st.again.add(tid)
                elif not (t and t.get("ongoing")):   # (a track still followed is looked at anyway, as long as it is)
                    st.short.pop(tid, None)
                    if t:
                        st.made[tid] = made
                if tr is None:
                    st.listed.pop(tid, None)
                    continue
                if c:
                    tr.update(clip=clip[0], mid=clip[1])
                elif clip[0] and tr["type"] == "meteor":
                    tr["clip"] = clip[0]
                if st.listed.get(tid) != tr:   # the same as before: the object of before stays
                    st.listed[tid] = tr
            out.extend(st.listed.values())
            listed[run] = st.listed
        for run in sorted(clips):
            if run in exact_runs:
                continue
            for tid in sorted(clips[run].keys() - listed.get(run, {}).keys()):   # a clip, and no track from the logs yet
                p, mid = clips[run][tid]
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    continue
                ge = night.g_from_utc(mt - CLIP_LAG_S, idx)
                if ge is None:
                    continue
                t = {"tid": tid, "mid": mid, "type": "meteor", "gbeg": max(0, ge - 10),
                     "gend": ge, "launch": launch, "run": run, "approx": True,
                     "clip": os.path.basename(p)}
                t = approx[(launch, run, tid)] = t if keep.approx.get((launch, run, tid)) != t else keep.approx[(launch, run, tid)]
                out.append(t)
    keep.approx = approx
    for d in set(keep.runs) - seen:   # a run that is not in the night any more
        del keep.runs[d]
    if len(out) == len(keep.parts) and all(map(operator.is_, out, keep.parts)):
        return keep.out   # the same tracks: the same list
    keep.parts, keep.out = out, sorted(out, key=GBEG)
    return keep.out


def _kinds(videos, recording):
    """["8 bits (H.264)", ...]: what these videos of segments are, by the register of the encoder, else by the first of them."""
    try:
        reg = encoded.read(recording)
    except OSError:
        reg = {}
    said = {os.path.splitext(os.path.basename(p))[0] for p in videos}
    kinds = {(v["video"].get("codec"), v["video"].get("bits")) for k, v in reg.items() if k in said}
    if not kinds:
        try:
            kinds = {vidseg.kind(videos[0])}
        except (OSError, vidseg.VideoError):
            pass
    return sorted("%s bits (%s)" % (bits, vidseg.CODECS[codec]) for codec, bits in kinds if codec in vidseg.CODECS)


def night_summary(folder):
    """Short description of a night folder for the source list."""
    paths = layout.Paths(folder)
    segs = vidseg.list_segments(paths.recording)
    # the segments whose images were removed (the register of the night): counted, with their frames; a night whose
    # images all went is still a night (its events hold what was kept)
    here = {os.path.splitext(os.path.basename(p))[0] for p in segs}
    try:
        gone = {k: r for k, r in removed.read(paths.removed).items() if k not in here and SEG_RE.search(str(r.get("segment")))}
    except (OSError, ValueError, AttributeError):
        gone = {}
    if not segs and not gone:
        return None
    size, raw, zraw, zdisk, nz = 0, 0, 0, 0, 0   # on disk (every file); of the frames once decoded; compressed ones only
    nv, vframes = 0, 0   # the segments that are videos (their 8 high bits, encoded), and their frames
    for p in vidseg.list_segments(paths.recording, both=True):
        try:
            size += os.path.getsize(p)
        except OSError:
            pass
    for p in segs:
        try:
            if vidseg.is_video(p):
                nv += 1
                vframes += vidseg.frame_count(p)
            elif segz.is_compressed(p):
                nz += 1
                zraw += segz.raw_size(p)
                zdisk += os.path.getsize(p)
            else:
                raw += os.path.getsize(p)
        except OSError:
            pass
    names = sorted(segs + [os.path.join(paths.recording, r["segment"]) for r in gone.values()], key=os.path.basename)
    m0, m1 = SEG_RE.search(names[0]), SEG_RE.search(names[-1])
    out = {"folder": folder, "segments": len(names), "removed": len(gone), "gb": round(size / 1e9, 1),
           "start": ts(*m0.groups()) if m0 else None, "end": (ts(*m1.groups()) + 60) if m1 else None,
           "clips": len(paths.clip_files()), "clips_dir": paths.clips, "compressed": nz, "encoded": nv, "layout": paths.layout}
    if nv:   # how: "10 bits (FFV1)", both when the night has two
        out["encoded_as"] = " + ".join(_kinds([p for p in segs if vidseg.is_video(p)], paths.recording)) or None
    if nz and zdisk:   # what the compressed segments would take raw, for the ratio shown next to the size on disk
        out.update(ratio=round(zraw / zdisk, 2))
    sess = paths.sessions()
    j = read_json(sess[0]) if sess else None
    out["simulated"] = any(bool((read_json(s) or {}).get("simulated")) for s in sess[-3:])   # a simulated camera (demo)
    out["camera"] = (j or {}).get("camera_model") or None
    try:   # image size, raw format, number of frames and recorded duration (frames / fps)
        fb = int(j["frame_bytes"])
        fps = float(str(j.get("resulting_frame_rate") or 25).split()[0]) or 25.0
        frames = (raw + zraw) // fb + vframes + sum(int(r.get("frames") or 0) for r in gone.values())
        out.update(w=int(j["width"]), h=int(j["height"]), fmt=j.get("pixel_format", "Mono8"), frames=frames,
                   hours=round(frames / fps / 3600, 3))
    except (TypeError, KeyError, ValueError, ZeroDivisionError):
        pass
    return out
