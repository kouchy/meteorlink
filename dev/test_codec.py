#!/usr/bin/env python3
"""Tests of the Codec of Start (meteorlink/campaign/codec.py): what the form asks, what is refused, what is said of a machine
too slow for the camera, the checks before a night, and the measure itself: real frames (made here) encoded at each speed by a
program of its own, nothing left in RAM, stopped by a night. python3 dev/test_codec.py"""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.campaign import checks, codec, drivers, live  # noqa: E402
from meteorlink.recording import encode, encoder, segz  # noqa: E402
import test_vidseg as tv  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:500]) if not ok and detail != "" else ""))


HIGH = {"quality": "high", "speed": "superfast"}
MAN = {"pixel_formats": ["Mono12p", "Mono8"], "rates": [{"pixel_format": "Mono12p", "width": 1920, "height": 1200, "fps": 25.0, "gb_per_hour": 311.0}]}
KNOWN = {"w": 1920, "h": 1200, "fmt": "Mono12p", "fps": 25.0, "speeds": {"high": {"superfast": {"fps": 20.0, "kb": 17.0}, "ultrafast": {"fps": 30.0, "kb": 24.0}},
                                                                       "lossless": {"ultrafast": {"fps": 55.0, "kb": 84.0}}}}
WANT = ("Mono12p", 1920.0, 1200.0, 25.0)
SET = {"width": 1920, "height": "1200", "fps": 25}


def test_asked():
    ask = codec.asked
    check("nothing asked, or Raw: the files of the driver", ask({}) == ask({"codec": "raw"}) == ask({"codec": ""}) == ask({"codec": "raw", "codec_speed": "x"}) == (None, None))
    check("a codec with its speed; superfast when none is given", ask({"codec": "high"}) == (HIGH, None)
          and ask({"codec": "Lossless", "codec_speed": "fast"}) == ({"quality": "lossless", "speed": "fast"}, None))
    check("ffv1 has one speed, whatever the page sends", ask({"codec": "ffv1_10", "codec_speed": "fast"}) == ({"quality": "ffv1_10", "speed": "standard"}, None))
    for bad in ({"codec": "h265"}, {"codec": "high", "codec_speed": "slow"}, {"codec": ["high"]}):
        c, why = ask(bad)
        check("refused, and why: %r" % (bad,), c is None and why, (c, why))


def test_refusal():
    ref, ok = codec.refusal, ["segment_lines"]
    with mock.patch.object(encode, "available", lambda: None):
        check("what can be encoded is not refused, nor a pixel format nobody knows yet", ref("Mono12p", ok, True) is None and ref(None, ok, True) is None)
        check("a colour format: refused", "BayerRG8" in (ref("BayerRG8", ok, True) or ""))
        check("a driver that does not announce its segments: refused for a full recording, not for the events", "segments" in (ref("Mono12p", [], True) or "")
              and ref("Mono12p", None, False) is None)
        with mock.patch.object(encode, "lacks", lambda q: None):
            check("more bits than the camera gives: refused; as many: not", "fewer bits" in ref("Mono8", ok, True, {"quality": "ffv1_10"}) and ref("Mono10", ok, True, {"quality": "ffv1_10"}) is None)
        with mock.patch.object(encode, "lacks", lambda q: "this ffmpeg has no libx265 (H.265)"):
            check("an encoder that is not there: refused, with another codec as a way out", "another codec" in ref("Mono12p", ok, True, {"quality": "h265_8_high"}) and ref("Mono12p", ok, True) is None)
            check("the form is told which qualities this machine cannot make", all(x["why"] and x["bits"] in (8, 10, 12) for x in codec.qualities().values()) and len(codec.qualities()) == len(encode.QUALITIES))
    with mock.patch.object(encode, "available", lambda: "ffmpeg is not installed: x"):
        check("no ffmpeg: refused", "ffmpeg" in (ref("Mono12p", ok, True) or ""))
    check("the frames of the night: the settings, else the camera; not the rates of the driver, which are an example", codec.shape(MAN, SET, None) == WANT
          and codec.shape(MAN, {}, None) == ("Mono12p", None, None, None)
          and codec.shape(MAN, {"width": 640, "fps": "10"}, {"height": 480, "width": 5}) == ("Mono12p", 640.0, 480.0, 10.0)
          and codec.shape({}, {}, None) == (None,) * 4, codec.shape(MAN, {"width": 640, "fps": "10"}, {"height": 480, "width": 5}))


def test_say():
    m = lambda **k: codec.measured(KNOWN, dict(HIGH, **k), WANT)
    check("what was measured counts for the same frames only", m() and m(speed="fast") is None and codec.measured(KNOWN, HIGH, ("Mono8",) + WANT[1:]) is None
          and codec.measured(KNOWN, HIGH, ("Mono12p", 1280.0, 1200.0, 25.0)) is None and codec.measured({}, HIGH, WANT) is None
          and codec.measured(KNOWN, HIGH, ("Mono12p", None, None, None)) and codec.measured({"speeds": {"high": {"superfast": {"fps": "x"}}}}, HIGH, (None,) * 4) is None)
    p = lambda f: codec.pace({"fps": f}, 25.0)
    check("too slow, fast enough alone, fast enough during a night", [p(24.9), p(25), p(49), p(50)] == ["slow", "tight", "tight", "ok"])
    left = codec.rate_left(311.0, m(), 25.0)
    check("what stays on the disk: the videos, and the raw files that wait", abs(left - (311.0 * 0.6 + 0.4 * 17e3 * 25 * 3600 / 1e9)) < 0.01
          and abs(codec.rate_left(311.0, m(speed="ultrafast"), 25.0) - (311.0 * 0.4 + 0.6 * 24e3 * 25 * 3600 / 1e9)) < 0.01, left)
    say = lambda c=HIGH, full=True, k=KNOWN, **x: codec.say(c, full, k, WANT, **dict({"rate_gb_h": 311.0, "hours": 10.0, "keep_gb": 20.0}, **x))
    r = {n: (lv, t) for n, lv, t in say()}
    check("too slow: a warning with how late, how much waits, and which speed is quicker; never an error", r["Codec: speed"][0] == "warn" and "TOO SLOW" in r["Codec: speed"][1]
          and "7.5 h more" in r["Codec: speed"][1] and "1866 GB" in r["Codec: speed"][1] and "Less late with ultrafast" in r["Codec: speed"][1], r)
    check("... the low bits are said to be gone, and the room kept is enough", "cannot be brought back" in r["Codec: H.264, 8 bits, high quality, superfast"][1] and "Codec: room" not in r, r)
    check("fast enough alone only: a warning; with room to spare: none", [x[1] for x in say(dict(HIGH, speed="ultrafast"))] == ["ok", "warn"]
          and [x[1] for x in say({"quality": "lossless", "speed": "ultrafast"})] == ["ok", "ok"])
    check("the camera says no rate: the one that was measured of it counts", "gives 25" in codec.say(HIGH, True, KNOWN, ("Mono12p", None, None, None))[1][2]
          and "1920 x 1200" in codec.say(HIGH, True, KNOWN, ("Mono12p", None, None, None))[1][2])
    big = {"speeds": {"ffv1_12": {"standard": {"fps": 99.0, "kb": 4000.0}}}, "fps": 25.0}
    r = {n: (lv, t) for n, lv, t in codec.say({"quality": "ffv1_12", "speed": "standard"}, True, dict(KNOWN, **big), WANT, 311.0, 10.0)}
    check("every bit kept is said; videos larger than the raw files: a warning", "every bit of the camera stays" in r["Codec: FFV1, 12 bits, lossless"][1] and r["Codec: size"][0] == "warn", r)
    small = {"speeds": {"ffv1_12": {"standard": {"fps": 99.0, "kb": 1300.0}}, "ffv1_10": {"standard": {"fps": 99.0, "kb": 700.0}}}, "fps": 25.0}
    size = lambda q: [t for n, lv, t in codec.say({"quality": q, "speed": "standard"}, True, dict(KNOWN, **small), WANT, 311.0, 10.0) if n == "Codec: size"]
    check("... and on 12 bits without loss, what was seen of the compressed ones", "zstd" in size("ffv1_12")[0] and not size("ffv1_10"), size("ffv1_12"))
    check("what stays when the videos are larger: more than the camera gives", abs(codec.stays(100.0, {"phase": "idle", "mode": "full", "rate": 30.0, "fps": 25.0, "share": 1.4}) - 140.0) < 0.01)
    check("not measured: a warning", [x[1] for x in say(k={})] == ["ok", "warn"] and "not measured" in say(k={})[1][2])
    check("little room kept on the disk: a warning", [x[0] for x in say(keep_gb=5.0)][-1] == "Codec: room" and [x[0] for x in say(segment_s=600)][-1] == "Codec: room")
    check("the events have no rate to hold", len(say(full=False, k={})) == 1)


def test_preflight(tmp):
    man = dict(MAN, name="cam", fmdt=False)
    d, cam = {"manifest": man}, {"id": "0", "model": "Test"}
    chk = {"codecs": ["none"], "features": ["segment_lines"], "checks": []}
    out = {}
    with contextlib.ExitStack() as st:
        for o, n, v in ((drivers, "camera", lambda *a, **k: (d, cam)), (drivers, "check_settings", lambda d, s: (s or {}, None)), (drivers, "check", lambda *a: chk),
                        (drivers, "rate_gb_h", lambda *a: 311.0), (drivers, "cameras", lambda *a: []), (drivers, "settings_file", lambda *a: "x"), (encode, "available", lambda: None),
                        (codec, "known", lambda c=None: KNOWN), (checks, "folders", lambda: [{"write": True, "state": "ok", "key": "k", "name": "D", "path": tmp, "disk": True,
                                                                                            "free_gb": 1000.0, "total_gb": 2000.0, "default": True}]),
                        (checks, "default_folder", lambda: {"key": "k", "path": tmp}), (checks, "check_gps", lambda: {"mode": 0}), (checks, "gps_set_up", lambda: False)):
            st.enter_context(mock.patch.object(o, n, v))
        for name, k in (("raw", {}), ("ultra", {"codec": "high", "codec_speed": "ultrafast"}), ("sure", {"codec": "lossless", "codec_speed": "ultrafast"}), ("bad", {"codec": "x"}), ("colour", {"codec": "high"}),
                        ("old", {"age_days": "30"}), ("old, meteors", {"keep": "meteors", "age_days": "30"}), ("old, no room", {"keep": "meteors", "age_free_gb": "5"}), ("old, large", {"keep": "meteors", "age_days": "3", "age_codec": "ffv1_12"})):
            out[name] = {c["name"]: c for c in checks.preflight("cam:0", {"pixel_format": "BayerRG8"} if name == "colour" else {}, 10.0, keep_mode=dict({"keep": "full"}, **k))}
    f = {n: out[n]["Folder D (chosen)"] for n in out}
    check("the checks before a night: raw, the disk holds 3 h for the 10 h asked", f["raw"]["level"] == "warn" and not [n for n in out["raw"] if n.startswith("Codec")], f["raw"])
    check("... in videos at a speed that was measured, it holds the night, and says it is an estimate", f["sure"]["level"] == "ok" and "an estimate" in f["sure"]["detail"]
          and out["sure"]["Codec: speed"]["level"] == "ok", (f["sure"], out["sure"].get("Codec: speed")))
    check("... at one that falls behind during the night, the raw files that wait are counted: 7.8 h of the 10", f["ultra"]["level"] == "warn"
          and out["ultra"]["Codec: speed"]["level"] == "warn" and "126 GB/h" in f["ultra"]["detail"], (f["ultra"], out["ultra"].get("Codec: speed")))
    old = lambda n: (out[n].get("Old events") or {}).get("level")
    check("... what becomes of the events later: refused before the start as by the start", (old("raw"), old("old"), old("old, no room"), old("old, large")) == (None, "error", "error", "error"), [out[n].get("Old events") for n in out])
    check("... a codec that cannot be read, a format that cannot be encoded: an error", out["bad"]["Codec"]["level"] == out["colour"]["Codec"]["level"] == "error", out["bad"])


def test_log():
    line = codec.log_lines([json.dumps({"t": "2027-01-02T00:00:00Z", "event": "evt_x", "not_smaller": True, "raw_bytes": 2000000, "bytes": 6500000})])[0]
    check("the log of the encoder says in words why an event stays raw", line.endswith("evt_x: its raw file stays (2.0 MB): a video takes 6.5 MB"), line)


def test_measure(tmp):
    codec.STORE = os.path.join(tmp, "codec_speed.json")
    frames = [tv.pack(tv.values(k)) for k in range(30)]
    got = {"frames": frames, "w": tv.W, "h": tv.H, "fmt": tv.FMT, "fps": 25.0, "real": True}
    codec.RAM = os.path.join(tmp, "ram")
    os.makedirs(codec.RAM)
    left = lambda: os.listdir(codec.RAM)

    def ended(s=60):
        t = time.monotonic() + s
        while codec.state()["busy"] and time.monotonic() < t:
            time.sleep(0.05)
        t = time.monotonic() + 5
        while codec._LOCK.locked() and time.monotonic() < t:
            time.sleep(0.02)
        return codec.state()
    ask = lambda q="high", c="cam:0": codec.measure({"camera": c, "quality": q})

    def none(*a):
        raise LookupError("this camera is not previewed")
    night = [False]
    before = left()
    with mock.patch.object(codec, "recording", lambda: night[0]), mock.patch.object(live, "newest_frames", none):
        check("no preview of this camera: said, for the page to open one", ask()[0] == 409 and ask()[1].get("idle") is True)
        check("a request that is not one", ask("raw")[0] == 400 and codec.measure({})[0] == 400 and codec.measure({"camera": ["x"], "quality": "high"})[0] == 400)
        night[0] = True
        check("a camera records: not measured", ask()[0] == 409 and "records" in ask()[1]["error"])
        night[0] = False
    with mock.patch.object(codec, "recording", lambda: night[0]), mock.patch.object(live, "newest_frames", lambda *a: dict(got, frames=frames[:5])):
        check("a few frames only: asked again in a moment", ask()[1].get("wait") is True and not codec._LOCK.locked())
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    mine = "%s%d-x" % (codec.PREFIX, os.getpid())
    for name in ("%s%d-x" % (codec.PREFIX, gone.pid), mine, "other", codec.PREFIX + "x"):
        os.makedirs(os.path.join(codec.RAM, name, "in"))
    codec.sweep()
    check("what a measure left when Campaign was stopped under it is removed at once, nothing else", sorted(os.listdir(codec.RAM)) == sorted([mine, codec.PREFIX + "x", "other"]), os.listdir(codec.RAM))
    for name in os.listdir(codec.RAM):
        shutil.rmtree(os.path.join(codec.RAM, name))
    with mock.patch.object(codec, "recording", lambda: night[0]), mock.patch.object(live, "newest_frames", lambda *a: dict(got, frames=frames[:5], fps=2.0)):
        code, r = ask()
        ended()
        check("a slow camera: 2 s of frames are enough", code == 200 and codec.known("cam:0")["fps"] == 2.0 and codec.known("cam:0")["speeds"]["high"], r)
    with mock.patch.object(codec, "recording", lambda: night[0]), mock.patch.object(live, "newest_frames", lambda *a: dict(got, fmt="BayerRG8")):
        check("a format that cannot be encoded: said", "BayerRG8" in ask()[1]["error"] and not codec._LOCK.locked())
    with mock.patch.object(codec, "recording", lambda: night[0]), mock.patch.object(live, "newest_frames", lambda *a: dict(got)):
        code, r = ask()
        busy = ask()
        s = ended()
        k = codec.known("cam:0")
        check("a measure starts, one at a time", code == 200 and r["frames"] == 30 and busy[0] == 409 and "already" in busy[1]["error"], (code, r, busy))
        check("... it gives the frames per second and the size at each speed, and keeps them", s["error"] is None and list(k["speeds"]["high"]) == list(encode.SPEEDS)
              and all(x["fps"] > 0 and x["kb"] > 0 for x in k["speeds"]["high"].values()) and (k["w"], k["h"], k["fmt"]) == (tv.W, tv.H, tv.FMT), (s, k))
        ask("lossless")
        ended()
        check("... the other codec is added to it", sorted(codec.known("cam:0")["speeds"]) == ["high", "lossless"] and codec.state()["known"]["cam:0"])
        check("... nothing is left in RAM", left() == before, left())
        real = codec._segment
        with mock.patch.object(codec, "_segment", lambda folder, g, n: open(os.path.join(folder, "seg_x.binz"), "wb").close() or os.path.join(folder, "seg_x.binz")):
            ask()
            s = ended()
        check("frames that cannot be encoded: the error is said, what was measured stays, the next measure runs", s["error"] and codec.known("cam:0")["speeds"]["high"]
              and codec._segment is real and ask()[0] == 200, s)
        ended()
        sleeper = _sleeper(tmp)
        with mock.patch.object(codec, "ROOT", sleeper):
            ask()
            night[0] = True
            t = time.monotonic()
            s = ended()
        check("a night that starts stops it, within seconds, nothing left", time.monotonic() - t < 15 and left() == before and s["error"] == "stopped: a night started", s)
        night[0] = False
        with mock.patch.object(codec, "MOST_S", 0), mock.patch.object(codec, "ROOT", sleeper):
            ask()
            s = ended()
        check("one that never ends is stopped", s["error"] == "stopped: it took too long (what was measured is kept)" and left() == before, s)
    folder = os.path.join(tmp, "own")
    os.makedirs(folder)
    path = codec._segment(folder, got)
    src = encode.Source(path)
    check("the segment it encodes is one a driver would write, made of the frames there and back", src.frames == codec.FRAMES
          and segz.read_frame(path, 31) == frames[27] and segz.read_frame(path, 58) == frames[0], src.frames)


def test_orphan(tmp):
    """The program that measures ends when the one that started it is gone."""
    folder = os.path.join(tmp, "orphan")
    os.makedirs(folder)
    path = codec._segment(folder, {"frames": [tv.pack(tv.values(k)) for k in range(10)], "w": tv.W, "h": tv.H, "fmt": tv.FMT, "fps": 25.0})
    r = subprocess.run([sys.executable, "-B", "-m", "meteorlink.recording.encode", path, "high", "fast", "--with-parent", "1"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    check("the program of the measure ends with the one that started it, no video left", r.returncode == 1 and "stopped" in r.stderr and '"speed"' not in r.stdout
          and not [x for x in os.listdir(folder) if ".mkv" in x], (r.returncode, r.stderr[-200:], os.listdir(folder)))


def test_requests():
    """What the page sends reaches what reads it."""
    from meteorlink import web
    from meteorlink.campaign import launch
    seen = []
    with mock.patch.object(web, "preflight", lambda *a, **k: seen.append(k) or []):
        web.Handler.get_preflight(mock.Mock(), {"camera": ["a:1"], "codec": ["high"], "codec_speed": ["fast"]})
    check("the checks are given the codec of the page", (seen[0]["keep_mode"]["codec"], seen[0]["keep_mode"]["codec_speed"]) == ("high", "fast"), seen)
    seen = []
    with mock.patch.object(launch, "_start_night", lambda q: seen.append(q) or (200, {"out": "x"})), mock.patch.object(launch, "last_choices", lambda k: {}), \
            mock.patch.object(drivers, "cameras", lambda *a: []):
        launch.start_several({"camera": "a:1", "codec": "high", "codec_speed": "fast", "cameras": [{"camera": "a:1", "codec": "high"}, {"camera": "b:2", "codec": "raw"}, "c:3"]})
    check("several cameras: each its codec; one given by its key alone keeps its raw files", [codec.asked(q)[0] for q in seen] == [{"quality": "high", "speed": "fast"}, None, None], seen)


def test_monitor(tmp):
    """The encoder of a night as Monitor shows it: from what the runner wrote of it and its own state file."""
    out = os.path.join(tmp, "night")
    os.makedirs(os.path.join(out, "events"))
    os.makedirs(os.path.join(out, "recording"))
    now, C = 1e9, {"quality": "high", "speed": "superfast"}
    base = {"launch": 2, "pid": 50, "waiting": 3, "busy": "seg_x", "done": 4, "failed": 0, "why": None, "since": now - 100, "rate": 20.0, "fps": 25.0, "share": 0.02, "late_after": 600.0,
            "waiting_bytes": 8e9, "ended": False, "last_failure": None, "total": {"files": 9, "raw_bytes": 9e9, "bytes": 1e9}, "t": now - 5}
    runner = {"pid": 50, "t": now - 1000, "starts": 1, "off": None, "why": None, "n": 2, "mode": "full", "codec": C}

    def info(state=None, r=None, plan=None, status="running", **k):
        p = os.path.join(out, "events", encoder.STATE)
        if state is False:
            if os.path.exists(p):
                os.remove(p)
        else:
            with open(p, "w") as f:
                f.write(state if isinstance(state, str) else json.dumps(dict(base, **(state or {}))))
        return codec.info(out, {"codec": C} if plan is None else plan, {"status": status, "encoder": dict(runner, **(r or {}))} if r is not False else {"status": status}, now, status == "running")
    ph = lambda *a, **k: info(*a, **k)["phase"]
    check("Monitor: a night of raw files has no encoder", info(False, False, {}) is None)
    i = info()
    check("an encoder at work: what waits, how late, how fast, what it saved since the beginning of the night", (i["phase"], i["waiting"], i["late_s"], i["late"], i["rate"], i["files"], i["raw_bytes"], i["bytes"])
          == ("encoding", 3, 100.0, False, 20.0, 9, 9e9, 1e9), i)
    check("... nothing to do, no room, no news, just started, about to start again, given up", [ph({"busy": None}), ph({"why": "no room"}), ph({"t": now - 500}), ph(False, {"t": now - 10}), ph(False), ph(r={"pid": None}),
                                                                                               ph(r={"pid": None, "off": "it ended 5 times"})] == ["idle", "blocked", "silent", "starting", "silent", "starting", "off"])
    check("... a codec that could not be used: why", info(False, {"pid": None, "why": "no ffmpeg", "codec": None})["why"] == "no ffmpeg" and ph(False, False, {"codec_why": "x"}) == "off")
    over = {"pid": None, "off": "the launch is over"}
    check("the night is over: finishing, done, left with raw files, stopped before its end", [ph({"pid": 77}, over, status="finished"), ph({"pid": 77, "ended": True, "waiting": 0, "t": now - 9999}, over, status="finished"),
          ph({"pid": 77, "ended": True, "waiting": None}, over, status="finished"), ph({"pid": 77, "ended": True, "waiting": 0, "failed": 2}, over, status="finished"), ph({"pid": 77, "t": now - 9999}, over, status="finished")]
          == ["finishing", "done", "left", "left", "left"])
    check("the runner died with the night: its encoder ended, raw files may stay; one that ends while the night records is started again", ph({"ended": True, "waiting": None, "busy": None}, status="failed") == "left"
          and ph({"ended": True, "waiting": None, "busy": None}) == "starting" and ph({"t": now - 9999}, status="failed") == "left")
    check("a night resumed, no encoder yet: about to start, whatever the one of before left", ph({"t": now - 7200}, False) == "starting")
    i = info(r={"pid": None, "wait": "another encoder works in this folder"})
    check("another encoder has the folder: said, not \"starting\"", i["phase"] == "blocked" and "another encoder" in i["lack"], i)
    check("... nor when the runner has just tried it once more; once it works, or ends for another reason, that is over", ph(False, {"pid": 51, "t": now - 1, "wait": "another"}) == "blocked"
          and ph({"pid": 51}, {"pid": 51, "wait": "another"}) == "encoding" and ph(r={"pid": None, "wait": None}) == "starting")
    check("a night of a version that wrote nothing of its encoder: nothing is said once it is over", info(None, False, status="finished") is None)
    check("an encoder that reads a video of an hour again is not silent", ph({"t": now - 500, "late_after": 7200.0}) == "encoding")
    check("the state file of another launch says nothing of this one", info({"launch": 1, "pid": 9}, over, status="finished")["waiting"] is None)
    odd = [info("{cut"), info("[]"), info({"t": "x", "since": [], "rate": "a", "total": 3, "last_failure": "x", "failed": None, "late_after": None})]
    check("a state file that is cut or odd: no failure", all(x["phase"] != "error" for x in odd), odd)

    def said(i, running=True):
        L = []
        codec.alerts(i, running, lambda level, text, key=None: L.append((level, key, text)))
        return L
    check("no alert while it follows the camera", said(info()) == [] and said(None) == [])
    a = said(info({"since": now - 1300}))
    check("late: a warning that says nothing is lost, with the speed; a new one each time that doubles", len(a) == 1 and a[0][:2] == ("warn", "encoder-late|1") and "3 segment(s) wait (8 GB)" in a[0][2]
          and "22 min" in a[0][2] and "20 frames/s, the camera gives 25" in a[0][2] and said(info({"since": now - 1300, "began": now - 300})) == [] and [said(info({"since": now - x}))[0][1] for x in (600, 1199, 2400)] == ["encoder-late|0", "encoder-late|0", "encoder-late|2"], a)
    check("... long segments are not late before twice their length", said(info({"since": now - 1300, "late_after": 7200.0})) == [])
    check("a file whose check failed: its name and why", [(x[1], "seg_y: too far" in x[2]) for x in said(info({"failed": 1, "last_failure": {"name": "seg_y", "why": "too far"}}))] == [("encoder-failed|1", True)])
    check("no ffmpeg, no news, given up: a warning each", [said(x)[0][1] for x in (info({"why": "ffmpeg is not installed"}), info({"t": now - 500}), info(r={"pid": None, "off": "it ended 5 times"}))]
          == ["encoder-blocked", "encoder-silent", "encoder-off"])
    check("a night that is over: no alert, but for a file that fails while it finishes", said(info({"pid": 77, "since": now - 9999}, over, status="finished"), False) == []
          and len(said(info({"pid": 77, "failed": 1}, over, status="finished"), False)) == 1)
    s = codec.stays(100.0, info())
    check("what stays on the disk per hour: the videos, and the raw files of what it does not get to; not known before the first one", abs(s - 100 * (0.2 + 0.8 * 0.02)) < 1e-6
          and codec.stays(100.0, info({"rate": None})) is None and codec.stays(100.0, info(r={"mode": "meteors"})) is None and codec.stays(100.0, info(r={"pid": None, "off": "x"})) is None, s)
    from meteorlink.campaign import status
    b = lambda rate, **k: dict({"disk": {"rate_gb_h": rate}, "night": {"elapsed_s": 0}}, **k)
    r, room = status.disk_rate([b(100.0, encoder=info()), b(50.0, encoder=None), b(None)])
    check("the hours left of a disk: each camera with what stays of it, the videos of one and the raw files of the other", abs(r - (s + 50.0)) < 1e-6 and room == 0
          and status.disk_rate([b(100.0, encoder=info({"share": None}))])[0] == 100.0 and status.disk_rate([b(100.0, encoder=info({"rate": 30.0}), _removes=3600.0)]) == (100.0 * status.EVENTS_SHARE, 100.0), (r, room))
    from meteorlink.campaign import logs
    with open(os.path.join(out, "events", encoder.JOURNAL), "w") as f:
        f.write('{"t": "T", "encoder": "started", "launch": 1}\n')
    with mock.patch.object(logs, "current_night", lambda *a: ({"out": out}, {}, {})):
        v = logs.log_view("encoder", 100)
        os.remove(os.path.join(out, "events", encoder.JOURNAL))
        gone = logs.log_view("encoder", 100)
    check("Logs shows it, or nothing when there is none", v["lines"] == ["[T] (II) encoder started (launch 1)"] and v["path"].endswith("encoder.jsonl") and gone["lines"] == [], (v, gone))
    lines = [{"t": "T", "encoder": "started", "launch": 1}, {"t": "T", "segment": "seg_a", "encoded": True, "raw_bytes": 2.6e9, "bytes": 5e7, "frames": 3000, "quality": "high", "speed": "fast", "max_diff": 5, "again": False, "seconds": 120.0},
             {"t": "T", "event": "evt_b", "failed": "no", "tries": 3}, {"t": "T", "late_s": 900, "waiting": 4}, {"t": "T", "late_s": 0}, {"t": "T", "encoder": "ended", "why": None, "done": 1, "failed": 1}]
    got = codec.log_lines([json.dumps(x) for x in lines] + ["{cut", "[1]"])
    check("Logs: its journal in words, a line it cannot read as it is", got[0] == "[T] (II) encoder started (launch 1)" and "2600.0 MB -> 50.0 MB (H.264, 8 bits, high quality, fast), 3000 frames in 120 s, 25 frames/s" in got[1]
          and got[2].startswith("[T] (EE) evt_b: not encoded") and "late: 4 segment(s) wait, the oldest for 15 min" in got[3] and "no longer late" in got[4] and "1 done, 1 given up" in got[5] and got[6:] == ["{cut", "[1]"], got)


def _sleeper(tmp):
    """A copy of the program that only waits."""
    d = os.path.join(tmp, "sleeper", "meteorlink", "recording")
    os.makedirs(d)
    for p in (os.path.dirname(d), d):
        open(os.path.join(p, "__init__.py"), "w").close()
    with open(os.path.join(d, "encode.py"), "w") as f:
        f.write("import time\ntime.sleep(60)\n")
    return os.path.join(tmp, "sleeper")


def main():
    test_asked()
    test_refusal()
    test_say()
    test_requests()
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="ml-codec-"))
    try:
        test_log()
        test_preflight(tmp)
        test_monitor(tmp)
        why = encode.available()
        if why:
            print("SKIPPED: the measure (%s)" % why)
        else:
            test_measure(tmp)
            test_orphan(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("%d checks, %d failed" % tuple(CHECKS))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
