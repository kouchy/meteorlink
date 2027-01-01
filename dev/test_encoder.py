#!/usr/bin/env python3
"""The encoder of a night (meteorlink/recording/encoder.py): the raw file of an event, or of a segment of a full
recording, goes only once a checked video took its place.

    python3 dev/test_encoder.py

Small events (64 x 48, Mono12p) written by events.write in a temporary folder, encoded by convert() and by the program
tools/encoder.py. What is asked: whatever stops it, at every step and with SIGKILL at any moment, each event reads back
as one of its sheets says and gives the right frames; started again, it finishes, with nothing left over and no event
twice; only the events of a launch that asked are touched; a video that is not right never takes the place of its raw
file; nothing is written nor removed where the folder is read only. The same of the segments of a night recorded in
full: only those that are closed, of a launch proven to have written them; the frames keep their numbers, their times and
their labels; an encoder that is too slow loses nothing and says how late it is. Skipped without ffmpeg (with libx264).
"""

import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.recording import encode, encoded, encoder, events, host, keep, keeper, launches, replay, review, segz, vidseg  # noqa: E402
import test_vidseg as tv  # noqa: E402

FAILS = []
N = [0]
W, H, FMT, FB, T0 = tv.W, tv.H, tv.FMT, tv.FB, tv.T0
CODEC = {"quality": "lossless", "speed": "ultrafast"}


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:600]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


class Stop(BaseException):
    """The program stops here (nothing that catches an error catches it)."""


class Marked(host.Host):
    """A folder of nights that can be marked read only."""

    def __init__(self, root):
        self.root, self.closed = root, False

    def night_roots(self):
        return [(self.root, "night")]

    def read_only(self, path, tree=False):
        return "marked by the test" if self.closed else None


def record(cam, n, codec=CODEC, mode=launches.METEORS, closed=True, t=T0 - 61, **more):
    rec = {"version": 1, "n": n, "launch": "L%d" % n, "mode": mode, "boot_id": "boot-1", "t": keeper.iso(t) if n == 1 else keeper.iso(t + 1000 * n),
           "mono": 0.0, "log_size": 0, "index_size": 0, "fmdt": [], "features": []}
    if codec is not None:
        rec["codec"] = codec
    if closed:
        rec["closed"] = {"t": keeper.iso(t + 500), "why": "test"}
    launches.write(cam.p.acquisition, dict(rec, **more))
    return rec


def night(base, name, count=1, packed=False, frames=12, launch=1):
    """The folder of a camera with `count` events of launch 1: (cam, their names, {name: Frame_Index of the first})."""
    cam = tv.Cam(os.path.join(base, name))
    path = cam.seg(T0, count * (frames + 3), 0, packed=packed)
    out = {}
    for i in range(count):
        s = events.write(cam.p.events, launch, [(path, i * (frames + 3), frames)], about={"why": ["meteor"]}, frame_bytes=FB)
        out[s["event"]] = s["first"]
    return cam, sorted(out), out


def files(cam, name=None):
    return sorted(f for f in os.listdir(cam.p.events) if f.startswith("evt_") and (name is None or f.startswith(name)))


def content(cam, name):
    """The 8 high bits of the frames an event gives, however it holds them; EventError when it does not read back."""
    sheet = events.verify(cam.p.events, name, deep=True)
    path = events.images_path(cam.p.events, name)
    if path.endswith(".mkv"):
        vidseg.forget()
        return list(vidseg.frames(path, W, H))
    src = encode.Source(path, (W, H, FMT))
    assert src.frames == sheet["frames"]
    return list(src.pixels())


def right(cam, firsts, frames=12):
    try:
        return all(content(cam, n) == [tv.high8(f + k) for k in range(frames)] for n, f in firsts.items())
    except (events.EventError, encode.EncodeError, vidseg.VideoError) as e:
        print("        " + str(e))
        return False


DONE = [".csv", ".json", ".mkv", ".mkv.json"]
RAW = {True: ".binz", False: ".bin"}
convert = lambda cam, name, **k: encoder.convert(cam.p.events, name, k.pop("quality", "lossless"), "ultrafast", geometry=(W, H, FMT), **k)


def test_asked():
    ok = {"mode": "meteors", "codec": CODEC}
    check("a launch asks for a video by its mode and its codec, both", encoder.asked(ok) == encoder.asked(dict(ok, mode="full")) == ("lossless", "ultrafast"))
    bad = [{"mode": "meteors"}, {"mode": "full"}, {"mode": "witness", "codec": CODEC}, dict(ok, unreadable="x"), {}, None,
           dict(ok, codec={"quality": "lossless"}), dict(ok, codec={"quality": "best", "speed": "fast"}), dict(ok, codec={"quality": "high", "speed": "slow"}),
           dict(ok, codec=["lossless", "fast"]), dict(ok, codec={"quality": ["high"], "speed": "fast"}), dict(ok, codec="high")]
    check("... anything else asks for nothing", [encoder.asked(r) for r in bad] == [None] * len(bad), [encoder.asked(r) for r in bad])


def test_convert(base):
    for packed in (False, True):
        cam, (name,), first = night(base, "one%d" % packed, packed=packed)
        record(cam, 1)
        ev = cam.p.events
        before = {e: open(os.path.join(ev, name + e), "rb").read() for e in (".csv", ".json")}
        size = os.path.getsize(os.path.join(ev, name + RAW[packed]))
        got = convert(cam, name, quality="high" if packed else "lossless")
        check("an event (%s) encoded: its raw file is gone, its .csv and its sheet are as they were, byte for byte" % RAW[packed],
              files(cam) == [name + e for e in DONE] and all(open(os.path.join(ev, name + e), "rb").read() == b for e, b in before.items()), files(cam))
        said = events.read_video(ev, name)
        check("... the sheet of its video says which raw file it replaced and how it was checked", said["raw"] == json.loads(before[".json"])["images"]
              and said["video"]["check"]["level"] == "compare" and got["raw_bytes"] == size and got["bytes"] == said["video"]["bytes"], (said, got))
        if packed:
            worst = max(max(abs(a - b) for a, b in zip(x, tv.high8(first[name] + k))) for k, x in enumerate(content(cam, name)))
            check("... high quality: its frames are close to the ones of before", worst <= 16, worst)
        else:
            check("... lossless: its frames are the 8 high bits of before", right(cam, first))
        check("... it is one event, nothing is left over, it cannot be written again", events.names(ev) == [name] and events.leftovers(ev) == []
              and convert(cam, name) is None)
        try:
            events.write(ev, 1, [(cam.segs[0][0], 0, 12)], frame_bytes=FB)
            check("... (written again)", False)
        except events.EventError as e:
            check("... an event encoded is there for who writes events", "never written twice" in str(e), e)
        k = keeper.Keeper(cam.folder, 1)
        have = k._known_events()
        check("... a keeper that starts again knows its frames: it reads back", have == [[first[name], first[name] + 11]] and not k.wrong, (have, k.wrong))
    # the segment goes: the frames of the night are read in the video of the event
    for packed in (False, True):
        viewer(base, packed)
    # verify() while the raw file goes
    cam, (name,), first = night(base, "race")
    real, gone = events.images_path, []

    def late(folder, nm):
        p = real(folder, nm)
        if not gone:
            gone.append(None)
            gone[0] = convert(cam, name)
        return p
    with mock.patch.object(events, "images_path", late):
        sheet = events.verify(cam.p.events, name)
    check("an event verified while its raw file goes: its video answers for it", sheet["event"] == name and files(cam) == [name + e for e in DONE], files(cam))


def viewer(base, packed):
    cam, (name,), first = night(base, "read%d" % packed, packed=packed)
    record(cam, 1)
    cam.put(cam.log, "[2026-12-18T13:20:00Z] (II) night runner: " + launches.start_line(1, "L1", "meteors") + "driver\n"
                             + "[2026-12-18T13:20:00Z] (II) segment %s first=0\n" % os.path.basename(cam.segs[0][0]))
    cam.put(cam.p.removed, json.dumps({"segment": os.path.basename(cam.segs[0][0]), "frames": 15, "launch": 1, "first": 0, "last": 14}) + "\n")
    os.remove(cam.segs[0][0])
    n = replay.Night(cam.folder)
    n.refresh(max_age=0)
    a = n.frame(5)
    real, gone = events.images_path, []

    def late(folder, nm):   # (the raw file goes between the look and the read)
        p = real(folder, nm)
        if not gone:
            gone.append(None)
            gone[0] = convert(cam, name)
        return p
    with mock.patch.object(replay.events, "images_path", late):
        b = n.frame(5)
    check("a night being read while its event (%s) is encoded: the same frame, from the raw file then from the video, no error between" % RAW[packed],
          a[1]["fmt"] == FMT and a[0] == tv.pack(tv.values(5)) and b[1].get("encoded") == "H.264" and b[0] == tv.high8(5) and gone[0], (a[1], b[1]))


def test_stops(base):
    """convert() stopped before each of its steps, and before each step of the encoding."""
    seen = []
    cam, (name,), first = night(base, "steps")
    with mock.patch.object(encoder, "_at", lambda s: seen.append((encoder, s))), mock.patch.object(encode, "_at", lambda s: seen.append((encode, s))):
        convert(cam, name)
    check("the steps of an encoding: the raw file goes last", [s for m, s in seen if m is encoder] ==
          ["verify", "encode", "read back", "sheet", "verify the video", "raw", "gone"], seen)
    for i, (mod, step) in enumerate(seen):
        for hard in (False, True):   # (hard: what cleans after an interruption does not run either, as when the program is killed)
            cam, (name,), first = night(base, "stop%d%d" % (i, hard))
            held = []

            def at(s, mod=mod, step=step):
                if s == step:
                    held.append(1)
                    raise Stop()
            with mock.patch.object(mod, "_at", at):
                try:
                    if hard:
                        with mock.patch.object(encode, "_drop", lambda *a: None):
                            convert(cam, name)
                    else:
                        convert(cam, name)
                except Stop:
                    pass
            there = files(cam)
            whole = right(cam, first)
            raw = name + ".bin" in there
            again = convert(cam, name)
            check("stopped before %s/%s%s: the event is whole (%s); again: encoded, nothing left over" % (mod.__name__.split(".")[-1], step, ", killed" if hard else "",
                  "raw" if raw else "video"), held and whole and raw == (step != "gone") and (again is not None) == raw and files(cam) == [name + e for e in DONE]
                  and right(cam, first), (there, files(cam), again))
    # the sheet of the video cut at each of its own steps
    for i, step in enumerate(("part", "name")):
        cam, (name,), first = night(base, "sheet%d" % i)
        real_new, real_name = events._write_new, events._name

        def new(path, pieces):
            if step == "part":
                with open(path, "wb") as f:
                    f.write(b'{"version": 1, "ev')
                raise Stop()
            return real_new(path, pieces)

        def give(src, dst):
            if step == "name":
                raise Stop()
            return real_name(src, dst)
        with mock.patch.object(events, "_write_new", new), mock.patch.object(events, "_name", give):
            try:
                convert(cam, name)
            except Stop:
                pass
        whole = right(cam, first) and name + ".bin" in files(cam)
        convert(cam, name)
        check("the sheet of the video stopped at its %s: the raw file is the event; again: encoded, nothing left over" % step,
              whole and files(cam) == [name + e for e in DONE] and right(cam, first), files(cam))


def test_wrong(base):
    """What is not as it must be never costs a raw file."""
    def fails(what, cam, name, first, word="", **k):
        try:
            convert(cam, name, **k)
            err = None
        except (events.EventError, encode.EncodeError) as e:
            err = str(e)
        check(what, err is not None and word in err and name + ".bin" in files(cam) and right(cam, first), (err, files(cam)))

    cam, (name,), first = night(base, "bad1")
    raw = os.path.join(cam.p.events, name + ".bin")
    with open(raw, "rb") as f:
        good = f.read()
    with open(raw, "wb") as f:
        f.write(good[:100] + bytes([good[100] ^ 1]) + good[101:])
    try:
        convert(cam, name)
        err = None
    except events.EventError as e:
        err = str(e)
    check("a raw file that is not what its sheet says: not encoded, left as it is", err and files(cam) == [name + e for e in (".bin", ".csv", ".json")], (err, files(cam)))
    with open(raw, "wb") as f:
        f.write(good)

    def spoil(step, what):
        def at(s):
            if s == step:
                what()
        return mock.patch.object(encoder, "_at", at)
    video = os.path.join(cam.p.events, name + ".mkv")

    def flip():
        with open(video, "r+b") as f:
            f.seek(os.path.getsize(video) // 2)
            b = f.read(1)
            f.seek(-1, 1)
            f.write(bytes([b[0] ^ 0xFF]))
    for step in ("read back", "sheet", "verify the video"):
        with spoil(step, flip):
            fails("the video damaged on the disk before \"%s\": the raw file stays" % step, cam, name, first)
    opened, n = open, [0]

    class Bad:   # (a read of the disk that gives another byte: nothing in a .bin says so)
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

        def read(self, size):
            b, n[0] = self.f.read(size), n[0] + 1
            return bytes([b[0] ^ 0x80]) + b[1:] if n[0] == 5 else b
    with mock.patch.object(encode, "open", lambda p, *a, **k: Bad(opened(p, *a, **k)) if p == raw else opened(p, *a, **k), create=True):
        fails("the disk gives another byte while the raw file is encoded: the raw file stays", cam, name, first, "not what its sheet describes")
    check("... and the next try makes a new one", convert(cam, name) and files(cam) == [name + e for e in DONE] and right(cam, first), files(cam))

    cam, (name,), first = night(base, "bad2")
    raw = os.path.join(cam.p.events, name + ".bin")
    with spoil("raw", lambda: os.utime(raw, (1, 1))):
        fails("a raw file touched while it was encoded stays", cam, name, first, "changed")
    with spoil("raw", lambda: None):
        try:
            convert(cam, name, stop=lambda: name + ".mkv.json" in files(cam))
            out = "no stop"
        except encode.Stopped:
            out = files(cam)
    check("asked to stop just before the raw file goes: it stays, with its whole video", out == sorted([name + ".bin"] + [name + e for e in DONE]) and right(cam, first), out)
    with mock.patch.object(encode, "encode_file", side_effect=AssertionError("encoded again")):
        got = convert(cam, name)
    check("... the next turn does not encode it again", got and got["again"] and files(cam) == [name + e for e in DONE] and right(cam, first), got)
    # a video of an event that has no raw file: never touched
    with open(os.path.join(cam.p.events, name + ".mkv.json"), "w") as f:
        f.write("{}")
    was = files(cam)
    check("an event with a video only, whose sheet is wrong: nothing is touched, and it does not verify", convert(cam, name) is None and files(cam) == was
          and not right(cam, first))
    # the raw file gone from the sheet of another
    cam, names, first = night(base, "bad3", count=2)
    convert(cam, names[0]), convert(cam, names[1])
    for e in (".mkv", ".mkv.json"):
        shutil.copy(os.path.join(cam.p.events, names[1] + e), os.path.join(cam.p.events, names[0] + e))
    check("the video of another event in its place does not verify", not right(cam, {names[0]: first[names[0]]}) and right(cam, {names[1]: first[names[1]]}))

    # read only
    was_host = host.HOST[0]
    h = Marked(base)
    host.set_host(h)
    try:
        for step in ("verify", "encode", "read back", "sheet", "verify the video", "raw"):
            h.closed = False
            cam, (name,), first = night(base, "ro" + step.replace(" ", ""))
            sizes = []

            def close():
                h.closed = True
                sizes.append(files(cam))
            with spoil(step, close):
                try:
                    convert(cam, name)
                    err = None
                except (events.EventError, encode.EncodeError) as e:
                    err = str(e)
            h.closed = False
            check("the folder marked read only before \"%s\": nothing is written nor removed there any more, the raw file stays" % step,
                  err and "read only" in err and files(cam) == sizes[0] and name + ".bin" in files(cam) and right(cam, first), (err, sizes, files(cam)))
    finally:
        host.set_host(was_host)


def test_folder(base):
    """Which events are taken, what a failure does, the room on the disk."""
    cam, names, first = night(base, "who", count=2)
    path = cam.segs[0][0]
    for n in (2, 3, 4, 5):
        s = events.write(cam.p.events, n, [(path, 0, 12)], frame_bytes=FB)
        first[s["event"]] = 0
    record(cam, 1)
    record(cam, 2, codec=None)
    record(cam, 3, mode=launches.FULL)
    record(cam, 4)
    with open(launches.record_path(cam.p.acquisition, 4), "w") as f:
        f.write("{cut")   # (and no record at all for launch 5)
    e = encoder.Encoder(cam.folder)
    todo, later = e.todo()
    check("the events of the launch that asked, and no other: not one that asked nothing, a full recording, a record that cannot be read, none",
          [t[0] for t in todo] == names and later == 0, [t[0] for t in todo])
    check("the size and the rate of the frames are those its driver said", e._form(todo[0][1], todo[0][2]) == ((W, H, FMT), 25.0, 25.0), e._form(todo[0][1], todo[0][2]))
    with mock.patch.object(encoder.shutil, "disk_usage", lambda p: mock.Mock(free=1000)):
        try:
            e.one(*todo[0], 2)
            out = "encoded"
        except encoder.NotNow as err:
            out = str(err)
    check("no room on the disk: it waits, and it is no failure of the event", "no room" in out and not e.failed, out)
    small, two, two_first = night(base, "room", count=2)
    record(small, 1)
    size = os.path.getsize(os.path.join(small.p.events, two[0] + ".bin"))
    real_one = encoder.Encoder.one

    def one(self, name, *a):   # (the first event is too large for the room there is, the second is not)
        with mock.patch.object(encoder.shutil, "disk_usage", lambda p: mock.Mock(free=1000 if name == two[0] else size + 2 * encoder.ROOM_LEFT)):
            return real_one(self, name, *a)
    with mock.patch.object(encoder.Encoder, "one", one):
        rc = encoder.main([small.folder, "--once", "--boot", "boot-1"])
    check("... but a smaller one that has the room goes, and makes some", rc == 1 and two[0] + ".bin" in files(small) and two[1] + ".bin" not in files(small)
          and right(small, two_first), (rc, files(small)))
    with mock.patch.object(encode, "encode_file", side_effect=encode.EncodeError("no")), mock.patch.object(encoder, "RETRY_S", 0.0):
        tries = [e.one(*todo[0], 2) for _ in range(encoder.TRIES)]
        left = [t[0] for t in e.todo()[0]]
    check("an event that cannot be encoded is tried %d times, then left as it is; the others go on" % encoder.TRIES,
          tries == [False] * encoder.TRIES and left == names[1:] and right(cam, first), (tries, left))
    with open(os.path.join(cam.p.events, encoder.JOURNAL)) as f:
        lines = [json.loads(x) for x in f]
    check("... which the journal says", [x["tries"] for x in lines if x.get("failed")] == [1, 2, 3], lines)
    with mock.patch.object(encoder, "convert", side_effect=lambda *a, **k: None):
        check("an event of which nothing was done while its raw file is there is a failure, not work done", e.one(*todo[1], 1) is False and names[1] in e.failed, e.failed)
    e.failed.pop(names[1], None)
    e.publish(1, force=True)
    with open(os.path.join(cam.p.events, encoder.STATE)) as f:
        st = json.load(f)
    check("... and the state file", st["failed"] == 1 and st["waiting"] == 1 and st["done"] == 0, st)


def program(cam, *args, env=None, **k):
    return subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "tools", "encoder.py"), cam.folder, "--boot", "boot-1", "--every", "0.2", *args],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=dict(ENV, **(env or {})), **k)


ENV = {}


def journal(cam):
    try:
        with open(os.path.join(cam.p.events, encoder.JOURNAL)) as f:
            return [json.loads(x) for x in f if x.endswith("\n")]
    except OSError:
        return []


def wait(cond, seconds=40):
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        time.sleep(0.01)
    return cond()


def test_program(base):
    cam, names, first = night(base, "prog", count=3)
    record(cam, 1, closed=False, driver={"pid": 1, "sid": 1})
    p = program(cam, "--launch", "1", "--quiet", "0.3")
    ok = wait(lambda: sum(f.endswith(".mkv.json") for f in files(cam)) == 3 and not any(f.endswith(".bin") for f in files(cam)))
    p2 = program(cam, "--once")
    said2 = p2.communicate(timeout=60)[0]
    check("the program encodes the events of the launch while it records; a second one in the same folder refuses (4)", ok and p2.returncode == 4, (files(cam), said2))
    late = events.write(cam.p.events, 1, [(cam.segs[0][0], 1, 12)], frame_bytes=FB)["event"]   # (an event the keeper writes meanwhile)
    first[late] = 1
    ok = wait(lambda: late + ".bin" not in files(cam))
    alive = p.poll() is None
    lock = os.open(os.path.join(cam.p.events, keeper.LOCK), os.O_RDWR | os.O_CREAT)
    fcntl.flock(lock, fcntl.LOCK_EX)
    record(cam, 1)   # (the launch is over; its keeper still at work)
    time.sleep(1.2)
    waits = p.poll() is None
    os.close(lock)
    said = p.communicate(timeout=60)[0]
    check("... it takes the events that come, waits for the keeper once the launch is over, then ends by itself (0)",
          ok and alive and waits and p.returncode == 0, (p.returncode, said))
    j = journal(cam)
    check("... each event once in its journal, the events whole, nothing left over", sorted(x["event"] for x in j if x.get("encoded")) == sorted(first)
          and j[-1].get("encoder") == "ended" and j[-1]["done"] == 4 and right(cam, first) and files(cam) == sorted(n + e for n in first for e in DONE), j)

    cam, names, first = night(base, "newer", count=1)
    record(cam, 1)
    live = {"pid": os.getpid(), "sid": os.getsid(0)}
    record(cam, 2, codec=None, closed=False, driver=live)
    lock = os.open(os.path.join(cam.p.events, keeper.LOCK), os.O_RDWR | os.O_CREAT)
    fcntl.flock(lock, fcntl.LOCK_EX)
    p = program(cam, "--launch", "1", "--quiet", "0.3")
    wait(lambda: files(cam) == [names[0] + e for e in DONE])
    time.sleep(1)
    waits = p.poll() is None
    os.close(lock)
    p.communicate(timeout=60)
    check("a later launch that asked for no video records in the folder: the encoder of the one before stays as long as a keeper may write", waits and p.returncode == 0,
          (waits, p.returncode))
    record(cam, 2, closed=False, driver=live)
    p = program(cam, "--launch", "1", "--quiet", "30")
    said = p.communicate(timeout=60)[0]
    # (without /proc nothing says whether a driver lives: taken for alive)
    check("a later launch that asked too: the encoder of the one before ends once its events are done (2)", p.returncode == 2 and right(cam, first)
          and files(cam) == [names[0] + e for e in DONE], (p.returncode, said))

    cam, names, first = night(base, "torn", count=1)
    with open(launches.record_path(cam.p.acquisition, 1), "w") as f:
        f.write("{cut")
    p = program(cam, "--launch", "1", "--quiet", "0.3")
    said = p.communicate(timeout=60)[0]
    check("the record of its launch cannot be read: its events are left as they are, and the program ends", p.returncode == 0
          and files(cam) == [names[0] + e for e in (".bin", ".csv", ".json")], (p.returncode, said))

    cam, names, first = night(base, "odd", count=2)
    record(cam, 1)
    raw = os.path.join(cam.p.events, names[0] + ".bin")
    os.rename(raw, raw + ".kept")
    os.symlink(os.path.join(base, "nowhere"), raw)   # (listed, and it cannot be read: as a file a power cut damaged)
    p = program(cam, "--launch", "1", "--quiet", "0.3", "--every", "0.2")
    wait(lambda: names[1] + ".bin" not in files(cam))
    time.sleep(1)
    p.terminate()
    said = p.communicate(timeout=60)[0]
    j = [x for x in journal(cam) if x.get("event") == names[0]]
    check("a raw file that is listed and cannot be read: a failure of that event, never a turn without a pause; the other is encoded",
          len(j) == 1 and "not a file that can be read" in j[0]["failed"] and right(cam, {names[1]: first[names[1]]}) and names[1] + ".mkv" in files(cam), (p.returncode, j, said[-300:]))

    cam, names, first = night(base, "unsaid", count=1)
    record(cam, 1, codec=None, closed=False, boot_id=None, driver={"pid": 1, "sid": 1})
    p = program(cam, "--launch", "1", "--idle", "0.5")
    said = p.communicate(timeout=60)[0]
    check("nothing can say whether the launch is over: it does not stay for ever", p.returncode == 1 and journal(cam)[-1]["why"] == "nothing says that the launch is over", (p.returncode, said))

    cam, names, first = night(base, "noff", count=1)
    record(cam, 1)
    empty = os.path.join(base, "empty-path")
    os.makedirs(empty)
    p = program(cam, "--launch", "1", "--quiet", "0.3", env={"PATH": empty})
    said = p.communicate(timeout=60)[0]
    check("without ffmpeg: said, nothing is touched, and the program ends with its launch (1)", p.returncode == 1 and "ffmpeg is not installed" in said
          and files(cam) == [names[0] + e for e in (".bin", ".csv", ".json")] and right(cam, first), (p.returncode, said))

    cam, names, first = night(base, "orphan", count=1)
    record(cam, 1, codec=None, closed=False)
    p = program(cam, "--with-parent", "1")
    said = p.communicate(timeout=60)[0]
    check("the program that started it is gone: it ends", p.returncode == 1, (p.returncode, said))


def test_killed(base):
    """SIGKILL, and SIGTERM, at moments spread over the work on six events."""
    cam, names, first = night(base, "kill", count=6, frames=30)
    record(cam, 1)
    t0 = time.monotonic()
    seen, bad, left = set(), [], []
    delay, i = 0.15, 0
    while any(f.endswith(".bin") for f in files(cam)) and i < 60:
        p = program(cam, "--once")
        time.sleep(delay)
        p.send_signal(signal.SIGKILL if i % 3 else signal.SIGTERM)
        p.communicate(timeout=60)
        now = files(cam)
        seen.add(tuple(sorted({f.split("_F")[1].split(".", 1)[1] for f in now})))
        if events.names(cam.p.events) != names or not right(cam, first, 30):
            bad.append((i, delay, now))
        delay, i = 0.15 + (delay + 0.037 - 0.15) % 0.7, i + 1
    p = program(cam, "--once")
    p.communicate(timeout=60)
    left = files(cam)
    check("killed %d times at any moment (%d different states left): every event is whole each time, and all are encoded in the end, nothing left over (%.0f s)"
          % (i, len(seen), time.monotonic() - t0), not bad and len(seen) >= 2 and left == sorted(n + e for n in names for e in DONE) and p.returncode == 0, (bad[:2], left, seen))


def test_keeper(base):
    """The keeper asks the events of a segment to read back before its images go: encoded ones do."""
    cam, names, first = night(base, "keeper", count=2)
    record(cam, 1)
    k = keeper.Keeper(cam.folder, 1)
    k._known_events()
    errors, done = [], threading.Event()

    def look():
        while not done.is_set():
            for n in names:
                try:
                    events.verify(cam.p.events, n)
                except events.EventError as e:
                    errors.append(str(e))
    t = threading.Thread(target=look, daemon=True)
    t.start()
    for n in names:
        convert(cam, n)
    done.set()
    t.join(30)
    have = k._known_events()
    check("events verified without a pause while they are encoded: they always read back", not errors, errors[:3])
    check("... and hold the same frames for the keeper", keep.merge(have) == keep.merge([[f, f + 11] for f in first.values()]) and not k.wrong, (have, k.wrong))


def test_removal(base):
    """The keeper that removes, with an encoder that takes each event as soon as it is written: the segments go as
    without it, and every frame to keep is still there."""
    import test_keeper as tk
    W1 = tk.Launch(os.path.join(base, "rm-w"), mode="meteors")
    tk.play(W1, tk.keeper_of(W1, remove=True))
    L = tk.Launch(os.path.join(base, "rm"), mode="meteors")
    k, seen = tk.keeper_of(L, remove=True), []

    class Both:
        have = property(lambda self: k.have)

        def step(self):
            got = k.step()
            for n in events.names(L.p.events):
                if encoder.convert(L.p.events, n, "lossless", "ultrafast", geometry=(8, 4, "Mono12p")):
                    seen.append((n, len(tk.gone(L))))
            return got
    t = tk.play(L, Both())[-1][1]
    k2 = tk.keeper_of(L, remove=True, drain=True)
    t2 = k2.step()
    W2 = tk.keeper_of(W1, remove=True, drain=True)
    W2.step()
    names = events.names(L.p.events)
    check("segments removed while the events are encoded: the same ones as without the encoder, no event wrong, written twice or missing",
          t["ok"] and t["removed"] > 0 and t2["ok"] and tk.gone(L) == tk.gone(W1) and L.kept() == tk.KEPT == W1.kept() and names == events.names(W1.p.events)
          and not k.wrong and not k2.wrong and not t2["missing"] and not t2["refused"], (t, t2, tk.gone(L), tk.gone(W1), k.said, k2.said))
    n = replay.Night(L.folder)
    n.look(0)
    bad = [g for a, b in keep.both(tk.KEPT, [[0, tk.SEG - 1]]) for g in range(a, b + 1) if n.frame(g)[0] != encode.high8(tk.frame_of(g), 8, 4, "Mono12p")]
    check("... and every kept frame of a segment that went is read in the video of its event", seen and not bad and n.frame(0)[1].get("encoded") == "H.264"
          and all(events.images_path(L.p.events, x).endswith(".mkv") for x in names), (bad[:5], seen))


# --------------------------------------------------------------------------------------------------------------------
# The segments of a night recorded in full
# --------------------------------------------------------------------------------------------------------------------

ZIP = "zstd" if segz.codec_available(segz.CODEC_ZSTD)[0] else True   # (as a driver writes them, where Python has zstd)


def full(base, name, lens=(30, 30, 30), packed=True, closed=True, codec=CODEC, mode=launches.FULL, **more):
    """The folder of a camera with a launch recorded in full, its segments announced: 30 frames each, one after the other."""
    cam = tv.Cam(os.path.join(base, name))
    t, fi = T0, 0
    for i, n in enumerate(lens):
        cam.seg(t, n, fi, packed=(ZIP if i % 2 == 0 else False) if packed is None else packed and ZIP)
        t, fi = t + 2, fi + n
    cam.put(cam.log, "[2026-12-18T13:20:00Z] (II) night runner: " + launches.start_line(1, "L1", mode) + "driver acquire\n")
    for path, first, _ in cam.segs:
        cam.put(cam.log, "[2026-12-18T13:20:00Z] (II) segment %s first=%d\n" % (os.path.basename(path), first), "a")
    record(cam, 1, codec=codec, mode=mode, closed=closed, **more)
    return cam


def rec_files(cam):
    return sorted(f for f in os.listdir(cam.p.recording) if f.startswith("seg_"))


def stems(cam):
    return [os.path.splitext(os.path.basename(p))[0] for p, _, _ in cam.segs]


def done_files(cam, n=None):
    return sorted(s + e for s in stems(cam)[:n] for e in (".csv", ".mkv"))


def night_right(cam, exact=True):
    """Every frame of the night, as the Viewer reads it, is the one the camera gave (its 8 high bits)."""
    vidseg.forget()
    n = replay.Night(cam.folder)
    n.refresh(max_age=0)
    total = sum(x[2] for x in cam.segs)
    if n.idx.total != total:
        return False
    for g in range(total):
        data, meta = n.frame(g)
        px = data if meta.get("encoded") else encode.high8(data, W, H, FMT)
        want = tv.high8(g)
        if px != want and (exact or max(abs(a - b) for a, b in zip(px, want)) > encode.MAX_DIFF):
            return False
    return True


def segment(cam, i=0, **k):
    return encoder.convert_segment(cam.p.recording, stems(cam)[i], k.pop("quality", "lossless"), "ultrafast", 1, geometry=(W, H, FMT), **k)


def test_segment(base):
    for packed in (False, True):
        cam = full(base, "seg%d" % packed, packed=packed)
        raw = cam.segs[0][0]
        csv = open(os.path.splitext(raw)[0] + ".csv", "rb").read()
        size = os.path.getsize(raw)
        n = cam.night()
        was = tv.state(n)
        got = segment(cam, quality="high" if packed else "lossless")
        line = encoded.read(cam.p.recording)[stems(cam)[0]]
        check("a segment (%s) encoded: its raw file is gone, its .csv is as it was byte for byte, the others are not touched" % os.path.splitext(raw)[1],
              rec_files(cam) == sorted(done_files(cam, 1) + [os.path.basename(p) for p, _, _ in cam.segs[1:]] + [x + ".csv" for x in stems(cam)[1:]])
              and open(os.path.splitext(raw)[0] + ".csv", "rb").read() == csv, rec_files(cam))
        check("... the register says which file it replaced and how its video was compared", line["segment"] == os.path.basename(raw) and line["launch"] == 1
              and line["video"]["check"]["level"] == "compare" and line["video"]["source"]["bytes"] == size == got["raw_bytes"] and got["frames"] == 30, (line, got))
        n.refresh(max_age=0)
        check("... every frame of the night keeps its number, its segment, its rank and its time, and shows the same image", tv.state(n) == was and night_right(cam, not packed))
        check("... there is nothing left to do of it", segment(cam) is None)
    # the raw file goes while the Viewer reads it
    for packed in (False, True):
        cam = full(base, "live%d" % packed, packed=packed)
        n = replay.Night(cam.folder)
        n.refresh(max_age=0)
        a = n.frame(5)
        segment(cam)
        n.t = time.time()   # (the night was looked at just now: it still names the raw file)
        b = n.frame(5)
        check("a night being read while its segment (%s) is encoded: the same frame, no error between" % (".binz" if packed else ".bin"),
              a[1]["fmt"] == FMT and b[1].get("encoded") == "H.264" and b[0] == tv.high8(5) and (a[1]["g"], a[1]["utc"]) == (b[1]["g"], b[1]["utc"]), (a[1], b[1]))


def test_segment_stops(base):
    seen = []
    cam = full(base, "s-steps", lens=(12,))
    with mock.patch.object(encoder, "_at", lambda s: seen.append((encoder, s))), mock.patch.object(encode, "_at", lambda s: seen.append((encode, s))):
        segment(cam)
    check("the steps of a segment: its raw file goes last", [s for m, s in seen if m is encoder] == ["encode", "read back", "register", "verify the video", "raw", "gone"], seen)
    for i, (mod, step) in enumerate(seen):
        for hard in (False, True):
            cam = full(base, "s-stop%d%d" % (i, hard), lens=(12,), packed=bool(i % 2))
            held = []

            def at(s, mod=mod, step=step):
                if s == step:
                    held.append(1)
                    raise Stop()
            with mock.patch.object(mod, "_at", at):
                try:
                    if hard:
                        with mock.patch.object(encode, "_drop", lambda *a: None):
                            segment(cam)
                    else:
                        segment(cam)
                except Stop:
                    pass
            there, whole = rec_files(cam), night_right(cam)
            raw = os.path.exists(cam.segs[0][0])
            again = segment(cam)
            check("a segment stopped before %s/%s%s: the night is whole (%s); again: encoded, nothing left over" % (mod.__name__.split(".")[-1], step, ", killed" if hard else "",
                  "raw" if raw else "video"), held and whole and raw == (step != "gone") and (again is not None) == raw and rec_files(cam) == done_files(cam)
                  and night_right(cam), (there, rec_files(cam), again))
    # the line of the register cut by a power cut: it says nothing, and the next one is a line of its own
    cam = full(base, "s-line", lens=(12,))

    def cut(rec, line):
        with open(os.path.join(rec, encoded.FILE), "w") as f:
            f.write(json.dumps(line)[:80])
        raise Stop()
    with mock.patch.object(encoded, "add", cut):
        try:
            segment(cam)
        except Stop:
            pass
    before = (encoded.read(cam.p.recording), os.path.exists(cam.segs[0][0]))
    segment(cam)
    check("the line of the register cut short: it says nothing, the raw file is there; again: encoded, with a whole line", before == ({}, True)
          and rec_files(cam) == done_files(cam) and list(encoded.read(cam.p.recording)) == stems(cam), (before, rec_files(cam)))


def test_segment_wrong(base):
    def fails(what, cam, word="", **k):
        try:
            segment(cam, **k)
            err = None
        except (events.EventError, encode.EncodeError, OSError) as e:
            err = str(e)
        check(what, err is not None and word in err and os.path.exists(cam.segs[0][0]) and night_right(cam), (err, rec_files(cam)))

    def spoil(step, what):
        def at(s):
            if s == step:
                what()
        return mock.patch.object(encoder, "_at", at)
    cam = full(base, "w-flip", packed=False, lens=(30,))
    raw, video = cam.segs[0][0], os.path.join(cam.p.recording, stems(cam)[0] + ".mkv")

    def flip():
        with open(video, "r+b") as f:
            f.seek(os.path.getsize(video) // 2)
            b = f.read(1)
            f.seek(-1, 1)
            f.write(bytes([b[0] ^ 0xFF]))
    for step in ("register", "verify the video"):
        with spoil(step, flip):
            fails("the video of a segment damaged on the disk before \"%s\": the raw file stays" % step, cam, "not on the disk")
    with mock.patch.object(vidseg, "read_frame", lambda p, k, w, h: bytes(w * h)):
        fails("a video the Viewer would not read as its segment: the raw file stays", cam, "does not read back")
    check("... and that video is not kept", not os.path.exists(video))
    with mock.patch.object(encoded, "add", side_effect=OSError("no room")):
        fails("a register that cannot be written: the raw file stays", cam, "no room")
    with spoil("raw", lambda: os.utime(raw, (1, 1))):
        fails("a segment touched while it was encoded stays", cam, "changed")
    with mock.patch.object(encode, "encode_file", side_effect=AssertionError("encoded again")):
        got = segment(cam)
    check("... its video is whole and has its line: the next turn does not make it again", got and got["again"] and rec_files(cam) == done_files(cam) and night_right(cam), got)

    # the .csv, which the driver does not sync, comes back shorter after a power cut
    cam = full(base, "w-csv", lens=(12,))
    csv = os.path.splitext(cam.segs[0][0])[0] + ".csv"
    with mock.patch.object(encoder, "_raw_goes", side_effect=Stop()):
        try:
            segment(cam)
        except Stop:
            pass
    whole = open(csv, "rb").read()
    check("the register says what the .csv was on the disk", encoded.read(cam.p.recording)[stems(cam)[0]]["csv"] == {"bytes": len(whole), "sha256": hashlib.sha256(whole).hexdigest()})
    was = rec_files(cam)
    for left in (whole[:len(whole) // 2], whole[:whole[:-1].rfind(b"\n") + 1], b""):
        with open(csv, "wb") as f:
            f.write(left)
        try:
            segment(cam)
            err = None
        except (events.EventError, encode.EncodeError) as e:
            err = str(e)
        check("a .csv cut to %d of its %d bytes, next to a whole video and its line: the raw file stays, nothing is removed" % (len(left), len(whole)), err and rec_files(cam) == was, (err, rec_files(cam)))
    with open(csv, "wb") as f:
        f.write(whole.replace(b",0,", b",1,", 1))
    try:
        segment(cam)
        err = None
    except events.EventError as e:
        err = str(e)
    check("... nor when it says something else with as many rows", err and "no more the one" in err and rec_files(cam) == was, err)
    with open(csv, "wb") as f:
        f.write(whole)
    synced, real = [], os.fsync

    def fsync(fd):
        synced.append(os.fstat(fd).st_ino)
        return real(fd)
    cam = full(base, "w-sync", lens=(12,))
    csv = os.path.splitext(cam.segs[0][0])[0] + ".csv"

    def before(step):
        if step == "raw":
            synced.append("raw")
    with mock.patch.object(os, "fsync", fsync), mock.patch.object(encoder, "_at", before):
        segment(cam)
    check("the .csv is given to the disk before the raw file goes", os.stat(csv).st_ino in synced[:synced.index("raw")])
    cam = full(base, "w-sync2", lens=(12,))
    with mock.patch.object(encoder, "_raw_goes", side_effect=Stop()):
        try:
            segment(cam)
        except Stop:
            pass
    del synced[:]
    with mock.patch.object(os, "fsync", fsync), mock.patch.object(encoder, "_at", before):
        got = segment(cam)
    check("... and the register again, by the program that finds its line after a stop", got["again"]
          and os.stat(os.path.join(cam.p.recording, encoded.FILE)).st_ino in synced[:synced.index("raw")], synced)

    cam = full(base, "w-two", lens=(12,), packed=False)
    shutil.copy(cam.segs[0][0], os.path.splitext(cam.segs[0][0])[0] + ".binz")
    fails("a segment with two raw files is not touched", cam, "two raw files")
    cam = full(base, "w-open", lens=(12,))
    with open(cam.segs[0][0], "r+b") as f:
        f.truncate(os.path.getsize(cam.segs[0][0]) - 40)
    try:
        segment(cam)
        err = None
    except encode.EncodeError as e:
        err = str(e)
    check("a segment that was never closed (a power cut) stays raw", err and "not closed" in err and os.path.exists(cam.segs[0][0]) and not os.path.exists(encode.video_path(cam.segs[0][0])), err)
    # what is next to a raw file that does not read whole is not removed
    cam = full(base, "w-last", lens=(12,))
    with mock.patch.object(encoder, "_raw_goes", side_effect=Stop()):
        try:
            segment(cam)
        except Stop:
            pass
    os.remove(os.path.join(cam.p.recording, encoded.FILE))
    with open(cam.segs[0][0], "r+b") as f:
        f.seek(os.path.getsize(cam.segs[0][0]) // 3)
        f.write(b"\xff" * 64)
    was = rec_files(cam)
    try:
        segment(cam)
        err = None
    except encode.EncodeError as e:
        err = str(e)
    check("a raw file that does not read, next to a video without its line: neither is removed", err and rec_files(cam) == was, (err, was, rec_files(cam)))

    was_host, h = host.HOST[0], Marked(base)
    host.set_host(h)
    try:
        for step in ("encode", "read back", "register", "verify the video", "raw"):
            h.closed = False
            cam = full(base, "s-ro" + step.replace(" ", ""), lens=(12,))
            sizes = []

            def close():
                h.closed = True
                sizes.append(sorted(os.listdir(cam.p.recording)))
            with spoil(step, close):
                try:
                    segment(cam)
                    err = None
                except (events.EventError, encode.EncodeError) as e:
                    err = str(e)
            h.closed = False
            check("the folder marked read only before \"%s\" of a segment: nothing is written nor removed there any more" % step,
                  err and "read only" in err and sorted(os.listdir(cam.p.recording)) == sizes[0] and os.path.exists(cam.segs[0][0]) and night_right(cam), (err, sizes))
    finally:
        host.set_host(was_host)


def test_segment_which(base):
    """Which segments are taken."""
    todo = lambda cam: [x[0] for x in encoder.Encoder(cam.folder, boot="boot-1").todo()[0]]
    alive = {"closed": False, "driver": {"pid": os.getpid(), "sid": os.getsid(0)}}
    cam = full(base, "t-live", **alive)
    with mock.patch.object(launches, "session_alive", lambda sid: True):
        check("while the driver records: every segment but the last one it announced, the oldest first", todo(cam) == stems(cam)[:2], todo(cam))
    with mock.patch.object(launches, "session_alive", lambda sid: None):
        check("... nothing says whether it lives: the same", todo(cam) == stems(cam)[:2], todo(cam))
    with mock.patch.object(launches, "session_alive", lambda sid: False):
        check("... the driver is gone: the last one too", todo(cam) == stems(cam), todo(cam))
    cam.put(os.path.join(cam.p.recording, "seg_20261218_120000.000000.bin"), "x" * FB)
    cam.put(os.path.join(cam.p.recording, "seg_20261218_120000.000000.csv"), tv.HEAD)
    record(cam, 1, mode=launches.FULL)
    check("a segment no launch announced (a file copied by hand) is not taken", todo(cam) == stems(cam), todo(cam))
    for what, k in (("asked nothing", {"codec": None}), ("keeps its meteors only (its segments are the buffer of the keeper)", {"mode": launches.METEORS})):
        check("the segments of a launch that %s are not taken" % what, todo(full(base, "t-" + what[:9].replace(" ", ""), **k)) == [])
    cam = full(base, "t-before", alive_before=[7])
    said = []
    e = encoder.Encoder(cam.folder, said.append, boot="boot-1")
    check("... nor those of a launch that is not proven to have written them, which is said", e.todo()[0] == [] and len(said) == 1 and "stay raw" in said[0], said)
    cam = full(base, "t-unread")
    with open(launches.record_path(cam.p.acquisition, 1), "w") as f:
        f.write("{cut")
    check("... nor those of a launch whose record cannot be read", todo(cam) == [])
    # room on the disk
    cam = full(base, "t-room")
    e = encoder.Encoder(cam.folder, boot="boot-1")
    jobs = e.todo()[0]
    size = os.path.getsize(cam.segs[0][0])

    def one(free, job):
        with mock.patch.object(encoder.shutil, "disk_usage", lambda p: mock.Mock(free=free)):
            try:
                return e.one(*job, 3)
            except encoder.NoRoom as err:
                return str(err)
    left = encoder.ROOM_LEFT
    e.open = stems(cam)[2]   # (its raw file was just written)
    a = [one(left + 2 * size - 1, jobs[0]), one(left + size, jobs[0])]
    b = one(left + 2 * size, jobs[0])
    check("while a segment is written: room for it and for a video as large as the raw file is asked", all("no room" in str(x) for x in a) and b is True and night_right(cam), (a, b))
    share = e.ratio[1]
    e2 = encoder.Encoder(cam.folder, boot="boot-1")
    check("... a program that starts again takes the share of a video from the register", e2._share("lossless") == share and e2._share("high") is None)
    e2.open = e.open
    check("... and then asks twice that share, and the room of the segment being written", abs(e2._room("lossless", 1000) - (1000 + min(1000, 2000 * share))) < 1
          and e2._room("high", 1000) == 2000, (share, e2._room("lossless", 1000)))
    e2.ratio = ("ffv1_12", 1.4)
    check("a video larger than its raw file: its room is asked, and the one of the segment being written", e2._room("ffv1_12", 1000) == 2680, e2._room("ffv1_12", 1000))
    os.utime(cam.segs[2][0], (1, 1))
    check("... nothing is written: all of its room too", abs(e2._room("ffv1_12", 1000) - 1680) < 1)
    e2.ratio = None
    check("... before one was made: what this quality usually takes", [e2._room(q, 1000) for q in ("h264_10_high", "h264_10_lossless", "h265_12_lossless", "h265_8_high")] == [500, 900, 1500, 250])
    check("nothing is written (a driver that waits for room, a night that is over): little is asked, whatever is known", e2._room("high", 1000) == 250
          and abs(e2._room("lossless", 1000) - 1000 * min(1, 1.2 * share)) < 1)
    size = os.path.getsize(cam.segs[1][0])
    c = [one(left + int(min(1, 1.2 * share) * size) - 2, jobs[1]), one(left + int(min(1, 1.2 * share) * size) + 2, jobs[1])]
    check("... so that the encoder and the driver never wait for each other", "no room" in str(c[0]) and c[1] is True and night_right(cam), c)


def state_of(cam):
    with open(os.path.join(cam.p.events, encoder.STATE)) as f:
        return json.load(f)


def test_segment_program(base):
    # a night that records: segments come, the encoder follows
    alive = {"closed": False, "driver": {"pid": os.getpid(), "sid": os.getsid(0)}}
    cam = full(base, "p-night", lens=(30, 30), **alive)
    p = program(cam, "--launch", "1", "--quiet", "0.3", "--threads", "2", "--check-threads", "0")
    check("a number of threads that makes no sense: the program does not start", p.wait(timeout=60) == 2)
    p.communicate()
    slow = full(base, "p-threads", lens=(8, 8))
    e, asked, real = encoder.Encoder(slow.folder, threads=2, boot="boot-1", check_threads=1), [], encode.encode_file

    def seen(*x, **k):
        asked.append((k["threads"], k["check_threads"]))
        return real(*x, **k)
    encode.encode_file = seen
    try:
        e.one(*e.todo()[0][0], 1)
    finally:
        encode.encode_file = real
    check("the threads asked reach the check of a video", asked == [(2, 1)], asked)
    p = program(cam, "--launch", "1", "--quiet", "0.3", "--threads", "2")
    ok = wait(lambda: not os.path.exists(cam.segs[0][0]))
    open_one = os.path.exists(cam.segs[1][0])
    for i in range(2, 5):
        path = cam.seg(T0 + 2 * i, 30, 30 * i, packed=True)
        cam.put(cam.log, "[2026-12-18T13:20:00Z] (II) segment %s first=%d\n" % (os.path.basename(path), 30 * i), "a")
        ok = wait(lambda: not os.path.exists(cam.segs[i - 1][0])) and ok
        open_one = open_one and os.path.exists(path)
    record(cam, 1, mode=launches.FULL)
    said = p.communicate(timeout=60)[0]
    j = journal(cam)
    check("the program follows a night recorded in full: each segment once a later one is announced, the last one once the launch is over, then it ends (0)",
          ok and open_one and p.returncode == 0 and rec_files(cam) == done_files(cam) and night_right(cam), (p.returncode, rec_files(cam), said))
    check("... each segment once in its journal and in the register", [x["segment"] for x in j if x.get("encoded")] == stems(cam)
          and list(encoded.read(cam.p.recording)) == stems(cam) and j[-1]["done"] == 5 and state_of(cam)["waiting"] == 0 and state_of(cam)["since"] is None, j)

    # killed at any moment; .bin and .binz side by side
    cam = full(base, "p-kill", lens=(60,) * 5, packed=None)
    t0, bad, seen, i, delay = time.monotonic(), [], set(), 0, 0.15
    while any(os.path.exists(x[0]) for x in cam.segs) and i < 60:
        p = program(cam, "--once")
        time.sleep(delay)
        p.send_signal(signal.SIGKILL if i % 3 else signal.SIGTERM)
        p.communicate(timeout=60)
        now = rec_files(cam)
        seen.add(tuple(sorted({f.split(".", 2)[2] for f in now})))
        if not night_right(cam):
            bad.append((i, delay, now))
        delay, i = 0.15 + (delay + 0.037 - 0.15) % 0.7, i + 1
    p = program(cam, "--once")
    said = p.communicate(timeout=60)[0]
    check("killed %d times at any moment (%d different states left): the whole night reads each time, and all is encoded in the end, nothing left over (%.0f s)"
          % (i, len(seen), time.monotonic() - t0), not bad and len(seen) >= 2 and rec_files(cam) == done_files(cam) and p.returncode == 0 and night_right(cam), (bad[:2], rec_files(cam), said))

    # too slow
    cam = full(base, "p-slow", lens=(12,) * 6)
    for k, (path, _, _) in enumerate(cam.segs):
        os.utime(path, (time.time() - 3000 + 60 * k,) * 2)
    told, real = [], encoder.sys.stderr

    class Err:
        write, flush = staticmethod(told.append), staticmethod(lambda: None)
    encoder.sys.stderr = Err
    try:
        rc = encoder.main([cam.folder, "--once", "--boot", "boot-1"])
    finally:
        encoder.sys.stderr = real
    late = [x for x in told if "LATE" in x]
    check("an encoder that is late says so, once for each time that doubled, with how many wait; nothing is lost, and it says when it has caught up",
          rc == 0 and len(late) == 1 and "the oldest for 50 min" in late[0] and any("no longer late" in x for x in told)
          and [x.get("late_s") is not None for x in journal(cam)].count(True) == 2 and rec_files(cam) == done_files(cam) and night_right(cam), (rc, told))

    e = encoder.Encoder(cam.folder, told.append, boot="boot-1")
    del told[:]
    e.since = time.time() - 500
    for wait_s in (500, 700, 900, 1300, 1500, 2500, 100, 700):
        e.since = time.time() - wait_s
        e.lateness(3)
    check("... said at 10 minutes and each time that doubles, then when it is over, and again if it comes back",
          [("LATE" in x, "no longer" in x) for x in told] == [(True, False)] * 3 + [(False, True), (True, False)], told)

    e.span = 3600.0
    e.since = time.time() - 700
    del told[:]
    e.late = None
    e.lateness(1)
    was = list(told)
    e.since = time.time() - 7300
    e.lateness(1)
    check("... a segment of an hour takes about an hour: not late before twice that", was == [] and len(told) == 1 and "LATE" in told[0], (was, told))
    cam = full(base, "p-state", lens=(12, 12, 12), closed=False, driver={"pid": os.getpid(), "sid": os.getsid(0)})
    os.utime(cam.segs[0][0], (T0, T0 + 900))
    os.makedirs(cam.p.events, exist_ok=True)
    e = encoder.Encoder(cam.folder, boot="boot-1")
    with mock.patch.object(launches, "session_alive", lambda sid: True):
        jobs = e.todo()[0]
        e.publish(len(jobs), force=True)
    st = state_of(cam)
    sizes = [os.path.getsize(x[0]) for x in cam.segs]
    check("its state says how much waits, since when, and when that is late", (st["waiting"], st["waiting_bytes"], st["since"], st["late_after"], st["ended"]) == (2, sum(sizes[:2]), T0 + 900, 1800.0, False), st)
    one = e.one(*jobs[0], 2)
    e2 = encoder.Encoder(cam.folder, boot="boot-1")
    e2.publish(1, force=True)
    st = state_of(cam)
    check("... and what was saved since the beginning of the night, whatever program did it", one and st["done"] == 0 and st["total"]["files"] == 1 and st["total"]["raw_bytes"] == sizes[0]
          and 0 < st["total"]["bytes"] == os.path.getsize(encode.video_path(cam.segs[0][0])), st)

    e = encoder.Encoder(cam.folder, told.append, launch=2, boot="boot-1")
    del told[:]
    e.since = time.time() - 9000
    e.lateness(3)
    was = list(told)
    e.began -= 700
    e.lateness(3)
    check("a night resumed: what waited before is late only once this encoder had the time of it", was == [] and len(told) == 1, (was, told))
    e.failed["seg_x"] = [1, 0.0, "no"]
    e.ratio = ("high", 0.02)
    e.publish(1, force=True)
    failing = state_of(cam)["share"]
    e.failed.clear()
    e.publish(1, force=True)
    check("while files fail, nothing is said of what the videos save on the disk", failing is None and state_of(cam)["share"] == 0.02)

    # a failure of one segment does not hold the others, nor is it tried again at once
    cam = full(base, "p-one", lens=(12, 12, 12))
    shutil.copy(cam.segs[1][0], os.path.splitext(cam.segs[1][0])[0] + ".bin")
    rc = encoder.main([cam.folder, "--once", "--boot", "boot-1"])
    check("one segment that cannot be encoded: tried once in this turn, the others are encoded (1)", rc == 1 and len([x for x in journal(cam) if x.get("failed") and x.get("segment")]) == 1
          and [os.path.exists(x[0]) for x in cam.segs] == [False, True, False], (rc, journal(cam)))

    # a later launch that records
    cam = full(base, "p-newer", lens=(30, 30))
    record(cam, 2, mode=launches.FULL, log_size=os.path.getsize(cam.log), **alive)
    p = program(cam, "--launch", "1", "--quiet", "30")
    p.communicate(timeout=60)
    check("the encoder of a launch that is over leaves its place at once to the one of a later launch that records (2)", p.returncode == 2 and night_right(cam)
          and os.path.exists(cam.segs[0][0]), p.returncode)
    p = program(cam, "--launch", "2", "--with-parent", str(os.getpid()))
    ok = wait(lambda: rec_files(cam) == done_files(cam))
    p.terminate()
    p.communicate(timeout=60)
    check("... which takes what was left", ok and night_right(cam), rec_files(cam))


def main():
    why = encode.available()
    test_asked()
    if why:
        print("SKIPPED: the videos (%s)" % why)
    else:
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="ml-encoder-"))
        kept, gt_dir = host.host(), review.GT_DIR
        ENV.update(os.environ, HOME=tmp, XDG_CONFIG_HOME=os.path.join(tmp, "conf"), XDG_STATE_HOME=os.path.join(tmp, "state"))
        for v in ("METEORLINK_CAMPAIGN_CONFIG", "METEORLINK_CAMPAIGN_BASE"):
            ENV.pop(v, None)
        try:
            host.set_host(Marked(tmp))
            review.GT_DIR = os.path.join(tmp, "state", "ground_truth")
            replay.set_traj_dir(replay.TRAJ_IN_RUN, os.path.join(tmp, "state", "traj_cache"))
            for t in (test_convert, test_stops, test_wrong, test_folder, test_program, test_killed, test_keeper, test_removal,
                      test_segment, test_segment_stops, test_segment_wrong, test_segment_which, test_segment_program):
                t(tmp)
        finally:
            host.set_host(kept)
            review.GT_DIR = gt_dir
            shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d checks, %d failed" % (N[0], len(FAILS)))
    for f in FAILS:
        print("  FAILED: " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
