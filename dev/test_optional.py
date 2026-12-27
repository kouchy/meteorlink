#!/usr/bin/env python3
"""Tests of what Campaign says of the optional parts of a machine (FMDT, GPS, chrony): the pre-flight checks and the
time source, on a machine that has them (nothing may be hidden there) and on one that has not. dev/test_bare.py runs
the whole server on a machine without anything.   python3 dev/test_optional.py"""
import os
import sys
import tempfile
import time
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


def levels(tmp, clock, gps, set_up, fmdt=True, out=None, detail=False):
    """{check: level} of the pre-flight on a machine with this clock, this GPS, and FMDT or not. detail: {check:
    (level, what it says)}."""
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
        return {c["name"]: (c["level"], c["detail"]) if detail else c["level"] for c in checks.preflight()}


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


TRACKING = ("Reference ID    : %s\nStratum         : 3\nSystem time     : 0.000012431 seconds fast of NTP time\nLeap status     : %s\n")
SOURCES = ("MS Name/IP address         Stratum Poll Reach LastRx Last sample\n"
           "===============================================================================\n%s 192.0.2.7                     2   6   377    41   +310us[ +322us] +/-   14ms\n")
WATCHED = "^,?,192.0.2.9,2,6,377,12,0.300000000,0.300000000,0.050000000\n^,?,192.0.2.7,2,6,377,12,2.500000000,2.500000000,0.004000000\n"


def clock_of(tmp, mode, tracking=None, selected=False, installed=True, system=None, note=None):
    """checks.check_clock() on a machine whose time source is mode: tracking (reference, leap status) is what chrony
    says of the clock, None when it does not answer; selected: it has selected a source; installed: chronyc is
    there; system: what systemd says; note: the note of the clock set by hand (None: no note)."""
    path = os.path.join(tmp, "manual_time.json")
    if os.path.exists(path):
        os.remove(path)
    if note:
        timesource.write_note(note, path)

    def run(cmd, timeout=None):
        if not installed:
            return 127, "chronyc: not found"
        if tracking is None:
            return 1, "506 Cannot talk to daemon"
        return 0, TRACKING % tracking if cmd[-1] == "tracking" else WATCHED if "-c" in cmd else SOURCES % ("^*" if selected else "^?")
    with mock.patch.object(checks, "run", run), mock.patch.object(checks.shutil, "which", lambda name: "/usr/bin/" + name if installed else None), \
            mock.patch.object(checks, "system_sync", lambda: system), mock.patch.object(timesource, "NOTE", path), \
            mock.patch.object(timesource, "rtc_battery", lambda *a: False), \
            mock.patch.object(timesource, "config", lambda *a, **k: {"mode": mode, "rtc_kept": None, "chrony_conf": "/etc/chrony/chrony.conf"}):
        return checks.check_clock()


def test_manual_clock(tmp):
    """Manual time source: what Campaign says of the clock (the answer the night runner gives too), and the line of the
    pre-flight."""
    boot, now = timesource.boot_id(), time.time()
    e = {"at": now - 3600, "by": "device", "moved_s": 1.5, "uncertainty_s": 0.002, "boot": boot}
    good = timesource.new_setting({}, e, True)
    off = ("00000000 ()", "Not synchronised")
    c = clock_of(tmp, "manual", off, note=good)
    check("manual, the clock set an hour ago: good, by hand; the best watched source and the battery of the clock are told",
          (c["ok"], c["good"], c["by"], c["why"]) == (False, True, "manual", None) and c["manual"]["valid"] is True and c["manual"]["old"] is False
          and c["manual"]["watched"] == {"name": "192.0.2.7", "kind": "ntp", "offset_s": 2.5, "error_s": 0.004} and c["manual"]["far"] is True
          and c["manual"]["battery"] is False and isinstance(c["manual"]["rtc"], bool) and c["manual"]["rtc_ok"] is True, c)
    c = clock_of(tmp, "manual", off, note=timesource.new_setting({}, dict(e, at=now - 8 * 86400), True))
    check("... set more than 7 days ago: still good, and said old", c["good"] is True and c["manual"]["old"] is True, c["manual"])
    c = clock_of(tmp, "manual", off)
    check("manual, never set: not good, with what to do", (c["good"], c["by"]) == (False, None) and c["why"] == timesource.NEVER_SET
          and c["manual"]["valid"] is False and c["manual"]["old"] is False, c)
    c = clock_of(tmp, "manual", ("7F7F0101 ()", "Normal"), note=good)
    check("manual, chrony goes by its own clock ('local'): the clock is still the one set by hand", (c["ok"], c["good"], c["by"]) == (True, True, "manual"), c)
    c = clock_of(tmp, "manual", ("7F7F0101 ()", "Normal"))
    check("... and never set, it is not good, whatever chrony says of its own clock", (c["good"], c["why"]) == (False, timesource.NEVER_SET), c)
    c = clock_of(tmp, "manual", ("C0000207 (192.0.2.7)", "Normal"), selected=True, note=good)
    check("manual, yet chrony synchronizes the clock (a source MeteorLink does not manage): good, by chrony, the setting by hand does not stand",
          (c["good"], c["by"]) == (True, "chrony") and c["manual"]["valid"] is False and "192.0.2.7" in c["manual"]["why"], c)
    c = clock_of(tmp, "manual", off, selected=True, note=good)
    check("manual, chrony has selected a source and will set the clock: not good", c["good"] is False and "192.0.2.7" in c["why"], c)
    c = clock_of(tmp, "manual", None, note=good)
    check("manual, chrony does not answer: nothing undoes the clock set by hand, good", (c["good"], c["by"], c["available"]) == (True, "manual", False)
          and c["manual"]["watched"] is None, c)
    c = clock_of(tmp, "manual", installed=False, system=True, note=good)
    check("manual, chrony removed: by hand, whatever systemd says", (c["good"], c["by"], c["installed"]) == (True, "manual", False), c)
    c = clock_of(tmp, "manual", installed=False, system=True)
    check("... and never set: not good", (c["good"], c["why"]) == (False, timesource.NEVER_SET), c)
    c = clock_of(tmp, "internet", ("C0000207 (192.0.2.7)", "Normal"), selected=True, note=good)
    check("a source is followed: good by chrony, nothing of a clock set by hand", (c["good"], c["by"], c["why"], c["manual"]) == (True, "chrony", None, None), c)
    c = clock_of(tmp, "internet", ("7F7F0101 ()", "Normal"))
    check("... a chrony that goes by its own clock is taken at its word there, as before", (c["good"], c["by"]) == (True, "chrony"), c)
    c = clock_of(tmp, "internet", off)
    check("... not synchronized: not good", (c["good"], c["by"], c["why"]) == (False, None, timesource.NOT_SYNCED), c)
    c = clock_of(tmp, "internet", None)
    check("... chrony installed and silent: not good, and said as it is", c["good"] is False and "chronyc does not answer" in c["why"], c)
    got = [clock_of(tmp, "none", installed=False, system=x) for x in (True, False, None)]
    check("no chrony: what systemd says of the clock, said as it is", [(c["good"], c["by"]) for c in got] == [(True, "system"), (False, None), (None, None)]
          and got[0]["why"] is None and "the system says the clock is not synchronized" in got[1]["why"]
          and "nothing says" in got[2]["why"] and "not installed" in got[2]["why"], [c["why"] for c in got])
    # the line of the pre-flight
    hand = clock_of(tmp, "manual", off, note=good)
    hand["manual"]["watched"] = None
    L = levels(tmp, hand, NO_GPSD, False, detail=True)
    check("pre-flight, a clock set by hand that can be trusted, no GPS: ok, with when and how it was set", "Clock (chrony)" not in L
          and L["Clock (set by hand)"][0] == "ok" and "set 60 min ago" in L["Clock (set by hand)"][1]
          and "from the clock of a device, to within 0.002 s of that device" in L["Clock (set by hand)"][1], L)
    L = levels(tmp, dict(hand, manual=dict(hand["manual"], old=True)), NO_GPSD, False, detail=True)["Clock (set by hand)"]
    check("... set long ago: a warning, set it again", L[0] == "warn" and "set it again" in L[1] and "drifts" in L[1], L)
    L = levels(tmp, dict(hand, manual=dict(hand["manual"], watched={"name": "192.0.2.7", "kind": "ntp", "offset_s": -2.5, "error_s": 0.004})),
               NO_GPSD, False, detail=True)["Clock (set by hand)"]
    check("... a watched source sees it 2.5 s away: a warning that names it", L[0] == "warn" and "192.0.2.7, only watched, sees it 2.5 s away" in L[1], L)
    L = levels(tmp, hand, FIX, True, detail=True)["Clock (set by hand)"]
    check("... a GPS is set up on the machine: a warning, choose it", L[0] == "warn" and "a GPS is set up on this machine" in L[1], L)
    L = levels(tmp, clock_of(tmp, "manual", off), NO_GPSD, False, detail=True)["Clock (set by hand)"]
    check("pre-flight, a clock never set: an error, with what to do (the night runner refuses the night)", L[0] == "error" and "never set" in L[1]
          and "Machine tab, Time" in L[1], L)
    L = levels(tmp, clock_of(tmp, "manual", None, note=good), NO_GPSD, False, detail=True)
    check("pre-flight, chrony silent in manual mode: the clock set by hand is what counts", L["Clock (set by hand)"][0] == "ok" and "Clock (chrony)" not in L, L)
    L = levels(tmp, clock_of(tmp, "manual", ("C0000207 (192.0.2.7)", "Normal"), selected=True, note=good), NO_GPSD, False, detail=True)
    check("pre-flight, Manual chosen and chrony synchronizes the clock all the same: the line of chrony, a warning",
          "Clock (set by hand)" not in L and L["Clock (chrony)"][0] == "warn", L)
    # Monitor
    from meteorlink.campaign import status
    keys = lambda c, **kw: [(a[0], a[2]) for a in status.clock_alerts(c, **kw)]   # noqa: E731
    check("Monitor, a clock set by hand that can be trusted: nothing said, neither that chrony is not synchronized nor of 'rtcsync'",
          keys(dict(hand, rtc_kept=False)) == [] and keys(dict(hand, rtc_kept=False), running=True, gps_here=True) == [], status.clock_alerts(hand))
    check("... nor when chrony does not answer or is not there (it sets nothing in manual mode)", keys(clock_of(tmp, "manual", None, note=good)) == []
          and keys(clock_of(tmp, "manual", installed=False, note=good), running=True) == [])
    a = status.clock_alerts(clock_of(tmp, "manual", off))
    check("Monitor, a clock never set: one error, with what to do", [(x[0], x[2]) for x in a] == [("error", "clock|manual")]
          and "set by hand, cannot be trusted" in a[0][1] and "never set" in a[0][1] and "Machine tab, Time" in a[0][1] and "A night is running" not in a[0][1], a)
    a = status.clock_alerts(clock_of(tmp, "manual", off), running=True)
    check("... during a night: its times cannot be trusted, the clock is not set before it ends", [(x[0], x[2]) for x in a] == [("error", "clock|manual")]
          and "A night is running: its times cannot be trusted" in a[0][1], a)
    a = status.clock_alerts(clock_of(tmp, "manual", off, selected=True, note=good))
    check("Monitor, Manual chosen and chrony has selected a source: an error that names it", [(x[0], x[2]) for x in a] == [("error", "clock|manual")]
          and "192.0.2.7" in a[0][1] and "Choose Manual again" in a[0][1], a)
    a = status.clock_alerts(dict(hand, manual=dict(hand["manual"], old=True, age_s=8.5 * 86400)))
    check("Monitor, set more than 7 days ago: a warning, set it again", [(x[0], x[2]) for x in a] == [("warn", "clock|manual-old")]
          and "set by hand 8 days ago" in a[0][1], a)
    a = status.clock_alerts(clock_of(tmp, "manual", off, note=good))
    check("Monitor, a watched source sees the clock 2.5 s ahead: a warning that names it", [(x[0], x[2]) for x in a] == [("warn", "clock|manual-off")]
          and "is 2.5 s ahead of 192.0.2.7, a source chrony only watches" in a[0][1] and "not during a night" not in a[0][1], a)
    a = status.clock_alerts(dict(hand, manual=dict(hand["manual"], watched={"name": "GPS", "kind": "gps", "offset_s": -3.0, "error_s": 0.1})), running=True)
    check("... behind, during a night: not set during a night", "is 3.0 s behind GPS" in a[0][1] and "not during a night" in a[0][1], a)
    a = status.clock_alerts(dict(hand, manual=dict(hand["manual"], rtc_ok=False)))
    check("Monitor, the hardware clock could not be set from the clock: a warning", [(x[0], x[2]) for x in a] == [("warn", "clock|manual-rtc")]
          and "after a restart of the machine the time is to be set again" in a[0][1], a)
    c = clock_of(tmp, "manual", ("C0000207 (192.0.2.7)", "Normal"), selected=True, note=good)
    check("Monitor, Manual chosen and chrony synchronizes the clock: the warning of before, and 'rtcsync' is chrony's again",
          keys(c) == [("warn", "clock|manual-sync")] and keys(dict(c, rtc_kept=False)) == [("warn", "clock|manual-sync"), ("warn", "clock|rtc")], keys(c))
    # (the clock by chrony: said as before)
    net = clock_of(tmp, "internet", ("C0000207 (192.0.2.7)", "Normal"), selected=True)
    check("Monitor, a source followed: nothing; Internet during a night on a machine with a GPS: a warning", keys(net) == []
          and keys(net, running=True, gps_here=True) == [("warn", "clock|internet")] and keys(net, running=True) == [], keys(net, running=True, gps_here=True))
    c = clock_of(tmp, "internet", off)
    check("Monitor, a source chosen and the clock not synchronized: a warning, an error during a night", keys(c) == [("warn", "clock|leap")]
          and keys(c, running=True) == [("error", "clock|leap")], keys(c))
    check("Monitor, chrony silent: a warning; no chrony: said during a night only", keys(clock_of(tmp, "internet", None)) == [("warn", "clock|down")]
          and keys(clock_of(tmp, "none", installed=False)) == [] and keys(clock_of(tmp, "none", installed=False), running=True) == [("warn", "clock|none")])
    check("Monitor, the other warnings of chrony: no single source, another one followed, far, no 'rtcsync'",
          keys(dict(net, chosen="both")) == [("warn", "clock|choice")] and keys(dict(net, follows_choice=False)) == [("warn", "clock|src")]
          and keys(dict(net, offset_s=-0.25)) == [("warn", "clock|off")] and keys(dict(net, rtc_kept=False)) == [("warn", "clock|rtc")])


def test_demo_clock(tmp):
    """The demo server (dev/mock_server.py) says of the clock what the dashboard says, with the same keys."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("mock_server", os.path.join(ROOT, "dev", "mock_server.py"))
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)

    class World:   # (what the functions of the demo look at; its own World builds whole nights)
        machine, problems, run = {"timesource": {"mode": "gps", "servers": None}}, False, None
    w, now = World(), time.time()
    real = clock_of(tmp, "gps", ("47505300 (GPS)", "Normal"), selected=True)
    said = demo.clock_state(w, now)
    check("the demo, a source followed: the keys of the dashboard, a clock that is good by chrony", set(said) == set(real)
          and (said["good"], said["by"], said["why"], said["manual"]) == (True, "chrony", None, None), sorted(set(said) ^ set(real)))
    w.machine["timesource"]["mode"] = "manual"
    real = clock_of(tmp, "manual", ("00000000 ()", "Not synchronised"))
    said = demo.clock_state(w, now)
    check("the demo, manual and never set: the same keys, the same words", set(said) == set(real) and set(said["manual"]) == set(real["manual"])
          and (said["good"], said["by"], said["why"]) == (real["good"], real["by"], real["why"]) == (False, None, timesource.NEVER_SET),
          (sorted(set(said) ^ set(real)), sorted(set(said["manual"]) ^ set(real["manual"]))))
    e = {"at": now - 3600, "by": "device", "moved_s": 1.5, "uncertainty_s": 0.002, "boot": "demo-1"}
    demo.manual_demo(w)["note"] = timesource.new_setting({}, e, True)
    real = clock_of(tmp, "manual", ("00000000 ()", "Not synchronised"), note=timesource.new_setting({}, dict(e, boot=timesource.boot_id()), True))
    said = demo.clock_state(w, now)
    check("the demo, a clock set by hand: good by hand, the same keys; a watched source, no clock battery", set(said) == set(real)
          and set(said["manual"]) == set(real["manual"]) and (said["good"], said["by"], said["why"]) == (True, "manual", None)
          and set(said["manual"]["watched"]) == set(real["manual"]["watched"]) and said["manual"]["far"] is False and said["manual"]["battery"] is False,
          (sorted(set(said) ^ set(real)), sorted(set(said["manual"]) ^ set(real["manual"])), said["manual"]))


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
    test_manual_clock(d)
    test_demo_clock(d)
test_timesource()
test_hardware_clock()
print("%d checks, %d failed" % tuple(CHECKS))
sys.exit(1 if CHECKS[1] else 0)
