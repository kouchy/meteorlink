#!/usr/bin/env python3
"""The encoder of the events of a night (meteorlink/recording/encoder.py): the raw file of an event goes only once a
checked video took its place.

    python3 dev/test_encoder.py

Small events (64 x 48, Mono12p) written by events.write in a temporary folder, encoded by convert() and by the program
tools/encoder.py. What is asked: whatever stops it, at every step and with SIGKILL at any moment, each event reads back
as one of its sheets says and gives the right frames; started again, it finishes, with nothing left over and no event
twice; only the events of a launch that asked are touched; a video that is not right never takes the place of its raw
file; nothing is written nor removed where the folder is read only. Skipped without ffmpeg (with libx264).
"""

import fcntl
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
from meteorlink.recording import encode, encoder, events, host, keep, keeper, launches, replay, review, vidseg  # noqa: E402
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
    check("a launch asks for a video by its mode and its codec, both", encoder.asked(ok) == ("lossless", "ultrafast"))
    bad = [{"mode": "meteors"}, {"mode": "full", "codec": CODEC}, {"mode": "witness", "codec": CODEC}, dict(ok, unreadable="x"), {}, None,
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
    check("the size and the rate of the frames are those its driver said", e._form(todo[0][1], todo[0][2]) == ((W, H, FMT), 25.0), e._form(todo[0][1], todo[0][2]))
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
            for t in (test_convert, test_stops, test_wrong, test_folder, test_program, test_killed, test_keeper, test_removal):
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
