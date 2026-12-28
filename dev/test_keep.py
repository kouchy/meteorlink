#!/usr/bin/env python3
"""Which frames are kept when only the meteors are (meteorlink/recording/keep.py, fmdtlog.py; dev/keep_sim.py):

    python3 dev/test_keep.py

The decisions alone: the tracks of a run that are finished and kept (meteors, long meteors), the blocks of the index
of FMDT and the one of a launch, the logs of a run against its session, the state of every frame of a launch, the
events. Then the simulation on small nights made here (frames of one byte), with and without the records of their
launches. No camera, no FMDT; nothing is removed anywhere: this code only decides.
"""

import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "dev"))
from meteorlink.recording import fmdtlog, host, keep, logz  # noqa: E402
import keep_sim  # noqa: E402
import test_numbers as tn  # noqa: E402

FAILS = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    print("  %s  %s" % ("ok  " if ok else "FAIL", what) + ("" if ok else "   " + str(detail)))
    if not ok:
        FAILS.append(what)


def log(frame, rois, assoc=(), table=True):
    """The log of a frame as FMDT writes it. rois: [(id, track id or 0, type, x, y)]; assoc: [(id at t-1, id at t)]."""
    row = "%7d || %4s | %7s || 0 | 0 | 0 | 0 || %5d | 0 | 0 | 0 | 0 | 0 || %10.3f | %10.3f || - || - || - | - | - "
    out = ["# Frame n°%05d (t-1) -- Regions of interest (RoI) [0]: " % (frame - 1), "#   RoI ||      Track     ||", "#"]
    if table:
        out += ["# Frame n°%05d (t) -- Regions of interest (RoI) [%d]: " % (frame, len(rois)), "#   RoI ||      Track     ||"]
        out += [row % (r[0], r[1] or "-", r[2] if r[1] else "-", 9, r[3], r[4]) for r in rois]
        out += ["#", "# Associations [%d]:" % len(assoc)]
        out += ["%6d | %4d ||    0.5 |    1 ||   0.1 |   0.1 |   0.5 ||       yes " % a for a in assoc]
        out += ["#", "# Motion:", "      0.00000 |    0.00000 "]
    return out


def play(r, frames, seen, upto=None):
    """Gives a run its logs. seen: {frame: [(track id, type)]}; an object keeps its id from a frame to the next."""
    for f in range(r.next, upto if upto is not None else frames):
        if seen.get(f) == "blind":
            r.feed(f, log(f, [], table=False))
            continue
        cur = seen.get(f, [])
        prev = seen.get(f - 1, [])
        prev = [] if prev == "blind" else prev
        rois = [(i + 1, tid, typ, 10.0 + f, 20.0) for i, (tid, typ) in enumerate(cur)]
        names = {abs(tid): i + 1 for i, (tid, typ) in enumerate(prev)}
        assoc = [(names[abs(tid)], i + 1) for i, (tid, typ) in enumerate(cur) if abs(tid) in names]
        r.feed(f, log(f, [(a, max(0, b), c, d, e) for a, b, c, d, e in rois], assoc))


def test_intervals():
    print("intervals")
    check("merge: those that touch are one", keep.merge([[5, 6], [1, 2], [3, 3], [9, 12], [10, 11]]) == [[1, 3], [5, 6], [9, 12]])
    check("minus", keep.minus([[0, 10], [20, 30]], [[2, 3], [8, 22], [30, 40]]) == [[0, 1], [4, 7], [23, 29]])
    check("both", keep.both([[0, 10], [20, 30]], [[5, 25]]) == [[5, 10], [20, 25]])
    check("ranges", keep.ranges([3, 4, 5, 9, 9, 10]) == [[3, 5], [9, 10]])


def test_log():
    print("the log of a frame and the options of a run")
    rois, assoc, table = fmdtlog.parse_frame(log(7, [(1, 4, "meteor", 1.5, 2.5), (2, 0, "-", 3.0, 4.0)], [(3, 1)]))
    check("the objects of the frame, their track and its type", rois == {1: (4, "meteor", 1.5, 2.5, 9, None), 2: (0, "-", 3.0, 4.0, 9, None)}
          and assoc == {1: 3} and table is True, (rois, assoc, table))
    check("a log without its table says so", fmdtlog.parse_frame(log(7, [], table=False))[2] is False and fmdtlog.parse_frame([""])[2] is False)
    whole = log(7, [(1, 4, "meteor", 1.5, 2.5), (2, 5, "star", 3.0, 4.0)])
    cut = whole[:whole.index("# Frame n°00007 (t) -- Regions of interest (RoI) [2]: ") + 3]
    check("a log cut short in its table (its title, and not all its lines) has no table",
          fmdtlog.parse_frame(whole)[2] is True and len(fmdtlog.parse_frame(cut)[0]) == 1 and fmdtlog.parse_frame(cut)[2] is False, cut)
    check("a frame without any object has its table", fmdtlog.parse_frame(log(7, []))[2] is True)
    o = fmdtlog.options_of_command("fmdt-detect --vid-in-path x --trk-all --extrapol-order 5 --trk-ext-o 9 --trk-meteor-max 50")
    check("a command: of the names of one option the last of FMDT's list wins, whatever the order they are given in",
          o == {"trk_ext_o": 5, "trk_meteor_max": 50, "cca_roi_max2": 400, "trk_all": True}, o)
    o = fmdtlog.options_of_command("fmdt-detect --trk-ext-o 9 --extrapol-order 5 --trk-meteor-max 50 --trk-meteor-max 60 --track-all")
    check("... and of one name given twice, the first", o == {"trk_ext_o": 5, "trk_meteor_max": 50, "cca_roi_max2": 400, "trk_all": True}, o)
    check("... without --trk-all", fmdtlog.options_of_command("fmdt-detect --vid-in-path x")["trk_all"] is False)
    check("... that cannot be read: nothing, never the defaults",
          fmdtlog.options_of_command("fmdt --trk-ext-o") is None and fmdtlog.options_of_command("") is None
          and fmdtlog.options_of_command("fmdt 'x") is None)
    head = "# Parameters:\n# -----------\n#  * trk-ext-o        = 3\n#  * trk-meteor-max   = 100\n#  * cca-roi-max2     = 400\n#  * trk-all          = 1\n#\n# running\n"
    check("what FMDT printed", fmdtlog.options_of_header(head) == {"trk_ext_o": 3, "trk_meteor_max": 100, "cca_roi_max2": 400, "trk_all": True})
    check("... a value missing: nothing", fmdtlog.options_of_header(head.replace("#  * trk-all          = 1\n", "")) is None)


def test_tracks():
    print("the tracks of a run")
    seen = {}
    for f in range(8, 16):      # an object, named track 1 from frame 10: a meteor to frame 15
        seen[f] = [(1 if f >= 10 else -1, "meteor")]
    for f in range(0, 40):      # a star all along
        seen.setdefault(f, []).append((2, "star"))
    r = keep.RunTracks(ext_o=3, meteor_max=20)
    play(r, 40, seen, upto=19)
    check("a meteor not seen for --trk-ext-o frames is still followed", r.take() == [] and r.live_from() == 8, r.live_from())
    play(r, 40, seen, upto=20)
    got = r.take()
    check("... one frame more: finished and kept, from its first object (before FMDT named it)",
          got == [{"tid": 1, "f0": 8, "f1": 15, "why": "meteor", "seen_to": 15, "open": False}] and r.live_from() is None, got)
    play(r, 40, seen)
    r.close()
    check("a star is let go, also when the run ends", r.take() == [] and r.let_go == 1 and r.kept == {"meteor": 1}, (r.let_go, r.kept))

    seen = {f: [(1, "meteor" if f < 28 else "noise")] for f in range(10, 90)}   # noise from its 19th frame, seen to 89
    seen.update({f: [(2, "meteor" if f < 105 else "noise")] for f in range(100, 110)})   # noise after 5 frames
    seen.update({f: [(3, "meteor" if f < 135 else "star")] for f in range(120, 150)})    # a star after 15 frames
    r = keep.RunTracks(ext_o=3, meteor_max=20)
    play(r, 200, seen)
    got = r.take()
    check("a meteor turned to noise when it lasted --trk-meteor-max: a long meteor, three times that at most",
          got == [{"tid": 1, "f0": 10, "f1": 69, "why": "long meteor", "seen_to": 89, "open": False}], got)
    check("... turned to noise before, or to a star: let go, and counted", r.let_go == 2
          and r.turned == {("noise", 10): 1, ("noise", 0): 1, ("star", 10): 1}, (r.let_go, dict(r.turned)))
    check("... and listed when it was a meteor for ten frames or more", r.turned_tracks == [
        {"tid": 3, "f0": 120, "f1": 149, "meteor_to": 134, "then": "star"}], r.turned_tracks)

    seen = {f: [(1, "meteor")] for f in range(5, 10)}
    seen.update({f: "blind" for f in range(10, 30)})
    seen.update({f: [(2, "meteor")] for f in range(36, 40)})
    r = keep.RunTracks(ext_o=3, meteor_max=20)
    play(r, 40, seen, upto=33)
    check("logs without their table are not counted: the track is not finished by them", r.take() == [] and r.blind == [[10, 29]], r.blind)
    play(r, 40, seen, upto=34)
    check("... four logs with their table after them are", [t["tid"] for t in r.take()] == [1])
    seen2 = {f: [(1, "meteor")] for f in range(5, 10)}
    seen2.update({12: "blind"})
    seen2.update({f: [(1, "meteor")] for f in range(15, 18)})
    r3 = keep.RunTracks(ext_o=3, meteor_max=20)
    play(r3, 30, seen2)
    got = r3.take()
    check("a track lost before a log without table and found again after it is one track (the count starts again there)",
          got == [{"tid": 1, "f0": 5, "f1": 17, "why": "meteor", "seen_to": 17, "open": False}] and r3.again == 0, got)
    play(r, 40, seen)
    r.close()
    got = r.take()
    check("the run ends: a meteor still followed is kept as it is, and said so", got == [{"tid": 2, "f0": 36, "f1": 39, "why": "meteor", "seen_to": 39, "open": True}], got)
    seen = {f: [(1, "noise")] for f in range(5, 10)}
    seen.update({f: [(1, "meteor")] for f in range(30, 35)})
    r2 = keep.RunTracks(ext_o=3, meteor_max=20)
    play(r2, 60, seen)
    got = r2.take()
    check("a track let go that FMDT shows again is the same track: kept from its first frame",
          got == [{"tid": 1, "f0": 5, "f1": 34, "why": "meteor", "seen_to": 34, "open": False}] and r2.again == 1, got)
    try:
        r.feed(50, [])
        ok = False
    except ValueError:
        ok = True
    check("a log that is not the next one is refused", ok)


HEAD = "FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black\n"


def rows(session, frames, fi0, t=None):
    return "".join("%d,%d,%d,%d,%s,1,0\n" % (session, k, fi0 + k, fi0 + k, tn.stamp((t or tn.T0) + (fi0 + k) / 25)) for k in range(frames))


def test_index(base):
    print("the index of FMDT")
    p = os.path.join(base, "fmdt_index.csv")
    a = HEAD + rows(1, 5, 0) + rows(2, 3, 10)
    b = HEAD + rows(1, 4, 0) + "1,9,9,9,x,1,0\n" + "1,4,4,4,x,1,0\n" + "junk\n" + rows(2, 2, 3) + "2,2,"
    with open(p, "w") as f:
        f.write(a + b)
    bl = keep.read_index(p)
    check("two blocks, their sessions and the Frame_Index of each frame",
          len(bl) == 2 and bl[0]["at"] == 0 and bl[1]["at"] == len(a) and list(bl[0]["sessions"][1].fis) == [0, 1, 2, 3, 4]
          and list(bl[0]["sessions"][2].fis) == [10, 11, 12] and bl[0]["t0"] == tn.T0 and bl[0]["rows"] == 8, [(x["at"], x["rows"]) for x in bl])
    s1, s2 = bl[1]["sessions"][1], bl[1]["sessions"][2]
    check("a frame of FMDT that does not follow: the session is not read further", list(s1.fis) == [0, 1, 2, 3] and "frame 9" in s1.broken, s1.broken)
    check("a Frame_Index that goes back", list(s2.fis) == [] and "Frame_Index 3 after 9" in (s2.broken or ""), s2.broken)
    check("... what a broken session may have read: from its first row to its last one, those after it broke too",
          s1.span() == (0, 9) and s2.span() == (3, 4) and bl[0]["sessions"][2].span() == (10, 12), (s1.span(), s2.span()))
    st = keep.states([[0, 20]], [{"fis": [], "blind": [], "problem": "x", "span": s1.span(), "tail": 0, "pending_from": None}], True)
    check("... all of it is unknown, not only what comes before it broke", st["unknown"] == [[0, 9]] and st["unexamined"] == [[10, 20]], st)
    check("a line that is no row is counted, a last line without its end is not read", bl[1]["bad"] == 1 and bl[1]["rows"] == 8, (bl[1]["bad"], bl[1]["rows"]))
    part = keep.read_index(p, len(HEAD), len(a))
    check("a part of the file that starts after a header: rows of no header", len(part) == 1 and part[0]["at"] is None and part[0]["rows"] == 8)

    rec = lambda size: {"index_size": size}
    blk, why = keep.launch_block(p, rec(0), rec(len(a)))
    check("the block of a launch: the only header between the sizes its record and the next one noted",
          why is None and blk["at"] == 0 and len(blk["sessions"]) == 2, why)
    blk, why = keep.launch_block(p, rec(len(a)))
    check("... of the last launch: to the end of the file", why is None and blk["at"] == len(a))
    check("... no header: no frame of the launch was examined", keep.launch_block(p, rec(len(HEAD)), rec(len(a))) == (None, None)
          and keep.launch_block(p, rec(len(a + b))) == (None, None) and keep.launch_block(p + ".none", rec(0)) == (None, None))
    blk, why = keep.launch_block(p, rec(0))
    check("... two headers: nothing can be told", blk is None and "2 headers" in why, why)
    check("... sizes that cannot be true", all(keep.launch_block(p, x, y)[1] for x, y in (
        (rec(None), None), (rec(10), rec(5)), (rec(len(a + b) + 1), None), (rec(0), rec(len(a + b) + 1)), (rec(True), None))))


def test_check():
    print("the logs of a run against its session")
    s = keep.Session()
    s.fis.extend(range(100, 110))
    check("the same frames", keep.check_run(s, 10, 9, False) == (10, None) and keep.check_run(s, 10, 9, True) == (10, None))
    check("the run goes on, the logs are late: the frames that have both", keep.check_run(s, 7, 6, False) == (7, None))
    n, why = keep.check_run(s, 12, 11, False)
    check("the run goes on, a log beyond the last row: not the same run", n == 0 and "12 logs for 10 rows" in why, why)
    check("the run is over: what is left at the end on one side is no fault", keep.check_run(s, 12, 11, True) == (10, None)
          and keep.check_run(s, 4, 3, True) == (4, None))
    n, why = keep.check_run(s, 4, 8, True)
    check("a log missing before others", n == 0 and "frame 4" in why, why)
    check("no session and no log: nothing", keep.check_run(None, 0, -1, True) == (0, None))
    check("logs and no session", keep.check_run(None, 5, 4, True)[1] is not None)
    s.broken = "x"
    check("a session that cannot be trusted", keep.check_run(s, 10, 9, True)[1] == "its session in the index: x")


def test_states():
    print("the state of the frames of a launch")
    stored = [[0, 199], [205, 299]]    # (five frames the machine lost)
    run = lambda fis, **kw: dict({"fis": fis, "blind": [], "problem": None, "span": (fis[0], fis[-1]) if len(fis) else None, "tail": 0,
                                  "pending_from": None}, **kw)
    a = run(list(range(10, 100)), blind=[[20, 24]])          # frames 0..89 of FMDT are Frame_Index 10..99
    b = run(list(range(120, 199)) + list(range(205, 250)), tail=10)
    st = keep.states(stored, [a, b], True)
    check("examined: a row and a log with its table", st["examined"] == [[10, 29], [35, 99], [120, 198], [205, 239]], st["examined"])
    check("not examined: before the first row, between two runs, a log without table, the end of a run that crashed, after the last row",
          st["unexamined"] == [[0, 9], [30, 34], [100, 119], [199, 199], [240, 299]] and st["pending"] == [] and st["unknown"] == [], st["unexamined"])
    st = keep.states(stored, [a, run(list(range(120, 180)), pending_from=180)], False, last_row=190)
    check("the launch goes on: what comes after the first row without log is not decided yet",
          st["unexamined"] == [[0, 9], [30, 34], [100, 119]] and st["pending"] == [[180, 199], [205, 299]], (st["unexamined"], st["pending"]))
    st = keep.states(stored, [a], False, last_row=99)
    check("... nor what comes after the last row", st["unexamined"] == [[0, 9], [30, 34]] and st["pending"] == [[100, 199], [205, 299]], st)
    st = keep.states(stored, [a, run([], problem="x", span=(110, 210))], True)
    check("a run whose logs and session do not agree: unknown from its first row to its last one",
          st["unknown"] == [[110, 199], [205, 210]] and st["examined"] == [[10, 29], [35, 99]] and [100, 109] in st["unexamined"], st)
    st = keep.states(stored, [a, run([], problem="x", span=None)], True)
    check("... that cannot be placed: the whole launch", st["unknown"] == stored and st["examined"] == [] and st["unexamined"] == [], st)
    short, long_ = keep.split_holes([[0, 9], [30, 34], [100, 119]], 10)
    check("short holes and long ones", short == [[0, 9], [30, 34]] and long_ == [[100, 119]])


def test_events():
    print("the events")
    stored = [[0, 199], [205, 299]]
    ev = keep.events([(50, 60, "meteor", 1), (66, 70, "meteor", 2), (150, 150, "not analysed", 3), (195, 206, "long meteor", 4),
                      (298, 299, "meteor", 5), (2, 3, "meteor", 6)], 3, stored)
    check("each need with its margin, those that touch are one, never past what the launch stored", [(e["first"], e["last"], e["frames"], e["why"], e["needs"]) for e in ev] == [
        (0, 6, 7, ["meteor"], [6]), (47, 73, 27, ["meteor"], [1, 2]), (147, 153, 7, ["not analysed"], [3]),
        (192, 209, 13, ["long meteor"], [4]), (295, 299, 5, ["meteor"], [5])], ev)
    check("nothing stored, nothing kept", keep.events([(1, 2, "meteor", 1)], 3, []) == [])


def write_logs(folder, frames, seen):
    os.makedirs(folder)
    for f in range(frames):
        cur = seen.get(f, [])
        prev = seen.get(f - 1, [])
        rois = [(i + 1, tid, typ, 10.0 + f, 20.0) for i, (tid, typ) in enumerate(cur)]
        names = {tid: i + 1 for i, (tid, typ) in enumerate(prev)}
        with open(os.path.join(folder, "%05d.txt" % f), "w") as fo:
            fo.write("\n".join(log(f, rois, [(names[tid], i + 1) for i, (tid, typ) in enumerate(cur) if tid in names])) + "\n")


TRACKS = ("# Parameters:\n# -----------\n#  * cca-roi-max2     = 400\n#  * trk-ext-o        = 3\n#  * trk-meteor-max   = 100\n"
          "#  * trk-all          = %d\n#\n# The program is running...\n%s")
END = "# Tracks statistics:\n# -> Processed frames = 1\n# End of the program, exiting.\n"


def make_night(base, night, records=False, trk_all=1):
    """A night of 300 frames in three segments; FMDT read frames 10..159 in a first run (a meteor at its frames
    50..60, a star all along), then 170..249 in a second one that was killed. A label on the meteor, one elsewhere."""
    c = tn.Cam(base, night)
    lname = "L1" if records else tn.stamp(tn.T0 - 2)[:15]   # (the name tn.Cam gives the launch in its record)
    if records:
        c.launch(1)
    segs = [c.seg(tn.T0, 100, 0), c.seg(tn.T0 + 4, 100, 100), c.seg(tn.T0 + 8, 100, 200)]
    if records:
        for s, first in zip(segs, (0, 100, 200)):
            c.announce(s, first)
    os.makedirs(os.path.dirname(c.p.fmdt_index), exist_ok=True)
    c.put(c.p.fmdt_index, HEAD + rows(1, 150, 10) + rows(2, 80, 170))
    r1, r2 = os.path.join(c.p.runs, lname + "_run_1"), os.path.join(c.p.runs, lname + "_run_2")
    os.makedirs(r1)
    os.makedirs(r2)
    seen = {f: [(2, "star")] for f in range(150)}
    for f in range(50, 61):
        seen[f] = seen[f] + [(5, "meteor")]
    logs = os.path.join(base, "logs_" + night, "log")
    write_logs(logs, 150, seen)
    c.put(os.path.join(r1, "log_path.txt"), logs + "\n")
    c.put(os.path.join(r1, "tracks.txt"), TRACKS % (trk_all, END))
    logs2 = os.path.join(base, "logs2_" + night)
    write_logs(logs2, 80, {})
    logz.pack(logs2, os.path.join(r2, logz.NAME))
    c.put(os.path.join(r2, "tracks.txt"), TRACKS % (1, ""))   # (killed: no closing lines)
    label = lambda i, cls, seg, k0, k1: {"id": i, "class": cls, "seg_beg": seg, "k_beg": k0, "seg_end": seg, "k_end": k1, "time_beg": "t"}
    os.makedirs(os.path.dirname(c.p.gt_file), exist_ok=True)
    c.put(c.p.gt_file, json.dumps({"entries": [label("a", "meteor", segs[0], 61, 69), label("b", "meteor", segs[2], 20, 30),
                                             label("c", "plane", segs[1], 0, 99)]}))
    return c


def tree(folder):
    out = []
    for d, _, files in os.walk(folder):
        for f in files:
            st = os.stat(os.path.join(d, f))
            out.append((os.path.join(d, f), st.st_size, st.st_mtime_ns))
    return sorted(out)


def test_sim(base):
    print("the simulation of a night")
    for records in (False, True):
        c = make_night(base, "2026-10-0%d" % (1 + records), records)
        before = tree(os.path.dirname(c.folder))
        rep = keep_sim.simulate(c.folder, margin_s=0.2, hole_s=1.0)
        L = rep["launches"][0]
        what = "records" if records else "reconstructed"
        check("%s: one launch, its three segments and two runs" % what, rep["launches_from"] == what and len(rep["launches"]) == 1
              and L["segments"] == 3 and L["frames"] == 300 and [r["run"] for r in L["runs"]] == [1, 2], (rep["launches_from"], rep["notes"], L["notes"]))
        check("... the frames FMDT examined: its two runs, less the end of the one that was killed",
              L["states"] == {"examined": 150 + 30, "unexamined": 10 + 10 + 50 + 50, "pending": 0, "unknown": 0}, L["states"])
        check("... the runs: their options, their logs, how they ended", L["runs"][0]["options"]["read_from"].startswith("what FMDT printed")
              and L["runs"][0]["logs_from"] == "frame files" and L["runs"][0]["ended_by_itself"] and L["runs"][0]["kept"] == {"meteor": 1}
              and L["runs"][1]["logs_from"] == "frame_logs.logz" and not L["runs"][1]["ended_by_itself"] and L["runs"][1]["frames"] == 80, L["runs"])
        check("... two short holes kept with the meteor, the long one keeps its segments",
              L["events"]["count"] == 3 and L["events"]["by_why"] == {"not analysed": 2, "meteor": 1} and L["events"]["frames"] == 15 + 21 + 20
              and L["holes_short"] == {"count": 2, "frames": 20} and [(h["first"], h["last"]) for h in L["holes_long"]] == [(200, 299)]
              and L["segments_held"]["count"] == 1, (L["events"], L["holes_long"], L["segments_held"]))
        lab = L["labels"]
        check("... the labels: the meteor FMDT saw is kept whole; the one in frames it did not examine is listed",
              lab["by_class"] == {"meteor": {"labels": 2, "whole": 1, "part": 0, "none": 1}, "plane": {"labels": 1, "whole": 0, "part": 1, "none": 0}}
              and [(m["id"], m["states"]) for m in lab["meteors_not_whole"]] == [("b", {"unexamined": 11})], lab)
        check("... nothing was written in the night", tree(os.path.dirname(c.folder)) == before)
        check("... the report is text and JSON", "3 events" in keep_sim.text(rep) and json.loads(json.dumps(rep))["total"]["events"] == 3)
    c = make_night(base, "2026-10-03", trk_all=0)
    L = keep_sim.simulate(c.folder, margin_s=0.2, hole_s=1.0)["launches"][0]
    check("a run started without --trk-all: none of its frames is examined, no track is kept from it",
          "--trk-all" in L["runs"][0]["not_examined"] and L["states"]["examined"] == 30 and L["events"]["count"] == 0
          and [(h["first"], h["last"]) for h in L["holes_long"]] == [(0, 169), (200, 299)], (L["states"], L["events"], L["holes_long"]))
    for bad in (os.path.join(c.folder, "x.json"), os.path.join(os.path.dirname(c.folder), "x.json")):
        try:
            keep_sim.main([c.folder, "--out", bad])
            ok = False
        except SystemExit:
            ok = not os.path.exists(bad)
        check("a report asked inside the night is refused: %s" % os.path.relpath(bad, base), ok)
    out = os.path.join(base, "report.json")
    keep_sim.main([c.folder, "--out", out, "--margin", "0.2", "--hole", "1"])
    check("... outside: written", json.load(open(out))["launches"][0]["launch"] == L["launch"])


def main():
    base = os.path.realpath(tempfile.mkdtemp(prefix="ml-keep-"))
    kept = host.host()
    try:
        host.set_host(tn.Nights(base))
        test_intervals()
        test_log()
        test_tracks()
        test_index(base)
        test_check()
        test_states()
        test_events()
        test_sim(os.path.join(base, "nights"))
    finally:
        host.set_host(kept)
        shutil.rmtree(base, ignore_errors=True)
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
