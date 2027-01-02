#!/usr/bin/env python3
"""The clips of the objects of a night (recording/clips.py), made when they are opened: the frames they hold, the cache they
are kept in, their route, and the list of the last meteors that Monitor asks. Needs ffmpeg (else skipped).

    python3 dev/test_clips.py
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_vidseg as tv  # noqa: E402
from test_vidseg import check  # noqa: E402
from meteorlink import web  # noqa: E402
from meteorlink.recording import clips, events, host, overlay, replay, review, vidseg, video  # noqa: E402


def files(root):
    return sorted((os.path.join(d, f), os.stat(os.path.join(d, f)).st_mtime_ns) for d, _, L in os.walk(root) for f in L)


def said(call):
    try:
        call()
        return ""
    except video.VideoError as e:
        return str(e)


def test_span(base):
    """Segments of 60 frames a minute apart: a stop of the recording between two of them."""
    cam = tv.Cam(os.path.join(base, "span"))
    for i in range(3):
        cam.seg(tv.T0 + 60 * i, 60, 60 * i)
    n = cam.night()
    S = lambda a, b: clips.span(n, n.look(), a, b)
    check("a second before and after", S(85, 90) == (60, 115), S(85, 90))
    check("... less at a stop of the recording, and at the ends of the night", (S(65, 70), S(110, 115), S(3, 5), S(170, 179)) == ((60, 95), (85, 119), (0, 30), (145, 179)),
          (S(65, 70), S(110, 115), S(3, 5), S(170, 179)))
    check("an object followed across a stop is not shown as if nothing was missing", "stopped" in said(lambda: S(55, 65)))
    check("frames that are not of this night", all("not in this night" in said(lambda: S(*x)) for x in ((-1, 5), (9, 3), (170, 180))))


def test_gone(base):
    """A night that kept its meteors only: a segment that is gone, but for the event that holds 20 of its frames."""
    cam = tv.Cam(os.path.join(base, "gone"))
    for i in range(2):
        cam.seg(tv.T0 + 1.6 * i, 40, 40 * i)   # (no stop between them)
    cam.launch(1)
    events.write(cam.p.events, 1, [(cam.segs[1][0], 10, 20)], about={"why": ["meteor"]}, frame_bytes=tv.FB)
    os.makedirs(os.path.dirname(cam.p.removed), exist_ok=True)
    cam.put(cam.p.removed, json.dumps({"segment": os.path.basename(cam.segs[1][0]), "frames": 40, "launch": 1, "first": 40, "last": 79}) + "\n", "a")
    os.remove(cam.segs[1][0])
    n = cam.night()
    S = lambda a, b: clips.span(n, n.look(), a, b)
    check("the clip stops where the frames were not kept", S(55, 60) == (50, 69), S(55, 60))
    check("... and an object that was not kept is said so", "not kept" in said(lambda: S(45, 48)) and "not kept" in said(lambda: S(66, 72)))


def test_look():
    C = clips.crop_of
    check("the part around an object: 4:3, 320 wide at least, inside the image", C([900, 600, 950, 620], 1920, 1200) == [765, 490, 320, 240]
          and C([0, 0, 10, 10], 1920, 1200)[:2] == [0, 0] and C([1919, 1199, 1900, 1190], 1920, 1200) == [1600, 960, 320, 240], C([900, 600, 950, 620], 1920, 1200))
    check("... with a margin typed: that many pixels on the four sides, no more", C([900, 600, 950, 620], 1920, 1200, 30) == [870, 570, 110, 80] and C([950, 620, 900, 600], 1920, 1200, 30) == [870, 570, 110, 80])
    check("... cut at the sides of the image, 32 pixels at least", C([10, 5, 40, 9], 1920, 1200, 100) == [0, 0, 140, 109] and C([500, 500, 500, 500], 1920, 1200, 0) == [484, 484, 32, 32]
          and C([1919, 1199, 1919, 1199], 1920, 1200, 0) == [1888, 1168, 32, 32])
    odd = [(W, H, b, m, C(b, W, H, m)) for W, H in ((1920, 1200), (64, 48)) for b in ([0, 0, W, H], [-500, 5, 9999, 9], [W - 1, 1, W, H], [9999, 9999, 9999, 9999]) for m in (0, 7, 2000)
           if not (lambda c: c[0] >= 0 and c[1] >= 0 and c[2] >= 32 and c[3] >= 32 and c[0] + c[2] <= W and c[1] + c[3] <= H)(C(b, W, H, m))]
    check("... always", not odd, odd)
    ask = {"part": ["object"], "box": ["900,600,950,620"]}
    check("... asked of a clip; what is not a margin is refused", clips.settings(dict(ask, margin=["30"]), 1920, 1200)[0]["crop"] == [870, 570, 110, 80]
          and clips.settings(dict(ask, margin=[""]), 1920, 1200)[0]["crop"] == [765, 490, 320, 240]
          and all("margin" in said(lambda: clips.settings(dict(ask, margin=[v]), 1920, 1200)) for v in ("-5", "x", "2001", "1e3", "99999999")))
    s = clips.settings({"part": ["object"], "box": ["100,500,3500,501"], "margin": ["0"]}, 4096, 3000)[0]
    check("... a long and thin part is not reduced under 16 pixels", s["crop"][2] == 3400 and s["crop"][3] // s["scale"] >= 16, s)
    bad = [(W, H, b, C(b, W, H)) for W, H in ((1920, 1200), (64, 48), (2048, 1536), (640, 2000)) for b in ([0, 0, W, H], [W, 0, 0, H], [-500, 5, 9999, 9], [W / 2, 1, W / 2, H])
           if not (lambda c: c[0] >= 0 and c[1] >= 0 and c[2] > 15 and c[3] > 15 and c[0] + c[2] <= W and c[1] + c[3] <= H)(C(b, W, H))]
    check("... always", not bad, bad)
    s, ov = clips.settings({}, 1920, 1200)
    check("the whole image, reduced, nothing drawn", s["scale"] == 2 and s["crop"] is None and not ov and clips.settings({}, 2048, 1536)[0]["scale"] == 3)
    check("what is not one is refused", all(said(lambda: clips.settings(q, 1920, 1200)) for q in (
        {"part": ["half"]}, {"part": ["object"]}, {"part": ["object"], "box": ["1,2,3"]}, {"part": ["object"], "box": ["1,2,nan,4"]}, {"part": ["object"], "box": ["1,2,3,inf"]})))


def test_cache(base):
    d = os.path.join(base, "cache")
    os.makedirs(d)
    now = time.time()
    for i in range(6):
        with open(os.path.join(d, "%d.mp4" % i), "wb") as f:
            f.write(b"x" * 100)
        os.utime(f.name, (now - 100 + i,) * 2)
    for name, age in (("a.tmp.mp4", 10), ("b.tmp.mp4", 9999)):
        with open(os.path.join(d, name), "wb") as f:
            f.write(b"x" * 900)
        os.utime(f.name, (now - age,) * 2)
    check("a clip played goes to the front", clips.played(os.path.join(d, "0.mp4")) and not clips.played(os.path.join(d, "9.mp4")))
    clips.trim(d, 4, 10 ** 6)
    check("the clips played last are kept; one being made too, not what a killed server left", sorted(os.listdir(d)) == ["0.mp4", "3.mp4", "4.mp4", "5.mp4", "a.tmp.mp4"], sorted(os.listdir(d)))
    clips.trim(d, 4, 250)
    check("... bounded by their bytes", sorted(os.listdir(d)) == ["0.mp4", "5.mp4", "a.tmp.mp4"], sorted(os.listdir(d)))


def test_route(base):
    cam = tv.Cam(os.path.join(base, "route"))
    for i in range(3):
        cam.seg(tv.T0 + 60 * i, 60, 60 * i)
    tv.encoded(cam.segs[1][0], "high")   # one of them kept in a video
    vidseg.forget()
    n = cam.night()
    before = files(cam.folder)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(path, h=None, **q):
        url = "http://127.0.0.1:%d/api/replay/%s?%s" % (srv.server_address[1], path, urllib.parse.urlencode(dict({"folder": cam.folder}, **q)))
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers=h or {}), timeout=60)
        except urllib.error.HTTPError as e:
            r = e
        return r.code, r.headers, r.read()

    made = []
    real = video.make

    def counted(*a, **k):
        made.append(a[1:3])
        return real(*a, **k)
    try:
        with mock.patch.object(video, "make", counted):
            code, hdr, body = get("clip.mp4", g0=20, g1=30)
            check("a clip: an MP4 to play", code == 200 and body[4:8] == b"ftyp" and hdr["Content-Type"] == "video/mp4" and hdr["Content-Disposition"].startswith("inline"), (code, body[:200]))
            check("... of the object and a second on each side", made == [(0, 55)], made)
            again = get("clip.mp4", g0=20, g1=30, gen=n.idx.gen(), dl=1)
            check("... made once; as a file when it is asked", again[2] == body and len(made) == 1 and "clip_" in again[1]["Content-Disposition"] and again[1]["Content-Disposition"].startswith("attachment"))
            part = get("clip.mp4", {"Range": "bytes=0-99"}, g0=20, g1=30)
            check("... by parts, as Safari asks", part[0] == 206 and part[2] == body[:100])
            out = []
            T = [threading.Thread(target=lambda: out.append(get("clip.mp4", g0=70, g1=75)[2])) for _ in range(3)]
            [t.start() for t in T]
            [t.join() for t in T]
            check("asked three times at once: made once, of a segment kept in a video too", len(out) == 3 and len(set(out)) == 1 and out[0][4:8] == b"ftyp" and made[1:] == [(60, 100)], made)
            check("another look is another clip", get("clip.mp4", g0=20, g1=30, part="object", box="5,6,20,9")[0] == 200 and len(made) == 3, made)
            if overlay.available():
                check("... as is one that is drawn on", get("clip.mp4", g0=20, g1=30, ov="time")[0] == 200 and len(made) == 4)
            bad = [get("clip.mp4", **q) for q in ({"g0": 55, "g1": 65}, {"g0": "x", "g1": 3}, {"g0": 20, "g1": 30, "gen": "0-0-0-0"}, {"g0": 20, "g1": 30, "ov": "secret"}, {"g0": 20, "g1": 500})]
            check("refused, with why (400)", all(c == 400 and json.loads(b)["error"] for c, _, b in bad), [(c, b[:120]) for c, _, b in bad])
            check("a folder that is no night of this machine (404)", get("clip.mp4", folder=base + "/../x", g0=1, g1=2)[0] == 404)
            check("a page of another site cannot have one made (403)", get("clip.mp4", {"Sec-Fetch-Site": "cross-site"}, g0=41, g1=42)[0] == 403)
        with mock.patch.object(video, "make", side_effect=RuntimeError("ffmpeg ended with 1")):
            code, _, body = get("clip.mp4", g0=33, g1=35)
            check("ffmpeg fails: said (503), nothing of it is kept, the next one can be made", code == 503 and b"ffmpeg" in body and not [f for f in os.listdir(review.CLIP_CACHE()) if "tmp" in f]
                  and not web.VIDEO_LOCK.locked() and get("clip.mp4", g0=20, g1=30)[0] == 200, (code, body))
        held = [web.VIDEO_WAIT.acquire(blocking=False) for _ in range(4)]
        check("too many at once: told to come back, and what is made is still played", all(held) and get("clip.mp4", g0=34, g1=35)[0] == 503 and get("clip.mp4", g0=20, g1=30)[0] == 200)
        [web.VIDEO_WAIT.release() for _ in held]
        tracks = [dict(t, launch="L", run=1, tid=k, xbeg=1, ybeg=2, xend=3, yend=4) for k, t in enumerate((
            {"type": "meteor", "gbeg": 20, "gend": 30}, {"type": "star", "gbeg": 0, "gend": 170}, {"type": "meteor", "gbeg": 130, "gend": 135}, {"type": "meteor", "gbeg": 70, "gend": 75}))]
        with mock.patch.object(replay, "detections", lambda *a, **k: tracks):
            review.DET_CACHE.clear()
            j = json.loads(get("latest", n=2)[2])
        check("the last meteors, the newest first, their time and the state they are numbered in", [t["tid"] for t in j["meteors"]] == [2, 3] and j["gen"] == n.idx.gen()
              and abs(j["meteors"][0]["utc"] - n.frame_utc(*n.locate(130)[1:])) < 1e-6, j)
        real_info = review.replay_info

        def grown(q):   # the night gets a segment between the list and the times
            j = real_info(q)
            cam.seg(tv.T0 + 180, 10, 180)
            review.get_night(cam.folder).refresh(max_age=0)
            return j
        with mock.patch.object(replay, "detections", lambda *a, **k: tracks), mock.patch.object(review, "replay_info", grown):
            j = json.loads(get("latest", n=2)[2])
        check("... of a night that grew while they were read", len(j["meteors"]) == 2 and j["moved"] is False and json.loads(get("latest", gen="0-0")[2])["moved"] is True and j["gen"] != review.get_night(cam.folder).idx.gen(), j)
        before = files(cam.folder)
        review.DET_CACHE.clear()
        check("... of a night without any", json.loads(get("latest")[2])["meteors"] == [])
        check("... of no night (404)", get("latest", folder="/nowhere")[0] == 404)
        check("nothing was written in the night", files(cam.folder) == before)
    finally:
        srv.shutdown()
        srv.server_close()


def main():
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="ml-clips-"))
    kept, gt_dir = host.host(), review.GT_DIR
    try:
        host.set_host(tv.Nights(tmp))   # (nothing of this machine is read nor written)
        review.GT_DIR = os.path.join(tmp, "state", "ground_truth")
        replay.set_traj_dir(replay.TRAJ_IN_RUN, os.path.join(tmp, "state", "traj_cache"))
        os.makedirs(os.path.join(tmp, "state"), exist_ok=True)
        with mock.patch.object(review, "STATE_DIR", os.path.join(tmp, "state")), mock.patch.object(web, "STATE_DIR", os.path.join(tmp, "state")):
            test_span(tmp)
            test_gone(tmp)
            test_look()
            test_cache(tmp)
            if video.available():
                test_route(tmp)
            else:
                print("SKIPPED: the clips themselves (no ffmpeg)")
    finally:
        host.set_host(kept)
        review.GT_DIR = gt_dir
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d checks, %d failed" % (tv.N[0], len(tv.FAILS)))
    return 1 if tv.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
