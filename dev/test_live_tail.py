#!/usr/bin/env python3
"""The newest frame of a night being written (meteorlink/recording/replay.py Night.refresh_tail): every frame that comes
is seen at once, at the price of one stat, and a new segment within a tenth of a second. Run: python3 dev/test_live_tail.py"""
import json
import os
import sys
import tempfile
import threading
from unittest import mock
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from meteorlink.recording import replay   # noqa: E402
from meteorlink.recording import review   # noqa: E402

FAILS = []


def check(what, ok, detail=""):
    print("%s %s%s" % ("ok  " if ok else "FAIL", what, "  " + str(detail) if detail and not ok else ""))
    if not ok:
        FAILS.append(what)


W, H = 16, 8
FB = W * H


def frame(k):
    return bytes([k % 251]) * FB


with tempfile.TemporaryDirectory() as tmp:
    night = os.path.join(tmp, "night")
    os.mkdir(night)
    with open(os.path.join(night, "session_20261221_200000.000000.json"), "w") as f:
        json.dump({"width": W, "height": H, "pixel_format": "Mono8", "frame_bytes": FB, "resulting_frame_rate": 25}, f)
    seg1 = os.path.join(night, "seg_20261221_200000.000000.bin")
    with open(seg1, "wb") as f:
        f.write(frame(0) + frame(1))
    n = replay.Night(night)
    n.refresh(max_age=0)
    check("a night of one segment of 2 frames", n.total == 2, n.total)

    # frames written one by one: each one is the newest at once (refresh alone, asked every 0.3 s, saw one in eight)
    seen = []
    with open(seg1, "ab") as f:
        for k in range(2, 12):
            f.write(frame(k))
            f.flush()
            n.refresh_tail()
            seen.append(n.total)
    check("every frame written is seen at once", seen == list(range(3, 13)), seen)
    check("the newest frame is the one just written", n.frame(n.total - 1)[0] == frame(11))

    # a frame half written is not a frame
    with open(seg1, "ab") as f:
        f.write(frame(12)[:FB // 2])
        f.flush()
        n.refresh_tail()
        check("a frame half written is not counted", n.total == 12, n.total)
        f.write(frame(12)[FB // 2:])
    n.refresh_tail()
    check("once whole, it is", n.total == 13 and n.frame(12)[0] == frame(12), n.total)

    # the price: the last segment only (no session file read again, no other segment looked at)
    calls = {"sessions": 0}
    real = n._sessions
    n._sessions = lambda: (calls.__setitem__("sessions", calls["sessions"] + 1), real())[1]
    with open(seg1, "ab") as f:
        for k in range(13, 40):
            f.write(frame(k))
            f.flush()
            n.refresh_tail()
    check("frames that come: the night is not read again in full", calls["sessions"] == 0 and n.total == 40, (calls, n.total))

    # a new segment: seen by the full look, within full_age
    time.sleep(0.12)
    seg2 = os.path.join(night, "seg_20261221_200100.000000.bin")
    with open(seg2, "wb") as f:
        f.write(frame(100))
    n.refresh_tail()
    check("a new segment is seen (the last one did not grow: the whole night is looked at again)",
          n.total == 41 and len(n.segs) == 2 and calls["sessions"] == 1, (n.total, calls))
    check("its frame is the newest", n.frame(n.total - 1)[0] == frame(100))
    with open(seg2, "ab") as f:
        f.write(frame(101))
    n.refresh_tail()
    check("and it is the segment followed from then on", n.total == 42 and calls["sessions"] == 1, (n.total, calls))

    # nothing written: the full look, but not at every request
    before = calls["sessions"]
    for _ in range(50):
        n.refresh_tail()
    check("nothing new, asked 50 times in a row: the whole night is read again once at most",
          calls["sessions"] - before <= 1 and n.total == 42, calls["sessions"] - before)

    # the last segment removed (a night erased under the reader): no error, the night as it is
    os.remove(seg2)
    time.sleep(0.12)
    n.refresh_tail()
    check("the last segment removed: the night without it", n.total == 40 and len(n.segs) == 1, (n.total, len(n.segs)))

    # the times of the frames of the segment being written (its CSV): only the new lines are read, and a line cut
    # in the middle waits for its end
    from meteorlink.recording import segz
    s1 = n.segs[0]
    csv, head = segz.csv_path(s1.path), "UTC,Mono_ns,Camera_ts,Frame_Index,Flag\n"
    row = lambda k: "20261221_%06d.%06d,0,0,%d,1\n" % (200000 + k // 25, (k % 25) * 40000, 500 + k)
    reads = []
    real_open = open

    class Counted:   # the CSV as replay reads it, noting how many bytes each reading takes
        def __init__(self, f):
            self.f = f

        def __enter__(self):
            return self

        def __exit__(self, *e):
            self.f.close()

        def seek(self, pos):
            return self.f.seek(pos)

        def read(self, *a):
            b = self.f.read(*a)
            reads.append(len(b))
            return b

    def counted(path, *a, **k):
        f = real_open(path, *a, **k)
        return Counted(f) if path == csv else f

    def load():
        s1.csv_t = 0   # (asked at most once a second)
        with mock.patch.object(replay, "open", counted, create=True):
            n._load_csv(s1)
        return list(s1.fis), list(s1.uts)

    with real_open(csv, "w") as f:
        f.write(head + "".join(row(k) for k in range(10)) + row(10)[:13])
    fis, uts = load()
    check("the CSV of the segment: 10 whole lines read, the cut one left", fis == list(range(500, 510)) and len(uts) == 10 and reads == [len(head) + 10 * len(row(0)) + 13],
          (fis, reads))
    kept = s1.fis
    with real_open(csv, "a") as f:
        f.write(row(10)[13:] + "".join(row(k) for k in range(11, 30)) + row(30)[:5])
    fis, uts = load()
    check("... then only what was added, from the line that was cut", fis == list(range(500, 530)) and reads[-1] == 13 + 20 * len(row(0)) - 13 + 5
          and uts[10] == replay.ut_to_ts(row(10).split(",")[0]) and uts == sorted(uts), (fis[-3:], reads))
    check("the arrays of before are not changed (who reads them meanwhile sees them whole)", list(kept) == list(range(500, 510)) and s1.fis is not kept)
    whole = replay.Night(night)
    whole.refresh(max_age=0)
    whole._load_csv(whole.segs[0])
    check("the same times as a first reading of the whole file", (list(whole.segs[0].fis), list(whole.segs[0].uts)) == (fis, uts))
    n_reads = len(reads)
    load()
    check("a file that did not grow is not read", len(reads) == n_reads)
    with real_open(csv, "w") as f:   # written again from its start (a segment of the same name recorded again)
        f.write(head + row(3) + row(4))
    fis, uts = load()
    check("a file that got shorter is read again from its start", fis == [503, 504] and reads[-1] == len(head) + 2 * len(row(0)), (fis, reads[-1]))
    # a slow disk under another night makes nobody wait here: the lock is the night's
    other, got = replay.Night(night), []
    other.refresh(max_age=0)
    with other.__dict__.setdefault("csv_lock", threading.Lock()):
        t = threading.Thread(target=lambda: got.append(load()))
        t.start()
        t.join(5)
    check("reading the CSV of a night does not wait for another night", got and got[0][0] == [503, 504])
    os.remove(csv)
    n.segs[0].fis = n.segs[0].uts = None
    n.segs[0].csv_size, n.segs[0].csv_pos = -1, 0

    # the route: g < 0 is the newest frame, and says how long each step took
    review.night_allowed = lambda folder: True   # (the folder of this test is no folder of nights)
    review.NIGHTS[night] = n
    with open(seg1, "ab") as f:
        f.write(frame(40))
    body, meta = review.replay_frame({"folder": [night], "g": ["-1"], "scale": ["1"]})
    check("replay_frame g=-1: the frame just written, a PNG, its steps timed",
          meta["g"] == 40 and meta["total"] == 41 and body[:4] == b"\x89PNG" and {"read", "image", "pack"} <= set(meta["srv"]), meta)

print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
