#!/usr/bin/env python3
"""The newest frame of a night being written (meteorlink/recording/replay.py Night.refresh_tail): every frame that comes
is seen at once, at the price of one stat, and a new segment within a tenth of a second. Run: python3 dev/test_live_tail.py"""
import json
import os
import sys
import tempfile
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
