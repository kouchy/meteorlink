#!/usr/bin/env python3
"""Tests of the reader of video files (meteorlink/recording/formats/video.py): two small videos made by ffmpeg (a known
pattern in each frame), read back frame by frame, with their times; the viewer of the catalog on such a dataset.
Skipped (said) when ffmpeg is not installed. Plain python3, no pytest; files in a temporary folder.

    python3 dev/test_formats_video.py
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from meteorlink.recording import formats                # noqa: E402
from meteorlink.recording.formats import video          # noqa: E402

FAILS = []
N = [0]
W, H, FPS = 64, 48, 25


def check(what, ok, detail=""):
    N[0] += 1
    if not ok:
        FAILS.append(what)
        print("FAIL", what, detail)


def frame_value(k):
    return (k * 7) % 200 + 20   # the gray of frame k: each frame its own, far from its neighbours


def make(path, frames, codec, creation=None, rate=str(FPS)):
    """A video of `frames` frames, each one flat gray at frame_value(k) with a white square moving: lossless codecs
    give the values back exactly."""
    raw = bytearray()
    for k in range(frames):
        img = bytearray([frame_value(k)]) * (W * H)
        x = (k * 2) % (W - 4)
        for y in range(10, 14):
            img[y * W + x:y * W + x + 4] = b"\xff" * 4
        raw += img
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "%dx%d" % (W, H), "-r", rate, "-i", "-"]
    cmd += codec
    if creation:
        cmd += ["-metadata", "creation_time=" + creation]
    cmd.append(path)
    subprocess.run(cmd, input=bytes(raw), check=True)


def tree(folder):
    h = hashlib.sha256()
    for n in sorted(os.listdir(folder)):
        p = os.path.join(folder, n)
        h.update(n.encode() + open(p, "rb").read() + str(os.stat(p).st_mtime_ns).encode())
    return h.hexdigest()


def get(base, path):
    import urllib.error
    import urllib.request
    try:
        r = urllib.request.urlopen(base + path, timeout=30)
    except urllib.error.HTTPError as e:
        r = e
    return r.code if hasattr(r, "code") else r.status, dict(r.headers), r.read()


def site(tmp, folder, before):
    from http.server import ThreadingHTTPServer
    from meteorlink.catalog import web
    cat = os.path.join(tmp, "catalog")
    os.makedirs(os.path.join(cat, "datasets"))
    with open(os.path.join(cat, "catalog.toml"), "w") as f:
        f.write('title = "Video test"\ndata_roots = ["%s"]\nsummary = "x"\n' % os.path.join(tmp, "data"))
    with open(os.path.join(cat, "datasets", "cam-v.toml"), "w") as f:
        f.write('title = "A camera of videos"\nformat = "video"\npath = "."\nplatform = "ground"\nlicense = "CC-BY-4.0"\nowners = ["tests"]\n'
                '[[sessions]]\nid = "n1"\npath = "%s"\n' % os.path.basename(folder))
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    r0 = subprocess.run([sys.executable, os.path.join(root, "catalog.py"), "fingerprint", cat], capture_output=True, text=True)
    check("site: catalog.py fingerprint reads the videos", r0.returncode == 0, r0.stdout + r0.stderr)
    r = subprocess.run([sys.executable, os.path.join(root, "catalog.py"), "index", cat], capture_output=True, text=True)
    check("site: catalog.py index reads the videos", r.returncode == 0 and "cam-v/n1: 80 frames" in r.stdout, r.stdout + r.stderr)
    web.prepare(cat)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        d = json.loads(get(base, "/api/dataset?id=cam-v")[2])
        check("site: the dataset of videos, a viewer, no extract", d["viewer"] is True and d["extract"] is False and d["reader"]["name"] == "video"
              and d["sessions"][0]["frames"] == 80, d)
        m = json.loads(get(base, "/api/manifest?d=cam-v&fmt=json")[2])
        check("site: the manifest lists its video files", sorted(x["path"] for x in m["files"]) == ["cam-v/n1/a_20261213_210000.mkv", "cam-v/n1/b.mp4"], m)
        code, _, body = get(base, "/f/cam-v/n1/b.mp4")
        check("site: a video file is served as it is", code == 200 and body == open(os.path.join(folder, "b.mp4"), "rb").read())
        check("site: a name that is not one of its files is not served", get(base, "/f/cam-v/n1/..%2Fb.mp4")[0] == 404
              and get(base, "/f/cam-v/n1/notes.txt")[0] == 404)
        code, _, body = get(base, "/api/thumb.png?d=cam-v")
        check("site: its thumbnail, from its middle frame", code == 200 and body[:8] == b"\x89PNG\r\n\x1a\n", (code, body[:60]))
        code, _, body = get(base, "/api/session?d=cam-v&s=n1")
        ses = json.loads(body) if code == 200 else {}
        check("viewer: the session, its files as segments, no tracks", code == 200 and ses["total"] == 80 and ses["fmt"] == "Mono8"
              and ses["detected"] == [] and len(ses["bands"]) >= 1, (code, body[:300]))
        code, _, body = get(base, "/api/replay/frame.png?d=cam-v&s=n1&g=55")
        check("viewer: a frame of a video, as a PNG", code == 200 and body[:8] == b"\x89PNG\r\n\x1a\n", (code, body[:80]))
        from meteorlink.recording import review as rv
        n = rv.get_night(folder)
        s = video.Session(folder)
        check("viewer: the frame the page gets is that of the reader", n.frame(55)[0] == s.frame(55) and abs(n.frame(55)[1]["utc"] - s.time_of(55)) < 1e-6)
        check("viewer: the exact time of a frame is that frame", n.g_from_utc(s.time_of(55)) == 55)
        from meteorlink.recording import video as vd
        if vd.available():
            code, _, body = get(base, "/api/video.mp4?d=cam-v&s=n1&a=0&b=30&check=1")
            check("viewer: a video of its frames can be made", code == 200 and json.loads(body)["frames"] == 31, (code, body))
        code, _, body = get(base, "/api/extract?d=cam-v&s=n1&a=0&b=3&check=1")
        check("site: no extract of its frames (400): its files are the data", code == 400, (code, body))
        check("site: the video files are never written", tree(folder) == before)
    finally:
        srv.shutdown()


def main():
    if not all(video.tools()):
        print("ffmpeg / ffprobe not installed: the reader of videos is not tested")
        return 0
    tmp = tempfile.mkdtemp()
    try:
        folder = os.path.join(tmp, "data", "cam1")
        os.makedirs(folder)
        # a: lossless (FFV1), its time in its name; b: lossless H.264 (qp 0), its time in its metadata, 2 s after a ends
        make(os.path.join(folder, "a_20261213_210000.mkv"), 30, ["-c:v", "ffv1", "-pix_fmt", "gray"])
        make(os.path.join(folder, "b.mp4"), 50, ["-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", "-g", "10"], creation="2026-12-13T21:00:03Z")
        with open(os.path.join(folder, "notes.txt"), "w") as f:
            f.write("not a video\n")
        for nm in os.listdir(folder):
            os.utime(os.path.join(folder, nm), (time.time() - 3600,) * 2)
        before = tree(folder)
        check("a folder of videos is recognised as such", formats.probe(folder) == "video", formats.probe(folder))
        s = formats.open_session(folder)
        t0 = 1797195600.0   # 2026-12-13 21:00:00 UTC
        check("its frames, its size, 8 bits", (s.frames, s.width, s.height, s.bit_depth, s.pixel_format, s.fps) == (80, W, H, 8, "Mono8", FPS),
              (s.frames, s.width, s.height, s.fps))
        check("its files in time order: the time of the name, then that of the metadata",
              [x.name for x in s.vids] == ["a_20261213_210000.mkv", "b.mp4"] and abs(s.start_utc - t0) < 1e-6
              and abs(s.time_of(30) - (t0 + 3)) < 1e-6 and s.time_from == ["creation_time", "name"], (s.start_utc, s.time_of(30), s.time_from))
        check("the frame at a time", s.index_at(t0 + 3 + 10 / FPS) == 40 and s.index_at(t0 + 10 / FPS) == 10 and s.index_at(t0 - 9) == 0)
        ok = all(s.frame(g)[0] == frame_value(g) for g in range(30))   # FFV1: exact
        check("the frames of a lossless file are those written, in order", ok, [s.frame(g)[0] for g in range(5)])
        got = [s.frame(30 + k)[0] for k in range(50)]
        check("the frames of an H.264 file, in order (within the rounding of its colour space)",
              all(abs(got[k] - frame_value(k)) <= 3 for k in range(50)), got[:12])
        f = s.frame(37)
        x = (7 * 2) % (W - 4)
        check("a frame read alone after a seek is the right one (the white square at its place)", f[11 * W + x + 1] > 240 and f[11 * W + x + 8] < 240)
        check("a frame read again comes from memory, the same", s.frame(37) == f)
        p = s.pixels(5)
        check("pixels: 16-bit values of the frame", int(p[0][0]) == frame_value(5))
        try:
            s.frame(80)
            check("a frame out of the session is an IndexError", False)
        except IndexError:
            check("a frame out of the session is an IndexError", True)
        check("its files, the videos only", [n for n, _ in s.files()] == ["a_20261213_210000.mkv", "b.mp4"])
        ch = s.chunks()
        check("one piece per file", [(c[0], c[1], c[2]) for c in ch] == [("a_20261213_210000.mkv", 0, 30), ("b.mp4", 30, 50)], ch)
        fr = list(s.chunk_frames("a_20261213_210000.mkv"))
        check("the frames of a piece, with their times (the fingerprint)", len(fr) == 30 and fr[3][1][0] == frame_value(3) and abs(fr[3][0] - (t0 + 3 / FPS)) < 1e-6)
        check("a date in a name", video.name_time("cam_2025-12-13T21-30-15.mp4") == 1765661415.0 and video.name_time("x.mp4") is None
              and video.name_time("19991313_000000.avi") is None)
        bad = os.path.join(tmp, "bad")
        os.makedirs(bad)
        with open(os.path.join(bad, "broken.mp4"), "wb") as fo:
            fo.write(b"not a video at all")
        try:
            video.Session(bad)
            check("a folder of unreadable videos is a ValueError, said", False)
        except ValueError as e:
            check("a folder of unreadable videos is a ValueError, said", "no readable video file" in str(e), e)
        dash = os.path.join(tmp, "-dash")
        os.makedirs(dash)
        os.link(os.path.join(folder, "b.mp4"), os.path.join(dash, "-i.mp4"))
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            sd = video.Session("-dash")
            check("a name starting with '-' is read as a file, never as an option", sd.frames == 50 and sd.frame(0)[0] == s.frame(30)[0])
        finally:
            os.chdir(cwd)
        from meteorlink.recording import rmsnight
        check("the viewer takes it for a folder of videos", rmsnight.is_video(folder) and not rmsnight.is_rms(folder))
        # files without an index (transport streams, bare streams): ffmpeg's seek lands on the wrong frame there, the
        # reader decodes from the start: every frame asked is that frame, going forward, jumping and going back
        for name, codec, rate in (("m2.ts", ["-c:v", "mpeg2video", "-q:v", "1", "-g", "12", "-bf", "2"], "25"),
                                  ("h.ts", ["-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", "-g", "10"], "30000/1001"),
                                  ("raw.h264", ["-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", "-g", "10", "-f", "h264"], "25")):
            d2 = os.path.join(tmp, "noindex_" + name.replace(".", "_"))
            os.makedirs(d2)
            make(os.path.join(d2, name), 150, codec, rate=rate)
            sv = video.Session(d2)
            order = [0, 1, 33, 34, 70, 140, 149, 5, 64, 100, 31]   # forward, a jump, its end, back, again
            bad = [(g, sv.frame(g)[0]) for g in order if abs(sv.frame(g)[0] - frame_value(g)) > 4]
            sv.vids[0].close()
            check("no index (%s): the frame asked is that frame, forward, jumping and back" % name, sv.frames == 150 and not bad, (sv.frames, bad))
        # an ffmpeg that gives nothing more: the read ends at the deadline (the process is killed), it does not wait for ever
        hung = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdout=subprocess.PIPE)
        t0 = time.monotonic()
        try:
            sv.vids[0]._read(hung, 1, time.monotonic() + 0.4)
            said = ""
        except ValueError as e:
            said = str(e)
        took = time.monotonic() - t0
        hung.kill(), hung.wait(), hung.stdout.close()
        check("a decoder that gives nothing is given up at the deadline", "took too long" in said and took < 5, (said, took))
        site(tmp, folder, before)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
