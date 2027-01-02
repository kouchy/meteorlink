#!/usr/bin/env python3
"""Tests of the night runner (meteorlink/campaign/nightrun.py), with a fake camera driver and the fake FMDT of
dev/fake_fmdt.py: a night to its end, stopped, a driver that fails, a driver that refuses, an FMDT that crashes in a
loop, new FMDT values applied live, FMDT paused, a runner that crashed (resumed), a machine that restarted (resumed or
not, as the plan says), a night without FMDT. No systemd, no camera, no chrony needed.

    python3 -B dev/test_nightrun.py [-v] [name...]
"""

import calendar
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from meteorlink.campaign import nightrun  # noqa: E402
from meteorlink.machine import timesource  # noqa: E402
from meteorlink.recording import launches, logz  # noqa: E402

FAKE_FMDT = os.path.join(HERE, "fake_fmdt.py")
VERBOSE = "-v" in sys.argv

# A driver of contract 1 that writes nothing but what the runner looks at: its log, a session file, and frames of
# 8 x 8 pixels to the FIFO of FMDT (FAKE_DRIVER=ok|fail|refuse|ignore-term).
FAKE_DRIVER = r'''#!/usr/bin/env python3
import os, signal, struct, sys, time
a = sys.argv[1:]
opt = lambda n, d=None: a[a.index(n) + 1] if n in a else d
mode = os.environ.get("FAKE_DRIVER", "ok")
log = lambda m: print("[%s] %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), m), file=sys.stderr, flush=True)
if a[0] == "probe":   # FAKE_CAMERA_GATE: the camera is seen only once this file exists (USB after a restart)
    gate = os.environ.get("FAKE_CAMERA_GATE")
    print('{"cameras": %s}' % ('[]' if gate and not os.path.exists(gate) else '[{"id": "cam0", "model": "fake"}]'))
    sys.exit(0)
if a[0] != "acquire":
    sys.exit(1)
if mode == "refuse":
    log("(EE) no such camera: refused"); sys.exit(1)
out = opt("--out")
os.makedirs(os.path.join(out, "recording"), exist_ok=True)
with open(os.path.join(out, "args.txt"), "a") as f:
    f.write(" ".join(a) + "\n")
until = opt("--until")
end = time.mktime(time.strptime(until, "%Y-%m-%dT%H:%M:%S")) - time.timezone if until else None
st = {"stop": False, "usr1": False}
signal.signal(signal.SIGTERM, lambda *x: st.__setitem__("stop", True))
signal.signal(signal.SIGUSR1, lambda *x: st.__setitem__("usr1", True))
if mode == "ignore-term":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
fifo, fd, n, t0 = opt("--fmdt-fifo"), -1, 0, time.time()
late = float(os.environ.get("FAKE_DRIVER_LATE") or 0)   # seconds before the FIFO is opened for the first time
log("(II) camera fake opened")
if os.environ.get("FAKE_DRIVER_CHILD"):   # a wrapper whose program outlives it: in its session, its pid in this file
    import subprocess
    c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(os.environ["FAKE_DRIVER_CHILD"] + ".tmp", "w") as f:
        f.write(str(c.pid))
    os.rename(os.environ["FAKE_DRIVER_CHILD"] + ".tmp", os.environ["FAKE_DRIVER_CHILD"])
if os.environ.get("FAKE_DRIVER_SEGMENTS"):   # it says the segment it opens, as a driver does (camera-drivers.md)
    seg = "seg_%s.000.bin" % time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    open(os.path.join(out, "recording", seg), "ab").close()
    log("(II) segment %s first=0" % seg)
while not st["stop"] and (end is None or time.time() < end):
    if mode == "fail" and time.time() - t0 > 1.0:
        log("(EE) camera lost for good"); sys.exit(2)
    if mode == "input-ends" and time.time() - t0 > 1.5:   # a file that was played to its end: a clean end, by itself
        log("(II) end of the input"); break
    if st["usr1"]:
        st["usr1"] = False
        if fd >= 0:
            os.close(fd); fd = -1
            log("(II) FMDT restart requested (SIGUSR1)")
            time.sleep(1.5)
        else:
            log("(II) SIGUSR1 while FMDT is not connected: nothing to do")
    if fifo and fd < 0 and time.time() - t0 >= late:
        try:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK); os.set_blocking(fd, True)
            os.write(fd, struct.pack("<8sII", b"FMDTRAW1", 8, 8))
        except OSError:
            fd = -1
    if fd >= 0:
        try:
            os.write(fd, bytes([n % 7] * 64))
        except OSError:
            os.close(fd); fd = -1
    n += 1
    if n % 10 == 0:
        # FAKE_DRIVER_DISK: a file that holds what the line says of the disk ("PAUSED ", "DISABLED ", or nothing)
        says = os.environ.get("FAKE_DRIVER_DISK")
        says = open(says).read() if says and os.path.exists(says) else ""
        log("grabbed=%d gaps=0 err=0 overflow=0 | disk: written=%d (10.0 fps) %sfree=%.1fGB pool_free=10/10" % (n, n, says, 1.0 if says else 100.0))
    time.sleep(0.1)
if fd >= 0:
    os.close(fd)
log("(II) done")
sys.exit(0)
'''


def setup(tmp, **plan):
    drv = os.path.join(tmp, "drivers", "fake", "meteorlink-fake")
    os.makedirs(os.path.dirname(drv), exist_ok=True)
    with open(drv, "w") as f:
        f.write(FAKE_DRIVER)
    os.chmod(drv, 0o755)
    state = os.path.join(tmp, "state")
    out = os.path.join(tmp, "nights", "2026-12-20")
    p = {"plan_id": "p1", "created": time.time(), "out": out, "duration_min": None, "until": None,
         "driver": {"name": "fake", "binary": drv}, "camera": "cam0", "settings": {"pixel_format": "Mono8", "fps": 10.0},
         "segment_s": 2, "compress": "none", "gps_log": False, "simulated": True,
         "restart_after_reboot": False,
         # (never the files of chrony of this machine, nor its note of the clock set by hand: here, no source at all)
         "chrony_etc": os.path.join(tmp, "no_chrony_etc"), "clock_note": os.path.join(tmp, "no_clock_note.json"),
         "fmdt": {"enabled": True, "bin": FAKE_FMDT, "logs_dir": os.path.join(tmp, "fmdt_logs"),
                  "preset": {"name": "test", "params": {"hyst_lo": "12", "hyst_hi": "22", "knn_d": "40", "trk_ddev": "7"},
                             "more": {"trk_angle": "10"}, "options": "--mtn-no-reg", "ext_margin": 15,
                             "fmdt_shift": "auto", "fmdt_black": "auto"}}}
    for k, v in plan.items():
        if k == "fmdt":
            p["fmdt"].update(v)
        else:
            p[k] = v
    nightrun.write_json(nightrun.files(state)["plan"], p)
    return state, out, p


def start(state, env=None, runner=None, clock=None):
    """clock: the runner goes by a clock of its own, away from the real one by the seconds written in this file."""
    # (never the folders of the nights of this machine, which the runner asks whether its folder is read only, nor its
    # state folder, where the packing of the logs says that it writes; nor its systemd, when the tests are themselves
    # run in a unit: a runner that hands its packing to a unit is given a stand-in, test_pack_handed_to_a_unit)
    e = dict(os.environ, XDG_CONFIG_HOME=os.path.join(state, "no_config"), HOME=os.path.join(state, "home"))
    e.pop("INVOCATION_ID", None)
    e.update(env or {})
    e["PYTHONPATH"] = ROOT
    if clock:
        e["FAKE_CLOCK_OFFSET"] = clock
    return subprocess.Popen([sys.executable, "-B"] + (["-c", FAKE_CLOCK] if clock else [])
                            + [os.path.join(ROOT, "nightrun.py"), "run", "--state-dir", state]
                            + (["--runner", runner] if runner else []),
                            env=e, stdout=None if VERBOSE else subprocess.DEVNULL, stderr=None if VERBOSE else subprocess.DEVNULL)


def run_of(state):
    return nightrun.read_json(nightrun.files(state)["run"], {}) or {}


def wait_for(cond, timeout=20, what="condition"):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = cond()
        if v:
            return v
        time.sleep(0.2)
    raise AssertionError("timeout waiting for %s" % what)


def until_in(s):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + s))


def ask_stop(state, proc):
    nightrun.write_json(nightrun.files(state)["stop"], {"plan_id": "p1", "t": time.time()})
    proc.send_signal(signal.SIGTERM)


# ---------------------------------------------------------------------------------------------------------------- #
def test_to_its_end(tmp):
    state, out, _ = setup(tmp, until=until_in(4), camera="/home/u/pl/demo.toml#East", camera_name="East")
    pr = start(state, {"FAKE_FMDT_CLIP": "5000"})   # (the stand-in would write a clip if it were asked for one)
    assert pr.wait(30) == 0
    r = run_of(state)
    assert r["status"] == "finished" and r["outcome"] == "its end time" and r["ended_by"] == "time", r
    cj = json.load(open(os.path.join(out, "config", "camera.json")))   # the camera by its name; no path of the machine
    assert cj["name"] == "East" and cj["camera_id"] == "demo.toml#East" and cj["driver"] == "fake", cj
    assert os.path.isdir(os.path.join(out, "fmdt", "live", r["launch"] + "_run_1")), os.listdir(os.path.join(out, "fmdt", "live"))
    for d in ("recording", "acquisition", "config", "time", "fmdt/live", "fmdt/meteor_clips"):
        assert os.path.isdir(os.path.join(out, d)), d
    assert json.load(open(os.path.join(out, "config", "fmdt_preset.json")))["name"] == "test"
    args = open(os.path.join(out, "args.txt")).read()
    assert "--settings" in args and "--fmdt-fifo" in args and "--until" not in args and "--fmdt-black auto" in args, args
    run1 = os.path.join(out, "fmdt", "live", r["launch"] + "_run_1")
    cmd = open(os.path.join(run1, "command.txt")).read()
    assert "--ccl-hyst-lo 12" in cmd and "--trk-angle 10" in cmd and "--mtn-no-reg" in cmd, cmd
    # FMDT and its options as a list, without its input nor what it writes: what a second look is started with
    told = json.load(open(os.path.join(run1, "args.json")))
    assert told["version"] == 1 and told["fmdt"][0] == cmd.split()[-len(cmd.split()):][[i for i, x in enumerate(cmd.split()) if x == "--vid-in-dec"][0] - 1], told
    assert "--ccl-hyst-lo" in told["fmdt"] and "--mtn-no-reg" in told["fmdt"] and not any("path" in x or x in ("--vid-in-dec", "--log-trk-end") for x in told["fmdt"][1:]), told
    assert open(os.path.join(run1, "fmdt_params.txt")).read().startswith("hyst=12/22 knn=40 ddev=7")
    assert "night finished" in open(os.path.join(out, "acquisition", "night_runner.log")).read()
    # the per-frame logs of the last run: packed after the night by a process of its own, verified, then its frame logs removed
    packed = os.path.join(run1, "frame_logs.logz")
    wait_for(lambda: os.path.exists(packed) and "verified" in open(os.path.join(out, "acquisition", "night_runner.log")).read(),
             what="frame_logs.logz of the last run")
    folder = open(os.path.join(run1, "log_path.txt")).read().strip()
    z = logz.Reader(packed)   # packed, verified, then the frame logs removed from the internal disk
    wait_for(lambda: not os.path.exists(folder), what="the frame logs removed once packed")
    assert z.complete and z.frames > 0
    assert "(II) camera fake opened" in open(os.path.join(out, "acquisition", "acquisition.log")).read()
    assert not os.path.exists(r["fifo"]), "FIFO left"
    assert "--vid-ext" not in cmd and os.listdir(os.path.join(out, "fmdt", "meteor_clips")) == [], "FMDT was asked for a clip"
    settings = open(nightrun.files(state)["settings"]).read()
    assert 'pixel_format = "Mono8"' in settings and "fps = 10.0" in settings, settings


def test_stopped(tmp):
    state, out, _ = setup(tmp)
    pr = start(state)
    wait_for(lambda: run_of(state).get("status") == "running", what="running")
    wait_for(lambda: (run_of(state).get("fmdt") or {}).get("state") == "running", what="FMDT running")
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    r = run_of(state)
    assert r["status"] == "finished" and r["outcome"] == "stopped from Campaign" and r["ended_by"] == "stop", r
    # a second start of the same plan does nothing
    assert start(state).wait(10) == 0 and run_of(state)["launch"] == r["launch"]


def test_disk_full(tmp):
    """The disk is full (the status lines of the driver say PAUSED): the night goes on, or stops when Start asked for it."""
    def night(name, disk, **plan):
        sub = os.path.join(tmp, name)
        os.makedirs(sub)
        state, out, _ = setup(sub, **plan)
        says = os.path.join(sub, "disk")
        with open(says, "w") as f:
            f.write(disk)
        return state, out, says, start(state, {"FAKE_DRIVER_DISK": says})

    def log_of(out):
        return open(os.path.join(out, "acquisition", "night_runner.log")).read()
    a = night("stop", "PAUSED ", disk_full="stop", disk_full_s=6)
    b = night("pause", "PAUSED ", disk_full_s=6)                          # not asked: the recording waits for room
    c = night("error", "DISABLED ", disk_full="stop", disk_full_s=6)      # an error of the disk is not a full disk
    t0 = time.time()
    wait_for(lambda: run_of(a[0]).get("disk_full_at"), what="the time the night would stop at")
    assert a[3].wait(60) == 0
    r = run_of(a[0])
    assert time.time() - t0 >= 6 and r["status"] == "finished" and r["ended_by"] == "disk" and r["outcome"] == "its disk was full", r
    assert r["error_id"] == "disk-%s" % r["launch"] and "its disk was full" in r["error"] and "disk_full_at" not in r and r["rc"] == 0, r
    assert "the night stops in 0.1 min" in log_of(a[1]) and "(II) done" in open(os.path.join(a[1], "acquisition", "acquisition.log")).read()
    assert start(a[0]).wait(10) == 0 and run_of(a[0])["launch"] == r["launch"]   # over: the same plan starts nothing
    time.sleep(6)
    for s in (b, c):
        assert s[3].poll() is None and run_of(s[0])["status"] == "running" and "disk_full_at" not in run_of(s[0]), run_of(s[0])
        ask_stop(s[0], s[3])
    for s in (b, c):
        assert s[3].wait(30) == 0 and run_of(s[0])["ended_by"] == "stop" and not run_of(s[0]).get("error_id"), run_of(s[0])
    # room is made in time: the night goes on; what the log said before this launch counts for nothing
    state, out, _ = setup(os.path.join(tmp, "again"), disk_full="stop", disk_full_s=12)
    os.makedirs(os.path.join(out, "acquisition"))
    with open(os.path.join(out, "acquisition", "acquisition.log"), "w") as f:
        f.write("[2026-12-20T00:00:00Z] grabbed=9 gaps=0 err=0 overflow=0 | disk: written=9 (1.0 fps) PAUSED free=1.0GB pool_free=10/10\n")
    says = os.path.join(tmp, "disk2")
    pr = start(state, {"FAKE_DRIVER_DISK": says})
    wait_for(lambda: run_of(state).get("status") == "running", what="running")
    assert "the disk is full" not in log_of(out), log_of(out)
    with open(says, "w") as f:
        f.write("PAUSED ")
    wait_for(lambda: run_of(state).get("disk_full_at"), what="the pause seen")
    os.remove(says)
    wait_for(lambda: "disk_full_at" not in run_of(state), what="the pause over")
    time.sleep(12)
    assert pr.poll() is None and "the night goes on" in log_of(out) and run_of(state)["status"] == "running", run_of(state)
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["ended_by"] == "stop", run_of(state)


def test_disk_full_count(tmp):
    """When a paused recording stops the night: the count, line by line, with a clock of its own."""
    def runner(name, **plan):
        state, out, _ = setup(os.path.join(tmp, name), disk_full="stop", **plan)
        os.makedirs(os.path.join(out, "acquisition"))
        r = nightrun.Runner(state)
        r.say, r.log = (lambda m: None), open(os.path.join(out, "acquisition", "acquisition.log"), "a", buffering=1)
        return r, out

    def line(r, says="PAUSED ", free=5.0, end="\n"):
        r.log.write("[2026-12-20T00:00:00Z] grabbed=9 gaps=0 err=0 overflow=0 | disk: written=9 (1.0 fps) %sfree=%.1fGB pool_free=10/10%s" % (says, free, end))

    def paused(r, out, t0, t1, **kw):   # a line every 10 s: when it says stop
        for t in range(t0, t1, 10):
            line(r, **kw)
            if r.disk_full(out, t):
                return t
    r, out = runner("a")
    assert paused(r, out, 1000, 3000) == 1600
    r, out = runner("b")   # the camera is silent for 20 min, room is made meanwhile: the first line is of before
    assert paused(r, out, 1000, 1300) is None and not r.disk_full(out, 2500)
    line(r)
    assert not r.disk_full(out, 2510) and paused(r, out, 2520, 4000) == 3110
    r, out = runner("c")   # room was made, the driver did not look yet
    assert paused(r, out, 1000, 1600) is None and r.run.get("disk_full_at")
    line(r, free=300.0)
    assert not r.disk_full(out, 1600) and "disk_full_at" not in r.run
    r, out = runner("d", min_free_gb=0.5)   # its own limit; a free space that is not told; what is not a pause
    assert paused(r, out, 1000, 3000, free=1.6) is None and paused(r, out, 3000, 5000, free=-1.0) is None
    assert paused(r, out, 5000, 7000, says="", free=1.0) is None and paused(r, out, 7000, 9000, says="DISABLED ", free=1.0) is None
    assert paused(r, out, 9000, 11000, free=1.4) == 9600
    r, out = runner("e", keep={"mode": "meteors", "buffer_s": 1800.0})   # the keeper makes room as the buffer gets old
    assert paused(r, out, 1000, 9000) == 1000 + 1800 + 600
    r, out = runner("f")   # a line cut in two is read once whole
    line(r, end="")
    assert not r.disk_full(out, 1000) and r.full_since is None
    r.log.write("\n")
    assert not r.disk_full(out, 1010) and r.full_since == 1010
    r.plan.pop("disk_full")
    assert paused(r, out, 1020, 3000) is None


def test_stop_during_the_disk_stop(tmp):
    """The night stops for its full disk and its driver is slow to end: a shutdown or a Stop does not cut it, Force does."""
    state, out, _ = setup(tmp, disk_full="stop", disk_full_s=1)
    says = os.path.join(tmp, "disk")
    with open(says, "w") as f:
        f.write("PAUSED ")
    pr = start(state, {"FAKE_DRIVER_DISK": says, "FAKE_DRIVER": "ignore-term"})
    wait_for(lambda: run_of(state).get("status") == "stopping", what="the stop for the full disk")
    pr.send_signal(signal.SIGTERM)   # (a shutdown)
    time.sleep(2)
    nightrun.write_json(nightrun.files(state)["stop"], {"plan_id": "p1", "t": time.time(), "force": False})   # (Campaign sends no signal then)
    time.sleep(2)
    assert pr.poll() is None and run_of(state)["status"] == "stopping" and run_of(state)["pids"]["driver"], run_of(state)
    nightrun.write_json(nightrun.files(state)["stop"], {"plan_id": "p1", "t": time.time(), "force": True})
    pr.send_signal(signal.SIGTERM)
    assert pr.wait(30) == 0
    r = run_of(state)
    assert r["status"] == "finished" and r["ended_by"] == "stop" and not r.get("error_id"), r


def test_driver_fails(tmp):
    state, out, _ = setup(tmp)
    pr = start(state, {"FAKE_DRIVER": "fail"})
    assert pr.wait(30) == 0
    r = run_of(state)
    assert r["status"] == "failed" and "camera lost for good" in r["error"] and r["error_id"].startswith("driver-"), r
    # never started again by itself
    assert start(state, {"FAKE_DRIVER": "ok"}).wait(10) == 0 and run_of(state)["status"] == "failed"


def test_driver_ends_by_itself(tmp):
    """A driver that ends by itself with the code of a clean end, long before the end of the night: the night is
    finished, and its runner says it was not it that ended it (the scheduler of the nights starts it again)."""
    state, out, _ = setup(tmp, until=until_in(3600))
    pr = start(state, {"FAKE_DRIVER": "input-ends"})
    assert pr.wait(40) == 0
    r = run_of(state)
    assert r["status"] == "finished" and r["outcome"] == "the end of the input of the camera" and r["ended_by"] == "driver" and r["rc"] == 0, r


def test_stop_while_the_night_ends_by_itself(tmp):
    """Stop night asked while the runner ends a night its driver left (Campaign notes it, without a signal): the night
    was stopped, its runner says so. Asked while the night ends at its end time: it ended at its end time."""
    for sub, until, want in (("driver", 3600, ("stopped from Campaign", "stop")), ("time", 4, ("its end time", "time"))):
        state, out, _ = setup(os.path.join(tmp, sub), until=until_in(until))
        pr = start(state, {"FAKE_DRIVER": "input-ends" if sub == "driver" else "ok", "FAKE_FMDT_SLEEP": "600"})   # an FMDT slow to end
        try:
            r = wait_for(lambda: run_of(state).get("status") == "stopping" and run_of(state), timeout=30, what="stopping")
            nightrun.write_json(nightrun.files(state)["stop"], {"plan_id": "p1", "t": time.time(), "force": False})
            time.sleep(0.5)
            assert pr.poll() is None
            os.kill(r["pids"]["fmdt"], signal.SIGKILL)
            assert pr.wait(40) == 0
            r = run_of(state)
            assert r["status"] == "finished" and (r["outcome"].split(" (")[0], r["ended_by"]) == want and nightrun.when(r["driver_ended"]), r
        finally:
            if pr.poll() is None:
                pr.kill()
            for k, pid in (run_of(state).get("pids") or {}).items():
                if k != "runner" and pid:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass


def test_clock_not_synchronized(tmp):
    """A night that starts with a clock chrony does not say synchronized: refused, a night of a schedule too, unless
    it was asked to start all the same."""
    env = {"PATH": fake_bin(tmp, chronyc=FAKE_CHRONYC), "FAKE_CHRONY_UNSYNC": os.path.join(tmp, "unsync")}
    open(env["FAKE_CHRONY_UNSYNC"], "w").close()
    for sub, plan in (("hand", {}), ("schedule", {"schedule": {"id": "s1", "date": "2026-12-13"}, "restart_after_reboot": True})):
        state, out, _ = setup(os.path.join(tmp, sub), fmdt={"enabled": False}, simulated=False, **plan)
        assert start(state, env).wait(30) == 0
        r = run_of(state)
        assert r["status"] == "refused" and "clock is not synchronized" in r["error"], r
    state, out, _ = setup(os.path.join(tmp, "forced"), fmdt={"enabled": False}, simulated=False, force=True,
                          schedule={"id": "s1", "date": "2026-12-13"})
    pr = start(state, env)
    wait_for(lambda: run_of(state).get("status") == "running", what="running, forced")
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and "clock not synchronized" in open(os.path.join(out, "acquisition", "night_runner.log")).read()


def test_resume_with_a_clock_back_in_time(tmp):
    """A night resumed after a restart of the machine, the clock not synchronized: recorded all the same after a
    while; never when the clock was seen before the last time the night wrote (wrong for sure: the end of the night
    means nothing by it). Waited for then, until chrony synchronizes it: through a crash of the runner, a shutdown, a
    runner that died before it looked at the clock, and once the clock has gone past that time."""
    flag = os.path.join(tmp, "unsync")
    env = {"PATH": fake_bin(tmp, chronyc=FAKE_CHRONYC), "FAKE_CHRONY_UNSYNC": flag}
    open(flag, "w").close()
    kw = dict(restart_after_reboot=True, clock_wait_s=2, simulated=False, fmdt={"enabled": False})

    def waits(state, out, pr, what):
        """The runner pr waits for the clock, said wrong, and goes on waiting: nothing is recorded."""
        wait_for(lambda: (run_of(state).get("pids") or {}).get("runner") == pr.pid and run_of(state).get("clock_wrong") is True, what=what)
        time.sleep(4)   # (twice clock_wait_s)
        r = run_of(state)
        assert pr.poll() is None and r["status"] == "starting" and not r["pids"]["driver"] and r["clock_behind"] is True, (what, r)
        assert "before the last one" in r["waiting"] and not os.path.exists(os.path.join(out, "args.txt")), (what, r)
        return r
    # the clock goes on from where it was: waited for clock_wait_s, then recorded anyway
    state, out, _ = setup(os.path.join(tmp, "on"), **kw)
    rebooted(state)
    os.makedirs(out)
    pr = start(state, env)
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("launch") != "20261220_200000" and run_of(state),
                 what="recording anyway")
    assert "recording anyway" in open(os.path.join(out, "acquisition", "night_runner.log")).read()
    assert not any(k in r for k in ("clock_floor", "clock_behind", "clock_wrong")) and r["clock_synced"] is False, r
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    # an hour before the last time the night wrote. That night ran by a clock that was not synchronized: it and the
    # clock the machine keeps while it is off drift apart, this is not a clock that was lost. Recorded all the same
    state, out, _ = setup(os.path.join(tmp, "drift"), **kw)
    rebooted(state)
    nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time() + 3600), clock_synced=False))
    os.makedirs(out)
    pr = start(state, env)
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("launch") != "20261220_200000" and run_of(state),
                 what="recording anyway, an hour of drift")
    assert "clock_behind" not in r and "recording anyway" in open(os.path.join(out, "acquisition", "night_runner.log")).read(), r
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    # ... the same hour, when that night ran by a synchronized clock (the clock of the machine followed it): wrong
    state, out, _ = setup(os.path.join(tmp, "synced"), **kw)
    rebooted(state)
    nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time() + 3600), clock_synced=True))
    os.makedirs(out)
    pr = start(state, env)
    try:
        waits(state, out, pr, "waiting, an hour before a time written by a synchronized clock")
    finally:
        pr.kill()
        pr.wait()
    # the clock is found good at once (synchronized; or no chrony to ask): nothing is kept of the resume
    state, out, _ = setup(os.path.join(tmp, "good"), **dict(kw, simulated=True))
    rebooted(state)
    nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time() + 86400)))
    os.makedirs(out)
    pr = start(state, {"PATH": fake_bin(os.path.join(tmp, "good"), chronyc=FAKE_CHRONYC)})   # (this chrony says synchronized)
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("launch") != "20261220_200000" and run_of(state),
                 what="recording, the clock synchronized")
    assert not any(k in r for k in ("clock_floor", "clock_behind", "clock_wrong")) and r["clock_synced"] is True, r
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    if not shutil.which("chronyc"):   # ... no chrony to ask on this machine: the clock is not checked, the night records
        state, out, _ = setup(os.path.join(tmp, "none"), **kw)
        rebooted(state)
        nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time() + 86400), clock_synced=True))
        os.makedirs(out)
        pr = start(state)
        r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("launch") != "20261220_200000" and run_of(state),
                     what="recording, the clock not checked")
        assert not any(k in r for k in ("clock_floor", "clock_behind", "clock_wrong")) and r["clock_synced"] is False, r
        ask_stop(state, pr)
        assert pr.wait(30) == 0
    # the clock is a day before the last time the night wrote
    state, out, _ = setup(os.path.join(tmp, "back"), **kw)
    rebooted(state)
    ahead = nightrun.iso(time.time() + 86400)
    nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=ahead))
    os.makedirs(out)
    pr = start(state, env)
    try:
        r = wait_for(lambda: run_of(state).get("waiting") and run_of(state), what="waiting for the clock")
        assert r["clock_floor"] == ahead and r["clock_behind"] is True and "before" not in r["waiting"], r   # (chrony is given its time)
        r = waits(state, out, pr, "waiting for a clock that is wrong")
        log = open(os.path.join(out, "acquisition", "night_runner.log")).read()
        assert r["clock_floor"] == ahead and "recording anyway" not in log, r
        assert "(EE) the clock is not synchronized and said a time before" in log, log
        pr.kill()   # the runner dies while it waits: what it wrote since (by the wrong clock) must not free the next one
        pr.wait()
        pr = start(state, env)
        waits(state, out, pr, "waiting again after a crash")
        pr.send_signal(signal.SIGTERM)   # the machine is shut down while it waits
        assert pr.wait(30) == 0
        r = run_of(state)
        assert r["status"] == "interrupted" and r["clock_floor"] == ahead and r["clock_behind"] is True, r
        pr = start(state, env)
        waits(state, out, pr, "waiting again after a shutdown")
        pr.kill()   # the clock goes past the last time the night wrote (it is late by as long as the machine was off)
        pr.wait()
        nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time() - 10),
                                                              clock_floor=nightrun.iso(time.time() - 3600)))
        pr = start(state, env)
        waits(state, out, pr, "waiting once the clock has gone past that time")
        os.remove(flag)   # the GPS has its fix: chrony synchronizes the clock
        r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), what="recording once synchronized")
        assert not any(k in r for k in ("clock_floor", "clock_behind", "clock_wrong", "waiting")), r
        ask_stop(state, pr)
        assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    finally:
        if pr.poll() is None:
            pr.kill()
    # the runner dies before it looks at the clock (it waits for the disk): the time the night last wrote is kept
    open(flag, "w").close()
    state, out, _ = setup(os.path.join(tmp, "disk"), **kw)
    rebooted(state)
    ahead = nightrun.iso(time.time() + 86400)
    nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=ahead))
    pr = start(state, env)
    try:
        wait_for(lambda: "disk" in (run_of(state).get("waiting") or ""), what="waiting for the disk")
        pr.kill()
        pr.wait()
        r = run_of(state)
        assert r["clock_floor"] == ahead and r["clock_behind"] is True and nightrun.when(r["updated"]) < nightrun.when(ahead) - 80000, r
        os.makedirs(out)   # the disk is there at the next start
        pr = start(state, env)
        waits(state, out, pr, "waiting for the clock after a death before it was looked at")
        ask_stop(state, pr)   # Stop night ends the wait
        assert pr.wait(30) == 0
        r = run_of(state)
        assert r["status"] == "finished" and r["ended_by"] == "stop", r
    finally:
        if pr.poll() is None:
            pr.kill()


FAKE_CLOCK = r"""# python -c THIS nightrun.py ARGS: the runner, by a clock away from the real one by the seconds
# written in the file FAKE_CLOCK_OFFSET (time.monotonic() is left alone, as when the clock of a machine is set)
import os, runpy, sys, time
_real, _file = time.time, os.environ["FAKE_CLOCK_OFFSET"]
def _clock():
    try:
        with open(_file) as f:
            return _real() + float(f.read().strip() or 0)
    except (OSError, ValueError):
        return _real()
time.time = _clock
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def tag_time(tag):
    return calendar.timegm(time.strptime(tag, "%Y%m%d_%H%M%S"))


def test_launch_named_again_once_the_clock_is_set(tmp):
    """A night resumed on a machine that starts from an old date (no clock of its own, a power cut): its launch is
    named by that date while it waits, and named again once the clock is set, before anything is recorded. Its name is
    read as its time (Monitor, the runs of FMDT): left at the old date, it would hide behind the launches before."""
    runners, states = [], []

    def begin(sub, chrony_says_unsync=False, **plan):
        """A night to resume after a restart, its runner by a clock 40 days back: (state, out, offset file, flag)."""
        os.makedirs(sub, exist_ok=True)
        offset, flag = os.path.join(sub, "offset"), os.path.join(sub, "unsync")
        with open(offset, "w") as f:
            f.write("-3456000")
        if chrony_says_unsync:
            open(flag, "w").close()
        state, out, _ = setup(sub, restart_after_reboot=True, simulated=False, **plan)
        rebooted(state)   # (the night wrote last a moment ago, whatever the day this test runs: the clock is behind it)
        nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time())))
        states.append(state)
        return state, out, offset, flag

    def set_clock(offset):
        with open(offset + ".part", "w") as f:
            f.write("0")
        os.replace(offset + ".part", offset)

    def go(state, sub, offset=None, flag=None):
        runners.append(start(state, dict({"PATH": fake_bin(sub, chronyc=FAKE_CHRONYC)}, **({"FAKE_CHRONY_UNSYNC": flag} if flag else {})),
                             clock=offset))
        return runners[-1]

    try:
        # the clock is set while the night waits for its disk: named again at once, and nothing is made where the
        # disk is to come (the folder of the night made there would end the wait)
        state, out, offset, _ = begin(tmp)
        pr = go(state, tmp, offset)
        r = wait_for(lambda: "disk" in (run_of(state).get("waiting") or "") and run_of(state), what="waiting for the disk")
        old = r["launch"]
        assert abs(tag_time(old) - (time.time() - 3456000)) < 120 and r["launches"] == ["20261220_200000", old], r
        set_clock(offset)
        r = wait_for(lambda: run_of(state).get("launch") != old and run_of(state), timeout=20, what="named again while it waits")
        new = r["launch"]
        assert abs(tag_time(new) - time.time()) < 120 and r["launches"] == ["20261220_200000", new] and "disk" in r["waiting"], r
        time.sleep(1)
        assert not os.path.exists(out), "the folder of the night was made while its disk was waited for"
        os.makedirs(out)   # the disk of the night is mounted
        r = wait_for(lambda: run_of(state).get("status") == "running" and (run_of(state).get("fmdt") or {}).get("run") == 1 and run_of(state),
                     timeout=30, what="recording")
        assert r["launch"] == new and r["launches"] == ["20261220_200000", new], r
        log = open(os.path.join(out, "acquisition", "night_runner.log")).read()
        assert "launch %s is named %s" % (old, new) in log and "waiting for the disk of the night" in log, log
        assert "night resumed (launch %s," % new in log, log
        assert json.load(open(os.path.join(out, "config", "camera.json")))["launch"] == new
        names = sorted(os.listdir(os.path.join(out, "time")))
        assert "chrony_start_%s.txt" % new in names and not [n for n in names if old in n], names
        runs = sorted(os.listdir(os.path.join(out, "fmdt", "live")))
        assert runs == ["%s_run_1" % new], runs
        ask_stop(state, pr)
        assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
        # a resume that did not see the clock move keeps its name
        sub = os.path.join(tmp, "same")
        state, out, _ = setup(sub, restart_after_reboot=True)
        rebooted(state)
        states.append(state)
        pr = go(state, sub)
        r = wait_for(lambda: "disk" in (run_of(state).get("waiting") or "") and run_of(state), what="waiting for the disk")
        old = r["launch"]
        os.makedirs(out)
        r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), timeout=30, what="recording")
        assert r["launch"] == old and "is named" not in open(os.path.join(out, "acquisition", "night_runner.log")).read(), r
        ask_stop(state, pr)
        assert pr.wait(30) == 0
        # the clock is set while the night waits for it, chrony gets its time a little later (a GPS fix): the case of
        # the field. Named again as soon as the clock moves; the event of the resume follows.
        sub = os.path.join(tmp, "clock")
        state, out, offset, flag = begin(sub, chrony_says_unsync=True, fmdt={"enabled": False})
        os.makedirs(out)
        pr = go(state, sub, offset, flag)
        r = wait_for(lambda: "clock" in (run_of(state).get("waiting") or "") and run_of(state), what="waiting for the clock")
        old = r["launch"]
        assert abs(tag_time(old) - (time.time() - 3456000)) < 120 and r["clock_behind"] is True, r
        assert [e for e in r["events"] if "(launch %s," % old in e["msg"]], r
        set_clock(offset)
        r = wait_for(lambda: run_of(state).get("launch") != old and run_of(state), timeout=20, what="named again while it waits")
        new = r["launch"]
        assert "clock" in r["waiting"] and r["status"] == "starting" and r["launches"] == ["20261220_200000", new], r
        os.remove(flag)
        r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), timeout=30, what="recording")
        assert r["launch"] == new and abs(tag_time(new) - time.time()) < 120 and not r.get("waiting"), r
        ev = [e for e in r["events"] if "night resumed" in e["msg"]]
        assert len(ev) == 1 and "(launch %s," % new in ev[0]["msg"] and abs(nightrun.when(ev[0]["t"]) - time.time()) < 120, ev
        names = sorted(os.listdir(os.path.join(out, "time")))
        assert "chrony_start_%s.txt" % new in names and not [n for n in names if old in n], names
        ask_stop(state, pr)
        assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
        # ... and the night stopped while it still waits for chrony: what its end writes carries the new name
        sub = os.path.join(tmp, "stop")
        state, out, offset, flag = begin(sub, chrony_says_unsync=True, fmdt={"enabled": False})
        os.makedirs(out)
        pr = go(state, sub, offset, flag)
        r = wait_for(lambda: "clock" in (run_of(state).get("waiting") or "") and run_of(state), what="waiting for the clock")
        old = r["launch"]
        set_clock(offset)
        new = wait_for(lambda: run_of(state).get("launch") != old and run_of(state), timeout=20, what="named again while it waits")["launch"]
        ask_stop(state, pr)
        assert pr.wait(30) == 0 and run_of(state)["status"] == "finished" and run_of(state)["launch"] == new, run_of(state)
        names = sorted(os.listdir(os.path.join(out, "time")))
        assert "chrony_end_%s.txt" % new in names and not [n for n in names if old in n], names
    finally:
        for pr in runners:   # (a runner that waits for the clock has no end of its own)
            if pr.poll() is None:
                pr.kill()
                pr.wait()
        for state in states:   # ... nor has the driver of a night left recording (a session of its own)
            for k, pid in (run_of(state).get("pids") or {}).items():
                if k != "runner" and pid:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass


def test_end_comes_while_waiting_for_the_clock(tmp):
    """A night resumed that waits for a clock back in time, until its end by that clock (late: the night is over for
    sure): finished by its end time, its driver never started, and what it knew of the clock is left for its
    schedule to read."""
    flag = os.path.join(tmp, "unsync")
    open(flag, "w").close()
    # (its end: more than 60 s away, or the runner would say at its start that the night ended while it was down)
    state, out, _ = setup(tmp, restart_after_reboot=True, clock_wait_s=2, simulated=False, fmdt={"enabled": False}, until=until_in(75))
    rebooted(state)
    nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time() + 86400)))
    os.makedirs(out)
    pr = start(state, {"PATH": fake_bin(tmp, chronyc=FAKE_CHRONYC), "FAKE_CHRONY_UNSYNC": flag})
    try:
        wait_for(lambda: run_of(state).get("clock_wrong") is True, what="waiting for the clock")
        assert pr.wait(90) == 0
        r = run_of(state)
        assert r["status"] == "finished" and r["ended_by"] == "time" and "waited to resume" in r["outcome"], r
        assert "waiting" not in r or r["waiting"] is None, r
        assert r["clock_behind"] is True and not os.path.exists(os.path.join(out, "args.txt")), r
    finally:
        if pr.poll() is None:
            pr.kill()


def test_driver_refuses(tmp):
    state, out, _ = setup(tmp)
    assert start(state, {"FAKE_DRIVER": "refuse"}).wait(30) == 0
    r = run_of(state)
    assert r["status"] == "refused" and "no such camera" in r["error"], r


def test_missing_driver(tmp):
    state, out, p = setup(tmp)
    p["driver"]["binary"] = os.path.join(tmp, "nope")
    nightrun.write_json(nightrun.files(state)["plan"], p)
    assert start(state).wait(30) == 0
    r = run_of(state)
    assert r["status"] == "refused" and "missing" in r["error"], r


def test_fmdt_crash_loop(tmp):
    old = nightrun.FMDT_GIVE_UP
    state, out, _ = setup(tmp)
    pr = start(state, {"FAKE_FMDT_EXIT": "3"})
    # quick failures in a row, waits 2, 4, 8, 16 s between them: given up at the 5th (about 30 s)
    r = wait_for(lambda: (run_of(state).get("fmdt") or {}).get("state") == "given_up" and run_of(state), 60, "FMDT given up")
    assert r["fmdt"]["quick_failures"] == old and "not started again" in r["fmdt"]["error"], r["fmdt"]
    assert r["status"] == "running"   # the recording goes on
    runs = len(os.listdir(os.path.join(out, "fmdt", "live"))) - 1   # fmdt_index.csv is not written by the fake
    time.sleep(3)
    assert len(os.listdir(os.path.join(out, "fmdt", "live"))) - 1 == runs, "FMDT started again after it was given up"
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    rec = launches.read(os.path.join(out, "acquisition"))[0]   # the record of the launch: each run, and FMDT given up
    assert [(x["state"], x["rc"]) for x in rec["fmdt"]] == [("ended", 3)] * old and rec["detection"]["state"] == "given_up", rec


def test_fmdt_periodic_restart(tmp):
    """restart_h of the preset: the runner starts a new run of FMDT every period, the recording going on; never a
    failure of FMDT, never close to the end of the night, never while FMDT is stopped from Campaign."""
    state, out, _ = setup(tmp, fmdt={"restart_s": 6})
    f = nightrun.files(state)
    pr = start(state)
    t0 = time.time()
    wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 1, what="FMDT run 1")
    r = wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 2 and run_of(state), timeout=30, what="FMDT run 2, by itself")
    assert time.time() - t0 >= 6 and r["fmdt"]["quick_failures"] == 0 and r["status"] == "running", r
    r = wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 3 and run_of(state), timeout=30, what="FMDT run 3, by itself")
    assert r["fmdt"]["quick_failures"] == 0 and r["fmdt"]["state"] == "running", r["fmdt"]
    log = open(os.path.join(out, "acquisition", "night_runner.log")).read()
    assert log.count("the periodic restart of its preset") == 2 and "quick failure" not in log, log
    open(f["paused"], "w").close()   # stopped from Campaign: the period does not start it again
    pr.send_signal(signal.SIGUSR1)
    wait_for(lambda: (run_of(state).get("fmdt") or {}).get("state") == "paused", what="FMDT paused")
    time.sleep(8)
    assert run_of(state)["fmdt"]["run"] == 3 and run_of(state)["fmdt"]["state"] == "paused"
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    acq = open(os.path.join(out, "acquisition", "acquisition.log")).read()   # the driver was asked: twice by the period, once for the pause
    assert acq.count("FMDT restart requested (SIGUSR1)") == 3, acq
    # close to the end of the night: left alone
    sub = os.path.join(tmp, "end")
    state, out, _ = setup(sub, fmdt={"restart_s": 4}, until=until_in(20))
    pr = start(state)
    assert pr.wait(60) == 0 and run_of(state)["status"] == "finished"
    assert run_of(state)["fmdt"]["run"] == 1 and "periodic restart" not in open(os.path.join(out, "acquisition", "night_runner.log")).read()
    # the period of a preset: hours, a quarter of an hour at least, off by default
    rn = nightrun.Runner.__new__(nightrun.Runner)
    for preset, want in (({}, 0), ({"restart_h": 0}, 0), ({"restart_h": 2}, 7200), ({"restart_h": 0.01}, 900), ({"restart_h": "x"}, 0), ({"restart_h": -1}, 0)):
        rn.plan = {"fmdt": {"preset": preset}}
        assert rn.fmdt_period() == want, (preset, rn.fmdt_period())


def test_fmdt_that_does_not_end(tmp):
    """An FMDT asked to end that stays there and does nothing (a driver that waits for the next run gives it nothing
    more): the runner ends it after a while, a new run starts, and it is not a failure of FMDT. The run is announced
    to the driver before each start, the announce removed at the end."""
    assert nightrun.cpu_ticks(os.getpid()) is not None or not os.path.exists("/proc/self/stat")
    assert nightrun.cpu_ticks(2 ** 22 + 12345) is None
    fifo = os.path.join(tmp, "x.fifo")
    nightrun.announce_run(fifo, 7)
    assert open(fifo + ".run").read() == "7\n" and not os.path.exists(fifo + ".run.tmp")
    nightrun.announce_run(os.path.join(tmp, "no", "such", "x.fifo"), 1)   # cannot be written: no error, no file
    if nightrun.cpu_ticks(os.getpid()) is None:
        return "no /proc on this machine: the end by the runner is not tried"
    state, out, _ = setup(tmp, fmdt={"end_max_s": 12})
    pr = start(state, {"FAKE_FMDT_SLEEP": "600"})
    try:
        wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 1, what="FMDT run 1")
        ann = run_of(state)["fifo"] + ".run"
        assert open(ann).read() == "1\n"
        time.sleep(6)   # (the driver takes SIGUSR1 once it has lived 5 s)
        pr.send_signal(signal.SIGUSR1)
        r = wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 2 and run_of(state), timeout=60,
                     what="FMDT run 2, the first one ended by the runner")
        assert r["fmdt"]["quick_failures"] == 0 and r["status"] == "running", r
        assert open(ann).read() == "2\n"
        log = open(os.path.join(out, "acquisition", "night_runner.log")).read()
        assert "ended by the night runner" in log and "FMDT run 1 ended" in log, log
        ask_stop(state, pr)
        time.sleep(3)
        os.kill(r["pids"]["fmdt"], signal.SIGKILL)   # (run 2 hangs too: the runner would wait three minutes for it)
        assert pr.wait(40) == 0 and run_of(state)["status"] == "finished"
        runs = launches.read(os.path.join(out, "acquisition"))[0]["fmdt"]   # the record tells a run the runner ended
        assert [(x["run"], x["state"]) for x in runs] == [(1, "killed"), (2, "ended")] and runs[1]["rc"] == -signal.SIGKILL, runs
        assert not os.path.exists(ann) and not os.path.exists(ann[:-4])
    finally:
        if pr.poll() is None:   # an assertion failed: nothing of this night is left running
            pids = (run_of(state) or {}).get("pids") or {}
            pr.kill()
            for k in ("driver", "fmdt"):
                try:
                    os.kill(pids.get(k) or -1, signal.SIGKILL) if pids.get(k) else None
                except OSError:
                    pass


def test_fmdt_live_and_pause(tmp):
    state, out, _ = setup(tmp)
    f = nightrun.files(state)
    pr = start(state)
    wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 1, what="FMDT run 1")
    nightrun.write_json(f["live"], {"values": {"hyst_lo": "30", "hyst_hi": "50", "knn_d": "40", "trk_ddev": "7"},
                                    "opts": "--trk-angle 15"})
    pr.send_signal(signal.SIGUSR1)
    r = wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 2 and run_of(state), what="FMDT run 2")
    assert r["fmdt"]["params"]["hyst_lo"] == "30" and r["fmdt"]["quick_failures"] == 0, r["fmdt"]
    run1 = os.path.join(out, "fmdt", "live", r["launch"] + "_run_1", "frame_logs.logz")
    wait_for(lambda: os.path.exists(run1), what="run 1 packed during the night")   # by the runner, while it records
    cmd = open(os.path.join(r["fmdt"]["dir"], "command.txt")).read()
    assert cmd.index("--trk-angle 15") < cmd.index("--trk-angle 10"), cmd   # live first: FMDT keeps the first one
    open(f["paused"], "w").close()
    pr.send_signal(signal.SIGUSR1)
    wait_for(lambda: (run_of(state).get("fmdt") or {}).get("state") == "paused", what="FMDT paused")
    acq = os.path.join(out, "acquisition")
    assert launches.read(acq)[0]["detection"]["state"] == "paused", launches.read(acq)
    time.sleep(2.5)
    assert run_of(state)["fmdt"]["run"] == 2
    os.remove(f["paused"])
    wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 3, what="FMDT run 3 after the pause")
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    rec = launches.read(acq)[0]   # the record of the launch: the three runs, each with its start and its end
    assert [(x["run"], x["state"]) for x in rec["fmdt"]] == [(1, "ended"), (2, "ended"), (3, "ended")], rec["fmdt"]
    assert all(x["t1"] >= x["t0"] and x["pid"] > 1 for x in rec["fmdt"]) and rec["fmdt"][1]["t0"] >= rec["fmdt"][0]["t1"], rec["fmdt"]
    assert rec["detection"]["state"] == "on" and rec["closed"]["rc"] == 0, rec


def test_runner_crash_resumes(tmp):
    state, out, _ = setup(tmp)
    pr = start(state)
    first = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), what="running")
    driver_pid, fmdt_pid = first["pids"]["driver"], first["pids"]["fmdt"]
    pr.kill()   # the runner dies; its driver and FMDT go on (without systemd nothing stops them)
    pr.wait()
    assert nightrun.alive(driver_pid) and nightrun.alive(fmdt_pid)
    assert os.path.exists(first["fifo"]) and os.path.exists(first["fifo"] + ".run"), first["fifo"]
    pr = start(state)   # what systemd does (Restart=on-failure)
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("launch") != first["launch"]
                 and run_of(state), what="resumed")
    assert r["resumes"] == 1 and len(r["launches"]) == 2 and "crash" in r["events"][-1]["msg"], r
    time.sleep(0.5)
    assert not nightrun.alive(driver_pid) and not nightrun.alive(fmdt_pid), "the programs of the crashed launch were left running"
    assert not os.path.exists(first["fifo"]) and not os.path.exists(first["fifo"] + ".run"), "the FIFO of the crashed launch was left"
    assert r["fifo"] != first["fifo"] and os.path.exists(r["fifo"])
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    assert not os.path.exists(r["fifo"]) and not os.path.exists(r["fifo"] + ".run")


def test_reboot(tmp):
    for restart in (False, True):
        sub = os.path.join(tmp, str(restart))
        state, out, p = setup(sub, restart_after_reboot=restart)
        f = nightrun.files(state)
        nightrun.write_json(f["run"], {"plan_id": "p1", "status": "running", "boot_id": "another-boot", "launch": "20261220_200000",
                                       "launches": ["20261220_200000"], "resumes": 0, "updated": "2026-12-20T21:00:00Z"})
        os.makedirs(out, exist_ok=True)   # the folder of the night, from before the restart
        pr = start(state)
        if not restart:
            assert pr.wait(30) == 0
            r = run_of(state)
            assert r["status"] == "failed" and "restarted" in r["error"], r
        else:
            r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("launch") != "20261220_200000"
                         and run_of(state), what="resumed after reboot")
            assert "machine restarted" in r["events"][-1]["msg"], r
            ask_stop(state, pr)
            assert pr.wait(30) == 0


FAKE_SYSTEMD_RUN = r'''#!/usr/bin/env python3
# systemd-run --user ... -E K=V ... -- CMD...: records its arguments, runs CMD apart as a transient unit would: in the
# environment of the user manager (its own home), never in the one of who asks, plus the -E variables
import json, os, subprocess, sys
a = sys.argv[1:]
open(os.environ["FAKE_SYSTEMD_RUN_LOG"], "a").write(json.dumps(a) + "\n")
i = a.index("--")
env = {"HOME": os.environ["FAKE_MANAGER_HOME"], "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"}
for k, v in zip(a, a[1:i]):
    if k == "-E":
        env[v.split("=", 1)[0]] = v.split("=", 1)[1]
p = subprocess.Popen(a[i + 1:], env=env, start_new_session=True, stdin=subprocess.DEVNULL, cwd="/")
open(os.path.join(os.environ["FAKE_MANAGER_HOME"], a[a.index("--unit") + 1] + ".pid"), "w").write(str(p.pid))
'''
FAKE_SYSTEMCTL = r'''#!/bin/sh
# systemctl --user is-active --quiet UNIT: whether the command the stand-in of systemd-run started still runs
echo "$*" >> "$FAKE_MANAGER_HOME/systemctl.txt"
[ "$1 $2" = "--user is-active" ] && kill -0 "$(cat "$FAKE_MANAGER_HOME/$4.pid" 2>/dev/null)" 2>/dev/null && exit 0
exit 3
'''


def test_pack_handed_to_a_unit(tmp):
    """Under systemd (INVOCATION_ID), the runs left at the end go to systemd-run: a unit of their own, its output in
    night_runner.log (a night folder with a space in its path). A unit starts with the environment of the user
    manager: it is given where the state and the configuration of the runner are, so that the packing says that it
    writes where the runner looks, and the runner does not wait for a packing it cannot see."""
    bin_dir, manager = os.path.join(tmp, "bin"), os.path.join(tmp, "home of the user manager")
    os.makedirs(bin_dir)
    os.makedirs(manager)
    for name, text in (("systemd-run", FAKE_SYSTEMD_RUN), ("systemctl", FAKE_SYSTEMCTL)):
        with open(os.path.join(bin_dir, name), "w") as f:
            f.write(text)
        os.chmod(os.path.join(bin_dir, name), 0o755)
    state, out, _ = setup(os.path.join(tmp, "HDD Backup"), until=until_in(4))
    calls = os.path.join(tmp, "calls.jsonl")
    pr = start(state, env={"INVOCATION_ID": "x", "PATH": bin_dir + os.pathsep + os.environ["PATH"], "FAKE_SYSTEMD_RUN_LOG": calls,
                           "FAKE_MANAGER_HOME": manager})
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    a = json.loads(open(calls).read().splitlines()[0])
    assert a[:4] == ["--user", "--collect", "--quiet", "--unit"] and a[4].startswith("meteorlink-pack-") and "Nice=15" in a, a
    given = dict(v.split("=", 1) for k, v in zip(a, a[1:a.index("--")]) if k == "-E")
    assert given.get("HOME") == os.path.join(state, "home") and given.get("XDG_CONFIG_HOME") == os.path.join(state, "no_config"), given
    log = os.path.join(out, "acquisition", "night_runner.log")
    wait_for(lambda: "verified" in open(log).read(), what="packed by the unit, its output in night_runner.log")
    run1 = os.path.join(out, "fmdt", "live", run_of(state)["launch"] + "_run_1", "frame_logs.logz")
    assert os.path.exists(run1)
    # (systemctl.txt: there when the runner asked whether the unit lives, which it does not when the packing had
    # said that it writes already)
    left = sorted(set(os.listdir(manager)) - {a[4] + ".pid", "systemctl.txt"})
    assert left == [], "the packing kept its state in the home of the user manager, where the runner does not look: %s" % left
    assert os.path.isdir(os.path.join(state, "home", ".local", "state", "meteorlink", "writers")), "the packing never said that it writes"


def launch_records(out):
    acq = os.path.join(out, "acquisition")
    return launches.read(acq), launches.Launches(acq).refresh()


NO_FMDT = {"enabled": False, "why_off": "no detection in this test"}


def test_launch_record(tmp):
    """Each start of the driver has its record, written before the driver starts (recording/launches.py): its number,
    the boot of the machine, where the log of the driver stood; then the session of the driver, each run of FMDT, and
    its end. The part of the log of the launch starts with the line that names it, and the segments the driver
    announces there are proven to be its own."""
    state, out, p = setup(tmp)
    p["driver"]["features"] = ["segment_lines", 7]   # what Campaign kept of the check of the driver, noted in the record
    nightrun.write_json(nightrun.files(state)["plan"], p)
    pr = start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), what="running")
    recs, _ = launch_records(out)
    assert len(recs) == 1 and (recs[0]["n"], recs[0]["launch"], recs[0]["mode"]) == (1, r["launch"], "full"), recs
    assert recs[0]["features"] == ["segment_lines"] and recs[0]["version"] == launches.VERSION, recs
    assert recs[0]["boot_id"] == nightrun.boot_id() and (recs[0]["log_size"], recs[0]["index_size"]) == (0, 0), recs
    assert recs[0]["driver"] == {"pid": r["pids"]["driver"], "sid": r["pids"]["driver"]} and not recs[0].get("closed"), recs
    assert launches.driver_over(recs[0], nightrun.boot_id()) is False   # it records
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    recs, L = launch_records(out)
    rec = recs[0]
    assert rec["closed"]["rc"] == 0 and launches.driver_over(rec, nightrun.boot_id()) is True, rec
    assert [(x["run"], x["state"], x["rc"]) for x in rec["fmdt"]] == [(1, "ended", 0)] and rec["detection"]["state"] == "on", rec
    first = open(os.path.join(out, "acquisition", "acquisition.log")).readline()
    assert "] (II) night runner: launch 1 %s full: " % r["launch"] in first and " acquire --out " in first, first
    e = L.list[0]
    assert e["proven"] and e["starts"] == 1 and [f for _, f in e["segments"]] == [0], L.list
    seg = e["segments"][0][0]
    assert os.path.exists(os.path.join(out, "recording", seg + ".bin")) and L.of(seg + ".bin") == (1, 0), seg
    assert sorted(x for x in os.listdir(os.path.join(out, "acquisition")) if "launch" in x) == ["launch_1.json"]


def test_launch_records_of_a_resume(tmp):
    """A runner that crashed: the launch that resumes the night has the next number, the record of the launch before
    is closed once its driver is stopped, and each launch keeps the segments its driver announced."""
    state, out, _ = setup(tmp, until=until_in(600), fmdt=NO_FMDT)
    env = {"FAKE_DRIVER_SEGMENTS": "1"}
    pr = start(state, env)
    first = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), what="running")
    pr.kill()
    pr.wait()
    recs, _ = launch_records(out)
    assert nightrun.alive(first["pids"]["driver"]) and not recs[0].get("closed"), recs
    assert launches.driver_over(recs[0], nightrun.boot_id()) is False   # the driver the crash left records
    time.sleep(1.1)   # (the names of the segments go by the second)
    pr = start(state, env)
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("launch") != first["launch"]
                 and run_of(state), what="resumed")
    recs, L = launch_records(out)
    assert [(x["n"], x["launch"]) for x in recs] == [(1, first["launch"]), (2, r["launch"])] and "alive_before" not in recs[1], recs
    assert recs[0]["closed"]["by"] == 2 and recs[1]["log_size"] > 0 and recs[1]["detection"]["state"] == "off", recs
    assert [(e["n"], e["proven"], len(e["segments"])) for e in L.list] == [(1, True, 1), (2, True, 1)], L.list
    assert L.list[0]["segments"] != L.list[1]["segments"] and L.list[0]["end"] == recs[1]["log_size"], L.list
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    assert launches.read(os.path.join(out, "acquisition"))[1]["closed"]["rc"] == 0


def test_launch_while_another_driver_lives(tmp):
    """In a folder where the driver of a launch before lives, or where nothing says it ended (a record that cannot be
    read), the night records all the same: the new launch names them (alive_before), the runner says it, and nothing
    written during it is proven. A launch whose driver was never started (its part of the log holds no start) is
    closed. A line a power cut left without end in the log of the driver is ended first: the part of the new launch
    starts on a line of its own."""
    state, out, _ = setup(tmp, fmdt=NO_FMDT)
    acq = os.path.join(out, "acquisition")
    os.makedirs(acq)
    log = os.path.join(acq, "acquisition.log")
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], start_new_session=True)
    try:
        base = {"version": 1, "mode": "full", "boot_id": nightrun.boot_id(), "log_size": 0, "index_size": 0}
        with open(log, "w") as f:
            f.write("[t] (II) night runner: launch 1 20261220_180000 full: driver acquire\n[t] (II) segment seg_20261220_180000.000.bin first=0")
        launches.write(acq, dict(base, n=1, launch="20261220_180000", driver={"pid": other.pid, "sid": other.pid}), new=True)
        with open(os.path.join(acq, "launch_2.json"), "w") as f:
            f.write("{")
        launches.write(acq, dict(base, n=3, launch="20261220_180500", log_size=os.path.getsize(log)), new=True)
        pr = start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
        wait_for(lambda: open(log).read().count(" (II) segment ") == 2, what="the segment of the new launch")
        ask_stop(state, pr)
        assert pr.wait(30) == 0 and run_of(state)["status"] == "finished", run_of(state)
        recs, L = launch_records(out)
        assert [x["n"] for x in recs] == [1, 2, 3, 4] and recs[3]["launch"] == run_of(state)["launch"], recs
        assert not recs[0].get("closed") and recs[1].get("unreadable") and recs[2]["closed"]["by"] == 4, recs
        assert recs[3]["alive_before"] == [1, 2] and recs[3]["closed"]["rc"] == 0, recs[3]
        assert not L.list[3]["proven"] and "lived" in L.list[3]["why"] and L.list[3]["starts"] == 1, L.list[3]
        assert not any(e["proven"] for e in L.list) and L.by_name == {}, (L.list, L.by_name)
        assert "unrecorded_before" not in recs[3] and L.stray == [], (recs[3], L.stray)   # every start has its record
        said = open(os.path.join(acq, "night_runner.log")).read()
        assert "(WW) the camera driver of launch 1, 2 of this folder lives, or may" in said, said
        data = open(log, "rb").read()
        assert b"seg_20261220_180000.000.bin first=0 [cut short]\n[" in data, data[:400]   # the line cut short is ended, as such
        assert b"] (II) night runner: launch 4 " in data[recs[3]["log_size"]:].split(b"\n")[0], data[:400]
        assert launches.driver_over(recs[0], nightrun.boot_id()) is False
    finally:
        other.kill()
        other.wait()
    wait_for(lambda: launches.driver_over(launches.read(acq)[0], nightrun.boot_id()) is True, what="the session of the other driver gone")


def test_launch_without_record(tmp):
    """A record that cannot be written never keeps a night from recording: the driver is started with the line of
    before in its log, the runner says it, and nothing of this launch is proven. Nor of the launch after it in this
    folder: nothing says when the driver that has no record ended, the new record notes it (unrecorded_before) and
    the runner says it."""
    state, out, _ = setup(tmp, until=until_in(600), fmdt=NO_FMDT)
    acq, env = os.path.join(out, "acquisition"), {"FAKE_DRIVER_SEGMENTS": "1"}
    log, said = os.path.join(acq, "acquisition.log"), os.path.join(acq, "night_runner.log")
    os.makedirs(os.path.join(acq, ".launch_1.json.tmp"))   # a folder where the record is written first
    pr = start(state, env)
    first = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), what="running")
    wait_for(lambda: " (II) segment " in open(log).read(), what="the segment of the driver")
    assert launches.read(acq) == [] and os.listdir(os.path.join(out, "recording")) != []
    line = open(log).readline()
    assert "] (II) night runner: " in line and " acquire --out " in line and "night runner: launch " not in line, line
    assert "(WW) no record of this launch" in open(said).read()
    L = launches.Launches(acq).refresh()
    assert L.list == [] and L.by_name == {} and L.unrecorded(nightrun.boot_id()), (L.list, L.stray)
    pr.kill()   # the runner crashes: the driver that has no record is left
    pr.wait()
    os.rmdir(os.path.join(acq, ".launch_1.json.tmp"))
    time.sleep(1.1)   # (the names of the segments go by the second)
    pr = start(state, env)
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("launch") != first["launch"]
                 and run_of(state), what="resumed")
    wait_for(lambda: open(log).read().count(" (II) segment ") == 2, what="the segment of the launch that resumes")
    recs, L = launch_records(out)
    assert [(x["n"], x["launch"], x.get("unrecorded_before")) for x in recs] == [(1, r["launch"], True)] and "alive_before" not in recs[0], recs
    assert not L.list[0]["proven"] and "has no record" in L.list[0]["why"] and L.list[0]["starts"] == 1 and L.by_name == {}, L.list
    assert "(WW) a camera driver was started in this folder without a launch record" in open(said).read()
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    assert launches.read(acq)[0]["closed"]["rc"] == 0


def test_launch_whatever_is_wrong_with_the_records(tmp):
    """Nothing that is wrong with the records of the launches keeps a night from recording, nor ends its runner: a
    record of a launch before that holds what a record cannot hold (damaged, or of another version) is one that
    cannot be read; a plan that says of the driver what cannot be leaves the launch without a record."""
    state, out, p = setup(tmp, fmdt=NO_FMDT)
    acq = os.path.join(out, "acquisition")
    os.makedirs(acq)
    log, said = os.path.join(acq, "acquisition.log"), os.path.join(acq, "night_runner.log")
    base = {"version": 1, "mode": "full", "boot_id": nightrun.boot_id(), "log_size": 0, "index_size": 0}
    for n, more in ((1, {"alive_before": 1}), (2, {"driver": "x"}), (3, {"closed": [1]}), (4, {"version": 9})):
        with open(os.path.join(acq, "launch_%d.json" % n), "w") as f:
            json.dump(dict(base, n=n, launch="20261220_18000%d" % n, **more), f)
    pr = start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
    wait_for(lambda: os.path.exists(log) and " (II) segment " in open(log).read(), what="the segment of the driver")
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished", run_of(state)
    recs, L = launch_records(out)
    assert [x["n"] for x in recs] == [1, 2, 3, 4, 5] and all(x.get("unreadable") for x in recs[:4]), recs
    assert recs[4]["alive_before"] == [1, 2, 3, 4] and recs[4]["closed"]["rc"] == 0 and not L.list[4]["proven"], recs[4]
    # a new night in this folder, whose plan says what cannot be of the driver: it records, without a record
    time.sleep(1.1)   # (another launch name, to the second)
    setup(tmp, plan_id="p2", fmdt=NO_FMDT, driver=dict(p["driver"], features=7))
    pr = start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
    wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("plan_id") == "p2", what="the new start")
    wait_for(lambda: open(log).read().count(" (II) segment ") == 2, what="the segment of the new start")
    assert "(WW) no record of this launch" in open(said).read(), open(said).read()[-600:]
    nightrun.write_json(nightrun.files(state)["stop"], {"plan_id": "p2", "t": time.time()})
    pr.send_signal(signal.SIGTERM)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished", run_of(state)
    assert [x["n"] for x in launches.read(acq)] == [1, 2, 3, 4, 5], launches.read(acq)
    assert launches.Launches(acq).refresh().unrecorded(nightrun.boot_id())   # a launch after it would not be proven


def test_launch_left_open(tmp):
    """Something the driver started outlives it (the program of a wrapper that does not end): the record of the launch
    stays open and the runner says it; the launch is over once nothing of the session of the driver is left."""
    state, out, _ = setup(tmp, fmdt=NO_FMDT)
    acq, pid = os.path.join(out, "acquisition"), os.path.join(tmp, "child.pid")
    pr = start(state, {"FAKE_DRIVER_CHILD": pid})
    wait_for(lambda: os.path.exists(pid), what="the program the driver starts")
    try:
        wait_for(lambda: run_of(state).get("status") == "running", what="running")
        ask_stop(state, pr)
        assert pr.wait(30) == 0 and run_of(state)["status"] == "finished", run_of(state)
        rec = launches.read(acq)[0]
        assert not rec.get("closed") and launches.driver_over(rec, nightrun.boot_id()) is False, rec
        assert "(WW) something of the camera driver of this launch still lives" in open(os.path.join(acq, "night_runner.log")).read()
    finally:
        os.kill(int(open(pid).read()), signal.SIGKILL)
    wait_for(lambda: launches.driver_over(launches.read(acq)[0], nightrun.boot_id()) is True, what="the program of the driver gone")


def test_force_stop(tmp):
    """A driver that ignores SIGTERM (a camera stuck on USB): a second stop (Force the stop) kills it."""
    state, out, _ = setup(tmp)
    pr = start(state, env={"FAKE_DRIVER": "ignore-term"})
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), what="running")
    drv = r["pids"]["driver"]
    ask_stop(state, pr)
    wait_for(lambda: run_of(state).get("status") == "stopping", what="stopping")
    time.sleep(2)
    assert nightrun.alive(drv) and pr.poll() is None   # it ignores SIGTERM: still there
    pr.send_signal(signal.SIGTERM)   # Force the stop
    assert pr.wait(30) == 0
    r = run_of(state)
    assert r["status"] == "finished" and not nightrun.alive(drv), r
    assert "stopped by force" in open(os.path.join(out, "acquisition", "night_runner.log")).read()


def test_early_usr1(tmp):
    """New FMDT values asked while the driver has just started: held until it has its handlers, the night goes on."""
    state, out, _ = setup(tmp)
    pr = start(state)
    wait_for(lambda: (run_of(state).get("pids") or {}).get("driver"), what="driver started")
    pr.send_signal(signal.SIGUSR1)
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), what="running")
    time.sleep(1)
    assert nightrun.alive(r["pids"]["driver"]) and run_of(state)["status"] == "running", run_of(state)
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"


def test_usr1_before_fmdt_is_connected(tmp):
    """New FMDT values asked while the driver is not connected to FMDT yet: a driver does nothing of a SIGUSR1 then.
    The runner asks again while the same run is there, so the run ends once connected, and the next one starts."""
    state, out, _ = setup(tmp)
    pr = start(state, {"FAKE_DRIVER_LATE": "9"})
    try:
        wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 1, what="FMDT run 1")
        time.sleep(6)   # (the driver takes SIGUSR1 once it has lived 5 s; it opens the FIFO after 9 s)
        acq = os.path.join(out, "acquisition", "acquisition.log")
        pr.send_signal(signal.SIGUSR1)
        r = wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 2 and run_of(state), timeout=40, what="FMDT run 2")
        assert r["fmdt"]["quick_failures"] == 0 and r["status"] == "running", r
        time.sleep(8)   # asked again a few times: nothing more once the run has ended
        a = open(acq).read()   # asked first while not connected (else this test shows nothing), then once connected
        assert run_of(state)["fmdt"]["run"] == 2 and a.count("FMDT restart requested (SIGUSR1)") == 1, a
        assert 0 <= a.find("SIGUSR1 while FMDT is not connected") < a.find("FMDT restart requested (SIGUSR1)"), a
        ask_stop(state, pr)
        assert pr.wait(40) == 0 and run_of(state)["status"] == "finished"
    finally:
        if pr.poll() is None:
            pids = (run_of(state) or {}).get("pids") or {}
            pr.kill()
            for k in ("driver", "fmdt"):
                try:
                    os.kill(pids.get(k) or -1, signal.SIGKILL) if pids.get(k) else None
                except OSError:
                    pass


def test_fmdt_cannot_start(tmp):
    """The folder of the per-frame logs cannot be written (internal disk full): FMDT fails, the recording goes on."""
    logs = os.path.join(tmp, "ro_logs")
    os.makedirs(logs)
    state, out, _ = setup(tmp, fmdt={"logs_dir": logs})
    os.chmod(logs, 0o500)
    try:
        pr = start(state)
        r = wait_for(lambda: ((run_of(state).get("fmdt") or {}).get("quick_failures") or 0) >= 1 and run_of(state),
                     what="a quick failure of FMDT")
        assert r["status"] in ("starting", "running") and nightrun.alive(r["pids"]["driver"]), r
        ask_stop(state, pr)
        assert pr.wait(30) == 0 and run_of(state)["status"] == "finished", run_of(state)
        assert "could not start" in open(os.path.join(out, "acquisition", "night_runner.log")).read()
        rec = launches.read(os.path.join(out, "acquisition"))[0]
        assert rec["fmdt"] and all(x["state"] == "not started" and "pid" not in x for x in rec["fmdt"]), rec
        assert rec["detection"]["state"] in ("on", "given_up"), rec   # asked for, though it never started
    finally:
        os.chmod(logs, 0o700)


def test_plan_of_another_boot(tmp):
    """A plan whose runner never started (a start that failed), then a reboot: no night starts by itself."""
    state, out, _ = setup(tmp, boot_id="another-boot")
    assert start(state).wait(10) == 0
    r = run_of(state)
    assert r["status"] == "failed" and "never started" in r["error"] and not os.path.exists(os.path.join(out, "args.txt")), r


def test_runner_lost(tmp):
    """Campaign's side: a night not final whose runner is gone and silent for a minute."""
    from meteorlink.campaign import night
    old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 120))
    new = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    gone = 2 ** 22 + 12345   # a pid that is not there
    old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 300))
    night.CAMPAIGN_START -= 600   # Campaign up for a while
    assert night.runner_lost({"status": "running", "updated": old, "pids": {"runner": gone}})
    assert not night.runner_lost({"status": "running", "updated": new, "pids": {"runner": gone}})   # systemd restarts it
    assert not night.runner_lost({"status": "finished", "updated": old, "pids": {"runner": gone}})
    assert not night.runner_lost({"status": "running", "updated": old, "pids": {"runner": os.getpid()}})
    saved, night.CAMPAIGN_START = night.CAMPAIGN_START + 600, time.time()   # Campaign just started (a boot): not yet
    assert not night.runner_lost({"status": "running", "updated": old, "pids": {"runner": gone}})
    night.CAMPAIGN_START = saved


def rebooted(state):
    nightrun.write_json(nightrun.files(state)["run"], {
        "plan_id": "p1", "status": "running", "boot_id": "another-boot", "launch": "20261220_200000",
        "launches": ["20261220_200000"], "resumes": 0, "updated": "2026-12-20T21:00:00Z"})


def test_reboot_waits_for_disk_and_camera(tmp):
    """After a restart of the machine: the disk is mounted late (Campaign mounts it), the camera comes late on USB."""
    state, out, _ = setup(tmp, restart_after_reboot=True)
    rebooted(state)
    path = nightrun.files(state)["run"]   # (what the launch before said of its keeper and of its encoder: they are gone)
    nightrun.write_json(path, dict(nightrun.read_json(path, {}), keeper={"pid": 1}, encoder={"pid": 1}))
    gate = os.path.join(tmp, "camera_plugged")
    pr = start(state, env={"FAKE_CAMERA_GATE": gate})
    r = wait_for(lambda: "disk" in (run_of(state).get("waiting") or "") and run_of(state), what="waiting for the disk")
    assert r["status"] == "starting" and "keeper" not in r and "encoder" not in r, r
    time.sleep(1)
    os.makedirs(out)   # the disk is mounted
    r = wait_for(lambda: "camera" in (run_of(state).get("waiting") or "") and run_of(state), timeout=20, what="waiting for the camera")
    assert not os.path.exists(os.path.join(out, "args.txt")), "the driver was started before its camera was seen"
    open(gate, "w").close()   # the camera is seen
    r = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), timeout=20, what="resumed")
    assert not r.get("waiting"), r
    log = open(os.path.join(out, "acquisition", "night_runner.log")).read()
    assert "waiting for the camera" in log and "the camera: ready" in log, log
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"


def test_reboot_disk_never_comes(tmp):
    """The disk is not there and the end of the night comes: failed, with why (no driver started)."""
    state, out, _ = setup(tmp, restart_after_reboot=True, until=until_in(64))
    rebooted(state)
    pr = start(state)
    assert pr.wait(40) == 0
    r = run_of(state)
    assert r["status"] == "failed" and "could not resume" in r["error"] and "not there" in r["error"], r
    assert not r.get("waiting"), r


def test_stop_while_waiting(tmp):
    """Stop from Campaign while the runner waits for the disk: finished at once."""
    state, out, _ = setup(tmp, restart_after_reboot=True)
    rebooted(state)
    pr = start(state)
    wait_for(lambda: run_of(state).get("waiting"), what="waiting")
    ask_stop(state, pr)
    assert pr.wait(15) == 0
    assert run_of(state)["status"] == "finished" and run_of(state)["ended_by"] == "stop", run_of(state)


def test_shutdown_interrupts(tmp):
    """A SIGTERM Campaign did not ask for (the machine shuts down): interrupted, resumed at the next start."""
    state, out, _ = setup(tmp, restart_after_reboot=True)
    pr = start(state)
    wait_for(lambda: run_of(state).get("status") == "running", what="running")
    pr.send_signal(signal.SIGTERM)
    assert pr.wait(30) == 0
    assert run_of(state)["status"] == "interrupted"


def test_new_start_packs_the_runs_left(tmp):
    """A night ended by a shutdown leaves its last run unpacked; started again in its folder (a new plan, not a
    resume), the runner packs that run during the night. A run another packing holds (its .part) is left alone."""
    state, out, _ = setup(tmp)
    pr = start(state)
    r = wait_for(lambda: (run_of(state).get("fmdt") or {}).get("run") == 1 and run_of(state), what="FMDT run 1")
    time.sleep(1.5)   # a few per-frame logs
    pr.send_signal(signal.SIGTERM)   # a shutdown: nothing is packed
    assert pr.wait(30) == 0 and run_of(state)["status"] == "interrupted"
    old = os.path.join(out, "fmdt", "live", r["launch"] + "_run_1")
    assert os.path.isfile(os.path.join(old, "log_path.txt")) and not os.path.exists(os.path.join(old, "frame_logs.logz"))
    held = os.path.join(out, "fmdt", "live", "20200101_000000_run_1")   # a run another process is packing
    os.makedirs(held)
    open(os.path.join(held, "log_path.txt"), "w").close()
    open(os.path.join(held, "frame_logs.logz.part"), "w").close()
    time.sleep(1.1)   # another launch name (to the second)
    setup(tmp, plan_id="p2")
    pr = start(state)
    wait_for(lambda: run_of(state).get("status") == "running" and run_of(state).get("plan_id") == "p2", what="the new start")
    wait_for(lambda: os.path.exists(os.path.join(old, "frame_logs.logz")), what="the run left by the shutdown packed by the new start")
    log = open(os.path.join(out, "acquisition", "night_runner.log")).read()
    assert "20200101_000000_run_1: a packing is at work" in log and not os.path.exists(os.path.join(held, "frame_logs.logz")), log[-600:]
    nightrun.write_json(nightrun.files(state)["stop"], {"plan_id": "p2", "t": time.time()})
    pr.send_signal(signal.SIGTERM)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"


def test_end_passed_while_down(tmp):
    state, out, p = setup(tmp, until=until_in(-60), restart_after_reboot=True)
    nightrun.write_json(nightrun.files(state)["run"], {"plan_id": "p1", "status": "running", "boot_id": "x", "launch": "a"})
    assert start(state).wait(10) == 0
    r = run_of(state)
    assert r["status"] == "finished" and "end came" in r["outcome"] and r["ended_by"] == "time", r


def move_end(state, t):
    nightrun.write_json(nightrun.files(state)["end"], {"plan_id": "p1", "t": t})


def test_end_moved(tmp):
    """The end moved from Monitor while the night runs: later (the night goes on past its planned end), then earlier."""
    t0 = time.time()
    state, out, _ = setup(tmp, until=until_in(12))   # "running" after DRIVER_UP_S, 8 s
    pr = start(state)
    wait_for(lambda: run_of(state).get("status") == "running", what="running")
    move_end(state, t0 + 60)
    time.sleep(max(0, t0 + 15 - time.time()))
    assert pr.poll() is None and run_of(state)["status"] == "running", run_of(state)   # past the planned end
    move_end(state, time.time() + 2)
    assert pr.wait(30) == 0
    r = run_of(state)
    assert r["status"] == "finished" and r["outcome"] == "its end time" and time.time() - t0 < 50, r
    assert open(os.path.join(out, "acquisition", "night_runner.log")).read().count("end of the night set from Campaign") == 2


def test_stop_during_the_end(tmp):
    """While the driver stops at the end of the night, a SIGTERM (a shutdown) does not kill it; Force the stop does."""
    state, out, _ = setup(tmp, until=until_in(3), fmdt={"enabled": False})
    pr = start(state, {"FAKE_DRIVER": "ignore-term"})
    wait_for(lambda: run_of(state).get("status") == "stopping", what="stopping")
    pr.send_signal(signal.SIGTERM)
    time.sleep(2)
    log = os.path.join(out, "acquisition", "night_runner.log")
    assert pr.poll() is None and "killed" not in open(log).read()
    nightrun.write_json(nightrun.files(state)["stop"], {"plan_id": "p1", "t": time.time(), "force": True})
    pr.send_signal(signal.SIGTERM)
    assert pr.wait(30) == 0 and "stopped by force" in open(log).read()
    assert run_of(state)["status"] == "finished" and run_of(state)["ended_by"] == "stop", run_of(state)   # (forced: a stop)


def test_end_moved_while_down(tmp):
    """The end moved later holds for a night resumed after its planned end; an end about another plan does not."""
    for plan_id, status in (("p1", "running"), ("other", "finished")):
        d = os.path.join(tmp, plan_id)
        state, out, _ = setup(d, until=until_in(-60), restart_after_reboot=True, fmdt={"enabled": False})
        os.makedirs(out)   # the disk of the night is there
        nightrun.write_json(nightrun.files(state)["run"], {"plan_id": "p1", "status": "running", "boot_id": "x", "launch": "a"})
        nightrun.write_json(nightrun.files(state)["end"], {"plan_id": plan_id, "t": time.time() + 600})
        pr = start(state)
        r = wait_for(lambda: run_of(state).get("status") == status and (status != "running" or run_of(state)["launch"] != "a")
                     and run_of(state), timeout=30, what=status)
        if status == "running":
            ask_stop(state, pr)
        else:
            assert "end came" in r["outcome"], r
        assert pr.wait(30) == 0


def test_end_from_monitor(tmp):
    """POST /api/night/end: later, earlier, back to the planned end, and what is refused."""
    from meteorlink.campaign import launch, nightctl
    f = {k: os.path.join(tmp, os.path.basename(v)) for k, v in nightrun.files(tmp).items() if k != "dir"}
    f["dir"] = tmp
    now = time.time()
    plan = {"plan_id": "p1", "created": now, "until": until_in(3600), "out": tmp}
    run = {"plan_id": "p1", "status": "running", "runner_ends": True, "pids": {"runner": os.getpid()}}
    nightrun.write_json(f["plan"], plan)
    def night():   # what current_night reads of the end
        end, moved = nightrun.night_end(plan, f["end"])
        return {"running": True, "end": end, "end_planned": nightrun.plan_end(plan), "stopping": run["status"] == "stopping"}, {}, {"plan": plan, "run": run}
    keep = launch.current_night, launch.runner_of, nightctl.files, nightctl.plan
    launch.current_night, launch.runner_of = lambda rid: night(), lambda p: ("east", None)
    nightctl.files, nightctl.plan = lambda rid: f, lambda rid: plan
    try:
        assert launch.set_night_end({"until": until_in(7200)})[0] == 200 and night()[0]["end"] > now + 7000
        assert launch.set_night_end({"until": until_in(600)})[0] == 200 and night()[0]["end"] < now + 700
        assert launch.set_night_end({"until": until_in(5)})[0] == 400 and launch.set_night_end({"until": until_in(1e6)})[0] == 400
        assert launch.set_night_end({"until": "tomorrow"})[0] == 400
        assert launch.set_night_end({"reset": True})[0] == 200 and night()[0]["end"] == nightrun.plan_end(plan)
        plan["until"] = until_in(-10)   # moved later, its planned end over: no way back to it
        assert launch.set_night_end({"until": until_in(900)})[0] == 200 and launch.set_night_end({"reset": True})[0] == 400
        assert night()[0]["end"] > now + 800
        run["status"] = "stopping"
        assert launch.set_night_end({"until": until_in(900)})[0] == 409
        nightrun.write_json(f["run"], run)   # Stop night while it stops at its end: no signal (it would kill the driver)
        got = []
        old = signal.signal(signal.SIGTERM, lambda *a: got.append(1))
        state_of = nightctl.state
        nightctl.state = lambda rid: run
        try:
            assert nightctl.stop("east") == os.getpid() and not got
        finally:
            nightctl.state = state_of
            signal.signal(signal.SIGTERM, old)
        run.update(status="running", runner_ends=None)
        assert launch.set_night_end({"until": until_in(900)})[0] == 409
    finally:
        launch.current_night, launch.runner_of, nightctl.files, nightctl.plan = keep


def test_without_clips(tmp):
    """FMDT is never told to write a clip, even by a preset made before that asks for them, and the meteors are
    still counted."""
    pre = dict(setup(tmp)[2]["fmdt"]["preset"], clips=True, ext_margin=15)
    state, out, _ = setup(tmp, until=until_in(3), fmdt={"preset": pre})
    assert start(state).wait(30) == 0
    r = run_of(state)
    assert r["status"] == "finished", r
    run1 = os.path.join(out, "fmdt", "live", r["launch"] + "_run_1")
    cmd = open(os.path.join(run1, "command.txt")).read()
    assert "--vid-ext" not in cmd and "--trk-roi-path" in cmd, cmd
    assert "clips=off" in open(os.path.join(run1, "fmdt_params.txt")).read()
    assert os.listdir(os.path.join(out, "fmdt", "meteor_clips")) == []
    from meteorlink.recording import layout
    assert not layout.run_writes_clips(run1) and list(layout.meteors_without_clips(out)) == [r["launch"] + "_run_1"]
    assert layout.run_meteor_count(run1) is not None, open(os.path.join(run1, "stderr.log")).read()[-200:]


def test_without_fmdt(tmp):
    state, out, _ = setup(tmp, until=until_in(3), fmdt={"enabled": False, "why_off": "the driver does not feed FMDT (fmdt = false)"})
    assert start(state).wait(30) == 0
    r = run_of(state)
    assert r["status"] == "finished" and r["fmdt"]["state"] == "off", r
    assert "--fmdt-fifo" not in open(os.path.join(out, "args.txt")).read()
    assert "fmdt = false" in open(os.path.join(out, "acquisition", "night_runner.log")).read()


def test_folder_read_only(tmp):
    """The folder of the night is in a folder of the nights that is read only (Machine > Disks and folders, "write"
    not ticked): the night is refused, a resume too, and nothing is made there. Ticked: the same night records."""
    conf, nights = os.path.join(tmp, "conf", "campaign.toml"), os.path.join(tmp, "nights")
    os.makedirs(os.path.dirname(conf))
    os.makedirs(nights)

    def mark(write):
        with open(conf, "w") as f:
            f.write("[[folders]]\npath = %s\nwrite = %s\n" % (json.dumps(nights), "true" if write else "false"))

    mark(False)
    off = {"enabled": False, "why_off": "no detection in this test"}
    state, out, _ = setup(tmp, until=until_in(3), fmdt=off, folders_cfg={"config": conf, "base": None})
    assert start(state).wait(30) == 0
    r = run_of(state)
    assert r["status"] == "refused" and "is read only" in r["error"] and out in r["error"], r
    assert os.listdir(nights) == [], os.listdir(nights)
    mark(True)   # the same plan, started again by Campaign (a new plan): it records
    state, out, _ = setup(tmp, plan_id="p2", until=until_in(3), fmdt=off, folders_cfg={"config": conf, "base": None})
    assert start(state).wait(30) == 0
    r = run_of(state)
    assert r["status"] == "finished" and os.path.isdir(os.path.join(out, "recording")), r
    # the runner of a night crashed, and its folder is read only when it starts again (Campaign refuses the mark while
    # the driver lives; here the file is written by hand): the night is not resumed, the driver the crash left
    # running is stopped, and nothing more is written there
    state, out, _ = setup(tmp, plan_id="p3", until=until_in(600), fmdt=off, folders_cfg={"config": conf, "base": None})
    pr = start(state)
    first = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), what="running")
    pr.kill()
    pr.wait()
    assert nightrun.alive(first["pids"]["driver"])
    mark(False)
    log = os.path.join(out, "acquisition", "night_runner.log")
    size = os.path.getsize(log)
    assert start(state).wait(40) == 0
    r = run_of(state)
    assert r["status"] == "failed" and "is read only" in r["error"], r
    assert not nightrun.alive(first["pids"]["driver"]), "the driver of the launch before still writes in the folder that is read only"
    assert os.path.getsize(log) == size, "the runner wrote in the log of the night"
    tree = lambda: sorted((d, sorted(f), [os.stat(os.path.join(d, x)).st_mtime_ns for x in sorted(f)]) for d, _, f in os.walk(nights))
    t1 = tree()
    time.sleep(1.5)
    assert tree() == t1, "something still writes in the folder that is read only"


def test_stop_while_runner_down(tmp):
    """The runner crashed and its driver went on recording; Stop night is asked meanwhile. When the runner comes back
    the night is over, and the driver the crash left running is stopped: without systemd nothing else stops it, and it
    would go on writing in a night that is said to be over."""
    off = {"enabled": False, "why_off": "no detection in this test"}
    state, out, _ = setup(tmp, until=until_in(600), fmdt=off)
    pr = start(state)
    first = wait_for(lambda: run_of(state).get("status") == "running" and run_of(state), what="running")
    pr.kill()
    pr.wait()
    assert nightrun.alive(first["pids"]["driver"])
    nightrun.write_json(nightrun.files(state)["stop"], {"plan_id": "p1", "t": time.time()})
    assert start(state).wait(40) == 0
    r = run_of(state)
    assert r["status"] == "finished" and r["outcome"] == "stopped from Campaign while its runner was down", r
    assert not nightrun.alive(first["pids"]["driver"]), "the driver went on recording after Stop night"


def test_fmdt_args():
    args, vals = nightrun.fmdt_args({"params": {"hyst_lo": "1", "hyst_hi": "2", "knn_d": "3", "trk_ddev": "4"},
                                     "more": {"mrp_s_min": "6"}, "options": "--trk-all"},
                                    {"values": {"hyst_lo": "5"}, "opts": "--mrp-s-min 9"})
    assert args == ["--ccl-hyst-lo", "5", "--ccl-hyst-hi", "2", "--knn-d", "3", "--trk-ddev", "4", "--mrp-s-min", "9",
                    "--mrp-s-min", "6", "--trk-all"], args


def test_two_cameras(tmp):
    """Two cameras at once: a runner each (STATE_DIR/nights/<id>), its folder <night>/<camera> of a night of layout 3,
    its FIFO; what Campaign reads of them (nightctl, night.current_nights)."""
    from meteorlink.campaign import nightctl, night as nightmod
    from meteorlink.recording import layout
    state = os.path.join(tmp, "state")
    root = os.path.join(tmp, "nights", "2026-12-20")
    procs = {}
    for rid, name in (("east", "East"), ("west", "West")):
        _, _, p = setup(os.path.join(tmp, rid), until=until_in(5), out=os.path.join(root, name), layout=3,
                        camera_name=name, camera_key="fake:" + rid, campaign="Geminids 2026")
        nightrun.write_json(nightrun.files(state, rid)["plan"], dict(p, plan_id="p-" + rid, runner=rid))
        procs[rid] = start(state, runner=rid)
    for rid, pr in procs.items():
        assert pr.wait(40) == 0, rid
    runs = {rid: nightrun.read_json(nightrun.files(state, rid)["run"], {}) for rid in procs}
    assert all(r["status"] == "finished" for r in runs.values()), runs
    assert json.load(open(os.path.join(root, "night.json")))["layout"] == 3
    assert json.load(open(os.path.join(root, "night.json")))["campaign"] == "Geminids 2026"   # the one of the plan
    assert layout.cameras_of(root) == [os.path.join(root, "East"), os.path.join(root, "West")]
    assert layout.label(os.path.join(root, "West")) == "2026-12-20/West"
    fifos = {r.get("fifo") for r in runs.values()}
    assert len(fifos) == 2 and all("_east_" in f or "_west_" in f for f in fifos), fifos
    saved = nightctl.STATE_DIR
    nightctl.STATE_DIR = state
    try:
        assert nightctl.runner_ids() == ["east", "west"], nightctl.runner_ids()
        assert nightctl.rid_for("fake:east", "East") == "east"
        assert nightctl.rid_for("fake:north", "North cam") == "north-cam"
        assert nightctl.rid_for("fake:other", "East") == "east-2"   # another camera that took the name East
        shown = nightmod.current_nights()
        assert sorted(n["runner"] for n, _, _ in shown) == ["east", "west"], shown
        assert all(n["camera_key"] == "fake:" + n["runner"] and not n["running"] for n, _, _ in shown)
        assert nightctl.running_ids() == [] and not nightctl.running()
        assert nightmod.recording_outs() == []   # (what the Viewer asks at each request: no night is being recorded)
        rid, err = nightmod.runner_of({"runner": "nope"})
        assert err and "no night of the runner" in err
        assert "unit_of" and nightctl.unit_of("east") == "meteorlink-night@east.service"
        assert "--runner %i" in nightctl.unit_text()
        from meteorlink.campaign import launch   # a folder of a night keeps its camera (config/camera.json)
        east = os.path.join(root, "East")
        assert json.load(open(os.path.join(east, "config", "camera.json")))["camera_key"] == "fake:cam0"
        assert launch.other_camera(east, "fake:cam0", "fake", "cam0") is None
        assert "East" in launch.other_camera(east, "fake:cam1", "fake", "cam1")
        try:
            nightctl.files("../../etc")
            raise AssertionError("a runner id made of a path")
        except ValueError:
            pass
        # Start with a tab per camera: each its own choices; refused before anything starts when they cannot be
        seen = []
        real = launch._start_night
        launch._start_night = lambda q: (seen.append(q) or (200, {"ok": True, "out": "/x/" + q["camera"]}))
        try:
            code, r = launch.start_several({"night": "2026-12-20", "compress": "none", "segment_s": "120", "folder": "/disk1", "cameras": [
                {"camera": "fake:a", "settings": {"fps": 10}, "compress": "zstd", "segment_s": "60", "fmdt_off": True,
                 "night": "1999-01-01", "folder": "/disk2"},
                {"camera": "fake:b", "settings": {}, "fmdt_preset": "fmdt_x", "fmdt_off": False}]})
            assert code == 200 and r["started"] == 2, r
            a, b = seen
            assert a["camera"] == "fake:a" and a["compress"] == "zstd" and a["segment_s"] == "60" and a["fmdt_off"]
            assert a["settings"] == {"fps": 10} and a["night"] == "2026-12-20", a   # the night is common to all
            assert a["folder"] == "/disk2" and b["folder"] == "/disk1", (a, b)      # its folder of the nights, else the common one
            assert b["compress"] == "none" and b["segment_s"] == "120" and b["fmdt_preset"] == "fmdt_x" and not b["fmdt_off"]
            assert "cameras" not in a
            code, r = launch.start_several({"cameras": [{"camera": "fake:a"}, {"camera": "fake:a"}]})
            assert code == 400 and "twice" in r["error"], r
            code, r = launch.start_several({"out": "/somewhere", "cameras": [{"camera": "fake:a"}, {"camera": "fake:b"}]})
            assert code == 400 and "output folder" in r["error"], r
            assert len(seen) == 2
        finally:
            launch._start_night = real
    finally:
        nightctl.STATE_DIR = saved
    return "2 runners"


FAKE_CHRONYC = r'''#!/bin/sh
if [ "$3" = "sources" ]; then   # chronyc -n -c sources: the sources of the file FAKE_CHRONY_SOURCES, none without it
  [ -f "$FAKE_CHRONY_SOURCES" ] && cat "$FAKE_CHRONY_SOURCES"
  exit 0
elif [ "$1" = "-c" ]; then
  [ -f "$FAKE_CHRONY_DOWN" ] && { echo "506 Cannot talk to daemon" >&2; exit 1; }
  [ -f "$FAKE_CHRONY_UNSYNC" ] && { echo "00000000,,0,0.000000000,0.000000000,0.000000000,0.000000000,-3.420,0.000,0.000,1.000000000,1.000000000,0.0,Not synchronised"; exit 0; }
  echo "B97DBE7B,185.125.190.123,3,1797850813.032844034,-0.000000002,-0.001296958,0.000597925,-3.420,-0.483,0.506,0.009672063,0.002112533,1037.8,Normal"
elif [ -f "$FAKE_CHRONY_UNSYNC" ]; then
  printf 'Reference ID    : 00000000 ()\nStratum         : 0\nLeap status     : Not synchronised\n'
else
  printf 'Reference ID    : B97DBE7B (ntp)\nStratum         : 3\nLeap status     : Normal\n'
fi
'''
FAKE_GPSPIPE = "#!/bin/sh\necho '{\"class\":\"VERSION\"}'\nexec sleep 600\n"
FAKE_GPSPIPE_DOWN = "#!/bin/sh\necho 'gpspipe: could not connect to gpsd' >&2\nexit 1\n"


def fake_bin(tmp, **progs):
    d = os.path.join(tmp, "bin")
    os.makedirs(d, exist_ok=True)
    for name, text in progs.items():
        with open(os.path.join(d, name), "w") as f:
            f.write(text)
        os.chmod(os.path.join(d, name), 0o755)
    return d + os.pathsep + os.environ["PATH"]


def clock_rows(out, launch):
    with open(os.path.join(out, "time", "chrony_%s.csv" % launch)) as f:
        return [line.rstrip("\n").split(",") for line in f]


def test_time_log(tmp):
    """The time log: the clock every period in time/chrony_<launch>.csv (a line even when chrony does not answer),
    the GPS log next to it; the clock at the start and at the end in every case."""
    state, out, _ = setup(tmp, until=until_in(6), time_log=True, clock_log_s=1, force=True, fmdt={"enabled": False})
    down = os.path.join(tmp, "chrony_down")
    pr = start(state, env={"PATH": fake_bin(tmp, chronyc=FAKE_CHRONYC, gpspipe=FAKE_GPSPIPE), "FAKE_CHRONY_DOWN": down})
    launch = wait_for(lambda: run_of(state).get("launch"), what="the launch")
    wait_for(lambda: os.path.exists(os.path.join(out, "time", "chrony_%s.csv" % launch)) and len(clock_rows(out, launch)) >= 3, what="two lines of the clock")
    open(down, "w").close()
    n = len(clock_rows(out, launch))
    wait_for(lambda: len(clock_rows(out, launch)) >= n + 2, what="lines while chrony does not answer")
    os.remove(down)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    rows = clock_rows(out, launch)
    assert rows[0] == nightrun.CLOCK_COLS.split(",") and len(rows[0]) == 19, rows[0]
    assert all(len(r) == 19 for r in rows), [r for r in rows if len(r) != 19]
    assert all(r[16:] == ["", "", ""] for r in rows[1:]), "no source is only watched here: %s" % rows[1]
    full, holes = [r for r in rows[1:] if r[2]], [r for r in rows[1:] if not r[2]]
    assert len(full) >= 3 and holes, (len(full), len(holes))
    assert full[0][2:5] == ["B97DBE7B", "185.125.190.123", "3"] and full[0][6] == "-0.000000002" and full[0][15] == "Normal", full[0]
    assert all(r[0].endswith("Z") and len(r[0]) == 24 for r in rows[1:]), rows[1]
    assert rows[-1][2], "the last line is the clock at the end: %s" % rows[-1]
    ts = [r[0] for r in rows[1:]]
    assert ts == sorted(ts) and 4 <= len(ts) <= 12, ts
    time_dir = sorted(os.listdir(os.path.join(out, "time")))
    assert "chrony_start_%s.txt" % launch in time_dir and "chrony_end_%s.txt" % launch in time_dir, time_dir
    assert "VERSION" in open(os.path.join(out, "time", "gps_%s.json" % launch)).read()
    log = open(os.path.join(out, "acquisition", "night_runner.log")).read()
    assert "time log: the clock every 1 s" in log and "GPS log: gpspipe" in log, log


FAKE_CHRONYC_SILENT = "#!/bin/sh\necho '506 Cannot talk to daemon' >&2\nexit 1\n"
# a chrony that goes by its own clock ('local' in chrony.conf): it says the clock is synchronized, and follows nothing
FAKE_CHRONYC_LOCAL = r'''#!/bin/sh
if [ "$3" = "sources" ]; then exit 0
elif [ "$1" = "-c" ]; then echo "7F7F0101,,10,1797850813.032844034,0.000000000,0.000000000,0.000000000,-3.420,0.000,0.000,0.000000000,0.000000000,0.0,Normal"
else printf 'Reference ID    : 7F7F0101 ()\nStratum         : 10\nLeap status     : Normal\n'
fi
'''


def manual_mode(tmp, note="good", **plan):
    """A machine whose time source is manual (the files of chrony: every source only watched), and its note of the
    clock set by hand: good (set an hour ago, seen a minute ago), lost (the last time seen is ahead of the clock:
    it went back in time), restarted (last seen by another run of the machine, a minute ago: no machine keeps its
    clock so), damaged, or none (never set). The plan of a night on it."""
    etc, path = os.path.join(tmp, "chrony"), os.path.join(tmp, "manual_time.json")
    os.makedirs(os.path.join(etc, "sources.d"), exist_ok=True)
    with open(os.path.join(etc, timesource.UBUNTU), "w") as f:
        f.write("pool ntp.example.org iburst noselect\n")
    assert timesource.config(etc)["mode"] == "manual"
    if note == "damaged":
        with open(path, "w") as f:
            f.write('{"set": {"at": 17')
    elif note:
        now, boot = time.time(), timesource.boot_id()
        e = {"at": now - 3600, "by": "device", "moved_s": 12.5, "uncertainty_s": 0.002, "boot": boot}
        timesource.write_note({"set": e, "history": [e], "off_s": 0.0, "restarts": 0, "rtc_ok": True, "lost": None,
                               "seen": {"at": now + (3600 if note == "lost" else -60), "boot": "another run of the machine" if note == "restarted" else boot}}, path)
    assert timesource.trust(False, etc, path)["good"] is (note == "good")
    return setup(tmp, **dict(dict(fmdt={"enabled": False}, simulated=False, chrony_etc=etc, clock_note=path), **plan))


def test_manual_clock(tmp):
    """Manual time source: chrony follows nothing and says the clock is not synchronized; the clock is the one set by
    hand. A night starts by it while it can be trusted, and says so in its files; it is refused when the clock was
    never set or was lost, unless it is started with the clock not checked. Nothing is waited for on a resume: the
    night goes on at once by a clock that can be trusted, and ends in error, before any wait, when the clock was
    lost (a power cut, no battery for the clock of the machine): it is then free to be set."""
    flag, src = os.path.join(tmp, "unsync"), os.path.join(tmp, "sources.csv")
    open(flag, "w").close()
    with open(src, "w") as f:   # two sources only watched (the one that answers best is kept), one that does not answer
        f.write("^,?,192.0.2.9,2,6,377,12,0.300000000,0.300000000,0.050000000\n^,?,192.0.2.7,2,6,377,12,0.250000000,0.250000000,0.004000000\n"
                "#,?,GPS,0,4,0,-,0.000000000,0.000000000,0.000000000\n")
    env = {"PATH": fake_bin(tmp, chronyc=FAKE_CHRONYC), "FAKE_CHRONY_UNSYNC": flag, "FAKE_CHRONY_SOURCES": src}
    log = lambda out: open(os.path.join(out, "acquisition", "night_runner.log")).read()   # noqa: E731
    recording = lambda state: run_of(state).get("status") == "running" and run_of(state).get("launch") != "20261220_200000" and run_of(state)   # noqa: E731
    # a clock set by hand that can be trusted: the night starts, not forced, and its files say by what clock
    state, out, _ = manual_mode(os.path.join(tmp, "good"), time_log=True, clock_log_s=1)
    pr = start(state, env)
    r = wait_for(lambda: recording(state), what="recording by a clock set by hand")
    assert r["clock_by"] == "manual" and r["clock_synced"] is True and r["clock_set"]["by"] == "device" and r["clock_set"]["uncertainty_s"] == 0.002, r
    assert nightrun.when(r["clock_set"]["at"]) is not None and abs(nightrun.when(r["clock_set"]["at"]) - (time.time() - 3600)) < 120, r
    wait_for(lambda: os.path.exists(os.path.join(out, "time", "chrony_%s.csv" % r["launch"])) and len(clock_rows(out, r["launch"])) >= 3, what="the time log")
    ask_stop(state, pr)
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    rows = clock_rows(out, r["launch"])
    assert rows[0][16:] == ["watched_source", "watched_offset_s", "watched_error_s"] and all(len(x) == 19 for x in rows), rows[:2]
    assert all(x[1] == "manual" and x[15] == "Not synchronised" and x[16:] == ["192.0.2.7", "0.250000000", "0.004000000"] for x in rows[1:]), rows[1]
    assert run_of(state)["clock_by"] == "manual", "a time log that says Not synchronised leaves the clock by hand: %s" % run_of(state)
    assert "manual time source: the clock was set by hand" in log(out) and "from the clock of a device" in log(out), log(out)
    txt = open(os.path.join(out, "time", "chrony_start_%s.txt" % r["launch"])).read()
    assert "Not synchronised" in txt and "MeteorLink: manual time source" in txt and "The clock was set by hand" in txt, txt
    # never set, lost, a note that cannot be read, or one of before a restart the clock did not come through: refused,
    # with what to do; nothing is recorded
    for sub, note, word in (("never", None, "never set"), ("lost", "lost", "went back in time"), ("damaged", "damaged", "never set"),
                            ("restarted", "restarted", "")):
        state, out, _ = manual_mode(os.path.join(tmp, sub), note)
        assert start(state, env).wait(30) == 0
        r = run_of(state)
        assert r["status"] == "refused" and word in r["error"] and "et the time (Machine tab, Time), or start with the clock not checked" in r["error"], r
        assert not os.path.exists(os.path.join(out, "args.txt")) and r.get("clock_by") is None and "clock_synced" not in r, r
        assert "The clock cannot be trusted" in open(os.path.join(out, "time", "chrony_start_%s.txt" % r["launch"])).read()
    # ... unless it is started with the clock not checked: recorded, and said
    state, out, _ = manual_mode(os.path.join(tmp, "forced"), "lost", force=True)
    pr = start(state, env)
    r = wait_for(lambda: recording(state), what="recording, forced")
    assert r["clock_synced"] is False and r["clock_by"] is None and "clock_set" not in r, r
    assert "the clock is set by hand and cannot be trusted" in log(out) and "(forced)" in log(out), log(out)
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    # chrony says synchronized although Manual is chosen (a source MeteorLink does not manage): the clock is good, by chrony
    state, out, _ = manual_mode(os.path.join(tmp, "chrony"), None)
    pr = start(state, dict(env, FAKE_CHRONY_UNSYNC=os.path.join(tmp, "no_such_flag")))
    r = wait_for(lambda: recording(state), what="recording, synchronized by chrony")
    assert r["clock_by"] == "chrony" and r["clock_synced"] is True and "clock_set" not in r, r
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    # ... and it has selected a source without saying the clock synchronized yet: it will set the clock, which is not
    # the one set by hand any more. Refused as a clock that is not synchronized, whatever the note says
    sel = os.path.join(tmp, "selected.csv")
    with open(sel, "w") as f:
        f.write("^,*,192.0.2.7,2,6,377,12,0.250000000,0.250000000,0.004000000\n")
    state, out, _ = manual_mode(os.path.join(tmp, "selected"))
    assert start(state, dict(env, FAKE_CHRONY_SOURCES=sel)).wait(30) == 0
    r = run_of(state)
    assert r["status"] == "refused" and "the clock is not synchronized" in r["error"] and r.get("clock_by") is None, r
    # a night by a clock set by hand, and chrony synchronizes it during the night (it should not: said by what the files
    # of the night tell): noted, the clock is by chrony from then on
    late = os.path.join(tmp, "unsync_for_a_while")
    open(late, "w").close()
    state, out, _ = manual_mode(os.path.join(tmp, "synced_later"), time_log=True, clock_log_s=1)
    pr = start(state, dict(env, FAKE_CHRONY_UNSYNC=late))
    r = wait_for(lambda: recording(state), what="recording by hand, before chrony synchronizes")
    assert r["clock_by"] == "manual" and "clock_set" in r, r
    os.remove(late)
    r = wait_for(lambda: run_of(state).get("clock_by") == "chrony" and run_of(state), what="the clock noted as synchronized by chrony")
    assert r["clock_synced"] is True and "clock_set" not in r, r
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    # chrony goes by its own clock ('local' in chrony.conf): it says synchronized and follows nothing. The clock is the
    # one set by hand: good by the note, through the time log too; refused when it was never set
    local = {"PATH": fake_bin(os.path.join(tmp, "local_bin"), chronyc=FAKE_CHRONYC_LOCAL)}
    state, out, _ = manual_mode(os.path.join(tmp, "local"), time_log=True, clock_log_s=1)
    pr = start(state, local)
    r = wait_for(lambda: recording(state), what="recording by hand, chrony on its own clock")
    wait_for(lambda: os.path.exists(os.path.join(out, "time", "chrony_%s.csv" % r["launch"])) and len(clock_rows(out, r["launch"])) >= 3, what="its time log")
    r = run_of(state)
    assert r["clock_by"] == "manual" and r["clock_set"]["by"] == "device" and clock_rows(out, r["launch"])[1][2] == "7F7F0101", r
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    state, out, _ = manual_mode(os.path.join(tmp, "local_never"), None)
    assert start(state, local).wait(30) == 0
    assert run_of(state)["status"] == "refused" and "never set" in run_of(state)["error"], run_of(state)
    # chrony does not answer, or is not there any more: nothing undoes a clock set by hand, the note is all there is
    silent = {"PATH": fake_bin(os.path.join(tmp, "silent_bin"), chronyc=FAKE_CHRONYC_SILENT)}
    for sub, e, there in (("silent", silent, True), ("no_chronyc", None, False)):
        if not there and shutil.which("chronyc"):   # (this machine has a chrony: it cannot be hidden from the runner here)
            continue
        state, out, _ = manual_mode(os.path.join(tmp, sub))
        pr = start(state, e)
        r = wait_for(lambda: recording(state), what="recording by hand, chrony %s" % sub)
        assert r["clock_by"] == "manual" and r["clock_synced"] is True, r
        txt = open(os.path.join(out, "time", "chrony_start_%s.txt" % r["launch"])).read()
        assert ("Cannot talk to daemon" if there else "chronyc: not found") in txt and "The clock was set by hand" in txt, txt
        ask_stop(state, pr)
        assert pr.wait(30) == 0
        state, out, _ = manual_mode(os.path.join(tmp, sub + "_lost"), "lost")
        assert start(state, e).wait(30) == 0
        assert run_of(state)["status"] == "refused" and "went back in time" in run_of(state)["error"], run_of(state)
    # a resume after a restart of the machine, the clock still good: at once (chrony is not waited for: 10 minutes here)
    state, out, _ = manual_mode(os.path.join(tmp, "resume"), restart_after_reboot=True)
    rebooted(state)
    os.makedirs(out)
    t0 = time.time()
    pr = start(state, env)
    r = wait_for(lambda: recording(state), what="resumed by a clock set by hand")
    assert time.time() - t0 < 60 and r["clock_by"] == "manual" and r["resumes"] == 1 and not any(k in r for k in ("clock_floor", "clock_behind", "waiting")), r
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    # ... the clock lost meanwhile: the night ends in error before any wait (its disk is not even there), and no
    # night runner is left alive: the clock can be set
    state, out, _ = manual_mode(os.path.join(tmp, "cut"), "lost", restart_after_reboot=True)
    rebooted(state)
    assert start(state, env).wait(30) == 0
    r = run_of(state)
    assert r["status"] == "failed" and r["error"].startswith("the night could not resume: the clock went back in time") and r["error_id"].startswith("resume-p1-"), r
    assert "then start the night again" in r["error"] and not r.get("waiting") and not os.path.exists(out), r
    # ... lost while the night waited for its disk (the early look found it good): it ends when it comes to the clock
    state, out, pl = manual_mode(os.path.join(tmp, "cut_late"), restart_after_reboot=True)
    rebooted(state)
    pr = start(state, env)
    wait_for(lambda: "the disk of the night" in (run_of(state).get("waiting") or ""), what="waiting for the disk")
    manual_mode(os.path.join(tmp, "cut_late"), "lost", restart_after_reboot=True)   # (the same plan, the note lost)
    os.makedirs(out)
    assert pr.wait(60) == 0
    r = run_of(state)
    assert r["status"] == "failed" and "the night could not resume: the clock went back in time" in r["error"] and r["error_id"].startswith("resume-p1-") \
        and not r.get("waiting") and not os.path.exists(os.path.join(out, "args.txt")), r
    assert "The clock cannot be trusted" in open(os.path.join(out, "time", "chrony_start_%s.txt" % r["launch"])).read()
    # ... a clock the note still trusts, yet before the last time this night wrote: it went back in time all the same
    # (a time restored at the start of the machine). The night ends, and the clock is said lost for everybody: the
    # scheduler, Start and Monitor read it so, and no other night is recorded by it. noted: the night noted the
    # setting it took its clock from, the same one (set a day back, before the night: the clock of before that
    # setting says nothing of this night); legacy: a night of a runner of before, that noted none; not resumed: the
    # restart after a reboot was not asked, the night ends for that and says the clock lost all the same; read only:
    # it cannot be said, and the night says that too
    for case in ("noted", "legacy", "not resumed", "stopped", "stopped then set", "read only"):
        state, out, pl = manual_mode(os.path.join(tmp, "behind_" + case.replace(" ", "_")), restart_after_reboot=case != "not resumed")
        rebooted(state)
        n = timesource.read_note(pl["clock_note"])
        if case != "legacy":
            e = dict(n["set"], moved_s=-86400.0)
            timesource.write_note(dict(n, set=e, history=[e]), pl["clock_note"])
        nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time() + 3600), clock_synced=True, clock_by="manual",
                                                               **({} if case == "legacy" else {"clock_note_at": n["set"]["at"]})))
        if case.startswith("stopped"):   # Stop night was asked while the runner was down: the night is over, not resumed
            nightrun.write_json(nightrun.files(state)["stop"], {"plan_id": "p1", "t": time.time()})
        if case == "stopped then set":   # ... and the clock was set since: it is behind because it was set so
            e = {"at": time.time() - 60, "by": "device", "moved_s": -3.0, "uncertainty_s": 0.01, "boot": timesource.boot_id()}
            timesource.write_note(timesource.new_setting(timesource.read_note(pl["clock_note"]), e, True), pl["clock_note"])
        assert timesource.trust(False, pl["chrony_etc"], pl["clock_note"])["good"] is True
        if case == "read only":
            os.chmod(os.path.dirname(pl["clock_note"]), 0o500)
        try:
            assert start(state, env).wait(30) == 0
        finally:
            os.chmod(os.path.dirname(pl["clock_note"]), 0o700)
        r, t = run_of(state), timesource.trust(False, pl["chrony_etc"], pl["clock_note"])
        told = [x["msg"] for x in r.get("events") or [] if x["msg"].startswith("clock: ")]
        assert r["clock_behind"] is True and not os.path.exists(out), (case, r)
        assert sorted(os.listdir(os.path.dirname(pl["clock_note"]))) == sorted(
            ["chrony", "drivers", "manual_time.json", "state"]
            + ([] if case == "stopped then set" or (case == "read only" and os.geteuid() != 0) else ["manual_time.json" + timesource.LOST])), case
        if case.startswith("stopped"):
            assert r["status"] == "finished" and r["outcome"] == "stopped from Campaign while its runner was down", (case, r)
        else:
            assert r["status"] == "failed", (case, r)
        if case == "stopped then set":
            assert t["good"] is True and not told, (r, t)
            continue
        if case in ("not resumed", "stopped"):   # the night is over for another reason, and tells of the clock too
            assert len(told) == 1 and told[0].startswith("clock: the clock, set by hand, says a time before the last one this night wrote"), (case, r)
            assert case == "stopped" or "was not chosen" in r["error"], r
        else:
            assert "says a time before the last one this night wrote" in r["error"], (case, r)
        if case == "read only" and os.geteuid() != 0:
            assert "could not be noted for the nights to come" in r["error"] and t["good"] is True, (r, t)
            continue
        assert "could not be noted" not in (r.get("error") or "") + "".join(told), r
        assert t["good"] is False and "a night that resumed found it before the last time that night wrote" in t["why"], (case, t)
        if case == "noted":
            state2 = os.path.join(os.path.dirname(state), "state2")   # a new night, by the same clock: refused
            shutil.copytree(state, state2)
            os.remove(nightrun.files(state2)["run"])
            assert start(state2, env).wait(30) == 0
            r = run_of(state2)
            assert r["status"] == "refused" and "the clock went back in time: a night that resumed found it before" in r["error"] \
                and r["error"].endswith("Set the time (Machine tab, Time), or start with the clock not checked"), r
    # ... but a clock that was set after the night last wrote is behind because it was set so (the clock of before
    # was ahead): it is the right one, the night goes on by it. The clock is never set while a runner lives: a setting
    # that is not the one the night noted was made since (also a small one, after a first one that stepped back); a
    # night that noted none goes by when the setting was made, told by the clock of before it
    for case, moved in (("noted", -2.0), ("legacy", -7200.0)):
        state, out, pl = manual_mode(os.path.join(tmp, "set_back_" + case), restart_after_reboot=True)
        rebooted(state)
        before = timesource.read_note(pl["clock_note"])["set"]["at"]
        nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time() + 3600), clock_synced=True, clock_by="manual",
                                                               **({} if case == "legacy" else {"clock_note_at": before})))
        now = time.time()
        e = {"at": now - 60, "by": "typed", "moved_s": moved, "uncertainty_s": 0.5, "boot": timesource.boot_id()}
        timesource.write_note(timesource.new_setting(timesource.read_note(pl["clock_note"]), e, True), pl["clock_note"])
        os.makedirs(out)
        pr = start(state, env)
        r = wait_for(lambda: recording(state), what="going on by the clock set by hand after the night last wrote (%s)" % case)
        assert r["clock_by"] == "manual" and r["clock_set"]["by"] == "typed" and r["clock_note_at"] == e["at"] \
            and not any(k in r for k in ("clock_floor", "clock_behind")) and not os.path.exists(pl["clock_note"] + timesource.LOST), (case, r)
        ask_stop(state, pr)
        assert pr.wait(30) == 0
    # ... a night that was recorded with the clock not checked goes on so, at once; never when the clock went back
    state, out, _ = manual_mode(os.path.join(tmp, "free"), "lost", restart_after_reboot=True)
    rebooted(state)
    nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), clock_synced=False))
    os.makedirs(out)
    pr = start(state, env)
    r = wait_for(lambda: recording(state), what="going on with the clock not checked")
    assert r["clock_synced"] is False and r["clock_by"] is None and "this night was recorded so before" in log(out), (r, log(out))
    ask_stop(state, pr)
    assert pr.wait(30) == 0
    state, out, _ = manual_mode(os.path.join(tmp, "free_back"), "lost", restart_after_reboot=True, force=True)
    rebooted(state)
    nightrun.write_json(nightrun.files(state)["run"], dict(run_of(state), updated=nightrun.iso(time.time() + 86400), clock_synced=False))
    assert start(state, env).wait(30) == 0
    r = run_of(state)
    assert r["status"] == "failed" and r["clock_behind"] is True and "the night could not resume" in r["error"], r


def test_time_log_without_gps(tmp):
    """No gpsd (a machine on an Internet time source): the clock is logged all the same, and the GPS log that ends
    is said once, not every time it is tried again."""
    state, out, _ = setup(tmp, until=until_in(5), time_log=True, clock_log_s=1, force=True, fmdt={"enabled": False})
    pr = start(state, env={"PATH": fake_bin(tmp, chronyc=FAKE_CHRONYC, gpspipe=FAKE_GPSPIPE_DOWN)})
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    launch = run_of(state)["launch"]
    assert len(clock_rows(out, launch)) >= 4
    log = open(os.path.join(out, "acquisition", "night_runner.log")).read()
    assert log.count("the GPS log ended") == 1 and log.count("GPS log: gpspipe") == 1, log


def test_time_log_off(tmp):
    """Option off (and the old name of the option, gps_log, still read): no clock log, no GPS log; the clock at the
    start and at the end is kept."""
    state, out, _ = setup(tmp, until=until_in(3), force=True, fmdt={"enabled": False})
    pr = start(state, env={"PATH": fake_bin(tmp, chronyc=FAKE_CHRONYC, gpspipe=FAKE_GPSPIPE)})
    assert pr.wait(30) == 0 and run_of(state)["status"] == "finished"
    launch = run_of(state)["launch"]
    names = sorted(os.listdir(os.path.join(out, "time")))
    assert names == ["chrony_end_%s.txt" % launch, "chrony_start_%s.txt" % launch], names
    state, out, _ = setup(os.path.join(tmp, "old"), until=until_in(3), gps_log=True, clock_log_s=1, force=True, fmdt={"enabled": False})
    pr = start(state, env={"PATH": fake_bin(tmp, chronyc=FAKE_CHRONYC, gpspipe=FAKE_GPSPIPE)})
    assert pr.wait(30) == 0
    assert os.path.exists(os.path.join(out, "time", "chrony_%s.csv" % run_of(state)["launch"]))


TESTS = [test_to_its_end, test_two_cameras, test_stopped, test_disk_full, test_disk_full_count, test_stop_during_the_disk_stop, test_driver_fails, test_driver_ends_by_itself,
         test_stop_while_the_night_ends_by_itself, test_clock_not_synchronized, test_resume_with_a_clock_back_in_time,
         test_end_comes_while_waiting_for_the_clock, test_launch_named_again_once_the_clock_is_set, test_driver_refuses, test_missing_driver, test_fmdt_crash_loop,
         test_fmdt_live_and_pause, test_runner_crash_resumes, test_reboot, test_reboot_waits_for_disk_and_camera,
         test_reboot_disk_never_comes, test_stop_while_waiting, test_shutdown_interrupts, test_new_start_packs_the_runs_left,
         test_end_passed_while_down, test_end_moved, test_end_moved_while_down, test_end_from_monitor,
         test_stop_during_the_end, test_without_fmdt, test_without_clips, test_fmdt_args, test_pack_handed_to_a_unit, test_force_stop,
         test_early_usr1, test_fmdt_periodic_restart, test_fmdt_that_does_not_end, test_usr1_before_fmdt_is_connected, test_fmdt_cannot_start, test_plan_of_another_boot, test_runner_lost,
         test_time_log, test_time_log_without_gps, test_time_log_off, test_manual_clock, test_folder_read_only,
         test_stop_while_runner_down, test_launch_record, test_launch_records_of_a_resume,
         test_launch_while_another_driver_lives, test_launch_without_record,
         test_launch_whatever_is_wrong_with_the_records, test_launch_left_open]


def main():
    names = [a for a in sys.argv[1:] if not a.startswith("-")]
    failed = 0
    for t in TESTS:
        if names and t.__name__ not in names:
            continue
        t0 = time.time()
        try:
            if t.__code__.co_argcount:
                with tempfile.TemporaryDirectory() as tmp:
                    t(tmp)
            else:
                t()
            print("ok    %-28s %.1f s" % (t.__name__, time.time() - t0), flush=True)
        except Exception:
            failed += 1
            print("FAIL  %s\n%s" % (t.__name__, traceback.format_exc()), flush=True)
    print("%d tests, %d failed" % (len(TESTS) if not names else len(names), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
