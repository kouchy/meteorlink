#!/usr/bin/env python3
"""Tests of what Campaign says of the optional parts of a machine (FMDT, GPS, chrony): the pre-flight checks and the
time source, on a machine that has them (nothing may be hidden there) and on one that has not. dev/test_bare.py runs
the whole server on a machine without anything.   python3 dev/test_optional.py"""
import os
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
from meteorlink.campaign import checks, disks  # noqa: E402
from meteorlink.core import CFG  # noqa: E402
from meteorlink.machine import timesource  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:400]) if not ok and detail else ""))


CLOCK = {"ok": True, "available": True, "leap": "Normal", "reference": "x", "offset_s": 0.001, "selected_source": "10.0.0.1", "chosen": "internet",
         "follows_choice": True, "installed": True, "system_sync": None}
FIX, NO_FIX, NO_GPSD = {"available": True, "mode": 3, "fix": "3D fix"}, {"available": True, "mode": 1, "fix": "no fix"}, {"available": False, "mode": 0, "fix": "no data"}


def levels(tmp, clock, gps, set_up, fmdt=True, out=None):
    """{check: level} of the pre-flight on a machine with this clock, this GPS, and FMDT or not."""
    prog = os.path.join(tmp, "fmdt")
    if fmdt:
        with open(prog, "w"):
            pass
        os.chmod(prog, 0o755)
    elif os.path.exists(prog):
        os.remove(prog)
    with mock.patch.object(checks, "check_clock", lambda: clock), mock.patch.object(checks, "check_gps", lambda: gps), \
            mock.patch.object(checks, "gps_set_up", lambda: set_up), mock.patch.object(checks, "scan_procs", lambda fresh=False: {
                k: [] for k in ("viewer", "acq", "run_night", "configure", "preview")}), \
            mock.patch.dict(CFG, fmdt_bin=prog), \
            mock.patch.object(checks, "folders", lambda: []), mock.patch.object(checks, "default_folder", lambda: None):
        if out:   # a custom output folder: a name inside a folder of the nights (here the folder that holds it)
            with mock.patch.object(disks, "write_folder", lambda path: {"path": path}):
                return checks.preflight(out=os.path.basename(out), folder=os.path.dirname(out))
        return {c["name"]: c["level"] for c in checks.preflight()}


def test_preflight(tmp):
    gps = dict(CLOCK, chosen="gps", selected_source="GPS")
    L = levels(tmp, gps, FIX, True)
    check("a machine with a GPS, followed, FMDT built: all ok", (L["Clock (chrony)"], L["GPS"], L["FMDT"]) == ("ok", "ok", "ok"), L)
    L = levels(tmp, CLOCK, FIX, True)
    check("a GPS is there but the clock follows Internet: still a warning", L["Clock (chrony)"] == "warn" and L["GPS"] == "ok", L)
    L = levels(tmp, gps, NO_FIX, True)
    check("a GPS without a fix: still an error", L["GPS"] == "error", L)
    L = levels(tmp, gps, NO_GPSD, True)
    check("a GPS set up whose gpsd does not answer: still an error", L["GPS"] == "error", L)
    L = levels(tmp, CLOCK, NO_FIX, False)
    check("a GPS served by gpsd but not set up for chrony: it is a GPS all the same", L.get("GPS") == "error" and L["Clock (chrony)"] == "warn", L)
    L = levels(tmp, CLOCK, NO_GPSD, False)
    check("no GPS at all: Internet is enough, no line about the GPS", L["Clock (chrony)"] == "ok" and "GPS" not in L, L)
    L = levels(tmp, dict(CLOCK, ok=False, leap="Not synchronised", follows_choice=False), NO_GPSD, False)
    check("no GPS, a clock that is not synchronized: still an error", L["Clock (chrony)"] == "error", L)
    L = levels(tmp, dict(CLOCK, ok=False, available=False, follows_choice=None), FIX, True)
    check("chrony installed that does not answer: still an error", L["Clock (chrony)"] == "error", L)
    L = levels(tmp, dict(CLOCK, ok=False, available=False, installed=False, chosen="none", follows_choice=None), NO_GPSD, False, fmdt=False)
    check("no chrony, no FMDT: two warnings, the night can be recorded", (L["Clock (chrony)"], L["FMDT"]) == ("warn", "warn") and "GPS" not in L, L)


def test_hardware_clock():
    """Monitor says it when chrony does not set the clock the machine keeps while it is off."""
    from meteorlink.campaign import status
    check("chrony sets the hardware clock, or it is not known: nothing said",
          status.clock_rtc_alert(dict(CLOCK, rtc_kept=True)) == [] and status.clock_rtc_alert(dict(CLOCK, rtc_kept=None)) == []
          and status.clock_rtc_alert(CLOCK) == [])
    a = status.clock_rtc_alert(dict(CLOCK, rtc_kept=False, chrony_conf="/etc/chrony/chrony.conf"))
    check("no rtcsync: a warning that names the file and the line to add",
          len(a) == 1 and a[0][0] == "warn" and a[0][2] == "clock|rtc" and "'rtcsync' in /etc/chrony/chrony.conf" in a[0][1]
          and "not during a night" in a[0][1], a)
    a = status.clock_manual_alert(dict(CLOCK, chosen="manual", selected_source="192.0.2.7"))
    check("Manual chosen and chrony says the clock is synchronized: a warning that names what it follows and the way out",
          len(a) == 1 and a[0][0] == "warn" and a[0][2] == "clock|manual-sync" and "192.0.2.7" in a[0][1] and "Choose Manual again" in a[0][1], a)
    check("... nothing said when chrony says nothing of the clock, does not answer, or a source is chosen",
          status.clock_manual_alert(dict(CLOCK, chosen="manual", leap="Not synchronised")) == []
          and status.clock_manual_alert(dict(CLOCK, chosen="manual", available=False)) == [] and status.clock_manual_alert(CLOCK) == []
          and status.clock_manual_alert(dict(CLOCK, chosen="manual", reference="7F7F0101 ()")) == [])   # ('local': its own clock)
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "rtc", "rtc0"))
        with open(os.path.join(tmp, "chrony.conf"), "w") as f:
            f.write("makestep 1 3\n")
        real = timesource.config
        with mock.patch.object(timesource, "config", lambda: real(tmp, rtc_dir=os.path.join(tmp, "rtc"))):
            c = checks.check_clock()
        check("what Monitor reads of the clock carries it, with the file chrony reads",
              c["rtc_kept"] is False and c["chrony_conf"] == os.path.join(tmp, "chrony.conf") and len(status.clock_rtc_alert(c)) == 1, c)


def test_timesource():
    st = {"can_change": True, "why_not": None, "gps": {"configured": False}, "mode": "internet", "helper_old": False, "followed": None}
    with mock.patch.object(timesource, "state", lambda *a, **k: st), mock.patch.object(timesource, "_change", lambda m, s, *a, **k: (200, {"mode": m})), \
            mock.patch.dict(timesource.CHANGE, last=-1e9):
        code, r = timesource.change({"mode": "gps"})
        check("no GPS set up: the GPS cannot be chosen, and why", code == 409 and "no GPS is set up" in r["error"], (code, r))
        timesource.CHANGE["last"] = -1e9
        check("... Internet can", timesource.change({"mode": "internet"})[0] == 200)
        st["gps"]["configured"] = True
        timesource.CHANGE["last"] = -1e9
        check("a GPS set up: it can be chosen", timesource.change({"mode": "gps"})[0] == 200)


def test_appends(tmp):
    out = os.path.join(tmp, "night")
    adds = lambda: [c for c in levels(tmp, CLOCK, FIX, True, out=out) if c.get("appends")]
    os.makedirs(os.path.join(out, "recording"))
    check("a custom output folder that is empty: nothing is said", adds() == [])
    with open(os.path.join(out, "recording", "seg_20260101_000000.000000.bin"), "wb") as f:
        f.write(b"x")
    a = adds()
    check("a custom output folder that holds a recording: a warning the page asks about", len(a) == 1 and a[0]["level"] == "warn"
          and a[0]["appends"] == out and "already contains 1 raw segments" in a[0]["detail"], a)


with tempfile.TemporaryDirectory() as d:
    test_preflight(d)
    test_appends(d)
test_timesource()
test_hardware_clock()
print("%d checks, %d failed" % tuple(CHECKS))
sys.exit(1 if CHECKS[1] else 0)
