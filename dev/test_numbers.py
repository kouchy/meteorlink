#!/usr/bin/env python3
"""The numbers of the frames of a night stand (meteorlink/recording/replay.py Night, Index; removed.py; review.py):

    python3 dev/test_numbers.py

The global number of a frame is what the page, the labels being placed and the tracks of FMDT name a frame by. What
is checked here: the order of the segments (by launch when the records of the launches prove who wrote what, by name
otherwise, as before), the segments whose images were removed and that keep their place (the register of the night),
the state of a night published whole, what names it (gen) and tells when numbers moved (holds, moved), and what a
label writes: nothing when the page read other numbers, and nothing over what is written for a frame the page did
not move. Small nights in a temporary folder, frames of one byte; no camera, no FMDT.
"""

import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import host, launches, layout, removed, replay, review  # noqa: E402

FAILS = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:500]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


T0 = 1.7976e9   # 2026-12-18 13:20:00 UTC
stamp = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y%m%d_%H%M%S.%f")
name = lambda t, ext=".bin": "seg_" + stamp(t) + ext


class Cam:
    """The folder of a camera (layout 2) with what a test puts in it."""

    def __init__(self, base, night):
        self.folder = os.path.join(base, night, "East")
        self.p = layout.Paths(self.folder, layout=2)
        for d in (self.p.recording, self.p.acquisition, self.p.runs, self.p.clips):
            os.makedirs(d)
        with open(os.path.join(base, night, "night.json"), "w") as f:
            f.write("{}")
        self.put(os.path.join(self.p.acquisition, "session_%s.json" % stamp(T0 - 3600)),
                 json.dumps({"width": 1, "height": 1, "frame_bytes": 1, "pixel_format": "Mono8", "resulting_frame_rate": 25}))
        self.log = os.path.join(self.p.acquisition, launches.LOG)

    @staticmethod
    def put(path, text="", mode="w"):
        with open(path, mode) as f:
            f.write(text)
        return path

    def seg(self, t, n, fi0=0, csv=True):
        """A segment of n frames named after the time t, its frames numbered from fi0 by the driver. Its name."""
        path = os.path.join(self.p.recording, name(t))
        self.put(path, "x" * n)
        if csv:
            self.put(os.path.splitext(path)[0] + ".csv", "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n" + "".join(
                "%s,1,OK,%d,1\n" % (stamp(t + k / 25), fi0 + k) for k in range(n)))
        return os.path.basename(path)

    def grow(self, seg, more):
        self.put(os.path.join(self.p.recording, seg), "x" * more, "a")

    def say(self, text):
        self.put(self.log, "[2026-12-18T13:20:00Z] %s\n" % text, "a")

    def launch(self, n, boot="boot-1", **more):
        """The record of launch n and the line of its start in the log of the driver, as the night runner writes them."""
        size = os.path.getsize(self.log) if os.path.exists(self.log) else 0
        launches.write(self.p.acquisition, dict({"version": 1, "n": n, "launch": "L%d" % n, "mode": "full", "boot_id": boot, "t": 0.0,
                                                 "mono": 0.0, "log_size": size, "index_size": 0, "fmdt": [], "features": []}, **more), new=True)
        self.say("(II) night runner: " + launches.start_line(n, "L%d" % n, "full") + "driver acquire")

    def announce(self, seg, first):
        self.say("(II) segment %s first=%d" % (seg, first))

    def remove(self, seg, said=True, **more):
        """The images of a segment go; said: its line is in the register first, as who removes them writes it."""
        path = os.path.join(self.p.recording, seg)
        if said:
            os.makedirs(os.path.dirname(self.p.removed), exist_ok=True)
            self.put(self.p.removed, json.dumps(dict({"segment": seg, "frames": os.path.getsize(path)}, **more)) + "\n", "a")
        os.remove(path)

    def night(self):
        n = replay.Night(self.folder)
        n.refresh(max_age=0)
        return n


def order(n):
    return [os.path.basename(s.path) for s in n.idx.segs]


def what(n, g):
    """(segment, frame in it) of frame g, as a reader gets it."""
    _, meta = n.frame(g)
    return meta["segment"], meta["frame"]


# ---------------------------------------------------------------------------------------------------------------- #
def test_order(base):
    print("the order of the segments")
    c = Cam(base, "2026-12-01")
    a, b, d = c.seg(T0, 10), c.seg(T0 + 100, 10, 10), c.seg(T0 + 200, 10, 20)
    n = c.night()
    check("a night without records: by name, as before", order(n) == [a, b, d] and n.idx.starts == [0, 10, 20] and n.total == 30
          and [s.launch for s in n.segs] == [None] * 3, (order(n), n.idx.starts))
    check("bands: [first number, frames, time of the name]", n.bands() == [[0, 10, T0], [10, 10, T0 + 100], [20, 10, T0 + 200]], n.bands())

    # two launches, the clock put back between them: the segments of the second have older names
    c = Cam(base, "2026-12-02")
    c.launch(1)
    a = c.seg(T0 + 1000, 10)
    c.announce(a, 0)
    b = c.seg(T0 + 1100, 10, 10)
    c.announce(b, 10)
    c.launch(2)
    d = c.seg(T0, 10)   # (an older name than those of launch 1)
    c.announce(d, 0)
    n = c.night()
    check("records: launch after launch, whatever the names say (the clock put back between two starts)",
          order(n) == [a, b, d] and [s.launch for s in n.segs] == [1, 1, 2], (order(n), [s.launch for s in n.segs]))
    check("... and each frame is where its number says", what(n, 9) == (a, 9) and what(n, 10) == (b, 0) and what(n, 25) == (d, 5))
    gen, epoch = n.idx.gen(), n.idx.epoch
    e = c.seg(T0 + 50, 10, 10)   # launch 2 goes on, the clock still behind
    c.announce(e, 10)
    n.refresh(max_age=0)
    check("a segment with an older name that comes, written by the last launch: after the others, nothing moves",
          order(n) == [a, b, d, e] and n.idx.epoch == epoch and n.idx.holds(gen) and what(n, 25) == (d, 5), (order(n), n.idx.epoch, epoch))

    # in one launch: the order of the Frame_Index, not the one of the names (the clock put back during the launch)
    c = Cam(base, "2026-12-03")
    c.launch(1)
    a, b, d = c.seg(T0 + 500, 10, 0), c.seg(T0 + 100, 10, 10), c.seg(T0 + 300, 10, 20)
    for s, first in ((a, 0), (b, 10), (d, 20)):
        c.announce(s, first)
    n = c.night()
    check("in a launch: by first Frame_Index (the clock put back during the launch)", order(n) == [a, b, d], order(n))

    # segments nobody announced, among those of the launches: by name, before the first one whose name comes after
    u1, u2, u3 = c.seg(T0 + 50, 5), c.seg(T0 + 200, 5), c.seg(T0 + 900, 5)
    n.refresh(max_age=0)
    check("segments no launch announced: by name among the others (each before the first one whose name comes after)",
          order(n) == [u1, u2, a, b, d, u3] and [s.launch for s in n.segs] == [None, None, 1, 1, 1, None], order(n))

    # a launch that is not proven (another driver lived when it started): its segments are placed by name
    c = Cam(base, "2026-12-04")
    c.launch(1)
    a = c.seg(T0 + 1000, 10)
    c.announce(a, 0)
    c.launch(2, alive_before=[1])
    b = c.seg(T0, 10)
    c.announce(b, 0)
    n = c.night()
    check("a launch that is not proven: its segments by name", order(n) == [b, a] and [s.launch for s in n.segs] == [None, 1], order(n))

    # records that cannot be read: by name, and the night is read
    c = Cam(base, "2026-12-05")
    a, b = c.seg(T0, 10), c.seg(T0 + 100, 10, 10)
    c.put(os.path.join(c.p.acquisition, "launch_1.json"), "{not json")
    os.makedirs(c.log)   # (a folder where the log is expected)
    n = c.night()
    check("records and a log that cannot be read: the night is read, by name", order(n) == [a, b] and n.total == 20, order(n))


def test_removed(base):
    print("segments whose images were removed")
    c = Cam(base, "2026-12-06")
    a, b, d = c.seg(T0, 10), c.seg(T0 + 100, 12, 10), c.seg(T0 + 200, 10, 22)
    n = c.night()
    gen, epoch, idx = n.idx.gen(), n.idx.epoch, n.idx
    c.remove(b)
    n.refresh(max_age=0)
    check("removed, and in the register: it keeps its place and its numbers", order(n) == [a, b, d] and n.idx.starts == [0, 10, 22]
          and n.total == 32 and [s.gone for s in n.segs] == [False, True, False], (order(n), n.idx.starts))
    check("... no frame changed its number: the same epoch, and what named the numbers before still holds",
          n.idx.epoch == epoch and n.idx.holds(gen) and n.idx is not idx, (n.idx.epoch, epoch))
    check("... the frames around it are the same", what(n, 9) == (a, 9) and what(n, 22) == (d, 0) and what(n, 31) == (d, 9))
    try:
        n.frame(15)
        got = None
    except replay.NotKept as ex:
        got = str(ex)
    check("... a frame of it: not kept, said as such (not an error of reading)", got is not None and "frame 15" in got and b in got, got)
    check("... its times and its Frame_Index are still read (its .csv stays)",
          abs(n.frame_utc(n.segs[1], 5) - (T0 + 100 + 5 / 25)) < 1e-6 and n.first_fi(n.segs[1]) == 10)
    check("... bands: a fourth item says the images are not kept", n.bands() == [[0, 10, T0], [10, 12, T0 + 100, 1], [22, 10, T0 + 200]], n.bands())
    check("... a label on its frames has its place", n.label_g(b, 3, None) == 13 and n.label_g(b, 12, None) is None)
    fresh = c.night()
    check("a night opened afterwards numbers the frames the same way", order(fresh) == [a, b, d] and fresh.idx.starts == [0, 10, 22]
          and fresh.idx.holds(gen) and fresh.idx.gen() == n.idx.gen())

    # removed without a line in the register: gone, the frames after it change their numbers
    c2 = Cam(base, "2026-12-07")
    a, b, d = c2.seg(T0, 10), c2.seg(T0 + 100, 12, 10), c2.seg(T0 + 200, 10, 22)
    n = c2.night()
    gen, epoch = n.idx.gen(), n.idx.epoch
    c2.remove(b, said=False)
    n.refresh(max_age=0)
    check("removed without the register: the frames after it change their numbers, and the night says so",
          order(n) == [a, d] and n.idx.starts == [0, 10] and n.idx.epoch != epoch and not n.idx.holds(gen), (order(n), n.idx.epoch, epoch))

    # the register itself
    c3 = Cam(base, "2026-12-08")
    a, b, d = c3.seg(T0, 10), c3.seg(T0 + 100, 12, 10), c3.seg(T0 + 200, 10, 22)
    os.makedirs(os.path.dirname(c3.p.removed))
    line = lambda **kw: json.dumps(kw) + "\n"
    c3.put(c3.p.removed, line(segment=b, frames=99) + "not json\n" + "[1, 2]\n" + line(segment="x.bin", frames=3)
           + line(segment=name(T0 + 300), frames=0) + line(segment=name(T0 + 300), frames="7") + line(segment=name(T0 + 300), frames=True)
           + line(segment="../" + name(T0 + 300), frames=7) + line(segment=name(T0 + 400), frames=7, launch=2, first=5, last=11)
           + line(segment=name(T0 + 400), frames=8, launch="2", first=-1) + line(segment=name(T0 + 500), frames=6)[:-2])
    said = removed.read(c3.p.removed)
    check("the register: the lines of that form, the last one of a segment, never a line that is not ended",
          sorted(said) == sorted(os.path.splitext(x)[0] for x in (b, name(T0 + 400)))
          and said[os.path.splitext(name(T0 + 400))[0]] == {"segment": name(T0 + 400), "frames": 8, "launch": None, "first": None, "last": None}, said)
    n = c3.night()
    check("a file that is here wins over its line; a segment only the register knows is in the night",
          order(n) == [a, b, d, name(T0 + 400)] and [s.n for s in n.segs] == [10, 12, 10, 8] and [s.gone for s in n.segs] == [False, False, False, True],
          (order(n), [s.n for s in n.segs]))
    check("no register: nothing removed", removed.read(os.path.join(base, "none.jsonl")) == {} and removed.parse(b"") == {})
    gen = n.idx.gen()
    os.rename(c3.p.removed, c3.p.removed + ".aside")
    os.makedirs(c3.p.removed)   # (something that cannot be read where the register is)
    n.refresh(max_age=0)
    check("a register that cannot be read: what it said the last time", order(n) == [a, b, d, name(T0 + 400)] and n.idx.holds(gen), order(n))
    os.rmdir(c3.p.removed)
    n.refresh(max_age=0)
    check("a register that is gone: its segments too", order(n) == [a, b, d] and n.idx.holds(gen) is False, order(n))

    # the launch and the first Frame_Index of the register place a segment when its record proves nothing any more
    c4 = Cam(base, "2026-12-09")
    c4.launch(1)
    a = c4.seg(T0 + 1000, 10)
    c4.announce(a, 0)
    c4.launch(2)
    b, d = c4.seg(T0, 10), c4.seg(T0 + 50, 10, 10)
    c4.announce(b, 0)
    c4.announce(d, 10)
    n = c4.night()
    c4.remove(b, launch=2, first=0, last=9)
    n.refresh(max_age=0)
    check("removed in a night with records: where its launch puts it", order(n) == [a, b, d] and [s.gone for s in n.segs] == [False, True, False], order(n))
    os.remove(os.path.join(c4.p.acquisition, "launch_2.json"))
    fresh = c4.night()
    # (the start of launch 2 is now a start without a record in the part of launch 1: nothing is proven any more)
    check("... its record gone: the register still says which launch wrote it; the others, proven no more, are placed by name",
          [(os.path.basename(s.path), s.launch) for s in fresh.segs] == [(b, 2), (d, None), (a, None)] and not fresh.idx.holds(n.idx.gen()),
          [(os.path.basename(s.path), s.launch) for s in fresh.segs])

    # the newest segments removed: the short looks go on (no file to ask the size of)
    c5 = Cam(base, "2026-12-10")
    a, b = c5.seg(T0, 10), c5.seg(T0 + 100, 10, 10)
    n = c5.night()
    c5.remove(a)
    c5.remove(b)
    n.refresh(max_age=0)
    check("every segment removed: the night keeps its numbers", n.total == 20 and all(s.gone for s in n.segs))
    n.known = n._dirs()   # (as once the dates of its folders are old enough to be trusted)
    whole = []
    real = n._sessions
    n._sessions = lambda *a: whole.append(1) or real(*a)
    n.t = 0
    n.refresh()
    n.refresh_tail()
    check("... and a short look is enough (the files that are gone are not asked for)", not whole and n.total == 20, whole)


def test_gen(base):
    print("what names the numbers of a night, and whether they still stand")
    c = Cam(base, "2026-12-11")
    a, b = c.seg(T0, 10), c.seg(T0 + 100, 10, 10)
    n = c.night()
    g0, idx0, epoch = n.idx.gen(), n.idx, n.idx.epoch
    check("gen: how many segments, a digest, how many frames", replay.GEN_RE.fullmatch(g0) and g0.startswith("2.") and g0.endswith(".20"), g0)
    n.refresh(max_age=0)
    check("a look that finds nothing new publishes nothing: the same object", n.idx is idx0)
    c.grow(b, 5)
    n.refresh_tail()
    check("the last segment grows: the same numbers, the same epoch, more frames", n.total == 25 and n.idx.epoch == epoch and n.idx.holds(g0)
          and n.idx.segs is idx0.segs and n.idx is not idx0 and idx0.total == 20)
    c.seg(T0 + 200, 10, 25)
    n.refresh(max_age=0)
    g1 = n.idx.gen()
    check("a segment comes after the others: the same epoch, what was named before holds", n.idx.epoch == epoch and n.idx.holds(g0) and g1 != g0)
    other = c.night()
    check("another reader of the folder (the server started again) says the same", other.idx.holds(g0) and other.idx.holds(g1) and other.idx.gen() == g1)
    check("holds: only what a night gave", not any(n.idx.holds(x) for x in (None, "", 3, "2", "2.zz.20", "9.%s.20" % g1.split(".")[1], g1 + "0", [g1]))
          and not n.idx.holds("%d.%s.%d" % (3, g1.split(".")[1], 36)))
    check("... of this night", not Cam(base, "2026-12-12").night().idx.holds(g1) and replay.Index([], [], 0, 1).gen() == "0.0.0"
          and n.idx.holds("0.0.0"))

    # the segment before the last gets frames after the last one was seen: the frames of the last one move
    c.grow(b, 3)
    n.refresh(max_age=0)
    check("the one before the last grows: the frames of the last one change their numbers", n.idx.starts == [0, 10, 28] and n.idx.epoch != epoch
          and not n.idx.holds(g1) and n.idx.holds(g0), (n.idx.starts, n.idx.holds(g0)))
    # (g0 named two segments and 20 frames: the second one still ends at or after frame 20, its frames are where they were)

    # the same, seen by a short look
    c = Cam(base, "2026-12-13")
    a, b = c.seg(T0, 10), c.seg(T0 + 100, 10, 10)
    n = c.night()
    gen, epoch = n.idx.gen(), n.idx.epoch
    n.known = n._dirs()
    c.grow(a, 2)
    whole = []
    real = n._sessions
    n._sessions = lambda *x: whole.append(1) or real(*x)
    n.t = 0
    n.refresh()
    check("... seen by a short look too", not whole and n.idx.starts == [0, 12] and n.total == 22 and n.idx.epoch != epoch and not n.idx.holds(gen),
          (whole, n.idx.starts))

    # frames that go: what named them does not hold
    c = Cam(base, "2026-12-14")
    a, b = c.seg(T0, 10), c.seg(T0 + 100, 10, 10)
    n = c.night()
    gen, epoch = n.idx.gen(), n.idx.epoch
    c.put(os.path.join(c.p.recording, b), "x" * 6)
    n.refresh(max_age=0)
    check("the last segment lost frames: what named them does not hold", n.total == 16 and n.idx.epoch != epoch and not n.idx.holds(gen))
    gen, epoch = n.idx.gen(), n.idx.epoch
    c.put(os.path.join(c.p.recording, b), "x" * 4)
    c.seg(T0 + 200, 10, 20)
    n.refresh(max_age=0)
    check("... nor when a segment came after it meanwhile (more frames in all, and other ones at the same numbers)",
          n.total == 24 and n.idx.epoch != epoch and not n.idx.holds(gen) and not c.night().idx.holds(gen))

    # a segment with an older name comes in a night without records
    c = Cam(base, "2026-12-15")
    a, b = c.seg(T0 + 100, 10), c.seg(T0 + 200, 10, 10)
    n = c.night()
    gen, epoch = n.idx.gen(), n.idx.epoch
    e = c.seg(T0, 4)
    n.refresh(max_age=0)
    check("a segment with an older name comes, no record: every frame changes its number, and the night says so",
          order(n) == [e, a, b] and n.idx.epoch != epoch and not n.idx.holds(gen) and not c.night().idx.holds(gen))

    # .bin -> .binz is the same segment (its name): nothing moves. (The file is only renamed here: never read.)
    c = Cam(base, "2026-12-16")
    a, b = c.seg(T0, 10), c.seg(T0 + 100, 10, 10)
    n = c.night()
    gen, epoch = n.idx.gen(), n.idx.epoch
    segs = [replay.Segment(os.path.join(c.p.recording, a + "z"), T0), n.segs[1]]
    segs[0].n = 10
    with n.lock:
        n._publish(segs, [0, 10], 20)
    check("a segment compressed in place (another file, the same name): the same numbers", n.idx.epoch == epoch and n.idx.holds(gen) and n.segs[0].path.endswith(".binz"))


def test_whole(base):
    print("the state of a night is published whole")
    c = Cam(base, "2026-12-17")
    t = [T0]
    for _ in range(3):
        c.seg(t[0], 7)
        t[0] += 100
    n = c.night()
    bad, stop = [], threading.Event()

    def read():
        while not stop.is_set():
            idx = n.idx
            if len(idx.segs) != len(idx.starts) or idx.starts != [7 * i for i in range(len(idx.segs))] or idx.total != 7 * len(idx.segs):
                bad.append((len(idx.segs), idx.starts, idx.total))
            try:
                i, s, k = n.locate(idx.total - 1, idx)
                if (i, k) != (len(idx.segs) - 1, 6):
                    bad.append(("locate", i, k))
            except Exception as ex:
                bad.append(repr(ex))

    readers = [threading.Thread(target=read) for _ in range(3)]
    for r in readers:
        r.start()
    try:
        for _ in range(40):
            c.seg(t[0], 7)
            t[0] += 100
            n.refresh(max_age=0)
    finally:
        stop.set()
        for r in readers:
            r.join()
    check("readers that take the state once see segments, numbers and total that go together, while segments come", not bad and n.total == 7 * 43, bad[:3])


# ---------------------------------------------------------------------------------------------------------------- #
class Nights(host.Host):
    def __init__(self, root):
        self.root = root

    def night_roots(self):
        return [(self.root, "night")]

    def running_night(self):
        return {"running": False}


def entry(gb, ge, **kw):
    return dict({"class": "meteor", "gbeg": gb, "gend": ge, "xbeg": 0, "ybeg": 0, "xend": 1, "yend": 0}, **kw)


def stored(c):
    with open(c.p.gt_file) as f:
        return {e["id"]: e for e in json.load(f)["entries"]}


def now(c):
    """The night of the server, looked at again now (a request looks at it at most every review.LOOK_S)."""
    review.get_night(c.folder).refresh(max_age=0)


def test_labels(base):
    print("the labels and the numbers the page read")
    c = Cam(base, "2026-12-18")
    a, b, d = c.seg(T0 + 100, 10), c.seg(T0 + 200, 10, 10), c.seg(T0 + 300, 10, 20)
    q = {"folder": c.folder, "author": "tester"}
    info = review.replay_info({"folder": [c.folder]})
    gt = review.gt_list(dict(q, gen=info["gen"]))
    check("/api/replay/info and /api/gt name the state of the night (gen); nothing moved for who names it",
          replay.GEN_RE.fullmatch(info["gen"]) and gt["gen"] == info["gen"] and "moved" not in info and "moved" not in gt
          and "moved" not in review.replay_info({"folder": [c.folder], "gen": [info["gen"]]}), (info.get("gen"), gt.get("gen")))
    gens = [info["gen"], gt["gen"]]
    r = review.gt_save(dict(q, entry=entry(12, 25)))
    check("a label without the state its frames were read in: refused, nothing written", r[0] == 400 and "gen" in r[1]["error"] and not os.path.exists(c.p.gt_file), r)
    r = review.gt_save(dict(q, entry=entry(12, 25), gen=[7]))
    check("... or with something else than what the night gave", r[0] == 400 and not os.path.exists(c.p.gt_file), r)
    r1 = review.gt_save(dict(q, entry=entry(12, 25), gen=gens))
    r2 = review.gt_save(dict(q, entry=entry(3, 4, **{"class": "plane"}), gen=info["gen"]))
    check("a label with it (one state, or the one of the timeline and the one of the labels): saved", r1[0] == 200 and r2[0] == 200, (r1, r2))
    e1 = stored(c)[r1[1]["id"]]
    check("... written by segment, frame and time", (e1["seg_beg"], e1["k_beg"], e1["seg_end"], e1["k_end"]) == (b, 2, d, 5)
          and abs(e1["utc_beg"] - (T0 + 200 + 2 / 25)) < 1e-5, e1)

    # segments come after the others: the page that read before them still writes
    c.seg(T0 + 400, 10, 30)
    now(c)
    r = review.gt_save(dict(q, entry=dict(entry(12, 26), id=r1[1]["id"]), gen=gens))
    check("segments came after the others: what the page read still stands, its change is saved", r[0] == 200 and stored(c)[r1[1]["id"]]["k_end"] == 6, r)
    check("... and it is not told that anything moved", "moved" not in review.replay_info({"folder": [c.folder], "gen": [gens[0]]})
          and "moved" not in review.gt_list(dict(q, gen=gens[0])))

    # a segment with an older name comes (no record): every frame moves
    before = open(c.p.gt_file).read()
    c.seg(T0, 4)
    now(c)
    r = review.gt_save(dict(q, entry=dict(entry(12, 27), id=r1[1]["id"]), gen=gens))
    check("a segment came before the others under an open page: its change is refused (409, moved), NOTHING is written",
          r[0] == 409 and r[1].get("moved") is True and open(c.p.gt_file).read() == before, r)
    r = review.gt_save(dict(q, entry=entry(1, 2), gen=gens))
    check("... a new label too", r[0] == 409 and open(c.p.gt_file).read() == before, r)
    info2 = review.replay_info({"folder": [c.folder], "gen": [gens[0]]})
    gt2 = review.gt_list(dict(q, gen=gens[0]))
    check("... the page is told so with the timeline and with the labels", info2.get("moved") is True and gt2.get("moved") is True
          and info2["gen"] != gens[0] and info2["total"] == 44)
    m = {x["id"]: x for x in gt2["entries"]}[r1[1]["id"]]
    check("... the labels are where their frames are now", (m["gbeg"], m["gend"]) == (16, 30), m)
    r = review.gt_save(dict(q, entry=dict(entry(16, 30, **{"class": "satellite"}), id=m["id"]), gen=[info2["gen"], gens[0]]))
    check("one state of two does not stand: refused", r[0] == 409, r)
    r = review.gt_save(dict(q, entry=dict(entry(16, 30, **{"class": "satellite"}), id=m["id"]), gen=[info2["gen"], gt2["gen"]]))
    check("read again, the page writes", r[0] == 200 and stored(c)[m["id"]]["class"] == "satellite", r)

    # what is written for a frame the page did not move stays as it is
    c = Cam(base, "2026-12-19")
    a, b = c.seg(T0 + 100, 10), c.seg(T0 + 200, 10, 10)
    q = {"folder": c.folder, "author": "tester"}
    G = lambda: [review.replay_info({"folder": [c.folder]})["gen"]]
    r = review.gt_save(dict(q, entry=entry(3, 14), gen=G()))
    i = r[1]["id"]
    j = json.load(open(c.p.gt_file))
    for e in j["entries"]:   # (as written long ago: a time and a text that are not the ones made from the frames today)
        e.update(utc_beg=e["utc_beg"] + 0.000123, time_beg="written before", utc_end=e["utc_end"] + 0.000456, time_end="written before too")
    c.put(c.p.gt_file, json.dumps(j))
    w0 = stored(c)[i]
    r = review.gt_save(dict(q, entry=dict(entry(3, 14, **{"class": "plane", "note": "seen"}), id=i), gen=G()))
    w1 = stored(c)[i]
    keys = [k + t for t in ("beg", "end") for k in ("seg_", "k_", "utc_", "time_")]
    check("a change of class and note: what is written for its two frames stays, to the letter", r[0] == 200 and w1["class"] == "plane" and w1["note"] == "seen"
          and all(w1[k] == w0[k] for k in keys), {k: (w0[k], w1[k]) for k in keys if w0[k] != w1[k]})
    r = review.gt_save(dict(q, entry=dict(entry(3, 16, **{"class": "plane"}), id=i), gen=G()))
    w2 = stored(c)[i]
    check("its last frame moved: only that one is written again", r[0] == 200 and all(w2[k] == w0[k] for k in keys if k.endswith("beg"))
          and (w2["seg_end"], w2["k_end"], w2["time_end"] != "written before too") == (b, 6, True), w2)

    # a label whose last frame is not in the folder
    c.remove(b, said=False)
    now(c)
    gt = review.gt_list(q)
    m = gt["entries"][0] if gt["entries"] else {}
    check("its last frame is not in the folder: shown on its first frame, and said", (m.get("gbeg"), m.get("gend"), m.get("end_absent")) == (3, 3, True)
          and gt["absent"] == 0, m)
    r = review.gt_save(dict(q, entry=dict(entry(3, 3, **{"class": "star"}), id=i), gen=G()))
    w3 = stored(c)[i]
    check("... a change of its class: what is written for its last frame is NOT replaced by its first one", r[0] == 200 and w3["class"] == "star"
          and all(w3[k] == w2[k] for k in keys), {k: (w2[k], w3[k]) for k in keys if w2[k] != w3[k]})
    before = open(c.p.gt_file).read()
    r = review.gt_save(dict(q, entry=dict(entry(3, 5), id=i), gen=G()))
    r_ = review.gt_save(dict(q, entry=dict(entry(2, 3), id=i), gen=G()))
    check("... its frames cannot be changed there: refused, and why", r[0] == 409 and r_[0] == 409 and "last frame" in r[1]["error"]
          and open(c.p.gt_file).read() == before, (r, r_))

    # a label whose first frame is not in the folder is not shown; a change of it is refused
    c = Cam(base, "2026-12-20")
    a, b = c.seg(T0 + 100, 10), c.seg(T0 + 200, 10, 10)
    q = {"folder": c.folder, "author": "tester"}
    G = lambda: [review.replay_info({"folder": [c.folder]})["gen"]]
    i = review.gt_save(dict(q, entry=entry(3, 14), gen=G()))[1]["id"]
    c.remove(a, said=False)
    now(c)
    gt = review.gt_list(q)
    before = open(c.p.gt_file).read()
    r = review.gt_save(dict(q, entry=dict(entry(0, 4), id=i), gen=G()))
    check("its first frame is not in the folder: not shown, counted, and a change of it is refused", gt["entries"] == [] and gt["absent"] == 1
          and r[0] == 409 and "first frame" in r[1]["error"] and open(c.p.gt_file).read() == before, (gt["entries"], r))

    # no label lands on the frames of a neighbour by its time
    c = Cam(base, "2026-12-21")
    a, b = c.seg(T0 + 100, 250), c.seg(T0 + 110, 250, 250)   # (b starts where a ends, to the frame)
    n = c.night()
    gone = name(T0 + 105)   # a segment that is not here, whose times are those of the frames of a
    check("a label on a segment that is not here: no place, even when another segment holds its time",
          n.label_g(gone, 3, T0 + 105.12) is None and n.label_g(a, 250, T0 + 110.0) is None and n.label_g(a, 249, 0) == 249)
    check("a label that names no segment is placed by its time, as before", n.label_g("", -1, T0 + 100 + 30 / 25) == 30 and n.label_g(None, -1, T0 + 100 + 30 / 25) == 30
          and n.label_g("", -1, T0 + 5000) is None)

    # a label on frames whose images were removed keeps its place
    c = Cam(base, "2026-12-22")
    a, b, d = c.seg(T0 + 100, 10), c.seg(T0 + 200, 10, 10), c.seg(T0 + 300, 10, 20)
    q = {"folder": c.folder, "author": "tester"}
    G = lambda: [review.replay_info({"folder": [c.folder]})["gen"]]
    gens = G()
    i = review.gt_save(dict(q, entry=entry(12, 25), gen=gens))[1]["id"]
    w0 = stored(c)[i]
    c.remove(b)
    now(c)
    gt = review.gt_list(dict(q, gen=gens[0]))
    info = review.replay_info({"folder": [c.folder], "gen": gens})
    check("the images of a segment removed (in the register): nothing moved, the label is where it was",
          "moved" not in gt and "moved" not in info and [(m["gbeg"], m["gend"]) for m in gt["entries"]] == [(12, 25)] and info["total"] == 30
          and info["bands"][1] == [10, 10, T0 + 200, 1], (gt["entries"], info["bands"]))
    r = review.gt_save(dict(q, entry=dict(entry(12, 25, **{"class": "plane"}), id=i), gen=gens))
    w1 = stored(c)[i]
    check("... a page opened before still writes, and what names the frames is as it was", r[0] == 200 and w1["class"] == "plane"
          and all(w1[k] == w0[k] for k in keys), w1)
    try:
        review.replay_frame({"folder": [c.folder], "g": ["13"]})
        got = None
    except replay.NotKept as ex:
        got = str(ex)
    check("... its image: not kept", got is not None and "not kept" in got, got)


def test_found(base):
    print("what a review of the code found")
    # the clock put back between two launches: the segments are not in the order of their times
    c = Cam(base, "2026-12-24")
    c.launch(1)
    a, b = c.seg(T0 + 1000, 10), c.seg(T0 + 1100, 10, 10)
    c.announce(a, 0)
    c.announce(b, 10)
    c.launch(2)
    d, e = c.seg(T0, 10), c.seg(T0 + 100, 10, 10)
    c.announce(d, 0)
    c.announce(e, 10)
    n = c.night()
    at = lambda t: what(n, n.g_from_utc(t))
    check("the frame at a time, in a night whose segments are not in the order of their times",
          order(n) == [a, b, d, e] and at(T0 + 1100 + 3 / 25) == (b, 3) and at(T0 + 100 + 4 / 25) == (e, 4) and at(T0 + 2 / 25) == (d, 2)
          and at(T0 + 1000 + 5 / 25) == (a, 5) and at(T0 - 50) == (d, 0), [at(T0 + 1100 + 3 / 25), at(T0 + 100 + 4 / 25), at(T0 + 2 / 25)])
    check("... a label that names no segment is placed there by its time", what(n, n.label_g("", -1, T0 + 100 + 4 / 25)) == (e, 4)
          and what(n, n.label_g(None, -1, T0 + 1000 + 5 / 25)) == (a, 5))
    check("a label that names a file of another kind of night, which is not here: no place by its time either",
          n.label_g("FF_HR000A_20261218_132000_000_0000000.fits", 3, T0 + 100 + 4 / 25) is None and n.label_g("video.mp4", 0, T0 + 2 / 25) is None)

    # a frame the page numbered after the state it names
    c = Cam(base, "2026-12-25")
    a, b = c.seg(T0 + 100, 10), c.seg(T0 + 200, 10, 10)
    q = {"folder": c.folder, "author": "tester"}
    old = review.replay_info({"folder": [c.folder]})["gen"]
    d = c.seg(T0 + 400, 10, 20)
    now(c)
    kept, review.display_png = review.display_png, lambda data, meta, q: (b"", meta)
    try:
        meta = review.replay_frame({"folder": [c.folder], "g": ["25"], "gen": [old]})[1]
        check("a frame is given with the state it has its number in; the state the page names holds: nothing moved",
              meta["gen"] != old and replay.GEN_RE.fullmatch(meta["gen"]) and meta["total"] == 30 and "moved" not in meta and meta["segment"] == d, meta)
        r = review.gt_save(dict(q, entry=entry(22, 25), gen=[old]))
        check("a label on frames numbered after every state the page names: refused (409, moved), nothing written",
              r[0] == 409 and r[1].get("moved") is True and not os.path.exists(c.p.gt_file), r)
        r = review.gt_save(dict(q, entry=entry(22, 25), gen=[old, meta["gen"]]))
        check("... with the state of the frame shown: saved", r[0] == 200 and stored(c)[r[1]["id"]]["seg_end"] == d, r)
        c.seg(T0 + 300, 10, 20)   # comes before d: frame 25 is another frame now
        now(c)
        m2 = review.replay_frame({"folder": [c.folder], "g": ["25"], "gen": [meta["gen"]]})[1]
        m3 = review.replay_frame({"folder": [c.folder], "g": ["5"], "gen": [old]})[1]
        check("a frame asked with a state that does not stand any more: said with the frame (moved)", m2.get("moved") is True and m2["segment"] != d
              and "moved" not in m3, (m2, m3))
        r = review.gt_save(dict(q, entry=entry(22, 26), gen=[old, meta["gen"]]))
        check("... and a label made with it is refused", r[0] == 409 and r[1].get("moved") is True, r)
    finally:
        review.display_png = kept
    # the newest frame of a night followed: its state is what lets a label be made on it
    c.grow(d, 5)
    now(c)
    held = review.replay_info({"folder": [c.folder]})["gen"]
    c.grow(d, 5)
    review.display_png = lambda data, meta, q: (b"", meta)
    try:
        last = review.replay_frame({"folder": [c.folder], "g": ["-1"], "gen": [held]})[1]
    finally:
        review.display_png = kept
    r0 = review.gt_save(dict(q, entry=entry(last["g"], last["g"]), gen=[held]))
    r1 = review.gt_save(dict(q, entry=entry(last["g"], last["g"]), gen=[held, last["gen"]]))
    check("the newest frame (g = -1), come after what the page holds: a label on it is saved with the state of that frame, refused without",
          "moved" not in last and last["g"] == last["total"] - 1 and r0[0] == 409 and r1[0] == 200, (last, r0, r1))
    cur = review.replay_info({"folder": [c.folder]})["gen"]
    r = review.gt_proposal(dict(q, file={"format": "meteorlink-catalog-labels", "entries": []}))
    check("a file of labels compared with the night: the state its rows are numbered in is given", r[0] == 200 and r[1].get("gen") == cur, r)

    # a last frame that comes back between what the page read and what it saves
    c = Cam(base, "2026-12-26")
    a, b = c.seg(T0 + 100, 10), c.seg(T0 + 200, 10, 10)
    q = {"folder": c.folder, "author": "tester"}
    G = lambda: [review.replay_info({"folder": [c.folder]})["gen"]]
    i = review.gt_save(dict(q, entry=entry(3, 14), gen=G()))[1]["id"]
    w0 = stored(c)[i]
    os.rename(os.path.join(c.p.recording, b), os.path.join(base, "aside.bin"))
    now(c)
    shown = review.gt_list(q)["entries"][0]
    gens = G()
    os.rename(os.path.join(base, "aside.bin"), os.path.join(c.p.recording, b))   # (it comes after the others: what the page read holds)
    now(c)
    keys = [k + t for t in ("beg", "end") for k in ("seg_", "k_", "utc_", "time_", "frame_")]
    r = review.gt_save(dict(q, entry=dict(shown, **{"class": "plane"}), gen=gens))
    w1 = stored(c)[i]
    check("the last frame of a label came back since the page read it on its first frame: a change of class does NOT write that first frame over it",
          shown.get("end_absent") is True and (shown["gbeg"], shown["gend"]) == (3, 3) and r[0] == 200 and w1["class"] == "plane"
          and all(w1[k] == w0[k] for k in keys), (r, {k: (w0[k], w1[k]) for k in keys if w0[k] != w1[k]}))
    before = open(c.p.gt_file).read()
    r = review.gt_save(dict(q, entry=dict(shown, gend=5), gen=gens))
    check("... and a change of its frames made on what the page showed is refused, nothing written", r[0] == 409 and open(c.p.gt_file).read() == before, r)
    r = review.gt_save(dict(q, entry=dict(review.gt_list(q)["entries"][0], gend=15), gen=G()))
    check("... read again, its frames are changed", r[0] == 200 and stored(c)[i]["k_end"] == 5, r)
    w2 = stored(c)[i]
    r = review.gt_save(dict(q, entry=dict(review.gt_list(q)["entries"][0], end_absent=True, **{"class": "star"}), gen=G()))
    r_ = review.gt_save(dict(q, entry=dict(review.gt_list(q)["entries"][0], end_absent=True, gend=3), gen=G()))
    check("a label sent with end_absent whose last frame never was absent: its frames are never cut to the first one (refused, or left as written)",
          r[0] == 409 and r_[0] == 200 and all(stored(c)[i][k] == w2[k] for k in keys), (r, r_))

    # a night without a segment
    idx = replay.Index([], [], 0, 1)
    check("the segments by time of a night without one", idx.by_time() == [] and replay.Night.g_from_utc(c.night(), T0 + 100) is not None)


def test_tracks(base):
    print("the tracks of FMDT follow the numbers")
    c = Cam(base, "2026-12-23")
    lid = dt.datetime.fromtimestamp(T0 + 1000, dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
    c.seg(T0 + 1000, 100)
    c.seg(T0 + 1100, 100, 100)
    c.put(c.p.fmdt_index, "FMDT_Session,FMDT_Frame,Frame_Index,x\n" + "".join("1,%d,%d,1\n" % (k, k) for k in range(200)))
    run = os.path.join(c.p.runs, "%s_run_1" % lid)
    os.makedirs(run)
    c.put(os.path.join(run, "command.txt"), "fmdt-detect\n")
    c.put(os.path.join(run, "tracks.txt"), "# Id || Begin: Frame | x | y || End: Frame | x | y || Object type\n"
          "   1 ||   120 | 1.0 | 2.0 ||   130 | 3.0 | 4.0 || meteor\n   2 ||    20 | 1.0 | 2.0 ||    25 | 3.0 | 4.0 ||   star\n")
    q = {"folder": [c.folder], "all": ["1"]}
    first = review.replay_info(q)
    where = lambda r: sorted((t["tid"], t["gbeg"], t["gend"]) for t in r["detected"])
    check("the tracks of a run that ended are on the timeline", where(first) == [(1, 120, 130), (2, 20, 25)], first["detected"])
    c.seg(T0 + 1200, 50, 200)
    now(c)
    again = review.replay_info(dict(q, gen=[first["gen"]]))
    check("a segment after the others: the same tracks, kept", where(again) == where(first) and "moved" not in again)
    c.seg(T0, 7)   # an older name, no record: 7 frames before every other
    now(c)
    moved = review.replay_info(dict(q, gen=[first["gen"]]))
    check("frames changed their numbers: the tracks kept are placed again, with the numbers of the timeline given with them",
          where(moved) == [(1, 127, 137), (2, 27, 32)] and moved.get("moved") is True and moved["total"] == 257, (where(moved), moved.get("moved")))


def csv_of(c, seg, times, fi0=0):
    """The .csv of a segment written again with these times, one per frame."""
    c.put(os.path.join(c.p.recording, os.path.splitext(seg)[0] + ".csv"), "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n" + "".join(
        "%s,1,OK,%d,1\n" % (stamp(t), fi0 + k) for k, t in enumerate(times)))


def test_holes(base):
    print("the moments with no frame")
    c = Cam(base, "2026-11-20")
    c.seg(T0, 100)
    c.seg(T0 + 4, 100, 100)          # follows the first one: 100 frames at 25 per second
    c.seg(T0 + 600, 100)             # the recording was started again: Frame_Index from 0, ten minutes later
    d = c.seg(T0 + 604, 100, 100)
    n = c.night()
    check("a night without records: the recording started again is a hole, of the time missing between the two frames",
          n.holes() == [[200, 592.0, 1]], n.holes())
    check("... given with the timeline", review.replay_info({"folder": [c.folder]})["holes"] == [[200, 592.0, 1]])
    # frames lost inside a segment: 3 s missing before its frame 50, half a second before its frame 80
    csv_of(c, d, [T0 + 604 + k / 25 + (3 if k >= 50 else 0) + (0.5 if k >= 80 else 0) for k in range(100)], 100)
    n = c.night()
    check("time missing inside a segment: a hole from one second, not under", n.holes() == [[200, 592.0, 1], [350, 3.0, 0]], n.holes())
    idx = n.idx
    check("... not made again while the night does not change", n.holes() is n.holes(idx))
    # the segment being written grows, with a hole in what comes
    c.grow(d, 50)
    csv_of(c, d, [T0 + 604 + k / 25 + (3 if k >= 50 else 0) + (0.5 if k >= 80 else 0) + (10 if k >= 120 else 0) for k in range(150)], 100)
    n.segs[-1].csv_t = 0   # (its .csv is looked at once a second)
    n.refresh(max_age=0)
    check("the segment being written: the holes of its new frames come", n.holes() == [[200, 592.0, 1], [350, 3.0, 0], [420, 10.0, 0]], n.holes())

    # two launches known by their records, the clock put back between them
    c = Cam(base, "2026-11-21")
    c.launch(1)
    a = c.seg(T0 + 1000, 10)
    c.announce(a, 0)
    c.launch(2)
    b = c.seg(T0, 10)
    c.announce(b, 0)
    c.launch(3)
    e = c.seg(T0 + 0.4, 10)   # started again at once: no time missing
    c.announce(e, 0)
    n = c.night()
    check("records: each new launch is listed, whatever the time missing (negative: the clock was put back)",
          n.holes() == [[10, round(T0 - (T0 + 1000 + 9 / 25) - 0.04, 3), 1], [20, 0.0, 1]], n.holes())

    # a segment whose images were removed keeps its times: no hole
    c = Cam(base, "2026-11-22")
    a, b, d = c.seg(T0, 100), c.seg(T0 + 4, 100, 100), c.seg(T0 + 8, 100, 200)
    c.remove(b)
    n = c.night()
    check("images removed: no hole, the frames keep their times", n.holes() == [] and [s.gone for s in n.segs] == [False, True, False], n.holes())

    # times that are not read in a .csv are counted from the rate of the camera: a hole only when it is sure
    c2 = Cam(base, "2026-11-23")
    c2.seg(T0, 100, csv=False)
    c2.seg(T0 + 5.5, 100, csv=False)        # 1.5 s missing by the names: under what the rate is sure of
    c2.seg(T0 + 3600, 100, csv=False)       # an hour
    c2.seg(T0 + 3604, 100, 0)               # follows, and has a .csv
    c2.seg(T0 + 7200, 100, 100)             # an hour again, the segment before with a .csv
    c2.seg(T0 + 9000, 100, csv=False)       # and half an hour before one without
    n2 = c2.night()
    check("segments without .csv: no hole from a second or two, a hole from a long time, with or without a neighbour that has one",
          [h[0] for h in n2.holes()] == [200, 400, 500] and abs(n2.holes()[0][1] - 3590.5) < 0.1, n2.holes())

    # no video through a hole, nor of frames that were not kept
    had = review.video.available, review.video.plan
    review.video.available = lambda: "h264"
    review.video.plan = lambda night, a, b, s, *_: (a, b, 2, 2, None)
    try:
        def video(folder, a, b):
            try:
                return review.replay_video({"folder": [folder], "a": [str(a)], "b": [str(b)]})
            except review.video.VideoError as e:
                return str(e)
        r = video(c.folder, 90, 110)
        check("a video of frames that were not kept: refused, and said", isinstance(r, str) and "not kept" in r, r)
        r = video(c.folder, 10, 60)
        check("... of the frames before them: made", isinstance(r, dict) and r["frames"] == 51, r)
        hole = os.path.join(base, "2026-11-20", "East")
        r = video(hole, 190, 210)
        check("a video through a hole: refused, with the time missing", isinstance(r, str) and "9 min 52 s" in r and "frames 200 and 201" in r, r)
        r, r2 = video(hole, 150, 199), video(hole, 200, 240)
        check("... of each side: made", isinstance(r, dict) and isinstance(r2, dict), (r, r2))
    finally:
        review.video.available, review.video.plan = had


def main():
    base = os.path.realpath(tempfile.mkdtemp(prefix="ml-numbers-"))
    kept, gt_dir = host.host(), review.GT_DIR
    try:
        host.set_host(Nights(base))
        review.GT_DIR = os.path.join(base, "state", "ground_truth")
        replay.set_traj_dir(replay.TRAJ_IN_RUN, os.path.join(base, "state", "traj_cache"))
        test_order(os.path.join(base, "nights"))
        test_removed(os.path.join(base, "nights"))
        test_gen(os.path.join(base, "nights"))
        test_whole(os.path.join(base, "nights"))
        test_labels(os.path.join(base, "nights"))
        test_found(os.path.join(base, "nights"))
        test_tracks(os.path.join(base, "nights"))
        test_holes(os.path.join(base, "nights"))
    finally:
        host.set_host(kept)
        review.GT_DIR = gt_dir
        shutil.rmtree(base, ignore_errors=True)
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
