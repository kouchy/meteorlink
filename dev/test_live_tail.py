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
    n._sessions = lambda *a: (calls.__setitem__("sessions", calls["sessions"] + 1), real(*a))[1]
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

    # ---- a night asked again and again: looked at whole only when something came into its folders ----
    from meteorlink.recording import layout
    cam = os.path.join(tmp, "2026-12-25", "East")
    lp = layout.Paths(cam, layout=2)
    for d in (lp.recording, lp.acquisition):
        os.makedirs(d)
    with open(os.path.join(tmp, "2026-12-25", "night.json"), "w") as f:
        f.write("{}")
    ses = os.path.join(lp.acquisition, "session_20261225_200000.000000.json")
    with open(ses, "w") as f:
        json.dump({"width": W, "height": H, "pixel_format": "Mono8", "frame_bytes": FB, "resulting_frame_rate": 25}, f)
    segs = [os.path.join(lp.recording, "seg_20261225_20%02d00.000000.bin" % k) for k in range(5)]

    def add(path, *ks):
        with open(path, "ab") as f:
            f.write(b"".join(frame(k) for k in ks))

    def old(*dirs, back=60.0):   # the folders as they are a minute after the last file came into them
        for d in dirs or (lp.recording, lp.acquisition):
            os.utime(d, (time.time() - back, time.time() - back))

    for k in range(3):
        add(segs[k], 10 * k, 10 * k + 1)
    old()
    m = replay.Night(cam)
    looks = {"whole": 0}
    real_sessions = m._sessions
    m._sessions = lambda *a: (looks.__setitem__("whole", looks["whole"] + 1), real_sessions(*a))[1]

    def ask(age=0.001, tail=False):   # the night asked as a page does: how many whole looks that took
        before = looks["whole"]
        m.t -= 1   # (older than what the page accepts)
        m.refresh_tail() if tail else m.refresh(max_age=age)
        return looks["whole"] - before

    check("a night of 3 segments of 2 frames, looked at whole the first time", ask() == 1 and m.total == 6 and m.starts == [0, 2, 4], (m.total, m.starts))
    check("asked again 20 times while nothing came: never whole", sum(ask() for _ in range(20)) == 0 and m.total == 6)
    check("... the live image too, whose last segment did not grow (it looked at the whole night each time: four times a second)",
          sum(ask(tail=True) for _ in range(20)) == 0 and m.total == 6)
    add(segs[2], 22)
    check("frames that come in the last segment are seen without a whole look", ask() == 0 and m.total == 7 and m.frame(6)[0] == frame(22), m.total)
    kept = m.starts
    add(segs[1], 12, 13)
    check("... and the last frames of the segment before: the frames after it move",
          ask() == 0 and m.total == 9 and m.starts == [0, 2, 6] and m.frame(5)[0] == frame(13) and m.frame(6)[0] == frame(20)
          and m.frame(8)[0] == frame(22), (m.total, m.starts))
    check("(the index of before is not changed: who reads it meanwhile sees it whole)", kept == [0, 2, 4] and m.starts is not kept)
    was = m.watch
    add(segs[0], 2)
    check("a segment further back whose size changed at the last whole look is watched: what it gets is seen at once "
          "(a night being copied, a segment written under an older name)",
          was == ((segs[0], 2 * FB),) and ask() == 1 and m.total == 10 and m.starts == [0, 3, 7], (was, m.total))
    m.whole_t -= replay.WHOLE_S
    check("it did not change at the whole look after (%g s later): not watched any more" % replay.WHOLE_S,
          ask() == 1 and m.watch == () and ask() == 0, m.watch)
    add(segs[0], 3)
    check("what it gets then is not seen by the short look", ask() == 0 and m.total == 10, m.total)
    check("... it is by who asks for the night as it is now (max_age=0: always whole)", ask(age=0) == 1 and m.total == 11 and m.starts == [0, 4, 8], m.total)
    m.whole_t = time.time() + 100
    check("a clock that stepped back: the whole look", ask() == 1 and ask() == 0)
    m.t = m.whole_t = time.time() + 3600   # (the last look dated an hour ahead)
    before = looks["whole"]
    m.refresh()
    check("... whatever is asked: the night is not left as it was until the clock catches up", looks["whole"] - before == 1 and m.t <= time.time())
    m.t = time.time() + 3600
    m.refresh(max_age=0)
    m.t = time.time() + 3600
    m.refresh_tail()
    check("... by who asks for the night as it is now, and by the live image (a short look: nothing came)",
          looks["whole"] - before == 2 and m.t <= time.time(), looks["whole"] - before)
    old()
    ask()

    # what comes into the folders
    add(segs[3], 30)
    check("a new segment changes the date of its folder: seen at once, by a whole look", ask() == 1 and m.total == 12 and len(m.segs) == 4, (m.total, len(m.segs)))
    check("the date of a folder that just changed proves nothing yet (a file made in the same tick of the clock of the disk "
          "leaves it as it is): the night is looked at whole", m.known is None and ask() == 1 and ask(tail=True) == 1)
    stamp = os.stat(lp.recording).st_mtime_ns
    add(segs[4], 40)
    os.utime(lp.recording, ns=(stamp, stamp))   # (that tick: the date did not move)
    check("... so a segment made in that tick is seen", ask() == 1 and m.total == 13 and len(m.segs) == 5, (m.total, len(m.segs)))
    old()
    check("once the date is %g s old it is trusted again" % replay.RACY_S, ask() == 1 and m.known is not None and ask() == 0 and ask(tail=True) == 0)
    old(back=replay.RACY_S - 1)
    m.whole_t = 0
    check("(not before)", ask() == 1 and m.known is None)
    old()
    ask()
    ses2 = os.path.join(lp.acquisition, "session_20261225_200430.000000.json")
    with open(ses2, "w") as f:
        json.dump({"width": W, "height": H, "pixel_format": "Mono8", "frame_bytes": FB, "resulting_frame_rate": 25, "simulated": True}, f)
    check("a session file that comes (the other folder) is seen at once", ask() == 1 and review.simulated(cam, m) is True and len(m.sessions) == 2)

    # a segment made but still empty: its first frame changes no date
    old()
    ask()
    seg5 = os.path.join(lp.recording, "seg_20261225_200500.000000.bin")
    open(seg5, "wb").close()
    old()
    check("a new segment still empty: looked at whole, nothing more to show", ask() == 1 and m.total == 13 and len(m.segs) == 5)
    add(seg5, 50)   # (the dates of the folders stay as they were)
    check("its first frame is seen at once (the date of the folder did not move: the size of a segment without a frame is asked at each look)",
          ask(tail=True) == 1 and m.total == 14 and m.frame(13)[0] == frame(50), m.total)
    check("... then no more", m.known is not None and ask() == 0 and ask(tail=True) == 0, looks)

    # an empty segment left behind (a power cut): its size is asked with the last two, the looks stay short
    left = os.path.join(lp.recording, "seg_20261225_200230.000000.bin")
    open(left, "wb").close()
    old()
    check("a segment left empty in the middle of the night: one whole look, then short ones",
          ask() == 1 and m.watch == ((left, 0),) and sum(ask() + ask(tail=True) for _ in range(10)) == 0 and m.total == 14, (m.watch, m.total))
    m.whole_t -= replay.WHOLE_S
    check("... and after the next whole look as well", ask() == 1 and m.watch == ((left, 0),) and ask() == 0, m.watch)
    add(left, 60)
    check("(should it get a frame, it is seen at once)", ask() == 1 and m.total == 15 and len(m.segs) == 7 and m.frame(11)[0] == frame(60), m.total)
    os.remove(left)
    lots = [os.path.join(lp.recording, "seg_20261225_2002%02d.000000.bin" % (31 + k)) for k in range(replay.WATCH_MAX + 1)]
    for path in lots:
        open(path, "wb").close()
    old()
    check("more empty segments than a short look watches (%d): every look is whole" % replay.WATCH_MAX,
          ask() == 1 and m.known is None and ask() == 1 and m.total == 14, m.total)
    os.remove(lots[0])
    old()
    check("one less: short again, each of them watched", ask() == 1 and len(m.watch) == replay.WATCH_MAX and ask() == 0)
    stamp = os.stat(lp.recording).st_mtime_ns
    os.remove(lots[1])
    os.utime(lp.recording, ns=(stamp, stamp))
    check("a segment that is watched goes (even if the date of the folder did not say so): the whole look", ask() == 1 and ask() == 0)
    for path in lots[2:]:
        os.remove(path)
    old()
    check("(all gone)", ask() == 1 and m.watch == () and ask() == 0 and m.total == 14)
    real_size = os.path.getsize

    def no_size(path):   # (a segment that goes between the listing and its size)
        if path == segs[1]:
            raise OSError(2, "gone")
        return real_size(path)
    os.path.getsize = no_size
    try:
        m.whole_t -= replay.WHOLE_S
        whole = ask()
    finally:
        os.path.getsize = real_size
    check("a segment that goes while the night is looked at: the night without it, and looked at whole again",
          whole == 1 and len(m.segs) == 5 and m.known is None and ask() == 1 and len(m.segs) == 6 and m.total == 14 and ask() == 0, (len(m.segs), m.total))
    late, real_list = os.path.join(lp.recording, "seg_20261225_200600.000000.bin"), replay.vidseg.list_segments

    def list_then_add(folder):   # (a segment that comes just after its folder was listed, on a disk whose clock is late)
        got = real_list(folder)
        add(late, 80)
        os.utime(lp.recording, (time.time() - 50, time.time() - 50))
        return got
    old()
    replay.vidseg.list_segments = list_then_add
    try:
        m.whole_t -= replay.WHOLE_S
        whole = ask()
    finally:
        replay.vidseg.list_segments = real_list
    check("a segment that comes while the night is looked at whole is seen by the next look (the dates of the folders are read before they are listed)",
          whole == 1 and m.total == 14 and ask() == 1 and m.total == 15, m.total)
    os.remove(late)
    old()
    check("(gone again)", ask() == 1 and m.total == 14 and ask() == 0)

    # a night of one segment
    one = os.path.join(tmp, "one")
    os.mkdir(one)
    with open(os.path.join(one, "session_20261225_210000.000000.json"), "w") as f:
        json.dump({"width": W, "height": H, "pixel_format": "Mono8", "frame_bytes": FB, "resulting_frame_rate": 25}, f)
    seg_one = os.path.join(one, "seg_20261225_210000.000000.bin")
    add(seg_one, 70)
    old(one)
    o = replay.Night(one)
    o.refresh(max_age=0)
    add(seg_one, 71, 72)
    o.t -= 1
    whole = o.whole_t
    o.refresh(max_age=0.5)
    check("a night of one segment (its folder holds the sessions too): its frames are seen by the short look",
          o.total == 3 and o.starts == [0] and o.whole_t == whole and o.frame(2)[0] == frame(72), (o.total, o.starts))

    # what goes
    add(seg5, 51, 52)
    check("(two more frames in it)", ask() == 0 and m.total == 16, m.total)
    with open(seg5, "r+b") as f:
        f.truncate(FB)   # (the date of the folder does not move)
    check("the last segment got shorter: the whole look", ask() == 1 and m.total == 14 and m.frame(13)[0] == frame(50) and ask() == 0, m.total)
    old()
    ask()
    stamp = os.stat(lp.recording).st_mtime_ns
    os.remove(seg5)
    os.utime(lp.recording, ns=(stamp, stamp))   # (even if the date of the folder did not say so)
    check("the last segment removed: no error, the night without it", ask(tail=True) == 1 and m.total == 13 and len(m.segs) == 5, (m.total, len(m.segs)))
    old()
    ask()
    with open(ses2, "w") as f:   # written again in place: no date of a folder moves
        json.dump({"width": W, "height": H, "pixel_format": "Mono8", "frame_bytes": FB, "resulting_frame_rate": 25}, f)
    m.whole_t -= replay.WHOLE_S
    check("a session file written again in place is read again within %g s" % replay.WHOLE_S, ask() == 1 and review.simulated(cam, m) is False)
    moved = os.path.join(tmp, "2026-12-25", "gone")
    os.rename(cam, moved)
    check("the folder of the night taken away: no error, no frame", ask() == 1 and m.total == 0 and ask() == 1)
    os.rename(moved, cam)
    old()
    check("... and back", ask() == 1 and m.total == 13 and ask() == 0, m.total)

    # the route: g < 0 is the newest frame, and says how long each step took
    review.night_allowed = lambda folder: True   # (the folder of this test is no folder of nights)
    review.NIGHTS[night] = n
    with open(seg1, "ab") as f:
        f.write(frame(40))
    body, meta = review.replay_frame({"folder": [night], "g": ["-1"], "scale": ["1"]})
    check("replay_frame g=-1: the frame just written, a PNG, its steps timed",
          meta["g"] == 40 and meta["total"] == 41 and body[:4] == b"\x89PNG" and {"read", "image", "pack"} <= set(meta["srv"]), meta)
    n.refresh()
    with open(seg1, "ab") as f:
        f.write(frame(41))
    time.sleep(review.LOOK_S + 0.05)
    info = review.replay_info({"folder": [night]})
    check("replay_info: a frame written %g s ago is counted" % review.LOOK_S, info["total"] == 42 and review.LOOK_S <= 0.5, info["total"])

    # the .csv of a segment that goes between its size and its reading (a preview keeps its newest segments only, their
    # .csv removed with them): the frame is given all the same, its time counted from the name of the segment. It was
    # an error of the request, whichever asked first (the frame, the list of the night)
    csv1 = os.path.splitext(seg1)[0] + ".csv"
    with open(csv1, "w") as f:
        f.write("Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n20261221_200000.500000,7,OK,0,10\n")
    n.segs[0].csv_t = 0.0
    check("(the time of a frame is read in the .csv of its segment)", n.frame(0)[1]["utc"] == replay.ut_to_ts("20261221_200000.500000"))
    with open(csv1, "a") as f:
        f.write("20261221_200000.540000,8,OK,1,11\n")
    real_size = os.path.getsize

    def then_gone(path):
        size = real_size(path)
        if path == csv1 and os.path.exists(csv1):
            os.remove(csv1)
        return size
    os.path.getsize = then_gone
    try:
        n.segs[0].csv_t = 0.0
        try:
            got = n.frame(1)[1]["utc"]
            info = review.replay_info({"folder": [night]})
        except OSError as e:
            got, info = e, {}
    finally:
        os.path.getsize = real_size
    check("a .csv that goes between its size and its reading: the frame is given, its time counted from its segment",
          not os.path.exists(csv1) and got == n.segs[0].utc0 + 1 / 25 and info.get("total") == 42, (got, info.get("total")))

print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
