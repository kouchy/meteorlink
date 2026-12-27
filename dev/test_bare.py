#!/usr/bin/env python3
"""Campaign on a machine that has Python and nothing else: no numpy, no FMDT, no chrony, no GPS, no pylon, no ffmpeg, no
systemd, no NetworkManager, no udisks. The real server is started with an empty PATH and without the installed modules
(python3 -S); every page of the API answers, nothing is said to be an error, and a camera records a night without
detection, to its end.   python3 dev/test_bare.py"""
import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
from meteorlink.machine import timesource  # noqa: E402

CHECKS = [0, 0]
# The programs are hidden (PATH), the files of /etc are not: on a machine where a GPS is set up for chrony, Campaign
# rightly expects it. The free space of the temporary folder is not what is tested either.
GPS_SET_UP = bool(timesource.config()["gps_configured"])
if timesource.config()["mode"] == "manual":   # ... and a manual time source is not a machine without anything: the clock was
    # never set for the home of this test, and the night it records would be refused
    print("NOT RUN, 0 checks: the time source of this machine is manual, and its files of chrony cannot be hidden from the server "
          "of this test. Run it on a machine that follows a source, or that has no chrony")
    sys.exit(0)   # (nothing was checked and nothing failed: the line above is the last one, the one a test run shows)

MANIFEST = '''contract = 1
name = "bare"
label = "Test camera"
description = "A camera made of nothing, for the test of a machine without anything."
binary = "meteorlink-bare"
platforms = ["linux", "darwin"]
kind = "frames"
simulated = false
pixel_formats = ["Mono8"]
fmdt = true
codecs = ["none"]
ram_mb = 16

[frame]
size = "settings"
min = [16, 16]
max = [16, 16]

[[rates]]
pixel_format = "Mono8"
width = 16
height = 16
fps = 10
gb_per_hour = 0.0092

[[settings]]
name = "pixel_format"
label = "Pixel format"
type = "enum"
choices = ["Mono8"]
default = "Mono8"
applies = "start"
help = "8 bits."
'''

DRIVER = '''#!/usr/bin/env python3
import os, sys, time
sys.path.insert(0, %r)
import mldriver
class Cam(mldriver.Camera):
    model = "Test camera"
    def __init__(self): self.k = 0
    def open(self): return {"width": 16, "height": 16, "pixel_format": "Mono8", "fps": 10.0}
    def read(self, timeout):
        time.sleep(0.1); self.k += 1
        return bytes([self.k %% 256]) * 256, None, None
class Bare(mldriver.Driver):
    def probe(self, args): return [{"id": "cam0", "model": "Test camera", "serial": "1"}]
    def camera(self, cam_id, settings, stop): return Cam()
sys.exit(mldriver.main(os.path.join(os.path.dirname(os.path.abspath(__file__)), "driver.toml"), Bare()))
'''


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:600]) if not ok and detail else ""))


def main(tmp):
    bin_, home, nights, drv = (os.path.join(tmp, x) for x in ("bin", "home", "nights", "drivers/bare"))
    for d in (bin_, home, nights, drv):
        os.makedirs(d)
    os.symlink(sys.executable, os.path.join(bin_, "python3"))   # the only program of this machine
    with open(os.path.join(drv, "driver.toml"), "w") as f:
        f.write(MANIFEST)
    with open(os.path.join(drv, "meteorlink-bare"), "w") as f:
        f.write(DRIVER % os.path.join(ROOT, "drivers", "common"))
    os.chmod(os.path.join(drv, "meteorlink-bare"), 0o755)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    env = {"PATH": bin_, "HOME": home, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": tmp}
    log = os.path.join(tmp, "campaign.log")
    srv = subprocess.Popen([sys.executable, "-S", "-B", os.path.join(ROOT, "campaign.py"), "serve", "--port", str(port), "--bind", "127.0.0.1",
                            "--base", nights, "--drivers-dir", os.path.dirname(drv), "--fmdt-bin", os.path.join(tmp, "no-fmdt")],
                           env=env, stdout=open(log, "w"), stderr=subprocess.STDOUT)

    def call(path, body=None, tries=1):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json"} if body is not None else {})
        for i in range(tries):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")
            except OSError:
                time.sleep(0.25)
        return 0, {}

    def until(cond, s=40):
        t0 = time.monotonic()
        while time.monotonic() - t0 < s:
            if cond():
                return True
            time.sleep(0.3)
        return False

    def runs():
        return [json.load(open(p)) for p in glob.glob(os.path.join(home, ".local/state/meteorlink/nights/*/run.json"))]
    try:
        code, st = call("/api/status", tries=80)
        check("the server starts with Python alone", code == 200, open(log).read()[-800:])
        said = [a for a in st.get("alerts") or [] if not a["key"].startswith("int-") and not (GPS_SET_UP and a["key"].startswith("gps-"))]
        check("nothing wrong is said of a machine that only lacks what is optional", said == [], said)
        check("the GPS is shown only where one is set up", st.get("gps", {}).get("here") is GPS_SET_UP, st.get("gps"))
        dk = st.get("disk") or {}
        check("the folder of the nights is on the disk of the home folder: one line for both, named Internal",
              [(x["name"], x["internal"], x["current"]) for x in dk.get("disks") or []] == [("Internal", True, True)]
              and dk.get("internal") is True and dk.get("name") == "Internal" and abs(dk.get("free_gb") - dk.get("int_free_gb")) < 1, dk)
        for path in ("/api/defaults", "/api/cameras", "/api/preflight", "/api/clock", "/api/machine", "/api/storage", "/api/machine/checks",
                     "/api/machine/net", "/api/machine/cpu", "/api/machine/cores", "/api/machine/timesource", "/api/machine/clock", "/api/sounds", "/api/units",
                     "/api/fmdt/presets", "/api/camera/presets", "/api/replay/sources", "/api/log", "/", "/app/main.js"):
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=60) as r:
                    code, body = r.status, r.read()
            except urllib.error.HTTPError as e:
                code, body = e.code, e.read()
            check("GET %s" % path, code == 200 and b"Traceback" not in body, (code, body[:300]))
        d = call("/api/defaults")[1]
        check("FMDT is not there: Start is told", d.get("fmdt_built") is False and d.get("systemd") is False, {k: d.get(k) for k in ("fmdt_built", "systemd")})
        cams = call("/api/cameras")[1]["cameras"]
        check("the cameras: the one of the test, no driver in error (Basler without pylon is silent)",
              [c.get("key") for c in cams] == ["bare:cam0"], cams)
        snd = call("/api/sounds")[1]
        check("no numpy: no sound, and the page says why", snd["catalog"] == [] and "numpy" in snd["why_none"], snd.get("why_none"))
        ts = call("/api/machine/timesource")[1]
        check("time source: says whether a GPS is set up", ts["gps"]["configured"] is GPS_SET_UP and ts["chrony"] is False, ts)
        check("time source: says what a clock set by hand is worth, and whether it can be set",
              set(ts["clock"]) >= {"manual", "valid", "why", "set"} and isinstance(ts["can_set"], bool), ts)
        ck = call("/api/machine/clock")[1]
        check("the clock of the machine and a token are given to the page", abs(ck["utc"] - time.time()) < 5 and isinstance(ck["token"], str) and ":" in ck["token"], ck)
        code, r = call("/api/machine/clock", {"offset_s": "1", "uncertainty_s": 0.01, "by": "device", "token": ck["token"]})   # (never a
        # setting that could be applied: this test runs on real machines)
        check("a setting of the clock that is not a number is refused", code == 400 and "offset_s" in r.get("error", ""), (code, r))
        pf = call("/api/preflight?camera=bare%3Acam0")[1]["checks"]
        levels = {c["name"]: c["level"] for c in pf if not c["name"].startswith("Folder ")}
        bad = [c for c in pf if c["level"] == "error" and c["name"] in levels and not (GPS_SET_UP and c["name"] == "GPS")]
        check("pre-flight of a real camera: no check fails", not bad, bad)
        check("pre-flight: FMDT and the clock are warnings, the GPS is listed only where one is set up",
              levels.get("FMDT") == "warn" and levels.get("Clock (chrony)") == "warn" and ("GPS" in levels) is GPS_SET_UP, levels)
        code, r = call("/api/start", {"camera": "bare:cam0", "night": "2026-01-01", "duration_min": 5, "settings": {}, "fmdt_preset": "some-preset"})
        check("a page that asks for the detection (FMDT removed since it was loaded): refused, with the reason",
              code == 400 and "not installed on this machine any more" in r.get("error", ""), (code, r))
        code, r = call("/api/start", {"camera": "bare:cam0", "night": "2026-01-01", "duration_min": 5, "settings": {}, "compress": "none",
                                      "fmdt_preset": "", "fmdt_off": False, "time_log": True, "segment_s": 10, "min_free_gb": 0})
        check("a night starts, detection asked: recorded without it, and it says why",
              code == 200 and r.get("fmdt") is False and "not installed" in (r.get("fmdt_why_off") or ""), (code, r))
        out = r.get("out") or ""
        ok = until(lambda: any(x.get("status") == "running" for x in runs()))
        check("the night runs", ok, runs())
        check("frames are written", until(lambda: glob.glob(os.path.join(out, "recording", "seg_*.bin")) and
                                          os.path.getsize(glob.glob(os.path.join(out, "recording", "seg_*.bin"))[0]) > 2000), out)
        st = call("/api/status")[1]
        al = [a for a in st.get("alerts") or [] if not a["key"].startswith("int-")]
        check("during the night: warnings only (no detection, clock not checked), no error",
              {a["level"] for a in al} == {"warn"} and any("no detection" in a["msg"] for a in al) and any("chrony" in a["msg"] for a in al)
              and (GPS_SET_UP or not any("GPS" in a["msg"] for a in al)), al)
        code, r = call("/api/stop", {})
        check("the night is stopped from the page", code == 200, r)
        ok = until(lambda: any(x.get("status") == "finished" for x in runs()))
        check("... and ends as finished", ok and runs()[0].get("outcome") == "stopped from Campaign", runs())
        try:
            text = open(os.path.join(out, "acquisition", "night_runner.log")).read()
        except OSError as e:
            text = "(EE) %s" % e
        check("the log of the night: no error, the absence of FMDT, of chrony and of a GPS said once each",
              "(EE)" not in text and "FMDT is not installed" in text and "chronyc not found" in text and ("gpspipe not found" if GPS_SET_UP else "no GPS on this machine") in text, text[-900:])
        check("the server said nothing went wrong", "Traceback" not in open(log).read(), open(log).read()[-900:])
    finally:
        for x in runs():   # a night left by a failed check
            for pid in (x.get("pids") or {}).values():
                try:
                    os.kill(int(pid), 15)
                except (OSError, ValueError, TypeError):
                    pass
        srv.terminate()
        srv.wait(15)


tmp = tempfile.mkdtemp(prefix="mlbare.")
try:
    main(tmp)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("%d checks, %d failed" % tuple(CHECKS))
sys.exit(1 if CHECKS[1] else 0)
