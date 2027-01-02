#!/usr/bin/env python3
"""Tests of the camera drivers (drivers/: the contract of docs/dev/camera-drivers.md). Plain python3, no pytest:

    python3 dev/test_drivers.py

Every driver runs as Campaign will run it: a separate process, its stderr appended to acquisition.log. Nothing
touches a camera:

  - the demo driver plays small videos made here by the real ffmpeg (its tests are skipped without ffmpeg);
  - the V4L2 driver runs against a fake /sys/class/video4linux and a fake /dev (folders of this test), a fake ffmpeg
    that writes gray frames, a fake ffprobe and a fake v4l2-ctl (Python scripts written here, named by the variables
    FFMPEG, FFPROBE, V4L2_CTL), so that it is tested on macOS too. A real webcam is not tested here.

  - the Basler driver runs a fake basler_acquire (a Python script that records its arguments and writes the
    files of a night) and reads a fake /sys/bus/usb/devices: what is checked is the translation of the contract into
    the options of the program, the signals passed on, the pruning of a preview, not the program itself;
  - the direct reader of the V4L2 driver (ioctl, mmap) runs in this process against a fake kernel (KERNEL of the
    driver replaced): the layouts of the structures and the numbers of the ioctls are checked against the values of
    linux/videodev2.h on 64 bits, not against a real device.

What is checked is what Campaign and the readers of MeteorLink rely on: the folders of layout 2, the segments (raw and
compressed) read back by the segments reader, the .csv, session_*.json, the status lines parsed by
meteorlink/campaign/acqlog.py, the FMDT stream and fmdt_index.csv, SIGTERM, SIGUSR1, the exit statuses, and that a
refused command writes no segment.
"""

import contextlib
import errno
import glob
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "drivers", "common"))
import mldriver                                        # noqa: E402
from meteorlink.campaign.acqlog import MSG_RE, STATUS_RE    # noqa: E402
from meteorlink.recording import formats                  # noqa: E402
from meteorlink.recording import segz                     # noqa: E402

DEMO = os.path.join(ROOT, "drivers", "demo", "meteorlink-demo")
V4L2 = os.path.join(ROOT, "drivers", "v4l2", "meteorlink-v4l2")
BASLER = os.path.join(ROOT, "drivers", "basler", "meteorlink-basler")
FFMPEG = shutil.which("ffmpeg")
W, H = 32, 24


def log_path(out):
    return os.path.join(out, "acquisition", "acquisition.log")


def run(cmd, out=None, env=None, timeout=60):
    """(exit status, stdout, stderr) of a driver command; stderr also appended to out/acquisition/acquisition.log, as
    the launcher does."""
    r = subprocess.run([sys.executable] + cmd, capture_output=True, text=True, timeout=timeout,
                       env=dict(os.environ, **(env or {})))
    if out and os.path.isdir(out):
        os.makedirs(os.path.dirname(log_path(out)), exist_ok=True)
        with open(log_path(out), "a") as f:
            f.write(r.stderr)
    return r.returncode, r.stdout, r.stderr


def start(cmd, out, env=None):
    """A driver running in the background, its stdout and stderr in out/acquisition/acquisition.log."""
    os.makedirs(os.path.dirname(log_path(out)), exist_ok=True)
    log = open(log_path(out), "ab")
    return subprocess.Popen([sys.executable] + cmd, stdout=log, stderr=subprocess.STDOUT,
                            env=dict(os.environ, **(env or {})))


def check_log(out):
    """Every line of acquisition.log is a status line or a message Campaign parses (or the summary block)."""
    status = 0
    with open(log_path(out)) as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.startswith("["):
                continue   # the summary block, as Campaign takes it
            if STATUS_RE.match(line):
                status += 1
            else:
                assert MSG_RE.match(line), "line not parsed by Campaign: %r" % line
    return status


def segments(out):
    """The session file of a night folder (layout 2), and [(segment path, frames, csv rows)]."""
    sess = glob.glob(os.path.join(out, "acquisition", "session_*.json"))
    assert len(sess) == 1, sess
    with open(sess[0]) as f:
        s = json.load(f)
    res = []
    for b in segz.list_segments(os.path.join(out, "recording")):
        with open(segz.csv_path(b)) as f:
            lines = f.read().splitlines()
        assert lines[0] == "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp", lines[0]
        if segz.is_compressed(b):
            n = segz.frame_count(b)
        else:
            assert os.path.getsize(b) % s["frame_bytes"] == 0
            n = os.path.getsize(b) // s["frame_bytes"]
        res.append((b, n, lines[1:]))
    assert not glob.glob(os.path.join(out, "seg_*")) and not glob.glob(os.path.join(out, "session_*")), "not layout 2"
    return s, res


def open_night(out):
    """The segments reader of MeteorLink on a night of layout 2, as Campaign and the Catalog read it."""
    assert formats.probe(out) == "meteorlink-segments", os.listdir(out)
    return formats.open_session(out)


def make_video(path, source, w=W, h=H, frames=10, rate=25):
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "%s=size=%dx%d:rate=%d" % (source, w, h, rate),
                    "-frames:v", str(frames), "-pix_fmt", "gray", "-c:v", "ffv1", path], check=True)


def decode(path):
    return subprocess.run([FFMPEG, "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                          capture_output=True, check=True).stdout


def playlist(tmp, name="p.toml", **kw):
    """Two videos of 10 frames (different patterns) and a playlist of them."""
    for v, src in (("a.mkv", "testsrc2"), ("b.mkv", "testsrc")):
        if not os.path.exists(os.path.join(tmp, v)):
            make_video(os.path.join(tmp, v), src)
    opts = dict(fps=50, loop=False, realtime=False)
    opts.update(kw)
    text = "".join("%s = %s\n" % (k, json.dumps(v)) for k, v in opts.items())
    text += '[[video]]\npath = "a.mkv"\n[[video]]\npath = "b.mkv"\n'
    path = os.path.join(tmp, name)
    with open(path, "w") as f:
        f.write(text)
    return path


def needs_ffmpeg():
    if not FFMPEG:
        return "SKIPPED: ffmpeg not installed"
    return None


# ------------------------------------------------------------------------------------------------------------------ #
# Manifests and settings
# ------------------------------------------------------------------------------------------------------------------ #

def test_manifests(tmp):
    found = sorted(d for d in os.listdir(os.path.join(ROOT, "drivers")) if os.path.isfile(os.path.join(ROOT, "drivers", d, "driver.toml")))
    assert {"demo", "v4l2", "basler"} <= set(found), found
    for d in found:   # every driver of the repository, the ones added later too
        m = mldriver.load_manifest(os.path.join(ROOT, "drivers", d, "driver.toml"))
        assert m["name"] == d and os.access(os.path.join(ROOT, "drivers", d, m["binary"]), os.X_OK)
        names = {s["name"] for s in m["settings"]}
        assert "pixel_format" in names
    m = mldriver.load_manifest(os.path.join(ROOT, "drivers", "v4l2", "driver.toml"))
    bad = json.loads(json.dumps(m))
    bad["rates"][0]["gb_per_hour"] = 50
    next(x for x in bad["settings"] if x["name"] == "width")["default"] = -5   # below its minimum
    bad["settings"] = [s for s in bad["settings"] if s["name"] != "pixel_format"]
    bad["kind"] = "events"
    bad["fmdt"] = "yes"
    next(x for x in bad["settings"] if x["name"] == "width")["files"] = ["*.pfs"]   # files: string settings only
    bad["save_file"] = "width"
    bad["ram_mb"] = 4
    bad["dedicated_core"] = "yes"
    p = mldriver.check_manifest(bad)
    for what in ("33.2 GB/h", "default of setting width", "pixel_format setting", "kind", "fmdt: true",
                 "setting width: files", "save_file:", "ram_mb:", "dedicated_core:"):
        assert any(what in x for x in p), (what, p)
    return "%d settings, %d checks (v4l2)" % (len(m["settings"]), len(m["checks"]))


def test_manifests_kept(tmp):
    """The status of the page asks the manifests each time: a driver.toml is read and checked again only when it
    changed, and each caller gets its own copy."""
    from unittest import mock
    from meteorlink.campaign import drivers
    from meteorlink.core import CFG
    for d in ("demo", "v4l2"):
        shutil.copytree(os.path.join(ROOT, "drivers", d), os.path.join(tmp, d))
    path, real, loads = os.path.join(tmp, "demo", "driver.toml"), drivers.lib().load_manifest, []
    with mock.patch.dict(CFG, drivers_dir=tmp), mock.patch.dict(drivers._MANIFESTS, clear=True), \
            mock.patch.object(drivers.lib(), "load_manifest", lambda p: (loads.append(os.path.basename(os.path.dirname(p))), real(p))[1]):
        first = drivers.manifests()
        assert sorted(first) == ["demo", "v4l2"] and sorted(loads) == ["demo", "v4l2"], (sorted(first), loads)
        for _ in range(20):
            again = drivers.manifests()
        assert again == first and len(loads) == 2, loads                       # not read again
        again["demo"]["manifest"]["settings"].clear()                            # what a caller changes stays its own
        assert drivers.manifests() == first and drivers.get("demo")["manifest"]["settings"]
        text = open(path).read()
        with open(path, "w") as f:                                               # the file changes: read again
            f.write(text.replace('name = "demo"', 'name = "demo"\n# a comment', 1))
        assert drivers.manifests() == first and loads.count("demo") == 2, loads
        with open(path, "w") as f:                                               # a wrong one: listed with its error
            f.write(text.replace('name = "demo"', 'name = "demo', 1) + "\n")
        bad = drivers.manifests()
        assert bad["demo"]["manifest"] is None and bad["demo"]["error"] and loads.count("demo") == 3, (bad["demo"], loads)
        assert drivers.manifests() == bad and loads.count("demo") == 4          # an error is not kept: read again each time
        with open(path, "w") as f:                                               # mended: used again
            f.write(text + "\n")
        assert drivers.manifests()["demo"]["manifest"] == first["demo"]["manifest"] and loads.count("demo") == 5
        # a file that cannot be read for a moment (too many files open) is read at the next request, though it did not change
        with mock.patch.object(drivers.lib(), "load_manifest", mock.Mock(side_effect=drivers.lib().DriverError("cannot read"))), \
                mock.patch.dict(drivers._MANIFESTS, clear=True):
            assert drivers.manifests()["demo"]["manifest"] is None
            keep = dict(drivers._MANIFESTS)
        assert not keep, keep
        shutil.rmtree(os.path.join(tmp, "v4l2"))                                 # a driver removed is no longer listed
        assert sorted(drivers.manifests()) == ["demo"]
    return "%d readings of driver.toml for 28 requests" % len(loads)


def test_probe_never_waited_for(tmp):
    """drivers.probe_cached (the status of a night): the answer comes at once, the probe runs in the background, one at
    a time, and a slow one is not started again before ten times what it took."""
    from meteorlink.campaign import drivers
    calls, keep = [], (drivers.get, drivers._json_of, drivers.search_args, drivers.PROBE_TTL_S)
    drivers.get = lambda name: {"binary": sys.executable, "name": name}

    def slow(cmd, timeout):
        calls.append(time.time())
        time.sleep(0.5)
        return 0, {"cameras": [{"id": "c%d" % len(calls)}]}, ""
    drivers._json_of, drivers.search_args, drivers.PROBE_TTL_S = slow, (lambda name: []), 0.2
    try:
        for d in (drivers._PROBE, drivers._TOOK):
            d.pop("slowdrv", None)
        t0 = time.time()
        first = [drivers.probe_cached("slowdrv") for _ in range(5)]
        assert first == [None] * 5 and time.time() - t0 < 0.3, (first, time.time() - t0)   # not waited for, one probe only
        time.sleep(0.9)
        assert len(calls) == 1, calls
        assert drivers.probe_cached("slowdrv")["cameras"][0]["id"] == "c1"   # 0.4 s old, the TTL is 0.2 s: but it took 0.5 s
        time.sleep(0.3)
        assert len(calls) == 1, calls                                       # not again before 10 x 0.5 s
        drivers._TOOK["slowdrv"] = 0.01                                     # a quick probe: again after the TTL
        t0 = time.time()
        assert drivers.probe_cached("slowdrv")["cameras"][0]["id"] == "c1" and time.time() - t0 < 0.3
        time.sleep(0.9)
        assert len(calls) == 2 and drivers.probe_cached("slowdrv")["cameras"][0]["id"] == "c2", calls
        with drivers._LOCK:
            drivers._PROBE["slowdrv"] = (time.time() - 3600, drivers._PROBE["slowdrv"][1])
        assert drivers.probe_cached("slowdrv") is None                      # an hour old: says nothing of now
        time.sleep(0.9)
    finally:
        drivers.get, drivers._json_of, drivers.search_args, drivers.PROBE_TTL_S = keep
    return "%d probes for 9 questions" % len(calls)


def test_settings_refused(tmp):
    """A settings file with an unknown name, a wrong type or a value out of range: exit 1, nothing written."""
    cases = {"unknown": "exposure = 3\n", "type": 'width = "big"\n', "range": "fps = 1000.0\n",
             "pattern": 'controls = "gain=3; rm"\n', "format": 'pixel_format = "Mono12p"\n'}
    for name, text in cases.items():
        s = os.path.join(tmp, name + ".toml")
        with open(s, "w") as f:
            f.write(text)
        out = os.path.join(tmp, "night_" + name)
        rc, _, err = run([V4L2, "acquire", "--camera", "/nonexistent", "--settings", s, "--out", out])
        assert rc == 1 and "(EE)" in err, (name, rc, err)
        assert not glob.glob(os.path.join(out, "seg_*")), name
    rc, _, err = run([V4L2, "acquire", "--bogus"])
    assert rc == 1, (rc, err)                      # a usage error is a refusal too (argparse would say 2)
    rc, _, err = run([V4L2, "acquire", "--out", tmp, "--until", "2001-01-01T00:00:00"])
    assert rc == 1 and "past" in err, err


# ------------------------------------------------------------------------------------------------------------------ #
# Demo driver
# ------------------------------------------------------------------------------------------------------------------ #

def test_demo_probe_check(tmp):
    if needs_ffmpeg():
        return needs_ffmpeg()
    pl = playlist(tmp)
    with open(os.path.join(tmp, "settings.toml"), "w") as f:
        f.write("fps = 10.0\n")                    # not a playlist: probe leaves it out
    rc, out, _ = run([DEMO, "probe", "--search", tmp])
    cams = json.loads(out)["cameras"]
    assert rc == 0 and len(cams) == 1 and cams[0]["id"] == pl and cams[0]["simulated"] is True, cams
    assert (cams[0]["width"], cams[0]["height"]) == (W, H) and cams[0]["fps"] == 50, cams[0]
    from meteorlink.campaign import drivers   # the disk plan: the rate of the manifest, scaled to the frames of the camera
    d = drivers.get("demo")
    raw = lambda w, h, fps: w * h * fps * 3600 / 1e9   # noqa: E731  (Mono8)
    assert abs(drivers.rate_gb_h(d, {}, cams[0]) - raw(W, H, 50)) < 0.01 * raw(W, H, 50), drivers.rate_gb_h(d, {}, cams[0])
    assert abs(drivers.rate_gb_h(d, {"fps": 10.0}, cams[0]) - raw(W, H, 10)) < 0.01 * raw(W, H, 10)   # a setting wins
    assert abs(drivers.rate_gb_h(d, {}) - 82.9) < 0.1 and abs(drivers.rate_gb_h(d, {}, {"width": {"min": 1}}) - 82.9) < 0.1
    rc, out, _ = run([DEMO, "check", "--camera", pl])
    assert rc == 0 and all(c["level"] == "ok" for c in json.loads(out)["checks"]), out
    assert json.loads(out)["features"] == ["fmdt_run", "segment_lines"], out   # what acquire() of the library does
    chk = drivers.check(d, pl, None)   # ... as Campaign keeps it, for the plan of a night
    assert chk["features"] == ["fmdt_run", "segment_lines"] and chk["codecs"] and all(c["level"] == "ok" for c in chk["checks"]), chk
    assert drivers.check(dict(d, binary=os.path.join(tmp, "no such driver")), pl, None)["features"] == []
    make_video(os.path.join(tmp, "c.mkv"), "testsrc", w=48)
    with open(os.path.join(tmp, "two_sizes.toml"), "w") as f:
        f.write('[[video]]\npath = "a.mkv"\n[[video]]\npath = "c.mkv"\n')
    rc, out, _ = run([DEMO, "check", "--camera", os.path.join(tmp, "two_sizes.toml")])
    bad = [c for c in json.loads(out)["checks"] if c["level"] == "error"]
    assert rc == 1 and bad[0]["name"] == "playlist" and "one size" in bad[0]["detail"], out


def test_demo_night(tmp):
    """The frames of the videos, end to end, read back by the segments reader of MeteorLink with their times."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    pl = playlist(tmp)
    out = os.path.join(tmp, "night")
    with open(os.path.join(tmp, "s.toml"), "w") as f:
        f.write("fps = 50.0\n")
    rc, stdout, err = run([DEMO, "acquire", "--camera", pl, "--settings", os.path.join(tmp, "s.toml"), "--out", out,
                           "--segment-s", "0.05", "--status-s", "0.02"], out=out)
    assert rc == 0, err
    assert "ACQUISITION SUMMARY" in stdout and glob.glob(os.path.join(out, "acquisition", "summary_*.txt"))
    s, segs = segments(out)
    assert (s["width"], s["height"], s["pixel_format"], s["frame_bytes"]) == (W, H, "Mono8", W * H)
    assert s["driver"] == "demo" and s["simulated"] is True and s["resulting_frame_rate"] == 50.0
    assert sum(n for _, n, _ in segs) == 20 and all(n == len(rows) for _, n, rows in segs)
    rows = [r.split(",") for _, _, rr in segs for r in rr]
    assert [int(r[3]) for r in rows] == list(range(20)) and all(r[2] == "OK" for r in rows)
    assert [int(r[4]) for r in rows][:3] == [0, 20_000_000, 40_000_000]     # the simulated clock: k / fps
    assert os.path.exists(os.path.join(out, "config", "camera_config.toml"))
    with open(os.path.join(out, "config", "camera_config_applied.toml"), "rb") as f:
        assert mldriver.tomllib.load(f)["fps"] == 50.0
    assert check_log(out) > 0
    with open(log_path(out)) as f:
        log = f.read()
    assert "(II) demo: frame 10 is frame 0 of video 2/2 b.mkv" in log and "(II) camera settings: " in log
    # each segment opened is a line of the log, in order, with the Frame_Index of its first frame; the session file
    # says that this program writes them
    said = re.findall(r"^\[[0-9T:Z-]+\] \(II\) segment (\S+) first=(\d+)$", log, re.M)
    assert [n for n, _ in said] == [os.path.basename(b) for b, _, _ in segs] and segs, (said, segs)
    assert [int(f) for _, f in said] == [int(rr[0].split(",")[3]) for _, _, rr in segs], said
    assert s["driver_features"] == ["fmdt_run", "segment_lines"], s
    sess = open_night(out)
    assert sess.frames == 20
    want = decode(os.path.join(tmp, "a.mkv")) + decode(os.path.join(tmp, "b.mkv"))
    assert b"".join(sess.frame(i) for i in range(20)) == want
    assert abs(sess.time_of(19) - sess.time_of(0)) < 5
    return "%d segments" % len(segs)


def test_demo_cameras(tmp):
    """One playlist file, several cameras (FILE#NAME), each its videos and its name; a playlist with an error is listed
    with its problem; the camera of a night is the one asked."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    playlist(tmp)                                   # a.mkv, b.mkv; and p.toml, a file of one camera (the form of before)
    os.makedirs(os.path.join(tmp, "vids"))
    shutil.move(os.path.join(tmp, "b.mkv"), os.path.join(tmp, "vids", "b.mkv"))
    multi = os.path.join(tmp, "multi.toml")
    with open(multi, "w") as f:
        f.write('fps = 50\nloop = false\nrealtime = false\n'
                '[[camera]]\nname = "East"\n[[camera.video]]\npath = "a.mkv"\n'
                '[[camera]]\nname = "West 2"\nmodel = "Other"\n[[camera.video]]\npath = "%s"\nrepeat = 2\n'
                % os.path.join(tmp, "vids", "b.mkv"))
    with open(os.path.join(tmp, "dup.toml"), "w") as f:
        f.write('[[camera]]\nname = "A"\n[[camera.video]]\npath = "a.mkv"\n[[camera]]\nname = "a"\n'
                '[[camera.video]]\npath = "a.mkv"\n')
    with open(os.path.join(tmp, "p.toml"), "w") as f:   # the form of before, its videos moved: its problem said
        f.write('[[video]]\npath = "a.mkv"\n[[video]]\npath = "b.mkv"\n')
    rc, out, err = run([DEMO, "probe", "--search", tmp])
    cams = {c["id"]: c for c in json.loads(out)["cameras"]}
    assert rc == 0, err
    east, west = multi + "#East", multi + "#West 2"
    assert cams[east]["name"] == "East" and cams[east]["serial"] == "East" and "problem" not in cams[east], cams[east]
    assert cams[west]["model"] == "Other" and cams[west]["detail"].startswith("multi.toml: 2 videos"), cams[west]
    dup = os.path.join(tmp, "dup.toml")
    assert "two cameras are named" in cams[dup]["problem"], cams[dup]
    assert "video not found" in cams[os.path.join(tmp, "p.toml")]["problem"]
    assert "name" not in cams[os.path.join(tmp, "p.toml")]
    rc, out, _ = run([DEMO, "check", "--camera", west])
    assert rc == 0 and all(c["level"] == "ok" for c in json.loads(out)["checks"]), out
    rc, out, _ = run([DEMO, "check", "--camera", multi + "#North"])
    assert rc == 1 and "no camera named North" in out, out
    rc, out, _ = run([DEMO, "check", "--camera", os.path.join(tmp, "p.toml") + "#East"])   # a file of one camera
    assert rc == 1 and "its id is the file alone" in out, out
    with open(os.path.join(tmp, "typo.toml"), "w") as f:   # a typo: listed with its problem, not hidden
        f.write('[[camera]]\nname = "Typo"\n[[camera.video]]\npath = \n')
    with open(os.path.join(tmp, "settings_like.toml"), "w") as f:   # a table camera: not a playlist
        f.write('[camera]\nfps = 10\n')
    rc, out, err = run([DEMO, "probe", "--search", tmp, "--search", tmp + "/"])   # one folder written twice
    ids = [c["id"] for c in json.loads(out)["cameras"]]
    assert len(ids) == len(set(ids)) == 5 and os.path.join(tmp, "typo.toml") in ids, ids
    assert os.path.join(tmp, "settings_like.toml") not in ids, ids
    night = os.path.join(tmp, "night")
    rc, _, err = run([DEMO, "acquire", "--camera", west, "--out", night, "--segment-s", "1"], out=night)
    s, segs = segments(night)
    assert rc == 0 and s["camera_id"] == "multi.toml#West 2" and s["camera_model"] == "Other", (err, s)
    assert sum(n for _, n, _ in segs) == 20                              # b.mkv twice


def test_demo_folder(tmp):
    """A camera whose videos are those of a folder, sorted by name, hidden files and other files left out; played
    once (loop = false), the acquisition ends with the last video. A pattern narrows the names; a folder that is
    missing or holds no video is a camera listed with its problem."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    d = os.path.join(tmp, "samples")
    os.makedirs(d)
    make_video(os.path.join(d, "s2.mkv"), "testsrc", frames=4)
    make_video(os.path.join(d, "s1.mkv"), "testsrc2", frames=6)
    make_video(os.path.join(d, "other.avi"), "testsrc", frames=3)
    for junk in ("._s1.mkv", "notes.txt", ".hidden.mkv"):
        with open(os.path.join(d, junk), "w") as f:
            f.write("not a video")
    os.makedirs(os.path.join(d, "sub.mkv"))                                  # a folder named as a video: not a file
    os.makedirs(os.path.join(tmp, "empty"))
    pl = os.path.join(tmp, "f.toml")
    with open(pl, "w") as f:
        f.write('fps = 50\nloop = false\nrealtime = false\n'
                '[[camera]]\nname = "All"\nfolder = "samples"\n'
                '[[camera]]\nname = "Mkv"\nfolder = "%s"\npattern = "s*.mkv"\n'
                '[[camera]]\nname = "Both"\nfolder = "samples"\npattern = "s2*"\n[[camera.video]]\npath = "samples/s1.mkv"\n' % d)
    for name, text in (("gone", 'folder = "nowhere"\n'), ("none", 'folder = "empty"\n'), ("pat", 'folder = "samples"\npattern = "a/b"\n')):
        with open(os.path.join(tmp, name + ".toml"), "w") as f:
            f.write(text)
    rc, out, _ = run([DEMO, "probe", "--search", tmp])
    cams = {c.get("name") or c["detail"]: c for c in json.loads(out)["cameras"]}
    assert rc == 0 and set(cams) == {"All", "Mkv", "Both", "gone.toml", "none.toml", "pat.toml"}, sorted(cams)
    assert "3 videos, played once" in cams["All"]["detail"] and "2 videos" in cams["Mkv"]["detail"], cams
    assert "cannot be read" in cams["gone.toml"]["problem"] and "no video in the folder" in cams["none.toml"]["problem"], cams
    assert "not a path" in cams["pat.toml"]["problem"], cams
    night = os.path.join(tmp, "night")
    rc, _, log = run([DEMO, "acquire", "--camera", pl + "#Mkv", "--out", night])
    assert rc == 0, log
    assert "frame 0 is frame 0 of video 1/2 s1.mkv" in log and "frame 6 is frame 0 of video 2/2 s2.mkv" in log, log
    assert "end of the playlist" in log, log
    sess = open_night(night)
    assert sess.frames == 10, sess.frames
    assert b"".join(sess.frame(i) for i in range(10)) == decode(os.path.join(d, "s1.mkv")) + decode(os.path.join(d, "s2.mkv"))
    rc, _, log = run([DEMO, "acquire", "--camera", pl + "#Both", "--out", os.path.join(tmp, "night2")])   # its listed videos, then its folder
    assert rc == 0 and "video 1/2 s1.mkv" in log and "video 2/2 s2.mkv" in log, log


def test_demo_gain(tmp):
    if needs_ffmpeg():
        return needs_ffmpeg()
    pl = playlist(tmp)
    out = os.path.join(tmp, "night")
    with open(os.path.join(tmp, "s.toml"), "w") as f:
        f.write("gain_db = 6.0206\n")              # x 2
    rc, _, err = run([DEMO, "acquire", "--camera", pl, "--settings", os.path.join(tmp, "s.toml"), "--out", out], out=out)
    assert rc == 0, err
    got = open_night(out).frame(0)
    want = decode(os.path.join(tmp, "a.mkv"))[:W * H]
    assert got == bytes(min(255, 2 * v) for v in want)


def test_demo_sigterm(tmp):
    """A playlist in loop, paced at 50 fps, stopped by SIGTERM: exit 0, every frame of the .bin has its .csv row."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    pl = playlist(tmp, loop=True, realtime=True)
    out = os.path.join(tmp, "night")
    p = start([DEMO, "acquire", "--camera", pl, "--out", out, "--segment-s", "0.5", "--status-s", "0.5"], out)
    time.sleep(2.0)
    t = time.monotonic()
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=10) == 0
    stop_s = time.monotonic() - t
    s, segs = segments(out)
    n = sum(n for _, n, _ in segs)
    assert 40 <= n <= 110 and all(n == len(rows) for _, n, rows in segs), (n, segs)
    assert check_log(out) >= 2 and glob.glob(os.path.join(out, "acquisition", "summary_*.txt"))
    return "%d frames in %d segments, stopped in %.2f s" % (n, len(segs), stop_s)


def test_demo_duration_and_preview(tmp):
    """--duration-min ends the acquisition by itself; preview leaves only the newest segments."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    pl = playlist(tmp, loop=True, realtime=True)
    out = os.path.join(tmp, "night")
    t = time.monotonic()
    rc, _, err = run([DEMO, "acquire", "--camera", pl, "--out", out, "--duration-min", "0.02"], out=out)
    assert rc == 0 and 1.0 < time.monotonic() - t < 6, (rc, err)
    pv = os.path.join(tmp, "preview")
    rc, _, err = run([DEMO, "preview", "--camera", pl, "--out", pv, "--duration-min", "0.03", "--segment-s", "0.2"],
                     out=pv)
    assert rc == 0, err
    s, segs = segments(pv)
    assert len(segs) <= 2 and s["preview"] is True and "fmdt" not in os.listdir(pv), segs
    with open(log_path(pv)) as f:   # (a preview keeps its newest segments only: not one line of the log each)
        assert "(II) segment " not in f.read()
    assert s["driver_features"] == ["fmdt_run"], s["driver_features"]   # ... and its session file says so
    with open(log_path(out)) as f:
        assert "(II) segment seg_" in f.read()
    return "preview kept %d segments" % len(segs)


class FifoReader(threading.Thread):
    """What FMDT does with --vid-in-dec RAW-STREAM: the header, then width * height bytes per frame, until EOF."""

    def __init__(self, fifo, stop_after=None, linger=0.0, stuck_after=None):
        super().__init__(daemon=True)
        self.fifo, self.stop_after, self.linger = fifo, stop_after, linger   # linger: seconds it takes to exit after EOF
        self.header, self.frames = None, []
        # stuck_after: an FMDT that stops reading without ending. After this many frames nothing more is read, the
        # FIFO still open (stuck is set), until go is set: then all that comes is read, to the end
        self.stuck_after, self.stuck, self.go, self.ended = stuck_after, threading.Event(), threading.Event(), False
        self.partial = None   # at the end: the bytes of a frame that did not come whole (0: the stream ended on a frame)
        # nap set: the next read takes the first bytes of a frame only (napping is set), then nothing is read until
        # wake is set and nap_s seconds more: a reader that pauses in the middle of a frame
        self.nap, self.napping, self.wake, self.nap_s = threading.Event(), threading.Event(), threading.Event(), 0.0

    def run(self):
        fd = os.open(self.fifo, os.O_RDONLY | os.O_NONBLOCK)
        os.set_blocking(fd, True)
        buf = b""
        while True:
            # (a pipe of Linux gives whole frames to a reader that keeps up: the pause asks for less than one)
            chunk = os.read(fd, 1000 if self.nap.is_set() and self.header else 1 << 16)
            if not chunk:
                if self.header is None:   # no writer yet: a FIFO without writer reads as empty
                    time.sleep(0.02)
                    continue
                break
            buf += chunk
            if self.header is None and len(buf) >= 16:
                self.header, buf = struct.unpack("<8sII", buf[:16]), buf[16:]
            if self.header:
                fb = self.header[1] * self.header[2]
                while len(buf) >= fb:
                    self.frames.append(buf[:fb])
                    buf = buf[fb:]
                if self.stop_after and len(self.frames) >= self.stop_after:
                    break
                if self.stuck_after and len(self.frames) >= self.stuck_after and not self.go.is_set():
                    self.stuck.set()
                    self.go.wait()
                if self.nap.is_set() and buf:
                    self.nap.clear()
                    self.napping.set()
                    self.wake.wait(30)
                    time.sleep(self.nap_s)
        self.ended, self.partial = True, len(buf)   # (the end of the stream was seen, or stop_after frames were read)
        time.sleep(self.linger)   # an FMDT that is slow to end still holds the FIFO
        os.close(fd)


def test_demo_fmdt_feed(tmp):
    """The FMDT stream: header, frames minus the black level, one row of fmdt_index.csv per frame sent."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    pl = playlist(tmp, realtime=True)
    out, fifo = os.path.join(tmp, "night"), os.path.join(tmp, "fmdt.fifo")
    os.mkfifo(fifo)
    rd = FifoReader(fifo)
    rd.start()
    rc, stdout, err = run([DEMO, "acquire", "--camera", pl, "--out", out, "--fmdt-fifo", fifo, "--fmdt-black", "10",
                           "--status-s", "0.1"], out=out)
    rd.join(timeout=10)
    assert rc == 0, err
    assert rd.header == (b"FMDTRAW1", W, H), rd.header
    with open(os.path.join(out, "fmdt", "live", "fmdt_index.csv")) as f:
        idx = [line.split(",") for line in f.read().splitlines()]
    assert idx[0][0] == "FMDT_Session" and len(idx) - 1 == len(rd.frames) > 0
    sess = open_night(out)
    assert sess.frames == len(rd.frames)
    for row, got in zip(idx[1:], rd.frames):
        assert got == bytes(max(0, v - 10) for v in sess.frame(int(row[2]))) and row[6] == "10"
    assert "FMDT frames sent:     %d" % len(rd.frames) in stdout
    assert check_log(out) > 0 and "fmdt: " in open(log_path(out)).read()
    return "%d frames sent to the reader" % len(rd.frames)


def last_status(out):
    """The newest status line of acquisition.log, as Campaign reads it (None before the first one)."""
    with open(log_path(out)) as f:
        st = [m for m in map(STATUS_RE.match, f.read().splitlines()) if m]
    return {k: int(v) for k, v in st[-1].groupdict().items() if v and v.isdigit()} if st else None


def test_demo_fmdt_stuck(tmp):
    """An FMDT that stops reading without ending (stuck): the recording goes on, its frames are dropped, and the
    acquisition ends when asked, without the frames it does not take."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    make_video(os.path.join(tmp, "big.mkv"), "testsrc2", w=256, h=192)   # 48 KiB a frame: any FIFO is soon full
    pl = os.path.join(tmp, "big.toml")
    with open(pl, "w") as f:
        f.write('fps = 50\nloop = true\nrealtime = true\n[[video]]\npath = "big.mkv"\n')
    out, fifo = os.path.join(tmp, "night"), os.path.join(tmp, "fmdt.fifo")
    os.mkfifo(fifo)
    rd = FifoReader(fifo, stuck_after=5)
    rd.start()
    p = start([DEMO, "acquire", "--camera", pl, "--out", out, "--fmdt-fifo", fifo, "--fmdt-backlog", "10",
               "--segment-s", "0.5", "--status-s", "0.2"], out)
    try:
        assert rd.stuck.wait(15), "the reader never got its 5 frames"
        t = time.monotonic()
        while time.monotonic() - t < 20 and not (last_status(out) or {}).get("dropped"):
            time.sleep(0.1)
        a = last_status(out)
        assert a and a["dropped"] > 0, a   # the FIFO is full, the frames FMDT does not take are dropped
        time.sleep(1.5)
        b = last_status(out)
        # ... while the recording goes on at the rate of the camera, every frame written, FMDT still connected
        assert b["written"] - a["written"] > 40 and b["dropped"] - a["dropped"] > 40 and b["overflow"] == 0, (a, b)
        assert b["sent"] == a["sent"] and b["queue"] <= 10, (a, b)
        t = time.monotonic()
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=20) == 0
        took = time.monotonic() - t
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        rd.go.set()
    # (the demo driver takes 5 s to end by itself; a reader that took nothing added the 10 s its thread was waited for)
    assert took < 9, "the acquisition took %.1f s to end with a reader that takes nothing" % took
    rd.join(timeout=10)
    assert rd.ended, "the reader did not see the end of its stream"
    with open(log_path(out)) as f:
        log = f.read()
    assert "(WW) FMDT does not take its last frames while the acquisition stops: FIFO closed" in log, log[-800:]
    assert check_log(out) > 0
    s, segs = segments(out)
    rows = [int(r.split(",")[3]) for _, _, rr in segs for r in rr]
    assert rows == list(range(len(rows))) and len(rows) >= b["written"] and all(n == len(rr) for _, n, rr in segs)
    # each segment opened was said in the log, once the one before was closed, with its first Frame_Index
    said = re.findall(r"^\[[0-9T:Z-]+\] \(II\) segment (\S+) first=(\d+)$", log, re.M)
    assert [n for n, _ in said] == [os.path.basename(x) for x, _, _ in segs] and len(segs) >= 3, (said, len(segs))
    assert [int(f) for _, f in said] == [int(rr[0].split(",")[3]) for _, _, rr in segs], said
    with open(os.path.join(out, "fmdt", "live", "fmdt_index.csv")) as f:
        idx = f.read().splitlines()[1:]
    assert len(idx) == b["sent"] and len(idx) >= len(rd.frames) >= 5, (len(idx), b["sent"], len(rd.frames))   # whole frames only
    return "%d frames recorded, %d sent before FMDT stopped reading, ended in %.1f s" % (len(rows), len(idx), took)


def test_fmdt_feed_stuck(tmp):
    """The feed itself in front of a reader that stops reading, its waits shortened: said once after FIFO_STUCK_S, said
    again when the reader takes frames again. A restart asked while the reader reads ends its stream on a whole
    frame, as always, and drops nothing; asked while it is stuck, it closes the FIFO without it. The end of the
    acquisition does not wait for a stuck reader either."""
    said, fifo = [], os.path.join(tmp, "f.fifo")
    os.mkfifo(fifo)
    w, h = 256, 192
    stats, restart = mldriver.Stats(), threading.Event()
    keep = mldriver.FIFO_STUCK_S, mldriver.FIFO_STOP_S, mldriver.log
    mldriver.FIFO_STUCK_S, mldriver.FIFO_STOP_S, mldriver.log = 1, 1, said.append
    feed = mldriver.FmdtFeed(fifo, tmp, w, h, "Mono8", 0, 0, 1.0, 4, stats, restart)
    readers = [FifoReader(fifo, stuck_after=3)]
    rd = readers[0]
    rd.start()
    feed.start()
    k = [0]

    def give(seconds, until=lambda: False, every=0.01):
        t = time.monotonic()
        while time.monotonic() - t < seconds and not until():
            feed.put(mldriver.Frame(bytes([k[0] % 251]) * (w * h), k[0], k[0], time.time_ns(), time.monotonic(), k[0]))
            k[0] += 1
            time.sleep(every)

    def index_rows():
        with open(os.path.join(tmp, "fmdt", "live", "fmdt_index.csv")) as f:
            return f.read().splitlines()[1:]

    def new_reader(**kw):
        readers.append(FifoReader(fifo, **kw))
        readers[-1].start()
        return readers[-1]
    took = None
    try:
        give(10, rd.stuck.is_set)
        assert rd.stuck.is_set()
        give(10, lambda: any("has taken no frame" in m for m in said))
        assert [m for m in said if "(WW)" in m] == [
            "(WW) FMDT has taken no frame for 1 s (stuck?): its frames are dropped, the recording goes on"], said
        sent, dropped = stats.fmdt_sent, stats.fmdt_dropped
        assert stats.fmdt_connected and dropped > 0 and feed.qsize() <= 4 and len(index_rows()) == sent
        give(1.5)
        assert stats.fmdt_sent == sent and stats.fmdt_dropped > dropped   # nothing taken, said once only
        assert sum("has taken no frame" in m for m in said) == 1, said
        rd.go.set()   # the reader reads again
        give(10, lambda: any("takes frames again" in m for m in said) and stats.fmdt_sent > sent + 10)
        assert "(II) FMDT takes frames again" in said and stats.fmdt_sent > sent + 10, (said, stats.fmdt_sent, sent)
        # a restart asked while the feed is in the middle of a frame and its reader only pauses (for less than
        # FIFO_STOP_S): the reader gets that frame to its end, its stream ends on a whole frame as always, and no frame
        # is counted as dropped for the restart
        mldriver.FIFO_STOP_S = 5   # (the pause is 0.3 s after the restart is asked: far from it on a slow machine too)
        rd.nap_s = 0.3
        rd.nap.set()
        give(10, rd.napping.is_set)
        assert rd.napping.is_set()
        # the FIFO fills, whatever its size (16 KiB to 1 MiB), then the queue: the feed waits inside a frame. Seen
        # when nothing was sent for 0.4 s while frames come and are dropped (a full queue alone may be a feed that
        # was not given the processor)
        mark = [stats.fmdt_sent, time.monotonic(), stats.fmdt_dropped]

        def waits():
            if stats.fmdt_sent != mark[0]:
                mark[:2] = stats.fmdt_sent, time.monotonic()
            return time.monotonic() - mark[1] >= 0.4 and stats.fmdt_dropped > mark[2] and feed.qsize() >= 4
        give(20, waits)
        assert waits(), (stats.fmdt_sent, stats.fmdt_dropped, feed.qsize())
        time.sleep(0.05)
        sent, dropped = stats.fmdt_sent, stats.fmdt_dropped
        feed.restart.set()
        rd.wake.set()
        rd.join(timeout=10)
        t = time.monotonic()
        while stats.fmdt_connected and time.monotonic() - t < 2:
            time.sleep(0.01)
        assert rd.ended and rd.partial == 0 and not stats.fmdt_connected, rd.partial
        assert (stats.fmdt_sent, stats.fmdt_dropped) == (sent + 1, dropped), (stats.fmdt_sent, sent, stats.fmdt_dropped, dropped)
        assert len(rd.frames) == len(index_rows()) == stats.fmdt_sent, (len(rd.frames), len(index_rows()), stats.fmdt_sent)
        # ... and asked while a new reader is stuck: the FIFO is closed without it, once it took nothing for FIFO_STOP_S
        mldriver.FIFO_STOP_S = 1
        said_restart = lambda: sum("FMDT restart requested (SIGUSR1)" in m for m in said)
        assert said_restart() == 1, said
        r2 = new_reader(stuck_after=2)
        give(10, r2.stuck.is_set)
        assert r2.stuck.is_set() and stats.fmdt_connected
        give(1.3)   # (the FIFO is full: the feed waits in its slices)
        t = time.monotonic()
        feed.restart.set()
        give(5, lambda: said_restart() == 2)   # (said once the FIFO is closed)
        took2 = time.monotonic() - t
        assert said_restart() == 2 and not stats.fmdt_connected and took2 < 1.0, (took2, said)
        # ... and asked again while that reader, still stuck, holds the FIFO the feed took again (no runner announces
        # the runs here: the feed waits 1.5 s, not for the reader to go). The header itself waits behind what the
        # reader left in the FIFO: the restart is obeyed and said all the same, and no session is counted
        give(2.2)
        assert not stats.fmdt_connected
        feed.restart.set()
        give(5, lambda: said_restart() == 3)
        assert said_restart() == 3 and not stats.fmdt_connected, said
        r2.go.set()
        r2.join(timeout=5)
        assert r2.ended
        sessions = [r.split(",")[0] for r in index_rows()]
        assert set(sessions) == {"1", "2"} and len(sessions) == stats.fmdt_sent, (set(sessions), stats.fmdt_sent)
        # whole frames only have a row of the index, in the order the readers got them
        got = [f[0] for f in rd.frames + r2.frames]
        assert got == [int(r.split(",")[2]) % 251 for r in index_rows()], (len(got), len(index_rows()))
        # the acquisition stops while a third reader is stuck: the feed ends without it, after FIFO_STOP_S
        r3 = new_reader(stuck_after=2)
        give(10, r3.stuck.is_set)
        assert r3.stuck.is_set() and stats.fmdt_connected
        give(0.3)
        t = time.monotonic()
        feed.close()
        feed.join(timeout=15)
        took = time.monotonic() - t
        assert not feed.is_alive() and took < mldriver.FIFO_STOP_S + 1.5, took
        assert said[-1] == "(WW) FMDT does not take its last frames while the acquisition stops: FIFO closed", said[-3:]
        r3.go.set()
        r3.join(timeout=5)
        assert r3.ended and len(index_rows()) == stats.fmdt_sent
    finally:
        for r in readers:
            r.go.set()
            r.wake.set()
        feed.close()
        feed.join(timeout=15)
        mldriver.FIFO_STUCK_S, mldriver.FIFO_STOP_S, mldriver.log = keep
    assert not feed.is_alive()
    return "%d frames sent, %d dropped, ended %.1f s after the stop" % (stats.fmdt_sent, stats.fmdt_dropped, took)


def test_features_of_a_program(tmp):
    """The features check gives: those of the library for a driver it records for, none for a driver whose own
    program records and says nothing (the program says them, not the files around it)."""
    class Own(mldriver.Driver):
        def acquire(self, args, manifest, preview):
            return 0
    assert mldriver.Driver().features({}) == ["fmdt_run", "segment_lines"] == list(mldriver.FEATURES)
    assert Own().features({}) == []


def test_demo_fmdt_restart(tmp):
    """SIGUSR1 closes the FIFO (the reader sees its end), a new reader gets a new stream: FMDT session 2."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    pl = playlist(tmp, loop=True, realtime=True)
    out, fifo = os.path.join(tmp, "night"), os.path.join(tmp, "fmdt.fifo")
    os.mkfifo(fifo)
    r1 = FifoReader(fifo)
    r1.start()
    p = start([DEMO, "acquire", "--camera", pl, "--out", out, "--fmdt-fifo", fifo], out)
    time.sleep(1.0)
    p.send_signal(signal.SIGUSR1)
    r1.join(timeout=5)
    assert not r1.is_alive() and r1.frames, "the first reader did not see the end of its stream"
    r2 = FifoReader(fifo)
    r2.start()
    time.sleep(2.5)
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=10) == 0
    r2.join(timeout=5)
    with open(os.path.join(out, "fmdt", "live", "fmdt_index.csv")) as f:
        sessions = {line.split(",")[0] for line in f.read().splitlines() if not line.startswith("FMDT_Session")}
    assert sessions == {"1", "2"} and r2.header and r2.frames, sessions
    assert "FMDT restart requested (SIGUSR1)" in open(log_path(out)).read()
    return "%d then %d frames" % (len(r1.frames), len(r2.frames))


def test_demo_fmdt_run_announced(tmp):
    """With a runner that announces the runs (<fifo>.run): after SIGUSR1 the driver does not take the FIFO again while
    the reader that ends still holds it, however long it takes; the session is the run announced, also when a run was
    counted without ever reading (run 2 here)."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    from meteorlink.campaign import nightrun
    pl = playlist(tmp, loop=True, realtime=True)
    out, fifo = os.path.join(tmp, "night"), os.path.join(tmp, "fmdt.fifo")
    os.mkfifo(fifo)
    nightrun.announce_run(fifo, 1)
    assert open(fifo + ".run").read() == "1\n" and not os.path.exists(fifo + ".run.tmp")
    r1 = FifoReader(fifo, linger=3.5)   # longer than the 1.5 s a driver waits without the announce
    r1.start()
    p = start([DEMO, "acquire", "--camera", pl, "--out", out, "--fmdt-fifo", fifo], out)
    try:
        return _run_announced(p, out, fifo, r1)
    finally:
        if p.poll() is None:   # an assertion failed: the driver plays its list in a loop, it is not left behind
            p.kill()
            p.wait(10)


def _run_announced(p, out, fifo, r1):
    from meteorlink.campaign import nightrun
    t0 = time.monotonic()
    while "FMDT connected" not in (open(log_path(out)).read() if os.path.exists(log_path(out)) else "") and time.monotonic() - t0 < 15:
        time.sleep(0.1)
    time.sleep(0.5)
    p.send_signal(signal.SIGUSR1)
    r1.join(timeout=10)
    assert not r1.is_alive() and r1.frames, "the first reader did not see the end of its stream"
    log = open(log_path(out)).read()
    assert log.count("FMDT connected") == 1 and "FMDT restart requested (SIGUSR1)" in log, log[-800:]
    nightrun.announce_run(fifo, 3)      # run 2 ended before it opened the FIFO: counted by the runner, never a session
    r2 = FifoReader(fifo)
    r2.start()
    time.sleep(2.5)
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=10) == 0
    r2.join(timeout=5)
    with open(os.path.join(out, "fmdt", "live", "fmdt_index.csv")) as f:
        rows = [line.split(",") for line in f.read().splitlines() if not line.startswith("FMDT_Session")]
    assert {r[0] for r in rows} == {"1", "3"} and r2.header and r2.frames, {r[0] for r in rows}
    assert [r[1] for r in rows if r[0] == "3"][:2] == ["0", "1"], "the frames of a session count from 0"
    assert "(session 3)" in open(log_path(out)).read()
    return "%d then %d frames, sessions 1 and 3" % (len(r1.frames), len(r2.frames))


# ------------------------------------------------------------------------------------------------------------------ #
# V4L2 driver, on fake tools and a fake sysfs
# ------------------------------------------------------------------------------------------------------------------ #

FAKE_FFMPEG = r'''
import json, os, sys, time
a = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(["ffmpeg"] + a) + "\n")
if "-list_devices" in a:
    sys.stderr.write("[AVFoundation indev @ 0x1] AVFoundation video devices:\n[AVFoundation indev @ 0x1] [0] Fake Cam\n"
                     "[AVFoundation indev @ 0x1] AVFoundation audio devices:\n[AVFoundation indev @ 0x1] [0] Fake Mic\n")
    sys.exit(1)
w, h = map(int, a[a.index("-video_size") + 1].split("x")) if "-video_size" in a else (40, 30)
fps = float(a[a.index("-framerate") + 1]) if "-framerate" in a else 30.0
n = int(os.environ.get("FAKE_FRAMES", "30"))
for k in range(n):
    sys.stdout.buffer.write(bytes((k * 3 + i) % 256 for i in range(w * h)))
    sys.stdout.flush()
    if os.environ.get("FAKE_PACE"):
        time.sleep(1 / fps)
sys.stderr.write("fake ffmpeg: device gone\n")
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
'''

FAKE_FFPROBE = r'''
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(["ffprobe"] + sys.argv[1:]) + "\n")
counter = os.environ["FAKE_LOG"] + ".probes"
n = int(open(counter).read()) if os.path.exists(counter) else 0
open(counter, "w").write(str(n + 1))
w = 40 if n == 0 or not os.environ.get("FAKE_RESIZE") else 64
print(json.dumps({"streams": [{"width": w, "height": 30, "avg_frame_rate": "15/1", "r_frame_rate": "15/1"}]}))
'''

FAKE_V4L2_CTL = r'''
import json, os, re, sys
a = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(["v4l2-ctl"] + a) + "\n")
state = os.environ["FAKE_LOG"] + ".ctrls"
vals = json.load(open(state)) if os.path.exists(state) else {"auto_exposure": 3, "exposure_time_absolute": 157,
                                                             "gain": 0, "gamma": 100}
for x in a:
    if x == "--list-ctrls":
        print("\nUser Controls\n")
        print("                           gain 0x00980913 (int)    : min=0 max=255 step=1 default=0 value=%d" % vals["gain"])
        print("                          gamma 0x00980910 (int)    : min=72 max=500 step=1 default=100 value=%d" % vals["gamma"])
        print("\nCamera Controls\n")
        print("                  auto_exposure 0x009a0901 (menu)   : min=0 max=3 default=3 value=%d (Aperture Priority Mode)" % vals["auto_exposure"])
        print("         exposure_time_absolute 0x009a0902 (int)    : min=1 max=5000 step=1 default=157 value=%d%s" % (vals["exposure_time_absolute"],
              " flags=inactive" if vals["auto_exposure"] != 1 else ""))
    elif x == "--list-formats-ext":   # as the colour webcam of meteor, shortened
        print("ioctl: VIDIOC_ENUM_FMT\n\tType: Video Capture\n\n\t[0]: 'MJPG' (Motion-JPEG, compressed)")
        for s in ("1280x720", "640x360"):
            print("\t\tSize: Discrete %s\n\t\t\tInterval: Discrete 0.033s (30.000 fps)" % s)
        print("\t[1]: 'YUYV' (YUYV 4:2:2)")
        for s, i in (("1920x1080", "0.200s (5.000 fps)"), ("640x360", "0.033s (30.000 fps)")):
            print("\t\tSize: Discrete %s\n\t\t\tInterval: Discrete %s" % (s, i))
    elif x.startswith("--set-ctrl="):
        for kv in x[11:].split(","):
            k, v = kv.split("=")
            vals[k] = int(v)
    elif x.startswith("--get-ctrl="):
        for k in x[11:].split(","):
            print("%s: %d" % (k, vals[k]))
json.dump(vals, open(state, "w"))
'''


def fake_v4l2(tmp):
    """A fake sysfs (video0: the camera, video1: its metadata node), a fake /dev, fake tools: the environment."""
    sysfs, dev, bin_ = os.path.join(tmp, "sysfs"), os.path.join(tmp, "dev"), os.path.join(tmp, "bin")
    for n, idx in (("video0", "0"), ("video1", "1")):
        os.makedirs(os.path.join(sysfs, n, "device"))
        with open(os.path.join(sysfs, n, "name"), "w") as f:
            f.write("Fake UVC Camera\n")
        with open(os.path.join(sysfs, n, "index"), "w") as f:
            f.write(idx + "\n")
    with open(os.path.join(sysfs, "video0", "serial"), "w") as f:   # sysfs/video0/device/.. is sysfs/video0 here
        f.write("SN1234\n")
    os.makedirs(dev)
    open(os.path.join(dev, "video0"), "w").close()
    open(os.path.join(dev, "video1"), "w").close()
    os.makedirs(bin_)
    env = {"METEORLINK_V4L2_SYSFS": sysfs, "METEORLINK_V4L2_DEV": dev, "FAKE_LOG": os.path.join(tmp, "calls.jsonl")}
    for name, text, var in (("ffmpeg", FAKE_FFMPEG, "FFMPEG"), ("ffprobe", FAKE_FFPROBE, "FFPROBE"),
                            ("v4l2-ctl", FAKE_V4L2_CTL, "V4L2_CTL")):
        p = os.path.join(bin_, name)
        with open(p, "w") as f:
            f.write("#!%s\n%s" % (sys.executable, textwrap.dedent(text)))
        os.chmod(p, 0o755)
        env[var] = p
    return env, os.path.join(dev, "video0")


def calls(env, tool=None):
    try:
        with open(env["FAKE_LOG"]) as f:
            c = [json.loads(line) for line in f]
    except FileNotFoundError:
        return []
    return [x for x in c if tool is None or x[0] == tool]


def test_v4l2_probe_check(tmp):
    env, video0 = fake_v4l2(tmp)
    rc, out, err = run([V4L2, "probe"], env=env)
    cams = json.loads(out)["cameras"]
    assert rc == 0, err
    lim = cams[0].pop("limits")
    assert cams[0] == {"id": video0, "model": "Fake UVC Camera", "serial": "SN1234", "pixel_formats": ["Mono8"],
                       "simulated": False, "detail": "video0, no stable link (udev)"}, cams
    assert lim == {"exposure_us": {"min": 100, "max": 500000, "step": 100}, "gain": {"min": 0, "max": 255},
                   "controls": {"names": ["gamma"]}, "fps": lim["fps"], "width": lim["width"], "height": lim["height"]}, lim   # what the camera takes, in the units of the settings
    assert lim["fps"]["min"] == 5 and lim["fps"]["max"] == 30 and lim["fps"]["values"] == [5, 30], lim["fps"]   # the modes it offers
    assert "MJPG 1280x720, 640x360: 30 fps" in lim["fps"]["note"] and "YUYV 1920x1080: 5, 640x360: 30" in lim["fps"]["note"], lim["fps"]
    assert (lim["width"]["min"], lim["width"]["max"], lim["height"]["min"], lim["height"]["max"]) == (640, 1920, 360, 1080), lim
    rc, out, _ = run([V4L2, "probe"], env=dict(env, V4L2_CTL=os.path.join(tmp, "none", "v4l2-ctl")))
    lim = json.loads(out)["cameras"][0]["limits"]   # no v4l2-ctl: no control can be set, said
    assert all(lim[k]["off"] and "v4l-utils" in lim[k]["why"] for k in ("exposure_us", "gain", "controls")), lim
    assert not any(c["id"].endswith("video1") for c in cams)          # the metadata node is not a camera
    if sys.platform == "darwin":
        assert cams[1]["id"] == "avfoundation:0" and cams[1]["model"] == "Fake Cam", cams
    rc, out, _ = run([V4L2, "check", "--camera", video0], env=env)
    checks = {c["name"]: c["level"] for c in json.loads(out)["checks"]}
    assert rc == 0 and checks["device"] == "ok" and checks["ffmpeg"] == "ok", checks
    rc, out, _ = run([V4L2, "check", "--camera", os.path.join(tmp, "dev", "video7")], env=env)
    assert rc == 1 and {c["name"]: c["level"] for c in json.loads(out)["checks"]}["device"] == "error"


def test_v4l2_stable_ids(tmp):
    """The id of a webcam: its link of /dev/v4l/by-id (serial number), else of /dev/v4l/by-path (USB port)."""
    env, video0 = fake_v4l2(tmp)
    dev = os.path.dirname(video0)
    for kind, name, target in (("by-id", "usb-Fake_UVC_Camera_SN1234-video-index0", "video0"),
                               ("by-id", "usb-Fake_UVC_Camera_SN1234-video-index1", "video1"),
                               ("by-path", "pci-0000:00:14.0-usb-0:1.2:1.0-video-index0", "video0")):
        os.makedirs(os.path.join(dev, "v4l", kind), exist_ok=True)
        os.symlink(os.path.join("..", "..", target), os.path.join(dev, "v4l", kind, name))
    by_id = os.path.join(dev, "v4l", "by-id", "usb-Fake_UVC_Camera_SN1234-video-index0")
    rc, out, err = run([V4L2, "probe"], env=env)
    c = json.loads(out)["cameras"][0]
    assert c["id"] == by_id and c["detail"] == "video0, serial SN1234", c
    rc, out, _ = run([V4L2, "check", "--camera", by_id], env=env)
    assert rc == 0 and {x["name"]: x["level"] for x in json.loads(out)["checks"]}["device"] == "ok", out
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write("gain = 200\n")
    rc, out, err = run([V4L2, "configure", "--camera", by_id, "--settings", s], env=env)
    assert rc == 0, err
    assert any(x[-1] == "--set-ctrl=gain=200" and by_id in x for x in calls(env, "v4l2-ctl")), calls(env, "v4l2-ctl")
    # a second webcam with the same serial number (cheap webcams): by-id may point to either, both by their port
    os.makedirs(os.path.join(tmp, "sysfs", "video2", "device"))
    for k, v in (("name", "Fake UVC Camera"), ("index", "0"), ("serial", "SN1234")):
        open(os.path.join(tmp, "sysfs", "video2", k), "w").write(v + "\n")
    open(os.path.join(dev, "video2"), "w").close()
    os.symlink(os.path.join("..", "..", "video2"), os.path.join(dev, "v4l", "by-path", "pci-0000:00:14.0-usb-0:1.3:1.0-video-index0"))
    rc, out, _ = run([V4L2, "probe"], env=env)
    ids = [c["id"] for c in json.loads(out)["cameras"] if not c["id"].startswith("avfoundation")]
    assert [os.path.basename(i) for i in ids] == ["pci-0000:00:14.0-usb-0:1.2:1.0-video-index0",
                                                  "pci-0000:00:14.0-usb-0:1.3:1.0-video-index0"], ids
    shutil.rmtree(os.path.join(tmp, "sysfs", "video2"))
    os.remove(os.path.join(tmp, "sysfs", "video0", "serial"))           # no serial number: its USB port
    rc, out, _ = run([V4L2, "probe"], env=env)
    c = json.loads(out)["cameras"][0]
    assert c["id"].endswith("by-path/pci-0000:00:14.0-usb-0:1.2:1.0-video-index0"), c
    assert c["detail"] == "video0, USB port pci-0000:00:14.0-usb-0:1.2:1.0", c


def test_campaign_camera_names(tmp):
    """The names given in Campaign: rules, one per machine (case ignored), a driver's name counts, removed."""
    from meteorlink.core import CFG
    from meteorlink.campaign import camnames
    keep = CFG.get("config")
    CFG["config"] = os.path.join(tmp, "campaign.toml")
    try:
        seen = camnames.name_all([{"key": "basler:1", "name": None}, {"key": "demo:f.toml#East", "name": "East"},
                                  {"key": "v4l2:/dev/x"}])
        assert camnames.set_name("basler:1", "Zenith", seen) == (200, {"ok": True, "key": "basler:1", "name": "Zenith"})
        assert camnames.load() == {"basler:1": "Zenith"}
        assert camnames.name_of("basler:1", "pylon name") == ("Zenith", "user")
        assert camnames.name_of("v4l2:/dev/x", "  ") == (None, None)
        for name, why in (("zenith", "already the one of the camera basler:1"), ("east", "demo:f.toml#East"),
                          ("a/b", "letters, digits"), ("x.", "no dot at its end"), ("-x", "beginning"), ("x" * 41, "1 to 40")):
            code, r = camnames.set_name("v4l2:/dev/x", name, seen)
            assert code == 400 and why in r["error"], (name, r)
        assert camnames.set_name("basler:1", "ZENITH", seen)[0] == 200      # its own name, other case
        assert camnames.set_name("basler:1", "", seen) == (200, {"ok": True, "key": "basler:1", "name": None})
        assert camnames.load() == {}
        assert camnames.set_name("basler:1", 5, seen)[0] == 400
        assert "not seen" in camnames.set_name("gone:x", "Ghost", seen)[1]["error"]
        # the demo camera renamed, its own name given to another, then its name cleared: refused (two East)
        assert camnames.set_name("demo:f.toml#East", "Zenith", seen)[0] == 200
        seen = camnames.name_all([{"key": "basler:1", "name": None}, {"key": "demo:f.toml#East", "name": "East"}])
        assert camnames.set_name("basler:1", "East", seen)[0] == 200
        seen = camnames.name_all([{"key": "basler:1", "name": None}, {"key": "demo:f.toml#East", "name": "East"}])
        code, r = camnames.set_name("demo:f.toml#East", "", seen)
        assert code == 400 and "its own name East" in r["error"], r
        # a name kept for a camera not seen now is given to the one named
        assert camnames.set_name("v4l2:/dev/new", "Zenith", camnames.name_all([{"key": "v4l2:/dev/new"}]))[0] == 200
        assert camnames.load() == {"basler:1": "East", "v4l2:/dev/new": "Zenith"}
        # names of drivers: those that break the rules are left out; two alike: the first only
        cams = camnames.name_all([{"key": "a:1", "name": "x/y", "model": "acA1920-40um", "serial": "40000001"},
                                  {"key": "b:1", "name": "Dup"}, {"key": "c:1", "name": "dup", "model": "Dup"},
                                  {"key": "d:1", "name": "east", "model": "pylon camera emulator (test pattern)",
                                   "serial": "0815-0000"},
                                  {"key": "e:1", "name": "recording"}, {"key": "v4l2:/dev/v4l/by-path/x"}])
        assert [(c["name"], c["name_from"], c["driver_name"]) for c in cams] == [
            ("acA1920-40um 40000001", "default", "x/y"), ("Dup", "driver", "Dup"), ("Dup 2", "default", "dup"),
            ("pylon camera emulator test pat 0815-0000", "default", "east"), ("e", "default", "recording"),
            ("v4l2", "default", None)], cams
        assert all(not camnames.check_name(c["name"]) for c in cams)
        open(camnames.path(), "w").write("{broken")
        assert camnames.load() == {}
    finally:
        CFG["config"] = keep


def test_campaign_previews(tmp):
    """Campaign: a preview per camera, two at once (the demo driver), each its folder and frames; one stopped, the
    other goes on; the preview of a camera started again with new settings; the camera presets of a driver."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    from meteorlink.core import CFG
    from meteorlink.campaign import camera, campresets, drivers, live, nightctl, procs as P
    playlist(tmp)
    pl = os.path.join(tmp, "pl")
    os.makedirs(pl)
    with open(os.path.join(pl, "multi.toml"), "w") as f:
        f.write('fps = 10\nloop = true\nrealtime = true\n[[camera]]\nname = "East"\n[[camera.video]]\npath = "%s"\n'
                '[[camera]]\nname = "West"\n[[camera.video]]\npath = "%s"\n'
                % (os.path.join(tmp, "a.mkv"), os.path.join(tmp, "b.mkv")))
    keep = {k: CFG.get(k) for k in ("demo_playlists", "preview_root", "config")}
    kept = (P.PREVIEWS_DIR, P.LEGACY_PREVIEW, camera.STATE_DIR, nightctl.STATE_DIR)
    CFG.update(demo_playlists=pl, preview_root=os.path.join(tmp, "previews_ram"), config=os.path.join(tmp, "campaign.toml"))
    P.PREVIEWS_DIR, P.LEGACY_PREVIEW = os.path.join(tmp, "state", "previews"), os.path.join(tmp, "state", "preview.json")
    camera.STATE_DIR = nightctl.STATE_DIR = os.path.join(tmp, "state")
    with drivers._LOCK:
        drivers._PROBE.clear()
    east, west = "demo:%s#East" % os.path.join(pl, "multi.toml"), "demo:%s#West" % os.path.join(pl, "multi.toml")

    def frame(key):
        for _ in range(150):
            try:
                return live.live_frame({"camera": [key]})[1]
            except (ValueError, OSError, KeyError):
                time.sleep(0.1)
        return live.live_frame({"camera": [key]})[1]
    try:
        code, r = camera.start_preview({"camera": east, "minutes": 1})
        assert code == 200, r
        code, r = camera.start_preview({"camera": west, "minutes": 1, "settings": {"fps": 5}})
        assert code == 200, r
        st = camera.preview_state(None)
        assert st["running"] and [x["camera"] for x in st["list"]] == [east, west], st
        assert st["list"][0]["camera_name"] == "East" and st["list"][0]["folder"] != st["list"][1]["folder"], st
        m1, m2 = frame(east), frame(west)
        assert m1["source_label"].startswith("preview: East") and m2["source_label"].startswith("preview: West"), (m1, m2)
        code, r = camera.start_preview({"camera": west, "minutes": 1, "settings": {"fps": "x"}})   # refused: its
        assert code == 400 and camera.preview_info(west), r                                           # preview goes on
        code, r = live.compress_estimate(west)   # the measure of Start: on the preview of the camera asked
        assert code == 200 and r["source"] == "preview-simulated" and "West" in r["source_label"], r
        old = camera.preview_info(east)["pid"]
        assert camera.start_preview({"camera": east, "minutes": 1, "settings": {"fps": 2}})[0] == 200   # again
        assert camera.preview_info(east)["pid"] != old and len(camera.previews()) == 2
        with open(os.path.join(pl, "gone.toml"), "w") as f:   # a camera its driver lists but cannot open: said
            f.write('[[camera]]\nname = "Gone"\n[[camera.video]]\npath = "%s"\n' % os.path.join(tmp, "none.mkv"))
        with drivers._LOCK:
            drivers._PROBE.clear()
        code, r = camera.start_preview({"camera": "demo:%s#Gone" % os.path.join(pl, "gone.toml"), "minutes": 1})
        assert code == 500 and "stopped at once" in r["error"] and len(camera.previews()) == 2, (code, r)
        camera.stop_preview(wait=True, camera=west)
        assert [i["camera"] for i in camera.previews()] == [east]
        try:
            live.live_frame({"camera": [west]})
            raise AssertionError("a frame of a preview stopped")
        except ValueError:
            pass
        camera.stop_preview(wait=True)
        assert camera.previews() == [] and not camera.preview_state(None)["running"]
        os.makedirs(P.PREVIEWS_DIR, exist_ok=True)   # the file of a preview that ended while Campaign was down: removed
        dead = os.path.join(P.PREVIEWS_DIR, "dead.json")
        with open(dead, "w") as f:
            json.dump({"pid": 999999, "camera": east, "folder": "/nowhere", "start": 1}, f)
        assert camera.previews() == [] and not os.path.exists(dead)
        code, r = live.compress_estimate(east)   # nothing on this camera: the page opens a preview for the measure
        assert code == 409 and r["idle"], r
        # the server told to keep the previews in a folder of the nights that is read only: nothing is written there
        from meteorlink.campaign import disks
        closed = os.path.join(os.path.realpath(tmp), "nights_closed")   # (as the list of the folders names it)
        os.makedirs(closed)
        code, r = disks.set_folder({"action": "add", "path": closed})
        assert code == 200, r
        assert disks.set_folder({"action": "write", "key": r["key"], "value": False})[0] == 200
        CFG["preview_root"] = os.path.join(closed, "previews")
        code, no = camera.start_preview({"camera": east, "minutes": 1})
        assert code == 403 and "read only" in no["error"] and os.listdir(closed) == [] and camera.previews() == [], (code, no)
        # a preview does not start between a look at the mark of its folder and the writing of that mark: it waits
        # for the change in progress, then asks again
        assert disks.set_folder({"action": "write", "key": r["key"], "value": True})[0] == 200
        got = []
        with disks.CHANGE:
            t = threading.Thread(target=lambda: got.append(camera.start_preview({"camera": east, "minutes": 1})))
            t.start()
            t.join(camera.PREVIEW_EARLY_S + 2)   # (more than a preview takes to start)
            assert not got and t.is_alive() and camera.previews() == [] and os.listdir(closed) == [], got
            assert disks.set_folder({"action": "write", "key": r["key"], "value": False})[0] == 200   # marked meanwhile
        t.join(30)
        assert got and got[0][0] == 403 and "read only" in got[0][1]["error"] and os.listdir(closed) == [] and camera.previews() == [], got
        # what is left of a preview is removed when it ends: not from a folder marked read only since

        class Ended:
            pid = 999999

            def wait(self):
                return 0
        left = os.path.join(closed, "previews", "left")
        os.makedirs(os.path.join(left, "acquisition"))
        camera._reap(Ended(), left, os.path.join(tmp, "no_such_preview.json"))
        assert os.path.isdir(os.path.join(left, "acquisition")), "removed from a folder that is read only"
        assert disks.set_folder({"action": "write", "key": r["key"], "value": True})[0] == 200
        camera._reap(Ended(), left, os.path.join(tmp, "no_such_preview.json"))
        assert not os.path.exists(left)
        os.rmdir(os.path.join(closed, "previews"))
        assert disks.set_folder({"action": "write", "key": r["key"], "value": False})[0] == 200
        assert disks.set_folder({"action": "write", "key": r["key"], "value": True})[0] == 200   # ticked: it starts
        assert camera.start_preview({"camera": east, "minutes": 1})[0] == 200 and os.listdir(closed) == ["previews"]
        code, no = disks.set_folder({"action": "write", "key": r["key"], "value": False})   # and the box stays ticked under it
        assert code == 409 and "preview" in no["error"], (code, no)
        camera.stop_preview(wait=True)
        CFG["preview_root"] = os.path.join(tmp, "previews_ram")
        got = []   # the same camera asked again while its preview starts: one preview, and it is known
        with disks.CHANGE:
            t = threading.Thread(target=lambda: got.append(camera.start_preview({"camera": east, "minutes": 1})[0]))
            t.start()
            t.join(3.0)   # (it saw no preview of this camera, and waits for the lock)
            assert not got and t.is_alive(), got
            assert camera.start_preview({"camera": east, "minutes": 1})[0] == 200   # asked meanwhile: it starts
        t.join(30)
        assert got == [409] and len(camera.previews()) == 1, (got, camera.previews())
        camera.stop_preview(wait=True)
        # Start: no night in a folder that is read only, be it the one chosen or one inside the one chosen
        from meteorlink.campaign import launch
        assert disks.set_folder({"action": "write", "key": r["key"], "value": False})[0] == 200
        before = sorted(os.listdir(closed))
        plan, why = launch.plan_of({"camera": east, "night": "2026-12-28", "folder": closed, "duration_min": 5})
        assert plan is None and "cannot be written" in why and sorted(os.listdir(closed)) == before, (plan, why)
        assert disks.set_folder({"action": "write", "key": r["key"], "value": True})[0] == 200   # (it was for the mark:
        plan, why = launch.plan_of({"camera": east, "night": "2026-12-28", "folder": closed, "duration_min": 5})   # ticked, not for that)
        assert "cannot be written" not in str(why) and "read only" not in str(why) and sorted(os.listdir(closed)) == before, (plan, why)
        opened = os.path.join(os.path.realpath(tmp), "nights_open")
        os.makedirs(os.path.join(opened, "2026-12-28"))
        k_open = disks.set_folder({"action": "add", "path": opened})[1]["key"]
        k_in = disks.set_folder({"action": "add", "path": os.path.join(opened, "2026-12-28")})[1]["key"]
        assert disks.set_folder({"action": "write", "key": k_in, "value": False})[0] == 200
        plan, why = launch.plan_of({"camera": east, "night": "2026-12-28", "folder": opened, "duration_min": 5})
        assert plan is None and "is read only" in why and os.listdir(os.path.join(opened, "2026-12-28")) == [], (plan, why)
        plan, why = launch.plan_of({"camera": east, "night": "2026-12-29", "folder": opened, "duration_min": 5})
        assert "read only" not in str(why) and "cannot be written" not in str(why), (plan, why)   # (the night next to it: not for that)
        # Keep = Meteors only asked without detection: refused by hand; a scheduled evening is recorded in full, and says why
        q = {"camera": east, "night": "2026-12-29", "folder": opened, "duration_min": 5, "fmdt_off": True}
        full, why = launch.plan_of(q)
        assert full is not None and "keep" not in full, (full, why)
        # when the disk is full: the recording waits for room (nothing in the plan), or the night stops; nothing else
        assert "disk_full" not in full and "disk_full" not in launch.plan_of(dict(q, disk_full="pause"))[0]
        assert launch.plan_of(dict(q, disk_full="stop"))[0]["disk_full"] == "stop"
        plan, why = launch.plan_of(dict(q, disk_full="delete"), unattended=True)
        assert plan is None and "pause or stop" in why, (plan, why)
        plan, why = launch.plan_of(dict(q, keep="meteors"))
        assert plan is None and "Meteors only needs the detection" in why, (plan, why)
        plan, why = launch.plan_of(dict(q, keep="meteors"), unattended=True)
        assert why is None and plan["keep"]["mode"] == "full" and plan["keep"]["asked"] == "meteors" and "detection" in plan["keep"]["why"], (plan, why)
        plan, why = launch.plan_of(dict(q, keep="meteors", keep_buffer_min=2), unattended=True)
        assert plan is None and "buffer" in why, (plan, why)   # (a request that cannot be read is refused in every case)
        plan, why = launch.plan_of(dict(q, keep="meteors"), unattended="schedule")
        assert plan is None and "Meteors only needs the detection" in why, (plan, why)   # (a schedule being made: refused for the mode itself)
        # Codec: raw files unless Start asks for a video; one that cannot be made is refused by hand, recorded raw by an evening
        from meteorlink.recording import encode as _encode
        assert "codec" not in full and "codec_why" not in full, full
        with mock.patch.object(_encode, "available", lambda: None):
            plan, why = launch.plan_of(dict(q, codec="high", codec_speed="ultrafast"))
            assert why is None and plan["codec"] == {"quality": "high", "speed": "ultrafast"} and "codec_why" not in plan, (plan, why)
            plan, why = launch.plan_of(dict(q, codec="best"))
            assert plan is None and "codec" in why, (plan, why)
        with mock.patch.object(_encode, "available", lambda: "ffmpeg is not installed: no video can be encoded"):
            for un in (False, "schedule"):
                plan, why = launch.plan_of(dict(q, codec="high"), unattended=un)
                assert plan is None and "ffmpeg is not installed" in why, (plan, why)
            plan, why = launch.plan_of(dict(q, codec="high"), unattended=True)
            assert why is None and "codec" not in plan and "ffmpeg is not installed" in plan["codec_why"], (plan, why)
            assert launch.plan_of(dict(q, codec="raw"))[1] is None
        with mock.patch.object(_encode, "available", lambda: None):   # an evening that cannot keep only its meteors is recorded in full: raw, 8 bits
            plan, why = launch.plan_of(dict(q, keep="meteors", codec="high"), unattended=True)   # were chosen for the events; nor is one refused for a codec of before
            assert why is None and plan["keep"]["mode"] == "full" and "codec" not in plan and "meteors only" in plan["codec_why"], (plan, why)
            plan, why = launch.plan_of(dict(q, codec="gone"), unattended=True)
            assert why is None and "codec" not in plan and plan["codec_why"], (plan, why)
        # Ageing: only for the meteors only; refused by hand, left out of an evening with why
        plan, why = launch.plan_of(dict(q, age_days=30))
        assert plan is None and "meteors only" in why, (plan, why)
        plan, why = launch.plan_of(dict(q, age_days=30), unattended=True)
        assert why is None and "ageing" not in plan and "meteors only" in plan["ageing_why"] and "ageing" not in full, (plan, why)
        # ... and the pre-flight checks say the same before the start, as an error with its reason
        from meteorlink.campaign import checks as _checks
        for sched in (False, True):
            pf = {c["name"]: c for c in _checks.preflight(camera=east, folder=opened, night="2026-12-29", schedule=sched,
                                                           keep_mode={"keep": "meteors", "fmdt_off": True})}
            assert pf["Keep: Meteors only"]["level"] == "error" and "needs the detection" in pf["Keep: Meteors only"]["detail"], pf.get("Keep: Meteors only")
        pf = {c["name"]: c for c in _checks.preflight(camera=east, folder=opened, night="2026-12-29", keep_mode={"keep": "meteors", "keep_buffer_min": 2})}
        assert pf["Keep: Meteors only"]["level"] == "error", pf.get("Keep: Meteors only")
        for k in (k_in, k_open, r["key"]):
            assert disks.set_folder({"action": "remove", "key": k})[0] == 200
        # camera presets
        code, r = campresets.save({"driver": "demo", "name": "Slow sky", "settings": {"fps": "5"}, "model": "Demo"})
        assert code == 200 and r["presets"]["demo"][0]["settings"] == {"fps": 5.0}, r
        assert campresets.save({"driver": "demo", "name": "Slow sky", "settings": {}})[0] == 409
        assert campresets.save({"driver": "demo", "name": "Slow sky", "settings": {}, "overwrite": True})[0] == 200
        assert campresets.save({"driver": "demo", "name": "../x", "settings": {}})[0] == 400
        assert campresets.save({"driver": "demo", "name": "Bad", "settings": {"nope": 1}})[0] == 400
        assert campresets.save({"driver": "nope", "name": "X", "settings": {}})[0] == 400
        assert campresets.save({"driver": "demo", "name": "Slow_sky", "settings": {"fps": 2}})[0] == 200   # another one
        assert campresets.save({"driver": "demo", "name": "slow sky", "settings": {"fps": 3}})[0] == 200   # and another
        assert [p["name"] for p in campresets.all_presets()["demo"]] == ["Slow sky", "slow sky", "Slow_sky"] or \
            sorted(p["name"] for p in campresets.all_presets()["demo"]) == ["Slow sky", "Slow_sky", "slow sky"]
        assert campresets.delete({"driver": "demo", "name": "Slow_sky"})[0] == 200
        assert campresets.delete({"driver": "demo", "name": "slow sky"})[0] == 200
        assert campresets.delete({"driver": "demo", "name": "Slow sky"})[0] == 200
        assert campresets.all_presets()["demo"] == []
    finally:
        camera.stop_preview(wait=True)
        CFG.update(keep)
        P.PREVIEWS_DIR, P.LEGACY_PREVIEW, camera.STATE_DIR, nightctl.STATE_DIR = kept
        with drivers._LOCK:
            drivers._PROBE.clear()
    return "2 previews at once"


def test_same_camera(tmp):
    """An id of a plan of before (/dev/video0) and its link of /dev/v4l now are one camera."""
    from meteorlink.campaign import drivers, nightrun
    os.makedirs(os.path.join(tmp, "dev", "v4l", "by-id"))
    open(os.path.join(tmp, "dev", "video0"), "w").close()
    link = os.path.join(tmp, "dev", "v4l", "by-id", "usb-x-video-index0")
    os.symlink(os.path.join("..", "..", "video0"), link)
    for same in (drivers.same_camera, nightrun.same_camera):
        assert same("40123456", "40123456") and not same("40123456", "40123457")
        # paths under /dev only: here, a test folder stands for it through the realpath of each path
        assert not same(os.path.join(tmp, "dev", "video0"), link)   # not /dev: compared as text
    assert drivers.same_camera("/dev/null", "/dev/null") and not drivers.same_camera("/dev/null", "/dev/zero")


def test_v4l2_configure(tmp):
    env, video0 = fake_v4l2(tmp)
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write('exposure_us = 40000\ngain = 200\ncontrols = "gamma=150"\n')
    rc, out, err = run([V4L2, "configure", "--camera", video0, "--settings", s], env=env)
    assert rc == 0, err
    applied = json.loads(out)["applied"]
    assert applied == {"auto_exposure": 1, "exposure_time_absolute": 400, "gain": 200, "gamma": 150}, applied
    sets = [x[-1] for x in calls(env, "v4l2-ctl") if x[-1].startswith("--set-ctrl")]
    assert sets == ["--set-ctrl=auto_exposure=1", "--set-ctrl=exposure_time_absolute=400,gain=200,gamma=150"], sets
    assert not calls(env, "ffmpeg")                                   # configure never reads frames
    for text, why in (("gain = 300\n", "out of the range"), ('controls = "focus=3"\n', "no control focus")):
        with open(s, "w") as f:
            f.write(text)
        rc, _, err = run([V4L2, "configure", "--camera", video0, "--settings", s], env=env)
        assert rc == 1 and why in err, err
    with open(s, "w") as f:
        f.write("")                                                   # nothing to set: no v4l2-ctl needed
    rc, out, _ = run([V4L2, "configure", "--camera", video0, "--settings", s],
                     env=dict(env, V4L2_CTL=os.path.join(tmp, "nowhere")))
    assert rc == 0 and json.loads(out)["applied"] == {}
    # --reset: every control back to its default, auto exposure first; the exposure, inactive then, is left
    rc, out, err = run([V4L2, "configure", "--camera", video0, "--settings", s, "--reset"], env=env)
    assert rc == 0, err
    js = json.loads(out)
    assert js["reset"] == {"auto_exposure": 3, "gain": 0, "gamma": 100, "exposure_time_absolute": 400} \
        and js["applied"] == {}, js
    sets = [x[-1] for x in calls(env, "v4l2-ctl") if x[-1].startswith("--set-ctrl")][-3:]
    assert sets == ["--set-ctrl=auto_exposure=3", "--set-ctrl=gain=0", "--set-ctrl=gamma=100"], sets
    rc, out, err = run([BASLER, "configure", "--settings", s, "--reset"], env=env)   # no reset in its manifest
    assert rc != 0 and "no reset" in err, err


def test_v4l2_acquire(tmp):
    """ffmpeg reads the device with the settings, the frames are written; the device size when width = 0."""
    env, video0 = fake_v4l2(tmp)
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write('input_format = "yuyv422"\nwidth = 32\nheight = 24\nfps = 30.0\nexposure_us = 10000\n')
    out = os.path.join(tmp, "night")
    rc, _, err = run([V4L2, "acquire", "--camera", video0, "--settings", s, "--out", out, "--duration-min", "0.05"],
                     out=out, env=dict(env, FAKE_FRAMES="20", FAKE_PACE="1"))   # 3 s: 20 frames in 0.7 s, slow start included
    assert rc == 0, err
    ff = calls(env, "ffmpeg")[0]
    for x in (["-f", "v4l2"], ["-input_format", "yuyv422"], ["-video_size", "32x24"], ["-i", video0],
              ["-pix_fmt", "gray"], ["-fps_mode", "passthrough"], ["-vf", "extractplanes=y"]):   # Y as sent
        assert any(ff[k:k + 2] == x for k in range(len(ff))), (x, ff)
    s_, segs = segments(out)
    assert (s_["width"], s_["height"], s_["timestamp_source"], s_["camera_serial"]) == (32, 24, "host-monotonic", "SN1234")
    assert sum(n for _, n, _ in segs) >= 20
    sess = open_night(out)
    assert sess.frame(1) == bytes((3 + i) % 256 for i in range(32 * 24))
    assert check_log(out) >= 0
    # width 0: the size the device gives, from ffprobe
    out2 = os.path.join(tmp, "night2")
    rc, _, err = run([V4L2, "acquire", "--camera", video0, "--out", out2, "--duration-min", "0.01"], out=out2,
                     env=dict(env, FAKE_FRAMES="5"))
    assert rc == 0, err
    s2, _ = segments(out2)
    assert (s2["width"], s2["height"], s2["resulting_frame_rate"]) == (40, 30, 15.0), s2


def test_v4l2_camera_lost(tmp):
    """ffmpeg ends while the night goes on: the camera is opened again; a new size after that: exit 2."""
    env, video0 = fake_v4l2(tmp)
    out = os.path.join(tmp, "night")
    rc, stdout, err = run([V4L2, "acquire", "--camera", video0, "--out", out, "--duration-min", "0.03",
                           "--retry-s", "0.3"], out=out, env=dict(env, FAKE_FRAMES="10"))
    assert rc == 0, err
    assert "(EE) camera error: ffmpeg ended (exit 0): fake ffmpeg: device gone -> retry in 0.3 s" in err, err
    assert "opened again" in err and int(stdout.split("Camera reconnections:")[1].split()[0]) >= 2
    check_log(out)
    out2 = os.path.join(tmp, "night2")
    rc, _, err = run([V4L2, "acquire", "--camera", video0, "--out", out2, "--duration-min", "0.05", "--retry-s", "0.2"],
                     out=out2, env=dict(env, FAKE_FRAMES="5", FAKE_RESIZE="1", FAKE_LOG=os.path.join(tmp, "c2.jsonl")))
    assert rc == 2 and "frame size changed" in err, (rc, err)


def test_v4l2_refused(tmp):
    """A missing device, controls asked on AVFoundation: exit 1 and not one segment."""
    env, video0 = fake_v4l2(tmp)
    out = os.path.join(tmp, "night")
    rc, _, err = run([V4L2, "acquire", "--camera", os.path.join(tmp, "dev", "video9"), "--out", out], env=env)
    assert rc == 1 and "does not exist" in err and not os.path.exists(out), err
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write("gain = 3\n")
    rc, _, err = run([V4L2, "acquire", "--camera", "avfoundation:0", "--settings", s, "--out", out], env=env)
    assert rc == 1 and "AVFoundation" in err and not os.path.exists(out), err


def test_v4l2_avfoundation(tmp):
    """The macOS trial input: '-f avfoundation -i N:none'."""
    env, _ = fake_v4l2(tmp)
    out = os.path.join(tmp, "night")
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write("width = 32\nheight = 24\nfps = 30.0\n")
    rc, _, err = run([V4L2, "acquire", "--camera", "avfoundation:0", "--settings", s, "--out", out, "--duration-min",
                      "0.01"], out=out, env=dict(env, FAKE_FRAMES="5"))
    assert rc == 0, err
    ff = calls(env, "ffmpeg")[0]
    assert ff[ff.index("-f"):ff.index("-f") + 2] == ["-f", "avfoundation"] and ff[ff.index("-i") + 1] == "0:none", ff


def test_fmdt_false(tmp):
    """A driver whose manifest says fmdt = false (capture written first, FMDT feed later) refuses --fmdt-fifo."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    loader = importlib.machinery.SourceFileLoader("meteorlink_demo", DEMO)
    demo = importlib.util.module_from_spec(importlib.util.spec_from_loader("meteorlink_demo", loader))
    loader.exec_module(demo)
    with open(os.path.join(os.path.dirname(DEMO), "driver.toml")) as f:
        text = f.read().replace("\nfmdt = true", "\nfmdt = false")
    manifest = os.path.join(tmp, "driver.toml")
    with open(manifest, "w") as f:
        f.write(text)
    pl, out = playlist(tmp), os.path.join(tmp, "night")
    saved = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1)}
    err = io.StringIO()
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            rc = demo.mldriver.main(manifest, demo.DemoDriver(), ["acquire", "--camera", pl, "--out", out,
                                                                   "--fmdt-fifo", os.path.join(tmp, "fifo")])
            rc2 = demo.mldriver.main(manifest, demo.DemoDriver(), ["acquire", "--camera", pl, "--out", out])
    finally:
        for sig, h in saved.items():
            signal.signal(sig, h)
    assert rc == 1 and "does not feed FMDT yet" in err.getvalue() and rc2 == 0, (rc, rc2, err.getvalue())


# ------------------------------------------------------------------------------------------------------------------ #
# Compressed segments
# ------------------------------------------------------------------------------------------------------------------ #

def test_compressed_segments(tmp):
    """--compress zstd|lz4: seg_*.binz read back byte for byte; a codec this machine cannot write: exit 1, nothing."""
    if needs_ffmpeg():
        return needs_ffmpeg()
    pl = playlist(tmp)
    rc, out, _ = run([DEMO, "check", "--camera", pl])
    codecs = json.loads(out)["codecs"]
    assert codecs[0] == "none" and set(codecs) <= {"none", "zstd", "lz4"}, codecs
    want = decode(os.path.join(tmp, "a.mkv")) + decode(os.path.join(tmp, "b.mkv"))
    done = []
    for codec in ("zstd", "lz4"):
        night = os.path.join(tmp, "night_" + codec)
        rc, stdout, err = run([DEMO, "acquire", "--camera", pl, "--out", night, "--compress", codec, "--segment-s", "0.05",
                               "--compress-level", "3"], out=night)
        if codec not in codecs:
            assert rc == 1 and "not possible on this machine" in err and not os.path.exists(night), (rc, err)
            continue
        assert rc == 0, err
        s, segs = segments(night)
        assert s["compression"] == codec and s["compression_level"] == 3
        assert all(b.endswith(".binz") for b, _, _ in segs) and sum(n for _, n, _ in segs) == 20
        assert b"".join(open_night(night).frame(i) for i in range(20)) == want
        assert "Compression:          %s (ratio" % codec in stdout
        done.append(codec)
    return "written and read back: %s" % (", ".join(done) or "none (no codec library)")


# ------------------------------------------------------------------------------------------------------------------ #
# Direct reader of the V4L2 driver, on a fake kernel
# ------------------------------------------------------------------------------------------------------------------ #

def load_v4l2(env):
    """The V4L2 driver as a module of this process (its file has no .py), with the variables of env."""
    os.environ.update(env)
    loader = importlib.machinery.SourceFileLoader("meteorlink_v4l2", V4L2)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("meteorlink_v4l2", loader))
    loader.exec_module(mod)
    return mod


class FakeBuffer(bytearray):
    def close(self):
        pass


class FakeKernel:
    """What a UVC webcam answers through V4L2: its formats, a size and a rate, N buffers; frames whose luma at (x, y)
    of frame k is (5k + x + y) mod 256. The sequence jumps by 3 after frame 4 (2 frames lost by the device); after
    `frames` frames the device is gone (ENODEV). Every request is recorded."""

    def __init__(self, mod, formats=("YUYV", "MJPG"), size=(64, 48), pad=16, frames=12):
        self.m, self.formats, self.size, self.pad, self.frames = mod, formats, size, pad, frames
        self.calls, self.queue, self.bufs, self.k, self.fps = [], [], [], 0, (1, 30)
        self.opened = 0

    def open(self, path):
        if not os.path.exists(path):
            raise FileNotFoundError(errno.ENOENT, "No such file or directory")
        self.opened += 1
        return 77

    def wait(self, fd, timeout):
        return True

    def close(self, fd):
        self.calls.append("close")

    def mmap(self, fd, length, offset):
        return self.bufs[offset // length]

    def ioctl(self, fd, req, buf):
        m = self.m
        name = {v: k for k, v in vars(m).items() if k.startswith("VIDIOC_")}[req]
        self.calls.append(name)
        assert fd == 77 and len(buf) == {m.VIDIOC_STREAMON: 4, m.VIDIOC_STREAMOFF: 4}.get(req, len(buf))
        if req == m.VIDIOC_QUERYCAP:
            buf[:] = m.CAPABILITY.pack(b"uvcvideo", b"Fake UVC Camera", b"usb-0000:00:14.0-1", 0x60000,
                                       0x84a00001 | m.CAP_DEVICE_CAPS, 0x04200001)
        elif req == m.VIDIOC_ENUM_FMT:
            i = m.FMTDESC.unpack(buf)[0]
            if i >= len(self.formats):
                raise OSError(errno.EINVAL, "Invalid argument")
            buf[:] = m.FMTDESC.pack(i, 1, 0, b"fake", m.fourcc(self.formats[i]), 0)
        elif req in (m.VIDIOC_G_FMT, m.VIDIOC_S_FMT):
            assert len(buf) == m.FORMAT_SIZE
            p = list(m.PIX.unpack(bytes(buf[:m.PIX.size])))
            if req == m.VIDIOC_S_FMT:
                self.size, self.code = (p[1], p[2]), m.fourcc_text(p[3])
            else:
                self.code = "YUYV"
            w, h = self.size
            step = m.LUMA.get(self.code, (0, 2))[1]
            self.bpl = w * step + self.pad
            p[1:7] = [w, h, m.fourcc(self.code), 1, self.bpl, self.bpl * h]
            buf[:m.PIX.size] = m.PIX.pack(*p)
        elif req in (m.VIDIOC_G_PARM, m.VIDIOC_S_PARM):
            p = list(m.PARM.unpack(bytes(buf[:m.PARM.size])))
            if req == m.VIDIOC_S_PARM:
                self.fps = (p[3], p[4])
            p[1], p[3], p[4] = m.CAP_TIMEPERFRAME, self.fps[0], self.fps[1]
            buf[:m.PARM.size] = m.PARM.pack(*p)
        elif req == m.VIDIOC_REQBUFS:
            n = m.REQBUFS.unpack(buf)[0]
            self.bufs = [FakeBuffer(self.bpl * self.size[1]) for _ in range(n)]
            self.queue = []
        elif req == m.VIDIOC_QUERYBUF:
            b = list(m.BUFFER.unpack(buf))
            b[10], b[11] = b[0] * len(self.bufs[0]), len(self.bufs[0])   # m.offset, length
            buf[:] = m.BUFFER.pack(*b)
        elif req == m.VIDIOC_QBUF:
            self.queue.append(m.BUFFER.unpack(buf)[0])
        elif req == m.VIDIOC_DQBUF:
            if self.k >= self.frames:
                raise OSError(errno.ENODEV, "No such device")
            i = self.queue.pop(0)
            w, h = self.size
            start, step = m.LUMA[self.code]
            data = self.bufs[i]
            data[:] = bytes(128 for _ in range(len(data)))
            for y in range(h):
                row = bytes((5 * self.k + x + y) % 256 for x in range(w))
                data[y * self.bpl + start:y * self.bpl + start + w * step:step] = row
            seq = self.k + (2 if self.k > 4 else 0)
            t = time.monotonic_ns()
            b = list(m.BUFFER.unpack(buf))
            b[0], b[2], b[3], b[5], b[6], b[8] = i, len(data), m.BUF_FLAG_TIMESTAMP_MONOTONIC, t // 10**9, t % 10**9 // 1000, seq
            buf[:] = m.BUFFER.pack(*b)
            self.k += 1
        return buf


def fake_frame(k, w, h):
    return b"".join(bytes((5 * k + x + y) % 256 for x in range(w)) for y in range(h))


def run_inprocess(mod, argv):
    """mldriver.main of the driver module, here: (exit status, stdout, stderr); the signal handlers put back after."""
    saved = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGUSR1)}
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = mod.mldriver.main(os.path.join(os.path.dirname(V4L2), "driver.toml"), mod.V4l2Driver(), argv)
    finally:
        for sig, h in saved.items():
            signal.signal(sig, h)
    return rc, out.getvalue(), err.getvalue()


def test_v4l2_direct_layouts(tmp):
    """The ioctl numbers and structure sizes of the direct reader are those of linux/videodev2.h on 64 bits."""
    env, _ = fake_v4l2(tmp)
    m = load_v4l2(env)
    want = {"VIDIOC_QUERYCAP": 0x80685600, "VIDIOC_ENUM_FMT": 0xc0405602, "VIDIOC_G_FMT": 0xc0d05604,
            "VIDIOC_S_FMT": 0xc0d05605, "VIDIOC_REQBUFS": 0xc0145608, "VIDIOC_QUERYBUF": 0xc0585609,
            "VIDIOC_QBUF": 0xc058560f, "VIDIOC_DQBUF": 0xc0585611, "VIDIOC_STREAMON": 0x40045612,
            "VIDIOC_STREAMOFF": 0x40045613, "VIDIOC_G_PARM": 0xc0cc5615, "VIDIOC_S_PARM": 0xc0cc5616}
    for k, v in want.items():
        assert getattr(m, k) == v, (k, hex(getattr(m, k)), hex(v))
    assert (m.CAPABILITY.size, m.FMTDESC.size, m.REQBUFS.size, m.BUFFER.size) == (104, 64, 20, 88)
    assert m.fourcc("YUYV") == 0x56595559 and m.fourcc_text(0x59455247) == "GREY"
    yuyv = bytes(v for x in range(4) for v in (x * 10, 128))
    assert m.luma(yuyv, "YUYV", 4, 1, 8) == bytes([0, 10, 20, 30])
    assert m.luma(bytes([1, 2, 9, 9, 3, 4, 9, 9]), "GREY", 2, 2, 4) == bytes([1, 2, 3, 4])   # padded rows


def test_v4l2_direct_acquire(tmp):
    """reader = direct: the sequence of the device gives the gaps, the kernel time the Local_UT; the device gone is a
    lost camera, opened again."""
    env, video0 = fake_v4l2(tmp)
    m = load_v4l2(env)
    m.KERNEL = k = FakeKernel(m)
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write('reader = "direct"\nwidth = 64\nheight = 48\nfps = 25.0\n')
    out = os.path.join(tmp, "night")
    t0 = time.time()
    rc, stdout, err = run_inprocess(m, ["acquire", "--camera", video0, "--settings", s, "--out", out,
                                        "--duration-min", "0.01", "--retry-s", "0.2", "--status-s", "0.01"])
    assert rc == 0, err
    os.makedirs(os.path.join(out, "acquisition"), exist_ok=True)
    with open(log_path(out), "w") as f:
        f.write(err)
    check_log(out)
    assert not any(c.startswith("ffmpeg") for c in calls(env)), "reader direct must not run ffmpeg"
    assert k.calls[:4] == ["VIDIOC_QUERYCAP", "VIDIOC_ENUM_FMT", "VIDIOC_ENUM_FMT", "VIDIOC_ENUM_FMT"], k.calls[:4]
    assert "VIDIOC_STREAMON" in k.calls and "VIDIOC_STREAMOFF" in k.calls and k.opened >= 2
    assert k.fps == (1000, 25000) and k.code == "YUYV"
    sess, segs = segments(out)
    assert sess["timestamp_source"] == "kernel-monotonic" and sess["resulting_frame_rate"] == 25.0
    assert sess["settings"]["reader"] == "direct" and sess["settings"]["input_format"] == "YUYV"
    rows = [r.split(",") for _, _, rr in segs for r in rr]
    assert [int(r[1]) for r in rows[:12]] == [0, 1, 2, 3, 4, 7, 8, 9, 10, 11, 12, 13], rows[:12]
    assert "Camera gaps (BlockID):2" in stdout and "(EE) camera error: " in err and "No such device" in err
    night = open_night(out)
    assert night.frame(0) == fake_frame(0, 64, 48) and night.frame(6) == fake_frame(6, 64, 48)
    assert t0 - 1 < night.time_of(0) < time.time() + 1
    return "%d frames, %d opens of the device" % (len(rows), k.opened)


def test_v4l2_direct_refused(tmp):
    """reader = direct with a device that gives MJPEG only, or a size it does not give: exit 1, nothing written."""
    env, video0 = fake_v4l2(tmp)
    m = load_v4l2(env)
    s = os.path.join(tmp, "s.toml")
    out = os.path.join(tmp, "night")
    for text, kernel, why in (('reader = "direct"\n', FakeKernel(m, formats=("MJPG",)), "the direct reader takes"),
                              ('reader = "direct"\ninput_format = "mjpeg"\n', FakeKernel(m), "uncompressed formats only"),
                              ('reader = "direct"\nwidth = 640\nheight = 480\n', FakeKernel(m, size=(320, 240)),
                               "choose a size it offers")):
        with open(s, "w") as f:
            f.write(text)
        m.KERNEL = kernel
        if "640" in text:   # this device answers S_FMT with its own size
            orig = kernel.ioctl

            def ioctl(fd, req, buf, orig=orig, kernel=kernel):
                r = orig(fd, req, buf)
                if req == m.VIDIOC_S_FMT:
                    kernel.size = (320, 240)
                    p = list(m.PIX.unpack(bytes(buf[:m.PIX.size])))
                    p[1], p[2] = 320, 240
                    buf[:m.PIX.size] = m.PIX.pack(*p)
                return r
            kernel.ioctl = ioctl
        rc, _, err = run_inprocess(m, ["acquire", "--camera", video0, "--settings", s, "--out", out])
        assert rc == 1 and why in err and not os.path.exists(out), (text, rc, err)
        assert kernel.calls[-1] == "close", kernel.calls   # the device is closed again
    with open(s, "w") as f:
        f.write('reader = "direct"\n')
    rc, _, err = run([V4L2, "acquire", "--camera", "avfoundation:0", "--settings", s, "--out", out], env=env)
    assert rc == 1 and "reader = ffmpeg" in err and not os.path.exists(out), err


# ------------------------------------------------------------------------------------------------------------------ #
# Basler driver, around a fake basler_acquire
# ------------------------------------------------------------------------------------------------------------------ #

FAKE_BASLER = r"""
import json, os, signal, sys, time
a = sys.argv[1:]
log = os.environ["FAKE_LOG"]
cfg = a[a.index("--config") + 1] if "--config" in a else None
with open(log, "a") as f:
    f.write(json.dumps({"argv": a, "camemu": os.environ.get("PYLON_CAMEMU"),
                        "black": [l for l in open(cfg).read().splitlines() if l.startswith("BlackLevel\t")] if cfg else None}) + "\n")
def say(m):
    sys.stderr.write("[%s] %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), m)); sys.stderr.flush()
if "--help" in a:
    print("Usage: basler_acquire ...\n                         Codecs built in: none zstd")
    if os.environ.get("FAKE_FEATURES"):   # (a program of before this line existed says nothing)
        print("  --no-segment-lines     No log line per segment\nContract features: " + os.environ["FAKE_FEATURES"])
    sys.exit(1)
if "--list" in a:
    if os.environ.get("FAKE_LIST_FAIL"):
        say("(EE) pylon: no transport layer"); sys.exit(1)
    cams = json.loads(os.environ.get("FAKE_LIST") or '[{"serial": "40123456", "model": "acA1920-40um", "device_class": "BaslerUsb"}]')
    if os.environ.get("PYLON_CAMEMU"):
        cams.append({"serial": "0815-0000", "model": "Emulation", "device_class": "BaslerCamEmu"})
    print(json.dumps({"cameras": cams})); sys.exit(0)
if "--limits" in a:   # as the acA2040-55um of meteor, or the emulator
    if os.environ.get("FAKE_LIMITS_FAIL"):
        say("(EE) The device is controlled by another application"); sys.exit(1)
    if os.environ.get("PYLON_CAMEMU"):
        print(json.dumps({"serial": "0815-0000", "model": "Emulation", "pixel_format": "Mono8",
                          "exposure_us": {"min": 1, "max": 10000000, "step": 0.1}, "gain_db": {"min": 0, "max": 48.0000000435},
                          "pixel_formats": ["Mono8", "Mono12", "Mono16"], "black_level": {"Mono8": {"min": 0, "max": 1023}}}))
    else:
        print(json.dumps({"serial": a[a.index("--serial") + 1], "model": "acA2040-55um", "pixel_format": "Mono12p",
                          "exposure_us": {"min": 27, "max": 10000000, "step": 1}, "gain_db": {"min": 0, "max": 24},
                          "gamma": {"min": 0, "max": 3.99998474121}, "fps": {"min": 0.0029, "max": 1000000},
                          "pixel_formats": ["Mono8", "Mono12p", "Mono12"],
                          "black_level": {"Mono8": {"min": 0, "max": 31.9375, "step": 0.0625},
                                          "Mono12p": {"min": 0, "max": 511, "step": 1}, "Mono12": {"min": 0, "max": 511, "step": 1}}}))
    sys.exit(0)
if os.environ.get("FAKE_REFUSE"):
    say("(EE) camera configuration failed: PixelFormat not available"); sys.exit(1)
if "--configure-only" in a:
    if "--save-pfs" in a:
        open(a[a.index("--save-pfs") + 1], "w").write("# saved by the fake\nExposureTime\t40000\n")
    say("(II) camera settings: acA1920-40um SN 40123456 | 1920x1200 Mono12p | exposure=40000 us"); sys.exit(0)
night = a[a.index("--night-dir") + 1]
stop = []
signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
for d in ("recording", "acquisition", "config"):
    os.makedirs(os.path.join(night, d), exist_ok=True)
json.dump({"width": 4, "height": 2, "pixel_format": "Mono8", "frame_bytes": 8, "resulting_frame_rate": 5},
          open(os.path.join(night, "acquisition", "session_20261219_200000.000000.json"), "w"))
say("(II) camera acA1920-40um SN 40123456 opened")
k, end = 0, time.monotonic() + float(os.environ.get("FAKE_SECONDS", "1"))
while not stop and time.monotonic() < end:
    name = os.path.join(night, "recording", "seg_20261219_2000%02d.000000" % k)
    open(name + ".bin", "wb").write(b"\x07" * 8)
    open(name + ".csv", "w").write("Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n")
    say("grabbed=%d gaps=0 err=0 overflow=0 | disk: written=%d (5.0 fps) free=100.0GB pool_free=16/16" % (k, k))
    k += 1
    time.sleep(0.2)
say("(II) stopping, flushing queues...")
open(os.path.join(night, "acquisition", "summary_20261219_200100.000000.txt"), "w").write("ACQUISITION SUMMARY\n")
sys.exit(0)
"""


def fake_basler(tmp):
    """A fake basler_acquire and a fake /sys/bus/usb/devices (a Basler camera on USB 3, a mouse)."""
    usb, prog = os.path.join(tmp, "usb"), os.path.join(tmp, "basler_acquire")
    for n, vendor, product, serial, speed in (("2-1", "2676", "acA1920-40um", "40123456", "5000"),
                                              ("1-3", "046d", "USB Mouse", "", "12")):
        os.makedirs(os.path.join(usb, n))
        for k, v in (("idVendor", vendor), ("product", product), ("serial", serial), ("speed", speed)):
            with open(os.path.join(usb, n, k), "w") as f:
                f.write(v + "\n")
    with open(prog, "w") as f:
        f.write("#!%s\n%s" % (sys.executable, textwrap.dedent(FAKE_BASLER)))
    os.chmod(prog, 0o755)
    return {"METEORLINK_USB_SYSFS": usb, "METEORLINK_BASLER_BIN": prog, "FAKE_LOG": os.path.join(tmp, "calls.jsonl"),
            "METEORLINK_BASLER_CACHE": os.path.join(tmp, "cache", "basler_cameras.json")}


def basler_calls(env, what=None):
    """The calls of the fake program: acquisitions and configurations, or what = "--list"."""
    with open(env["FAKE_LOG"]) as f:
        calls = [json.loads(line) for line in f if '"--help"' not in line]
    return [c for c in calls if ("--list" in c["argv"]) == (what == "--list") and ("--limits" in c["argv"]) == (what == "--limits")]


def usb_device(env, port, serial, speed, product="acA1920-40um"):
    d = os.path.join(env["METEORLINK_USB_SYSFS"], port)
    os.makedirs(d, exist_ok=True)
    for k, v in (("idVendor", "2676"), ("product", product), ("serial", serial), ("speed", speed)):
        with open(os.path.join(d, k), "w") as f:
            f.write(v + "\n")


def probe_ids(env, **more):
    rc, out, err = run([BASLER, "probe"], env=dict(env, **more))
    assert rc == 0, err
    return [(c["id"], c.get("usb_mbps"), bool(c.get("problem"))) for c in json.loads(out)["cameras"]]


def test_basler_limits(tmp):
    """probe: the ranges of each camera, read once (--limits) when the list of pylon is made, kept by serial; a camera
    that cannot be opened has none, and is tried again with the next list."""
    env = fake_basler(tmp)
    rc, out, err = run([BASLER, "probe"], env=dict(env, FAKE_LIMITS_FAIL="1"))
    assert rc == 0 and not any("limits" in c for c in json.loads(out)["cameras"]), out   # held by another program
    os.remove(env["METEORLINK_BASLER_CACHE"])   # the next list
    rc, out, err = run([BASLER, "probe"], env=env)
    cams = {c["id"]: c for c in json.loads(out)["cameras"]}
    assert cams["40123456"]["limits"] == {
        "exposure_us": {"min": 27, "max": 10000000, "step": 1}, "gain": {"min": 0, "max": 24},
        "pixel_format": {"choices": ["Mono8", "Mono12p", "Mono12"]},
        "black_level": {"by": {"pixel_format": {"Mono8": {"min": 0, "max": 31.9375, "step": 0.0625},
                                                "Mono12p": {"min": 0, "max": 511, "step": 1},
                                                "Mono12": {"min": 0, "max": 511, "step": 1}}}}}, cams["40123456"]["limits"]
    emu = cams["emulator"]["limits"]   # the emulator records Mono8 only; an exposure step under 1 us is not kept
    assert emu["pixel_format"] == {"choices": ["Mono8"]} and emu["exposure_us"] == {"min": 1, "max": 10000000}, emu
    assert emu["gain"] == {"min": 0, "max": 48}, emu
    n = len(basler_calls(env, "--limits"))
    assert n == 4 and all(("--serial" in c["argv"]) for c in basler_calls(env, "--limits")), basler_calls(env, "--limits")   # 2 refused, 2 read
    c = json.load(open(env["METEORLINK_BASLER_CACHE"]))
    c["t"] = 0   # the list made again: the ranges are not read again
    json.dump(c, open(env["METEORLINK_BASLER_CACHE"], "w"))
    rc, out, err = run([BASLER, "probe"], env=env)
    assert len(basler_calls(env, "--list")) == 3 and len(basler_calls(env, "--limits")) == n
    assert json.loads(out)["cameras"][0]["limits"]["gain"] == {"min": 0, "max": 24}


def test_basler_list(tmp):
    """probe: the list of pylon (its serials), with the port and speed of USB; kept in a cache; USB 2 is a problem."""
    env = fake_basler(tmp)
    assert probe_ids(env) == [("40123456", 5000, False), ("emulator", None, False)]
    assert len(basler_calls(env, "--list")) == 1
    assert probe_ids(env) == [("40123456", 5000, False), ("emulator", None, False)]
    assert len(basler_calls(env, "--list")) == 1              # the cache: the USB devices have not changed
    usb_device(env, "2-1", "40123456", "480")                 # the same camera, now on USB 2 (speed only)
    assert probe_ids(env) == [("40123456", 480, True), ("emulator", None, False)]
    assert len(basler_calls(env, "--list")) == 1              # the same port and serial: the cache still
    rc, out, _ = run([BASLER, "probe"], env=env)
    c = json.loads(out)["cameras"][0]
    assert "USB 3 port" in c["problem"] and c["alert"] == "error", c
    rc, out, _ = run([BASLER, "check", "--camera", "40123456"], env=env)
    assert {c["name"]: c["level"] for c in json.loads(out)["checks"]}["usb3"] == "warn"
    usb_device(env, "2-1", "40123456", "5000")
    usb_device(env, "2-2", "40999999", "5000", "acA2040-55um")   # a second camera plugged: listed again
    two = '[{"serial": "40123456", "model": "acA1920-40um", "device_class": "BaslerUsb"}, ' \
          '{"serial": "40999999", "model": "acA2040-55um", "device_class": "BaslerUsb", "user_name": "east"}]'
    assert probe_ids(env, FAKE_LIST=two) == [("40123456", 5000, False), ("40999999", 5000, False), ("emulator", None, False)]
    assert len(basler_calls(env, "--list")) == 2
    shutil.rmtree(os.path.join(env["METEORLINK_USB_SYSFS"], "2-2"))   # unplugged: listed again, without it
    assert probe_ids(env) == [("40123456", 5000, False), ("emulator", None, False)]
    # a list of before (a night runs: the cache is kept) that names an unplugged camera first: not listed
    c = json.load(open(env["METEORLINK_BASLER_CACHE"]))
    c["cameras"] = json.loads(two)[::-1]
    c["t"] = time.time()
    json.dump(c, open(env["METEORLINK_BASLER_CACHE"], "w"))
    assert probe_ids(env) == [("40123456", 5000, False), ("emulator", None, False)]
    # a cache of another form (written by hand, or broken): ignored, made again
    for bad in ('{"t": "x", "usb": [], "bin": "%s"}' % env["METEORLINK_BASLER_BIN"], '[1]', '{"t": 1e12, "usb": [["2-1", "40123456"]], '
                '"bin": "%s", "cameras": [1]}' % env["METEORLINK_BASLER_BIN"]):
        open(env["METEORLINK_BASLER_CACHE"], "w").write(bad)
        n = len(basler_calls(env, "--list"))
        assert probe_ids(env) == [("40123456", 5000, False), ("emulator", None, False)], bad
        assert len(basler_calls(env, "--list")) == n + 1, bad
    # the serial of pylon written differently from the one of USB: one camera on each side, the id of pylon
    os.remove(env["METEORLINK_BASLER_CACHE"])
    rc, out, _ = run([BASLER, "probe"], env=dict(env, FAKE_LIST='[{"serial": "23456789", "model": "acA1920-40um", "device_class": "BaslerUsb"}]'))
    c = json.loads(out)["cameras"][0]
    assert c["id"] == "23456789" and c["usb_mbps"] == 5000 and "USB serial 40123456" in c["detail"], c
    # pylon fails: the cameras on USB, by their USB serial, and why; tried again soon (not in 10 min)
    os.remove(env["METEORLINK_BASLER_CACHE"])
    rc, out, _ = run([BASLER, "probe"], env=dict(env, FAKE_LIST_FAIL="1"))
    c = json.loads(out)["cameras"][0]
    assert rc == 0 and c["id"] == "40123456" and "no transport layer" in c["detail"], c
    assert json.load(open(env["METEORLINK_BASLER_CACHE"]))["ttl"] == 30
    # a camera seen by pylon only (no USB of Linux here: GigE, or macOS)
    os.remove(env["METEORLINK_BASLER_CACHE"])
    shutil.rmtree(env["METEORLINK_USB_SYSFS"])
    assert probe_ids(env, FAKE_LIST='[{"serial": "22000001", "model": "acA1300-60gm", "device_class": "BaslerGigE"}]') == [
        ("22000001", None, False), ("emulator", None, False)]


def opt(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def test_campaign_side(tmp):
    """Campaign: the shipped .pfs offered as configs/x.pfs (and found by the driver); the segment length, free space and
    RAM pool of Start; the cameras with a problem (USB 2) for the notification center."""
    from meteorlink.campaign import drivers, launch
    d = drivers.get("basler")
    assert d["manifest"]["ram_mb"] == 4096
    files = drivers.setting_files(d)["pfs"]
    assert {f["value"] for f in files if f["source"] == "driver"} >= {"configs/acA1920-40um_meteor.pfs", "configs/acA2040-55um_meteor.pfs"}, files
    env = fake_basler(tmp)
    keep = drivers.user_files_dir   # a file saved from the page (in the folder of this test): offered
    drivers.user_files_dir = lambda name: os.path.join(tmp, "saved", name)
    try:
        saved = os.path.join(tmp, "saved", "basler", "zz_test_saved.pfs")
        os.makedirs(os.path.dirname(saved))
        open(saved, "w").write("# test\n")
        assert {"value": saved, "label": "zz_test_saved.pfs (saved from this page)", "source": "saved"} in \
            drivers.setting_files(d)["pfs"]
    finally:
        drivers.user_files_dir = keep
    for pfs in ("configs/acA2040-55um_meteor.pfs", "acA2040-55um_meteor.pfs"):   # the bare name of before still found
        s = os.path.join(tmp, "s.toml")
        with open(s, "w") as f:
            f.write('pfs = "%s"\n' % pfs)
        rc, out, err = run([BASLER, "check", "--camera", "40123456", "--settings", s], env=env)
        c = {x["name"]: x for x in json.loads(out)["checks"]}["pfs"]
        assert c["level"] == "ok" and c["detail"].endswith(os.path.join("configs", "acA2040-55um_meteor.pfs")), c
    assert launch.recording_options({}) == ({}, None)
    assert launch.recording_options({"segment_s": "60", "min_free_gb": "5.5", "ram_mb": 512, "x": 1}) == (
        {"segment_s": 60, "min_free_gb": 5.5, "ram_mb": 512}, None)
    for bad, what in (({"segment_s": "5"}, "segment length"), ({"segment_s": "60.5"}, "segment length"),
                      ({"min_free_gb": "-1"}, "free space"), ({"ram_mb": "32"}, "RAM frame pool"),
                      ({"ram_mb": "nan"}, "RAM frame pool"), ({"ram_mb": str(launch.mem_mb() - 1000)}, "1.5 GB left")):
        rec, err = launch.recording_options(bad)
        assert rec is None and what in err, (bad, err)
    rec, err = launch.recording_options({}, default_ram_mb=launch.mem_mb())   # the driver's pool counts too
    assert rec is None and "the driver's" in err, err
    assert launch.recording_options({"ram_mb": 256}, default_ram_mb=launch.mem_mb()) == ({"ram_mb": 256}, None)
    with drivers._LOCK:
        drivers._PROBE.clear()
        drivers._PROBE["basler"] = (time.time(), {"cameras": [{"id": "40123456", "model": "acA1920-40um", "serial": "40123456",
                                                               "problem": "on a USB 2 port (480 Mb/s)", "alert": "error"}], "error": None})
        drivers._PROBE["demo"] = (time.time(), {"cameras": [{"id": "x", "model": "Demo", "problem": "video not found"}], "error": None})
        drivers._LOOK.update(t=time.time(), busy=False)   # no look in the background in this test
    assert drivers.camera_problems() == [{"key": "basler:40123456", "label": "acA1920-40um SN 40123456", "level": "error",
                                          "problem": "on a USB 2 port (480 Mb/s)"}]   # a problem without alert: Start only
    assert drivers.camera_problems(night_driver="demo") == []
    with drivers._LOCK:
        drivers._PROBE.clear()


def test_basler_probe_check_configure(tmp):
    env = fake_basler(tmp)
    rc, out, err = run([BASLER, "probe"], env=env)
    cams = json.loads(out)["cameras"]
    assert rc == 0 and [(c["id"], c["model"], c["simulated"]) for c in cams] == [
        ("40123456", "acA1920-40um", False), ("emulator", "pylon camera emulator (test pattern)", True)], (out, err)
    rc, out, _ = run([BASLER, "check", "--camera", "40123456"], env=env)
    r = json.loads(out)
    checks = {c["name"]: c["level"] for c in r["checks"]}
    assert rc == 0 and checks["program"] == checks["camera"] == checks["usb3"] == checks["pfs"] == "ok", r
    assert r["codecs"] == ["none", "zstd"], r["codecs"]                 # from the --help of the program
    # ... as what the program does beyond the files: a program built before it said so is given nothing by the
    # driver around it, and what this library does not know is not passed on
    assert r["features"] == [], r["features"]
    rc, out, _ = run([BASLER, "check", "--camera", "40123456"], env=dict(env, FAKE_FEATURES="segment_lines later"))
    assert rc == 0 and json.loads(out)["features"] == ["segment_lines"], out
    rc, out, _ = run([BASLER, "check", "--camera", "40123456"], env=dict(env, FAKE_FEATURES="fmdt_run segment_lines"))
    assert json.loads(out)["features"] == ["fmdt_run", "segment_lines"] and json.loads(out)["codecs"] == ["none", "zstd"], out
    rc, out, _ = run([BASLER, "check", "--camera", "999"], env=env)
    assert rc == 1 and {c["name"]: c["level"] for c in json.loads(out)["checks"]}["camera"] == "error"
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write('black_level = 3.0\ngain = "18"\n')
    rc, out, err = run([BASLER, "configure", "--camera", "40123456", "--settings", s], env=env)
    assert rc == 0 and json.loads(out)["applied"]["camera_settings"].startswith("acA1920-40um SN 40123456"), (out, err)
    c = basler_calls(env)[-1]
    a = c["argv"]
    assert a[0] == "--configure-only" and opt(a, "--serial") == "40123456" and opt(a, "--gain") == "18"
    assert opt(a, "--pixel-format") == "Mono12p" and opt(a, "--fps") == "25" and opt(a, "--gamma") == "1"
    assert "--exposure-us" not in a                                     # the exposure of the .pfs
    assert c["black"] == ["BlackLevel\t{BlackLevelSelector=All}\t3.00000"], c["black"]   # a copy with the black level
    assert not os.path.exists(opt(a, "--config"))                        # the copy is gone
    rc, _, err = run([BASLER, "configure", "--camera", "40123456"], env=dict(env, FAKE_REFUSE="1"))
    assert rc == 1 and "PixelFormat not available" in err, err
    # configure --save: the configuration the camera took, as a .pfs (save_file = "pfs" of the manifest)
    saved = os.path.join(tmp, "mine.pfs")
    rc, out, err = run([BASLER, "configure", "--camera", "40123456", "--settings", s, "--save", saved], env=env)
    assert rc == 0 and json.loads(out)["saved"] == saved and os.path.isfile(saved), (out, err)
    assert opt(basler_calls(env)[-1]["argv"], "--save-pfs") == saved
    rc, _, err = run([BASLER, "configure", "--camera", "40123456", "--save", os.path.join(tmp, "mine.txt")], env=env)
    assert rc == 1 and ".pfs file is needed" in err, err


def test_basler_pfs_auto(tmp):
    """pfs = "auto" (the default): the shipped .pfs of the model of the camera; a model with none: no .pfs, and the
    exposure of a whole frame at the rate asked."""
    env = fake_basler(tmp)
    rc, out, err = run([BASLER, "configure", "--camera", "40123456"], env=env)   # acA1920-40um: its own .pfs
    a = basler_calls(env)[-1]["argv"]
    assert rc == 0 and opt(a, "--config").endswith(os.path.join("configs", "acA1920-40um_meteor.pfs")), (a, err)
    assert "--exposure-us" not in a
    other = dict(env, FAKE_LIST='[{"serial": "40123456", "model": "acA1300-60gm", "device_class": "BaslerUsb"}]')
    os.remove(env["METEORLINK_BASLER_CACHE"])
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write("fps = 20.0\n")
    rc, out, err = run([BASLER, "configure", "--camera", "40123456", "--settings", s], env=other)
    a = basler_calls(env)[-1]["argv"]
    assert rc == 0 and "--config" not in a and opt(a, "--exposure-us") == "50000", (a, err)
    rc, out, _ = run([BASLER, "check", "--camera", "40123456", "--settings", s], env=other)
    c = {x["name"]: x for x in json.loads(out)["checks"]}["pfs"]
    assert c["level"] == "ok" and "none shipped for this model (auto)" in c["detail"] and "50000 us" in c["detail"], c


def test_basler_acquire(tmp):
    """acquire: the options of the program, the settings file in config/ once the camera is open, SIGTERM passed on."""
    env = fake_basler(tmp)
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write('pixel_format = "Mono8"\nexposure_us = 39800\n')
    out = os.path.join(tmp, "night")
    until = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + 3600))
    p = start([BASLER, "acquire", "--camera", "40123456", "--settings", s, "--out", out, "--until", until,
               "--fmdt-fifo", os.path.join(tmp, "fifo"), "--fmdt-black", "auto", "--compress", "zstd",
               "--segment-s", "120"], out, env=dict(env, FAKE_SECONDS="30"))
    time.sleep(1.5)
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=10) == 0
    a = basler_calls(env)[-1]["argv"]
    for k, v in (("--night-dir", out), ("--until", until), ("--fmdt-fifo", os.path.join(tmp, "fifo")),
                 ("--fmdt-black", "auto"), ("--compress", "zstd"), ("--segment-s", "120"), ("--status-s", "10"),
                 ("--exposure-us", "39800"), ("--pixel-format", "Mono8"), ("--serial", "40123456")):
        assert opt(a, k) == v, (k, opt(a, k), a)
    assert "--fmdt-shift" not in a and "--duration-min" not in a
    assert "--ram-mb" not in a   # a night: the pool of basler_acquire itself (4096 MB, as the nights of 2026)
    assert "--no-segment-lines" not in a   # a night: each segment opened is a line of the log
    assert os.path.exists(os.path.join(out, "config", "camera_config.toml"))
    assert glob.glob(os.path.join(out, "acquisition", "summary_*.txt"))   # the program ended cleanly
    assert check_log(out) >= 2
    # refused by the program: exit 1, no settings file written in the night
    out2 = os.path.join(tmp, "night2")
    rc, _, err = run([BASLER, "acquire", "--camera", "40123456", "--settings", s, "--out", out2], out=None,
                     env=dict(env, FAKE_REFUSE="1"))
    assert rc == 1 and not os.path.exists(os.path.join(out2, "config")), err
    # a codec the program was not built with, the emulator in Mono12p: refused before the program runs
    n = len(basler_calls(env))
    rc, _, err = run([BASLER, "acquire", "--out", out2, "--compress", "lz4"], env=env)
    assert rc == 1 and "built with none, zstd" in err, err
    rc, _, err = run([BASLER, "acquire", "--camera", "emulator", "--out", out2], env=env)
    assert rc == 1 and "Mono8 only" in err and len(basler_calls(env)) == n, err


def test_basler_former_name(tmp):
    """The acquisition program was called basler_meteor_night: one built under that name is used until the new one is there,
    and a night that runs under it is still seen."""
    env, here = fake_basler(tmp), os.path.join(tmp, "drivers", "basler")
    prog = env.pop("METEORLINK_BASLER_BIN")
    for d in ("basler", "common"):
        shutil.copytree(os.path.join(ROOT, "drivers", d), os.path.join(tmp, "drivers", d),
                        ignore=shutil.ignore_patterns("basler_acquire", "basler_meteor_night", "__pycache__"))

    def said():
        rc, out, err = run([os.path.join(here, "meteorlink-basler"), "check", "--camera", "40123456"], env=env)
        c = next(c for c in json.loads(out)["checks"] if c["name"] == "program")
        return c["level"], c["detail"]
    level, detail = said()
    assert level == "error" and "basler_acquire not found" in detail, (level, detail)
    shutil.copy(prog, os.path.join(here, "basler_meteor_night"))
    level, detail = said()
    assert level == "ok" and detail.endswith("/basler_meteor_night"), (level, detail)
    shutil.copy(prog, os.path.join(here, "basler_acquire"))
    level, detail = said()
    assert level == "ok" and detail.endswith("/basler_acquire"), (level, detail)
    return "none, the former one, the new one"


def test_basler_preview_emulator(tmp):
    """preview with the pylon camera emulator: PYLON_CAMEMU and its serial, no .pfs; only the newest segments left."""
    env = fake_basler(tmp)
    s = os.path.join(tmp, "s.toml")
    with open(s, "w") as f:
        f.write('pixel_format = "Mono8"\n')
    pv = os.path.join(tmp, "preview")
    rc, _, err = run([BASLER, "preview", "--camera", "emulator", "--settings", s, "--out", pv, "--duration-min", "0.05"],
                     out=None, env=dict(env, FAKE_SECONDS="2"))
    assert rc == 0, err
    c = basler_calls(env)[-1]
    a = c["argv"]
    assert c["camemu"] == "1" and opt(a, "--serial") == "0815-0000" and "--config" not in a, c
    assert opt(a, "--segment-s") == "2" and opt(a, "--duration-min") == "0.05" and "--fmdt-fifo" not in a
    assert "--no-segment-lines" not in a   # (a program that does not say its segments does not know the option)
    rc, _, err = run([BASLER, "preview", "--camera", "emulator", "--settings", s, "--out", pv + "2", "--duration-min", "0.05"],
                     out=None, env=dict(env, FAKE_SECONDS="2", FAKE_FEATURES="fmdt_run segment_lines"))
    assert rc == 0 and "--no-segment-lines" in basler_calls(env)[-1]["argv"], err   # a preview: no line per segment
    segs = glob.glob(os.path.join(pv, "recording", "seg_*.bin"))
    assert 1 <= len(segs) <= 2 and len(glob.glob(os.path.join(pv, "recording", "seg_*.csv"))) == len(segs), segs
    return "%d segments left" % len(segs)


def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    print("python %s, ffmpeg: %s" % (sys.version.split()[0], FFMPEG or "missing (the demo driver is not tested)"))
    failed = 0
    for t in tests:
        with tempfile.TemporaryDirectory(prefix="drivers_test_") as tmp:
            try:
                note = t(tmp)
                note = note if isinstance(note, str) else ""
                print("%-5s %-32s %s" % ("skip" if note.startswith("SKIPPED") else "ok", t.__name__, note))
            except Exception:
                import traceback
                failed += 1
                print("FAIL  %s" % t.__name__)
                traceback.print_exc()
    print("%d tests, %d failed" % (len(tests), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
