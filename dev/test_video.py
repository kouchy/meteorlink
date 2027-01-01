#!/usr/bin/env python3
"""Tests of the videos of frames (meteorlink/recording/video.py). Plain python3, no pytest; the videos are written in a
temporary folder, then read back with ffprobe. Without ffmpeg only the checks of the settings run.

    python3 dev/test_video.py
"""

import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from meteorlink.recording import video   # noqa: E402

FAILS = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    if not ok:
        FAILS.append(what)
        print("FAIL", what, detail)


class FakeNight:
    """A Mono8 night of 100 frames of 101 x 75 (odd sizes on purpose): a bright point moving right on a gray sky."""

    def __init__(self, w=101, h=75, n=100, fmt="Mono8"):
        self.w, self.h, self.total, self.fmt = w, h, n, fmt
        self.segs = [types.SimpleNamespace(fps=25.0)]
        self.read = []

    def frame(self, g):
        self.read.append(g)
        px = bytearray([20 + (i % 7) for i in range(self.w * self.h)])
        x = g % self.w
        for dy in range(3):
            for dx in range(3):
                if x + dx < self.w:
                    px[(30 + dy) * self.w + x + dx] = 250
        return bytes(px), {"w": self.w, "h": self.h, "fmt": self.fmt, "utc": 1e9 + g / 25.0}


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                          "stream=codec_name,width,height,nb_read_frames,r_frame_rate:format_tags=title,comment",
                          "-of", "json", path], capture_output=True, text=True, timeout=60).stdout
    return json.loads(out)


def test_settings():
    s = video.settings({})
    check("default settings: the image as shown, whole, at its speed", s == {"gain": 0, "black": 0.0, "white": 255.0, "auto": True,
          "stretch": "linear", "scale": 1, "speed": 1.0, "crop": None}, s)
    s = video.settings({"gain": ["2"], "auto": ["0"], "black": ["10"], "white": ["90"], "stretch": ["sqrt"], "scale": ["2"],
                        "x": ["4"], "y": ["6"], "w": ["40"], "h": ["30"], "speed": ["0.25"]})
    check("settings of the page taken", s["gain"] == 2 and not s["auto"] and s["crop"] == [4, 6, 40, 30] and s["speed"] == 0.25)
    for what, q in [("gain 5", {"gain": ["5"]}), ("a curve unknown", {"stretch": ["cube"]}), ("a reduction of 9", {"scale": ["9"]}),
                    ("speed 2", {"speed": ["2"]}), ("not a number", {"black": ["x"]}), ("half a crop", {"x": ["1"], "y": ["1"]}),
                    ("nan", {"speed": ["nan"]})]:
        try:
            video.settings(q)
            check("refused: " + what, False)
        except video.VideoError:
            check("refused: " + what, True)


def test_plan():
    n = FakeNight()
    s = video.settings({})
    check("the frames asked, within the night; even sizes", video.plan(n, -5, 10, s)[:4] == (0, 10, 100, 74))
    check("a crop, reduced", video.plan(n, 0, 9, video.settings({"x": ["10"], "y": ["10"], "w": ["41"], "h": ["33"], "scale": ["2"]}))[2:4] == (20, 16))
    for what, a, b, q in [("no frame", 50, 40, {}), ("too many frames", 0, video.MAX_FRAMES + 5, {}),
                          ("a crop outside", 0, 5, {"x": ["90"], "y": ["0"], "w": ["20"], "h": ["20"]}),
                          ("too small", 0, 5, {"x": ["0"], "y": ["0"], "w": ["20"], "h": ["20"], "scale": ["2"]})]:
        try:
            video.plan(FakeNight(n=100000) if what == "too many frames" else n, a, b, video.settings(q))
            check("plan refused: " + what, False)
        except video.VideoError:
            check("plan refused: " + what, True)


def test_make():
    if not video.available():
        print("(no ffmpeg: the videos are not made)")
        return
    tmp = tempfile.mkdtemp()
    try:
        n = FakeNight()
        out = os.path.join(tmp, "a.mp4")
        r = video.make(n, 10, 59, video.settings({}), out, {"title": "Test, frames 11 to 60", "comment": "first frame UTC\nnext line"})
        p = probe(out)
        st = p["streams"][0]
        check("an MP4 of the 50 frames, even sizes, at the speed of the night", int(st["nb_read_frames"]) == 50 and (st["width"], st["height"]) == (100, 74)
              and st["r_frame_rate"] == "25/1" and r["frames"] == 50 and r["bytes"] == os.path.getsize(out), (p, r))
        check("H.264 when ffmpeg has it", st["codec_name"] == ("h264" if r["codec"] == "libx264" else "mpeg4"), st)
        if video.hevc():
            h = video.make(FakeNight(), 10, 59, video.settings({}), os.path.join(tmp, "h.mp4"), h265=True)
            sh = probe(os.path.join(tmp, "h.mp4"))["streams"][0]
            check("... or H.265, asked", sh["codec_name"] == "hevc" and h["codec"] == "libx265" and int(sh["nb_read_frames"]) == 50, sh)
        check("what it is, in its metadata (one line each)", p["format"]["tags"].get("title") == "Test, frames 11 to 60"
              and p["format"]["tags"].get("comment") == "first frame UTC next line", p.get("format"))
        check("the levels are those of the middle frame, for every frame", n.read[1] == 34 and r["black"] < r["white"], (n.read[:2], r))
        out2 = os.path.join(tmp, "b.mp4")
        r = video.make(FakeNight(), 0, 24, video.settings({"x": ["10"], "y": ["20"], "w": ["51"], "h": ["41"], "scale": ["2"], "speed": ["0.5"]}), out2)
        st = probe(out2)["streams"][0]
        check("cropped, reduced, slowed", (st["width"], st["height"]) == (24, 20) and st["r_frame_rate"] == "25/2" and int(st["nb_read_frames"]) == 25, st)
        # a frame the video reads back: the moving point is where it was (decoded with ffmpeg, gray)
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-vf", "select=eq(n\\,20)", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                             capture_output=True, timeout=60).stdout
        row = raw[31 * 100:32 * 100]
        check("the image is the frame: the point of frame 30 at x 30", len(raw) == 100 * 74 and max(range(100), key=lambda i: row[i]) in (30, 31, 32), max(row) if row else None)
        # ffmpeg that fails: the reason is said
        old = video.ffmpeg
        video.ffmpeg = lambda: "/usr/bin/false"
        video._ENC["/usr/bin/false"] = "libx264"
        try:
            video.make(FakeNight(), 0, 5, video.settings({}), os.path.join(tmp, "c.mp4"))
            check("an ffmpeg that fails: an error", False)
        except RuntimeError as e:
            check("an ffmpeg that fails: an error", "ffmpeg ended" in str(e), e)
        finally:
            video.ffmpeg = old
        video.ffmpeg, saved = (lambda: None), video.ffmpeg
        try:
            video.make(FakeNight(), 0, 5, video.settings({}), os.path.join(tmp, "d.mp4"))
            check("no ffmpeg: no video, said", False)
        except video.VideoError as e:
            check("no ffmpeg: no video, said", "ffmpeg" in str(e))
        finally:
            video.ffmpeg = saved
    finally:
        shutil.rmtree(tmp)



def test_campaign_route():
    """/api/replay/video.mp4 of MeteorLink Campaign (meteorlink/web.py): the lock released and the file removed on
    every path, another site refused. The server of the field machine imports numpy (its sounds): skipped without."""
    try:
        importlib.import_module("numpy")
    except ImportError:
        print("  --    the route of MeteorLink Campaign: needs numpy, as its server")
        return
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer
    from meteorlink import web
    tmp = tempfile.mkdtemp()
    old = web.replay_video, web.STATE_DIR
    seen = {}

    def fake(q, out=None, say=None, most=None):
        if q.get("folder") == ["/not/allowed"]:
            raise ValueError("folder not allowed: /not/allowed")
        if out is None:
            return {"frames": 3, "width": 64, "height": 48}
        seen["path"] = out
        with open(out, "wb") as f:
            f.write(b"\0\0\0\x18ftypisom-video")
        return {"name": "night_x_1-3.mp4"}

    web.replay_video, web.STATE_DIR, web.VIDEO_WAIT_S = fake, tmp, 0.2
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d/api/replay/video.mp4?" % srv.server_address[1]

    def get(q, headers=None):
        try:
            r = urllib.request.urlopen(urllib.request.Request(base + q, headers=headers or {}), timeout=10)
        except urllib.error.HTTPError as e:
            r = e
        return r.code, r.read()

    try:
        code, body = get("folder=/n&a=0&b=2")
        end = time.time() + 5   # the server removes the file just after its last byte: the answer may be read before
        while os.path.exists(seen["path"]) and time.time() < end:
            time.sleep(0.01)
        check("campaign: the video sent, its file removed, the lock released", code == 200 and body.startswith(b"\0\0\0\x18ftyp")
              and not os.path.exists(seen["path"]) and not web.VIDEO_LOCK.locked(), (code, body[:20]))
        check("campaign: what it would be (check)", json.loads(get("folder=/n&a=0&b=2&check=1")[1])["frames"] == 3 and json.loads(get("folder=/n&a=0&b=2&check=1")[1])["bytes"] > 0)
        check("campaign: a night that is not allowed: 404, the lock released", get("folder=/not/allowed&a=0&b=2")[0] == 404 and not web.VIDEO_LOCK.locked())
        check("campaign: asked by a page of another site: 403", get("folder=/n&a=0&b=2", {"Sec-Fetch-Site": "cross-site"})[0] == 403)
        web.STATE_DIR = os.path.join(tmp, "gone")   # no room for the file (a disk full, a folder missing)
        check("campaign: no file can be made: 503, the lock released", get("folder=/n&a=0&b=2")[0] == 503 and not web.VIDEO_LOCK.locked())
        web.STATE_DIR = tmp
        stale = os.path.join(tmp, ".video-old.mp4")
        open(stale, "wb").close()
        os.utime(stale, (time.time() - 7200,) * 2)
        get("folder=/n&a=0&b=2")
        check("campaign: a video left by a server killed while sending is removed", not os.path.exists(stale))
        web.VIDEO_LOCK.acquire()
        try:
            check("campaign: one video made at a time (503)", get("folder=/n&a=0&b=2")[0] == 503)
        finally:
            web.VIDEO_LOCK.release()
    finally:
        srv.shutdown()
        web.replay_video, web.STATE_DIR = old
        shutil.rmtree(tmp)


if __name__ == "__main__":
    test_settings()
    test_plan()
    test_make()
    test_campaign_route()
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    sys.exit(1 if FAILS else 0)
