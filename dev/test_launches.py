#!/usr/bin/env python3
"""Tests of the launch records of a night and of what is told from them (meteorlink/recording/launches.py):
python3 dev/test_launches.py"""
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import launches  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:400]) if not ok and detail else ""))


def record(acq, n, name=None, mode="full", **more):
    """The record of launch n as the runner writes it: the sizes of the log and of the index at this moment."""
    rec = dict({"version": launches.VERSION, "n": n, "launch": name or "20261212_18%02d00" % n, "mode": mode, "boot_id": "b1",
                "log_size": launches.synced_size(os.path.join(acq, launches.LOG)),
                "index_size": launches.synced_size(os.path.join(os.path.dirname(acq), "fmdt_index.csv"))}, **more)
    launches.write(acq, rec, new=True)
    return rec


def say(acq, text):
    with open(os.path.join(acq, launches.LOG), "ab") as f:
        f.write(text if isinstance(text, bytes) else text.encode())


def started(acq, rec, command="driver acquire --out NIGHT"):
    say(acq, "[2026-12-12T18:00:00Z] (II) night runner: %s%s\n" % (launches.start_line(rec["n"], rec["launch"], rec["mode"]), command))


def segment(acq, name, first, t="2026-12-12T18:00:01.000Z"):
    say(acq, "[%s] (II) segment %s first=%d\n" % (t, name, first))


def launch(acq, n, segs, **more):
    rec = record(acq, n, **more)
    started(acq, rec)
    for name, first in segs:
        segment(acq, name, first)
    return rec


def folder(tmp, name):
    acq = os.path.join(tmp, name, "acquisition")
    os.makedirs(acq)
    return acq


def seen(acq):
    L = launches.Launches(acq).refresh()
    return L, [(e["n"], e["proven"], e["segments"]) for e in L.list]


def test_records(tmp):
    acq = folder(tmp, "records")
    check("a folder without record: no launch", launches.read(acq) == [] and launches.numbers(acq) == [])
    check("a folder that is not there: no launch, no error", launches.read(os.path.join(tmp, "none")) == [])
    r1 = record(acq, 1)
    check("the record is written under its name, nothing else is left", os.listdir(acq) == ["launch_1.json"], os.listdir(acq))
    check("and read back as it was written", launches.read(acq) == [r1], launches.read(acq))
    try:
        launches.write(acq, dict(r1, launch="other"), new=True)
        check("a new record never takes the number of another one", False, "written")
    except FileExistsError:
        check("a new record never takes the number of another one", launches.read(acq) == [r1])
    launches.write(acq, dict(r1, driver={"pid": 4242, "sid": 4242}))
    check("the record of a launch is completed in place", launches.read(acq)[0].get("driver") == {"pid": 4242, "sid": 4242}
          and os.listdir(acq) == ["launch_1.json"])
    for n in (2, 10, 3):
        record(acq, n)
    check("the records come by number, not by name", [r["n"] for r in launches.read(acq)] == [1, 2, 3, 10])
    for name in ("launch_x.json", "launch_01.json", "launch_0.json", ".launch_4.json.tmp", "launch_5.json.bak", "launch_.json"):
        with open(os.path.join(acq, name), "w") as f:
            f.write("{}")
    check("a file that is not a record is not one", launches.numbers(acq) == [1, 2, 3, 10], launches.numbers(acq))
    bad = {"cut short": '{"n": 2, "launch": "x", "mod', "not an object": "[1, 2]", "of another launch": json.dumps(dict(r1, n=7)),
           "no size of the log": json.dumps({k: v for k, v in dict(r1, n=2).items() if k != "log_size"}),
           "a size that is not one": json.dumps(dict(r1, n=2, log_size=-1)),
           "a size that is yes or no": json.dumps(dict(r1, n=2, index_size=True)),
           "no name": json.dumps(dict(r1, n=2, launch=None)), "empty": "",
           "whose name holds a space": json.dumps(dict(r1, n=2, launch="a b")),
           "whose mode is empty": json.dumps(dict(r1, n=2, mode="")),
           "whose number is yes": json.dumps(dict(r1, n=True)),
           "whose driver is a text": json.dumps(dict(r1, n=2, driver="x")),
           "whose driver is a list": json.dumps(dict(r1, n=2, driver=[1])),
           "whose alive_before is a number": json.dumps(dict(r1, n=2, alive_before=1)),
           "whose alive_before holds a text": json.dumps(dict(r1, n=2, alive_before=[1, "2"])),
           "whose end is a text": json.dumps(dict(r1, n=2, closed="yes")),
           "whose boot is a number": json.dumps(dict(r1, n=2, boot_id=12)),
           "whose runs of FMDT are no list": json.dumps(dict(r1, n=2, fmdt={"run": 1})),
           "whose runs of FMDT are numbers": json.dumps(dict(r1, n=2, fmdt=[1])),
           "whose detection is a text": json.dumps(dict(r1, n=2, detection="on")),
           "whose features are a text": json.dumps(dict(r1, n=2, features="segment_lines")),
           "whose name is too long": json.dumps(dict(r1, n=2, launch="x" * 101)),
           "whose name is no text that can be written": json.dumps(dict(r1, n=2, launch="\ud800")),
           "whose name holds a slash": json.dumps(dict(r1, n=2, launch="a/b")),
           "of a later version": json.dumps(dict(r1, n=2, version=launches.VERSION + 1)),
           "whose version is a text": json.dumps(dict(r1, n=2, version="1")),
           "nested without end": "[" * 2000000}   # (deep enough for every Python to give up on it)
    for what, text in bad.items():
        with open(launches.record_path(acq, 2), "w") as f:
            f.write(text)
        got = launches.read(acq)[1]
        check("a record %s cannot be read, and is still there" % what, got["n"] == 2 and got.get("unreadable") and len(got) == 2, got)
        L = launches.Launches(acq).refresh()   # ... and nothing raises on it
        check("... and nothing is told of its launch", L.list[1]["why"].startswith("its record cannot be read")
              and launches.driver_over(got, "b1") is None, L.list[1])
    with open(launches.record_path(acq, 2), "w") as f:
        json.dump(dict(r1, n=2, boot_id=None, driver=None, closed=None, alive_before=None, fmdt=None, features=None, detection=None,
                       version=None), f)
    check("what a record may leave out is left out", not launches.read(acq)[1].get("unreadable"), launches.read(acq)[1])
    there = sorted(os.listdir(acq))
    for what, rec in (("a name that holds a space", dict(r1, n=11, launch="a b")), ("a number no file has", dict(r1, n=10 ** 9)),
                      ("a later version", dict(r1, n=11, version=launches.VERSION + 1)), ("a driver that is a text", dict(r1, n=11, driver="x"))):
        try:
            launches.write(acq, rec, new=True)
            check("a record with %s is not written" % what, False, "written")
        except ValueError:
            check("a record with %s is not written, and nothing is left of it" % what, sorted(os.listdir(acq)) == there, os.listdir(acq))
    check("the size of a file that is not there is 0", launches.synced_size(os.path.join(acq, "nothing")) == 0)
    say(acq, b"x" * 1234)
    check("the size of a file is the one it has", launches.synced_size(os.path.join(acq, launches.LOG)) == 1234)
    log = os.path.join(acq, "a.log")
    check("a log that is not there needs no line end", launches.end_last_line(log) is True and not os.path.exists(log))
    open(log, "wb").close()
    check("nor an empty one", launches.end_last_line(log) is True and os.path.getsize(log) == 0)
    with open(log, "wb") as f:
        f.write(b"one\ntwo")
    check("a last line without end is ended, and said cut short", launches.end_last_line(log) is True
          and open(log, "rb").read() == b"one\ntwo [cut short]\n", open(log, "rb").read())
    check("once", launches.end_last_line(log) is True and open(log, "rb").read() == b"one\ntwo [cut short]\n")
    check("what is not a file: it cannot be told", launches.end_last_line(acq) is False)
    check("a segment has one name, whatever its file",
          [launches.stem(x) for x in ("seg_20261212_180000.000.bin", "/n/recording/seg_20261212_180000.000.binz", "seg_1.csv", "seg_2")]
          == ["seg_20261212_180000.000", "seg_20261212_180000.000", "seg_1", "seg_2"])


A, B, C, D, E = ("seg_20261212_18%02d00.000" % i for i in range(5))


def folder_with(tmp, name, **more):
    """The folder of one launch that is in order, with what `more` adds to its record."""
    acq = folder(tmp, name)
    launch(acq, 1, [(A + ".bin", 0)], **more)
    return acq


def test_parts(tmp):
    acq = folder(tmp, "none")
    say(acq, "[t] (II) night runner: driver acquire\n[t] (II) segment %s.bin first=0\n" % A)
    L, got = seen(acq)
    check("a night of before the records: no launch, no segment of a launch, nothing wrong",
          got == [] and L.problem is None and L.of(A + ".bin") is None, (got, L.problem))

    acq = folder(tmp, "one")
    launch(acq, 1, [(B + ".bin", 600), (A + ".bin", 0)])
    say(acq, "[t] (II) 600 frames written\n[t] (EE) segment %s.bin first=9\n[t] (II) segment %s.bin first=12 and more\n" % (C, C))
    L, got = seen(acq)
    check("the segments a launch announced are its own, in the order of their first frame", got == [(1, True, [(A, 0), (B, 600)])], got)
    check("asked by file, compressed or not, by path or by name",
          [L.of(x) for x in (A + ".bin", A + ".binz", os.path.join(tmp, "recording", B + ".bin"), B, C + ".bin", "x")]
          == [(1, 0), (1, 0), (1, 600), (1, 600), None, None])
    check("its part of the log, and its one start", (L.list[0]["start"], L.list[0]["end"], L.list[0]["starts"]) == (0, None, 1), L.list[0])

    say(acq, "[t] (II) segment %s.bin first=1200" % C)   # the line is being written
    L.refresh()
    check("a line that is not ended yet is not read", L.of(C) is None)
    say(acq, "\n")
    L.refresh()
    check("and is, once ended", L.of(C) == (1, 1200), L.list)
    reads = []
    real = open

    class Counted:   # the log, with the size of each reading of it noted
        def __init__(self, f):
            self.f, self.seek = f, f.seek

        def read(self, n=-1):
            reads.append(n)
            return self.f.read(n)

        def __enter__(self):
            return self

        def __exit__(self, *x):
            self.f.close()

    def counting(path, *a, **k):
        f = real(path, *a, **k)
        return Counted(f) if str(path).endswith(launches.LOG) else f

    launches.open = counting
    try:
        L.refresh()
        check("a log that did not grow is not read again", reads == [], reads)
        segment(acq, D + ".bin", 1800)
        L.refresh()
        check("a log that grew is read where it grew only", len(reads) == 1 and 0 < reads[0] < 100 and L.of(D) == (1, 1800), reads)
    finally:
        del launches.open

    acq = folder(tmp, "back")
    launch(acq, 1, [(C + ".bin", 0), (A + ".bin", 600), (B + ".bin", 1200)])   # the clock was put back during the launch
    check("the order of the segments of a launch is the one of their frames, whatever their names say",
          seen(acq)[1] == [(1, True, [(C, 0), (A, 600), (B, 1200)])], seen(acq)[1])

    acq = folder(tmp, "two")
    launch(acq, 1, [(A + ".bin", 0), (B + ".bin", 600)])
    r2 = launch(acq, 2, [(C + ".bin", 0), (D + ".bin", 600)])
    L, got = seen(acq)
    check("two launches: each one its segments, by the part of the log of each",
          got == [(1, True, [(A, 0), (B, 600)]), (2, True, [(C, 0), (D, 600)])], got)
    check("the part of a launch ends where the next one starts", L.list[0]["end"] == r2["log_size"] == L.list[1]["start"], L.list)

    acq = folder(tmp, "ended")
    launch(acq, 1, [(A + ".bin", 0)])
    say(acq, "[t] (II) segment %s.bin first=6" % B)   # "first=600", cut short by a power cut
    launches.end_last_line(os.path.join(acq, launches.LOG))   # (the runner ends the line before it notes the size)
    launch(acq, 2, [(C + ".bin", 0)])
    L, got = seen(acq)
    check("a line cut short and then ended is not a line: what it says of a segment is not taken for whole",
          got == [(1, True, [(A, 0)]), (2, True, [(C, 0)])] and L.of(B) is None, got)

    acq = folder(tmp, "cut")
    launch(acq, 1, [(A + ".bin", 0)])
    say(acq, "[t] (II) segment %s.bin first=6" % B)   # cut short, and the runner could not end the line
    launch(acq, 2, [(C + ".bin", 0)])
    L, got = seen(acq)
    check("a line cut short at the end of a launch is not one, for neither launch", got[0] == (1, True, [(A, 0)]) and L.of(B) is None, got)

    acq = folder(tmp, "never")
    launch(acq, 1, [(A + ".bin", 0)])
    record(acq, 2)   # its driver could not be started: no start line
    launch(acq, 3, [(B + ".bin", 0)])
    L, got = seen(acq)
    check("a launch whose driver was never started holds nothing, and takes nothing from the others",
          got == [(1, True, [(A, 0)]), (2, False, []), (3, True, [(B, 0)])] and L.list[1]["starts"] == 0
          and "never started" in L.list[1]["why"], L.list)

    acq = folder(tmp, "norecord")
    launch(acq, 1, [(A + ".bin", 0)])
    say(acq, "[t] (II) night runner: driver acquire --out NIGHT\n")   # a launch that wrote no record (it could not)
    segment(acq, B + ".bin", 0)
    L, got = seen(acq)
    check("a start without a record in the part of a launch: nothing of that part is proven",
          got == [(1, False, [])] and L.list[0]["starts"] == 2 and L.of(A) is None and "2 starts" in L.list[0]["why"], L.list)

    acq = folder(tmp, "other")
    rec = record(acq, 1)
    started(acq, dict(rec, launch="20260101_000000"))
    segment(acq, A + ".bin", 0)
    L, got = seen(acq)
    check("a start that is not the one of the record proves nothing", got == [(1, False, [])] and "not the one of its record" in L.list[0]["why"], L.list)
    acq = folder(tmp, "mode")
    rec = record(acq, 1)
    started(acq, dict(rec, mode="meteors"))
    segment(acq, A + ".bin", 0)
    check("nor one of another mode", seen(acq)[1] == [(1, False, [])])
    acq = folder(tmp, "number")
    rec = record(acq, 12)
    started(acq, dict(rec, n=1))
    segment(acq, A + ".bin", 0)
    check("nor one of another number (launch 1 is not launch 12)", seen(acq)[1] == [(12, False, [])])

    acq = folder(tmp, "alive")
    launch(acq, 1, [(A + ".bin", 0)])
    launch(acq, 2, [(B + ".bin", 0)], alive_before=[1])
    segment(acq, C + ".bin", 600)   # written by the driver of launch 1, or by the one of launch 2
    L, got = seen(acq)
    check("a launch started while the driver of another one lived, or may have: its part proves nothing",
          got == [(1, True, [(A, 0)]), (2, False, [])] and "launch 1 lived" in L.list[1]["why"], L.list)

    acq = folder(tmp, "twice")
    launch(acq, 1, [(A + ".bin", 0), (B + ".bin", 600)])
    launch(acq, 2, [(B + ".bin", 0), (C + ".bin", 600)])   # a clock put back: the same name again
    L, got = seen(acq)
    check("a segment two launches announced belongs to none", got == [(1, True, [(A, 0)]), (2, True, [(C, 600)])] and L.of(B) is None, got)

    acq = folder(tmp, "unreadable")
    launch(acq, 1, [(A + ".bin", 0)])
    launch(acq, 2, [(B + ".bin", 0)])
    launch(acq, 3, [(C + ".bin", 0)])
    launch(acq, 4, [(D + ".bin", 0)])
    launch(acq, 5, [(E + ".bin", 0)], boot_id="b2")
    with open(launches.record_path(acq, 2), "w") as f:
        f.write("{")
    L, got = seen(acq)
    check("a record that cannot be read: its launch proves nothing, nor the one before it, nor those after it (its driver may live)",
          got[:4] == [(1, False, []), (2, False, []), (3, False, []), (4, False, [])] and L.problem is None
          and "no record" in L.list[2]["why"] and L.list[3]["why"] == L.list[2]["why"], (got, L.problem, L.list[2]["why"]))
    check("... until the machine restarted: the launches of another boot are proven again", got[4] == (5, True, [(E, 0)]), got)
    check("the start of that record is the one of no record", L.stray == [{"before": 3, "boot_id": "b1", "starts": 1}], L.stray)

    acq = folder(tmp, "lost")
    launch(acq, 1, [(A + ".bin", 0)])
    launch(acq, 2, [(B + ".bin", 0)])
    launch(acq, 3, [(C + ".bin", 0)])
    os.remove(launches.record_path(acq, 2))
    L, got = seen(acq)
    check("a record that was removed: the launch before it holds two starts, and the one after it may be written by its driver",
          got == [(1, False, []), (3, False, [])] and L.stray == [{"before": 3, "boot_id": "b1", "starts": 1}], (got, L.stray))

    # A start that is the one of no record: a night started before these records, a launch whose record could not be
    # written. Nothing says when its driver ended
    acq = folder(tmp, "before")
    say(acq, "[t] (II) night runner: driver acquire --out NIGHT\n")
    segment(acq, A + ".bin", 0)
    L = launches.Launches(acq).refresh()
    check("a folder with a start and no record: a launch started now comes after a driver that may live",
          L.list == [] and L.stray == [{"before": None, "boot_id": None, "starts": 1}] and L.unrecorded("b1") is True, L.stray)
    launch(acq, 1, [(B + ".bin", 0)])
    segment(acq, C + ".bin", 600)   # written by the driver of launch 1, or by the one that has no record
    launch(acq, 2, [(D + ".bin", 0)])
    launch(acq, 3, [(E + ".bin", 0)], boot_id="b2")
    L, got = seen(acq)
    check("the launches after it prove nothing while nothing says the machine restarted; they do after",
          got == [(1, False, []), (2, False, []), (3, True, [(E, 0)])] and "has no record" in L.list[0]["why"]
          and L.list[0]["starts"] == 1 and L.of(B) is None and L.of(C) is None, (got, L.list[0]))
    check("a launch to come: after it in the boot of the first record, not in another",
          L.unrecorded("b1") is True and L.unrecorded("b2") is False and L.unrecorded("b3") is False
          and L.unrecorded("?") is True and L.unrecorded(None) is True)

    acq = folder(tmp, "noboot")
    say(acq, "[t] (II) night runner: driver acquire --out NIGHT\n")
    launch(acq, 1, [(A + ".bin", 0)], boot_id=None)
    launch(acq, 2, [(B + ".bin", 0)], boot_id="b2")
    launch(acq, 3, [(C + ".bin", 0)], boot_id="?")
    check("a record that does not say its boot rules nothing out", seen(acq)[1] == [(1, False, []), (2, False, []), (3, False, [])], seen(acq)[1])

    acq = folder(tmp, "between")
    launch(acq, 1, [(A + ".bin", 0)])
    launch(acq, 2, [(B + ".bin", 0)])
    say(acq, "[t] (II) night runner: driver acquire --out NIGHT\n")   # a launch without record, between two that have one
    launch(acq, 3, [(C + ".bin", 0)])
    launch(acq, 4, [(D + ".bin", 0)])
    launch(acq, 5, [(E + ".bin", 0)], boot_id="b2")
    L, got = seen(acq)
    check("a start without record between two launches: the one before it is not touched, those after it are",
          got == [(1, True, [(A, 0)]), (2, False, []), (3, False, []), (4, False, []), (5, True, [(E, 0)])]
          and L.stray == [{"before": 3, "boot_id": "b1", "starts": 1}], (got, L.stray))
    check("the runner noted it in its record: believed whatever the log says",
          [launches.Launches(folder_with(tmp, "noted", unrecorded_before=True)).refresh().list[0]["proven"],
           launches.Launches(folder_with(tmp, "not noted")).refresh().list[0]["proven"]] == [False, True])

    acq = folder(tmp, "glued")
    launch(acq, 1, [(A + ".bin", 0)])
    say(acq, "[t] (II) 12 fra")   # a line cut short that nothing could end, then a launch that could write no record
    say(acq, "[t] (II) night runner: driver acquire --out NIGHT\n")
    segment(acq, B + ".bin", 0)
    L, got = seen(acq)
    check("a start written after a line cut short is a start all the same", got == [(1, False, [])] and L.list[0]["starts"] == 2
          and L.of(B) is None, L.list)

    acq = folder(tmp, "cutstart")
    log = os.path.join(acq, launches.LOG)
    launch(acq, 1, [(A + ".bin", 0)])
    rec = record(acq, 2)
    say(acq, "[t] (II) night runner: launch 2 2026")   # the power went while its start line was written
    launches.end_last_line(log)
    rec = record(acq, 3)
    say(acq, "[t] (II) night runner: %s/usr/bin/dri" % launches.start_line(3, rec["launch"], "full"))   # ... or a little later
    launches.end_last_line(log)
    launch(acq, 4, [(B + ".bin", 0)])
    L, got = seen(acq)
    check("a start line cut short is the one of its record: its driver was not started, and the launches after it are proven",
          got == [(1, True, [(A, 0)]), (2, False, []), (3, False, []), (4, True, [(B, 0)])] and "cut short" in L.list[1]["why"]
          and "cut short" in L.list[2]["why"] and L.list[1]["starts"] == 1 and L.stray == [], (got, L.list[1], L.stray))

    acq = folder(tmp, "partstart")
    launch(acq, 1, [(A + ".bin", 0)])
    record(acq, 2)
    say(acq, "[t] (II) night runner: launch 2 2026\n")   # a part of its start line, and nothing says it was cut
    launch(acq, 3, [(B + ".bin", 0)])
    L, got = seen(acq)
    check("a part of a start line that is not said cut short is the start of no record",
          got == [(1, True, [(A, 0)]), (2, False, []), (3, False, [])] and "not the one of its record" in L.list[1]["why"]
          and L.stray == [{"before": 3, "boot_id": "b1", "starts": 1}], (got, L.stray))

    acq = folder(tmp, "many")
    launch(acq, 1, [(A + ".bin", 0)])
    say(acq, "[t] (II) night runner: x\n" * 500)
    L, got = seen(acq)
    check("many starts in one part: all counted, few kept", L.list[0]["starts"] == 501 and L.stray[0]["starts"] == 500
          and len(L._parts[1]["starts"]) == launches.STARTS_KEPT, (L.list[0]["starts"], L.stray))

    acq = folder(tmp, "long")
    rec = record(acq, 1)
    started(acq, rec)
    say(acq, "[t] (II) segment %s.bin first=%s\n[t] (II) segment %s.bin first=7\n" % (A, "9" * 5000, B))
    check("a first frame no counter reaches is no number, and breaks nothing", seen(acq)[1] == [(1, True, [(B, 7)])], seen(acq)[1])

    acq = folder(tmp, "order")
    launch(acq, 1, [(A + ".bin", 0)])
    launch(acq, 2, [(B + ".bin", 0)])
    r = launches.read(acq)[0]
    launches.write(acq, dict(r, log_size=10 ** 6))
    L, got = seen(acq)
    check("records that do not follow each other in the log: nothing is proven, and it is said",
          got == [(1, False, []), (2, False, [])] and "do not follow" in (L.problem or ""), (got, L.problem))

    acq = folder(tmp, "short")
    launch(acq, 1, [(A + ".bin", 0)])
    launch(acq, 2, [(B + ".bin", 0)])
    size = launches.read(acq)[1]["log_size"]
    with open(os.path.join(acq, launches.LOG), "r+b") as f:
        f.truncate(size - 5)   # the log came back shorter than what a record noted (a power cut, a copy that failed)
    L, got = seen(acq)
    check("a log shorter than what a record noted of it: nothing is proven, and it is said",
          got == [(1, False, []), (2, False, [])] and "shorter" in (L.problem or ""), (got, L.problem))

    acq = folder(tmp, "nolog")
    record(acq, 1)
    L, got = seen(acq)
    check("a record and no log: a launch whose driver was never started", got == [(1, False, [])] and L.list[0]["starts"] == 0, L.list)
    os.mkdir(os.path.join(acq, launches.LOG))
    real = os.path.getsize

    def refused(path):
        if str(path).endswith(launches.LOG):
            raise PermissionError(13, "refused", path)
        return real(path)

    launches.os.path.getsize = refused
    try:
        L, got = seen(acq)
    finally:
        launches.os.path.getsize = real
    check("a log that cannot be read: whether a driver was started cannot be told, and a launch to come is not proven",
          got == [(1, False, [])] and L.list[0]["starts"] is None and "cannot be read" in (L.problem or "") and L.unrecorded("b9") is True,
          (L.list, L.problem))

    acq = folder(tmp, "names")
    rec = record(acq, 1)
    started(acq, rec)
    for name in ("../seg_1.bin", "seg_1.csv", "/abs/seg_1.bin", "seg_a.bin", "frames.bin", "seg_.bin"):
        segment(acq, name, 0)
    say(acq, b"[t] (II) segment seg_\xff\xfe.bin first=0\n\x00\x01\xff binary \xe9\n")
    segment(acq, A + ".binz", 5)
    L, got = seen(acq)
    check("what is announced and is not the name of a segment file is not a segment; bytes that are no text break nothing",
          got == [(1, True, [(A, 5)])], got)

    acq = folder(tmp, "live")
    L = launches.Launches(acq)
    check("nothing yet", L.refresh().list == [])
    r1 = launch(acq, 1, [(A + ".bin", 0)])
    check("a first launch appears", [(e["n"], e["proven"]) for e in L.refresh().list] == [(1, True)] and L.of(A) == (1, 0))
    segment(acq, B + ".bin", 600)
    launch(acq, 2, [(C + ".bin", 0)])
    L.refresh()
    check("a second one too, and what the first announced meanwhile stays its own",
          [(e["n"], e["proven"], e["segments"]) for e in L.list] == [(1, True, [(A, 0), (B, 600)]), (2, True, [(C, 0)])], L.list)
    launches.write(acq, dict(r1, closed={"t": 1.0}))
    check("a record that is completed is read again", L.refresh().list[0]["record"].get("closed") == {"t": 1.0})
    with open(os.path.join(acq, launches.LOG), "wb") as f:
        f.write(b"")   # the log was emptied under the reader
    L.refresh()
    check("a log emptied under the reader: nothing is proven any more", not any(e["proven"] for e in L.list) and L.of(A) is None, L.list)


def test_sessions(tmp):
    check("no session number: it cannot be told",
          [launches.session_alive(x) for x in (None, True, 0, 1, -5, "12", 3.0, 2 ** 31, 10 ** 30)] == [None] * 9)
    # a driver that starts a program and ends (a wrapper): the program stays in its session
    code = "import subprocess, sys; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); print(p.pid, flush=True)"
    drv = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, start_new_session=True, text=True)
    child = int(drv.stdout.readline())
    drv.wait()
    try:
        check("the session of a driver that ended lives while a program it started does", launches.session_alive(drv.pid) is True)
        rec = {"n": 1, "boot_id": "b1", "driver": {"pid": drv.pid, "sid": drv.pid}}
        check("its launch is not over", launches.driver_over(rec, "b1") is False)
        check("it is after a restart of the machine", launches.driver_over(rec, "b2") is True)
        check("and once its record is closed", launches.driver_over(dict(rec, closed={"t": 1.0}), "b1") is True)
        check("without the boot of the machine, of the record or of now, it cannot be told",
              [launches.driver_over(dict(rec, boot_id=None), "b1"), launches.driver_over(rec, None), launches.driver_over(rec, "?")] == [None] * 3)
        check("nor without the session of the driver", launches.driver_over({"n": 1, "boot_id": "b1"}, "b1") is None)
        check("nor from a record that cannot be read", launches.driver_over({"n": 1, "unreadable": "x"}, "b1") is None)
    finally:
        os.kill(child, 9)
    t = time.monotonic()
    while launches.session_alive(drv.pid) and time.monotonic() - t < 10:
        time.sleep(0.05)
    check("a session nothing is left of is over", launches.session_alive(drv.pid) is False)
    check("its launch too", launches.driver_over({"n": 1, "boot_id": "b1", "driver": {"sid": drv.pid}}, "b1") is True)
    own = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    t = time.monotonic()
    while own.poll() is None and time.monotonic() - t < 10:   # (poll collects it)
        time.sleep(0.05)
    check("a driver that ended and started nothing: over", launches.session_alive(own.pid) is False)
    if os.path.isdir("/proc/self/task"):   # Linux: what /proc says of each process
        z = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
        t = time.monotonic()
        while time.monotonic() - t < 10 and b") Z " not in open("/proc/%d/stat" % z.pid, "rb").read():
            time.sleep(0.05)
        try:
            check("a driver that has ended and is not collected yet writes nothing: over", launches.session_alive(z.pid) is False)
            real_list = os.listdir
            launches.os.listdir = lambda p: ["1", "2"] if str(p) == "/proc/%d/task" % z.pid else real_list(p)
            try:
                check("unless one of its threads is still there", launches.session_alive(z.pid) is True)
            finally:
                launches.os.listdir = real_list
            real_open = open
            other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)

            def refusing(pid, error):
                def refused(path, *a, **k):
                    if str(path) == "/proc/%d/stat" % pid:
                        raise error
                    return real_open(path, *a, **k)
                return refused

            try:
                launches.open = refusing(os.getpid(), OSError(5, "input/output error"))
                check("a process that cannot be read may be of the session: it cannot be told", launches.session_alive(z.pid) is None)
                check("... and the launch is not said over", launches.driver_over({"n": 1, "boot_id": "b1", "driver": {"sid": z.pid}}, "b1") is None)
                launches.open = refusing(os.getpid(), PermissionError(13, "refused"))
                check("a process whose state is hidden and that is of another session: over all the same", launches.session_alive(z.pid) is False)
                launches.open = refusing(other.pid, PermissionError(13, "refused"))
                check("a process whose state is hidden and that is of the session: alive", launches.session_alive(other.pid) is True)
            finally:
                del launches.open
                other.kill()
                other.wait()
        finally:
            z.wait()


def main():
    for t in (test_records, test_parts, test_sessions):
        with tempfile.TemporaryDirectory(prefix="launches_test_") as tmp:
            t(tmp)
    print("%d checks, %d failed" % tuple(CHECKS))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
