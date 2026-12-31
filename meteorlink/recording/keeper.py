#!/usr/bin/env python3
"""The keeper of one launch: it writes the events of the launch while it records, and tells what could go.

WITNESS MODE, the default: NOTHING IS EVER REMOVED. The night is recorded in full, as always. The keeper
adds the events (events.py) to it, in events/ of the folder of the camera, and writes in events/keeper.jsonl, for
each segment, whether a night that keeps only its meteors would have removed its images, and if not, why not.

    python3 tools/keeper.py CAMERA_FOLDER --launch N [--margin 2] [--hole 30] [--buffer 360] [--every 5] [--once]

MODE "meteors" (--mode meteors; Campaign starts it for a night Start asked to keep the meteors only of,
campaign/keepmode.py): the images of a
segment that could go ARE REMOVED, and only them: its .csv stays, and the register (removed.py) says the segment
existed before its file goes (Keeper._take_away says in which order, and what is checked again at that moment).
Two locks more than the option: the record of the launch must say the mode "meteors" (the night runner writes
"full" for every other night), and once the launch is over nothing more goes without --drain (the night runner
gives it to the last turn of a night that reached its end; a night that ended in a way nobody chose keeps its
buffer until somebody asks).

(tools/keeper.py first learns which folders of this machine are read only; this module alone does not know them.)

It follows one launch of the night runner (launches.py), the one whose record has that number, and only when the
records prove which segments that launch wrote. At each turn (Keeper.step):

    1. the segments the driver announced and closed are read: each must be what its announcement and the index of
       FMDT say (its first Frame_Index, and for every frame FMDT was given the same time, counter and timestamp in
       its .csv and in the index), with a .csv a driver writes, one row for each frame (events.py); else it is left
       alone for good;
    2. the index of FMDT and the logs of each run are read on from where the last turn stopped (keep.py): the
       tracks that are finished and kept, the frames examined, not examined, pending, unknown;
    3. what is to be kept and can no longer change is written as events: the meteors with their margin, the short
       holes FMDT did not look at, the passages people labelled. An event is written from closed segments only,
       once no track still followed and no log still to come can touch it, and never twice;
    4. each closed segment is judged: would its images go? All of these at once: its frames are all decided and
       none is unknown, no track still followed may need them, every frame of it that is to be kept is in an event
       written and verified, it holds no long hole (but what was given up, below) and none of the frames within the margin of one (nor of frames
       of which nothing can be told), the labels of the night could be read, it is a plain file of
       recording/, and it left the buffer (the driver recorded `buffer` seconds since its last frame, or the launch
       is over). The answer goes to the journal when it changes.

A SECOND LOOK (--catchup): a long hole FMDT did not look at is given to FMDT again, from the segments, by a
program of its own at a low priority (catchup.py), one passage at a time, CATCHUP_MAX_S seconds of frames at most
each, with the margin before and after. A passage that went to its end is read as a run of the launch is: its frames
are examined, its tracks are kept. While its frames are a long hole a segment does not go, and
a passage that failed, or does not read back as what was asked, counts for nothing (it is asked again, CATCHUP_TRIES
times at most for the same frames). Where the images of the launch are removed, the frames of a long hole that
leave the buffer without any look of FMDT are GIVEN UP (_unlooked): said in the journal, they hold their segment
no longer; never those recorded while FMDT was stopped on purpose, as long as the launch goes on. The passage is a child of the keeper: stopped with it, and it stops by itself when the
keeper is gone. At the end of a launch the last turn waits for the passages before it ends.

Nothing that counts is kept in memory only: a keeper that starts again reads everything again from the folder, and
finds the events already written (it writes only what is missing). One keeper at a time for a camera: the program
holds a lock in events/ for as long as it lives (the class alone takes none). It writes nothing where the folder
is read only.

What a turn costs grows with the launch (the states of its frames are worked out again): fine for a night. Known
limits: a label that names no segment is only said, not kept; the edges of a long hole and of a run of which
nothing can be told keep their margin only as segments that do not go (no event is made of them); the labels are
read again just before a file goes, but no lock is shared with who saves them: a label saved in that instant on a
segment that leaves the buffer is not kept; a track FMDT would first call noise or star and a meteor only after the
segment left the buffer would have lost its first frames (FMDT only goes from meteor to noise).

Standard library only.
"""

import argparse
import array
import bisect
import calendar
import json
import math
import os
import shutil
import stat
import subprocess
import sys
import time

from meteorlink.recording import events, fmdtlog, host, keep, launches, layout, logz, removed, segz

VERSION = 1
JOURNAL = "keeper.jsonl"
LOCK = "keeper.lock"
STATE = "keeper_state.json"   # what the last turn found, for who shows it (Monitor): rewritten, never read back
EVENT_MAX_S = 60.0      # an event still growing is written by pieces of that length at most
RETRY_S = 30.0          # an event that could not be written is tried again after that long
GRACE_S = 200.0         # a driver gone without its record being closed: the launch is over after that long
HOPELESS_S = 120.0      # a launch of which nothing can be done: the program ends after that long
ROOM_LEFT = 256 << 20   # an event is written only when the disk keeps that much free after it
LOCK_WAIT_S = 120       # with --give-up (the last turn handed over): the lock of the keeper before is waited for that long
END_MARKS = (b"End of the program", b"Tracks statistics")   # what FMDT prints when it ends by itself (tracks.txt)
CATCHUP_TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "tools", "catchup.py")
CATCHUP_MAX_S = 600.0   # a second look reads that many seconds of frames at most (a longer hole: several, one after the other)
CATCHUP_SHORT_S = 60.0  # ... and the shortest it is made for frames that can wait (a quarter of the buffer, when that is more)
CATCHUP_TRIES = 2       # second looks asked for the same frames, with the same FMDT, before no other is asked for them
CATCHUP_PASSES = 5000   # second looks of one launch, at most
CATCHUP_LAP_S = 2.0     # a second look reads that long before and after its frames at least, whatever the margin (an object across an edge)
CATCHUP_AGAIN_S = 60.0  # a second look that failed is asked again after that long
SPARED_S = 60           # while FMDT is stopped on purpose, the frames that wait for it are told to the journal that often
SPARED_MAX = 200        # ... the last intervals only (they are few: one for each stop)
CATCHUP_WAITS = 20      # a second look that ended is read at that many turns at most, when what it needs cannot be read
CATCHUP_STOP_S = 3.0    # a second look asked to stop is waited for that long (it ends by itself after that)
NOT_FINISHED = "the second looks of FMDT are not finished"
ENDED = ("ok", "over", "why", "frames", "kept_frames", "would_remove", "removed", "kept_back", "refused", "refused_why", "missing", "unread", "events_wrong", "unanalysed")   # of an "ended" line


def iso(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def run_options(d):
    """(the options of a run that count, where they were read): its command.txt, else what FMDT printed in its
    tracks.txt; (None, None) when neither is there or says them. OSError when the disk cannot tell."""
    try:
        with open(os.path.join(d, "command.txt"), errors="replace") as f:
            o = fmdtlog.options_of_command(f.read())
        if o:
            return o, "command.txt"
    except (FileNotFoundError, NotADirectoryError):
        pass
    try:
        with open(os.path.join(d, "tracks.txt"), errors="replace") as f:
            o = fmdtlog.options_of_header(f.read(16384))
        if o:
            return o, "what FMDT printed (tracks.txt)"
    except (FileNotFoundError, NotADirectoryError):
        pass
    return None, None


def ended_by_itself(d):
    """Whether the tracks.txt of a run ends as FMDT ends it when nothing stopped it. OSError when the disk cannot tell."""
    try:
        with open(os.path.join(d, "tracks.txt"), "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 4096))
            tail = f.read()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return any(m in tail for m in END_MARKS)


def _there(path):
    """Whether a file or a folder is there; OSError when the disk cannot tell (never taken for absent)."""
    try:
        os.stat(path)
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False


class Logs:
    """The logs of one run, given in order from frame 0, whether they are still files (one per frame, where
    log_path.txt says) or packed already (frame_logs.logz): next(over) gives (frame, lines) of the next one that is
    whole, None when there is none yet. A frame file is whole once the next one exists, or the run is over.
    bad: None, or why the logs cannot be read (it stays); wait: a file could not be read at the last call (asked again)."""

    def __init__(self, run_dir):
        self.dir, self.n, self.bad, self.source, self.wait = run_dir, 0, None, None, False
        self.folder, self._z, self._blk, self._buf = None, None, 0, []

    def _folder(self):
        if self.folder is None:
            try:
                with open(os.path.join(self.dir, "log_path.txt")) as f:
                    self.folder = f.read().strip() or None
            except FileNotFoundError:
                pass
            except OSError:
                self.wait = True   # (it cannot be read now: asked again)
        return self.folder

    def _packed(self):
        """The next log from the packed file; None when it has none (or is not there, or not closed yet)."""
        try:
            if self._z is None:
                path = os.path.join(self.dir, logz.NAME)
                if not _there(path):
                    return None
                z = logz.Reader(path)
                if not z.complete:
                    return None
                self._z, self._blk, self._buf = z, 0, []
            while not self._buf or self._buf[-1][0] < self.n:
                if self._blk >= len(self._z.blocks):
                    return None
                self._buf = list(self._z.block(self._blk))
                self._blk += 1
            for n, text in self._buf:
                if n == self.n:
                    self.source = "frame_logs.logz"
                    return n, fmdtlog.split_text(text)
            return None
        except OSError:
            self._z, self.wait = None, True   # (it cannot be read now: asked again)
            return None
        except logz.LogzError as e:
            self.bad = str(e) or type(e).__name__
            return None

    def next(self, over):
        self.wait = False
        if self.bad:
            return None
        folder = self._folder()
        if folder and self._z is None:
            here = os.path.join(folder, logz.file_name(self.n))
            try:
                if over or os.path.exists(os.path.join(folder, logz.file_name(self.n + 1))):
                    with open(here, errors="replace") as f:
                        got = self.n, f.read().split("\n")
                    self.source = "frame files"
                    self.n += 1
                    return got
                if os.path.exists(here):
                    return None   # (the last one, maybe still being written)
            except FileNotFoundError:
                pass   # (packed meanwhile: its frame files were removed)
            except OSError:
                self.wait = True   # (it cannot be read now: asked again)
                return None
        got = self._packed()
        if got is not None:
            self.n += 1
        return got

    def last(self):
        """The highest frame that has a log (-1: none), for a run that is over."""
        best = -1
        folder = self._folder()
        try:
            if folder and _there(folder):
                best = max((int(m.group(1)) for m in map(logz.FILE_RE.fullmatch, os.listdir(folder)) if m), default=-1)
            path = os.path.join(self.dir, logz.NAME)
            if _there(path):
                z = logz.Reader(path)
                best = max([best] + [b[1] + b[2] - 1 for b in z.blocks])
        except OSError:
            self.wait = True
        except logz.LogzError as e:
            self.bad = str(e) or type(e).__name__
        return best


class _Seg:
    __slots__ = ("stem", "path", "first", "fis", "sig", "frames", "bytes", "why", "said", "gone", "refused")

    def __init__(self, stem, first):
        self.stem, self.first, self.path, self.fis, self.sig, self.frames, self.bytes = stem, first, None, None, None, 0, 0
        self.gone = False   # its images were removed, and the register says so (its .csv tells its frames)
        self.refused = None  # (when, why) its images could not be removed at the last try
        self.why, self.said = None, None   # why: None (confirmed, or not read yet), or why it is left alone for good


class _Pass:
    """One second look of FMDT (catchup.py), in fmdt/catchup/<launch>_c<k>/. state: "running" (the child of this
    keeper), "ended" (it went to its end: to be read), "read" (its frames and its tracks count), "failed" (it counts
    for nothing), "left" (not ended, and not a child of this keeper: nothing is told of it). hole: the first and the
    last Frame_Index of the hole it was asked for. counts: it is one of the tries of its hole."""
    __slots__ = ("k", "dir", "hole", "state", "why", "job", "frames", "run", "session", "counts", "packed", "mine", "tell", "waits", "t")

    def __init__(self, k, d):
        self.k, self.dir, self.hole, self.state, self.why, self.job, self.frames = k, d, None, "left", None, None, 0
        self.run, self.session, self.counts, self.packed, self.mine = None, None, False, False, False
        self.tell = False   # found ended by a keeper that did not ask for it, and no journal line says how it was read
        self.waits, self.t = 0, None   # turns it was not read at; when it failed (the clock of this program)


class _Run:
    __slots__ = ("n", "dir", "opts", "logs", "tracks", "over", "final", "problem", "why_blind", "kept", "clean", "last", "done")

    def __init__(self, n, d):
        self.n, self.dir, self.opts, self.logs, self.tracks = n, d, None, Logs(d), None
        self.over, self.final, self.problem, self.why_blind, self.kept, self.clean, self.last = False, False, None, None, [], False, -1
        self.done = None   # once it is over and read to its end: what keep.states() takes for it, for good


def _epoch(t):
    """The time of a record (seconds, or "2026-12-13T18:00:00Z" as the night runner writes it) in seconds; None."""
    if type(t) in (int, float):
        return float(t)
    try:
        return float(calendar.timegm(time.strptime(t, "%Y-%m-%dT%H:%M:%SZ")))
    except (ValueError, TypeError, OverflowError):
        return None


def session_of(paths, t0, t1):
    """What the driver of a launch wrote of itself: the first session file named after a time between the start of
    the launch and the start of the next one (t1, None: none). None when there is none; OSError or ValueError when it
    cannot be read now."""
    for p in paths.sessions():
        m = layout.SESSION_RE.match(os.path.basename(p))
        t = keep._utc(m.group(1) + ".0") if m else None
        if t is None or t < t0 - 2 or (t1 is not None and t >= t1 - 2):
            continue
        with open(p, "rb") as f:
            return json.loads(f.read())
    return None


def _inside(iv, x):
    """Whether x is in one of the sorted intervals iv."""
    k = bisect.bisect_right(iv, [x, float("inf")]) - 1
    return k >= 0 and iv[k][0] <= x <= iv[k][1]


class Keeper:
    """The keeper of launch `n` of the folder of a camera (see the top of this module). step() does one turn and
    returns what it found; say(text) is told what a person should know. grace_s: a driver that is gone without its
    record being closed (the night runner died with it) is taken for over after that long.
    stopping: set (on the class: for every keeper of the program) when the program is asked to end: a turn then
    writes no further event and returns. beat: called after each event written (a turn may write for minutes)."""

    stopping = False

    def __init__(self, folder, n, margin_s=2.0, hole_s=30.0, buffer_s=360.0, say=None, boot=None, grace_s=GRACE_S,
                 remove=False, drain=False, parent=None):
        self.folder, self.n, self.margin_s, self.hole_s, self.buffer_s = folder, n, margin_s, hole_s, buffer_s
        # remove: the images of a segment that could go are removed (only for a launch whose record says the mode
        # "meteors"); drain: also once the launch is over (without it, what is left when a launch ends is kept)
        self.remove, self.drain, self.evs = bool(remove), bool(drain), {}   # evs: event -> the Frame_Index it holds
        self.live = True   # False: nothing goes while the launch is not over (a launch of before, finished by the keeper of a later one)
        self.parent = parent   # the pid of the process that started this keeper and watches its key (--with-parent): gone, nothing goes
        self.wrong = set()                  # the events of the launch that do not read back as their sheet says
        self.paths = layout.Paths(folder, layout.LAYOUT)
        self.ev = self.paths.events
        self.say = say or (lambda text: None)
        self.boot, self.grace_s, self.gone_since, self.over = boot, grace_s, None, False
        self.told = launches.Launches(self.paths.acquisition)
        self.segs, self.order = {}, []      # stem -> _Seg; the stems in the order they were announced
        self.runs = {}                      # number -> _Run
        self.follow = None
        self.compared = {}                  # session -> how many of its rows were compared with the .csv of the segments
        self.have = None                    # intervals of the Frame_Index already in an event of this launch
        self.failed = {}                    # (first, last) of an event that could not be written -> when
        self.notes = set()                  # what was said once
        self.lines = []                     # the lines of the journal of this turn
        self.labels_sig, self.labels = None, ([], None, [])
        self.fps, self.fb, self.waiting = None, None, 0
        self.beat = None
        # the second looks of FMDT. catchup: None (none is asked for), or the command that starts one (the folder
        # of the passage is added to it)
        self.catchup, self.passes, self.child, self.child_out, self.pass_wait = None, None, None, None, None
        self.session = None   # what the driver of the launch wrote of itself (its session file)
        # what leaves the buffer without FMDT having looked at it (see _unlooked): lost, the Frame_Index given up so;
        # spared, those recorded while FMDT was stopped on purpose (they wait for it, however old); both are in the
        # journal, and read back from it by a keeper that starts (None: not read yet)
        self.lost, self.spared, self.spared_told, self.no_pass, self.stop_from = None, [], (0, 0.0), None, None
        self.fmdt_now = None   # FMDT and its options, as a second look would be started with now

    # --- what is written ------------------------------------------------------------------------------------------
    def journal(self, **line):
        """One line of events/keeper.jsonl: written by flush(), at the end of the turn."""
        line = dict({"t": iso(), "launch": self.n}, **line)
        self.lines.append(line)
        return line

    def flush(self):
        """The lines of the turn, given to the disk at once. Never in the way: what cannot be written is said."""
        lines = self.lines
        if not lines:
            return
        try:
            events._refuse_read_only(self.ev)
            if not os.path.isdir(self.ev):
                os.mkdir(self.ev)   # (never its parents: a disk that is gone is not made again as a folder)
            with open(os.path.join(self.ev, JOURNAL), "a+b") as f:
                size = f.seek(0, os.SEEK_END)
                cut = b""
                if size:   # (a line a stop cut: ended, so that the next one is a line of its own)
                    f.seek(size - 1)
                    cut = b"" if f.read(1) == b"\n" else b"\n"
                f.write(cut + "".join(json.dumps(x) + "\n" for x in lines).encode())
                f.flush()
                os.fsync(f.fileno())
            self.lines = []
        except (OSError, events.EventError, ValueError, TypeError) as e:
            self.lines = lines[-1000:]   # (written at a later turn, when it can be)
            self.once("the journal of the keeper cannot be written: %s" % e)

    def once(self, text):
        if text not in self.notes and len(self.notes) < 200:
            self.notes.add(text)
            self.say(text)

    # --- the launch -----------------------------------------------------------------------------------------------
    def _geometry(self, rec, later):
        """The rate and the size of a frame, from the session the driver of THIS launch wrote (the first one named
        after a time between the start of the launch and the start of the next one)."""
        t0, t1 = _epoch(rec.get("t")), (_epoch(later[0].get("t")) if later else None)
        if t0 is None:
            self.once("the record of launch %d does not tell when it started: the session of its driver cannot be told" % self.n)
            return
        try:
            j = session_of(self.paths, t0, t1)
            if j is None:
                return
            fps, fb = float(str(j.get("resulting_frame_rate") or 0).split()[0]), j.get("frame_bytes")
        except (OSError, ValueError, TypeError, IndexError, AttributeError, RecursionError):
            return   # (being written: read again at the next turn)
        if 0 < fps < 1e5:
            self.fps, self.fb = fps, fb if type(fb) is int and fb > 0 else None
            self.session = j if isinstance(j, dict) else None

    def _segment(self, s, block):
        """Reads a segment that is closed for good; s.why says why it is left alone, None when it is confirmed.
        A file that cannot be read now is read again at the next turn (s.fis stays None)."""
        rec = self.paths.recording
        files = []
        for p in (os.path.join(rec, s.stem + e) for e in (segz.EXT, ".bin")):
            try:
                os.lstat(p)
                files.append(p)
            except FileNotFoundError:
                pass
            except OSError as e:
                self.once("segment %s cannot be read now (%s): asked again" % (s.stem, e))
                return
        if not files:   # removed by a keeper, which wrote it in the register first? Its .csv still tells its frames
            try:
                line = removed.read(self.paths.removed).get(s.stem)
                if line and line["launch"] == self.n and line["first"] == s.first:
                    rows, marks, sure = events._rows(os.path.join(rec, s.stem + ".csv"), line["frames"], True)
                    if rows and sure == len(rows) == line["frames"] and marks[0][1] == s.first and marks[-1][1] == line["last"]:
                        s.fis = array.array("q", (m[1] for m in marks))
                        s.sig = array.array("L", (keep.row_sig(c[1], c[0], c[4]) for c in (row.split(b",") for row in rows)))
                        s.frames, s.gone = line["frames"], True
                        return
                    s.why = "its images were removed, and its .csv is not the one the register describes"
                    return
            except (OSError, events.Unreadable) as e:
                self.once("segment %s cannot be read now (%s): asked again" % (s.stem, e))
                return
            except (events.EventError, ValueError, OverflowError, IndexError) as e:
                s.why = "its images were removed, and its .csv cannot be read (%s)" % (str(e)[:100] or type(e).__name__)
                return
        if len(files) != 1:
            s.why = "no file of images" if not files else "two files of images"
            return
        try:
            st = os.lstat(files[0])
            if not stat.S_ISREG(st.st_mode):
                s.why = "not a plain file"
                return
            if segz.is_compressed(files[0]):
                r = segz.Reader(files[0])
                frames, closed = r.refresh(), r.complete
            else:
                if not self.fb or st.st_size % self.fb:
                    s.why = "the size of its frames is not known"
                    return
                frames, closed = st.st_size // self.fb, False
            rows, marks, sure = events._rows(segz.csv_path(files[0]), frames, closed)
            if not rows or sure < len(rows) or len(rows) != frames:
                s.why = "its .csv has not one row for each of its frames: which row goes with which frame cannot be told"
                return
            fis = array.array("q", (m[1] for m in marks))
            sig = array.array("L")
            for row in rows:
                c = row.split(b",")
                sig.append(keep.row_sig(c[1], c[0], c[4]))
        except (OSError, events.Unreadable) as e:
            self.once("segment %s cannot be read now (%s): asked again" % (s.stem, e))
            return
        except (segz.SegzError, events.EventError, ValueError, OverflowError, IndexError) as e:
            s.why = str(e) or type(e).__name__
            return
        if fis[0] != s.first:
            s.why = "its first Frame_Index is %d, the driver announced %d" % (fis[0], s.first)
            return
        for o in self.segs.values():
            if o is not s and o.fis is not None and o.fis[0] <= fis[-1] and fis[0] <= o.fis[-1]:
                s.why = "it holds Frame_Index that %s holds too" % o.stem
                return
        s.path, s.bytes, s.frames, s.fis, s.sig = files[0], st.st_size, frames, fis, sig
        # every frame FMDT was given so far: the same time, counter and timestamp in its .csv and in the index
        # (the rows that come later are compared as they come: _compare)
        for n, sess in (block["sessions"].items() if block else ()):
            if sess.broken or not len(sess.fis):
                continue
            a, b = bisect.bisect_left(sess.fis, fis[0]), min(bisect.bisect_right(sess.fis, fis[-1]), self.compared.get(n, 0))
            for j in range(a, b):
                if not self._same(s, sess, j):
                    return

    def _same(self, s, sess, j):
        """Compares row j of a session with the row of the same frame in segment s; False (and s is left alone) when
        they differ."""
        k = bisect.bisect_left(s.fis, sess.fis[j])
        if k < len(s.fis) and s.fis[k] == sess.fis[j] and s.sig[k] != sess.sig[j]:
            s.why = "frame %d: its .csv and the index of FMDT do not say the same of it" % s.fis[k]
            return False
        return True

    def _compare(self, block):
        """The rows of the index that came since the last turn, compared with the .csv of the segments read."""
        read = sorted((s.fis[0], s.fis[-1], s) for s in self.segs.values() if s.fis is not None)
        if not read or not block:
            return
        firsts, top = [x[0] for x in read], read[-1][1]
        for n, sess in block["sessions"].items():
            if sess.broken:
                continue
            j = self.compared.get(n, 0)
            while j < len(sess.fis) and sess.fis[j] <= top:
                k = bisect.bisect_right(firsts, sess.fis[j]) - 1
                if k >= 0 and read[k][2].why is None and not self._same(read[k][2], sess, j):
                    s = read[k][2]
                    s.said = None
                    self.journal(segment=s.stem, left_alone=s.why, would_remove=False)
                    self.once("segment %s is left alone: %s" % (s.stem, s.why))
                j += 1
            self.compared[n] = j

    def _labels(self):
        """(needs, problem, held) from the labels of the night. needs: each label whose first and last frames are in
        confirmed segments of the launch, as (first, last Frame_Index, "label", what names it). problem: why the
        labels cannot be trusted (nothing would then go). held: for each label that has an end in a segment that is
        not read yet, the Frame_Index it may be on ([first, no end]): what is that near is not judged yet."""
        path = self.paths.gt_file
        try:
            st = os.stat(path)
            sig = (st.st_mtime_ns, st.st_size, len(self.order), sum(1 for s in self.segs.values() if s.fis is not None),
                   sum(1 for s in self.segs.values() if s.why))
        except FileNotFoundError:
            return [], None, []
        except OSError as e:
            return [], "the labels of the night cannot be read (%s)" % e, []
        if sig == self.labels_sig:
            return self.labels
        try:
            with open(path, "rb") as f:
                data = json.loads(f.read())
            entries = data["entries"] if isinstance(data, dict) else None
            if not isinstance(entries, list):
                raise ValueError("no list of labels")
        except (OSError, ValueError, KeyError, RecursionError) as e:
            return [], "the labels of the night cannot be read (%s)" % (str(e)[:100] or type(e).__name__), []
        needs, problem, held, lost = [], None, [], 0
        for e in entries:
            if not isinstance(e, dict) or not isinstance(e.get("seg_beg"), str):
                lost += 1
                continue
            a = self.segs.get(launches.stem(e["seg_beg"]))
            b = self.segs.get(launches.stem(e["seg_end"])) if isinstance(e.get("seg_end"), str) else a
            if a is None and b is None:
                continue   # (a label of another launch)
            ka, kb = e.get("k_beg"), e.get("k_end", e.get("k_beg"))
            if a is None or b is None or a.why or b.why:
                problem = problem or "label %s is on a segment that is left alone, or of another launch" % e.get("id")
                continue
            if a.fis is None or b.fis is None:   # an end in a segment that is not read yet: looked at again later
                lo = min(a.first, b.first)   # (from the first frame its driver announced there, when no more is known)
                if a.fis is not None and type(ka) is int and 0 <= ka < len(a.fis) and a.first <= b.first:
                    lo = a.fis[ka]
                held.append([lo, 1 << 62])
                continue
            if type(ka) is not int or type(kb) is not int or not (0 <= ka < len(a.fis) and 0 <= kb < len(b.fis)) or b.fis[kb] < a.fis[ka]:
                problem = problem or "label %s names frames its segments do not hold" % e.get("id")
                continue
            needs.append((a.fis[ka], b.fis[kb], "label", {"label": e.get("id"), "class": e.get("class")}))
        if lost:
            self.once("%d label(s) of the night name no segment: they are not looked for" % lost)
        self.labels_sig, self.labels = sig, (needs, problem, held)
        return self.labels

    def _run(self, r, entry, session):
        """Reads on the logs of one run; returns what keep.states() takes for it."""
        if r.done is not None:
            return r.done
        state = entry.get("state")
        r.over = state != "running" or self.over
        span = session.span() if session else None
        blank = {"fis": [], "blind": [], "problem": None, "span": span, "tail": 0, "pending_from": None}
        if r.opts is None and not r.why_blind:
            try:
                r.opts = run_options(r.dir)[0]
            except OSError:
                self.waiting += 1
                return dict(blank, problem="its options cannot be read now")   # (asked again)
            if r.opts is None:
                if not r.over:
                    return dict(blank, pending_from=span[0] if span else None)   # (its command.txt is not written yet)
                r.why_blind = "its options cannot be read"
            elif not r.opts["trk_all"]:
                r.why_blind = "it was started without --trk-all"
            else:
                r.tracks = keep.RunTracks(r.opts["trk_ext_o"], r.opts["trk_meteor_max"])
        if not r.why_blind:
            rows = len(session.fis) if session and not session.broken else 0
            while r.logs.n < rows or r.over:   # (a log is read once its row is: the row is what names its frame)
                got = r.logs.next(r.over)
                if got is None:
                    break
                r.tracks.feed(*got)
            if r.logs.bad:
                r.why_blind = "its logs cannot be read: %s" % r.logs.bad
        if r.why_blind:
            if r.problem != r.why_blind:
                r.problem = r.why_blind
                self.journal(run=r.n, not_examined=r.why_blind)
                self.once("FMDT run %s: %s: none of its frames counts as examined" % (r.n, r.why_blind))
            if r.over:
                r.final, r.done, r.tracks, r.logs = True, blank, None, None
            return blank
        if r.logs.wait:
            self.waiting += 1
            return dict(blank, problem="its logs cannot be read now")   # (asked again: nothing is told meanwhile)
        if r.over:
            r.last = r.logs.last()
            if r.logs.bad or r.logs.wait:
                self.waiting += 1
                return dict(blank, problem="its logs cannot be read now")
            try:
                r.clean = state == "ended" and ended_by_itself(r.dir)
            except OSError:
                self.waiting += 1
                return dict(blank, problem="its output cannot be read now")
            r.tracks.close()
            r.final = True
        fed = r.logs.n
        m, problem = keep.check_run(session, fed, r.last if r.final else fed - 1, r.final)
        if problem and problem != r.problem:
            self.journal(run=r.n, problem=problem)
            self.once("FMDT run %s: %s: nothing can be told of its frames" % (r.n, problem))
        r.problem = problem
        if problem:
            got = dict(blank, problem=problem)
        else:
            for t in r.tracks.take():
                if t["f0"] < m:   # (a track that goes past the last frame both the logs and the index have stops there)
                    r.kept.append((session.fis[t["f0"]], session.fis[min(t["f1"], m - 1)], t["why"],
                                   {"run": r.n, "track": t["tid"], "why": t["why"]}))
            tail = 0 if (r.clean or not r.final) else min(m, self._tail())
            pend = session.fis[fed] if (not r.final and session is not None and fed < len(session.fis)) else None
            got = {"fis": session.fis[:m] if session else [], "blind": list(r.tracks.blind), "problem": None, "span": span,
                   "tail": tail, "pending_from": pend}
        if r.final:
            r.done, r.tracks, r.logs = got, None, None
        return got

    def _tail(self):
        return int(round(keep.CRASH_TAIL_S * self.fps))

    def _horizon(self, block):
        """The first Frame_Index a track still followed, a log still to come or a run that is killed may make
        needed (None: none can: every run is over). What is below it, less the margin, can no longer change."""
        h = None
        back = max(keep.WALK_BACK, self._tail())
        for r in self.runs.values():
            if r.final:
                continue
            session = block["sessions"].get(r.n) if block else None
            if session is None or not len(session.fis) or r.tracks is None:
                # a run that has read nothing yet: what it will read comes after the last row of the index
                x = block["last_fi"] + 1 if block and block["last_fi"] is not None else -1
            else:
                f = r.tracks.live_from()
                f = max(0, min(r.logs.n if f is None else f, r.logs.n) - back)
                x = session.fis[min(f, len(session.fis) - 1)]
            h = x if h is None else min(h, x)
        return h

    def _sources(self, a, b):
        """([(path of a segment, first place, how many)], the intervals of Frame_Index they are) of the stored
        frames whose Frame_Index is in [a, b]."""
        out, iv = [], []
        for stem in self.order:
            s = self.segs[stem]
            if s.fis is None or s.why or s.gone or s.fis[-1] < a or s.fis[0] > b:
                continue
            i, j = bisect.bisect_left(s.fis, a), bisect.bisect_right(s.fis, b)
            if j > i:
                out.append((s.fis[i], s.path, i, j - i))
                iv.extend(keep.ranges(s.fis[i:j]))
        return [x[1:] for x in sorted(out)], keep.merge(iv)

    def _write(self, e, a, b, final):
        """Writes frames [a, b] of what event `e` asks for; True when an event was written."""
        key = (a, b)
        if not self.over and time.monotonic() - self.failed.get(key, -1e9) < RETRY_S:
            return False
        src, iv = self._sources(a, b)
        if not src:
            return False
        about = {"why": e["why"], "needs": e["needs"][:200], "margin_s": self.margin_s, "mode": "meteors" if self.remove else "witness", "keeper": VERSION,
                 "whole": bool(final and a == e["first"] and b == e["last"])}
        try:
            self._room(src)
            sheet = events.write(self.ev, self.n, src, about=about, frame_bytes=self.fb)
            events.verify(self.ev, sheet["event"])
        except events.EventError as err:
            if key not in self.failed:
                self.journal(event_failed=[a, b], why=str(err)[:300])
                if "exist" in str(err):   # it may be there whole, from a turn whose check could not be done
                    again = self._known_events()
                    if again is not None:
                        self.have = keep.merge(self.have + again)
            self.failed[key] = time.monotonic()
            if len(self.failed) > 1000:
                self.failed.pop(next(iter(self.failed)))
            self.once("an event could not be written (frames %d to %d): %s" % (a, b, err))
            return False
        self.failed.pop(key, None)
        self.have = keep.merge(self.have + iv)
        self.evs[sheet["event"]] = iv
        self.journal(event=sheet["event"], first=sheet["first"], last=sheet["last"], frames=sheet["frames"], why=e["why"],
                     bytes=sheet["images"]["bytes"])
        self.flush()   # (its line at once: a keeper stopped later in this turn leaves no event without a line)
        if self.beat:
            self.beat()
        return True

    def _room(self, src):
        """EventError when the disk has not the room of this event and ROOM_LEFT more: an event is never started on a
        disk it would fill (the drivers leave room free for the events: their --min-free-gb). A disk that cannot tell
        its room is tried."""
        size = {s.path: s.bytes / max(1, s.frames) for s in self.segs.values() if s.path}
        need = sum(n * size.get(path, 0) for path, _, n in src)
        try:
            free = shutil.disk_usage(self.ev if os.path.isdir(self.ev) else self.folder).free
        except OSError:
            return
        if free < need + ROOM_LEFT:
            raise events.EventError("no room on the disk for it (%.1f MB to write)" % (need / 1e6))   # (the same words at each try)

    def orphan(self):
        """Whether the process that started this keeper (the night runner, which stops
        a keeper that removes when the driver ends) is gone: this keeper then removes nothing more. Never when no parent was given."""
        if self.parent is None:
            return False
        try:
            return os.getppid() != self.parent
        except OSError:
            return True

    def _take_away(self, s, need, labels):
        """Removes the images of segment s, which this turn found nothing against. None when they are gone, or why
        they stay. need: the Frame_Index of the launch that are to be kept; labels: what the labels asked for at this
        turn. In this order, and the first thing that is not as it must be ends it:
          1. nothing is written in this folder (read only): nothing is removed there either;
          2. each event that holds a frame of the segment reads back from the disk as its sheet says, and those events
             hold every frame of the segment that is to be kept;
          3. the labels of the night, read again, ask for what they asked;
          4. the file is the one that was read: a plain file of recording/, of the same size, with its .csv;
          5. the register says the segment existed (its line and the folders are on the disk);
          6. the labels did not change meanwhile; then the file of images is removed, and nothing else.
        A stop between 5 and 6 leaves the file and its line: the file wins, and a later turn does it all again."""
        if self.orphan():   # (said before anything is checked or written; asked again right before the file goes)
            return "the program that started this keeper is gone: nobody watches its key any more"
        mine = [[s.fis[0], s.fis[-1]]]
        try:
            for folder in (self.folder, self.paths.recording, self.ev):
                closed = host.refusal(folder)
                if closed:
                    return closed
            if os.path.islink(self.paths.recording) or os.path.islink(self.ev):
                return "recording/ or events/ is a link"
            held = []
            for name, iv in sorted(self.evs.items()):
                if keep.both(iv, mine):
                    events.verify(self.ev, name)
                    held.extend(iv)
            if keep.minus(keep.both(need, mine), keep.merge(held)):
                return "frames to keep that are in no event that reads back"
            gt = self._gt_sig()
            self.labels_sig = None
            if self._labels() != labels or labels[1]:
                return "the labels of the night changed during the turn"
            st, csv = os.lstat(s.path), os.path.join(self.paths.recording, s.stem + ".csv")
            if not stat.S_ISREG(st.st_mode) or os.path.dirname(s.path) != self.paths.recording or st.st_size != s.bytes \
                    or launches.stem(os.path.basename(s.path)) != s.stem or not stat.S_ISREG(os.lstat(csv).st_mode):
                return "not the plain file of recording/ that was read"
            fd = os.open(csv, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            line = {"segment": os.path.basename(s.path), "frames": s.frames, "launch": self.n, "first": s.fis[0], "last": s.fis[-1],
                    "bytes": s.bytes, "t": iso()}
            said = removed.read(self.paths.removed).get(s.stem) if os.path.exists(self.paths.removed) else None
            with open(self.paths.removed, "a+b") as f:
                size = f.seek(0, os.SEEK_END)
                cut = b""
                if size:   # (a line a stop cut: ended, so that this one is a line of its own)
                    f.seek(size - 1)
                    cut = b"" if f.read(1) == b"\n" else b"\n"
                if said is None or any(said[x] != line[x] for x in said):   # (a try that failed after its line: not written twice)
                    f.write(cut + (json.dumps(line) + "\n").encode())
                    f.flush()
                os.fsync(f.fileno())
            events._sync_dir(self.ev)
            events._sync_dir(self.paths.recording)
            if removed.read(self.paths.removed).get(s.stem, {}).get("frames") != s.frames:
                return "its line of the register does not read back"
            if self._gt_sig() != gt:
                return "the labels of the night changed during the turn"
            if self.stopping:   # (asked to stop during the checks: nothing goes after that)
                return "the keeper was asked to stop"
            if self.orphan():
                return "the program that started this keeper is gone: nobody watches its key any more"
            os.unlink(s.path)
        except (OSError, events.EventError) as e:
            return "it could not be removed safely (%s)" % (str(e)[:200] or type(e).__name__)
        try:
            events._sync_dir(self.paths.recording)
        except events.EventError:
            pass   # (gone all the same; a file that comes back after a power cut wins over its line)
        self.journal(segment=s.stem, removed=True, frames=s.frames, bytes=s.bytes)
        self.flush()
        s.gone, s.path = True, None
        return None

    def _gt_sig(self):
        try:
            st = os.stat(self.paths.gt_file)
            return (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            return None

    def _known_events(self):
        """The frames of this launch that are in an event already: the Frame_Index of the .csv of each event of
        events/ that reads back as its sheet says (and what a stop left there is removed: one keeper at a time works
        here). None when the folder cannot be listed."""
        have = []
        try:
            for n in events.clean(self.ev):
                self.journal(leftover_removed=n)
            for name in events.names(self.ev):
                m = events.NAME_RE.fullmatch(name)
                if int(m.group(2)) != self.n:
                    continue
                try:
                    sheet = events.verify(self.ev, name)
                    marks = events._rows(os.path.join(self.ev, name + ".csv"), sheet["frames"], True)[1]
                    self.evs[name] = keep.ranges([x[1] for x in marks])
                    have.extend(self.evs[name])
                except (events.EventError, OSError, ValueError, OverflowError) as e:
                    self.wrong.add(name)
                    self.journal(event_wrong=name, why=str(e)[:300])
                    self.once("event %s does not read back as its sheet says: %s" % (name, e))
        except events.EventError as e:
            self.once("the events of the camera cannot be listed: %s" % e)
            return None
        return keep.merge(have)

    # --- the second looks of FMDT -----------------------------------------------------------------------------------
    def _pass_files(self, p):
        """What the folder of a second look says of it: its job (the hole it was asked for) and its state."""
        try:
            with open(os.path.join(p.dir, "job.json"), "rb") as f:
                p.job = json.loads(f.read())
            about = p.job.get("about") if isinstance(p.job, dict) else None
            hole = about.get("hole") if isinstance(about, dict) else None
            if isinstance(hole, list) and len(hole) == 2 and all(type(x) is int for x in hole) and hole[0] <= hole[1]:
                p.hole = hole
        except (OSError, ValueError, RecursionError):
            p.job = None
        try:
            with open(os.path.join(p.dir, "state.json"), "rb") as f:
                st = json.loads(f.read())
        except (OSError, ValueError, RecursionError):
            st = None
        return st if isinstance(st, dict) else {}

    def _pass_over(self, p, rc=None):
        """A second look that runs no more (rc: how its program ended, None when it was not started by this keeper):
        what its state file says of it."""
        st = self._pass_files(p)
        state, why = st.get("state"), st.get("why")
        if p.job is None or p.hole is None:
            p.state, p.why, p.counts = "failed", "its job cannot be read", p.hole is not None
        elif state == "ended" and st.get("rc") == 0 and type(st.get("frames")) is int and st["frames"] == st.get("of") and rc in (None, 0):
            p.state, p.frames, p.counts = "ended", st["frames"], True
        elif state == "running" and rc is None:
            p.state, p.why = "left", "it was not ended when this keeper started"   # (its program may still run: left alone)
        elif not st and rc is None:
            p.state, p.why = "left", "it was never started"
        else:
            p.state = "failed"
            p.why = str(why or ("its program ended with code %s" % rc if st.get("state") != "ended" else "its state is not one of a passage that ended well"))[:300]
            p.counts = not p.why.startswith("stopped")   # (stopped with its keeper: asked again, it is no fault of the frames)

    def _find_passes(self, rec):
        """The second looks of this launch that are in the folder already (asked for by a keeper before this one).
        False when the folder cannot be listed now."""
        pre = "%s_c" % rec["launch"]
        try:
            names = os.listdir(self.paths.catchup)
        except (FileNotFoundError, NotADirectoryError):
            names = []
        except OSError:
            return False
        try:
            said = journal_passes(self.ev, self.n)
        except OSError:
            said = None   # (nothing is said twice for a journal that cannot be read now)
        self.passes = {}
        for name in names:
            tail = name[len(pre):] if name.startswith(pre) else ""
            if tail.isdigit() and str(int(tail)) == tail:
                p = self.passes[int(tail)] = _Pass(int(tail), os.path.join(self.paths.catchup, name))
                self._pass_over(p)
                p.tell = said is not None and p.k not in said   # (the keeper that asked for it ended before it could read it)
                if p.tell and p.state == "failed" and p.counts:   # (a try of its hole: what it may have frames given up for is said)
                    self._pass_said(p)
        return True

    def _expected(self, p):
        """The Frame_Index of the frames a second look was asked to give, in order, from the segments as this keeper
        read them: an array, None when one of its segments is not read yet (asked again), False when the job names
        what this launch has not."""
        out = array.array("q")
        try:
            for path, place, n in p.job["sources"]:
                s = self.segs.get(launches.stem(os.path.basename(path)))
                if s is None or s.why or type(place) is not int or type(n) is not int:   # (the name: the night may be read from another place since)
                    return False
                if s.fis is None:
                    return None
                if not (0 <= place and 1 <= n and place + n <= len(s.fis)):
                    return False
                out.extend(s.fis[place:place + n])
        except (TypeError, ValueError, KeyError, AttributeError):
            return False
        return out

    def _read_pass(self, p):
        """Reads a second look that went to its end: what keep.states() takes for it, or None (it failed after all,
        or what it needs cannot be read at this turn: self.waiting says which)."""
        if p.run is None:
            want = self._expected(p)
            if want is None:
                return self._pass_waits(p, "a segment of its frames cannot be read")
            try:
                blocks = keep.read_index(os.path.join(p.dir, "index.csv")) if want is not False else []
            except (FileNotFoundError, NotADirectoryError):
                blocks = []
            except OSError:
                return self._pass_waits(p, "its index cannot be read")
            session = blocks[0]["sessions"].get(1) if len(blocks) == 1 and list(blocks[0]["sessions"]) == [1] else None
            if want is False or session is None or session.broken or len(want) != p.frames or session.fis != want:
                p.state, p.why = "failed", "its index does not name the frames that were asked, in their order"
                self._pass_said(p)
                return None
            p.session, p.run = session, _Run("c%d" % p.k, p.dir)
        r, w = p.run, self.waiting
        got = self._run(r, {"state": "ended"}, p.session)
        if not r.final:
            self.waiting = w   # (it holds nothing back but itself: its frames stay a hole meanwhile)
            return self._pass_waits(p, "its logs cannot be read")
        if r.why_blind or r.problem:   # (said by _run; it must not turn frames a run of the launch examined into unknown ones)
            p.state, p.why, p.run, p.session = "failed", r.why_blind or r.problem, None, None
            self._pass_said(p)
            return None
        p.state = "read"
        self._pass_said(p)
        return got

    def _pass_waits(self, p, why):
        """A second look that ended and cannot be read at this turn: asked again, CATCHUP_WAITS turns at most. The rest
        of the launch is not held back: its frames stay a hole meanwhile."""
        p.waits += 1
        if p.waits > CATCHUP_WAITS:
            p.state, p.why, p.run, p.session = "failed", why, None, None
            self._pass_said(p)
        return None

    def _pass_said(self, p):
        if p.state == "failed" and p.mine and p.t is None:
            p.t = time.monotonic()
        if p.mine or p.tell:
            p.tell = False
            self.journal(catchup=p.k, state=p.state, hole=p.hole, frames=p.frames, **({"why": p.why} if p.why else {}),
                         **({"kept": len(p.run.kept)} if p.state == "read" else {}))
        if p.state == "failed":
            self.once("second look %d of FMDT counts for nothing: %s" % (p.k, p.why))

    def _pack_pass(self, p):
        """The logs of a second look that is read or failed: packed beside it, as those of a run of the night are
        (one file instead of one per frame), verified, and only then removed. Tried once; never in the way."""
        p.packed = True
        try:
            with open(os.path.join(p.dir, "log_path.txt")) as f:
                folder = f.read().strip()
            dst = os.path.join(p.dir, logz.NAME)
            if not folder or not os.path.isdir(folder) or os.path.lexists(dst) or host.refusal(p.dir) or host.refusal(folder):
                return
            frames = logz.pack(folder, dst)[0]
            seen = {}
            if logz.verify(dst, folder, seen) != frames:
                raise logz.LogzError("it does not read back as the files it was made from")
            logz.durable(dst)
            logz.remove_logs(folder, seen, run=os.path.basename(p.dir))
        except (OSError, logz.LogzError, ValueError) as e:
            self.once("the logs of second look %d of FMDT are not packed: %s" % (p.k, str(e)[:200] or type(e).__name__))

    def progress(self):
        """How far the second look that runs is (the frames its state file says it gave), None when none runs."""
        if self.child is None:
            return None
        return self._pass_files(self.child[1]).get("frames")

    def stop_pass(self):
        """The second look that runs is asked to stop (this keeper ends). It writes its own state, and ends by itself
        once this keeper is gone when it is not waited for long enough."""
        c, self.child = self.child, None
        if c is None:
            return
        proc, p = c
        try:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(CATCHUP_STOP_S)
        except (OSError, subprocess.TimeoutExpired):
            pass
        p.state, p.why = "left", "stopped with its keeper"

    def _passes(self, rec):
        """The second looks so far: ([what keep.states() takes of those that are read], [what their tracks ask to
        keep]); the one that runs is asked how it does, and one whose logs wait is packed."""
        if self.passes is None and not self._find_passes(rec):
            self.waiting += 1
            return [], []
        if self.child is not None:
            proc, p = self.child
            rc = proc.poll()
            if rc is not None:
                self.child = None
                self._pass_over(p, rc)
                if p.state != "ended":
                    self._pass_said(p)
        states, needs = [], []
        for k in sorted(self.passes):
            p = self.passes[k]
            if p.state == "ended":
                self._read_pass(p)
            if p.state == "read":
                states.append(p.run.done)
                needs.extend(p.run.kept)
        if not self.waiting and not self.stopping:
            for p in self.passes.values():
                if p.state in ("read", "failed") and not p.packed:
                    self._pack_pass(p)
                    break   # (one a turn)
        return states, needs

    def _job(self, rec):
        """(what every second look of this launch is asked with, None, False) or (None, why none can be asked, whether
        none ever can: False when a disk could not tell at this turn): the frames
        as the driver of the launch gave them to FMDT (its session file), FMDT as the last run of the launch that
        says it was started (launches.FMDT_ARGS), its logs beside those of that run."""
        j = self.session or {}
        try:
            w, h = int(str(j.get("width")).split()[0]), int(str(j.get("height")).split()[0])
        except (ValueError, IndexError):
            return None, "the driver of the launch did not say the size of its frames", True
        fmt, shift, black = j.get("pixel_format"), j.get("fmdt_shift"), j.get("fmdt_black")
        if fmt == "Mono8" and shift == -1:
            shift = 0
        if type(shift) is not int or not 0 <= shift <= 8 or (black != "auto" and type(black) is not int):
            return None, "the driver of the launch did not say how it made the frames of FMDT (its shift to 8 bits, its black level)", True
        job = {"version": 1, "launch": self.n, "width": w, "height": h, "pixel_format": fmt, "fps": self.fps, "shift": shift, "black": black}
        for key, name in (("black_period", "fmdt_black_period_s"), ("black_offset", "fmdt_black_offset"), ("black_sigma", "fmdt_black_sigma"),
                          ("black_noise_free", "fmdt_black_noise_free")):
            if type(j.get(name)) in (int, float):
                job[key] = j[name]
        for fm in reversed(rec.get("fmdt") or []):
            n = fm.get("run") if isinstance(fm, dict) else None
            if type(n) is not int:
                continue
            d = os.path.join(self.paths.runs, "%s_run_%d" % (rec["launch"], n))
            try:
                with open(os.path.join(d, launches.FMDT_ARGS), "rb") as f:
                    args = json.loads(f.read())
                with open(os.path.join(d, "log_path.txt")) as f:
                    logs = f.read().strip()
            except FileNotFoundError:
                continue
            except OSError as e:
                return None, "what a run of FMDT was started with cannot be read now (%s)" % (str(e)[:100] or type(e).__name__), False
            except (ValueError, RecursionError):
                continue
            cmd = args.get("fmdt") if isinstance(args, dict) and args.get("version") == 1 else None
            if isinstance(cmd, list) and cmd and all(isinstance(x, str) and x for x in cmd) and os.path.isabs(logs) and os.path.basename(logs) == "log":
                return dict(job, fmdt=cmd, logs=os.path.dirname(os.path.dirname(logs))), None, False
        # (while the launch goes on a run may still be started, and say it)
        return None, "no run of FMDT of the launch says what it was started with (%s)" % launches.FMDT_ARGS, bool(self.over)

    def _start_pass(self, rec, a, b, margin):
        """Asks for a second look at the frames a..b (a hole, or its first part) with the margin around them. None
        when it is started, else why it is not."""
        closed = host.refusal(self.folder)
        if closed:
            return closed
        job, why, never = self._job(rec)
        self.no_pass = why if job is None and never else None   # (asked at each try: a run started since may say it)
        if job is None:
            return why
        src = self._sources(a - margin, b + margin)[0]
        if not src:
            return "none of its frames is in a segment any more"
        k = max(self.passes, default=0) + 1
        if k > CATCHUP_PASSES:
            self.no_pass = "%d second looks were asked for this launch already" % CATCHUP_PASSES
            return self.no_pass
        name = "%s_c%d" % (rec["launch"], k)
        p = _Pass(k, os.path.join(self.paths.catchup, name))
        p.hole, p.mine, p.counts = [a, b], True, True
        job.update(sources=[[path, place, n] for path, place, n in src], logs=os.path.join(job["logs"], name),
                   about={"hole": [a, b], "margin": margin, "keeper": VERSION})
        try:
            if not os.path.isdir(os.path.dirname(self.paths.catchup)):
                return "no folder %s" % os.path.dirname(self.paths.catchup)   # (never its parents: a disk that is gone is not made again)
            if not os.path.isdir(self.paths.catchup):
                os.mkdir(self.paths.catchup)
            os.mkdir(p.dir)
            self.passes[k] = p   # (its number is taken, whatever comes next)
            p.state, p.why = "failed", "it could not be started"
            tmp = os.path.join(p.dir, "job.json.tmp")
            with open(tmp, "w") as f:
                json.dump(job, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, os.path.join(p.dir, "job.json"))
            p.job = job
            out = self.child_out if self.child_out is not None else subprocess.DEVNULL
            proc = subprocess.Popen(self.catchup + [p.dir, "--with-parent", str(os.getpid())], stdin=subprocess.DEVNULL, stdout=out, stderr=out)
        except OSError as e:
            if k in self.passes:
                p.t = time.monotonic()
            return "it cannot be started (%s)" % (str(e)[:200] or type(e).__name__)
        p.state, p.why, self.child = "running", None, (proc, p)
        self.journal(catchup=k, state="started", hole=[a, b], frames=sum(x[2] for x in src))
        self.once("second look %d of FMDT: frames %d to %d, which it did not look at" % (k, a, b))
        return None

    def _dead(self):
        """The Frame_Index CATCHUP_TRIES second looks were asked for and did not make examined (they failed, or were read
        and left them as they were): no further one is asked for them. Only the second looks started with the FMDT
        one would be started with now (self.fmdt_now): after FMDT was started again with other options, the frames
        get their tries again."""
        pts = []
        for p in self.passes.values():
            if self.fmdt_now is not None and isinstance(p.job, dict) and p.job.get("fmdt") != self.fmdt_now:
                continue
            if p.hole and ((p.counts and p.state == "failed") or p.state == "read"):
                pts += [(p.hole[0], 1), (p.hole[1] + 1, -1)]
        out, n, start = [], 0, None
        for x, d in sorted(pts):
            n += d
            if n >= CATCHUP_TRIES and start is None:
                start = x
            elif n < CATCHUP_TRIES and start is not None:
                if x - 1 >= start:
                    out.append([start, x - 1])
                start = None
        return keep.merge(out)

    def _unlooked(self, rec, long_, detection, over, edge, lap, whole, mark, cuts):
        """The long holes of this turn without what leaves the buffer without FMDT having looked at it: those frames
        hold their segments back no longer (they go, with a line in the journal, written before: never silent). Only
        where the images of this launch are removed, and never while FMDT is stopped on purpose. A frame of a long
        hole is given up when
          - no second look can read it (CATCHUP_TRIES did not, or none can ever be asked for this launch), once it left
            the buffer or the launch is over; while the launch goes on, not what was recorded while FMDT was stopped
            on purpose (an FMDT that fails now says nothing of those frames: they wait for one that runs);
          - or, while the launch goes on, it left the buffer (FMDT was away longer than the buffer holds, or the second
            looks do not keep up) and was not recorded while FMDT was stopped on purpose (those wait for their second
            look, as does what is left when the launch ends: nothing fills the disk any more).
        Never the frames of a second look that runs or is still to read. edge: the last Frame_Index known; whole(hole):
        whether a hole grows no more; mark: the last Frame_Index FMDT gave a row for; cuts: the last Frame_Index of each
        segment (what left the buffer is told by whole segments: a line of the journal for each, not for each turn)."""
        paused = detection == "paused" and not over
        if paused and self.stop_from is None:
            self.stop_from = 0 if mark is None else mark + 1   # the first frame FMDT did not get
        if self.stop_from is not None:
            # every frame from there waits for its second look, those of the segment that is still open too, until
            # FMDT gives a row again (or is given up for good, or the launch is over: the stop ends there)
            last = max([x for x in (edge, mark) if x is not None], default=None)
            if last is not None and last >= self.stop_from:
                self.spared = keep.merge(self.spared + [[self.stop_from, last]])
            if not paused and (over or detection in ("given_up", "off") or (mark is not None and mark >= self.stop_from)):
                self.stop_from = None
        for a, b in long_:
            # a hole that holds or touches what was spared is the hole of that stop: all of it once it grows no more,
            # and at any time what comes before the stop (the last frames of the run that was stopped)
            t = keep.both([[a - 1, b + 1]], self.spared)
            if t:
                self.spared = keep.merge(self.spared + [[a, b if whole([a, b]) else min(b, t[-1][1])]])
        n = keep.count(self.spared)
        if n != self.spared_told[0] and (not paused or time.monotonic() - self.spared_told[1] >= SPARED_S):
            self.journal(spared=[list(x) for x in self.spared[-SPARED_MAX:]])
            self.spared_told = (n, time.monotonic())
        goes = self.remove and rec.get("mode") == launches.METEORS and (self.drain if over else self.live)
        if not goes or paused or edge is None or self.stopping:
            return keep.minus(long_, self.lost)
        out = edge - int(math.ceil(self.buffer_s * self.fps)) - 1
        old = [[-1, max([c for c in cuts if c <= out], default=-1)]]   # (the segments the buffer holds no more)
        busy = keep.merge([[p.hole[0] - lap, p.hole[1] + lap] for p in self.passes.values() if p.hole and p.state in ("running", "ended")])
        # (the FMDT of now could not be read at this turn: the tries cannot be told from those of another FMDT)
        dead = [] if self.fmdt_now is None else self._dead()
        new = []
        for a, b in keep.minus(long_, self.lost):
            never = [[a, b]] if self.no_pass else keep.both([[a, b]], dead)   # nothing will read them
            new += never if over else keep.minus(keep.both(never, old), self.spared)
            if not over:   # (once the launch is over nothing presses: what is left gets its second look)
                new += keep.minus(keep.both([[a, b]], old), self.spared)
        new = keep.minus(keep.merge(new), busy)
        if new:
            why = self.no_pass or "FMDT did not look at them, and no second look read them before they left the buffer"
            mine = [dict({"t": iso(), "launch": self.n}, unanalysed=[a, b], why=why) for a, b in new]
            self.lines += mine
            self.flush()
            if self.lines:   # (the journal cannot be written now: nothing is given up that it does not say)
                self.lines = [x for x in self.lines if not any(x is y for y in mine)]
                return keep.minus(long_, self.lost)
            self.say("frames %d to %d leave the buffer without having been looked at by FMDT (%s)" % (new[0][0], new[-1][1], why))
            self.lost = keep.merge(self.lost + new)
        return keep.minus(long_, self.lost)

    def _catch_up(self, rec, long_, ready, margin):
        """Asks for the next second look when none runs. Returns how many things are still to come of the second
        looks: the one that runs, those to read, the long holes that may still be asked."""
        left = (1 if self.child is not None else 0) + sum(1 for p in self.passes.values() if p.state == "ended")
        chunk = max(1, int(round(CATCHUP_MAX_S * self.fps)))
        dead = self._dead()
        for a, b in keep.both(long_, dead):
            self.once("the hole FMDT did not look at from frame %d: %d second looks did not read it" % (a, CATCHUP_TRIES))
        # (what was recorded while FMDT was stopped on purpose can wait: the other holes leave the buffer first)
        todo = keep.minus(long_, dead)
        # while the launch goes on, a second look at frames that can wait is short: the slot is soon free for a hole
        # that cannot (it leaves the buffer)
        short = chunk if self.over else max(1, min(chunk, max(int(self.buffer_s * self.fps / 4), int(CATCHUP_SHORT_S * self.fps))))
        for a, b, n in [(a, b, chunk) for a, b in keep.minus(todo, self.spared)] + [(a, b, short) for a, b in keep.both(todo, self.spared)]:
            left += 1
            end = min(b, a + n - 1)
            mine = [p for p in self.passes.values() if p.hole and p.hole[0] <= end and p.hole[1] >= a]
            if any(p.state == "ended" for p in mine):
                continue   # (one went to its end for it and is not read yet)
            now = time.monotonic()
            if self.pass_wait is not None and now - self.pass_wait < CATCHUP_AGAIN_S:
                continue
            if any(p.t is not None and now - p.t < CATCHUP_AGAIN_S for p in mine):
                continue   # (it failed a moment ago: not twice within seconds, for a cause that may pass)
            if self.child is None and not self.stopping and ready(a, b):
                had = len(self.passes)
                why = self._start_pass(rec, a, end, margin)
                if why:
                    self.once("no second look of FMDT: %s" % why)
                    if len(self.passes) == had:
                        if self.no_pass:   # (none can be asked for this launch, ever: nothing is waited for)
                            return 0
                        self.pass_wait = time.monotonic()   # (a cause that may pass: asked again later)
                        break
        return left

    # --- one turn -------------------------------------------------------------------------------------------------
    def step(self):
        try:
            return self._step()
        finally:
            self.flush()

    def _step(self):
        out = {"launch": self.n, "ok": False, "over": False, "events": 0, "segments": len(self.order), "would_remove": 0,
               "kept_back": 0, "refused": 0, "missing": 0, "unread": 0}   # refused: nothing against them, and not removed
        if self.have is None:   # (before the launches are read: it takes time, and what is read must be of one moment)
            self.have = self._known_events()
            if self.have is None:
                out.update(why="the events of the camera cannot be listed", hopeless=True)
                return out
        if self.lost is None:
            try:
                self.lost, self.spared = journal_frames(self.ev, self.n)
            except OSError as e:
                out.update(why="the journal of the keeper cannot be read now (%s)" % (str(e)[:100] or type(e).__name__))
                return out
            self.spared_told = (keep.count(self.spared), 0.0)   # (the first frames of a stop are written at once)
        self.told.refresh()
        entry = next((e for e in self.told.list if e["n"] == self.n), None)
        if entry is None:
            out.update(why="no record of launch %d" % self.n, hopeless=True)
            self.once("%s: the keeper does nothing" % out["why"])
            return out
        rec = entry["record"]
        later = [e["record"] for e in self.told.list if e["n"] > self.n and not e["record"].get("unreadable")]
        # the launch is over: its record is closed, or its driver is gone (nothing left of its session, or the machine
        # restarted) and either another launch came after it or enough time passed (the night runner, which waits
        # for FMDT, died with it). A driver that may still live is never over, whatever came after it.
        gone = launches.driver_over(rec, self.boot) is True
        if gone and self.gone_since is None:
            self.gone_since = time.monotonic()
        reboot = bool(gone and self.boot and self.boot != "?" and rec.get("boot_id") and rec["boot_id"] != self.boot)
        self.over = bool(rec.get("closed") or (gone and (later or reboot or time.monotonic() - self.gone_since >= self.grace_s)))
        over = out["over"] = self.over
        if not entry.get("proven"):
            out.update(why="launch %d: %s" % (self.n, entry.get("why") or "nothing proves which segments it wrote"), hopeless=True)
            self.once("%s: the keeper does nothing" % out["why"])
            return out
        if self.fps is None:
            self._geometry(rec, later)
        if self.fps is None:
            out.update(why="the driver of the launch has not said the rate of its frames", hopeless=over)
            if over:
                self.once("launch %d: no session file of its driver says the rate of its frames: the keeper does nothing" % self.n)
            return out
        if self.follow is None:
            self.follow = keep.Follow(self.paths.fmdt_index, rec.get("index_size"))
        if not self.follow.read(later[0].get("index_size") if later else None) and not self.follow.problem:
            out.update(why="the index of FMDT cannot be read now", hopeless=over)
            return out
        block = self.follow.block
        margin = max(0, int(round(self.margin_s * self.fps)))
        # around a long hole a second look may be asked for: that much stays, and is given to it, whatever the margin (with
        # none, an object across the edge of the hole would be cut in two halves FMDT names in neither look)
        lap = margin if self.catchup is None else max(margin, int(math.ceil(CATCHUP_LAP_S * self.fps)))

        # 1. the segments
        for stem, first in entry["segments"]:
            stem = launches.stem(stem)
            if stem not in self.segs:
                self.segs[stem] = _Seg(stem, first)
                self.order.append(stem)
        for i, stem in enumerate(self.order):
            s = self.segs[stem]
            if s.fis is None and s.why is None and (over or i < len(self.order) - 1):
                self._segment(s, block)
                if s.why:
                    self.journal(segment=stem, left_alone=s.why, would_remove=False)
                    self.once("segment %s is left alone: %s" % (stem, s.why))
        self._compare(block)
        unread = [i for i, x in enumerate(self.order) if self.segs[x].fis is None and self.segs[x].why is None
                  and (over or i < len(self.order) - 1)]
        alone = [i for i, x in enumerate(self.order) if self.segs[x].why]   # (what they hold is not known either)
        near = {self.order[j] for i in unread + alone for j in (i - 1, i + 1) if 0 <= j < len(self.order)}
        out["unread"] = len(unread)
        good = [self.segs[x] for x in self.order if self.segs[x].fis is not None and self.segs[x].why is None and not self.segs[x].gone]
        gone = out["removed"] = sum(1 for s in self.segs.values() if s.gone and not s.why)
        out["events_wrong"] = len(self.wrong)   # (what such an event held of a segment that went is lost: never silent)
        stored = keep.merge([r for s in good for r in keep.ranges(s.fis)])
        out["segments"] = len(self.order)

        # 2. the runs of FMDT
        if self.follow.problem:
            out.update(why=self.follow.problem, hopeless=True)
            if out["why"] not in self.notes:
                self.journal(problem=out["why"])
            self.once(out["why"])
            return out
        states_in, self.waiting = [], 0
        for fm in rec.get("fmdt") or []:
            n = fm.get("run") if isinstance(fm, dict) else None
            if type(n) is not int or fm.get("state") == "not started":
                continue
            if n not in self.runs:
                self.runs[n] = _Run(n, os.path.join(self.paths.runs, "%s_run_%d" % (rec["launch"], n)))
            states_in.append(self._run(self.runs[n], fm, block["sessions"].get(n) if block else None))
        if self.waiting:   # nothing is written nor judged from what a disk could not tell at this turn: asked again
            out.update(why="the logs of a run of FMDT cannot be read now", hopeless=over, unread=out["unread"] + self.waiting)
            self.once("launch %d: %s: asked again" % (self.n, out["why"]))
            return out
        for n in (block["sessions"] if block else ()):   # a session that is the run of no record: nothing is known of it
            if n not in self.runs:
                states_in.append({"fis": [], "blind": [], "problem": "no run %d in the record of the launch" % n,
                                  "span": block["sessions"][n].span(), "tail": 0, "pending_from": None})
        caught = []
        if self.catchup is not None:   # the second looks of FMDT: read as runs of the launch, once they went to their end
            more, caught = self._passes(rec)
            if self.waiting:
                out.update(why="a second look of FMDT cannot be read now", hopeless=over, unread=out["unread"] + self.waiting)
                self.once("launch %d: %s: asked again" % (self.n, out["why"]))
                return out
            states_in += more
        detection = (rec.get("detection") or {}).get("state") if isinstance(rec.get("detection"), dict) else None
        absent = over or (detection in ("off", "given_up") and all(r.final for r in self.runs.values()))
        st = keep.states(stored, states_in, absent, block["last_fi"] if block else None)
        short, long_ = keep.split_holes(st[keep.UNEXAMINED], max(0, int(round(self.hole_s * self.fps))))
        horizon = None if absent else self._horizon(block)
        if not absent and st[keep.PENDING]:
            edge = st[keep.PENDING][0][0]
            horizon = edge if horizon is None else min(horizon, edge)
        if not over and stored:   # the driver goes on: what comes after the last closed segment is still open
            horizon = stored[-1][1] + 1 if horizon is None else min(horizon, stored[-1][1] + 1)
        # a hole is whole once the stored frame after it is decided, or nothing more will be examined
        ends = [x[1] for x in stored]

        def whole(h):
            k = bisect.bisect_left(ends, h[1])
            nxt = h[1] + 1 if k < len(stored) and h[1] < stored[k][1] else (stored[k + 1][0] if k + 1 < len(stored) else None)
            return nxt is not None and not _inside(st[keep.PENDING], nxt) and (horizon is None or nxt < horizon)
        settled, growing = [], []
        for h in short:
            (settled if absent or whole(h) else growing).append(h)
        growing = keep.merge([[a - margin, b + margin] for a, b in growing])
        if detection == "paused" and not over:
            out["paused"] = True
        if self.catchup is not None:
            edge = max([x[1] for x in stored] + ([block["last_fi"]] if block and block["last_fi"] is not None else []), default=None)
            if any(p.state == "failed" for p in self.passes.values()):   # (asked only then: it reads files)
                job = self._job(rec)[0]
                self.fmdt_now = job["fmdt"] if job else self.fmdt_now
            long_ = self._unlooked(rec, long_, detection, over, edge, lap, whole, block["last_fi"] if block else None, [s.fis[-1] for s in good])
            out["unanalysed"] = keep.count(self.lost)
            # a long hole is given to a second look once it is whole; while FMDT is away for good and the driver goes
            # on, the hole at the end grows with each segment: its first part is given once it is long enough
            chunk = max(1, int(round(CATCHUP_MAX_S * self.fps)))
            out["catching"] = self._catch_up(rec, long_, lambda a, b: over or whole([a, b]) or (absent and b - a + 1 >= min(chunk, max(1, int(self.buffer_s * self.fps / 2)))), lap)
            out["caught"] = sum(1 for p in self.passes.values() if p.state == "read")

        # 3. the events
        labels, labels_problem, held_in = self._labels()
        held = keep.merge([[a - margin, b] for a, b in held_in])
        needs = [k for r in self.runs.values() for k in r.kept] + caught
        needs += [(a, b, "not analysed", {"hole": [a, b]}) for a, b in settled]
        needs += labels
        limit = None if horizon is None else horizon - margin - 1   # the last Frame_Index whose fate cannot change
        chunk = max(1, int(round(EVENT_MAX_S * self.fps)))
        wanted = []   # [first, last] of every frame that is to be kept, as far as it is settled
        for e in keep.events(needs, margin, stored):
            final = limit is None or e["last"] < limit
            last = e["last"] if final else min(e["last"], limit)
            if last < e["first"]:
                continue
            wanted.append([e["first"], last])
            if not final and last - e["first"] + 1 < chunk:
                continue   # (it may still grow: written when it is whole, or by pieces once it is long)
            for a, b in keep.minus(keep.both([[e["first"], last]], stored), self.have):
                while a <= b and not self.stopping:
                    c = b if final else min(b, a + chunk - 1)
                    if not final and c - a + 1 < chunk:
                        break
                    if self._write(e, a, c, final):
                        out["events"] += 1
                    a = c + 1

        # 4. each closed segment: would its images go?
        last_fi = max([s.fis[-1] for s in good] + ([block["last_fi"]] if block and block["last_fi"] is not None else []), default=None)
        need_iv = keep.both(keep.merge(wanted), stored)
        # what was not looked at may hold a meteor that is found later (a second look, a person): its margin stays too
        unknown = keep.merge([[a - margin, b + margin] for a, b in st[keep.UNKNOWN]])
        long_m = keep.merge([[a - lap, b + lap] for a, b in long_])
        out["missing"] = keep.count(keep.minus(need_iv, self.have))
        for s in good:
            mine = [[s.fis[0], s.fis[-1]]]
            why = []
            if keep.both(unknown, mine):
                why.append("frames of which nothing can be told, or next to them")
            if keep.both(st[keep.PENDING], mine) or (limit is not None and s.fis[-1] > limit):
                why.append("frames not decided yet")
            if keep.both(long_m, mine):
                why.append("a long hole FMDT did not look at, or next to one")
            if keep.both(growing, mine):
                why.append("a hole that is not whole yet")
            if keep.minus(keep.both(need_iv, mine), self.have):
                why.append("frames to keep that are in no event yet")
            if labels_problem:
                why.append(labels_problem)
            if keep.both(held, mine):
                why.append("a label in a segment that is not closed yet")
            if s.stem in near:
                why.append("next to a segment that is left alone or cannot be read now")
            if not over and (last_fi is None or last_fi - s.fis[-1] <= self.buffer_s * self.fps):
                why.append("still in the buffer")
            try:
                if not stat.S_ISREG(os.lstat(s.path).st_mode) or os.path.dirname(s.path) != self.paths.recording:
                    why.append("not a plain file of recording/")
            except OSError:
                why.append("its file of images is not there any more")
            refused = False
            if not why and self.remove and rec.get("mode") == launches.METEORS and (self.drain if over else self.live) and not self.stopping:
                if s.refused and time.monotonic() - s.refused[0] < RETRY_S:
                    why.append(s.refused[1])   # (tried again later: each try reads its events again)
                    out["refused"] += 1
                    out.setdefault("refused_why", s.refused[1])
                else:
                    stays = self._take_away(s, need_iv, (labels, labels_problem, held_in))
                    if stays is None:
                        out["removed"] += 1
                        continue
                    s.refused, refused = (time.monotonic(), stays), True
                    out["refused"] += 1
                    out.setdefault("refused_why", stays)
                    why.append(stays)
                    self.once("segment %s is not removed: %s" % (s.stem, stays))
            elif (labels_problem and why == [labels_problem] and over and self.drain and self.remove
                  and rec.get("mode") == launches.METEORS):
                # the labels alone hold it back, and they cannot be told now: not "nothing is left to remove"
                out["refused"] += 1
                out.setdefault("refused_why", labels_problem)
            verdict = tuple(why)
            out["would_remove" if not why else "kept_back"] += 1
            if verdict != s.said and (not why or over or refused or s.said == ()):
                s.said = verdict
                self.journal(segment=s.stem, would_remove=not why, why_not=list(why), frames=s.frames, bytes=s.bytes)
        out["kept_back"] += len(self.order) - len(good) - gone
        if self.stopping:
            out["stopped"] = True
        out.update(ok=True, frames={k: keep.count(v) for k, v in st.items()}, kept_frames=keep.count(self.have),
                   holes_short=len(short), holes_long=len(long_), runs=len(self.runs), horizon=horizon)
        return out


def journal_frames(ev, n):
    """(lost, spared) of launch n, as the journal of its keepers says them: the Frame_Index given up without FMDT having
    looked at them, and those recorded while FMDT was stopped on purpose. No journal: none. OSError when it cannot be
    read."""
    lost, spared = [], []
    try:
        f = open(os.path.join(ev, JOURNAL), "rb")
    except FileNotFoundError:
        return [], []
    with f:
        for line in f:
            if b'"unanalysed"' not in line and b'"spared"' not in line:
                continue
            try:
                x = json.loads(line)
            except ValueError:
                continue
            if not isinstance(x, dict) or x.get("launch") != n:
                continue
            u, s = x.get("unanalysed"), x.get("spared")
            ok = lambda v: isinstance(v, list) and len(v) == 2 and all(type(y) is int for y in v) and v[0] <= v[1]   # noqa: E731
            if ok(u):
                lost.append(u)
            if isinstance(s, list):
                spared += [v for v in s if ok(v)]
    return keep.merge(lost), keep.merge(spared)


def journal_passes(ev, n):
    """The second looks of launch n the journal has a "read" or a "failed" line of. OSError when it cannot be read."""
    out = set()
    try:
        f = open(os.path.join(ev, JOURNAL), "rb")
    except FileNotFoundError:
        return out
    with f:
        for line in f:
            if b'"catchup"' not in line:
                continue
            try:
                x = json.loads(line)
            except ValueError:
                continue
            if isinstance(x, dict) and x.get("launch") == n and x.get("state") in ("read", "failed") and type(x.get("catchup")) is int:
                out.add(x["catchup"])
    return out


def journal_facts(ev):
    """What the journal of the keepers of a night says of its launches: (done, drained, own), each by launch number.
    done: its LAST "ended" line says ok, over, nothing missing, nothing unread and no why. drained: that last keeper
    also removed what was left of the buffer (--mode meteors --drain), and no segment it had nothing against was
    refused to it (the labels changed during its turn: its images are still there). own: [margin_s, hole_s, buffer_s] its own
    keepers were started with; of several, what keeps the most: the widest margin and buffer, the SHORTEST hole (a
    longer hole than that keeps its segments whole; a keeper run by hand since, with other values, takes nothing
    away). OSError when the journal cannot be read."""
    done, drained, cur, own = {}, {}, {}, {}
    with open(os.path.join(ev, JOURNAL), "rb") as f:
        for line in f:
            try:
                x = json.loads(line)
            except ValueError:
                continue
            if not isinstance(x, dict) or type(x.get("launch")) is not int:
                continue
            if x.get("keeper") == "started":
                cur[x["launch"]] = x.get("mode") == "meteors" and x.get("drain") is True
                v = [x.get(y) for y in ("margin_s", "hole_s", "buffer_s")]
                if not x.get("after") and all(type(y) in (int, float) and 0 <= y < 1e7 for y in v):
                    was = own.get(x["launch"])
                    own[x["launch"]] = [max(was[0], v[0]), min(was[1], v[1]), max(was[2], v[2])] if was else v
            elif x.get("keeper") == "ended":
                done[x["launch"]] = bool(x.get("ok") and x.get("over") and not x.get("why") and not x.get("missing")
                                         and not x.get("unread"))
                # (a segment it could not remove this time still holds its images: what is left is not removed yet)
                # (nor one it was stopped before removing: would_remove, which a turn that removes brings to 0)
                drained[x["launch"]] = (done[x["launch"]] and bool(cur.get(x["launch"])) and not x.get("refused")
                                        and not x.get("would_remove"))
    return done, drained, own


def main(argv=None):
    """The program: tools/keeper.py calls it, once the folders that are read only on this machine are known."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="the folder of a camera (layout 2 or 3)")
    ap.add_argument("--launch", type=int, required=True, help="the number of the launch to follow (acquisition/launch_<n>.json)")
    ap.add_argument("--margin", type=float, default=2.0, help="seconds kept before and after a meteor (default 2)")
    ap.add_argument("--hole", type=float, default=30.0, help="a hole FMDT did not look at is kept as it is up to that many seconds (default 30)")
    ap.add_argument("--buffer", type=float, default=360.0, help="seconds of frames the buffer holds (default 360)")
    ap.add_argument("--every", type=float, default=5.0, help="seconds between two turns (default 5)")
    ap.add_argument("--once", action="store_true", help="one turn, then end")
    ap.add_argument("--mode", choices=("witness", launches.METEORS), default="witness",
                    help="witness (default): nothing is removed. meteors: the images of the segments that can go are removed, "
                         "for a launch whose record says that mode")
    ap.add_argument("--drain", action="store_true", help="mode meteors: also once the launch is over (default: what is left then is kept)")
    ap.add_argument("--with-parent", type=int, metavar="PID", help="mode meteors: nothing goes once this keeper is no more the child of "
                    "that process (the night runner that started it)")
    ap.add_argument("--catchup", action="store_true", help="a long hole FMDT did not look at is given to a second look of FMDT "
                    "(tools/catchup.py, at a low priority, one at a time), and what it finds is kept as what a run of the launch finds")
    ap.add_argument("--boot", help="the boot of the machine, as the night runner notes it (to tell that a driver is over)")
    ap.add_argument("--grace", type=float, default=GRACE_S, help=argparse.SUPPRESS)
    ap.add_argument("--give-up", type=float, default=0, help="end after that many seconds if the launch is still not over (default: never)")
    a = ap.parse_args(argv)
    say = lambda text: (sys.stderr.write("[%s] keeper: %s\n" % (iso(), text)), sys.stderr.flush())
    for v in (a.margin, a.hole, a.buffer, a.every):
        if not 0 <= v < 1e6:
            ap.error("a duration is not a number of seconds")
    boot = a.boot
    if not boot:
        try:
            with open("/proc/sys/kernel/random/boot_id") as f:
                boot = f.read().strip()
        except OSError:
            pass
    rm = a.mode == launches.METEORS
    k = Keeper(os.path.abspath(a.folder), a.launch, a.margin, a.hole, a.buffer, say=say, boot=boot, grace_s=a.grace, remove=rm, drain=a.drain,
               parent=a.with_parent)
    if a.catchup:
        k.catchup, k.child_out = [sys.executable, "-B", CATCHUP_TOOL], sys.stderr
    if not os.path.isdir(k.paths.acquisition):
        say("%s is not the folder of a camera (no %s in it)" % (k.folder, os.path.basename(k.paths.acquisition)))
        return 3
    try:
        events._refuse_read_only(k.ev)
        if not os.path.isdir(k.ev):
            os.mkdir(k.ev)
        import fcntl
        lock = os.open(os.path.join(k.ev, LOCK), os.O_RDWR | os.O_CREAT, 0o644)
        tries = LOCK_WAIT_S if a.give_up else 0   # the last turn handed over: the keeper it follows may still end
        while True:                               # (stopped, then killed: it holds the lock until its write returns)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if tries <= 0:
                    raise
                tries -= 1
                time.sleep(1)
    except events.EventError as e:
        say(str(e))
        return 3
    except OSError as e:
        say("another keeper works in %s, or its lock cannot be taken (%s)" % (k.ev, e))
        return 4
    k.journal(keeper="started", mode=a.mode, margin_s=a.margin, hole_s=a.hole, buffer_s=a.buffer, version=VERSION, drain=bool(rm and a.drain))
    import threading
    asked = threading.Event()

    def stop(*_):
        Keeper.stopping = True
        asked.set()

    try:   # asked to end (the night runner at the end of the launch): no further event is started, the turn ends
        import signal
        signal.signal(signal.SIGTERM, stop)
    except (ValueError, OSError):
        pass
    nap = lambda: asked.wait(max(0.2, a.every))   # (between two turns: ended at once when the program is asked to end)

    told = [None, 0.0]
    last = {"launch": a.launch}
    t0 = time.monotonic()

    def newer():
        """Whether a launch started after this one in the folder and its driver may still live: its keeper waits for
        the lock of this program. (one that is over needs none: the second looks of this one go on)"""
        try:
            k.told.refresh()
            return any(e["n"] > a.launch and launches.driver_over(e["record"], boot) is not True for e in k.told.list)
        except Exception:   # noqa: BLE001
            return False

    def end(got, rc):
        k.stop_pass()
        if got.get("catching") and not got.get("why"):   # (not told as done: asked again, they go on)
            got, rc = dict(got, why=NOT_FINISHED), rc or 2
        told[0] = None
        publish(dict({"launch": a.launch}, **got))
        k.journal(keeper="ended", **{x: got.get(x) for x in ENDED})
        k.flush()
        print(json.dumps(got))
        if not a.once and not Keeper.stopping and got.get("over"):
            earlier()
        return rc

    def earlier():
        """The launches before this one that are over and whose events no keeper finished (the night runner was
        started again after a crash: the keeper of the launch before died with it, and none is started for a
        launch that is over). Done once the launch of this program is over, when its driver records no more: one
        turn or two each, and no new one once --give-up is past (the lock is not held for ever). A launch whose driver
        may still live is not over: what is settled of it is written, and it is not ended. Ended well: its LAST
        "ended" line says ok, over, nothing missing, nothing unread and no why.

        When this program empties the buffer of its own launch (--mode meteors --drain: its night reached its end),
        what is left of the launches before goes too: each once it is over, only when its own record says
        "meteors", and only with the margin, the hole and the buffer its own keepers were started with (the journal
        says them; of several, the widest margin and the shortest hole; not found: a witness). Those are done again even when a witness ended them well: a launch whose
        driver failed kept its buffer, and the night that was tried again reached its end."""
        try:
            done, drained, own = journal_facts(k.ev)
            k.told.refresh()
            rec_mode = {e["n"]: (e.get("record") or {}).get("mode") for e in k.told.list}
            todo = [e["n"] for e in k.told.list if e["n"] < a.launch and e.get("proven")
                    and (not done.get(e["n"]) or (rm and a.drain and e["n"] in own and rec_mode.get(e["n"]) == launches.METEORS and not drained.get(e["n"])))]
        except OSError:
            return
        for n in todo:
            if Keeper.stopping or (a.give_up and time.monotonic() - t0 > a.give_up):
                return
            # a witness, unless this program empties the buffer of its own launch (--mode meteors --drain: its night
            # reached its end): then what is left of a launch of before goes too, once that launch is over and only
            # when its own record says "meteors"
            m, h, b = own.get(n) or (a.margin, a.hole, a.buffer)
            goes = bool(rm and a.drain and n in own and rec_mode.get(n) == launches.METEORS)   # (the keeper asks its record again)
            o = Keeper(k.folder, n, m, h, b, say=say, boot=boot, grace_s=a.grace, remove=goes, drain=goes)
            o.live = False
            o.catchup, o.child_out = k.catchup, k.child_out   # (a witness too: what a second look finds is an event)
            o.journal(keeper="started", mode=a.mode if goes else "witness", margin_s=m, hole_s=h, buffer_s=b, version=VERSION, after=a.launch,
                      drain=goes)
            try:
                got = o.step()
                if got.get("over") and got.get("ok") and not Keeper.stopping:
                    got = o.step()
                    while (got.get("catching") and got.get("ok") and not Keeper.stopping and not newer()
                           and not (a.give_up and time.monotonic() - t0 > a.give_up)):
                        nap()   # (its second looks, one after the other)
                        got = o.step()
            except Exception as e:   # noqa: BLE001 (the launch of this program is done: said, and the next one)
                got = {"ok": False, "why": "the turn failed (%s: %s)" % (type(e).__name__, str(e)[:200])}
            o.stop_pass()
            if got.get("catching") and not got.get("why"):
                got = dict(got, why=NOT_FINISHED)
            if Keeper.stopping:
                got = dict(got, why="stopped")
            say("launch %d, left unfinished by the keeper of its time: %s" % (n, "its events are written" if got.get("ok") and got.get("over")
                and not got.get("missing") and not got.get("unread") and not got.get("why") else "not finished (%s)" % (got.get("why") or "see the journal")))
            o.journal(keeper="ended", **{x: got.get(x) for x in ENDED})
            o.flush()

    def publish(got):
        """The state file: what this turn found, written when it changed and every 30 s. Never in the way."""
        try:
            now = {x: (len(v) if isinstance(v, (list, tuple)) else v) for x, v in got.items()
                   if x in ("launch", "ok", "over", "why", "hopeless", "events", "segments", "would_remove", "removed", "kept_back", "refused", "missing", "events_wrong",
                            "unread", "frames", "kept_frames", "holes_short", "holes_long", "runs", "catching", "caught", "unanalysed", "paused")}
            now.update(mode=a.mode, drain=bool(a.drain), pid=os.getpid(), fps=k.fps)   # drain: it removes what is left of the buffer
            if now == told[0] and time.monotonic() - told[1] < 30:
                return
            with host.writing(k.ev):
                events._refuse_read_only(k.ev)   # (nothing is written where the folder is read only)
                tmp = os.path.join(k.ev, STATE + ".tmp")
                with open(tmp, "w") as f:
                    json.dump(dict(now, t=time.time()), f)
                os.replace(tmp, os.path.join(k.ev, STATE))
            told[:] = [now, time.monotonic()]
        except Exception:   # noqa: BLE001
            pass

    # while a turn writes events (minutes, when they are large): what the last turn found, said again with its time
    k.beat = lambda: publish(dict(last, t_beat=time.monotonic()))

    bad, lost, tries, caught = 0, None, 0, [0, None]
    while True:
        if Keeper.stopping:   # (asked to end between two turns)
            say("asked to end")
            return end(dict(last, why="stopped"), 1)
        try:
            got = k.step()
            last = dict({"launch": a.launch}, **got)
            publish(got)
            if Keeper.stopping:
                say("asked to end: no further event is written by this program")
                return end(dict(got, why="stopped"), 1)
            if got.get("over") and got.get("ok"):
                got = k.step()   # (once more: what the end of the launch settled is written)
                if Keeper.stopping:   # (asked to end during this one: it removed nothing more, and is not told as done)
                    say("asked to end: no further event is written by this program")
                    return end(dict(got, why="stopped"), 1)
                if (got.get("unread") or got.get("missing")) and tries < 5 and not a.once:
                    tries += 1   # a file that could not be read, an event that could not be written: asked again
                    nap()
                    continue
            bad = 0
        except Exception as e:   # what is on the disk is not what was expected: said, and tried again a few times
            bad += 1
            say("a turn failed (%s: %s)" % (type(e).__name__, e))
            k.journal(turn_failed="%s: %s" % (type(e).__name__, str(e)[:300]))
            k.flush()
            if bad >= 5 or a.once:
                return end({"ok": False, "why": "the turns fail (%s)" % type(e).__name__}, 1)
            nap()
            continue
        far = k.progress()
        if got.get("caught", 0) > caught[0] or (far is not None and far != caught[1]):
            # a second look was read, or the one that runs gave more frames: the last turn goes on as long as they
            # come (one passage may take longer than --give-up: it runs only when the machine has nothing else to do)
            caught[0], t0 = got.get("caught", 0), time.monotonic()
        caught[1] = far
        if got.get("over") and got.get("catching") and newer():
            # the second looks may take hours: the night was started again in this folder, and the keeper of the new
            # launch cannot work while this one holds the lock. They are left for later (asked again by who comes next)
            say("a launch started after this one: the second looks of FMDT are left for later")
            return end(got, 2)
        if a.once or (got.get("over") and got.get("ok") and not got.get("catching")):
            return end(got, 0 if got.get("ok") and not got.get("missing") and not got.get("unread") else (2 if got.get("ok") else 1))
        if got.get("hopeless"):   # nothing can be done for this launch: not for ever with the lock
            lost = time.monotonic() if lost is None else lost
            if time.monotonic() - lost > (min(HOPELESS_S, 3 * a.every) if got.get("over") else HOPELESS_S):
                return end(got, 1)
        else:
            lost = None
        if a.give_up and time.monotonic() - t0 > a.give_up:
            say("the launch is still not over after %g s: the keeper gives up" % a.give_up)
            return end(got, 1)
        nap()
