#!/usr/bin/env python3
"""The keeper in witness mode (meteorlink/recording/keeper.py): it writes the events of a launch and tells what
could go, and removes nothing.

    python3 dev/test_keeper.py

A launch made up in a temporary folder and played turn after turn: segments that close, the index of FMDT and its
logs that grow, a run that is killed, another one, the end. No disk, no camera, no FMDT.
"""

import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.recording import events, host, keep, keeper, launches, layout, logz, replay, segz  # noqa: E402
import test_keep as tk  # noqa: E402  (the log of a frame, as FMDT writes it)
import test_numbers as tn  # noqa: E402

FAILS = []
N = [0]
FB, FPS, SEG = 48, 25, 100   # bytes of a frame, frames per second, frames of a segment
CSV_HEAD = "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n"
IDX_HEAD = "FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black\n"


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:500]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


frame_of = lambda fi: (hashlib.sha256(b"frame %d" % fi).digest() * 2)[:FB]
ut = lambda fi: tn.stamp(tn.T0 + fi / FPS)


class Launch:
    """One launch in the folder of a camera, as the night runner and a driver leave it, built piece by piece."""

    def __init__(self, base, name="night", n=1, packed=True, mode="full"):
        self.folder = os.path.join(base, name, "East")
        self.p = layout.Paths(self.folder, layout=2)
        for d in (self.p.recording, self.p.acquisition, self.p.runs):
            os.makedirs(d)
        with open(os.path.join(base, name, "night.json"), "w") as f:
            f.write("{}")
        with open(os.path.join(self.p.acquisition, "session_%s.json" % tn.stamp(tn.T0)), "w") as f:
            json.dump({"width": 8, "height": 4, "frame_bytes": FB, "pixel_format": "Mono12p", "resulting_frame_rate": FPS}, f)
        with open(os.path.join(self.p.acquisition, "session_%s.json" % tn.stamp(tn.T0 - 500)), "w") as f:   # (a launch of before)
            json.dump({"width": 8, "height": 4, "frame_bytes": FB + 1, "pixel_format": "Mono12p", "resulting_frame_rate": 50}, f)
        self.n, self.packed, self.base, self.name = n, packed, base, "L%d" % n
        self.log = os.path.join(self.p.acquisition, launches.LOG)
        self.rec = {"version": 1, "n": n, "launch": self.name, "mode": mode, "boot_id": "boot-1", "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(tn.T0 - 0.5)), "mono": 0.0,
                    "log_size": 0, "index_size": 0, "fmdt": [], "features": [], "driver": {"sid": 1}}
        launches.write(self.p.acquisition, self.rec, new=True)
        self.say("(II) night runner: " + launches.start_line(n, self.name, mode) + "driver acquire")
        with open(self.p.fmdt_index, "w") as f:
            f.write(IDX_HEAD)
        self.w, self.csv, self.frames, self.seen = None, None, 0, {}

    def say(self, text):
        with open(self.log, "a") as f:
            f.write("[2026-12-18T13:20:00Z] %s\n" % text)

    def note(self, **more):
        self.rec.update(more)
        launches.write(self.p.acquisition, self.rec)

    def record(self, upto, skip=()):
        """The driver records frames up to `upto` (not included), a segment every SEG frames."""
        for fi in range(self.frames, upto):
            if fi % SEG == 0:
                self.close()
                stem = "seg_" + ut(fi)
                path = os.path.join(self.p.recording, stem + (segz.EXT if self.packed else ".bin"))
                self.w = segz.Writer(path, 8, 4, "Mono12p", FB, codec="none") if self.packed else open(path, "wb")
                self.csv = open(os.path.join(self.p.recording, stem + ".csv"), "w")
                self.csv.write(CSV_HEAD)
                self.say("(II) segment %s first=%d" % (os.path.basename(path), fi))
            if fi in skip:
                continue
            self.w.write(frame_of(fi))
            self.csv.write("%s,%d,OK,%d,%d\n" % (ut(fi), 1000 + fi, fi, 77 * fi))
            self.csv.flush()
        self.frames = upto

    def close(self):
        if self.w is not None:
            self.w.close()
            self.csv.close()
            self.w = None

    def run(self, n, state="running"):
        d = os.path.join(self.p.runs, "%s_run_%d" % (self.name, n))
        if not os.path.isdir(d):
            os.makedirs(d)
            logs = os.path.join(self.base, "logs", "run%d" % n, "log")
            os.makedirs(logs)
            with open(os.path.join(d, "log_path.txt"), "w") as f:
                f.write(logs + "\n")
            with open(os.path.join(d, "command.txt"), "w") as f:
                f.write("fmdt-detect --trk-all --trk-ext-o 3 --trk-meteor-max 100 --log-path %s\n" % logs)
            self.rec["fmdt"].append({"run": n, "state": state, "t0": 0.0})
        else:
            for r in self.rec["fmdt"]:
                if r["run"] == n:
                    r["state"] = state
        self.note()
        return d

    def fmdt(self, run, fis, seen=None, table=True, first_frame=None, rows=True):
        """FMDT reads these Frame_Index in run `run`: a row in the index and a log for each. seen: {Frame_Index:
        [(track, type)]}."""
        d = os.path.join(self.p.runs, "%s_run_%d" % (self.name, run))
        with open(os.path.join(d, "log_path.txt")) as f:
            logs = f.read().strip()
        k = first_frame if first_frame is not None else len([n for n in os.listdir(logs) if n.endswith(".txt")])
        self.seen.update(seen or {})
        for fi in fis:
            cur, prev = self.seen.get(fi, []), self.seen.get(fi - 1, [])
            rois = [(i + 1, tid, typ, 10.0 + fi, 20.0) for i, (tid, typ) in enumerate(cur)]
            names = {tid: i + 1 for i, (tid, typ) in enumerate(prev)}
            with open(os.path.join(logs, "%05d.txt" % k), "w") as fo:
                fo.write("\n".join(tk.log(k, rois, [(names[tid], i + 1) for i, (tid, typ) in enumerate(cur) if tid in names], table=table)) + "\n")
            if rows:
                with open(self.p.fmdt_index, "a") as f:
                    f.write("%d,%d,%d,%d,%s,%d,0\n" % (run, k, fi, 1000 + fi, ut(fi), 77 * fi))
            k += 1

    def end_run(self, run, state="ended", clean=True, pack=False):
        d = self.run(run, state)
        with open(os.path.join(d, "tracks.txt"), "w") as f:
            f.write(tk.TRACKS % (1, tk.END if clean else ""))
        if pack:
            with open(os.path.join(d, "log_path.txt")) as f:
                logs = f.read().strip()
            logz.pack(logs, os.path.join(d, logz.NAME))
            shutil.rmtree(logs)

    def over(self):
        self.close()
        self.note(closed={"t": "2026-12-18T14:00:00Z", "by": self.n})

    def journal(self):
        try:
            with open(os.path.join(self.p.events, keeper.JOURNAL)) as f:
                return [json.loads(line) for line in f]
        except OSError:
            return []

    def kept(self):
        """The Frame_Index that are in the events of the camera, as intervals, each event verified."""
        return keep.merge([[s["first"], s["last"]] for s in (events.verify(self.p.events, n, deep=True) for n in events.names(self.p.events))])

    def images(self):
        out = {}
        for n in sorted(os.listdir(self.p.recording)):
            with open(os.path.join(self.p.recording, n), "rb") as f:
                out[n] = hashlib.sha256(f.read()).hexdigest()
        return out


def keeper_of(L, **kw):
    said = []
    k = keeper.Keeper(L.folder, L.n, margin_s=kw.pop("margin_s", 0.4), hole_s=kw.pop("hole_s", 1.0), buffer_s=kw.pop("buffer_s", 8.0),
                      say=said.append, boot="boot-1", grace_s=kw.pop("grace_s", 0.0), **kw)
    k.said = said
    return k


def would(L):
    """{segment: would its images go, by the last line of the journal that names it}"""
    out = {}
    for line in L.journal():
        if "would_remove" in line:
            out[line["segment"]] = line["would_remove"]
    return out


SNAPS = []   # (turn, the segments the journal says would go, the frames in an event) after each turn of play()


def never_too_early(L):
    """The turns of SNAPS where a segment 'would go' while a frame of it that is kept in the end was in no event."""
    final, bad = L.kept(), []
    for name, gone, have in SNAPS:
        for stem in gone:
            fi0 = int(round(seg_t(stem) * FPS))
            lost = keep.minus(keep.both(final, [[fi0, fi0 + SEG - 1]]), have)
            if lost:
                bad.append((name, stem, lost))
    return bad


def seg_t(stem):
    return dt.datetime.strptime(stem[4:], "%Y%m%d_%H%M%S.%f").replace(tzinfo=dt.timezone.utc).timestamp() - tn.T0


def play(L, k=None, stop_after=None):
    """The launch of the test, turn after turn (the keeper steps after each move when one is given). Frames 0..599:
    run 1 reads 5..249 (a meteor at 50..60, one at 190..215 across two segments, a star), is killed; nobody reads
    250..259 (a short hole); run 2 reads 260..399 (a meteor 300..305, a log without table at 350..352), ends by
    itself and its logs are packed; nobody reads 400..599 (a long hole)."""
    turns = []

    def turn(name):
        if k is not None:
            turns.append((name, k.step()))
            SNAPS.append((name, {s for s, w in would(L).items() if w}, list(k.have or [])))
        if stop_after == name:
            raise StopIteration(name)
    star = lambda a, b: {fi: [(2, "star")] for fi in range(a, b)}
    seen = star(5, 250)
    for fi in range(50, 61):
        seen[fi] = seen[fi] + [(5, "meteor")]
    for fi in range(190, 216):
        seen[fi] = seen[fi] + [(7, "meteor")]
    L.record(60)
    turn("first frames")
    L.run(1)
    L.fmdt(1, range(5, 40), seen)
    turn("run 1 starts")
    L.record(130)
    L.fmdt(1, range(40, 120), seen)
    turn("segment 0 closed")
    L.record(330)
    L.fmdt(1, range(120, 250), seen)
    turn("segments 1 and 2 closed")
    L.end_run(1, "killed", clean=False)
    turn("run 1 killed")
    L.run(2)
    seen2 = {fi: [(1, "meteor")] for fi in range(300, 306)}
    L.fmdt(2, range(260, 350), seen2)
    L.fmdt(2, range(350, 353), table=False)
    L.fmdt(2, range(353, 400))
    L.record(520)
    turn("run 2 reads")
    L.end_run(2, "ended", clean=True, pack=True)
    L.record(600)
    turn("run 2 ended and packed")
    L.note(detection={"state": "given_up"})
    turn("detection given up")
    L.over()
    turn("the launch is over")
    turn("once more")
    return turns


# what is to be kept of the launch of play(), with a margin of 10 frames and holes of 25 frames at most:
#   0..4, before FMDT read anything: a short hole -> 0..14 ;
#   meteor 50..60 -> 40..70 ; meteor 190..215 -> 180..225 ; the end of run 1, killed: its last 2 s (200..249) are
#   not examined, with the hole 250..259 a hole of 60 frames (long) ; meteor 300..305 -> 290..315 ;
#   the logs without table 350..352 -> a short hole, 340..362 ; 400..599 a long hole
KEPT = [[0, 14], [40, 70], [180, 225], [290, 315], [340, 362]]


def test_play(base):
    for buf in (0.0, 2.0):   # (a buffer of nothing: only the rule itself holds a segment back)
        del SNAPS[:]
        L = Launch(os.path.join(base, "early%d" % buf))
        play(L, keeper_of(L, buffer_s=buf))
        early = never_too_early(L)
        check("buffer of %g s: at no turn a segment 'would go' while a frame of it that is kept in the end was in no event" % buf,
              L.kept() == KEPT and not early and any(g for _, g, _ in SNAPS[:-3]), (early, [(n, sorted(g)) for n, g, _ in SNAPS]))
    L = Launch(os.path.join(base, "a"))
    k = keeper_of(L)
    check("the rate of the frames is the one of the session of this launch, not of a launch of before", k.step() and k.fps == 25 and k.fb == FB, (k.fps, k.fb))
    turns = play(L, k)
    by = dict(turns)
    check("every turn is done, and none says a problem", all(t["ok"] for n, t in turns[1:]) and not k.said, ([(n, t.get("why")) for n, t in turns], k.said))
    check("nothing is written before a segment is closed", by["run 1 starts"]["events"] == 0)
    check("the hole before FMDT started is written as soon as its segment is closed; the meteor waits until a run that is killed could not reach it any more",
          by["segment 0 closed"]["events"] == 1 and by["segment 0 closed"]["kept_frames"] == 15 and by["segments 1 and 2 closed"]["events"] == 1
          and by["segments 1 and 2 closed"]["kept_frames"] == 46, (by["segment 0 closed"], by["segments 1 and 2 closed"]))
    check("at the end: the events hold what is to be kept, each read back from the disk and verified", L.kept() == KEPT, L.kept())
    names = events.names(L.p.events)
    sheets = [events.read(L.p.events, n) for n in names]
    check("the meteor across two segments is one event, from both", [len(s["sources"]) for s in sheets] == [1, 1, 2, 2, 1], [s["sources"] for s in sheets])
    check("each event says why it is kept", [s["why"] for s in sheets] == [["not analysed"], ["meteor"], ["meteor"], ["meteor"], ["not analysed"]], [s["why"] for s in sheets])
    r = segz.Reader(events.images_path(L.p.events, names[2]))
    check("its frames are the frames of those Frame_Index", [bytes(r.read(i)) for i in range(r.refresh())] == [frame_of(fi) for fi in range(180, 226)])
    last = turns[-1][1]
    check("the frames of the launch: examined, not examined, none pending, none unknown",
          last["frames"] == {"examined": 245 - 50 + 140 - 3, "unexamined": 600 - (245 - 50 + 140 - 3), "pending": 0, "unknown": 0}, last["frames"])
    w = would(L)
    segs = sorted(w)
    check("the journal says for each segment whether its images would go: those that hold a long hole would not, nor those "
          "whose last frames are within the margin of one (a meteor found there later keeps its margin)",
          [w[s] for s in segs] == [True, False, False, False, False, False], w)
    why = {line["segment"]: line["why_not"] for line in L.journal() if "would_remove" in line}
    check("... and why", all(why[segs[i]] == ["a long hole FMDT did not look at, or next to one"] for i in (1, 2, 3, 5)), why)
    return L


def test_nothing_removed(base):
    L = Launch(os.path.join(base, "b"))
    play(L)
    before = L.images()
    L2 = Launch(os.path.join(base, "b2"))
    play(L2, keeper_of(L2))
    check("NOTHING of recording/ is removed nor changed by the keeper: the same files as without it", L2.images() == before and len(before) == 12)
    had = {n: os.path.getsize(os.path.join(L2.p.events, n)) for n in os.listdir(L2.p.events)}
    k = keeper_of(L2)
    t = k.step()
    check("a keeper started again on a launch that is over writes no event again", t["ok"] and t["events"] == 0 and L2.kept() == KEPT
          and {n: s for n, s in had.items() if n != keeper.JOURNAL} == {n: os.path.getsize(os.path.join(L2.p.events, n)) for n in os.listdir(L2.p.events) if n != keeper.JOURNAL})
    # a keeper that comes late, on a launch recorded without one: the same events
    k = keeper_of(L)
    t = k.step()
    check("a keeper that comes after the launch is over writes the same events in one turn", t["ok"] and L.kept() == KEPT and not k.said, (L.kept(), k.said))


def test_stops(base):
    for i, stop in enumerate(("segment 0 closed", "segments 1 and 2 closed", "run 1 killed", "run 2 reads", "run 2 ended and packed")):
        L = Launch(os.path.join(base, "s%d" % i))
        try:
            play(L, keeper_of(L), stop_after=stop)
        except StopIteration:
            pass
        # the keeper is gone; the launch goes on without it, then another keeper comes
        L2 = Launch(os.path.join(base, "s%db" % i))
        play(L2)
        shutil.rmtree(L2.p.events, ignore_errors=True)
        shutil.copytree(L.p.events, L2.p.events)
        if i == 1:   # (and it was killed while it wrote an event)
            with open(os.path.join(L2.p.events, "evt_%s_L1_F290.binz.part" % ut(290)), "w") as f:
                f.write("half")
        k = keeper_of(L2)
        t = k.step()
        check("a keeper killed after '%s', another one later: every frame to keep is in an event, none twice" % stop,
              t["ok"] and L2.kept() == KEPT and events.leftovers(L2.p.events) == []
              and sum(events.read(L2.p.events, n)["frames"] for n in events.names(L2.p.events)) == keep.count(KEPT), (L2.kept(), k.said))


def test_raw_and_labels(base):
    L = Launch(os.path.join(base, "raw"), packed=False)
    k = keeper_of(L)
    seg0 = "seg_" + ut(0)
    os.makedirs(L.p.ground_truth)
    with open(L.p.gt_file, "w") as f:
        json.dump({"entries": [{"id": "x1", "class": "meteor", "seg_beg": seg0, "k_beg": 80, "seg_end": "seg_" + ut(100), "k_end": 5},
                               {"id": "x2", "class": "plane", "seg_beg": "seg_" + ut(400), "k_beg": 50, "k_end": 60},
                               {"id": "x3", "class": "meteor", "seg_beg": "seg_20200101_000000.000000", "k_beg": 0, "k_end": 1}]}, f)
    play(L, k)
    check("[raw] segments that are not compressed: the same events, and the passages people labelled (with their margin)",
          L.kept() == keep.merge(KEPT + [[70, 115], [440, 470]]) and not k.said, (L.kept(), k.said))
    names = events.names(L.p.events)
    check("[raw] ... in .bin files, and a label says so in the sheet of its event", all(events.images_path(L.p.events, n).endswith(".bin") for n in names)
          and any("label" in events.read(L.p.events, n)["why"] for n in names))
    with open(L.p.gt_file, "w") as f:
        f.write("{not json")
    k = keeper_of(L)
    k.step()
    w = [line for line in L.journal() if "would_remove" in line][-6:]
    check("labels that cannot be read: no segment would go", all(not line["would_remove"] and any("labels" in x for x in line["why_not"]) for line in w), w)


def test_left_alone(base):
    # a segment whose .csv does not say what the index says of its frames; one whose first frame is not the one announced
    L = Launch(os.path.join(base, "odd"))
    play(L)
    p = os.path.join(L.p.recording, "seg_" + ut(100) + ".csv")
    with open(p) as f:
        text = f.read()
    with open(p, "w") as f:
        f.write(text.replace(",1150,OK,150,", ",9999,OK,150,"))
    k = keeper_of(L)
    t = k.step()
    left = [line for line in L.journal() if "left_alone" in line]
    check("a segment whose .csv and the index do not say the same of a frame is left alone, and said",
          t["ok"] and len(left) == 1 and "frame 150" in left[0]["left_alone"] and any("left alone" in x for x in k.said), (left, k.said))
    w = would(L)
    check("... it is said not to go, and neither would the segments next to it (what it holds is not known)",
          [w[x] for x in sorted(w)] == [False, False, False, False, False, False], w)
    check("... no event is made of its frames, the others are kept as before (a meteor that goes on in the next segment: that part of it)",
          L.kept() == [[0, 14], [40, 70], [200, 225], [290, 315], [340, 362]], L.kept())
    L = Launch(os.path.join(base, "odd2"))
    L.record(100)
    L.say("(II) segment seg_%s.binz first=%d" % (ut(100), 101))
    L.frames = 100
    L.w.close(); L.csv.close()
    stem = "seg_" + ut(100)
    w = segz.Writer(os.path.join(L.p.recording, stem + ".binz"), 8, 4, "Mono12p", FB, codec="none")
    with open(os.path.join(L.p.recording, stem + ".csv"), "w") as f:
        f.write(CSV_HEAD)
        for fi in range(100, 200):
            w.write(frame_of(fi))
            f.write("%s,%d,OK,%d,%d\n" % (ut(fi), 1000 + fi, fi, 77 * fi))
    w.close()
    L.w = None
    L.over()
    k = keeper_of(L)
    k.step()
    left = [line for line in L.journal() if "left_alone" in line]
    check("a segment whose first Frame_Index is not the one its driver announced is left alone", len(left) == 1 and "announced 101" in left[0]["left_alone"], left)
    # a launch nothing proves
    L = Launch(os.path.join(base, "odd3"))
    L.record(250)
    L.say("(II) night runner: started by hand, no record")
    L.over()
    k = keeper_of(L)
    t = k.step()
    check("a launch whose segments nothing proves: the keeper does nothing, and says why", not t["ok"] and not os.path.exists(L.p.events) and k.said, (t, k.said))
    k = keeper.Keeper(L.folder, 7, say=lambda text: None)
    check("a launch that has no record: the same", not k.step()["ok"] and not os.path.exists(L.p.events))


def test_problem_run(base):
    L = Launch(os.path.join(base, "gap"))
    L.record(300)
    L.run(1)
    seen = {fi: [(5, "meteor")] for fi in range(50, 61)}
    L.fmdt(1, range(0, 100), seen)
    L.fmdt(1, range(120, 200), first_frame=120, rows=False)   # logs 120.. with no log 100..119, and no row
    with open(L.p.fmdt_index, "a") as f:
        for k in range(100, 200):
            f.write("1,%d,%d,%d,%s,%d,0\n" % (k, k, 1000 + k, ut(k), 77 * k))
    L.end_run(1, "ended")
    L.over()
    k = keeper_of(L)
    t = k.step()
    check("a run whose logs do not follow each other: its frames are unknown, said, and no segment that holds one would go",
          t["ok"] and t["frames"]["unknown"] == 200 and any("nothing can be told" in x for x in k.said)
          and [would(L)[s] for s in sorted(would(L))] == [False, False, False], (t, k.said, would(L)))
    L = Launch(os.path.join(base, "noall"))
    L.record(200)
    d = L.run(1)
    with open(os.path.join(d, "command.txt"), "w") as f:
        f.write("fmdt-detect --trk-ext-o 3 --trk-meteor-max 100\n")
    L.fmdt(1, range(0, 200), {fi: [(5, "meteor")] for fi in range(50, 61)})
    L.end_run(1, "ended")
    L.over()
    k = keeper_of(L)
    t = k.step()
    check("a run started without --trk-all: none of its frames counts as examined, no event is made from its tracks",
          t["ok"] and t["frames"]["examined"] == 0 and L.kept() == [] and any("--trk-all" in x for x in k.said), (t, L.kept(), k.said))
    L = Launch(os.path.join(base, "second"))
    L.record(200)
    L.run(1)
    L.fmdt(1, range(0, 100))
    with open(L.p.fmdt_index, "a") as f:
        f.write(IDX_HEAD)
    L.over()
    k = keeper_of(L)
    t = k.step()
    check("a second header in the part of the index of the launch: nothing is told of its frames, nothing would go",
          not t["ok"] and "second header" in t["why"] and would(L) == {}, t)


def test_review(base):
    # a short hole whose next frame was not stored: it is whole all the same, and its margin holds the segment before
    del SNAPS[:]
    L = Launch(os.path.join(base, "skip"))
    k = keeper_of(L, buffer_s=0.0)
    step = lambda name: (k.step(), SNAPS.append((name, {s for s, w in would(L).items() if w}, list(k.have or []))))
    L.record(100)
    L.run(1)
    L.fmdt(1, range(0, 100))
    L.end_run(1, "ended")
    step("run 1")
    L.record(330, skip={105})
    L.run(2)
    L.fmdt(2, range(106, 200))
    step("run 2 starts")
    L.fmdt(2, range(200, 320))
    step("run 2 reads")
    L.record(450)
    L.fmdt(2, range(320, 440))
    step("more")
    mid = L.kept()
    L.end_run(2, "ended")
    L.over()
    step("over")
    step("over again")
    early = never_too_early(L)
    check("a short hole before a frame that was not stored: kept while the launch runs, and never a segment gone too early",
          mid == [[90, 104], [106, 114]] and L.kept() == mid + [[430, 449]] and not early and not k.said, (mid, L.kept(), early, k.said))
    # a label that starts in a closed segment and ends in the one that is still open
    L = Launch(os.path.join(base, "lab"))
    k = keeper_of(L, buffer_s=0.0)
    os.makedirs(L.p.ground_truth)
    with open(L.p.gt_file, "w") as f:
        json.dump({"entries": [{"id": "x1", "class": "meteor", "seg_beg": "seg_" + ut(100), "k_beg": 95, "seg_end": "seg_" + ut(200), "k_end": 5},
                               {"id": "x0", "class": "meteor"}]}, f)
    L.record(250)
    L.run(1)
    L.fmdt(1, range(0, 240))
    k.step()
    k.step()
    w = {line["segment"]: line for line in L.journal() if "would_remove" in line}
    check("a label that goes on in a segment still open holds its first segment back; a label that names no segment is said",
          w.get("seg_" + ut(0), {}).get("would_remove") is True and "seg_" + ut(100) not in {s for s, x in w.items() if x["would_remove"]}
          and any("name no segment" in x for x in k.said), (w, k.said))
    L.end_run(1, "ended")
    L.over()
    k.step()
    check("... and once that segment is closed the label is an event", L.kept() == [[185, 215], [230, 249]] and would(L)["seg_" + ut(100)] is True, (L.kept(), would(L)))
    # a raw segment with one image more than rows (the driver killed between the image and its row)
    L = Launch(os.path.join(base, "torn"), packed=False)
    L.record(200)
    L.run(1)
    L.fmdt(1, range(0, 200))
    L.end_run(1, "ended")
    L.over()
    with open(os.path.join(L.p.recording, "seg_" + ut(100) + ".bin"), "ab") as f:
        f.write(frame_of(200))
    k = keeper_of(L)
    k.step()
    left = [line for line in L.journal() if "left_alone" in line]
    check("a segment that holds an image without its row is left alone", len(left) == 1 and left[0]["segment"] == "seg_" + ut(100) and "one row for each" in left[0]["left_alone"], left)
    # rows of the index that come after the segment was read are compared too
    L = Launch(os.path.join(base, "late"))
    k = keeper_of(L, buffer_s=0.0)
    L.record(250)
    L.run(1)
    L.fmdt(1, range(0, 50))
    k.step()
    with open(L.p.fmdt_index, "a") as f:
        for fi in range(50, 240):
            f.write("1,%d,%d,%d,%s,%d,0\n" % (fi, fi, 1000 + fi + (fi == 70), ut(fi), 77 * fi))
    L.fmdt(1, range(50, 240), rows=False)
    k.step()
    left = [line for line in L.journal() if "left_alone" in line]
    check("a row of the index that comes after its segment was read and does not say what the .csv says: the segment is left alone",
          len(left) == 1 and "frame 70" in left[0]["left_alone"] and not any(would(L).values()), (left, would(L)))
    # a driver that is gone while the record still says FMDT runs: the run is not closed before the grace is over
    L = Launch(os.path.join(base, "grace"))
    L.record(200)
    L.run(1)
    L.fmdt(1, range(0, 150), {fi: [(5, "meteor")] for fi in range(140, 150)})
    L.close()
    L.note(driver={"sid": 0x7ffffff0})   # (no such session: the driver is gone)
    k = keeper_of(L, grace_s=3600.0)
    t = k.step()
    check("the driver is gone and the record is not closed: the launch is not over yet, the run that still runs is not closed",
          t["ok"] and not t["over"] and not k.runs[1].final and L.kept() == [], (t, L.kept()))
    k.grace_s = 0.0
    t = k.step()
    check("... after the grace it is: the meteor cut by the end is kept", t["over"] and k.runs[1].final and L.kept() == [[130, 159]], (t, L.kept()))


def test_review2(base):
    # a .csv that cannot be read for a moment: the segment is asked again, not left alone; meanwhile its neighbours stay
    L = Launch(os.path.join(base, "eio"))
    play(L)
    p = os.path.join(L.p.recording, "seg_" + ut(100) + ".csv")
    os.chmod(p, 0)
    k = keeper_of(L)
    try:
        t = k.step()
    finally:
        os.chmod(p, 0o644)
    w = would(L)
    check("a .csv that cannot be read now: its segment is not left alone, the turn says it, and the segments next to it would not go",
          (os.geteuid() == 0) or (t["ok"] and t["unread"] == 1 and not [x for x in L.journal() if "left_alone" in x]
                                  and w["seg_" + ut(0)] is False and w["seg_" + ut(200)] is False), (t, w))
    t = k.step()
    check("... read at the next turn: the events are all there", t["unread"] == 0 and L.kept() == KEPT and t["missing"] == 0, (t, L.kept()))
    # the logs of a run cannot be read for a moment: nothing is told of its frames, the turn says it, and it is asked again
    L = Launch(os.path.join(base, "eio2"))
    play(L)
    d = os.path.join(L.base, "logs", "run1", "log")
    os.chmod(d, 0)
    k = keeper_of(L)
    try:
        t = k.step()
    finally:
        os.chmod(d, 0o755)
    check("the logs of a run cannot be read now: the turn says so, the run is not closed, no event is written and no segment is judged",
          (os.geteuid() == 0) or (not t["ok"] and t["unread"] == 1 and not k.runs[1].final and would(L) == {} and L.kept() == []), (t, would(L)))
    t = k.step()
    check("... read at the next turn: the events are the same as ever", t["ok"] and t["unread"] == 0 and L.kept() == KEPT, (t, L.kept()))
    L = Launch(os.path.join(base, "eio3"))
    play(L)
    d = os.path.join(L.p.runs, "L1_run_2")
    os.chmod(d, 0)
    k = keeper_of(L)
    try:
        t = k.step()
    finally:
        os.chmod(d, 0o755)
    check("the options of a run cannot be read now: the run is not taken for one without options, nothing is written, it is asked again",
          (os.geteuid() == 0) or (not t["ok"] and t["unread"] == 1 and not k.runs[2].final and L.kept() == [] and any("asked again" in x for x in k.said)), (t, k.said))
    t = k.step()
    check("... read at the next turn: the events are the same as ever", t["ok"] and L.kept() == KEPT, (t, L.kept()))
    # another launch came after this one while its driver still lives: this one is not over
    L = Launch(os.path.join(base, "alive"))
    L.record(250)
    L.run(1)
    L.fmdt(1, range(0, 240))
    L.note(driver={"sid": os.getsid(0)})   # (a session that lives: ours)
    launches.write(L.p.acquisition, dict(L.rec, n=2, launch="L2", fmdt=[], alive_before=[1], t=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(tn.T0 + 10)), log_size=os.path.getsize(L.log),
                                         index_size=os.path.getsize(L.p.fmdt_index)), new=True)
    L.say("(II) night runner: " + launches.start_line(2, "L2", "full") + "driver acquire")
    k = keeper_of(L)
    t = k.step()
    check("a launch whose driver still lives is not over, even when another launch came after it: its last segment is not read",
          t["ok"] and not t["over"] and k.segs["seg_" + ut(200)].fis is None and k.segs["seg_" + ut(100)].fis is not None, (t, k.said))
    # the time of the record as the night runner writes it; one that cannot be read
    L = Launch(os.path.join(base, "t"))
    L.record(100)
    L.note(t="yesterday")
    L.over()
    k = keeper_of(L)
    t = k.step()
    check("a record that does not tell when the launch started: nothing is done, and it is said", not t["ok"] and any("when it started" in x for x in k.said), (t, k.said))


def test_tool_read_only(base):
    from meteorlink.campaign import disks
    L = Launch(os.path.join(base, "tro"))
    play(L)
    had = tree(os.path.join(base, "tro"))
    conf = os.path.join(base, "conf", "campaign.toml")
    old = dict(disks.CFG)
    disks.CFG.update(config=conf, base=None)
    try:
        c = disks.load()[0]
        disks.save(dict(c, folders=c["folders"] + [{"disk": "", "path": os.path.join(base, "tro"), "write": False, "default": False}]))
    finally:
        disks.CFG.clear()
        disks.CFG.update(old)
    env = dict(os.environ, METEORLINK_CAMPAIGN_CONFIG=conf, HOME=os.path.join(base, "home"), PYTHONDONTWRITEBYTECODE="1")
    env.pop("XDG_CONFIG_HOME", None)
    env.pop("METEORLINK_CAMPAIGN_BASE", None)
    r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), L.folder, "--launch", "1", "--once"],
                       capture_output=True, text=True, env=env, timeout=60)
    check("the program in a folder the configuration of Campaign marks read only: it ends at once and writes nothing",
          r.returncode == 3 and tree(os.path.join(base, "tro")) == had and "read only" in r.stderr, (r.returncode, r.stderr[-300:]))


class Closed(host.Host):
    def __init__(self, folder):
        self.folder = folder

    def read_only(self, path, tree=False):
        return "marked so by the test" if (os.path.abspath(path) + os.sep).startswith(self.folder + os.sep) else None


def tree(folder):
    out = {}
    for d, dirs, files in os.walk(folder):
        for n in files + dirs:
            p = os.path.join(d, n)
            out[os.path.relpath(p, folder)] = os.path.getsize(p) if os.path.isfile(p) else "dir"
    return out


def test_read_only(base):
    L = Launch(os.path.join(base, "ro"))
    play(L)
    had = tree(os.path.join(base, "ro"))
    old = host.HOST[0]
    host.set_host(Closed(os.path.join(base, "ro")))
    try:
        k = keeper_of(L)
        t = k.step()
    finally:
        host.set_host(old)
    check("in a folder that is read only the keeper writes nothing: no event, no journal, no folder",
          tree(os.path.join(base, "ro")) == had and not os.path.exists(L.p.events) and any("read only" in x for x in k.said), (t, k.said))


def test_program(base):
    L = Launch(os.path.join(base, "prog"))
    play(L)
    cmd = [sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), L.folder, "--launch", "1", "--margin", "0.4", "--hole", "1", "--buffer", "8",
           "--boot", "boot-1", "--every", "0.2"]
    L0 = L.folder
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    check("the program: it follows the launch to its end, writes the events and ends", r.returncode == 0 and out.get("ok") and L.kept() == KEPT, (r.returncode, r.stdout[-300:], r.stderr[-300:]))
    j = L.journal()
    check("... its journal starts and ends, and says the mode", j[0].get("keeper") == "started" and j[0].get("mode") == "witness" and j[-1].get("keeper") == "ended", (j[:1], j[-1:]))
    import fcntl
    fd = os.open(os.path.join(L.p.events, keeper.LOCK), os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        r = subprocess.run(cmd + ["--once"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    finally:
        os.close(fd)
    check("one keeper at a time for a camera: a second one ends at once", r.returncode == 4 and "another keeper" in r.stderr, (r.returncode, r.stderr[-200:]))
    L = Launch(os.path.join(base, "prog2"))
    L.record(250)
    L.say("(II) night runner: started by hand, no record")
    L.over()
    r = subprocess.run([x if x != L0 else L.folder for x in cmd], cwd=ROOT, capture_output=True, text=True, timeout=60)
    check("a launch nothing proves, once it is over: the program ends (and does not hold the lock for ever)", r.returncode == 1 and "does nothing" in r.stderr, (r.returncode, r.stderr[-200:]))


def test_stop_and_earlier(base):
    # the line of an event is in the journal as soon as the event is written, and a keeper asked to end writes no more
    L = Launch(os.path.join(base, "beat"))
    play(L)
    k = keeper_of(L)
    seen = []
    k.beat = lambda: seen.append([x.get("event") for x in L.journal() if x.get("event")] == events.names(L.p.events))
    t = k.step()
    check("the line of an event is in the journal as soon as the event is written (a turn may write for minutes), and the keeper says it goes on",
          t["ok"] and len(seen) == len(events.names(L.p.events)) > 1 and all(seen), (seen, t))
    L = Launch(os.path.join(base, "stop"))
    play(L)
    k = keeper_of(L)
    keeper.Keeper.stopping = True
    try:
        t = k.step()
    finally:
        keeper.Keeper.stopping = False
    check("a keeper that is asked to end starts no event, and its turn says so", t.get("stopped") and not events.names(L.p.events) and t["missing"] > 0, t)
    check("... the next keeper writes them all", keeper_of(L).step()["ok"] and L.kept() == KEPT, L.kept())
    # a disk that has not the room of an event: not started, said, written at a later turn
    L = Launch(os.path.join(base, "room"))
    play(L)
    k = keeper_of(L)
    real = keeper.shutil.disk_usage
    keeper.shutil.disk_usage = lambda path: type("U", (), {"free": keeper.ROOM_LEFT + 10})()
    try:
        t = k.step()
    finally:
        keeper.shutil.disk_usage = real
    check("a disk that has not the room of an event and some more: no event is started, it is said, and no segment would go",
          t["ok"] and not events.names(L.p.events) and t["missing"] > 0 and any("no room on the disk" in x for x in k.said)
          and t["would_remove"] < len(k.order), (t, k.said))
    k.failed.clear()
    check("... with room again the events are written", k.step()["ok"] and L.kept() == KEPT, L.kept())
    # the program, asked to end while it waits between two turns of a launch that goes on: it ends at once
    L = Launch(os.path.join(base, "term"))
    L.record(250)
    L.run(1)
    L.fmdt(1, range(0, 240))
    L.note(driver={"sid": os.getsid(0)})   # (a session that lives: ours)
    p = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), L.folder, "--launch", "1", "--margin", "0.4", "--hole", "1",
                          "--buffer", "8", "--boot", "boot-1", "--every", "30"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    t0 = time.time()
    while time.time() - t0 < 20 and not os.path.exists(os.path.join(L.p.events, keeper.STATE)):
        time.sleep(0.05)
    time.sleep(0.3)
    t1 = time.time()
    p.terminate()
    try:
        rc = p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = None
    j = [x for x in L.journal() if x.get("keeper")]
    check("the program asked to end (SIGTERM) while it waits for its next turn ends at once, with code 1 and a last line that says it was stopped",
          rc == 1 and time.time() - t1 < 5 and [x["keeper"] for x in j] == ["started", "ended"] and j[-1].get("why") == "stopped", (rc, time.time() - t1, j))
    # the runner was started again: the keeper of launch 1 died with it. The keeper of launch 2 finishes launch 1
    L = Launch(os.path.join(base, "again"))
    play(L)
    launches.write(L.p.acquisition, dict(L.rec, n=2, launch="L2", fmdt=[], t=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(tn.T0 + 3600)),
                                         log_size=os.path.getsize(L.log), index_size=os.path.getsize(L.p.fmdt_index),
                                         closed={"t": "2026-12-18T15:00:00Z", "by": 2}), new=True)
    L.say("(II) night runner: " + launches.start_line(2, "L2", "full") + "driver acquire")
    cmd = [sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), L.folder, "--launch", "2", "--margin", "0.4", "--hole", "1", "--buffer", "8",
           "--boot", "boot-1", "--every", "0.2"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    j = L.journal()
    one = [x for x in j if x.get("launch") == 1 and x.get("keeper")]
    check("the keeper of a launch finishes the launches before it that no keeper finished (the runner was started again): their events are written",
          L.kept() == KEPT and [x["keeper"] for x in one] == ["started", "ended"] and one[0].get("after") == 2 and one[1].get("ok") and one[1].get("over")
          and not one[1].get("missing") and "launch 1, left unfinished" in r.stderr, (r.returncode, L.kept(), one, r.stderr[-400:]))
    check("... after its own launch, whose line comes first", [x.get("launch") for x in j if x.get("keeper") == "ended"] == [2, 1], [(x.get("launch"), x.get("keeper")) for x in j if x.get("keeper")])
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    check("... and once only: a launch a keeper ended well is not done again",
          len([x for x in L.journal() if x.get("launch") == 1 and x.get("keeper") == "started"]) == 1 and "left unfinished" not in r.stderr, r.stderr[-300:])


def gone(L):
    """The segments of the launch whose file of images is not there any more."""
    have = {os.path.splitext(n)[0] for n in os.listdir(L.p.recording) if not n.endswith(".csv")}
    return sorted(os.path.splitext(n)[0] for n in os.listdir(L.p.recording) if n.endswith(".csv") and os.path.splitext(n)[0] not in have)


def test_remove(base):
    """Mode "meteors": the images of the segments that can go are removed, and nothing else, under every lock."""
    from meteorlink.recording import removed
    # the witness of the same launch: what would go before the launch is over, and in the end
    W = Launch(os.path.join(base, "rm-w"), mode="meteors")
    del SNAPS[:]
    play(W, keeper_of(W))
    before_over = next(s for name, s, _ in SNAPS if name == "detection given up")
    in_the_end = {s for s, w in would(W).items() if w}
    check("(the launch of the test: a segment would go while it records)", 0 < len(before_over) <= len(in_the_end) < 6, (before_over, in_the_end))
    # the record of the launch says "full": the option alone removes nothing
    L = Launch(os.path.join(base, "rm-full"))
    k = keeper_of(L, remove=True, drain=True)
    play(L, k)
    check('a launch whose record says "full": NOTHING is removed, whatever the keeper is asked', gone(L) == [] and L.kept() == KEPT and not os.path.exists(L.p.removed))
    # a launch "meteors": while it records, what left the buffer and is settled goes; once over, nothing more
    L = Launch(os.path.join(base, "rm"), mode="meteors")
    k = keeper_of(L, remove=True)
    turns = play(L, k)
    t = turns[-1][1]
    reg = removed.read(L.p.removed)
    check("a launch \"meteors\": the segments that would go while it records are removed, the same ones the witness names",
          set(gone(L)) == before_over and t["ok"] and t["removed"] == len(before_over) and not t["missing"], (gone(L), before_over, t, k.said))
    check("... the events are the ones of a night kept whole, and each reads back", L.kept() == KEPT
          and all(events.verify(L.p.events, n, deep=True) for n in events.names(L.p.events)), L.kept())
    check("... each segment that went is in the register, written with what it held; its .csv stays; nothing else of recording/ changed",
          sorted(reg) == gone(L) and all(reg[s]["frames"] == SEG and reg[s]["launch"] == 1 and reg[s]["last"] - reg[s]["first"] == SEG - 1 for s in reg)
          and {n: h for n, h in L.images().items()} == {n: h for n, h in W.images().items() if os.path.splitext(n)[0] not in reg or n.endswith(".csv")}, reg)
    check("... once the launch is over nothing more goes without being asked: the rest of the buffer is kept, and said as what would go",
          t["over"] and t["would_remove"] == len(in_the_end) - len(before_over), t)
    night = replay.Night(L.folder)
    night.look(0)
    check("... the reader of the night keeps every frame at its number: the ones that went are 'not kept'", night.total == 600, night.total)
    # a keeper that starts again knows what went (its .csv and the register), and writes nothing again
    k = keeper_of(L)
    t2 = k.step()
    check("a keeper that starts again counts what went as gone, not as left alone, and writes no event again",
          t2["ok"] and t2["removed"] == len(before_over) and t2["events"] == 0 and not t2["missing"] and t2["kept_back"] == t["kept_back"] and not k.said, (t2, k.said))
    # a buffer the launch never fills: nothing goes while it records, nor once it is over; asked to drain, it goes
    L = Launch(os.path.join(base, "rm-late"), mode="meteors")
    k = keeper_of(L, remove=True, buffer_s=20.0)
    t = play(L, k)[-1][1]
    check("a segment still in the buffer when the launch ends stays, and is said as what would go", gone(L) == [] and t["would_remove"] == len(in_the_end) and t["removed"] == 0, t)
    k = keeper_of(L, remove=True, drain=True, buffer_s=20.0)
    t3 = k.step()
    check("asked to drain a launch that is over: every segment that can go is gone, the others stay (long holes, frames of which nothing is known)",
          t3["ok"] and set(gone(L)) == in_the_end and t3["removed"] == len(in_the_end) and t3["would_remove"] == 0 and L.kept() == KEPT
          and sorted(removed.read(L.p.removed)) == gone(L), (t3, gone(L), k.said))
    # the reader of the night: a frame of a segment that went comes from the event that holds it, the same bytes
    night = replay.Night(L.folder)
    night.look(0)
    seg0 = keep.both(KEPT, [[0, SEG - 1]])   # (segment 0 went: frames 0..99)
    got = {g: night.frame(g) for a, b in seg0 for g in (a, b)}
    check("the reader of the night gives a frame of a segment that went from the event that holds it: the same bytes, and it says which event",
          all(bytes(d) == frame_of(g) and m["g"] == g and m["event"].startswith("evt_") and m["frame"] == g for g, (d, m) in got.items()), {g: m for g, (d, m) in got.items()})
    try:
        night.frame(seg0[0][1] + 1)
        not_kept = False
    except replay.NotKept:
        not_kept = True
    check("... a frame of it that is in no event is 'not kept', as before", not_kept)
    check("... the timeline is told which frames of the segments that went an event holds", night.kept() == seg0 and night.frame(SEG)[1].get("event") is None, night.kept())
    (a0, a1), (b0, b1) = seg0[0], seg0[1]
    check("... and which frames of a range are in no file: none inside an event or a segment that is there, else the first run of them",
          night.absent(a0, a1) is None and night.absent(SEG, 2 * SEG) is None and night.absent(b0 + 1, b1) is None
          and night.absent(a0, b1) == [a1 + 1, b0 - 1] and night.absent(b1 - 2, SEG + 5) == [b1 + 1, SEG - 1] and night.absent(a1 + 2, a1 + 3) == [a1 + 2, a1 + 3],
          (night.absent(a0, b1), night.absent(b1 - 2, SEG + 5)))
    # what a keeper that starts again makes of a register that does not say what the .csv says, or names another launch
    for what, change in (("another launch", lambda r: dict(r, launch=7)), ("frames its .csv has not", lambda r: dict(r, last=r["last"] + 1))):
        L2 = Launch(os.path.join(base, "rm-reg%d" % len(what)), mode="meteors")
        play(L2)
        keeper_of(L2, remove=True, drain=True).step()
        with open(L2.p.removed) as f:
            lines = [json.loads(x) for x in f.read().splitlines()]
        with open(L2.p.removed, "w") as f:
            f.write("".join(json.dumps(change(r) if i == 0 else r) + "\n" for i, r in enumerate(lines)))
        k = keeper_of(L2, remove=True, drain=True)
        t = k.step()
        check("a segment that is gone and whose line of the register says %s: left alone, said, and counted as kept back" % what,
              t["ok"] and t["removed"] == len(in_the_end) - 1 and any("left alone" in x for x in k.said), (t, k.said))

    def late(name, **kw):   # a launch that is over, its events written by a witness, then a keeper asked to drain it
        L = Launch(os.path.join(base, name), mode="meteors")
        play(L)
        keeper_of(L).step()
        k = keeper_of(L, remove=True, drain=True, **kw)
        k.have = k._known_events()
        return L, k

    # the list of the sources: a night some of whose images went, and one whose images all went
    L, k = late("rm-list")
    before = replay.night_summary(L.folder)
    k.step()
    some, went = replay.night_summary(L.folder), gone(L)
    # (frames: within a few, the frames of the compressed segments of this launch are told from their sizes)
    for n in os.listdir(L.p.recording):   # (what the keeper kept back, taken away here: a night left with its events only)
        if not n.endswith(".csv"):
            os.rename(os.path.join(L.p.recording, n), os.path.join(base, "rm-list-" + n))
    none = replay.night_summary(L.folder)
    check("the summary of a night for the list of the sources counts the segments that went, and their frames: the same night before and after, "
          "and still a night when no image of it is left but what the register says went",
          before and some and none and before.get("removed") == 0 and some["removed"] == len(went) > 0
          and some["segments"] == before["segments"] and abs(some["frames"] - before["frames"]) <= 3 and some["start"] == before["start"]
          and none["segments"] == some["removed"],
          [(x or {}).get(f) for x in (before, some, none) for f in ("segments", "removed", "frames", "start")] + [went])

    # the program that started the keeper is gone (the night runner, which watches the key): nothing goes
    L, k = late("rm-orphan", parent=os.getppid() + 1)
    t = k.step()
    check("a keeper whose parent is gone removes nothing, and says why",
          gone(L) == [] and t["removed"] == 0 and any(x.get("why_not") and "is gone" in x["why_not"][0] for x in L.journal() if x.get("segment")), t)
    L, k = late("rm-parent", parent=os.getppid())
    t = k.step()
    check("... with its parent there it removes", t["removed"] == len(gone(L)) > 0, t)

    # the file cannot be removed: its line stays, the file wins, a later turn does it again
    L, k = late("rm-unlink")
    real = keeper.os.unlink
    keeper.os.unlink = lambda p: (_ for _ in ()).throw(OSError(5, "Input/output error"))
    try:
        t = k.step()
    finally:
        keeper.os.unlink = real
    check("a file that cannot be removed: it stays whole with its line in the register (the file wins), and it is said",
          gone(L) == [] and t["removed"] == 0 and len(removed.read(L.p.removed)) == len(in_the_end)
          and any(x.get("why_not") and "could not be removed" in x["why_not"][0] for x in L.journal() if x.get("segment")), t)
    t = k.step()
    with open(L.p.removed) as f:
        once = len(f.read().splitlines())
    check("... it is not tried again at once", gone(L) == [] and len(removed.read(L.p.removed)) == len(in_the_end) and t["kept_back"] == 6, t)
    for s in k.segs.values():
        s.refused = None   # (30 s later)
    t = k.step()
    with open(L.p.removed) as f:
        check("... its line is not written twice", len(f.read().splitlines()) == once == len(in_the_end))
    check("... and goes at a later turn", set(gone(L)) == in_the_end and t["removed"] == len(in_the_end), t)
    # an event that no longer reads back: the segments it was made from stay
    L, k = late("rm-event")
    name = events.names(L.p.events)[1]
    with open(events.images_path(L.p.events, name), "r+b") as f:
        f.seek(40)
        b = f.read(1)
        f.seek(40)
        f.write(bytes([b[0] ^ 1]))
    lo = events.read(L.p.events, name)["first"]
    t = k.step()
    stays = "seg_" + ut(lo - lo % SEG)
    check("an event that does not read back from the disk any more: the segment it was made from stays",
          stays not in gone(L) and stays in in_the_end and len(gone(L)) == len(in_the_end) - 1 and t["kept_back"] > 0, (name, stays, gone(L), t))
    # the labels change while a file is about to go; a folder that is read only; a keeper asked to end
    L, k = late("rm-labels")
    n = [0]

    def sig():
        n[0] += 1
        return n[0]
    k._gt_sig = sig
    t = k.step()
    check("the labels of the night change while a file is about to go: it stays", gone(L) == [] and t["removed"] == 0, t)
    L, k = late("rm-ro")
    old = host.HOST[0]
    host.set_host(Closed(L.p.recording))
    try:
        t = k.step()
    finally:
        host.set_host(old)
    check("recording/ in a folder that is read only: nothing is removed, and the register is not written", gone(L) == [] and not os.path.exists(L.p.removed) and t["removed"] == 0, t)
    L, k = late("rm-stop")
    keeper.Keeper.stopping = True
    try:
        t = k.step()
    finally:
        keeper.Keeper.stopping = False
    check("a keeper asked to end removes nothing more", gone(L) == [] and not os.path.exists(L.p.removed), t)
    # the program
    L = Launch(os.path.join(base, "rm-prog"), mode="meteors")
    play(L)
    cmd = [sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), L.folder, "--launch", "1", "--margin", "0.4", "--hole", "1", "--buffer", "8",
           "--boot", "boot-1", "--every", "0.2", "--mode", "meteors"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    check("the program, mode meteors, on a launch that is over: the events are written and nothing goes without --drain",
          r.returncode == 0 and out.get("ok") and L.kept() == KEPT and gone(L) == [] and L.journal()[0].get("mode") == "meteors", (r.returncode, r.stdout[-300:], r.stderr[-300:]))
    r = subprocess.run(cmd + ["--drain"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    check("... with --drain the segments that can go are gone, and the journal says each", r.returncode == 0 and set(gone(L)) == in_the_end and out.get("removed") == len(in_the_end)
          and len([x for x in L.journal() if x.get("segment") and x.get("removed")]) == len(in_the_end) and L.journal()[-1].get("removed") == len(in_the_end), (r.returncode, r.stdout[-300:], r.stderr[-300:]))
    # the launches before, when the program empties the buffer of its own launch (its night reached its end)
    def before(name, mode, own):
        """Launch 1 (its record says mode), ended well by a witness of its time when own, then launch 2, over, whose
        keeper is asked to drain with another margin. Returns (launch 1, the lines of launch 1 written after)."""
        L = Launch(os.path.join(base, name), mode=mode)
        play(L)
        one = [sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), L.folder, "--boot", "boot-1", "--every", "0.2", "--hole", "1", "--buffer", "8"]
        if own:
            subprocess.run(one + ["--launch", "1", "--margin", "0.4"], cwd=ROOT, capture_output=True, text=True, timeout=60)
            subprocess.run(one[:-4] + ["--hole", "50", "--buffer", "8", "--launch", "1", "--margin", "0.1"], cwd=ROOT, capture_output=True, text=True,
                           timeout=60)   # by hand, later, with less margin and a longer hole
        n0 = len(L.journal())
        launches.write(L.p.acquisition, dict(L.rec, n=2, launch="L2", fmdt=[], mode="meteors", t=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(tn.T0 + 3600)),
                                             log_size=os.path.getsize(L.log), index_size=os.path.getsize(L.p.fmdt_index),
                                             closed={"t": "2026-12-18T15:00:00Z", "by": 2}), new=True)
        L.say("(II) night runner: " + launches.start_line(2, "L2", "meteors") + "driver acquire")
        r = subprocess.run(one + ["--launch", "2", "--margin", "0.1", "--mode", "meteors", "--drain"], cwd=ROOT, capture_output=True, text=True, timeout=120)
        return L, [x for x in L.journal()[n0:] if x.get("launch") == 1 and x.get("keeper")], r
    def holds(L):   # (the keeper run by hand with a longer hole wrote more events: what was to be kept is all there)
        return all(any(a <= x and y <= b for a, b in L.kept()) for x, y in KEPT)
    L, j, r = before("rm-before", "meteors", True)
    check("a keeper that drains its launch also drains a launch before that a witness ended well (a driver that failed, a night tried again), with the "
          "widest margin and the shortest hole that launch was ever followed with", set(gone(L)) == in_the_end and holds(L) and [x["keeper"] for x in j] == ["started", "ended"]
          and j[0].get("after") == 2 and j[0].get("drain") is True and j[0].get("mode") == "meteors" and j[0].get("margin_s") == 0.4 and j[0].get("hole_s") == 1
          and j[1].get("removed") == len(in_the_end), (gone(L), j, r.stderr[-300:]))
    r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), L.folder, "--boot", "boot-1", "--every", "0.2", "--hole", "1", "--buffer", "8",
                        "--launch", "2", "--margin", "0.1", "--mode", "meteors", "--drain"], cwd=ROOT, capture_output=True, text=True, timeout=120)
    check("... once only", len([x for x in L.journal() if x.get("launch") == 1 and x.get("after")]) == 1, r.stderr[-300:])
    L, j, r = before("rm-before-full", "full", True)
    check("... a launch before whose record says full: nothing of it goes", gone(L) == [] and not os.path.exists(L.p.removed) and holds(L) and not j, (gone(L), j, L.kept()))
    L, j, r = before("rm-before-none", "meteors", False)
    check("... a launch before that no keeper of its time followed (what its night asked is not known): its events are written with a witness, nothing goes",
          gone(L) == [] and not os.path.exists(L.p.removed) and j and j[0].get("mode") == "witness" and j[0].get("drain") is False, (gone(L), j, r.stderr[-300:]))


def main():
    base = tempfile.mkdtemp(prefix="ml-keeper-")
    try:
        L = test_play(base)
        test_nothing_removed(base)
        test_stops(base)
        test_raw_and_labels(base)
        test_left_alone(base)
        test_problem_run(base)
        test_review(base)
        test_review2(base)
        test_read_only(base)
        test_tool_read_only(base)
        test_program(base)
        test_stop_and_earlier(base)
        test_remove(base)
        del L
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
