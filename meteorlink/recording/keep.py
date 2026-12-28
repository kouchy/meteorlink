"""Which frames of a launch are kept when only the meteors are: the decisions, and nothing else.

This module reads nothing of a night by itself and writes nothing: it is given the logs of FMDT frame by frame, the
rows of the index of FMDT and the frames a launch stored, and tells

    RunTracks       the tracks of one run of FMDT that are finished and kept: meteors, and long meteors
    read_index      the blocks of fmdt_index.csv and the sessions of each one, with what is wrong in them
    launch_block    the block of one launch, from its record (launches.py)
    check_run       whether the logs of a run and its session in the index tell the same frames
    states          the state of every frame a launch stored: examined, unexamined, pending, unknown
    events          the frames to keep, as intervals of Frame_Index, from the tracks kept and the short holes

Who uses it: the simulation on a recorded night (dev/keep_sim.py), and later the program that keeps the events of a
night being recorded. Rules of the whole: a frame FMDT is not proven to have looked at is never taken for examined,
and what cannot be told is "unknown", which blocks everything it touches. Nothing here depends on the name of a file
nor on the time of the clock: frames are named by the Frame_Index of their launch.

A frame of FMDT is one frame FMDT read in a run (0, 1, ...); the index of FMDT says which Frame_Index of the launch
it is. Intervals are closed, [first, last], sorted and apart.

Standard library only.
"""

import array
import collections
import datetime as dt
import os
import zlib

from meteorlink.recording import fmdtlog

METEOR, LONG, HOLE = "meteor", "long meteor", "not analysed"
EXAMINED, UNEXAMINED, PENDING, UNKNOWN = "examined", "unexamined", "pending", "unknown"

LONG_SLACK = 5     # a track turned to noise that many frames before --trk-meteor-max at most is one turned by its duration
LONG_FACTOR = 3    # frames kept of a long meteor: that many times --trk-meteor-max at most, from its first frame
WALK_BACK = 30     # frames a new track is followed back to its first object (as the reader of a night does)
WINDOW = 32        # frames whose objects are kept to do so
TURN_LISTED = 10   # frames a track was a meteor before it turned to something else, from which it is listed
TURNED_KEPT = 10000   # such tracks listed for one run, at most
GONE_KEPT = 4096   # finished tracks whose first frame is remembered, should FMDT show one again
CRASH_TAIL_S = 2.0   # seconds before the end of a run that did not end by itself, counted as not examined


# --- intervals ------------------------------------------------------------------------------------------------------
def merge(iv):
    """Closed intervals of integers, sorted, those that touch or overlap made one."""
    out = []
    for a, b in sorted(iv):
        if b < a:
            continue
        if out and a <= out[-1][1] + 1:
            if b > out[-1][1]:
                out[-1][1] = b
        else:
            out.append([a, b])
    return out


def minus(iv, cut):
    """iv without the frames of cut (both as merge() gives them)."""
    out, j = [], 0
    for a, b in iv:
        while j < len(cut) and cut[j][1] < a:
            j += 1
        k = j
        while a <= b and k < len(cut) and cut[k][0] <= b:
            if cut[k][0] > a:
                out.append([a, cut[k][0] - 1])
            a = cut[k][1] + 1
            k += 1
        if a <= b:
            out.append([a, b])
    return out


def both(iv, other):
    """The frames that are in iv and in other."""
    out, j = [], 0
    for a, b in iv:
        while j < len(other) and other[j][1] < a:
            j += 1
        k = j
        while k < len(other) and other[k][0] <= b:
            out.append([max(a, other[k][0]), min(b, other[k][1])])
            k += 1
    return out


def count(iv):
    return sum(b - a + 1 for a, b in iv)


def ranges(values):
    """Increasing integers as intervals: 3, 4, 5, 9 -> [[3, 5], [9, 9]]."""
    out = []
    for v in values:
        if out and v == out[-1][1] + 1:
            out[-1][1] = v
        elif out and v <= out[-1][1]:
            continue
        else:
            out.append([v, v])
    return out


# --- the tracks of a run ---------------------------------------------------------------------------------------------
class RunTracks:
    """The tracks of one run of FMDT, from the logs of its frames given in order: which ones are finished and kept.

        r = RunTracks(ext_o, meteor_max)   (the options of the run: fmdtlog.options_of_command)
        r.feed(frame, lines)               the log of the next frame (its lines)
        r.take()                           the tracks kept that finished since the last call
        r.close()                          the run is over: the tracks still followed are finished as they are
        r.live_from()                      the first frame of the oldest track still followed that would be kept (a
                                           track FMDT has not named yet may begin WALK_BACK frames before the last
                                           log: who removes frames must leave those too)
        r.turned_tracks                    the tracks that were a meteor for TURN_LISTED frames or more, then noise
                                           (not kept: listed, for who wants to look at them)

    A track is FINISHED when it is in none of the --trk-ext-o + 1 last logs that have their table: FMDT follows a
    lost track for --trk-ext-o frames, then lets it go for good, and it never changes after. A log without its
    whole table (FMDT found too many objects in the frame, or the log was cut short) says nothing: it is not
    counted, its frame is listed in `blind`, and the count starts again after it (FMDT went on tracking on what it
    had, and may find a lost track again without a word).

    Who gives the logs of a run that goes on must give a log only once it is whole: the next one exists, or the run
    is over. A log just opened is empty, and would be taken for one without table for good.

    A finished track is KEPT when FMDT called it a meteor the last time it saw it ("meteor"). A track FMDT called a
    meteor until it lasted --trk-meteor-max frames, and noise from then on for that only reason, is kept as a "long
    meteor": its LONG_FACTOR * --trk-meteor-max first frames at most (a bolide, but also a satellite or a plane FMDT
    took for a meteor at first). Every other track is let go. This needs --trk-all: without it a track turned to
    noise leaves the logs without a word, and would be taken for a meteor that ended.

    A track seen again after it was taken for finished (FMDT does it, a few times a night) is the same track: when
    it had been let go, it is followed again from its first frame, so that a meteor FMDT first took for noise is kept
    whole; when it had been kept, what comes is judged as one more track.

    What is held is bounded: the tracks FMDT still follows, the objects of the last frames, and the first frame of
    the last GONE_KEPT finished tracks."""

    def __init__(self, ext_o=3, meteor_max=100):
        self.ext_o, self.meteor_max = ext_o, meteor_max
        self.next = 0          # the next frame to give
        self.tables = 0        # frames given whose log had its table
        self.open = collections.OrderedDict()   # tid -> track, the one seen longest ago first
        self.window = {}       # frame -> (rois, assoc) of the last ones
        self.blind = []        # [first, last] frames whose log has no table
        self.blind_at = -1     # self.tables when the last one was given
        self.turned_tracks = []
        self.done = []
        self.kept = collections.Counter()      # why -> tracks kept
        self.let_go = 0                        # finished tracks that are not kept
        self.turned = collections.Counter()    # (type it turned to, frames it had lasted then, by tens) of the tracks
                                               # that stopped being a meteor
        self.again = 0         # tracks seen again after they were taken for finished (among the last GONE_KEPT)
        self.gone = collections.OrderedDict()   # tid -> (first frame, kept) of the last finished tracks (GONE_KEPT at most)

    def feed(self, frame, lines):
        if frame != self.next:
            raise ValueError("frame %d given, frame %d expected: the logs of a run are given in order" % (frame, self.next))
        rois, assoc, table = fmdtlog.parse_frame(lines)
        self.next += 1
        if not table:
            if self.blind and self.blind[-1][1] == frame - 1:
                self.blind[-1][1] = frame
            else:
                self.blind.append([frame, frame])
            self.blind_at = self.tables
            self.window[frame] = ({}, {})
            self.window.pop(frame - WINDOW, None)
            return
        self.tables += 1
        self.window[frame] = (rois, assoc)
        self.window.pop(frame - WINDOW, None)
        for rid, roi in rois.items():
            tid, typ = roi[0], roi[1]
            if not tid:
                continue   # an object that is in no track (yet)
            t = self.open.get(tid)
            if t is None:
                # FMDT names a track a few frames after it began: its first object is found by the associations
                r, f, n = rid, frame, 0
                while f - 1 in self.window and n < WALK_BACK:
                    prev = self.window[f][1].get(r)
                    if prev is None or prev not in self.window[f - 1][0]:
                        break
                    r, f, n = prev, f - 1, n + 1
                t = self.open[tid] = {"tid": tid, "f0": f, "f1": frame, "type": None, "m_last": None, "turn": None}
                was = self.gone.pop(tid, None)
                if was is not None:   # a track taken for finished that FMDT shows again: the same track. Let go, it
                    self.again += 1   # keeps its first frame; kept, what comes is judged as one more track
                    if not was[1]:
                        t["f0"] = was[0]
                    t["born"] = was[0]   # (how long it has lasted is counted from there: _why)
            if typ == "meteor":
                t["m_last"] = frame
            elif t["type"] == "meteor":
                t["turn"] = (frame, typ)
                self.turned[(typ, min(200, (frame - t["f0"] + 1) // 10 * 10))] += 1
            t["type"], t["f1"], t["seen"] = typ, frame, self.tables
            self.open.move_to_end(tid)
        while self.open:
            tid = next(iter(self.open))
            if self.tables - max(self.open[tid]["seen"], self.blind_at) <= self.ext_o:
                break
            self._finish(self.open.pop(tid), False)

    def _why(self, t):
        if t["type"] == "meteor":
            return METEOR
        if t["turn"] and t["turn"][1] == "noise" and t["m_last"] is not None and t["m_last"] < t["turn"][0] \
                and t["turn"][0] - t.get("born", t["f0"]) + 1 >= self.meteor_max - LONG_SLACK:
            return LONG
        return None

    def _finish(self, t, at_end):
        why = self._why(t)
        if not at_end:
            self.gone[t["tid"]] = (t["f0"], why is not None)
            if len(self.gone) > GONE_KEPT:
                self.gone.popitem(last=False)
        if why is None:
            self.let_go += 1
            if t["turn"] and t["m_last"] is not None and t["m_last"] - t["f0"] + 1 >= TURN_LISTED and len(self.turned_tracks) < TURNED_KEPT:
                self.turned_tracks.append({"tid": t["tid"], "f0": t["f0"], "f1": t["f1"], "meteor_to": t["m_last"], "then": t["turn"][1]})
            return
        self.kept[why] += 1
        f1 = t["f1"] if why == METEOR else min(t["f1"], t["f0"] + LONG_FACTOR * self.meteor_max - 1)
        self.done.append({"tid": t["tid"], "f0": t["f0"], "f1": f1, "why": why, "seen_to": t["f1"], "open": at_end})

    def take(self):
        out, self.done = self.done, []
        return out

    def close(self):
        """The run is over: FMDT follows nothing any more. A track it was still following is finished as it was;
        `open` says so in what take() gives (its end is the last frame FMDT saw it at, not its real end)."""
        while self.open:
            self._finish(self.open.popitem(last=False)[1], True)

    def live_from(self):
        kept = [t["f0"] for t in self.open.values() if self._why(t)]
        return min(kept) if kept else None


# --- the index of FMDT ----------------------------------------------------------------------------------------------
class Session:
    """One session of a block of the index (one run of FMDT): the Frame_Index of each of its frames, in order.
    broken: None, or why its rows cannot be trusted from there on (they are not read further). lo, hi: the smallest
    and the largest Frame_Index of ALL its rows, those after it broke too: what it may have read. sig: None, or for
    each frame what its row says of the frame besides its number (row_sig), for who compares it with the .csv of
    the segments (Follow)."""
    __slots__ = ("fis", "broken", "lo", "hi", "sig")

    def __init__(self, sig=False):
        self.fis, self.broken, self.lo, self.hi = array.array("q"), None, None, None
        self.sig = array.array("L") if sig else None

    def span(self):
        return None if self.lo is None else (self.lo, self.hi)


def _utc(text):
    try:
        return dt.datetime.strptime(text, "%Y%m%d_%H%M%S.%f").replace(tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return None


def _lines(path, start, end):
    """The whole lines of a part of a file, without their end, read by pieces (an index holds a million rows)."""
    left, rest = (None if end is None else max(0, end - start)), b""
    with open(path, "rb") as f:
        f.seek(start)
        while left is None or left > 0:
            buf = f.read(1 << 22 if left is None else min(1 << 22, left))
            if not buf:
                break
            if left is not None:
                left -= len(buf)
            parts = (rest + buf).split(b"\n")
            rest = parts.pop()   # (what follows the last line end: nothing, or a line being written)
            yield from parts


def read_index(path, start=0, end=None):
    """The blocks of fmdt_index.csv between two sizes of the file (end None: to its end), in order. A block is what
    one start of a camera driver wrote, after its header line:

        {"at": where its header is in the file (None: rows that come before any header of this part),
         "sessions": {number: Session}, "rows": rows read, "bad": lines that are not a row, "t0": the time of its
         first row (None when it cannot be read), "first_fi", "last_fi": its first and last Frame_Index}

    A session is trusted as long as its frames of FMDT follow each other from 0 and the Frame_Index grows. A last
    line that is not ended is not read. OSError when the file cannot be read."""
    blocks, cur, pos = [], None, start
    for line in _lines(path, start, end):
        at, pos = pos, pos + len(line) + 1
        if b"FMDT_Session" in line:   # (not only at its head: after a power cut, a header follows half a row)
            cur = _block(at)
            blocks.append(cur)
            continue
        if cur is None:
            cur = _block(None)
            blocks.append(cur)
        _row(cur, line)
    return blocks


def _block(at):
    return {"at": at, "sessions": {}, "rows": 0, "bad": 0, "t0": None, "first_fi": None, "last_fi": None}


def row_sig(block_id, local_ut, camera_ts):
    """What a row says of a frame besides its number, in one number: the counter of the camera, the time and the
    timestamp, as written (bytes). The same in the index of FMDT and in the .csv of the segment for one frame."""
    return zlib.crc32(block_id.strip() + b"," + local_ut.strip() + b"," + camera_ts.strip())


def _row(cur, line, sig=False):
    """One line of a block of the index, added to it."""
    parts = line.split(b",")
    try:
        sess, fr, fi = int(parts[0]), int(parts[1]), int(parts[2])
        if max(abs(sess), abs(fr), abs(fi)) >= 1 << 62:
            raise ValueError
    except (ValueError, IndexError):
        cur["bad"] += 1
        return
    if not cur["rows"]:
        cur["first_fi"] = fi
        cur["t0"] = _utc(parts[4].decode("ascii", "replace")) if len(parts) > 4 else None
    cur["rows"] += 1
    s = cur["sessions"].get(sess)
    if s is None:
        s = cur["sessions"][sess] = Session(sig)
    s.lo, s.hi = fi if s.lo is None else min(s.lo, fi), fi if s.hi is None else max(s.hi, fi)
    if s.broken is None:
        if fr != len(s.fis):
            s.broken = "frame %d of FMDT where frame %d was expected" % (fr, len(s.fis))
        elif cur["last_fi"] is not None and fi <= cur["last_fi"]:
            s.broken = "Frame_Index %d after %d at frame %d of FMDT" % (fi, cur["last_fi"], fr)
        elif sig and len(parts) < 6:
            s.broken = "a row without its time at frame %d of FMDT" % fr
        else:
            s.fis.append(fi)
            if sig:
                s.sig.append(row_sig(parts[3], parts[4], parts[5]))
    cur["last_fi"] = fi if cur["last_fi"] is None else max(cur["last_fi"], fi)


class Follow:
    """The block of the index of one launch, read as the file grows: only what is new is read each time.

        f = Follow(path of fmdt_index.csv, the size its record noted (index_size))
        f.read(end)     reads on (end: the size the record of the launch after it noted, None while it is the last)
        f.block         None until its header is read, then as read_index gives it; its sessions have .sig
        f.problem       None, or why nothing can be told of this launch from the index (it stays)

    A last line that is not ended is read with what follows. The rows that come before its header in its part are
    not its own (f.stray counts them)."""

    def __init__(self, path, start):
        self.path, self.pos, self.block, self.problem, self.stray = path, start, None, None, 0
        if type(start) is not int or start < 0:
            self.problem = "the record of the launch does not tell where its part of the index of FMDT is"

    def read(self, end=None):
        """Reads on. False when it could not (a problem, or the file cannot be read now: asked again)."""
        if self.problem:
            return False
        try:
            size = os.path.getsize(self.path)
        except FileNotFoundError:
            size = 0
        except OSError:
            return False
        if size < self.pos:
            self.problem = "the index of FMDT is shorter than it was (%d bytes)" % size
            return False
        if type(end) is not int and end is not None:
            self.problem = "the record of the launch after it does not tell where its part of the index starts"
            return False
        if end is not None and end < self.pos:
            return True
        try:
            for line in _lines(self.path, self.pos, end):
                at, self.pos = self.pos, self.pos + len(line) + 1
                if b"FMDT_Session" in line:
                    if self.block is not None:
                        self.problem = "a second header in its part of the index of FMDT: more than one start of a driver"
                        return False
                    self.block = _block(at)
                elif self.block is None:
                    self.stray += 1
                else:
                    _row(self.block, line, sig=True)
        except OSError:
            return False
        return True


def launch_block(path, rec, nxt=None):
    """The block of the index of one launch: (block, problem). It is the only header written in fmdt_index.csv
    after the size the record of the launch noted (index_size) and before the size the record of the launch after
    it noted (nxt: that record; None for the last launch). No header: (None, None), no frame of the launch was
    examined. More than one, or sizes that cannot be true: (None, why), and nothing can be told of this launch."""
    start, end = rec.get("index_size"), (nxt or {}).get("index_size")
    if type(start) is not int or start < 0 or (nxt is not None and (type(end) is not int or end < start)):
        return None, "the records of the launches do not tell where its part of the index of FMDT is"
    try:
        size = os.path.getsize(path)
    except FileNotFoundError:
        size = 0
    except OSError as e:
        return None, "the index of FMDT cannot be read (%s)" % e
    if size < start or (end is not None and size < end):
        return None, "the index of FMDT is shorter than the records of the launches say (%d bytes)" % size
    if size == start:
        return None, None
    try:
        heads = [b for b in read_index(path, start, end) if b["at"] is not None]
    except OSError as e:
        return None, "the index of FMDT cannot be read (%s)" % e
    if len(heads) > 1:
        return None, "%d headers in its part of the index of FMDT: more than one start of a driver" % len(heads)
    return (heads[0], None) if heads else (None, None)


def check_run(session, logs, last_log, over):
    """Whether the logs of a run and its session in the block of its launch tell the same frames: (n, problem).

    session: its Session, None when the block has none (or there is no block); logs: how many logs follow each other
    from frame 0; last_log: the highest frame that has a log (-1: none); over: the run has ended.
    n: the frames of FMDT, from 0, that have a log and a row. problem: None, or why nothing can be told of this run
    (every frame it may have read is then "unknown").

    While the run goes on, a log beyond the last row is a run and a session that are not the same. (The driver
    writes the row just after it gave the frame to FMDT, so the row may be a moment late: who follows a run lists
    the logs first, reads the index after, and asks again before it takes a problem for one.) Once it is over, what is left at the end on one side only is no fault (FMDT or the driver
    was killed; after a power cut the two files are on two disks and do not lose the same end): the frames stop at
    the last one both have."""
    if last_log >= logs:
        return 0, "the log of frame %d of FMDT is missing, and frame %d has one" % (logs, last_log)
    if session is None:
        return (0, None) if not logs else (0, "%d logs, and no session of this run in the index of its launch" % logs)
    if session.broken:
        return 0, "its session in the index: " + session.broken
    if not over and logs > len(session.fis):
        return 0, "%d logs for %d rows in the index while the run goes on" % (logs, len(session.fis))
    return min(logs, len(session.fis)), None


# --- the state of the frames of a launch -----------------------------------------------------------------------------
def states(stored, runs, over, last_row=None):
    """The state of every frame a launch stored, as {state: intervals of Frame_Index}.

    stored: the frames in its segments (intervals of Frame_Index);
    runs: one per run of FMDT of the launch,
        {"fis": the Frame_Index of its frames 0..n-1 (n of check_run), "blind": the frames of FMDT whose log has no
         table, "problem": of check_run, "span": (first, last Frame_Index of the rows of its session) or None,
         "tail": frames at its end counted as not examined (a run that did not end by itself),
         "pending_from": the Frame_Index of its first row that has no log yet (a run that goes on), or None}
    over: the driver of the launch is over, or FMDT is declared absent: nothing more will be examined;
    last_row: the last Frame_Index the index of the launch has.

        examined     FMDT read it, and its log has its table
        unexamined   FMDT did not, for sure: no row for it while a later frame has one, a log without table, a row
                     without log in a run that is over, the end of a run that crashed, anything once `over`
        pending      not decided yet: it comes after the last row, or its log is not written yet
        unknown      a run whose logs and session do not agree: every frame from its first row to its last one;
                     the whole launch when even that cannot be told
    """
    stored = merge(stored)
    seen, unknown, pend = [], [], None
    for r in runs:
        if r.get("problem"):
            if r.get("span"):
                unknown.append(list(r["span"]))
            else:
                unknown = [[s[0], s[1]] for s in stored]
            continue
        fis, n = r["fis"], len(r["fis"]) - int(r.get("tail") or 0)
        blind, j = r.get("blind") or [], 0
        f = 0
        while f < n:
            while j < len(blind) and blind[j][1] < f:
                j += 1
            if j < len(blind) and blind[j][0] <= f:
                f = blind[j][1] + 1
                continue
            stop = min(n, blind[j][0]) if j < len(blind) else n
            seen.extend(ranges(fis[f:stop]))
            f = stop
        if r.get("pending_from") is not None:
            pend = r["pending_from"] if pend is None else min(pend, r["pending_from"])
    unknown = both(merge(unknown), stored)
    examined = minus(both(merge(seen), stored), unknown)
    rest = minus(minus(stored, examined), unknown)
    if over:
        return {EXAMINED: examined, UNEXAMINED: rest, PENDING: [], UNKNOWN: unknown}
    after = (last_row + 1) if last_row is not None else (stored[0][0] if stored else 0)
    edge = after if pend is None else min(pend, after)
    return {EXAMINED: examined, UNEXAMINED: both(rest, [[-(1 << 62), edge - 1]]) if rest else [],
            PENDING: both(rest, [[edge, 1 << 62]]) if rest else [], UNKNOWN: unknown}


def split_holes(unexamined, short):
    """The frames that were not examined, as (short holes, long holes): a hole of `short` frames at most is kept
    as it is; a longer one must be analysed again before its frames can go."""
    return [h for h in unexamined if h[1] - h[0] + 1 <= short], [h for h in unexamined if h[1] - h[0] + 1 > short]


def events(needs, margin, stored):
    """What is kept, as events: [{"first", "last" (Frame_Index), "frames" (those that are stored), "why": [...],
    "needs": [...]}], sorted. needs: [(first, last, why, anything that names it)]. Each need is widened by `margin`
    frames on both sides (a short hole too), those that touch are made one event, and an event never goes past what
    the launch stored."""
    stored = merge(stored)
    if not stored:
        return []
    lo, hi = stored[0][0], stored[-1][1]
    out = []
    for a, b, why, ref in sorted(needs, key=lambda x: (x[0], x[1])):
        a, b = max(lo, a - margin), min(hi, b + margin)
        if b < a:
            continue
        if out and a <= out[-1]["last"] + 1:
            e = out[-1]
            e["last"] = max(e["last"], b)
        else:
            e = {"first": a, "last": b, "why": [], "needs": []}
            out.append(e)
        if why not in e["why"]:
            e["why"].append(why)
        e["needs"].append(ref)
    for e in out:
        e["frames"] = count(both([[e["first"], e["last"]]], stored))
    return [e for e in out if e["frames"]]
