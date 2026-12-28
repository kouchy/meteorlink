#!/usr/bin/env python3
"""Tests of a proposal of labels compared with a ground truth (meteorlink/recording/proposal.py). Plain python3, no
pytest, no file written:

    python3 dev/test_proposal.py

The night is a fake one (two segments with a gap between them), with the placing of a label of the real one.
"""

import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from meteorlink.recording import groundtruth   # noqa: E402
from meteorlink.recording import proposal      # noqa: E402
from meteorlink.recording import replay        # noqa: E402

FAILS = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    if not ok:
        FAILS.append(what)
        print("FAIL", what, detail)


class FakeNight:
    """Two segments of 1000 frames at 25 frames/s, the second one 100 s after the end of the first (a restart)."""
    label_g = replay.Night.label_g
    g_from_utc = replay.Night.g_from_utc

    def __init__(self):
        mk = lambda p, u0: types.SimpleNamespace(path=p, utc0=u0, n=1000, fps=25.0)
        self.segs = [mk("/n/seg_20261214_000000.binz", 1797206400.1234567), mk("/n/seg_20261214_000150.binz", 1797206540.0004)]
        self.starts = [0, 1000]

    def refresh(self, max_age=1.0):
        pass

    def look(self, max_age=1.0):   # its segments and their numbers as they are now, as one state (replay.Night.look)
        return replay.Index(self.segs, self.starts, self.starts[-1] + self.segs[-1].n, 1)


def view_utc(night, g):
    """The time of a frame as the viewer of the Catalog writes it into a file (replay/source.js rUtcOf, then the
    rounding of catalog/viewer.js): start of the segment rounded to the millisecond + frame / rate, to the ms."""
    i = 1 if g >= night.starts[1] else 0
    s = night.segs[i]
    return round(round(s.utc0, 3) + (g - night.starts[i]) / night.segs[0].fps, 3)


def test_place():
    n = FakeNight()
    every = [0, 1, 2, 499, 998, 999, 1000, 1001, 1500, 1999]
    check("g_of_utc: the exact frame back from the time the viewer writes, both segments", all(proposal.g_of_utc(n, view_utc(n, g)) == g for g in every))
    check("g_of_utc: a time in the gap between two segments is in no segment", proposal.g_of_utc(n, n.segs[0].utc0 + 40 + 50) is None)
    check("g_of_utc: before the night, after the night", proposal.g_of_utc(n, n.segs[0].utc0 - 5) is None and proposal.g_of_utc(n, n.segs[1].utc0 + 41) is None)
    check("g_of_utc: missing, text, NaN, infinite, boolean", all(proposal.g_of_utc(n, v) is None for v in (None, "1797206400", float("nan"), float("inf"), True)))
    e = {"utc_beg": view_utc(n, 1200), "utc_end": view_utc(n, 1210), "gbeg": 7, "gend": 9}
    check("place: by the times, never by the frames of the file", proposal.place(e, n) == (1200, 1210))
    check("place: an end missing or before the start becomes the start", proposal.place({"utc_beg": view_utc(n, 30)}, n) == (30, 30)
          and proposal.place({"utc_beg": view_utc(n, 30), "utc_end": view_utc(n, 20)}, n) == (30, 30))
    g = {"seg_beg": "seg_20261214_000150.bin", "k_beg": 5, "utc_beg": 0, "seg_end": "seg_20261214_000150.bin", "k_end": 9, "utc_end": 0}
    check("place: a ground truth of MeteorLink by its segment and frame (.bin -> .binz)", proposal.place(g, n) == (1005, 1009))
    check("place: its segment not here and no time: not in this night", proposal.place(dict(g, seg_beg="seg_x.bin", seg_end="seg_x.bin"), n) is None)
    # label_g finds a segment by its name in the state of the night it is given (replay.Index.by_stem): what it must still see
    check("label_g: a frame past the end of its segment, no time: nowhere", n.label_g("seg_20261214_000150.bin", 1000, 0) is None)
    n.segs[1].n = 1001   # the segment being written grew (refresh_tail: the same list, the same Segment)
    check("label_g: the frames a segment got since its name was read", n.label_g("seg_20261214_000150.bin", 1000, 0) == 2000)
    n.segs[1].n = 1000
    mk = lambda p: types.SimpleNamespace(path=p, utc0=1797206700.0, n=10, fps=25.0)
    n.segs, n.starts = n.segs + [mk("/n/seg_20261214_000500.bin"), mk("/n/seg_20261214_000500.binz")], [0, 1000, 2000, 2010]
    n.segs[2].n = 4
    check("label_g: the segments listed again (a new one)", n.label_g("seg_20261214_000500.binz", 3, 0) == 2003 and n.label_g("seg_20261214_000150", 7, 0) == 1007)
    check("label_g: two files of one name, the first one that holds the frame", n.label_g("seg_20261214_000500.bin", 6, 0) == 2016)
    n.segs, n.starts = n.segs[:1], [0]
    check("label_g: the segments listed again (some gone)", n.label_g("seg_20261214_000150.bin", 5, 0) is None and n.label_g("seg_20261214_000000.bin", 5, 0) == 5)
    check("label_g: no segment name, a name that is not text", n.label_g("", 5, 0) is None and n.label_g(None, 5, 0) is None and n.label_g(7, 5, 0) is None)


def obj(cls, gb, ge, pts=None, note=""):
    x0, y0, x1, y1 = pts if pts else (None, None, None, None)
    return {"class": cls, "note": note, "gbeg": gb, "gend": ge, "xbeg": x0, "ybeg": y0, "xend": x1, "yend": y1}


def test_compare():
    cur = [dict(obj("meteor", 100, 120, (10, 10, 200, 200)), id="a", num=1),
           dict(obj("plane", 300, 400, (500, 500, 600, 500)), id="b", num=2),
           dict(obj("meteor", 600, 610, (50, 50, 60, 60), note="bright"), id="c", num=3)]
    prop = [obj("meteor", 101, 119, (10.5, 10, 200, 201)),        # same (one frame, a pixel: rounding)
            obj("satellite", 300, 400, (500, 500, 600, 500)),     # changed: the class
            obj("meteor", 600, 640, (50, 50, 60, 60)),            # changed: the end; no note = keeps "bright"
            obj("meteor", 800, 810, (1, 1, 2, 2))]                # new
    rows, missing = proposal.compare(prop, cur)
    st = [(r["status"], r["id"], r["changes"]) for r in rows]
    check("compare: same within a frame and two pixels", st[0] == ("same", "a", []))
    check("compare: the class changed", st[1] == ("changed", "b", ["class"]))
    check("compare: the end changed, no note in the file is not a change", st[2] == ("changed", "c", ["gend"]))
    check("compare: an object of no label is new", st[3][:2] == ("new", None))
    check("compare: what the label was, for the operator", rows[1]["was"]["class"] == "plane")
    check("compare: no label missing", missing == [])
    # two meteors at the same time, far apart: each proposal goes with the label at its place, not the first one
    cur2 = [dict(obj("meteor", 100, 120, (10, 10, 50, 50)), id="L", num=1), dict(obj("meteor", 100, 120, (900, 900, 950, 950)), id="R", num=2)]
    rows, missing = proposal.compare([obj("meteor", 100, 120, (905, 900, 950, 950)), obj("meteor", 100, 120, (12, 10, 50, 50))], cur2)
    check("compare: two objects at the same time are told apart by their place", sorted((r["id"], r["status"]) for r in rows) == [("L", "same"), ("R", "changed")])
    rows, missing = proposal.compare([obj("meteor", 100, 120, (500, 500, 520, 520))], cur2[:1])
    check("compare: at the same time but far away: another object", rows[0]["status"] == "new" and [m["id"] for m in missing] == ["L"])
    rows, missing = proposal.compare([obj("meteor", 100, 120)], cur2[:1])
    check("compare: without its points, paired by time only", rows[0]["id"] == "L" and rows[0]["status"] == "same")
    rows, missing = proposal.compare([], cur)
    check("compare: a proposal of nothing removes nothing (the labels are only listed)", rows == [] and [m["id"] for m in missing] == ["a", "b", "c"])
    rows, _ = proposal.compare([obj("meteor", 100, 120, (10, 10, 200, 200)), obj("meteor", 100, 121, (10, 10, 200, 200))], cur[:1])
    check("compare: one label pairs with one proposal only", sorted(r["status"] for r in rows) == ["new", "same"])
    rows, _ = proposal.compare([obj("meteor", 100, 120, note="seen by eye")], cur[:1])
    check("compare: a new note is a change; a point the file does not give is not", rows[0]["changes"] == ["note"])
    acc = [dict(cur[0], note="seen by eye (proposed by Ada L.)")]
    rows, _ = proposal.compare([obj("meteor", 100, 120, note="seen by eye")], acc)
    check("compare: the credit Campaign added when it accepted it is not a change", rows[0]["status"] == "same", rows)
    both = obj("meteor", 100, 120, note="seen (proposed by Bob)")
    check("compare: the same credited note on both sides is no change (a file of another machine)", proposal.changes(both, dict(both)) == [])
    check("compare: an object twice with a credited note is the same object", proposal._alike(both, dict(both)))
    acc = [dict(cur[0], note="seen by eye (proposed by Bob (FR))")]
    rows, _ = proposal.compare([obj("meteor", 100, 120, note="seen by eye")], acc)
    check("compare: a credit whose name holds parentheses is no change either", rows[0]["status"] == "same", rows)
    acc = [dict(cur[0], note="cut here  (proposed by Ann)")]
    rows, _ = proposal.compare([obj("meteor", 100, 120, note="cut here ")], acc)
    check("compare: spaces at the ends of a note are no change", rows[0]["status"] == "same", rows)
    rows, _ = proposal.compare([obj("meteor", 100, 120, note="a")], [dict(cur[0], note="b (proposed by Ann)")])
    check("compare: a different note under a credit is still a change", rows[0]["changes"] == ["note"], rows)


def test_proposal():
    n = FakeNight()
    cur = [dict(obj("meteor", 100, 120, (10, 10, 200, 200)), id="a", num=1)]
    ent = lambda g0, g1, **k: dict({"class": "meteor", "utc_beg": view_utc(n, g0), "utc_end": view_utc(n, g1), "xbeg": 10, "ybeg": 10, "xend": 200, "yend": 200}, **k)
    doc = {"format": proposal.CATALOG_FORMAT, "dataset": "gem26-d12", "session": "n13", "title": "Geminids", "exported_utc": "2026-12-19T01:00:00Z",
           "entries": [ent(100, 120), ent(1500, 1510, **{"class": "plane"}), ent(5, 6, **{"class": "ufo"}), "x",
                       {"class": "meteor", "utc_beg": n.segs[1].utc0 + 999}]}
    r = proposal.proposal(doc, n, cur, (1920, 1200))
    check("proposal: counts", r["count"] == {"new": 1, "changed": 0, "same": 1})
    check("proposal: what was left out, and why", r["skipped"] == {"not an object": 1, "class unknown": 1, "not in this night": 1})
    check("proposal: where it comes from", r["about"]["dataset"] == "gem26-d12" and r["about"]["session"] == "n13")
    r2 = proposal.proposal(dict(doc, proposed_by="Ada L."), n, cur, (1920, 1200))
    check("proposal: who proposed it (a proposal of the queue of MeteorLink Catalog)", r2["about"].get("proposed_by") == "Ada L." and "proposed_by" not in r["about"])
    dec = dict(doc, entries=[ent(100, 120, decision="accepted"), ent(1500, 1510, **{"class": "plane", "decision": "refused"}), ent(1600, 1610, decision="maybe")])
    rd = {x["index"]: x["decision"] for x in proposal.proposal(dec, n, cur, (1920, 1200))["rows"]}
    check("proposal: each row is an object of the file (its index) with what MeteorLink Catalog decided of it, if anything",
          rd == {0: "accepted", 1: "refused", 2: None}, rd)
    new = [x for x in r["rows"] if x["status"] == "new"][0]["entry"]
    check("proposal: a new object keeps only what it may bring", sorted(new) == sorted(proposal.FIELDS) and new["gbeg"] == 1500)
    big = dict(doc, entries=[ent(1, 2, xbeg=1e9, ybeg=-5, note="n" * 900)])
    e = proposal.proposal(big, n, [], (1920, 1200))["rows"][0]["entry"]
    check("proposal: points kept in the image, note cut at 500", e["xbeg"] == 1920.0 and e["ybeg"] == 0.0 and len(e["note"]) == 500)
    gt = {"format": groundtruth.FORMAT, "night": "13", "entries": [{"class": "star", "seg_beg": "seg_20261214_000000.bin", "k_beg": 40, "seg_end": "seg_20261214_000000.bin", "k_end": 44}]}
    r = proposal.proposal(gt, n, cur, (1920, 1200))
    check("proposal: a ground truth of another machine", r["rows"][0]["entry"]["gbeg"] == 40 and r["about"]["night"] == "13")
    for what, bad in (("not an object", []), ("no entries", {"format": proposal.CATALOG_FORMAT}), ("another format", {"format": "x", "entries": []}),
                      ("too many", {"format": proposal.CATALOG_FORMAT, "entries": [{}] * (proposal.MAX_ENTRIES + 1)}),
                      ("nothing of this night", dict(doc, entries=[{"class": "meteor", "utc_beg": 1.0}]))):
        try:
            proposal.proposal(bad, n, cur, (1920, 1200))
            check("proposal: refused: " + what, False)
        except proposal.ProposalError:
            check("proposal: refused: " + what, True)
    r = proposal.proposal({"format": proposal.CATALOG_FORMAT, "entries": []}, n, cur, (1920, 1200))
    check("proposal: an empty file is not an error: nothing to decide", r["rows"] == [] and len(r["missing"]) == 1)


def test_review():
    """The cases a review of the code found."""
    n = FakeNight()
    A = dict(obj("meteor", 100, 110, (10, 10, 50, 50)), id="A", num=1)
    B = dict(obj("meteor", 100, 110), id="B", num=2)   # no points
    rows, _ = proposal.compare([obj("meteor", 100, 110, (40, 10, 80, 50))], [A, B])
    check("pairing: a label with its points 30 px away wins over a label without points", rows[0]["id"] == "A")
    C = dict(obj("meteor", 100, 110, (100, 10, 140, 50)), id="C", num=3)
    rows, _ = proposal.compare([obj("meteor", 100, 110, (12, 10, 52, 50))], [dict(A, gbeg=101), C])
    check("pairing: the closest wins over the one with one frame more in common", rows[0]["id"] == "A")
    plane = dict(obj("plane", 0, 400), id="P", num=1)
    rows, missing = proposal.compare([obj("meteor", 200, 210, (5, 5, 9, 9))], [plane])
    check("pairing: a short object inside a long label without points is new (the plane is never rewritten)",
          rows[0]["status"] == "new" and [m["id"] for m in missing] == ["P"])
    rows, _ = proposal.compare([obj("plane", 0, 380)], [plane])
    check("pairing: without points, most of the window in common: the same object", rows[0]["id"] == "P")
    big = 10 ** 400
    check("a number too large for a float is no number", proposal._num(big) is None and proposal.g_of_utc(n, big) is None)
    t = view_utc(n, 100)
    check("a time that falls between two frames is not in this night", proposal.g_of_utc(n, t + 0.02) is None and proposal.g_of_utc(n, t + 0.001) == 100)
    over = FakeNight()   # the second segment starts 0.2 s before the first one ends (a rate a little above the one written)
    over.segs[1].utc0 = over.segs[0].utc0 + 1000 / 25.0 - 0.2
    over.segs[0].utc0 += 0.0123
    check("two segments that overlap: a time goes to the one where it falls on a frame",
          proposal.g_of_utc(over, view_utc(over, 1002)) == 1002 and proposal.g_of_utc(over, view_utc(over, 995)) == 995)
    e = {"class": "meteor", "utc_beg": view_utc(n, 1995), "utc_end": view_utc(n, 1999) + 5}
    check("an end given but not in this night: left out, never cut to one frame", proposal.place(e, n) is None)
    doc = {"format": proposal.CATALOG_FORMAT, "entries": [{"class": "meteor", "utc_beg": view_utc(n, 50), "utc_end": view_utc(n, 60), "xbeg": 1, "ybeg": 1, "xend": 9, "yend": 9}] * 2}
    r = proposal.proposal(doc, n, [], (64, 48))
    check("an object twice in the file is proposed once", len(r["rows"]) == 1 and r["skipped"] == {"twice in the file": 1})
    other = {"format": proposal.CATALOG_FORMAT, "entries": [{"class": "meteor", "utc_beg": view_utc(n, g) + 0.013, "utc_end": view_utc(n, g + 3) + 0.013} for g in range(0, 900, 10)]
             + [{"class": "meteor", "utc_beg": view_utc(n, 5), "utc_end": view_utc(n, 6)}]}
    try:
        proposal.proposal(other, n, [], (64, 48))
        check("the labels of another recording at the same hours: refused", False)
    except proposal.ProposalError as ex:
        check("the labels of another recording at the same hours: refused", "another recording" in str(ex))
    try:
        proposal.proposal({"format": proposal.CATALOG_FORMAT, "entries": [1, 2]}, n, [], (64, 48))
        check("a file of no object at all: refused", False)
    except proposal.ProposalError:
        check("a file of no object at all: refused", True)
    try:
        proposal.proposal({"format": "x" * 10 ** 6, "entries": []}, n, [], (64, 48))
    except proposal.ProposalError as ex:
        check("a strange format is not echoed whole", len(str(ex)) < 200)
    import time
    cur = [dict(obj("meteor", 100, 110, (10, 10, 50, 50)), id="c%d" % i, num=i) for i in range(1000)]
    t0 = time.time()
    proposal.compare([obj("meteor", 100, 110, (10, 10, 50, 50))] * 5000, cur)
    check("5000 objects against 1000 labels at the same frames: a few seconds at most", time.time() - t0 < 5, time.time() - t0)


if __name__ == "__main__":
    test_place()
    test_compare()
    test_proposal()
    test_review()
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    sys.exit(1 if FAILS else 0)
