#!/usr/bin/env python3
"""The videos and the ZIPs Campaign makes for a page (campaign/making.py, the routes /api/replay/make, making, made, unmake): how far
they are, stopped, out of room, downloaded, and who may ask a long one.

    python3 dev/test_making.py
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from meteorlink import web  # noqa: E402
from meteorlink.campaign import disks, making  # noqa: E402
from meteorlink.recording import encode, video  # noqa: E402

FAILS, N = [], [0]


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:500]) if not ok else ""))
    if not ok:
        FAILS.append(what)


def until(f, s=10):
    end = time.monotonic() + s
    while time.monotonic() < end:
        r = f()
        if r:
            return r
        time.sleep(0.01)
    return f()


def test_jobs():
    lock, go, seen = threading.Lock(), threading.Event(), []

    def make(path, folder, say):
        with open(path, "wb") as f:
            for k in range(1, 101):
                say(k, 100)
                f.write(b"x" * 10)
                seen.append(k)
                if k == 50:
                    go.wait(10)
        return {"name": "a.mp4"}
    st = lambda i: making.state(i)
    learnt = []
    a, b = making.start("video", 100, lock, make, "video/mp4", lambda s, n: learnt.append(n)), making.start("video", 100, lock, make, "video/mp4")
    until(lambda: st(a)["done"] == 50)
    first, second = (a, b) if st(a)["state"] == "making" else (b, a)
    check("one at a time, the other waits for its turn", (st(first)["state"], st(first)["done"], st(first)["total"], st(second)["state"]) == ("making", 50, 100, "waiting") and making.path_of(first) is None, (st(a), st(b)))
    making.stop(second)
    until(lambda: st(second)["state"] == "stopped")
    check("one that waits is stopped", st(second)["state"] == "stopped" and not os.path.exists(os.path.join(making.folder(), second)))
    go.set()
    until(lambda: st(first)["state"] == "made")
    path, name, _ = making.path_of(first)
    check("made: its file, its size", st(first)["bytes"] == 1000 and os.path.getsize(path) == 1000 and name == "a.mp4" and learnt == [1000][:len(learnt)], st(first))
    go.clear()
    c = making.start("video", 100, lock, make, "video/mp4")
    until(lambda: st(c)["done"] == 50)
    making.stop(c)
    go.set()
    until(lambda: st(c)["state"] == "stopped")
    check("one being made is stopped, nothing of it is left, the next one goes", st(c)["state"] == "stopped" and os.listdir(making.folder()) == [first] and not lock.locked(), os.listdir(making.folder()))
    with mock.patch.object(making, "free", lambda *a: 1000):
        d = making.start("video", 100, lock, make, "video/mp4")
        until(lambda: st(d)["state"] == "failed")
    check("no room left meanwhile: it ends, and says so", "no room" in (st(d)["error"] or "") and not os.path.exists(os.path.join(making.folder(), d)), st(d))
    e = making.start("zip", 3, lock, lambda *a: 1 / 0, "application/zip")
    until(lambda: st(e)["state"] == "failed")
    check("one that fails says why, and holds nobody", "division" in st(e)["error"] and not lock.locked())
    making.sent(first)
    now = time.monotonic
    with mock.patch.object(making.time, "monotonic", lambda: now() + making.LEFT_S - 60):
        kept = making.path_of(first) is not None and st(first)["state"] == "made"
    with mock.patch.object(making.time, "monotonic", lambda: now() + making.LEFT_S + 60):
        gone = st(first)["state"]
    check("a file that was sent waits an hour, then goes", kept and gone == "unknown" and os.listdir(making.folder()) == [], (kept, gone))
    go.clear()
    many = [making.start("video", 100, lock, make, "video/mp4") for _ in range(making.MOST)]
    try:
        making.start("video", 100, lock, make, "video/mp4")
        why = None
    except making.Refused as x:
        why = x.code
    for i in many:
        making.stop(i)
    go.set()
    until(lambda: all(st(i)["state"] == "stopped" for i in many))
    check("no more than %d at once (503)" % making.MOST, why == 503 and os.listdir(making.folder()) == [] and not lock.locked())
    go.clear()
    seen_ = [making.start("video", 100, lock, make, "video/mp4", need=10 ** 6, operator=False) for _ in range(making.MOST_SEEN)]
    try:
        making.start("video", 100, lock, make, "video/mp4", operator=False)
        why = None
    except making.Refused as x:
        why = x.code
    mine = making.start("video", 100, lock, make, "video/mp4", need=5 * 10 ** 6)
    with mock.patch.object(making, "free", lambda *a: 10 ** 10):
        left = making.room()
    check("the observers have fewer places: an operator still has one", why == 503 and st(mine)["state"] == "waiting")
    check("the room of those that wait is kept", abs(left - (10 ** 10 - making.ROOM - 4 * 10 ** 6 - 5 * 10 ** 6)) < 10 ** 5, left)
    for i in seen_ + [mine]:
        making.stop(i)
    go.set()
    until(lambda: all(st(i)["state"] == "stopped" for i in seen_ + [mine]))
    late = threading.Event()

    def last(path, folder, say):   # (stopped once its last frame was read)
        say(100, 100)
        late.wait(10)
        open(path, "wb").close()
        return {"name": "a.mp4"}
    i = making.start("video", 100, lock, last, "video/mp4", lambda *a: 1 / 0)
    until(lambda: st(i)["done"] == 100)
    making.stop(i)
    late.set()
    until(lambda: st(i)["state"] in ("made", "stopped"))
    check("stopped at its very end: it is stopped, not downloaded", st(i)["state"] == "stopped" and os.listdir(making.folder()) == [])
    i = making.start("video", 100, lock, last, "video/mp4", lambda *a: 1 / 0)
    check("what is learnt of it goes wrong: the file is good all the same", until(lambda: st(i)["state"] == "made"))
    now = time.monotonic
    with mock.patch.object(making.time, "monotonic", lambda: now() + making.KEEP_S + 60):
        making.prune()
    check("a file nobody came for goes by itself after a day", os.listdir(making.folder()) == [] and not making.JOBS.get(i))
    size, s = making.estimate("/n", 68, 1920, 1200)
    check("what a video is expected to be: the 12.8 MB in 6.5 s measured on a real night", 11e6 < size < 14e6 and 5 < s < 8, (size, s))
    making.learn("/n", 100, 1000, 1000, 1000 * 1000 * 100 // 2, 61)
    check("... then as the last one made of that night", making.estimate("/n", 10, 1000, 1000) == (5000000, 6.1) or abs(making.estimate("/n", 10, 1000, 1000)[1] - 6.1) < 0.01, making.estimate("/n", 10, 1000, 1000))
    a, b = making.estimate("/m", 100, 1920, 1200), making.estimate("/m", 100, 1920, 1200, "h265")
    check("in H.265: smaller, longer", b[0] < a[0] / 2 and b[1] > 2 * a[1], (a, b))
    c = making.estimate("/m", 100, 1920, 1200, ("h264_10_high", "superfast"))
    check("frames encoded: as measured for each codec", abs(c[0] - 100 * 120e3) < 1e6 and abs(c[1] - 100 * (1 / 9 + making.READ_S)) < 0.1 and set(making.CODED) == set(encode.QUALITIES), c)
    making.learn("/m", 100, 1920, 1200, 5 * 10 ** 6, 20, ("h264_10_high", "superfast"))
    check("... then as the last one, each apart", making.estimate("/m", 100, 1920, 1200, ("h264_10_high", "superfast"))[0] in range(4999000, 5000001) and making.estimate("/m", 100, 1920, 1200) == a)
    os.makedirs(os.path.join(making.folder(), "left"))
    making.sweep()
    check("what a Campaign that was stopped left goes when it starts", not os.path.exists(making.folder()))


def test_nights(tmp):
    """Made on the disk of the nights, never in what is read only, nor where a night records."""
    conf, a, b = os.path.join(tmp, "campaign.toml"), os.path.join(tmp, "a"), os.path.join(tmp, "b")
    for d in (a, b):
        os.makedirs(os.path.join(d, "2026-12-13"))

    def marks(wa, wb):
        with open(conf, "w") as f:
            f.write("".join('[[folders]]\npath = "%s"\nwrite = %s\ndefault = %s\n' % (os.path.realpath(p), str(w).lower(), str(p == b).lower()) for p, w in ((a, wa), (b, wb))))
    marks(False, True)
    lock, go, outs, free = threading.Lock(), threading.Event(), [], {}

    def make(path, folder, say):
        with open(path, "wb") as f:
            f.write(b"x")
            say(1, 2)
            go.wait(10)
            say(2, 2)
        return {"name": "a.zip"}
    st, files = lambda i: making.state(i)["state"], lambda d: sorted(os.path.relpath(os.path.join(r, n), d) for r, D, F in os.walk(d) for n in D + F)
    clean = ["2026-12-13"]
    room = lambda root: next((v for k, v in free.items() if os.path.realpath(root).startswith(k)), 10 ** 12)
    with mock.patch.dict(disks.CFG, {"config": conf, "base": None}), mock.patch.dict(making.ON, {"nights": False}), mock.patch.object(disks, "LEAVE", []), \
            mock.patch.object(disks, "running_outs", lambda: outs), mock.patch.object(making, "free", room), mock.patch.object(making, "NIGHT_S", 0):
        making.on_nights()
        key = next(f["key"] for f in disks.folders() if f["write"])
        i = making.start("zip", 2, lock, make, "application/zip", need=10 ** 9)
        until(lambda: st(i) == "making")
        d = making.JOBS[i]["dir"]
        check("made in the folder of the nights that is marked for writing, hidden", d.startswith(os.path.realpath(b)) and making.SUB in d and files(a) == clean, d)
        r = disks.set_folder({"action": "write", "key": key, "value": False})
        check("... which cannot be marked read only meanwhile (409)", r[0] == 409 and "download" in r[1]["error"] and any(f["write"] for f in disks.folders()), r)
        making.sweep_nights()
        check("... nor is it swept", os.path.exists(os.path.join(d, "file")))
        go.set()
        until(lambda: st(i) == "made")
        r = disks.set_folder({"action": "write", "key": key, "value": False})
        check("a file that only waits does not hold the mark: it goes", r[0] == 200 and st(i) == "stopped" and files(b) == clean and disks.MAKING == [], (r, files(b)))
        i = making.start("zip", 2, lock, make, "application/zip", need=10 ** 9)
        until(lambda: st(i) == "made")
        check("every folder read only: made in the state folder, nothing in them", making.JOBS[i]["dir"].startswith(making.folder()) and files(a) == clean and files(b) == clean)
        making.stop(i)
        marks(False, True)
        marks(True, True)
        free[os.path.realpath(b)] = making.NIGHTS_ROOM + 10
        i = making.start("zip", 2, lock, make, "application/zip", need=10 ** 9)
        until(lambda: st(i) == "made")
        check("no room in the default folder: in the state folder, not in another one of the nights", files(a) == clean and making.JOBS[i]["dir"].startswith(making.folder()) and making.room() > 10 ** 11)
        making.stop(i)
        free.clear()
        outs.append(os.path.join(b, "2026-12-13"))
        check("a night records on that disk: not there", [n for _, n, _ in making.roots()] == [False])
        outs.clear()
        go.clear()
        i = making.start("zip", 2, lock, make, "application/zip", need=10 ** 9)
        until(lambda: st(i) == "making")
        there = making.JOBS[i]["night"]
        outs.append(os.path.join(b, "2026-12-13"))
        go.set()
        until(lambda: st(i) == "failed")
        check("a night begins there: it ends, says so, and leaves nothing", there and "night began" in making.state(i)["error"] and files(b) == clean and disks.MAKING == [], (making.state(i), files(b)))
        outs.clear()
        i = making.start("zip", 2, lock, make, "application/zip", need=10 ** 9)
        until(lambda: st(i) == "made")
        making._make_room()
        kept = st(i) == "made"
        outs.append(os.path.join(b, "2026-12-13"))
        making._make_room()
        check("a file that only waits gives its room to a night that begins there", kept and st(i) == "stopped" and files(b) == clean and disks.MAKING == [])
        outs.clear()
        free[os.path.realpath(b)] = free[os.path.realpath(tmp)] = 10 ** 9
        try:
            making.start("zip", 2, lock, make, "application/zip", need=10 ** 10)
            code = None
        except making.Refused as x:
            code = x.code
        check("no room anywhere: refused (507), nothing is begun", code == 507 and files(b) == clean)
        free.clear()
        mine, other = os.path.join(b, making.SUB, making._own(), "0" * 24), os.path.join(b, making.SUB, "another", "0" * 24)
        os.makedirs(mine)
        os.makedirs(other)
        marks(False, False)
        making.sweep_nights()
        held = os.path.exists(mine)
        marks(False, True)
        making.sweep_nights()
        check("what a Campaign that ended left goes, its own only, and not from a folder read only", held and not os.path.exists(mine) and os.path.exists(other))


def test_routes(tmp):
    asked, who = [], {"operator": True, "new": False}

    def fake(q, out=None, say=None, most=video.MAX_FRAMES):
        n = int(q["b"][0]) - int(q["a"][0]) + 1
        asked.append(most)
        if most is not None and n > most:
            raise video.VideoError("%d frames: at most %d" % (n, most))
        if out is None:
            return {"first": 0, "last": n - 1, "frames": n, "width": 64, "height": 48}
        say(n, n)
        with open(out, "wb") as f:
            f.write(b"\0\0\0\x18ftypisom-video")
        return {"name": "night_x.mp4"}

    def zipped(q, out=None, tmpdir=None, say=None, most=5):
        asked.append(most)
        if out is None:
            return {"frames": 3, "bytes": 30}
        say(3, 3)
        out.write(b"PK-zip")
        return {"name": "night_x.zip"}
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(path, h=None):
        try:
            r = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/api/replay/%s" % (srv.server_address[1], path), headers=h if h is not None else {"X-MeteorLink": "1"}), timeout=20)
        except urllib.error.HTTPError as e:
            r = e
        return r.code, r.headers, r.read()
    J = lambda path: json.loads(get(path)[2])
    with mock.patch.object(web, "replay_video", fake), mock.patch.object(web, "replay_extract", zipped), mock.patch.object(web.Handler, "identify", lambda self: who):
        for kind, start, ctype in (("video", b"\0\0\0\x18ftyp", "video/mp4"), ("zip", b"PK", "application/zip")):
            i = J("make?kind=%s&folder=/n&a=0&b=5" % kind)["id"]
            until(lambda: J("making?id=" + i)["state"] == "made")
            code, h, body = get("made?id=" + i)
            check("a %s: asked, made, downloaded under its name" % kind, code == 200 and body.startswith(start) and h["Content-Type"] == ctype and "night_x." in h["Content-Disposition"], (code, body[:20]))
            check("... and a second time, then let go", get("made?id=" + i)[0] == 200 and J("unmake?id=" + i)["ok"] and get("made?id=" + i)[0] == 404)
        c = J("video.mp4?folder=/n&a=0&b=99999&check=1")
        check("an operator, or open mode: no limit, and about how large, how long, whether there is room", c["frames"] == 100000 and c["bytes"] > 0 and c["seconds"] > 0 and c["room"] is True and asked[-1] is None, c)
        code, _, b = get("make?kind=video&folder=/n&a=0&b=99999")
        check("... such a video has a turn of its own: it does not hold the others", code == 200 and until(lambda: J("making?id=" + json.loads(b)["id"])["state"] == "made"))
        with web.LONG_LOCK:
            i, k = J("make?kind=video&folder=/n&a=0&b=99999")["id"], J("make?kind=video&folder=/n&a=0&b=9")["id"]
            check("... a short one is made while a long one is", until(lambda: J("making?id=" + k)["state"] == "made") and J("making?id=" + i)["state"] == "waiting")
            get("unmake?id=" + i)
        check("a ZIP has no limit for an operator either", get("make?kind=zip&folder=/n&a=0&b=5")[0] == 200 and asked[-1] is None)
        long = lambda q, i: dict(i, quality="h265_12_high", speed="superfast", seconds=5000, packed=10, piece=10)
        with mock.patch.object(web, "coded_about", long), web.LONG_ZIP_LOCK:
            i = J("make?kind=zip&fmt=mkv&folder=/n&a=0&b=5")["id"]
            with mock.patch.object(web, "coded_about", lambda q, i: i):
                k = J("make?kind=zip&folder=/n&a=0&b=5")["id"]
                check("a ZIP that takes hours does not hold the others", until(lambda: J("making?id=" + k)["state"] == "made") and J("making?id=" + i)["state"] == "waiting")
            get("unmake?id=" + i)
        who["operator"] = False
        check("... and the one of before for an observer", get("make?kind=zip&folder=/n&a=0&b=5")[0] == 200 and asked[-1] == web.EXTRACT_MAX_BYTES)
        check("an observer: one minute at most, asked or only checked (400)", get("make?kind=video&folder=/n&a=0&b=99999")[0] == 400 and get("video.mp4?folder=/n&a=0&b=99999&check=1")[0] == 400
              and get("make?kind=video&folder=/n&a=0&b=99")[0] == 200)
        with mock.patch.object(making, "free", lambda *a: making.ROOM + 10):
            code, _, b = get("make?kind=video&folder=/n&a=0&b=99")
            check("no room for it: refused before it begins (507), and told when it is checked", code == 507 and b"room" in b and J("video.mp4?folder=/n&a=0&b=99&check=1")["room"] is False)
        check("refused: another site (403), no kind (400), an id of nobody (404)", get("make?kind=video&folder=/n&a=0&b=9", {"Sec-Fetch-Site": "cross-site", "X-MeteorLink": "1"})[0] == 403
              and get("make?kind=video&folder=/n&a=0&b=9", {})[0] == 403
              and get("make?folder=/n&a=0&b=9")[0] == 400 and get("made?id=../../etc")[0] == 404 and J("making?id=../x") == {"state": "unknown"})
    srv.shutdown()
    srv.server_close()


def main():
    tmp = tempfile.mkdtemp(prefix="ml-making-")
    try:
        with mock.patch.object(making, "STATE_DIR", tmp), mock.patch.object(web, "STATE_DIR", tmp):
            test_jobs()
            test_nights(tmp)
            test_routes(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
