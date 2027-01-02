#!/usr/bin/env python3
"""The guard of the disk of the camera drivers (drivers/common/mldriver.py, SegmentWriter): a disk that is full
pauses the recording, and the recording starts again when there is room.

    python3 dev/test_diskguard.py

No disk is filled: the free space the writer is told, and the error of a write, are made up. What is asked: below
the limit no segment is opened and the frames are counted as not written; the free space is asked again now and
then, not at each frame; the recording starts again only with the limit plus a margin, in a new segment that is
announced; a write the disk refuses for want of room pauses too, and leaves nothing that was not announced; any
other error stops the recording for good, as before.
"""

import errno
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "drivers", "common"))
import mldriver  # noqa: E402

LOG = mldriver.log   # (the benches put theirs in its place)

FAILS, N = [], [0]
FB = 64


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:500]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


class Bench:
    """A writer fed frame by frame at 10 frames a second of a made up clock; the free space is what .free says."""

    def __init__(self, base, name, min_free=20.0, segment_s=2.0):
        self.out = os.path.join(base, name)
        os.makedirs(os.path.join(self.out, mldriver.RECORDING))
        self.stats, self.said, self.free, self.asked, self.i = mldriver.Stats(), [], 100.0, 0, 0
        self.lost = 0   # frames whose write failed: neither written nor counted as not written
        mldriver.log = self.said.append
        mldriver.free_gb = self._free
        self.w = mldriver.SegmentWriter(self.out, segment_s, min_free, self.stats, 4, None)
        self.w.start()

    def _free(self, path):
        self.asked += 1
        return self.free

    def feed(self, n):
        for _ in range(n):
            fr = mldriver.Frame(bytes([self.i % 251]) * FB, self.i, 1000 + self.i, 1_800_000_000_000_000_000 + self.i * 100_000_000, self.i / 10.0, 7 * self.i)
            while not self.w.put(fr) and self.w.is_alive():
                time.sleep(0.001)
            self.i += 1
        t0 = time.time()   # (every frame given is written or counted as not written)
        while self.stats.written + self.stats.skipped + self.lost < self.i and time.time() - t0 < 20 and self.w.is_alive():
            time.sleep(0.002)

    def end(self):
        self.w.q.put(None)
        self.w.join(10)

    def files(self):
        return sorted(os.listdir(os.path.join(self.out, mldriver.RECORDING)))

    def rows(self):
        out = []
        for n in self.files():
            if n.endswith(".csv"):
                with open(os.path.join(self.out, mldriver.RECORDING, n)) as f:
                    out += [int(line.split(",")[3]) for line in f.read().splitlines()[1:]]
        return out


def test_pause(base):
    b = Bench(base, "pause")
    b.feed(30)   # 3 s: a segment, and the start of a second one
    check("with room: every frame is written, a segment every 2 s", b.stats.written == 30 and len(b.files()) == 4 and not b.stats.raw_paused, (b.stats.written, b.files()))
    b.free = 5.0
    b.feed(5)
    check("the disk gets full under a segment: the segment goes on to its end (the room is asked when a segment is opened)",
          b.stats.written == 35 and not b.stats.raw_paused)
    asked = b.asked
    b.feed(200)   # 20 s under the limit
    check("no segment is opened below the limit: the recording is paused, not stopped, and says when it starts again",
          b.stats.raw_paused and b.stats.raw_enabled and b.stats.written == 40 and b.stats.skipped == 195 and len(b.files()) == 4
          and sum("RAW RECORDING PAUSED" in x and "22.0 GB" in x for x in b.said) == 1, (b.stats.written, b.stats.skipped, b.said))
    check("... the room is asked again every 10 s, not at each frame", 2 <= b.asked - asked <= 4, b.asked - asked)
    line = mldriver.status_line(b.stats, 0.0, 5.0, 4, 4, None, False)
    sys.path.insert(0, ROOT)
    from meteorlink.campaign import acqlog
    m = acqlog.STATUS_RE.match("[2026-12-18T13:20:00Z] " + line)
    check("... and the status line says PAUSED, which Campaign reads", "PAUSED free=" in line and m is not None and m.group("disabled") == "PAUSED ", line)
    b.free = 21.0   # above the limit, below the limit plus its margin (2 GB: a tenth of it, 1 GB at least)
    b.feed(150)
    check("room above the limit but not above its margin: still paused (it would start and pause in turns)", b.stats.raw_paused and b.stats.written == 40)
    b.free = 30.0
    b.feed(150)
    b.end()
    again = [x for x in b.said if "starts again" in x and "(II)" in x]
    segs = [x for x in b.said if "(II) segment " in x]
    check("room is back: the recording starts again in a new segment, which is announced with its first frame",
          not b.stats.raw_paused and len(again) == 1 and b.stats.written > 40 + 40 and len(segs) == len([n for n in b.files() if n.endswith(".bin")])
          and int(segs[2].rsplit("first=", 1)[1]) == b.rows()[40], (b.stats.written, again, segs))
    rows = b.rows()
    check("... the frames written are whole runs: one hole, where the disk was full", rows[:40] == list(range(40)) and rows[40:] == list(range(rows[40], b.i)) and rows[40] > 40 + 195,
          (rows[38:43], b.i))
    check("... and the frames counted as not written are the frames of the hole", b.stats.skipped == rows[40] - 40, (b.stats.skipped, rows[40]))


def test_errors(base):
    # a write the disk refuses for want of room: paused, the segment closed; another error: stopped for good
    for name, err, paused in (("enospc", OSError(errno.ENOSPC, "No space left on device"), True), ("eio", OSError(errno.EIO, "Input/output error"), False)):
        b = Bench(base, name)
        b.feed(5)
        real = mldriver.RawFile.write

        def write(self, data, real=real, n=[0]):
            n[0] += 1
            if n[0] == 3:
                self.f.write(data[:10])   # (a part of the frame got to the disk)
                raise err
            return real(self, data)

        real_close = mldriver.RawFile.close

        def close(self, ok=True, n=[0]):
            n[0] += 1
            real_close(self, ok)
            if n[0] == 1:
                raise err   # (on a full disk the close fails too)

        mldriver.RawFile.write, mldriver.RawFile.close = write, close
        b.lost = 1
        try:
            b.free = 4.0 if paused else 100.0
            b.feed(10)
            if paused:
                check("a write refused for want of room: the recording is paused (the disk filled up under the segment), and says so",
                      b.stats.raw_paused and b.stats.raw_enabled and b.stats.written == 7 and any("no room left" in x for x in b.said)
                      and any("RAW RECORDING PAUSED" in x for x in b.said), (b.stats.written, b.said))
                first = os.path.join(b.out, mldriver.RECORDING, b.files()[0])
                check("... the segment is cut back to its whole frames, the ones that have a row (a close that fails too does not end the writer)",
                      b.w.is_alive() and os.path.getsize(first) == 7 * FB and b.rows() == list(range(7)) and any("not closed whole" in x for x in b.said),
                      (os.path.getsize(first), b.rows(), b.said))
                b.free = 100.0
                b.feed(120)
                check("... and starts again when there is room, in a new segment", not b.stats.raw_paused and b.stats.written > 7 and len([x for x in b.said if "(II) segment " in x]) >= 2, b.said)
            else:
                b.feed(150)
                check("any other error of a write stops the recording until the end of the launch, as before: never taken for a full disk",
                      not b.stats.raw_enabled and not b.stats.raw_paused and b.stats.written == 7 and any("RAW RECORDING STOPPED" in x for x in b.said)
                      and "DISABLED free=" in mldriver.status_line(b.stats, 0.0, 5.0, 4, 4, None, False), (b.stats.written, b.said))
        finally:
            mldriver.RawFile.write, mldriver.RawFile.close = real, real_close
            b.end()
    # no room to create a segment: nothing is left of it
    b = Bench(base, "create")
    real = mldriver.RawFile.__init__

    def init(self, path, real=real, n=[0]):
        real(self, path)
        n[0] += 1
        if n[0] == 1:
            self.f.close()
            raise OSError(errno.ENOSPC, "No space left on device")

    mldriver.RawFile.__init__ = init
    try:
        b.feed(3)
        check("no room to create a segment: paused, and nothing is left of a segment that was not announced",
              b.stats.raw_paused and b.files() == [] and not any("(II) segment " in x for x in b.said), (b.files(), b.said))
    finally:
        mldriver.RawFile.__init__ = real
        b.end()


def test_log():
    """The log is on the disk of the night: a line that finds no room ends nothing; any other error is told as before."""
    class Full:
        def __init__(self, err): self.err = err
        def write(self, s): pass
        def flush(self): raise OSError(self.err, "x")
    real, got = sys.stderr, []
    for err in (errno.ENOSPC, errno.EPIPE):
        sys.stderr = Full(err)
        try:
            LOG("(II) a line")
            got.append("goes on")
        except OSError:
            got.append("raised")
        finally:
            sys.stderr = real
    check("a line of the log on a disk with no room at all does not end the driver; another error does", got == ["goes on", "raised"], got)


def main():
    base = tempfile.mkdtemp(prefix="ml-diskguard-")
    try:
        test_pause(base)
        test_errors(base)
        test_log()
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
