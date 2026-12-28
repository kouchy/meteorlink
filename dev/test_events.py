#!/usr/bin/env python3
"""An event (meteorlink/recording/events.py): frames copied out of the segments of a night, as they are.

    python3 dev/test_events.py

Segments made up in a temporary folder (compressed and raw), no disk, no camera. What is asked: the frames and the
rows of an event are the ones of the segments byte for byte; a stop at any step of the writing leaves nothing that
counts, or a whole event; an event is never replaced; nothing is written where the folder is read only.
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import events, host, layout, segz  # noqa: E402

FAILS = []
N = [0]
FB = 48   # bytes of a frame
HEAD = b"Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n"


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:400]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


def frame_of(fi):
    return (hashlib.sha256(b"frame %d" % fi).digest() + hashlib.sha256(b"more %d" % fi).digest())[:FB]


def row(fi):
    return b"20261218_13%02d%02d.%06d,%d,0,%d,%d\n" % (20 + fi // 1500, fi // 25 % 60, fi % 25 * 40000, 1000 + fi, fi, 77 * fi)


def seg(folder, name, fi0, n, packed=True, codec="none", finish=True, rows=None):
    """A segment of n frames from Frame_Index fi0, and its .csv. Returns its path."""
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, name + (segz.EXT if packed else ".bin"))
    if packed:
        w = segz.Writer(p, 8, 4, "Mono12p", FB, codec=codec)
        for fi in range(fi0, fi0 + n):
            w.write(frame_of(fi))
        w.close(finish=finish)
    else:
        with open(p, "wb") as f:
            for fi in range(fi0, fi0 + n):
                f.write(frame_of(fi))
    with open(segz.csv_path(p), "wb") as f:
        f.write(HEAD + b"".join(row(fi) for fi in range(fi0, fi0 + n)) if rows is None else rows)
    return p


def tree(folder):
    out = {}
    for d, _, files in os.walk(folder):
        for n in files:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, folder)] = hashlib.sha256(f.read()).hexdigest()
    return out


def refused(what, call, word=""):
    try:
        call()
    except events.EventError as e:
        check(what, word in str(e), e)
        return str(e)
    check(what, False, "no error")
    return ""


def records(path):
    r = segz.Reader(path)
    return [r.read_record(k) for k in range(r.refresh())]


class Stop(BaseException):
    """The program stopped dead (not an error write() could tidy up after)."""


def stop_at(step):
    def at(s):
        if s == step:
            raise Stop(step)
    return at


def test_packed(base, codec):
    rec, ev = os.path.join(base, "recording"), os.path.join(base, "events")
    a = seg(rec, "seg_20261218_132000.000000", 0, 10, codec=codec)
    b = seg(rec, "seg_20261218_132000.400000", 10, 10, codec=codec)
    c = seg(rec, "seg_20261218_132000.800000", 20, 10, codec=codec, finish=False)   # (left without footer by a stop)
    before = tree(rec)
    sheet = events.write(ev, 3, [(a, 7, 3), (b, 0, 10), (c, 0, 2)], about={"why": ["meteor"], "margin_s": 2})
    name = sheet["event"]
    check("[%s] the name: time of the first frame, launch, first Frame_Index" % codec, name == "evt_20261218_132000.280000_L3_F7", name)
    check("... the event is listed, with nothing left over", events.names(ev) == [name] and events.leftovers(ev) == []
          and sorted(os.listdir(ev)) == [name + ".binz", name + ".csv", name + ".json"], os.listdir(ev))
    img = events.images_path(ev, name)
    r = segz.Reader(img)
    check("... a closed compressed file of 15 frames, in the form of the segments", r.refresh() == 15 and r.complete
          and (r.codec, r.transform, r.w, r.h, r.fb, r.fmt) == (segz.CODECS[codec], segz.Reader(a).transform, 8, 4, FB, "Mono12p"))
    check("... each frame decodes to the frame of that Frame_Index", [bytes(r.read(k)) for k in range(15)] == [frame_of(fi) for fi in range(7, 22)])
    want = records(a)[7:] + records(b) + records(c)[:2]
    check("... each record is the one of the segment, byte for byte (payload and CRC-32)", records(img) == want)
    with open(os.path.join(ev, name + ".csv"), "rb") as f:
        check("... the rows are the ones of the segments, byte for byte, under the same header",
              f.read() == HEAD + b"".join(row(fi) for fi in range(7, 22)))
    with open(img, "rb") as f:
        data = f.read()
    check("... the sheet: frames, first and last, their times as written, the sources, size and SHA-256",
          (sheet["frames"], sheet["first"], sheet["last"], sheet["first_ut"], sheet["last_ut"], sheet["launch"]) == (15, 7, 21, "20261218_132000.280000", "20261218_132000.840000", 3)
          and sheet["sources"] == [{"segment": os.path.basename(a), "first": 7, "frames": 3}, {"segment": os.path.basename(b), "first": 0, "frames": 10},
                                   {"segment": os.path.basename(c), "first": 0, "frames": 2}]
          and sheet["images"] == {"file": name + ".binz", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
          and sheet["why"] == ["meteor"] and sheet["margin_s"] == 2, sheet)
    check("... the sheet on the disk is the one returned, and the event reads back whole", events.read(ev, name) == sheet
          and events.verify(ev, name, deep=True) == sheet)
    check("... the segments were not touched", tree(rec) == before)
    whole = events.write(ev, 3, [(b, 0, 10)])
    with open(b, "rb") as f, open(events.images_path(ev, whole["event"]), "rb") as g:
        check("[%s] a whole closed segment taken as an event: the same file, byte for byte" % codec, f.read() == g.read())
    one = events.write(ev, 4, [(a, 0, 1)])
    check("[%s] the first frame of a launch, alone" % codec, one["event"] == "evt_20261218_132000.000000_L4_F0" and one["frames"] == 1
          and events.verify(ev, one["event"], deep=True)["last"] == 0)
    check("... three events listed in the order of their names", len(events.names(ev)) == 3 and events.names(ev) == sorted(events.names(ev)))


def test_raw(base):
    rec, ev = os.path.join(base, "recording"), os.path.join(base, "events")
    a = seg(rec, "seg_20261218_132000.000000", 0, 10, packed=False)
    b = seg(rec, "seg_20261218_132000.400000", 10, 10, packed=False)
    sheet = events.write(ev, 1, [(a, 8, 2), (b, 0, 5)], frame_bytes=FB)
    name = sheet["event"]
    with open(events.images_path(ev, name), "rb") as f:
        data = f.read()
    check("[raw] the frames follow each other, byte for byte, in a .bin", events.images_path(ev, name).endswith(".bin")
          and data == b"".join(frame_of(fi) for fi in range(8, 15)) and events.verify(ev, name)["frames"] == 7 and sheet["frame_bytes"] == FB)
    refused("[raw] without the size of a frame: refused", lambda: events.write(ev, 1, [(a, 0, 2)]), "size of a frame")
    c = seg(rec, "seg_20261218_132000.800000", 20, 10)
    refused("compressed and raw segments in one event: refused", lambda: events.write(ev, 1, [(b, 5, 5), (c, 0, 2)], frame_bytes=FB), "compressed and raw")
    check("... and nothing more is in the folder", sorted(os.listdir(ev)) == [name + ".bin", name + ".csv", name + ".json"], os.listdir(ev))


def test_refused(base):
    rec, ev = os.path.join(base, "recording"), os.path.join(base, "events")
    a = seg(rec, "seg_20261218_132000.000000", 0, 10)
    b = seg(rec, "seg_20261218_132000.400000", 10, 10)
    nothing = lambda what: check("... " + what + ": nothing is left in events/", not os.path.isdir(ev) or os.listdir(ev) == [], os.path.isdir(ev) and os.listdir(ev))
    refused("frames beyond the end of a segment", lambda: events.write(ev, 1, [(a, 8, 3)]), "it holds 10")
    refused("no frame", lambda: events.write(ev, 1, []), "no frame")
    refused("a count that is not a number of frames", lambda: events.write(ev, 1, [(a, 0, 0)]), "asked")
    refused("a launch that is not a number", lambda: events.write(ev, None, [(a, 0, 2)]), "launch")
    refused("a sheet that would say its own frames", lambda: events.write(ev, 1, [(a, 0, 2)], about={"frames": 99}), "computes frames")
    refused("segments given out of order (Frame_Index goes back)", lambda: events.write(ev, 1, [(b, 0, 2), (a, 0, 2)]), "Frame_Index 0 after 11")
    refused("the same frames twice", lambda: events.write(ev, 1, [(a, 0, 2), (a, 0, 2)]), "Frame_Index 0 after 1")
    nothing("refused before anything is written")
    other = os.path.join(rec, "other")
    w = segz.Writer(os.path.join(other, "x") if os.makedirs(other) else os.path.join(other, "seg_20261218_132001.000000.binz"), 4, 8, "Mono12p", FB, codec="none")
    w.write(frame_of(20))
    w.close()
    with open(segz.csv_path(w.path), "wb") as f:
        f.write(HEAD + row(20))
    refused("segments that do not have the same form", lambda: events.write(ev, 1, [(b, 9, 1), (w.path, 0, 1)]), "different forms")
    # which row goes with which frame is never guessed: a .csv that is not as a driver writes it gives no event
    all_rows = lambda n=10, skip=(): b"".join(row(fi) for fi in range(n) if fi not in skip)
    k = [0]

    def odd(rows, finish=True, packed=True):
        k[0] += 1
        return seg(os.path.join(rec, "odd%d" % k[0]), "seg_20261218_132000.000000", 0, 10, rows=rows, finish=finish, packed=packed)
    refused("a closed segment whose last row is cut short", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(9) + row(9)[:-9]), 0, 3)]), "last line is not ended")
    refused("a line in the middle that is not a row", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(4) + b"garbage\n" + all_rows(10, range(5))), 6, 2)]), "row 4 is not a row")
    refused("a row lost in the middle (one row less than frames): the frames before it are refused too",
            lambda: events.write(ev, 1, [(odd(HEAD + all_rows(10, (4,))), 0, 2)]), "9 rows for 10 frames")
    refused("two rows in one line", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(4) + row(4)[:-1] + row(5) + all_rows(10, range(6))), 0, 2)]), "row 4 is not a row")
    refused("more rows than frames", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(11)), 0, 2)]), "11 rows for 10 frames")
    refused("rows whose Frame_Index goes back", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(5) + row(3) + all_rows(10, range(6))), 0, 2)]), "Frame_Index 3 after 4")
    refused("a .csv without the columns of a segment", lambda: events.write(ev, 1, [(odd(all_rows(10)), 0, 2)]), "does not start with the columns")
    refused("a .csv with other columns", lambda: events.write(ev, 1, [(odd(b"A,B,C,D,E\n" + all_rows(10)), 0, 2)]), "does not start with the columns")
    refused("a blank line", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(5) + b"\n" + all_rows(10, range(5))), 0, 2)]), "row 5 is not a row")
    alone = seg(os.path.join(rec, "nocsv"), "seg_20261218_132000.000000", 0, 3)
    os.remove(segz.csv_path(alone))
    refused("a segment without its .csv", lambda: events.write(ev, 1, [(alone, 0, 2)]), ".csv cannot be read")
    for packed in (True, False):
        kind, fb = ("not closed" if packed else "raw"), (None if packed else FB)
        lost = odd(HEAD + all_rows(10, (4,)), finish=False, packed=packed)
        check("[%s] a row lost in the middle: the frames before the Frame_Index left out are taken" % kind,
              events.write(os.path.join(base, "ev5%d" % packed), 1, [(lost, 0, 4)], frame_bytes=fb)["last"] == 3)
        refused("[%s] ... the frames from there on are not (their rows may be the ones of the next frames)" % kind,
                lambda: events.write(ev, 1, [(lost, 3, 2)], frame_bytes=fb), "from frame 4 on")
        named = odd(HEAD + all_rows(10), finish=False, packed=packed)
        moved = os.path.join(os.path.dirname(named), "seg_20261218_132000.040000" + os.path.splitext(named)[1])
        os.rename(segz.csv_path(named), segz.csv_path(moved))
        os.rename(named, moved)
        refused("[%s] as many rows as frames, the first not at the time the segment is named after: none" % kind,
                lambda: events.write(ev, 1, [(moved, 0, 1)], frame_bytes=fb), "from frame 0 on")
        refused("[%s] the first row lost: none" % kind, lambda: events.write(ev, 1, [(odd(HEAD + all_rows(10, (0,)), finish=False, packed=packed), 0, 1)], frame_bytes=fb), "from frame 0 on")
    torn = odd(HEAD + all_rows(10), packed=False)
    with open(torn, "ab") as f:
        f.write(b"half a frame")
    refused("[raw] a file that is not a whole number of frames", lambda: events.write(ev, 1, [(torn, 0, 2)], frame_bytes=FB), "is not a number of frames")
    open_seg = odd(HEAD + all_rows(9) + row(9)[:-9], finish=False)
    check("a segment that was not closed, its last row being written: the frames that have their row are taken",
          events.write(os.path.join(base, "ev2"), 1, [(open_seg, 2, 7)])["last"] == 8)
    refused("... the frame without its row is not", lambda: events.write(ev, 1, [(open_seg, 8, 2)]), "frame 9 has no row yet")
    refused("... two rows missing: refused whole", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(8), finish=False), 0, 2)]), "8 rows for 10 frames (not closed)")
    raw = odd(HEAD + all_rows(9), packed=False)
    check("[raw] one row less than frames (nothing says that a .bin was closed): the frames that have their row are taken",
          events.write(os.path.join(base, "ev2"), 1, [(raw, 0, 2)], frame_bytes=FB)["frames"] == 2)
    refused("[raw] ... the last frame is not", lambda: events.write(ev, 1, [(raw, 8, 2)], frame_bytes=FB), "frame 9 has no row yet")
    refused("[raw] two rows less: refused whole", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(8), packed=False), 0, 2)], frame_bytes=FB), "8 rows for 10 frames")
    refused("[raw] a size of frame that is not the one of the segment", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(10), packed=False), 0, 2)], frame_bytes=FB // 2), "10 rows for 20 frames")
    refused("[raw] ... nor one byte less", lambda: events.write(ev, 1, [(odd(HEAD + all_rows(10), packed=False), 0, 2)], frame_bytes=FB - 1), "is not a number of frames")
    refused("what the sheet is to say cannot be written in a sheet", lambda: events.write(ev, 1, [(a, 0, 2)], about={"x": float("nan")}), "cannot be written")
    refused("a launch number no name can hold", lambda: events.write(ev, 10 ** 9, [(a, 0, 2)]), "would not be the name")
    bad = seg(os.path.join(rec, "bad"), "seg_20261218_132000.000000", 0, 10)
    r = segz.Reader(bad)
    r.refresh()
    with open(bad, "r+b") as f:
        f.seek(r._offset(4) + segz.RECORD.size + 5)
        x = f.read(1)
        f.seek(-1, 1)
        f.write(bytes([x[0] ^ 1]))
    refused("a source frame that does not match its CRC-32", lambda: events.write(ev, 1, [(bad, 2, 5)]), "frame 4")
    nothing("refused while it was written")
    check("... the frames around the damaged one are taken", events.write(os.path.join(base, "ev3"), 1, [(bad, 5, 5)])["frames"] == 5)
    sheet = events.write(ev, 1, [(a, 2, 5)])
    had = tree(ev)
    refused("an event is never written twice", lambda: events.write(ev, 1, [(a, 2, 5)]), "never written twice")
    refused("... nor one that begins at the same frame", lambda: events.write(ev, 1, [(a, 2, 8), (b, 0, 3)]), "never written twice")
    os.rename(os.path.join(ev, sheet["event"] + ".binz"), os.path.join(ev, sheet["event"] + ".bin"))
    refused("... whatever the form of its frames", lambda: events.write(ev, 1, [(a, 2, 5)]), "never written twice")
    os.rename(os.path.join(ev, sheet["event"] + ".bin"), os.path.join(ev, sheet["event"] + ".binz"))
    check("... and the one that is there did not change", tree(ev) == had)
    check("the same frames in another launch are another event", events.write(ev, 2, [(a, 2, 5)])["event"] != sheet["event"])
    had = tree(ev)
    check("cleaning a folder of whole events removes nothing", events.clean(ev) == [] and tree(ev) == had)
    with open(os.path.join(ev, sheet["event"] + ".binz.part"), "w") as f:
        f.write("left")
    with open(os.path.join(ev, "evt_20261218_140000.000000_L7_F0.json"), "w") as f:
        f.write("{}")
    check("... and only what a stop left, next to them", events.clean(ev) == [sheet["event"] + ".binz.part", "evt_20261218_140000.000000_L7_F0.json"] and tree(ev) == had, os.listdir(ev))
    os.rename(os.path.join(ev, sheet["event"] + ".csv"), os.path.join(ev, sheet["event"] + ".csv.part"))
    had = tree(ev)
    check("frames that have their name and a .csv that does not yet (a power cut): the .csv is not a leftover, it is the only copy",
          events.leftovers(ev) == [] and events.clean(ev) == [] and tree(ev) == had and sheet["event"] in events.names(ev))
    refused("... such an event does not verify", lambda: events.verify(ev, sheet["event"]), "No such file")
    real = os.listdir

    def broken(path):
        raise OSError(5, "Input/output error")
    os.listdir = broken
    try:
        refused("a folder that cannot be listed: no event is concluded from it", lambda: events.names(ev), "cannot be listed")
        refused("... and nothing is cleaned", lambda: events.clean(ev), "cannot be listed")
    finally:
        os.listdir = real
    check("... the folder is as it was, and a folder that is not there holds no event", tree(ev) == had and events.names(os.path.join(base, "nowhere")) == [] and events.clean(os.path.join(base, "nowhere")) == [])
    real = os.fsync

    def no_sync(fd):
        import stat
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(5, "Input/output error")
        return real(fd)
    os.fsync = no_sync
    ev4 = os.path.join(base, "ev4")
    os.makedirs(ev4)
    try:
        refused("a folder that cannot be synced: the event is not said written", lambda: events.write(ev4, 1, [(a, 0, 3)]), "cannot be synced")
    finally:
        os.fsync = real
    check("... and nothing of it is left", os.listdir(ev4) == [], os.listdir(ev4))
    count = [0]

    def second_fails(fd):
        import stat
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            count[0] += 1
            if count[0] == 2:
                raise OSError(5, "Input/output error")
        return real(fd)
    os.fsync = second_fails
    try:
        refused("... the same when it is the last sync that fails, the frames having their name", lambda: events.write(ev4, 1, [(a, 0, 3)]), "cannot be synced")
    finally:
        os.fsync = real
    check("... nothing is left: the frames were removed too", count[0] >= 2 and os.listdir(ev4) == [], os.listdir(ev4))
    count[0] = 0
    os.fsync = second_fails
    real_remove = os.remove

    def stuck(path):
        if path.endswith(".binz"):
            raise OSError(5, "Input/output error")
        return real_remove(path)
    os.remove = stuck
    try:
        refused("... and when the frames cannot be removed either", lambda: events.write(ev4, 1, [(a, 0, 3)]), "cannot be synced")
    finally:
        os.fsync, os.remove = real, real_remove
    check("... their .csv and their sheet stay with them: the event is whole", len(os.listdir(ev4)) == 3 and events.verify(ev4, events.names(ev4)[0])["frames"] == 3, os.listdir(ev4))
    for n in os.listdir(ev4):
        os.remove(os.path.join(ev4, n))
    synced, real_sync = [], os.sync

    def cannot(fd):
        import errno
        import stat
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "Invalid argument")
        return real(fd)
    os.fsync, os.sync = cannot, lambda: synced.append(1)
    try:
        made = events.write(ev4, 1, [(a, 0, 3)])["event"]
    finally:
        os.fsync, os.sync = real, real_sync
    check("a file system where a folder cannot be synced: everything is synced instead, and the event is written", len(synced) >= 2 and events.names(ev4) == [made], synced)
    os.fsync = no_sync
    try:
        refused("an event whose folder cannot be synced does not verify", lambda: events.verify(ev4, made), "cannot be synced")
    finally:
        os.fsync = real
    check("... and does once it can", events.verify(ev4, made)["frames"] == 3)


def test_stops(base):
    rec = os.path.join(base, "recording")
    a = seg(rec, "seg_20261218_132000.000000", 0, 10)
    b = seg(rec, "seg_20261218_132000.400000", 10, 10)
    src = [(a, 6, 4), (b, 0, 3)]
    steps = ["frames", "read again", "csv", "sheet", "names", "name .csv", "name .json", "name .binz", "folder"]
    seen = []
    for i, step in enumerate(steps):
        ev = os.path.join(base, "events%d" % i)
        os.makedirs(ev)
        with open(os.path.join(ev, "removed.jsonl"), "w") as f:
            f.write('{"segment": "seg_20261218_131000.000000.binz", "frames": 3}\n')
        with open(os.path.join(ev, "evt_notes.csv"), "w") as f:
            f.write("not of an event\n")
        mine = tree(ev)
        events._at = stop_at(step)
        try:
            events.write(ev, 1, src)
            check("stopped before '%s'" % step, False, "it went on")
        except Stop:
            seen.append(step)
        finally:
            events._at = lambda step: None
        left = sorted(set(os.listdir(ev)) - set(mine))
        if step == "folder":
            check("a stop before '%s': the event is whole" % step, len(events.names(ev)) == 1 and events.leftovers(ev) == []
                  and events.verify(ev, events.names(ev)[0], deep=True)["frames"] == 7, left)
            refused("... and writing it again is refused", lambda: events.write(ev, 1, src), "never written twice")
            continue
        check("a stop before '%s': no event, and what is left is known as left over (%d files)" % (step, len(left)),
              events.names(ev) == [] and sorted(os.path.basename(p) for p in events.leftovers(ev)) == left, (events.names(ev), left))
        if step == "name .binz":
            check("... the .csv and the sheet have their names, the frames not yet", [n.rsplit("_F6", 1)[1] for n in left] == [".binz.part", ".csv", ".json"], left)
        named = [n for n in left if not n.endswith(events.PART)]
        if named:
            refused("... a .csv or a sheet that has its name: the event is not written over it", lambda: events.write(ev, 1, src), "never written twice")
        if named or i % 2:
            check("... cleaned: only the files of others stay", sorted(events.clean(ev)) == left and tree(ev) == mine, os.listdir(ev))
        sheet = events.write(ev, 1, src)   # (temporary files of this event left by a stop are replaced, cleaned or not)
        check("... then the event is written, whole, nothing left over", events.names(ev) == [sheet["event"]] and events.leftovers(ev) == []
              and events.verify(ev, sheet["event"], deep=True) == sheet and len(os.listdir(ev)) == len(mine) + 3, os.listdir(ev))
    check("every step of the writing was stopped once", seen == steps, seen)

    ev = os.path.join(base, "events_torn")
    real = events._write_new

    def torn(path, pieces):   # the disk keeps something else than what was written: one byte of the frames
        n = real(path, pieces)
        if path.endswith(".binz" + events.PART):
            with open(path, "r+b") as f:
                f.seek(n // 2)
                x = f.read(1)
                f.seek(-1, 1)
                f.write(bytes([x[0] ^ 0x40]))
        return n
    events._write_new = torn
    try:
        refused("frames that do not read back from the disk as they were written", lambda: events.write(ev, 1, src), "not what was written")
    finally:
        events._write_new = real
    check("... nothing is left", os.listdir(ev) == [], os.listdir(ev))

    def shorter(path, pieces):
        n = real(path, pieces)
        if path.endswith(".binz" + events.PART):
            os.truncate(path, n - 3)
        return n
    events._write_new = shorter
    try:
        refused("frames cut short on the disk", lambda: events.write(ev, 1, src), "not what was written")
    finally:
        events._write_new = real

    def longer(path, pieces):
        n = real(path, pieces)
        if path.endswith(".binz" + events.PART):
            with open(path, "ab") as f:
                f.write(b"x")
        return n
    events._write_new = longer
    try:
        refused("frames followed by something else on the disk", lambda: events.write(ev, 1, src), "longer on the disk")
    finally:
        events._write_new = real
    check("... nothing is left", os.listdir(ev) == [], os.listdir(ev))


def test_verify(base):
    rec = os.path.join(base, "recording")
    a = seg(rec, "seg_20261218_132000.000000", 0, 10)

    def made(k):
        ev = os.path.join(base, "v%d" % k)
        return ev, events.write(ev, 1, [(a, 1, 6)])["event"]

    def flip(path, at):
        with open(path, "r+b") as f:
            f.seek(at)
            x = f.read(1)
            f.seek(-1, 1)
            f.write(bytes([x[0] ^ 2]))
    ev, name = made(0)
    flip(os.path.join(ev, name + ".binz"), 100)
    refused("one byte of the frames changed", lambda: events.verify(ev, name), "not the ones its sheet describes")
    ev, name = made(1)
    flip(os.path.join(ev, name + ".csv"), 80)
    refused("one byte of the .csv changed", lambda: events.verify(ev, name), ".csv is not the one")
    ev, name = made(2)
    os.remove(os.path.join(ev, name + ".csv"))
    refused("no .csv", lambda: events.verify(ev, name), "No such file")
    ev, name = made(3)
    os.remove(os.path.join(ev, name + ".json"))
    refused("no sheet", lambda: events.verify(ev, name), "no sheet")
    check("... it is still listed (its frames are there), and nothing of it is a leftover", events.names(ev) == [name] and events.leftovers(ev) == [])
    ev, name = made(4)
    p = os.path.join(ev, name + ".json")
    with open(p) as f:
        j = json.load(f)
    j["frames"] = 5
    with open(p, "w") as f:
        json.dump(j, f)
    refused("a sheet that names fewer frames", lambda: events.verify(ev, name), "rows for 5 frames")
    ev, name = made(5)
    other = name.replace("_F1", "_F2")
    for ext in (".binz", ".csv", ".json"):
        os.rename(os.path.join(ev, name + ext), os.path.join(ev, other + ext))
    refused("files given the name of another event", lambda: events.verify(ev, other), "not the sheet of")
    refused("a name that is not one of an event", lambda: events.verify(ev, "seg_20261218_132000.000000"), "not the name")
    ev, name = made(6)
    os.remove(os.path.join(ev, name + ".binz"))
    refused("no frames", lambda: events.verify(ev, name), "frames are not there")
    check("... its .csv and its sheet are left over", events.names(ev) == [] and len(events.leftovers(ev)) == 2)


class Closed(host.Host):
    def __init__(self, folder):
        self.folder, self.said = folder, []

    def read_only(self, path, tree=False):
        return "marked so by the test" if os.path.abspath(path).startswith(self.folder + os.sep) else None

    def announce(self, path):
        self.said.append(path)
        return True


def test_read_only(base):
    rec = os.path.join(base, "open", "recording")
    a = seg(rec, "seg_20261218_132000.000000", 0, 10)
    closed = os.path.join(base, "closed")
    os.makedirs(closed)
    ev = os.path.join(closed, "cam", "events")
    h = Closed(closed)
    old = host.HOST[0]
    host.set_host(h)
    try:
        refused("an event in a folder that is read only: refused", lambda: events.write(ev, 1, [(a, 0, 3)]), "is read only, nothing is written there")
        check("... nothing was made there, not even the folder, and the writing was announced first", os.listdir(closed) == [] and h.said, h.said)
        os.makedirs(ev)
        with open(os.path.join(ev, "evt_20261218_132000.000000_L1_F0.csv.part"), "w") as f:
            f.write("left by a stop\n")
        had = tree(closed)
        refused("... its leftovers are not removed either", lambda: events.clean(ev), "is read only")
        check("... the folder is as it was", tree(closed) == had)
        check("... and an event is written next to it, where it is allowed", events.write(os.path.join(base, "open", "events"), 1, [(a, 0, 3)])["frames"] == 3)
        late = os.path.join(base, "late", "events")
        h2 = Closed(os.path.join(base, "late"))
        h2.open = True
        h2.read_only = lambda path, tree=False: None if h2.open else "marked meanwhile"
        host.set_host(h2)

        for at, parts in (("sheet", 2), ("names", 3)):
            def mark(step, at=at):
                if step == at:
                    h2.open = False
            events._at = mark
            try:
                refused("the folder is marked read only while the event is written (before '%s'): no name is given" % at,
                        lambda: events.write(late, 1, [(a, 0, 3)]), "is read only")
            finally:
                events._at = lambda step: None
            left = sorted(os.listdir(late))
            check("... and nothing is removed there either: what was written stays, as leftovers",
                  len(left) == parts and all(n.endswith(events.PART) for n in left) and events.names(late) == [], left)
            h2.open = True
            sheet = events.write(late, 1, [(a, 0, 3)])
            check("... the mark taken away, the event is written", sheet["frames"] == 3 and events.leftovers(late) == [])
            for ext in (".binz", ".csv", ".json"):
                os.remove(os.path.join(late, sheet["event"] + ext))
        h2.said = []
        for k in range(3):
            events.write(late, 1, [(a, k, 1)])
        check("only the folder is announced, whatever the number of events (a host keeps each path announced)", set(h2.said) == {late}, set(h2.said))
    finally:
        host.set_host(old)
    p = layout.Paths(os.path.join(base, "open"))
    check("layout.Paths says where the events of a camera are (next to the register of the segments removed)",
          p.events == os.path.dirname(p.removed) and os.path.basename(p.events) == "events", p.events)


def zstd_there():
    try:
        segz.compress(segz.CODEC_ZSTD, b"\0" * 16, 3)
        return True
    except segz.SegzError:
        return False


def main():
    base = tempfile.mkdtemp(prefix="ml-events-")
    try:
        test_packed(os.path.join(base, "none"), "none")
        if zstd_there():
            test_packed(os.path.join(base, "zstd"), "zstd")
        else:
            print("  (no zstd library here: the compressed segments of this test are stored as they are)")
        test_raw(os.path.join(base, "raw"))
        test_refused(os.path.join(base, "refused"))
        test_stops(os.path.join(base, "stops"))
        test_verify(os.path.join(base, "verify"))
        test_read_only(os.path.join(base, "ro"))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
