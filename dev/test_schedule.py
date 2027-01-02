#!/usr/bin/env python3
"""The scheduled nights: the position of the site (campaign/site.py) and the scheduler (campaign/schedule.py).

The scheduler is given a clock and a machine of the test (the position, the start of a night, what its runner says):
every decision is checked at chosen times of chosen evenings, in Paris and in Tromso. The last part runs the real
thing: a real dashboard, a schedule sent to it for a place where it is night now, the scheduler it starts, the night
that follows, Stop night, then the end of the schedule.
"""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
from unittest import mock

TMP = tempfile.TemporaryDirectory(prefix="schedule_test_")
os.environ.update(HOME=TMP.name, XDG_CONFIG_HOME=os.path.join(TMP.name, "config"), XDG_STATE_HOME=os.path.join(TMP.name, "state"))
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from meteorlink.campaign import nightrun, schedule, site, twilight  # noqa: E402

FAILED = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    print("  %s  %s" % ("ok  " if ok else "FAIL", what))
    if not ok:
        FAILED.append(what)
        if detail != "":
            print("        %s" % (detail,))


def utc(s):
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()


PARIS = {"lat": 48.85, "lon": 2.35, "alt": 35.0, "source": "typed", "since": None}
TROMSO = {"lat": 69.65, "lon": 18.96, "alt": None, "source": "gps", "since": None}


def test_site():
    check("no position typed: none, not forced", site.config() == {"lat": None, "lon": None, "alt": None, "force": False})
    pos, why = site.position(None)
    check("no GPS, nothing typed: no position, and why", pos is None and "Machine > Site" in why, why)
    fix = {"mode": 3, "lat": 51.4769, "lon": -0.0005, "alt": 45.0}
    pos, why = site.position(fix)
    check("a fix of the GPS is the position", why is None and (pos["lat"], pos["lon"], pos["alt"], pos["source"]) == (51.4769, -0.0005, 45.0, "gps"), pos)
    check("... not kept as the last fix unless asked", site.position(None)[0] is None)
    for bad in ({"mode": 1, "lat": 51.4769, "lon": -0.0005}, {"mode": 3, "lat": None, "lon": -0.0005}, {"mode": 3, "lat": 95, "lon": -0.0005}, {"mode": 3}, {}, None,
                {"mode": 3, "lat": float("nan"), "lon": -0.0005}, {"mode": 2, "lat": True, "lon": -0.0005}):
        if site.position(bad)[0] is not None:
            check("no fix, or a fix without a position, is not a position: %r" % (bad,), False)
    check("no fix, a fix without a position, a position out of range: not a position", True)
    site.position(fix, remember=True)
    pos, why = site.position({"mode": 1})
    check("the GPS lost its fix, nothing typed: its last fix, said so with its date", pos and pos["source"] == "last gps fix" and pos["since"]
          and (pos["lat"], pos["lon"]) == (51.4769, -0.0005), pos)
    for bad, word in (({"lat": 91, "lon": 2}, "latitude"), ({"lat": 48, "lon": 181}, "longitude"), ({"lat": "48", "lon": 2}, "latitude"),
                      ({"lat": 48, "lon": 2, "alt": 99999}, "altitude"), ({"lat": 48, "lon": 2, "force": "yes"}, "force"), ({}, "latitude"),
                      ({"lat": True, "lon": 2}, "latitude")):
        code, r = site.change(bad)
        if code != 400 or word not in r.get("error", ""):
            check("refused: %r" % (bad,), False, r)
    check("a position typed that is wrong is refused, nothing written", not os.path.exists(site.conf_path()))
    code, r = site.change({"lat": 48.85, "lon": 2.35, "alt": 35})
    check("a position typed is kept", code == 200 and site.config() == {"lat": 48.85, "lon": 2.35, "alt": 35.0, "force": False}, r)
    check("the GPS has a fix: the GPS wins", site.position(fix)[0]["source"] == "gps")
    check("the GPS has none: the position typed, before the last fix", site.position({"mode": 0})[0]["source"] == "typed"
          and site.position(None)[0]["lat"] == 48.85)
    site.change({"lat": 48.85, "lon": 2.35, "force": True})
    pos = site.position(fix)[0]
    check("forced: the position typed even with a fix", pos["source"] == "typed (forced)" and pos["lat"] == 48.85 and pos["alt"] is None, pos)
    st = site.state(fix)
    check("the state for the page: typed, gps, used", st["typed"]["force"] is True and st["gps"]["lat"] == 51.4769 and st["used"]["source"] == "typed (forced)"
          and st["why_none"] is None, st)
    with open(site.conf_path(), "w") as f:
        f.write("{not json")
    check("a file that cannot be read: no position typed", site.config()["lat"] is None)
    code, r = site.change({"clear": True})
    check("cleared: back to the GPS, then to its last fix", code == 200 and not os.path.exists(site.conf_path()) and site.position(None)[0]["source"] == "last gps fix")
    os.remove(os.path.join(site.STATE_DIR, site.LAST_FIX))


class Machine:
    """The machine of a test: its clock, its position, and a camera whose nights start and end when the test says."""

    def __init__(self, pos=PARIS):
        self.t, self.pos, self.why, self.clock = 0.0, pos, None, True
        self.rec, self.state, self.starts, self.answer, self.disabled, self.k = False, {}, [], None, 0, 0
        self.pl, self.sync, self.dies, self.mounts, self.asks = {}, True, False, 0, 0   # sync: None when nothing can tell
        self.stops, self.step_to = set(), None   # the plans Stop night was asked for; a time chrony steps the clock to
        self.checked = True                      # the night runner checks the clock (chronyc is there)
        self.hand, self.set_at = None, None      # manual time source: why the clock set by hand cannot be trusted; its last setting
        self.manual = False                      # the time source is manual

    def now(self): return self.t
    def position(self): return (self.pos, None) if self.pos else (None, self.why or "no position")
    def up_long(self): return self.clock   # (up for long enough for chrony to have synchronized the clock)
    def stop_asked(self, plan_id): return plan_id in self.stops
    def clock_checked(self): return self.checked
    def clock_why(self): return self.hand
    def clock_set(self): return self.set_at
    def by_hand(self): return self.manual

    def clock_sync(self):
        self.asks += 1
        if self.step_to is not None:   # chrony steps the clock while it is asked
            self.t, self.step_to = self.step_to, None
        return self.sync
    def running(self): return self.rec
    def run_state(self): return self.state
    def plan(self): return self.pl
    def disable(self): self.disabled += 1
    def mount(self): self.mounts += 1

    def start(self, request, extra):
        self.starts.append((self.t, request, extra))
        if self.answer:
            return self.answer
        self.k += 1
        self.rec, self.state = True, {"plan_id": "plan%d" % self.k, "status": "running"}
        self.pl = dict(extra, plan_id="plan%d" % self.k, until=request["until"], out="/nights/%s/cam" % request["night"])
        if self.dies:   # the scheduler is killed here: the night runs, nothing of it is noted
            raise SystemExit(0)
        return 200, {"ok": True, "out": "/nights/%s/cam" % request["night"]}

    def ends(self, status="finished", outcome="its end time", by="?"):
        """by: what the runner says of a night that finished (ended_by); None: a runner of before, that said nothing."""
        self.rec = False
        by = {"its end time": "time", "stopped from Campaign": "stop"}.get(outcome, "driver") if by == "?" else by
        self.state = dict(self.state, status=status, **({"outcome": outcome} if status == "finished" else {"error": outcome}))
        self.state.pop("ended_by", None)
        if status == "finished" and by:
            self.state.update(ended_by=by, ended=nightrun.iso(self.t + 40), driver_ended=nightrun.iso(self.t))   # (FMDT ends after it)


def program(rid, m, force=False, simulated=False, **sch):
    """force: made with "Start even if the clock is not synchronized"; simulated: for a simulated camera (None: a
    schedule made before this was noted)."""
    s, err = schedule.check(sch)
    assert not err, err
    nightrun.write_json(schedule.paths(rid)[0], dict(s, schedule_id="id-" + rid, runner=rid, **({} if simulated is None else {"simulated": simulated}),
                                                    request=dict({"camera": "soak:cam0", "compress": "none"}, **({"force": True} if force else {}))))
    return schedule.Scheduler(rid, m, m.now)


def test_evenings():
    m = Machine()
    sc = program("cam-a", m, first="2026-12-13", last="2026-12-14")
    n13 = twilight.night(dt.date(2026, 12, 13), 48.85, 2.35)
    n14 = twilight.night(dt.date(2026, 12, 14), 48.85, 2.35)
    m.t = utc("2026-12-13 14:00:00")
    d = sc.step()
    nt = schedule.notes("cam-a")
    check("in the afternoon: waits, says the night to come and the position it is computed from",
          0 < d <= schedule.TICK_S and not m.starts and nt["status"] == "waiting" and nt["next"]["date"] == "2026-12-13"
          and abs(nt["next"]["start"] - n13["start"]) < 1 and nt["next"]["site"]["source"] == "typed", nt)
    m.t = n13["start"] - 7
    check("seven seconds before the dusk: sleeps seven seconds, not a whole look", abs(sc.step() - 7) < 0.01 and not m.starts)
    m.t = n13["start"] + 0.5
    sc.step()
    t, req, extra = m.starts[0]
    check("at the dusk: the night of the evening is started, as Start would, with its end at the dawn",
          len(m.starts) == 1 and req["night"] == "2026-12-13" and req["camera"] == "soak:cam0"
          and req["until"] == schedule.until_text(n13["end"]) and abs(utc(req["until"].replace("T", " ")) - n13["end"]) <= 1, req)
    check("... its plan says the evening, the twilight, the dusk and the dawn, and the position",
          extra["schedule"]["date"] == "2026-12-13" and extra["schedule"]["twilight"] == "nautical" and extra["schedule"]["dusk"] == n13["dusk"]
          and extra["site"]["lat"] == 48.85 and extra["schedule"]["id"] == "id-cam-a", extra)
    nt = schedule.notes("cam-a")
    check("... noted: recording, the plan of the night", nt["status"] == "recording" and nt["history"]["2026-12-13"]["plan_id"] == "plan1", nt)
    for k in range(1, 40):
        m.t = n13["start"] + 900 * k
        if m.t >= n13["end"]:
            break
        sc = schedule.Scheduler("cam-a", m, m.now)   # (a scheduler killed and started again at any time)
        if sc.step() != schedule.TICK_S:
            check("during the night: nothing but waiting", False)
    check("all night long, even started again: one start only", len(m.starts) == 1)
    m.t = n13["end"] + 20
    m.ends()
    d = sc.step()
    e = schedule.notes("cam-a")["history"]["2026-12-13"]
    check("the night ended: noted with how, and the scheduler starts itself again", d == "again" and e["outcome"] == "finished" and e["done"] is True
          and e["detail"] == "its end time", e)
    sc = schedule.Scheduler("cam-a", m, m.now)
    d = sc.step()
    nt = schedule.notes("cam-a")
    check("in the morning: waits for the next evening", d == schedule.TICK_S and nt["next"]["date"] == "2026-12-14" and len(m.starts) == 1, nt.get("next"))
    # the second night: started late (the machine was off at dusk), stopped from Campaign in the middle
    m.t = n14["start"] + 3 * 3600
    sc.step()
    check("the machine was off at dusk: the night is started when the scheduler comes back", len(m.starts) == 2 and m.starts[1][1]["night"] == "2026-12-14")
    m.t += 3600
    m.ends(outcome="stopped from Campaign")
    check("stopped from Campaign: done for this evening", sc.step() == "again" and schedule.notes("cam-a")["history"]["2026-12-14"]["done"] is True)
    m.t += 60
    check("... the night is not started again, and the schedule ends: its last evening is past", sc.step() is None and len(m.starts) == 2
          and schedule.notes("cam-a")["status"] == "ended" and m.disabled == 1 and not schedule.active("cam-a"))
    check("... still ended at the next look", sc.step() is None and len(m.starts) == 2)
    # the clock steps back a day: an evening done is not recorded again
    nightrun.write_json(schedule.paths("cam-a")[0], dict(schedule.read("cam-a"), last=None))
    m.t = n13["start"] + 600
    d = sc.step()
    check("the clock steps back to an evening that was recorded: nothing started", d == schedule.TICK_S and len(m.starts) == 2
          and schedule.notes("cam-a")["next"]["date"] == "2026-12-15", schedule.notes("cam-a").get("next"))


def test_failures():
    m = Machine()
    sc = program("cam-b", m, first="2026-12-13")
    n13 = twilight.night(dt.date(2026, 12, 13), 48.85, 2.35)
    # no camera at dusk
    m.answer = (400, {"error": "camera soak:cam0: the soak driver does not see it now"})
    m.t = n13["start"] + 1
    sc.step()
    nt = schedule.notes("cam-b")
    check("the night cannot start: said, tried again later", len(m.starts) == 1 and nt["status"] == "waiting" and "does not see it" in nt["error"]
          and nt["history"]["2026-12-13"]["retry_at"] == m.t + schedule.RETRY_S, nt)
    m.t += schedule.RETRY_S - 10
    check("... not before RETRY_S", sc.step() <= 10.01 and len(m.starts) == 1)
    m.t += 11
    m.answer = None
    sc.step()
    check("... then it is: the camera is back, the night starts", len(m.starts) == 2 and schedule.notes("cam-b")["status"] == "recording"
          and schedule.notes("cam-b")["history"]["2026-12-13"]["tries"] == 2)
    # the night fails while recording, then its runner disappears
    m.t += 1800
    m.ends("failed", "the camera driver stopped (exit code 1)")
    check("the night failed: noted, to be tried again", sc.step() == "again" and not schedule.notes("cam-b")["history"]["2026-12-13"].get("done"))
    m.t += 30
    check("... not at once", sc.step() <= schedule.TICK_S and len(m.starts) == 2)
    m.t += schedule.RETRY_S
    sc.step()
    check("... RETRY_S later it is started again, the same evening", len(m.starts) == 3 and m.starts[2][1]["night"] == "2026-12-13")
    m.rec = False   # the runner is gone, run.json still says running
    m.t += 60
    d = sc.step()
    check("its runner is gone without an outcome: waited for (its unit may resume it)", d == schedule.TICK_S
          and "resume" in schedule.notes("cam-b")["waiting"] and len(m.starts) == 3)
    m.rec = True
    m.t += 60
    sc.step()
    m.rec = False
    m.t += schedule.RESUME_WAIT_S - 30
    check("... it came back, then goes again: waited for again from then", sc.step() == schedule.TICK_S and len(m.starts) == 3)
    m.t += schedule.RESUME_WAIT_S + 1
    check("... not back after RESUME_WAIT_S: interrupted, to be tried again", sc.step() == "again"
          and schedule.notes("cam-b")["history"]["2026-12-13"]["error"] == "its night runner ended without saying how")
    # a camera that never comes: TRIES_MAX tries, then the evening is skipped
    m2 = Machine()
    sc = program("cam-c", m2, first="2026-12-13")
    m2.answer = (400, {"error": "no camera"})
    m2.t = n13["start"] + 1
    looks = 0
    while m2.t < n13["end"] + 600 and looks < 5000:
        d = sc.step()
        m2.t += d
        looks += 1
    e = schedule.notes("cam-c")["history"]["2026-12-13"]
    gaps = [b[0] - a[0] for a, b in zip(m2.starts, m2.starts[1:])]
    check("a camera that never comes: tried all night long, RETRY_S apart then RETRY_LONG_S, then the evening is skipped and said",
          40 < len(m2.starts) < 70 and min(gaps) >= schedule.RETRY_S and max(gaps) <= schedule.RETRY_LONG_S + schedule.TICK_S
          and m2.starts[-1][0] > n13["end"] - 1200 and e["outcome"] == "skipped" and e["done"] and e["detail"] == "no camera",
          (len(m2.starts), gaps[:3], gaps[-3:], e))
    check("... and the schedule goes on: it waits for the next evening", schedule.notes("cam-c")["next"]["date"] == "2026-12-14")
    m2.answer = None
    m2.t = twilight.night(dt.date(2026, 12, 14), 48.85, 2.35)["start"] + 5
    sc.step()
    check("... which starts", m2.starts[-1][1]["night"] == "2026-12-14" and schedule.notes("cam-c")["status"] == "recording")
    # a start that raises
    m3 = Machine()
    sc = program("cam-d", m3, first="2026-12-13")
    m3.start = lambda request, extra: 1 / 0
    m3.t = n13["start"] + 1
    d = sc.step()
    check("a fault of the start itself does not end the scheduler: said, tried again", d == schedule.TICK_S
          and "ZeroDivisionError" in schedule.notes("cam-d")["error"])


def test_waiting():
    m = Machine(pos=None)
    m.why = "no position: the GPS has no fix and none is typed (Machine > Site)"
    m.sync, m.clock = False, False   # the machine just started: chrony has not synchronized the clock yet
    sc = program("cam-e", m)
    m.t = utc("2026-12-13 20:00:00")
    d = sc.step()
    nt = schedule.notes("cam-e")
    check("no position: waits, says why, starts nothing", d == schedule.TICK_S and not m.starts and nt["status"] == "waiting" and "Machine > Site" in nt["waiting"], nt)
    m.pos = PARIS
    d = sc.step()   # (no position yet: asked again at once)
    check("the clock is not synchronized yet: waits for it", d == schedule.TICK_S and not m.starts and "clock" in schedule.notes("cam-e")["waiting"])
    m.sync = True
    sc.step()
    check("both there: no first evening given, the night going on is started", len(m.starts) == 1 and m.starts[0][1]["night"] == "2026-12-13"
          and m.starts[0][2]["schedule"]["clock_synchronized"] is True)
    # less than MIN_LEFT_S of the night left
    m = Machine()
    sc = program("cam-f", m)
    n13 = twilight.night(dt.date(2026, 12, 13), 48.85, 2.35)
    m.t = n13["end"] - schedule.MIN_LEFT_S + 5
    sc.step()
    check("less than MIN_LEFT_S of the night left: not started, the next evening is waited for", not m.starts and schedule.notes("cam-f")["next"]["date"] == "2026-12-14")
    # the schedule is stopped, or removed
    nightrun.write_json(schedule.paths("cam-f")[0], dict(schedule.read("cam-f"), stopped="2026-12-13T20:00:00Z"))
    check("stopped: the scheduler ends and no longer starts at boot", sc.step() is None and schedule.notes("cam-f")["status"] == "stopped" and m.disabled == 1
          and not schedule.active("cam-f"))
    os.remove(schedule.paths("cam-f")[0])
    check("no schedule at all: the same", sc.step() is None and m.disabled == 2 and not schedule.active("cam-f"))
    # a night of this camera that the scheduler did not start (started before the schedule): left alone
    m = Machine()
    sc = program("cam-g", m)
    m.rec, m.t = True, n13["start"] + 100
    check("a night going on that it did not start: waited for, nothing started", sc.step() == schedule.TICK_S and not m.starts
          and schedule.notes("cam-g")["status"] == "recording")
    # a margin, another twilight
    m = Machine()
    sc = program("cam-h", m, twilight="astronomical", margin_min=30)
    a13 = twilight.night(dt.date(2026, 12, 13), 48.85, 2.35, "astronomical", 1800)
    m.t = a13["start"] - 60
    sc.step()
    m.t = a13["start"] + 1
    sc.step()
    check("the twilight and the margin of the schedule are those of its nights", len(m.starts) == 1 and m.starts[0][0] == a13["start"] + 1
          and m.starts[0][1]["until"] == schedule.until_text(a13["end"]) and m.starts[0][2]["schedule"]["margin_s"] == 1800)


def test_early_end():
    """The camera driver ends by itself with exit code 0 (the end of its input) while the night lasts."""
    n13 = twilight.night(dt.date(2026, 12, 13), 48.85, 2.35)
    m = Machine()
    sc = program("early-a", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 1800
    m.ends(outcome="the end of the input of the camera")
    d = sc.step()
    e = schedule.notes("early-a")["history"]["2026-12-13"]
    check("the driver ended by itself half an hour into the night: the evening is not closed, to be tried again", d == "again"
          and not e.get("done") and e["last_outcome"] == "ended early" and "by itself" in e["error"] and nightrun.iso(n13["end"]) in e["error"]
          and e["retry_at"] == m.t + schedule.RETRY_S, e)
    sc = schedule.Scheduler("early-a", m, m.now)
    m.t += 30
    sc.step()
    nt = schedule.notes("early-a")
    pr = schedule.problems({"runner": "early-a", "camera_name": "cam", "active": True, "scheduler_alive": True, "status": nt["status"],
                            "waiting": nt["waiting"], "error": nt["error"], "history": []}, m.t)
    check("... said while the next try is waited for", len(m.starts) == 1 and len(pr) == 1 and pr[0][0] == "error" and "by itself" in pr[0][1], pr)
    m.t += schedule.RETRY_S
    sc.step()
    check("... RETRY_S later the night of the same evening is started again", len(m.starts) == 2 and m.starts[1][1]["night"] == "2026-12-13"
          and schedule.notes("early-a")["status"] == "recording")
    m.t = n13["end"] - schedule.MIN_LEFT_S + 10
    m.ends(outcome="the end of the input of the camera")
    check("ended by itself in the last minutes of the night: the evening is done", sc.step() == "again"
          and schedule.notes("early-a")["history"]["2026-12-13"]["done"] is True)
    # the runner of a version before says nothing of how the night finished: as before, done
    m = Machine()
    sc = program("early-b", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 1800
    m.ends(outcome="the end of the input of the camera", by=None)
    check("a runner that does not say how the night finished: done, as before", sc.step() == "again"
          and schedule.notes("early-b")["history"]["2026-12-13"]["done"] is True and len(m.starts) == 1)
    # a driver that ends by itself ten minutes after each start, all night long
    m = Machine()
    sc = program("early-c", m, first="2026-12-13")
    m.t, looks = n13["start"] + 1, 0
    while m.t < n13["end"] + 600 and looks < 5000:
        d = sc.step()
        looks += 1
        if d == "again":
            sc, d = schedule.Scheduler("early-c", m, m.now), 1.0
        if m.rec:
            m.t += 600
            m.ends(outcome="the end of the input of the camera")
        else:
            m.t += d
    e = schedule.notes("early-c")["history"]["2026-12-13"]
    gaps = [b[0] - a[0] for a, b in zip(m.starts, m.starts[1:])]
    check("a driver that ends by itself after each start: tried all night long, never closer than RETRY_S, then the evening is said "
          "not recorded to its end, and why", 20 < len(m.starts) < 70 and min(gaps) >= schedule.RETRY_S + 600 and e["done"]
          and e["outcome"] == "failed" and "by itself" in e["detail"], (len(m.starts), gaps[:3], gaps[-3:], e))
    check("... and the schedule goes on to the next evening", schedule.notes("early-c")["next"]["date"] == "2026-12-14")
    # the scheduler is not there when the driver ends, and comes back after dawn
    m = Machine()
    sc = program("early-d", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 1800
    m.ends(outcome="the end of the input of the camera")
    m.t = n13["end"] + 3600
    sc = schedule.Scheduler("early-d", m, m.now)
    d = sc.step()
    if d == "again":
        sc = schedule.Scheduler("early-d", m, m.now)
        sc.step()
    e = schedule.notes("early-d")["history"]["2026-12-13"]
    check("the driver ended by itself in the evening and the scheduler comes back after dawn: the evening is not said recorded",
          e["done"] and e["outcome"] == "failed" and "by itself" in e["detail"] and nightrun.iso(n13["start"] + 1801) in e["detail"]
          and len(m.starts) == 1, e)
    # the disk stayed full and the night stopped, as asked in Start: the evening is over, the next one is recorded
    m = Machine()
    sc = program("early-d2", m, first="2026-12-13", last="2026-12-14")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 1800
    m.ends(outcome="its disk was full", by="disk")
    sc.step()
    sc = schedule.Scheduler("early-d2", m, m.now)
    for _ in range(4):
        m.t += 600
        sc.step()
    e = schedule.notes("early-d2")["history"]["2026-12-13"]
    check("the night stopped for its full disk: the evening is over and says so, not tried again", e["done"] is True and e["outcome"] == "disk full"
          and e["detail"] == "its disk was full" and len(m.starts) == 1, e)
    pr = schedule.problems({"runner": "early-d2", "camera_name": "cam", "active": True, "scheduler_alive": True, "status": "waiting", "history": [dict(e, date="2026-12-13")]}, m.t)
    check("... and the schedule warns of it for a day", [x[0] for x in pr] == ["warn"] and "not recorded to its end: its disk was full" in pr[0][1], pr)
    m.t = twilight.night(dt.date(2026, 12, 14), 48.85, 2.35)["start"] + 1
    sc.step()
    check("... and the next evening is recorded", len(m.starts) == 2 and m.starts[1][1]["night"] == "2026-12-14", m.starts)
    # the driver ends four minutes before dawn, FMDT three minutes after it: judged by when the driver ended
    m = Machine()
    sc = program("early-e", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t = n13["end"] - 240
    m.ends(outcome="the end of the input of the camera")
    m.t = n13["end"] - 60
    sc.step()
    e = schedule.notes("early-e")["history"]["2026-12-13"]
    check("ended by itself more than MIN_LEFT_S before dawn, seen later: early, by the time the driver ended", not e.get("done")
          and e["last_outcome"] == "ended early", e)
    # Stop night asked while the night ends by itself (the driver at the end of its input, or a failure)
    for rid, how in (("early-f", ("finished", "the end of the input of the camera")), ("early-g", ("failed", "the camera driver failed (exit code 2)"))):
        m = Machine()
        sc = program(rid, m, first="2026-12-13")
        m.t = n13["start"] + 1
        sc.step()
        m.t += 1800
        m.stops.add("plan1")
        m.ends(*how)
        d = sc.step()
        e = schedule.notes(rid)["history"]["2026-12-13"]
        check("Stop night asked while the night ended by itself (%s): the evening is done, not tried again" % how[0], d == "again"
              and e["done"] is True and e["outcome"] == how[0] and "Stop night" in e["detail"] and not e.get("retry_at"), e)
        sc = schedule.Scheduler(rid, m, m.now)
        m.t += schedule.RETRY_LONG_S + 60
        sc.step()
        check("... and the next evening is the one waited for", len(m.starts) == 1 and schedule.notes(rid)["next"]["date"] == "2026-12-14")
    # Stop night noted, then its runner is gone without an outcome and nothing starts it again
    m = Machine()
    sc = program("early-i", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 1800
    m.stops.add("plan1")
    m.rec = False   # (its run.json still says running)
    for _ in range(schedule.RESUME_WAIT_S // 30 + 2):
        m.t += 30
        d = sc.step()
        if d == "again":
            sc = schedule.Scheduler("early-i", m, m.now)
    e = schedule.notes("early-i")["history"]["2026-12-13"]
    check("Stop night was asked and the runner is gone without saying how: the evening is done, not tried again", e["done"] is True
          and e["outcome"] == "interrupted" and e.get("stopped") is True and len(m.starts) == 1, e)
    # a schedule made again after a night that ended early: its night starts afresh
    m = Machine()
    sc = program("early-h", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 1800
    m.ends(outcome="the end of the input of the camera")
    sc.step()
    nightrun.write_json(schedule.paths("early-h")[0], dict(schedule.read("early-h"), schedule_id="again"))
    sc = schedule.Scheduler("early-h", m, m.now)
    m.t += 30
    sc.step()
    check("the schedule is made again while a night that ended early waits for its next try: the new one starts its night at once",
          len(m.starts) == 2 and m.starts[1][2]["schedule"]["id"] == "again" and schedule.notes("early-h")["status"] == "recording")


def test_clock():
    """A clock that is not synchronized: the nights wait for it, unless the schedule was made to start all the same
    (then it is said); never when it said a time before the last one it was synchronized at."""
    n13 = twilight.night(dt.date(2026, 12, 13), 48.85, 2.35)

    def said(rid, t):
        nt = schedule.notes(rid)
        return schedule.problems({"runner": rid, "camera_name": "cam", "active": True, "scheduler_alive": True, "status": nt.get("status"),
                                  "waiting": nt.get("waiting"), "error": nt.get("error"), "clock": nt.get("clock"), "history": []}, t)
    # never synchronized, a schedule made without "Start even if the clock is not synchronized": no night (its runner
    # would refuse it), said as a schedule that waits, then as an error once the machine has been up for long
    m = Machine()
    m.sync, m.clock = False, False
    sc = program("clk-a", m, first="2026-12-13")
    m.t = n13["start"] + 1
    d = sc.step()
    pr = said("clk-a", m.t)
    check("not synchronized, the machine just started: waits for the clock, said as a schedule that waits", d == schedule.TICK_S and not m.starts
          and "clock of the machine" in schedule.notes("clk-a")["waiting"] and [(x[0], x[2]) for x in pr] == [("warn", "sched-wait|@clk-a")], pr)
    m.clock = True   # up for more than CLOCK_WAIT_S
    for _ in range(30):
        m.t += 30
        sc.step()
    pr = said("clk-a", m.t)
    check("... still not, long after: no night starts, said as an error, once", not m.starts and len(pr) == 1 and pr[0][0] == "error"
          and "Start even if the clock is not synchronized" in pr[0][1] and "choose Manual as the time source" in pr[0][1]
          and pr[0][2] == "sched-clock|@clk-a"
          and schedule.notes("clk-a")["clock"] == {"synchronized": False, "at": None, "wrong": False, "long": True, "sid": "id-clk-a", "why": None}, pr)
    m.sync = True   # the GPS gets its fix in the middle of the night
    m.t += schedule.CLOCK_ASK_S + 1
    sc.step()
    check("the clock gets synchronized in the middle of the night: the night starts then, nothing is said any more", len(m.starts) == 1
          and m.starts[0][2]["schedule"]["clock_synchronized"] is True and said("clk-a", m.t) == [])
    # the same with a schedule made to start all the same
    m = Machine()
    m.sync, m.clock = False, False
    sc = program("clk-f", m, force=True, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    check("made to start all the same, the machine just started: chrony is given its time, the night waits", not m.starts
          and "clock of the machine" in schedule.notes("clk-f")["waiting"])
    m.clock = True
    m.t += 30
    sc.step()
    pr = said("clk-f", m.t)
    check("... then the night starts, its plan says the clock was not synchronized, and a warning says it as long as it lasts",
          len(m.starts) == 1 and m.starts[0][2]["schedule"]["clock_synchronized"] is False and m.starts[0][1]["force"] is True
          and [(x[0], x[2]) for x in pr] == [("warn", "sched-clock|@clk-f")] and "may be wrong" in pr[0][1], pr)
    m.sync = True
    m.t += schedule.CLOCK_ASK_S + 1
    sc.step()
    check("the clock gets synchronized while it records: noted, nothing said any more", schedule.notes("clk-f")["clock"]["synchronized"] is True
          and schedule.notes("clk-f")["clock"]["at"] == m.t and said("clk-f", m.t) == [])
    # a simulated camera, a machine without chrony: their runner starts whatever the clock, so does the schedule
    for rid, kw, checked in (("clk-s", {"simulated": True}, True), ("clk-n", {}, False)):
        m = Machine()
        m.sync, m.clock, m.checked = False, False, checked
        sc = program(rid, m, first="2026-12-13", **kw)
        m.t = n13["start"] + 1
        sc.step()
        waited = not m.starts and "clock of the machine" in schedule.notes(rid)["waiting"]
        m.clock = True
        m.t += 30
        sc.step()
        pr = said(rid, m.t)
        check("not synchronized, %s: waited for while the machine starts, then the night starts and a warning says it"
              % ("a simulated camera" if kw else "no chrony for the runner to ask"), waited and len(m.starts) == 1
              and [(x[0], x[2]) for x in pr] == [("warn", "sched-clock|@" + rid)], pr)
    # nothing can tell (no chrony, systemd silent): used, nothing said, and the night says it is not known
    m = Machine()
    m.sync = None
    sc = program("clk-b", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    check("nothing can tell whether the clock is synchronized: the night starts, nothing is said, its plan says not known",
          len(m.starts) == 1 and m.starts[0][2]["schedule"]["clock_synchronized"] is None and said("clk-b", m.t) == []
          and schedule.notes("clk-b")["clock"]["at"] is None)
    # synchronized, then the machine starts again from an old date (no clock of its own, no GPS fix, no Internet)
    for rid, force in (("clk-c", False), ("clk-g", True)):
        m = Machine()
        sc = program(rid, m, force=force)   # (no first evening: the night of any date would start)
        m.t = n13["start"] - 7200
        sc.step()
        good = m.t
        check("a synchronized clock: the time it was is noted", schedule.notes(rid)["clock"] == {"synchronized": True, "at": good, "wrong": False,
              "long": False, "sid": "id-" + rid, "why": None})
        m.t, m.sync = utc("2026-03-01 00:30:00"), False   # in the middle of a night of March
        sc = schedule.Scheduler(rid, m, m.now)
        d = sc.step()
        nt, pr = schedule.notes(rid), said(rid, m.t)
        check("the machine starts again nine months back, not synchronized: no night is started (force: %s)" % force, d == schedule.TICK_S
              and not m.starts and nt["status"] == "waiting" and "before the last one" in nt["waiting"] and nt["clock"]["wrong"] is True
              and nt["clock"]["at"] == good, nt)
        check("... said as an error, once (not as a schedule that waits)", len(pr) == 1 and pr[0][0] == "error" and "wrong" in pr[0][1]
              and nightrun.iso(good) in pr[0][1] and pr[0][2] == "sched-clock|@" + rid, pr)
        pr = schedule.problems(dict({"runner": rid, "active": True, "scheduler_alive": True, "history": []}, status=nt["status"],
                                    waiting=nt["waiting"], clock=dict(nt["clock"], long=False)), m.t)
        check("... but not while the machine starts (chrony has not had its time): a schedule that waits",
              [(x[0], x[2]) for x in pr] == [("warn", "sched-wait|@" + rid)], pr)
        w0, a0 = nt["updated"], m.asks
        for _ in range(40):
            m.t += 30
            sc.step()
        check("... it stays so, the clock is asked at each look, and nothing is written for it", not m.starts and schedule.notes(rid)["clock"]["wrong"] is True
              and m.asks - a0 == 40 and schedule.notes(rid)["updated"] == w0, (m.asks - a0,))
        m.t = good + 3600   # the clock goes past the time noted, still not synchronized: late by as long as the machine was off
        sc = schedule.Scheduler(rid, m, m.now)
        sc.step()
        check("... and even once it has gone past the last time it was synchronized", not m.starts and schedule.notes(rid)["clock"]["wrong"] is True
              and said(rid, m.t)[0][0] == "error")
    m.t, m.sync = n13["start"] + 10, True   # the GPS has its fix: the clock steps to the right time
    sc.step()
    check("the clock is synchronized again: the night of the evening starts", len(m.starts) == 1 and m.starts[0][1]["night"] == "2026-12-13"
          and schedule.notes("clk-g")["clock"] == {"synchronized": True, "at": m.t, "wrong": False, "long": False, "sid": "id-clk-g", "why": None}
          and said("clk-g", m.t) == [])
    # a time noted in the future (a GPS that gave a wrong date), then no source at all: the way out is a new schedule
    m = Machine()
    sc = program("clk-h", m, force=True, first="2026-12-13")
    m.t = utc("2031-01-01 12:00:00")
    sc.step()
    m.t, m.sync = n13["start"] + 5, False
    sc = schedule.Scheduler("clk-h", m, m.now)
    sc.step()
    check("the last synchronized time was noted years ahead: the clock is said wrong, nothing starts", not m.starts
          and schedule.notes("clk-h")["clock"]["wrong"] is True)
    nightrun.write_json(schedule.paths("clk-h")[0], dict(schedule.read("clk-h"), schedule_id="again"))
    sc.step()
    check("... the schedule made again does not inherit it: its night starts", len(m.starts) == 1 and schedule.notes("clk-h")["clock"]["wrong"] is False
          and schedule.notes("clk-h")["clock"]["sid"] == "again")
    # nothing can tell at the start of the machine (chrony not there yet), and the clock is back in time: not trusted
    m = Machine()
    sc = program("clk-i", m)
    m.t = n13["start"] - 7200
    sc.step()
    m.t, m.sync = utc("2026-03-01 00:30:00"), None
    sc = schedule.Scheduler("clk-i", m, m.now)
    sc.step()
    check("chrony installed and silent at the start of the machine, the clock back in time: wrong, no night", not m.starts
          and schedule.notes("clk-i")["clock"]["wrong"] is True)
    m.checked = False   # no chrony at all: its runner records whatever the clock, the schedule does as it does
    sc.step()
    check("... without chrony for the runner to ask, the clock is not said wrong: the night starts, as its runner would",
          len(m.starts) == 1 and schedule.notes("clk-i")["clock"]["wrong"] is False)
    # not synchronized and a little behind (less than CLOCK_BACK_S): not wrong; a synchronized clock that steps back is right
    m = Machine()
    sc = program("clk-d", m, first="2026-12-13")
    m.t = n13["start"] - 7200
    sc.step()
    m.t, m.sync = m.t - schedule.CLOCK_BACK_S + 5, False
    sc = schedule.Scheduler("clk-d", m, m.now)
    sc.step()
    check("not synchronized and a little before the last time it was: not said wrong", schedule.notes("clk-d")["clock"]["wrong"] is False)
    m.t, m.sync = m.t - 86400, True
    sc = schedule.Scheduler("clk-d", m, m.now)
    sc.step()
    check("a synchronized clock that steps back a day is believed: its time is the one noted", schedule.notes("clk-d")["clock"]["at"] == m.t
          and schedule.notes("clk-d")["clock"]["wrong"] is False)
    # the clock is set while the scheduler asks it: nothing is decided with the time read before
    m = Machine()
    sc = program("clk-j", m, first="2026-12-13", last="2026-12-14")
    m.t, m.step_to = utc("2027-03-01 12:00:00"), n13["start"] - 3600   # wrong, far ahead; chrony steps it during the look
    d = sc.step()
    check("the clock is stepped back while it is asked: the schedule is not ended with the time read before, the look is made again",
          d == 1.0 and m.disabled == 0 and schedule.active("clk-j") and schedule.notes("clk-j").get("status") != "ended")
    sc.step()
    check("... and the next look sees the night to come", schedule.notes("clk-j")["next"]["date"] == "2026-12-13")
    check("... the time noted for the synchronized clock is the one after the step", schedule.notes("clk-j")["clock"]["at"] == n13["start"] - 3600,
          schedule.notes("clk-j")["clock"])
    # the clock is asked sparingly, and its time noted not more than every CLOCK_NOTE_S
    m = Machine()
    sc = program("clk-e", m, force=True, first="2026-12-13")
    m.t = utc("2026-12-13 08:00:00")
    sc.step()
    at0, a0, written = schedule.notes("clk-e")["clock"]["at"], m.asks, set()
    for _ in range(100):   # 50 minutes of looks
        m.t += 30
        sc.step()
        written.add(schedule.notes("clk-e")["updated"])
    at1 = schedule.notes("clk-e")["clock"]["at"]
    check("a synchronized clock is asked every CLOCK_S, and its time noted every CLOCK_NOTE_S, not at each look",
          m.asks - a0 == 3000 // schedule.CLOCK_S and len(written) <= 3000 // schedule.CLOCK_NOTE_S + 1 and at0 < at1 <= m.t
          and m.t - at1 < schedule.CLOCK_NOTE_S + schedule.CLOCK_S, (m.asks - a0, len(written), m.t - at1))
    m.sync, a0 = False, m.asks
    for _ in range(100):
        m.t += 30
        sc.step()
    check("one that is not synchronized any more: seen at the next ask, then asked every CLOCK_ASK_S",
          (3000 - schedule.CLOCK_S) // schedule.CLOCK_ASK_S <= m.asks - a0 <= 3000 // schedule.CLOCK_ASK_S + 1
          and schedule.notes("clk-e")["clock"]["synchronized"] is False, (m.asks - a0,))
    # garbage in the notes
    n = schedule.notes("clk-e")
    for junk in ({"synchronized": "yes", "at": "soon", "wrong": 1, "sid": "id-clk-e"}, {"synchronized": False, "at": 1e300, "wrong": True, "sid": "id-clk-e"},
                 {"at": float("inf"), "wrong": True, "sid": "id-clk-e"}, {"at": True, "wrong": True, "sid": "id-clk-e"}, "broken", 7, None):
        nightrun.write_json(schedule.paths("clk-e")[1], dict(n, clock=junk))
        sc = schedule.Scheduler("clk-e", m, m.now)
        ok = sc.step() and schedule.notes("clk-e")["clock"] == {   # (a time that means nothing is read as none; "wrong" stays, as noted)
            "synchronized": False, "at": None, "wrong": isinstance(junk, dict) and junk.get("wrong") is True, "long": True, "sid": "id-clk-e", "why": None}
        v = {"runner": "x", "active": True, "scheduler_alive": True, "status": "waiting", "waiting": None, "clock": junk, "history": []}
        check("notes of the clock that say anything (%r): read as none, and no alert fails on them" % (junk,),
              ok and all(x[0] in ("warn", "error") for x in schedule.problems(v, m.t)))
    # the night of the schedule is resumed after a power cut, on a machine that never had a synchronized clock (a
    # schedule made to start all the same): its runner sees the clock before the last time the night wrote
    m = Machine()
    m.sync = False
    sc = program("clk-k", m, force=True, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    check("never synchronized, made to start all the same: the night starts", len(m.starts) == 1 and schedule.notes("clk-k")["clock"]["at"] is None)
    m.t = utc("2026-03-01 00:30:00")   # the power is cut, the machine starts again from an old date; the runner resumes and waits
    m.state = dict(m.state, status="starting", clock_behind=True, waiting="the clock to be synchronized (chrony)")
    sc = schedule.Scheduler("clk-k", m, m.now)
    sc.step()
    nt, pr = schedule.notes("clk-k"), said("clk-k", m.t)
    check("its runner says the clock went back in time: noted wrong, without a last synchronized time", nt["status"] == "recording"
          and nt["clock"] == {"synchronized": False, "at": None, "wrong": True, "long": True, "sid": "id-clk-k", "why": None}, nt["clock"])
    check("... said as an error (not as nights recorded all the same)", len(pr) == 1 and pr[0][0] == "error" and "its night wrote" in pr[0][1]
          and "resumes" in pr[0][1] and pr[0][2] == "sched-clock|@clk-k", pr)
    m.stops.add("plan1")   # Stop night, while it waits
    m.ends(outcome="stopped from Campaign")
    m.state.pop("clock_behind")
    d = sc.step()
    sc = schedule.Scheduler("clk-k", m, m.now)
    for _ in range(3):
        m.t += 30
        sc.step()
    nt = schedule.notes("clk-k")
    check("the night is stopped: the clock stays wrong for the nights after it, none starts", len(m.starts) == 1 and nt["clock"]["wrong"] is True
          and "its night wrote" in nt["waiting"] and said("clk-k", m.t)[0][0] == "error", nt)
    m.t, m.sync = utc("2026-12-14 20:00:00"), True
    sc.step()
    check("... until the clock is synchronized: the night of the evening starts", len(m.starts) == 2 and m.starts[1][1]["night"] == "2026-12-14"
          and schedule.notes("clk-k")["clock"]["wrong"] is False)
    # the way out: the clock is set by hand, the night that waits is stopped, the schedule made again. What the night
    # of the schedule before says of the clock is not for the new one, whenever it is made
    for rid, when_made in (("clk-t", "while the night waits"), ("clk-u", "once the night is stopped, not closed by the scheduler of before")):
        m = Machine()
        m.sync = False
        sc = program(rid, m, force=True, first="2026-12-13")
        m.t = n13["start"] + 1
        sc.step()
        m.state = dict(m.state, status="starting", clock_behind=True, waiting="the clock to be synchronized (chrony)")
        m.t += 600
        sc.step()
        was = schedule.notes(rid)["clock"]["wrong"]
        if "stopped" in when_made:
            m.ends(outcome="stopped from Campaign")   # (clock_behind stays in its run.json)
        nightrun.write_json(schedule.paths(rid)[0], dict(schedule.read(rid), schedule_id="again"))
        sc = schedule.Scheduler(rid, m, m.now)
        for _ in range(3):
            m.t += 30
            if sc.step() == "again":
                sc = schedule.Scheduler(rid, m, m.now)
        ck = schedule.notes(rid)["clock"]
        check("the schedule is made again %s: the clock is not said wrong for the new one" % when_made, was is True and ck["wrong"] is False
              and ck["sid"] == "again", ck)
    # its runner is gone without saying how while it waited for a clock back in time: noted too
    m = Machine()
    m.sync = False
    sc = program("clk-v", m, force=True, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.rec, m.state = False, dict(m.state, status="starting", clock_behind=True)
    for _ in range(schedule.RESUME_WAIT_S // 30 + 2):
        m.t += 30
        if sc.step() == "again":
            sc = schedule.Scheduler("clk-v", m, m.now)
    check("the runner of a night that waited for a clock back in time is gone without saying how: the clock is noted wrong",
          schedule.notes("clk-v")["clock"]["wrong"] is True and len(m.starts) == 1, schedule.notes("clk-v")["clock"])
    # the night waited for a clock back in time until its end by that clock: closed, and the clock noted wrong
    m = Machine()
    m.sync = False
    sc = program("clk-w", m, force=True, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t = n13["end"] + 5
    m.ends(outcome="its end came while it waited to resume", by="time")
    m.state["clock_behind"] = True
    sc.step()
    nt = schedule.notes("clk-w")
    check("a night that waited for a clock back in time until its end: the evening is closed, the clock noted wrong for the next ones",
          nt["history"]["2026-12-13"]["done"] is True and nt["clock"]["wrong"] is True, nt["clock"])
    # the night ended (a failure) while it waited for the clock, and the scheduler was not there to see it wait
    m = Machine()
    m.sync = False
    sc = program("clk-l", m, force=True, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 600
    m.ends("failed", "the night could not resume: the disk of the night, still after 15 min")
    m.state["clock_behind"] = True
    sc.step()
    check("a night that ended while its clock was back in time: noted wrong too", schedule.notes("clk-l")["clock"]["wrong"] is True)
    # a schedule made before "simulated" was noted: what the last plan of its camera says
    for rid, last, want in (("clk-m", {"simulated": True}, 1), ("clk-o", {"simulated": False}, 0), ("clk-p", {}, 0)):
        m = Machine()
        m.sync, m.pl = False, last
        sc = program(rid, m, simulated=None, first="2026-12-13")
        m.t = n13["start"] + 1
        sc.step()
        check("a schedule of before, not synchronized, the last plan of its camera says %r: %s" % (last, "starts" if want else "waits"),
              len(m.starts) == want)
    # the failure of an earlier try is not said as one that goes on while the schedule waits for the clock
    m = Machine()
    sc = program("clk-q", m, first="2026-12-13")
    m.t, m.answer = n13["start"] + 1, (400, {"error": "no camera"})
    sc.step()
    had = schedule.notes("clk-q")["error"]
    m.sync, m.answer = False, None
    sc = schedule.Scheduler("clk-q", m, m.now)   # the machine starts again
    m.t += 30
    sc.step()
    pr = said("clk-q", m.t)
    check("a try failed, then the schedule waits for the clock: said as waiting for the clock, not as tried again", had == "no camera"
          and schedule.notes("clk-q")["error"] is None and [x[2] for x in pr] == ["sched-clock|@clk-q"], pr)
    # made to start all the same, never synchronized, its last evening recorded: the end of the schedule waits, said as that
    m = Machine()
    m.sync = False
    sc = program("clk-r", m, force=True, first="2026-12-13", last="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t = n13["end"] + 1
    m.ends()
    d = sc.step()
    sc = schedule.Scheduler("clk-r", m, m.now)
    m.t += 60
    sc.step()
    nt, pr = schedule.notes("clk-r"), said("clk-r", m.t)
    check("the last night of a schedule made to start all the same, never synchronized: the end waits for the clock, said as a "
          "schedule that waits (not as nights that do not start)", nt["status"] == "waiting" and "before the schedule ends" in nt["waiting"]
          and [(x[0], x[2]) for x in pr] == [("warn", "sched-wait|@clk-r")] and "before the schedule ends" in pr[0][1], (nt.get("waiting"), pr))
    # what is said, case by case
    v = {"runner": "x", "active": True, "scheduler_alive": True, "status": "waiting", "history": []}
    pr = schedule.problems(dict(v, status="recording", waiting=None, clock={"synchronized": False, "at": None, "wrong": True, "long": True}), 0)
    check("a night that waits for a clock back in time, at the start of the schedule: one error, that says what to do",
          [(x[0], x[2]) for x in pr] == [("error", "sched-clock|@x")] and "recorded all the same" not in pr[0][1]
          and "stop the night that waits, then choose Manual as the time source and set the time" in pr[0][1], pr)
    pr = schedule.problems(dict(v, status="recording", waiting=None, night_waits=True, night_clock_wrong=True,
                                clock={"synchronized": False, "at": None, "wrong": True, "long": True}), 0)
    check("... once the night says it itself (an error of the night), the schedule does not say it twice", pr == [], pr)
    free = {"synchronized": False, "at": None, "wrong": False, "long": True}
    pr = schedule.problems(dict(v, status="recording", waiting=None, clock=free), 0)
    pr2 = schedule.problems(dict(v, status="recording", waiting=None, clock=free, night_waits=True), 0)
    check("a night recorded by a clock not synchronized: said; not while that night still waits before recording",
          [x[2] for x in pr] == ["sched-clock|@x"] and "recorded all the same" in pr[0][1] and pr2 == [], (pr, pr2))
    # what Monitor says of a night that waits to resume (the alerts of a night, status.py)
    from meteorlink.campaign import status

    class View(dict):
        def __missing__(self, k): return None
    for scheduled, wrong, want in ((False, True, ("error", "night-clock@cam-x")), (True, True, ("error", "night-clock@cam-x")),
                                   (False, False, ("warn", "night-waiting@cam-x")), (True, False, ("warn", "night-waiting@cam-x"))):
        got = []
        night = View(running=True, runner="cam-x", camera_name="cam", status="starting", clock_wrong=wrong, scheduled=scheduled, events=[],
                     waiting="the clock to be synchronized (chrony)")
        status.camera_alerts(m.t, View(night=night, acq=View(), disk=View(), _procs=View(run_night=True), _run=View(), _plan=View()), False,
                             lambda level, msg, key=None: got.append((level, key, msg)))
        mine = [g for g in got if g[1].startswith("night-")]
        check("a night that waits for the clock (said wrong: %s, of a schedule: %s): %s" % (wrong, scheduled, want[1]),
              [g[:2] for g in mine] == [want] and (not wrong or ("choose Manual as the time source and set the time" in mine[0][2]
                                                                and ("its schedule starts the night of this evening again" in mine[0][2]) is scheduled
                                                                and ("and start the night again" in mine[0][2]) is not scheduled)), got)
    def said_of(acq=None, **night):   # a full disk: the recording is paused, then the night stopped for it
        got = []
        status.camera_alerts(m.t, View(night=View(night, runner="cam-x", camera_name="cam", events=[], fmdt_enabled=True), acq=View(acq or {}), disk=View(),
                                       _procs=View(run_night=True, acq=True), _run=View(), _plan=View()), False, lambda level, msg, key=None: got.append((level, key, msg)))
        return got
    line = {"raw_paused": True, "raw_disabled": True, "gaps": 0, "overflow": 0, "pool_free": 10, "pool": 10, "fmdt": "on"}
    acq = {"last": line, "age_s": 1, "gaps_5min": 0, "overflow_5min": 0, "err_5min": 0, "dropped_5min": 0}
    for at in (None, "2026-12-14T02:31:40Z"):
        g = [x for x in said_of(acq, running=True, status="running", disk_full_at=at) if x[1] == "rawpaused@cam-x"]
        check("the recording is paused: %s" % ("the alert says when the night stops" if at else "the usual alert"), len(g) == 1 and g[0][0] == "error"
              and ("by 02:31 UTC, the night stops" in g[0][2]) is bool(at), g)
    g = said_of(running=False, status="finished", ended_by="disk", error="its disk was full", error_id="cam-x/disk-1")
    check("the night stopped for its full disk: an error until it is acknowledged, as a failure", [x[:2] for x in g] == [("error", "night-failed|cam-x/disk-1")]
          and "THE NIGHT STOPPED: its disk was full" in g[0][2], g)
    check("... a night that finished otherwise: none", said_of(running=False, status="finished", ended_by="time", error=None, error_id=None) == [])
    wrong = {"synchronized": False, "at": 1.8e9, "wrong": True, "long": True}
    pr = schedule.problems(dict(v, waiting="no position: the GPS has no fix and none is typed (Machine > Site)", clock=wrong), 0)
    check("a clock that is wrong and no position: both are said", sorted(x[2] for x in pr) == ["sched-clock|@x", "sched-wait|@x"], pr)
    pr = schedule.problems(dict(v, waiting="no position", clock={"synchronized": False, "at": None, "wrong": False, "long": True}), 0)
    check("no position and a clock not synchronized: the schedule waits for the position, said alone", [x[2] for x in pr] == ["sched-wait|@x"], pr)
    pr = schedule.problems(dict(v, waiting="the next try of this night", error="no camera", clock={"synchronized": False, "wrong": False, "long": True}), 0)
    check("a night that does not start and a clock not synchronized: both are said", sorted(x[2] for x in pr) == ["sched-clock|@x", "sched-try|@x"], pr)
    # what the real machine answers
    from meteorlink.campaign import checks
    real = checks.check_clock
    try:
        got = []
        for c in ({"ok": True, "available": True, "installed": True}, {"ok": False, "available": True, "installed": True, "system_sync": None},
                  {"ok": False, "available": False, "installed": True, "system_sync": True},   # chrony installed, and silent
                  {"ok": False, "available": False, "installed": False, "system_sync": True},
                  {"ok": False, "available": False, "installed": False, "system_sync": False},
                  {"ok": False, "available": False, "installed": False, "system_sync": None}):
            checks.check_clock = lambda c=c: c
            got.append(schedule.Deps("x").clock_sync())
        check("chrony says synchronized or not (silent: not); without chrony, what systemd says; else not known",
              got == [True, False, False, True, False, None], got)
    finally:
        checks.check_clock = real
    check("how long the machine has been up is read (or taken for long where nothing says)", schedule.Deps("x").up_long() in (True, False))
    import shutil
    check("the runner checks the clock where chronyc is", schedule.Deps("x").clock_checked() is (shutil.which("chronyc") is not None))


def test_manual_clock():
    """Manual time source: a clock set by hand that can be trusted is a clock that is synchronized; one that cannot
    (never set, lost after a power cut) keeps the nights from starting, at once and with what to do. A setting of
    the clock (it needs the night stopped, and may move the clock by days) opens again the evenings the clock of
    before gave for done."""
    n13, n14 = twilight.night(dt.date(2026, 12, 13), 48.85, 2.35), twilight.night(dt.date(2026, 12, 14), 48.85, 2.35)
    never = "the clock is in manual mode and was never set: set the time (Machine tab, Time)"
    back = "the clock went back in time: it says 2025-03-01 and the clock said 2026-12-13 before: set the time (Machine tab, Time)"

    def said(rid, t):
        nt = schedule.notes(rid)
        return schedule.problems({"runner": rid, "camera_name": "cam", "active": True, "scheduler_alive": True, "status": nt.get("status"),
                                  "waiting": nt.get("waiting"), "error": nt.get("error"), "clock": nt.get("clock"), "history": []}, t)
    # never set, the machine just started: nothing is waited for (no source will set this clock), said at once
    m = Machine()
    m.sync, m.hand, m.clock = False, never, False
    sc = program("man-a", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    nt, pr = schedule.notes("man-a"), said("man-a", m.t)
    check("manual, never set: no night starts, the schedule waits for the clock to be set and says why", not m.starts
          and nt["waiting"] == "the clock of the machine to be set by hand: " + never and nt["clock"] == {
              "synchronized": False, "at": None, "wrong": False, "long": True, "sid": "id-man-a", "why": never}, nt)
    check("... an error at once, with what to do, and that the nights come back by themselves", [(x[0], x[2]) for x in pr] == [("error", "sched-clock|@man-a")]
          and "no night starts until the clock of the machine is set" in pr[0][1] and "Machine tab, Time" in pr[0][1]
          and "start again by themselves" in pr[0][1] and "Start even if" not in pr[0][1], pr)
    asks = m.asks
    m.t += 30
    m.sync, m.hand, m.set_at = True, None, m.t   # the operator sets the clock
    sc.step()
    check("the clock is set: asked at once (not minutes later), the night of the evening starts, nothing is said any more", m.asks == asks + 1
          and len(m.starts) == 1 and m.starts[0][1]["night"] == "2026-12-13" and m.starts[0][2]["schedule"]["clock_synchronized"] is True
          and said("man-a", m.t) == [] and schedule.notes("man-a")["clock"]["why"] is None, (m.asks, asks, m.starts))
    # made to start all the same: at once too, and said as a night by a clock that cannot be trusted
    m = Machine()
    m.sync, m.hand, m.clock = False, never, False
    sc = program("man-f", m, force=True, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    pr = said("man-f", m.t)
    check("made to start all the same: the night starts at once (chrony is not given ten minutes it has no use for), and it is said",
          len(m.starts) == 1 and m.starts[0][1]["force"] is True and m.starts[0][2]["schedule"]["clock_synchronized"] is False
          and [(x[0], x[2]) for x in pr] == [("warn", "sched-clock|@man-f")] and "set by hand and cannot be trusted" in pr[0][1]
          and "recorded all the same" in pr[0][1], pr)
    # the night is stopped to set the clock (it cannot be set during a night): started again once the clock is set
    m = Machine()
    m.set_at = 1000.0   # (a setting of before: the first look notes it, and does nothing of it)
    sc = program("man-s", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 3600
    m.stops.add(m.state["plan_id"])
    m.ends("finished", "stopped from Campaign")
    for _ in range(4):
        sc.step()
        m.t += 30
    e = schedule.notes("man-s")["history"]["2026-12-13"]
    check("a night stopped from Campaign: done for this evening, not started again (as before)", len(m.starts) == 1 and e["done"] is True
          and schedule.notes("man-s")["clock_set"] == 1000.0, e)
    m.set_at = m.t   # the clock is set by hand
    sc.step()
    e = schedule.notes("man-s")["history"]["2026-12-13"]
    check("... the clock is set by hand: the night of this evening is started again", len(m.starts) == 2 and m.starts[1][1]["night"] == "2026-12-13"
          and e["done"] is False and e.get("reopened") and schedule.notes("man-s")["clock_set"] == m.set_at, e)
    m.t = n13["end"] + 1
    m.ends()
    sc.step()
    m.t += 30
    sc.step()
    check("... and is done once it ends at its end: a setting opens an evening once", len(m.starts) == 2 and schedule.notes("man-s")["history"]["2026-12-13"]["done"] is True)
    m.set_at = m.t   # set again in the morning: the night is over
    sc.step()
    check("a setting when the night of the evening is over opens nothing", len(m.starts) == 2 and schedule.notes("man-s")["history"]["2026-12-13"]["done"] is True
          and schedule.notes("man-s")["clock_set"] == m.set_at)
    # the notes do not say which setting was seen (they could not be written): what the scheduler saw stands
    m = Machine()
    m.set_at = 1000.0
    sc = program("man-w", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 3600
    m.stops.add(m.state["plan_id"])
    m.ends("finished", "stopped from Campaign")
    sc.step()
    m.t += 30
    nt = schedule.notes("man-w")
    del nt["clock_set"]
    nightrun.write_json(sc.nfile, nt)
    m.set_at = m.t
    sc.step()
    check("a setting is seen although the notes do not hold the one of before", len(m.starts) == 2 and m.starts[1][1]["night"] == "2026-12-13", m.starts)
    # the last evening of a schedule, the manual time source: its night is stopped to set the clock. The schedule does
    # not end before that night is over, so that the setting starts it again
    for manual in (True, False):
        m = Machine()
        m.set_at, m.manual = 1000.0, manual
        sc = program("man-l%d" % manual, m, first="2026-12-13", last="2026-12-13")
        m.t = n13["start"] + 1
        sc.step()
        m.t += 3600
        m.stops.add(m.state["plan_id"])
        m.ends("finished", "stopped from Campaign")
        for _ in range(3):
            d = sc.step()
            m.t += 30
        nt = schedule.notes("man-l%d" % manual)
        if not manual:
            check("the night of the last evening is stopped, a source is followed: the schedule ends, as before", d is None and nt["status"] == "ended"
                  and m.disabled >= 1 and len(m.starts) == 1, (d, nt["status"], m.disabled))   # (asked again at each look after its end)
            continue
        check("the night of the last evening is stopped, manual time source: the schedule stays until that night is over, and says why",
              d is not None and nt["status"] == "waiting" and nt["waiting"] == schedule.STOPPED_WAIT and m.disabled == 0 and len(m.starts) == 1
              and nt["history"]["2026-12-13"]["ended_by"] == "stop" and nt["history"]["2026-12-13"]["ended_at"] is not None, (d, nt))
        check("... which is no alert", said("man-l1", m.t) == [], said("man-l1", m.t))
        m.set_at = m.t
        sc.step()
        e = schedule.notes("man-l1")["history"]["2026-12-13"]
        check("... the clock is set by hand: the night of the last evening starts again", len(m.starts) == 2 and m.starts[1][1]["night"] == "2026-12-13", m.starts)
        check("... how the night of before ended says nothing of this one", e["ended_by"] is None and e["ended_at"] is None and e["plan_id"] == "plan2", e)
        m.t += 600
        m.stops.add(m.state["plan_id"])
        m.ends("finished", "stopped from Campaign")
        for _ in range(3):
            sc.step()
            m.t += 30
        m.t = n13["end"] - 60
        d = sc.step()
        check("... stopped again, and never set: the schedule ends once that night is over", d is None and schedule.notes("man-l1")["status"] == "ended"
              and len(m.starts) == 2 and m.disabled == 1, (d, schedule.notes("man-l1")["status"]))
    # the end of a night was moved from Monitor and the night ended at it: recorded as long as asked, a setting of the
    # clock does not start it again
    m = Machine()
    m.set_at, m.manual = 1000.0, True
    sc = program("man-e", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 7200
    m.ends()   # (its end time: the one moved from Monitor)
    sc.step()
    m.t += 1800
    m.set_at = m.t
    sc.step()
    e = schedule.notes("man-e")["history"]["2026-12-13"]
    check("a night that ended at its end, moved earlier from Monitor: a setting of the clock does not start it again", len(m.starts) == 1
          and e["done"] is True and e["ended_by"] == "time" and not e.get("reopened"), e)
    # ... a night of that evening the notes do not know runs (started by a scheduler that was killed): adopted, and how
    # the night of before ended says nothing of it
    m.rec, m.state, m.pl = True, {"plan_id": "planX", "status": "running"}, dict(m.pl, plan_id="planX")
    sc.step()
    e = schedule.notes("man-e")["history"]["2026-12-13"]
    check("a night adopted for an evening that had ended: how the night of before ended is forgotten", e["plan_id"] == "planX" and e["done"] is False
          and e["ended_by"] is None and e["ended_at"] is None, e)
    # a note of the clock that cannot be read for a moment: the night that was stopped is not started again for it
    m = Machine()
    m.set_at, m.manual = 1000.0, True
    sc = program("man-u", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 3600
    m.stops.add(m.state["plan_id"])
    m.ends("finished", "stopped from Campaign")
    for at in (1000.0, False, False, 1000.0, 1000.0):   # (False: the note cannot be read now)
        m.set_at = at
        sc.step()
        m.t += 30
    nt = schedule.notes("man-u")
    check("a note of the clock that cannot be read for a moment is no setting: the night that was stopped stays so", len(m.starts) == 1
          and nt["clock_set"] == 1000.0 and nt["history"]["2026-12-13"]["done"] is True and not nt["history"]["2026-12-13"].get("reopened"), (m.starts, nt))
    m.set_at = None   # the note is damaged: no note, the clock is to be set
    sc.step()
    m.t += 30
    m.set_at = m.t
    sc.step()
    check("... a note that is damaged is no note, and the setting that follows is a new one", len(m.starts) == 2, m.starts)
    # an evening that is not one of the schedule (recorded by a schedule of before) is not opened again
    m = Machine()
    m.set_at, m.manual = 1000.0, True
    sc = program("man-o", m, first="2026-12-14")
    nt = schedule.notes("man-o")
    nt["history"]["2026-12-13"] = {"done": True, "outcome": "finished", "end": n13["end"], "sid": "id-before", "started": n13["start"]}
    nightrun.write_json(sc.nfile, nt)
    m.t = n13["start"] + 3600
    sc.step()
    m.t += 30
    m.set_at = m.t
    sc.step()
    e = schedule.notes("man-o")["history"]["2026-12-13"]
    check("an evening that is not one of the schedule is left as it is by a setting of the clock", e["done"] is True and e["outcome"] == "finished"
          and not e.get("reopened") and not m.starts and schedule.notes("man-o")["clock_set"] == m.set_at, e)
    # a night of this evening was stopped under a schedule of before; the schedule of now opens the evening again after
    # a setting, and its first try fails: the night of before, accounted for already, is not taken for this one
    m = Machine()
    m.set_at, m.manual = 1000.0, True
    sc = program("man-c", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 3600
    m.stops.add(m.state["plan_id"])
    m.ends("finished", "stopped from Campaign")
    sc.step()
    sc.step()
    sfile = schedule.paths("man-c")[0]
    nightrun.write_json(sfile, dict(nightrun.read_json(sfile), schedule_id="id-again"))   # the schedule is made again
    m.t += 30
    m.set_at, m.answer = m.t, (500, {"error": "the disk is not there"})
    sc.step()
    e = schedule.notes("man-c")["history"]["2026-12-13"]
    check("the evening is open again for the schedule of now, its first try fails", len(m.starts) == 2 and e["sid"] == "id-again" and e["done"] is False
          and e.get("closed") == "plan1" and e["error"] == "the disk is not there", e)
    m.answer = None
    for _ in range(12):
        sc.step()
        m.t += 30
    e = schedule.notes("man-c")["history"]["2026-12-13"]
    check("... the night of before, accounted for already, is not taken for the night of this evening: tried again, and started", len(m.starts) == 3
          and e["plan_id"] == "plan2" and e["done"] is False and not e.get("outcome") and e.get("ended_by") is None, (m.starts, e))
    # the clock was set a day ahead: the night of "tomorrow" is recorded and done. Set right, that evening is not taken
    # for done when it comes, and the night of the real evening starts
    m = Machine()
    sc = program("man-d", m, first="2026-12-13")
    m.t = n14["start"] + 1   # (it is the evening of the 13th)
    sc.step()
    check("a clock a day ahead: the night of the day after starts", len(m.starts) == 1 and m.starts[0][1]["night"] == "2026-12-14", m.starts)
    m.t += 1800
    m.stops.add(m.state["plan_id"])
    m.ends("finished", "stopped from Campaign")
    sc.step()
    m.t = n13["start"] + 1900   # the operator stopped it and sets the clock right
    m.set_at = m.t
    sc.step()
    h = schedule.notes("man-d")["history"]
    check("the clock is set right: the night of the real evening starts, the evening noted a day ahead is open again", len(m.starts) == 2
          and m.starts[1][1]["night"] == "2026-12-13" and h["2026-12-14"]["done"] is False and h["2026-12-14"].get("reopened"), h)
    m.t = n13["end"] + 1
    m.ends()
    sc.step()
    m.t = n14["start"] + 1
    for _ in range(3):
        sc.step()
        m.t += 1
    check("... and its night starts when its evening comes", len(m.starts) == 3 and m.starts[2][1]["night"] == "2026-12-14", [x[1]["night"] for x in m.starts])
    # a power cut during a night, no battery for the clock: its runner ends it in error (the clock was lost), the clock
    # starts again from an old date. Nothing starts, said as an error; the night starts again once the clock is set
    m = Machine()
    sc = program("man-p", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    for _ in range(3):
        m.t += 30
        sc.step()
    m.ends("failed", "the night could not resume: " + back)
    m.state["clock_behind"] = True
    m.t, m.sync, m.hand, m.clock = utc("2025-03-01 00:00:10"), False, back, False
    for _ in range(4):
        sc.step()
        m.t += 30
    nt, pr = schedule.notes("man-p"), said("man-p", m.t)
    check("the clock was lost: no night starts, by a clock noted wrong; one error that says to set the time", len(m.starts) == 1
          and nt["clock"]["wrong"] is True and nt["clock"]["why"] == back and nt["waiting"] == "the clock of the machine to be set by hand: " + back
          and [(x[0], x[2]) for x in pr] == [("error", "sched-clock|@man-p")] and "went back in time" in pr[0][1], (nt.get("waiting"), nt.get("clock"), pr))
    m.t, m.sync, m.hand = n13["start"] + 7200, True, None
    m.set_at = m.t
    sc.step()
    nt = schedule.notes("man-p")
    check("the clock is set: the night of the evening starts again at once, the clock is not noted wrong any more", len(m.starts) == 2
          and m.starts[1][1]["night"] == "2026-12-13" and nt["clock"]["wrong"] is False and nt["clock"]["why"] is None and said("man-p", m.t) == [],
          (m.starts, nt.get("clock")))
    # the clock is behind the last time the night wrote although its note took it for good (a time restored at the
    # start of the machine): the runner ends the night and says the clock lost, for everybody (test_nightrun: the
    # machine of this test is told what everybody then reads). No night starts
    m = Machine()
    m.manual = True
    sc = program("man-b", m, first="2026-12-13")
    m.t = n13["start"] + 1
    sc.step()
    m.t += 600
    late = "the clock, set by hand, says a time before the last one this night wrote: it went back in time. Set the time (Machine tab, Time)"
    m.ends("failed", "the night could not resume: " + late)
    m.state["clock_behind"] = True
    m.sync, m.hand = False, late   # (what the runner said is what everybody reads of the clock from then on)
    for _ in range(25):
        sc.step()
        m.t += 30
    nt, pr = schedule.notes("man-b"), said("man-b", m.t)
    check("a clock the runner found behind and said lost: no new night is started by it, one error says to set the time", len(m.starts) == 1
          and nt["waiting"] == "the clock of the machine to be set by hand: " + late and [(x[0], x[2]) for x in pr] == [("error", "sched-clock|@man-b")],
          (m.starts, nt.get("waiting"), pr))
    # what the real machine answers
    from meteorlink.campaign import checks
    from meteorlink.machine import timesource
    real = checks.check_clock
    try:
        d, got = schedule.Deps("x"), []
        for c in ({"ok": False, "good": True, "by": "manual", "why": None, "chosen": "manual", "installed": True},
                  {"ok": False, "good": False, "by": None, "why": never, "chosen": "manual", "installed": True},
                  {"ok": False, "good": False, "by": None, "why": "not synchronized", "chosen": "gps", "installed": True},
                  {"ok": True, "good": True, "by": "chrony", "why": None, "chosen": "manual", "installed": True},
                  # chrony says synchronized of its own clock ('local' in chrony.conf) and the clock was never set: not good
                  {"ok": True, "good": False, "by": None, "why": never, "chosen": "manual", "installed": True},
                  {"ok": False, "good": None, "by": None, "why": "nothing says", "chosen": "none", "installed": False, "system_sync": None},
                  {"ok": False, "installed": False, "system_sync": True}, {"ok": True}, {"ok": False, "installed": True}):   # (a clock of before)
            checks.check_clock = lambda c=c: c
            got.append((d.clock_sync(), d.clock_why()))
        check("a clock set by hand that can be trusted is a clock that can be; one that cannot says why, in manual mode only",
              got == [(True, None), (False, never), (False, None), (True, None), (False, never), (None, None), (True, None), (True, None),
                      (False, None)], got)
        with mock.patch.object(schedule.shutil, "which", lambda name: None):
            got = []
            for mode in ("manual", "gps", OSError("no file")):
                def conf(mode=mode):
                    if isinstance(mode, Exception):
                        raise mode
                    return {"mode": mode}
                with mock.patch.object(timesource, "config", conf):
                    got.append(d.clock_checked())
        with mock.patch.object(schedule.shutil, "which", lambda name: "/usr/bin/" + name):
            got.append(d.clock_checked())
        check("the night runner checks the clock where chronyc is, and with the manual time source even without it", got == [True, False, False, True], got)
    finally:
        checks.check_clock = real
    with tempfile.TemporaryDirectory() as tmp:
        note, e = os.path.join(tmp, "manual_time.json"), {"at": 5000.0, "by": "typed", "moved_s": 1.0, "uncertainty_s": 0.5, "boot": "b"}
        with mock.patch.object(timesource, "NOTE", note):
            none = schedule.Deps("x").clock_set()
            timesource.write_note(timesource.new_setting({}, dict(e, by="chrony", at=4000.0)), note)
            chrony = schedule.Deps("x").clock_set()
            timesource.write_note(timesource.new_setting(timesource.read_note(note), e), note)
            hand = schedule.Deps("x").clock_set()
            timesource.write_note(timesource.new_setting(timesource.read_note(note), dict(e, by="chrony", at=6000.0)), note)
            check("the last setting by hand is read in the note of the clock: none, none (as chrony left it), the one by hand, still that one",
                  (none, chrony, hand, schedule.Deps("x").clock_set()) == (None, None, 5000.0, 5000.0), (none, chrony, hand))
            with open(note, "w") as f:
                f.write("{")
            check("... a note that is damaged is no note: never set", schedule.Deps("x").clock_set() is None)
            os.remove(note)
            os.mkdir(note)
            check("... a note that is there and cannot be read: not known", schedule.Deps("x").clock_set() is False)
            os.rmdir(note)


def test_linger():
    v = {"runner": "lin-a", "camera_name": "cam", "active": True, "scheduler_alive": True, "status": "waiting", "waiting": None, "history": []}
    pr = schedule.problems(dict(v, linger=False), 0)
    check("linger is off: said as long as the schedule goes on, with what to do", len(pr) == 1 and pr[0][0] == "warn"
          and "loginctl enable-linger" in pr[0][1] and pr[0][2] == "sched-linger|@lin-a", pr)
    check("... nothing when it is on, or when nothing says (no systemd)", schedule.problems(dict(v, linger=True), 0) == []
          and schedule.problems(dict(v, linger=None), 0) == [] and schedule.problems(v, 0) == [])
    check("... nor for a schedule that is over", schedule.problems(dict(v, linger=False, active=False), 0) == [])
    pr = schedule.problems(dict(v, linger=False, scheduler_alive=False, dead_s=200, created_t=0), 1000)
    check("... said too when its scheduler does not run (it may be why)", sorted(x[2] for x in pr) == ["sched-dead|@lin-a", "sched-linger|@lin-a"], pr)
    m = Machine()
    program("lin-a", m, first="2026-12-13")
    real, exists, asked = schedule.SYSTEMD, os.path.exists, []
    import pwd
    me = pwd.getpwuid(os.getuid()).pw_name

    class No:
        @staticmethod
        def get(): return False

    class Yes:
        @staticmethod
        def get(): return True
    try:
        schedule.SYSTEMD = No
        check("no systemd: linger is not known, and the view of the schedule says so", schedule.linger() is None and schedule.view("lin-a")["linger"] is None)
        schedule.SYSTEMD = Yes
        for there in (True, False):
            os.path.exists = lambda p, there=there: (asked.append(p), there)[1] if "linger" in p else exists(p)
            got = schedule.linger()
            check("with systemd: %s when the file systemd keeps for this user is %s" % (there, "there" if there else "not there"),
                  got is there and asked[-1] == "/var/lib/systemd/linger/" + me and schedule.view("lin-a")["linger"] is there, (got, asked[-1:]))
    finally:
        schedule.SYSTEMD, os.path.exists = real, exists


def test_view_of_a_night_that_waits():
    """What the view of a schedule says of its night: it waits before it records, for a clock that went back in time;
    not once that night is over."""
    from meteorlink.campaign import nightctl
    rid = "vw-a"
    program(rid, Machine(), first="2026-12-13")
    f = nightctl.files(rid)
    runner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        nightrun.write_json(f["plan"], {"plan_id": "p7", "camera_name": "cam"})
        nightrun.write_json(f["run"], {"plan_id": "p7", "status": "running", "pids": {"runner": runner.pid}})
        v = schedule.view(rid)
        check("a night that records: it does not wait", v["night_waits"] is False and v["night_clock_wrong"] is False, v)
        nightrun.write_json(f["run"], {"plan_id": "p7", "status": "starting", "waiting": "the clock to be synchronized (chrony)",
                                       "clock_wrong": True, "pids": {"runner": runner.pid}})
        v = schedule.view(rid)
        check("a night resumed that waits for a clock back in time: said by the view of its schedule", v["night_waits"] is True
              and v["night_clock_wrong"] is True, v)
    finally:
        runner.kill()
        runner.wait()
    v = schedule.view(rid)
    check("... not once its runner is gone, whatever its run.json still says", v["night_waits"] is False and v["night_clock_wrong"] is False, v)


def test_stop_while_it_ends():
    """Stop night asked while the runner ends the night by itself: noted without a signal, for the runner to read."""
    from meteorlink.campaign import nightctl
    rid = "stp-a"
    f = nightctl.files(rid)
    os.makedirs(os.path.dirname(f["run"]), exist_ok=True)
    runner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        nightrun.write_json(f["plan"], {"plan_id": "p9", "camera_name": "cam"})
        nightrun.write_json(f["run"], {"plan_id": "p9", "status": "stopping", "pids": {"runner": runner.pid}})
        pid = nightctl.stop(rid)
        time.sleep(0.3)
        st = nightrun.read_json(f["stop"], {}) or {}
        check("Stop night while the night ends by itself: noted for this plan, not forced, and the runner gets no signal",
              pid == runner.pid and st.get("plan_id") == "p9" and st.get("force") is False and runner.poll() is None, (pid, st, runner.poll()))
        check("... which the scheduler reads", schedule.Deps(rid).stop_asked("p9") is True and schedule.Deps(rid).stop_asked("other") is False
              and schedule.Deps(rid).stop_asked(None) is False)
    finally:
        runner.kill()
        runner.wait()


def test_no_night():
    m = Machine(TROMSO)
    sc = program("cam-i", m, first="2027-06-10", last="2027-06-12")
    m.t = utc("2027-06-10 18:00:00")
    check("Tromso in June, three evenings: no night, the schedule ends", sc.step() is None and not m.starts and schedule.notes("cam-i")["status"] == "ended")
    h = schedule.notes("cam-i")["history"]
    check("... the evening without night is said, those to come are not yet", list(h) == ["2027-06-10"] and h["2027-06-10"]["outcome"] == "skipped"
          and "12 degrees" in h["2027-06-10"]["detail"], h)
    m = Machine(TROMSO)
    sc = program("cam-j", m, first="2027-08-30")
    m.t = utc("2027-08-30 18:00:00")
    d = sc.step()
    nt = schedule.notes("cam-j")
    check("without end, from the 30th of August: waits for the first night there is", d == schedule.TICK_S and nt["status"] == "waiting"
          and nt["next"]["date"] == "2027-09-01" and list(nt["history"]) == ["2027-08-30"], (nt.get("next"), list(nt["history"])))
    m.t = utc("2027-08-31 18:00:00")
    sc.step()
    check("... the next evening without night is said in its turn, once", sorted(schedule.notes("cam-j")["history"]) == ["2027-08-30", "2027-08-31"])
    # the notes do not grow without end
    n = schedule.notes("cam-j")
    n["history"] = {(dt.date(2020, 1, 1) + dt.timedelta(days=k)).isoformat(): {"done": True, "outcome": "finished"} for k in range(1000)}
    nightrun.write_json(schedule.paths("cam-j")[1], n)
    sc.step()
    h = schedule.notes("cam-j")["history"]
    check("the notes keep the last HISTORY_MAX evenings", len(h) == schedule.HISTORY_MAX and max(h) > "2022-09-01" and min(h) > "2021-01-01", (len(h), min(h), max(h)))


def test_audit():
    """What an independent review found: each case once."""
    n13 = twilight.night(dt.date(2026, 12, 13), 48.85, 2.35)
    n14 = twilight.night(dt.date(2026, 12, 14), 48.85, 2.35)
    # the scheduler dies while it starts the night; then Stop night
    m = Machine()
    sc = program("aud-a", m, first="2026-12-13")
    m.t, m.dies = n13["start"] + 5, True
    try:
        sc.step()
        check("(the scheduler of the test dies in the start)", False)
    except SystemExit:
        pass
    m.dies = False
    e = schedule.notes("aud-a")["history"].get("2026-12-13") or {}
    check("the try is noted before the start", e.get("tries") == 1 and e.get("starting") and not e.get("started"), e)
    sc = schedule.Scheduler("aud-a", m, m.now)
    m.t += 40
    sc.step()
    e = schedule.notes("aud-a")["history"]["2026-12-13"]
    check("killed while it started the night: the night is found again from its plan", schedule.notes("aud-a")["date"] == "2026-12-13"
          and e.get("plan_id") == "plan1" and e.get("started") and len(m.starts) == 1, e)
    m.t += 600
    m.ends(outcome="stopped from Campaign")
    sc.step()
    m.t += 60
    sc.step()
    check("... Stop night then: not started again", len(m.starts) == 1 and schedule.notes("aud-a")["history"]["2026-12-13"]["done"] is True
          and schedule.notes("aud-a")["next"]["date"] == "2026-12-14")
    # the notes are lost during the night
    m = Machine()
    sc = program("aud-b", m, first="2026-12-13")
    m.t = n13["start"] + 5
    sc.step()
    os.remove(schedule.paths("aud-b")[1])
    m.t += 3600
    sc = schedule.Scheduler("aud-b", m, m.now)
    sc.step()
    m.ends()
    m.t += 30
    sc.step()
    m.t += 30
    sc.step()
    check("the notes are lost during the night: the night is found again, and not started twice", len(m.starts) == 1
          and schedule.notes("aud-b")["history"]["2026-12-13"]["outcome"] == "finished")
    # a restart of the machine that lasts: the night given for interrupted is resumed by its unit, then stopped
    m = Machine()
    sc = program("aud-c", m, first="2026-12-13")
    m.t = n13["start"] + 5
    sc.step()
    m.rec = False
    m.t += 30
    sc.step()   # gone: noted
    m.t += 3600   # the machine was off for an hour
    sc = schedule.Scheduler("aud-c", m, m.now)
    check("back after an hour off: the night is waited for again, from the start of the scheduler", sc.step() == schedule.TICK_S
          and "resume" in schedule.notes("aud-c")["waiting"])
    m.t += schedule.RESUME_WAIT_S + 5
    sc.step()   # given for interrupted
    m.rec = True   # ... and its unit resumes it all the same
    m.t += 20
    sc.step()
    check("a night given for interrupted that comes back is followed again", schedule.notes("aud-c")["date"] == "2026-12-13" and len(m.starts) == 1)
    m.ends(outcome="stopped from Campaign")
    m.t += 30
    sc.step()
    m.t += schedule.RETRY_S + 30
    sc.step()
    check("... and stopped from Campaign: not started again", len(m.starts) == 1, len(m.starts))
    # the notes cannot be written (disk full), unexpected notes, a schedule that cannot be read
    m = Machine()
    sc = program("aud-d", m, first="2026-12-13")
    m.t = n13["start"] + 5
    real = nightrun.write_json

    def full(path, obj):
        raise OSError(28, "No space left on device")
    nightrun.write_json = full
    try:
        d = sc.step()
        m.t += 30
        d2 = sc.step()
    finally:
        nightrun.write_json = real
    m.t += 30
    sc.step()
    check("the notes cannot be written: the night starts all the same, once, and is noted when they can", d == schedule.TICK_S and d2 == schedule.TICK_S
          and len(m.starts) == 1 and schedule.notes("aud-d")["history"]["2026-12-13"]["plan_id"] == "plan1")
    m.t = n13["end"] + 5
    m.ends()
    nightrun.write_json = full
    try:
        ds = [sc.step() for _ in range(3)]
    finally:
        nightrun.write_json = real
    check("the notes cannot be written when the night ends: looked at again, the scheduler does not start itself again in a loop",
          ds == [schedule.TICK_S] * 3, ds)
    check("... written when they can: the night ended", sc.step() == "again" and schedule.notes("aud-d")["history"]["2026-12-13"]["done"] is True)
    check("during a night, the disks are looked at (the dashboard may not run)", m.mounts >= 1, m.mounts)
    # the clock jumps two days ahead for one look, then comes back
    m = Machine()
    sc = program("aud-m", m, first="2026-12-13")
    m.answer = (400, {"error": "no camera"})
    m.t = n13["start"] + 3600
    sc.step()
    m.t += 2 * 86400
    sc.step()
    m.t -= 2 * 86400 - 400
    m.answer = None
    for _ in range(4):
        d = sc.step()
        m.t += d if isinstance(d, (int, float)) else 1
    check("the clock jumps two days ahead for one look after a try that failed: the evening is not given up", any(x[1]["night"] == "2026-12-13" for x in m.starts[2:])
          and schedule.notes("aud-m")["date"] == "2026-12-13", [(x[0], x[1]["night"]) for x in m.starts])
    for junk in ('{"history": [1]}', '{"history": {"2026-12-13": null, "x": {}}}', "[1]", "", '{"history": {"2026-12-13": {"sid": "id-aud-e", "end": "x", "retry_at": "y", "tries": "z", "gone_since": [], "started": null}}}'):
        m = Machine()
        sc = program("aud-e", m, first="2026-12-13")
        with open(schedule.paths("aud-e")[1], "w") as f:
            f.write(junk)
        m.t = n13["start"] + 5
        try:
            sc.step()
            if len(m.starts) != 1:
                check("notes that are not notes: %s" % junk, False, schedule.notes("aud-e"))
        except Exception as x:
            check("notes that are not notes: %s" % junk, False, repr(x))
    check("notes of an unexpected shape do not stop the scheduler: the night starts", True)
    m = Machine()
    sc = program("aud-f", m, first="2026-12-13")
    good = open(schedule.paths("aud-f")[0]).read()
    with open(schedule.paths("aud-f")[0], "w") as f:
        f.write(good[:40])
    m.t = n13["start"] + 5
    check("a schedule that cannot be read one evening: waited for, not ended", sc.step() == schedule.TICK_S and m.disabled == 0 and not m.starts
          and "cannot be read" in schedule.notes("aud-f")["waiting"])
    with open(schedule.paths("aud-f")[0], "w") as f:
        f.write(good)
    m.t += 30
    sc.step()
    check("... read again: the night starts", len(m.starts) == 1)
    # a new schedule after an evening the old one skipped, or stopped
    m = Machine()
    sc = program("aud-g", m, first="2026-12-13")
    m.answer = (400, {"error": "no camera"})
    m.t = n13["start"] + 5
    for _ in range(8):
        m.t += sc.step()
    tries = len(m.starts)
    sc = program("aud-g", m, first="2026-12-13", twilight="civil")
    nightrun.write_json(schedule.paths("aud-g")[0], dict(schedule.read("aud-g"), schedule_id="other"))
    m.answer = None
    m.t += 5
    sc.step()
    e = schedule.notes("aud-g")["history"]["2026-12-13"]
    check("a new schedule for an evening the old one could not start: started at once, its tries counted afresh", len(m.starts) == tries + 1
          and e["tries"] == 1 and e["sid"] == "other", e)
    m = Machine(TROMSO)
    sc = program("aud-h", m, first="2027-08-20", twilight="astronomical")
    m.t = utc("2027-08-20 21:30:00")
    sc.step()
    check("(no astronomical night in Tromso on the 20th of August)", schedule.notes("aud-h")["history"]["2027-08-20"]["outcome"] == "skipped" and not m.starts)
    sc = program("aud-h", m, first="2027-08-20", twilight="civil")
    nightrun.write_json(schedule.paths("aud-h")[0], dict(schedule.read("aud-h"), schedule_id="other"))
    sc.step()
    check("a new schedule with another twilight: the evening skipped for the first one is recorded", len(m.starts) == 1
          and m.starts[0][1]["night"] == "2027-08-20", schedule.notes("aud-h"))
    m = Machine()
    sc = program("aud-i", m, first="2026-12-13", last="2026-12-13")
    m.t = n13["start"] + 5
    sc.step()
    m.ends(outcome="stopped from Campaign")
    m.t += 30
    sc.step()
    sc = program("aud-i", m, first="2026-12-13", last="2026-12-14")
    nightrun.write_json(schedule.paths("aud-i")[0], dict(schedule.read("aud-i"), schedule_id="other"))
    m.t += 30
    sc.step()
    check("a new schedule after Stop night: the night stopped is not started again, the next evening is waited for", len(m.starts) == 1
          and schedule.notes("aud-i")["next"]["date"] == "2026-12-14")
    # a clock wrong in the future, with a last evening
    m = Machine()
    sc = program("aud-j", m, first="2026-12-13", last="2026-12-14")
    m.t, m.sync = utc("2027-03-01 12:00:00"), False
    check("the clock says the last evening is past, and is not synchronized: the schedule is not ended", sc.step() == schedule.TICK_S
          and m.disabled == 0 and schedule.active("aud-j") and "clock" in schedule.notes("aud-j")["waiting"])
    m.t, m.sync = n14["start"] + 5, True
    sc.step()
    check("... the clock is right again: the night starts", len(m.starts) == 1 and m.starts[0][1]["night"] == "2026-12-14")
    # the clock steps back during the tries
    m = Machine()
    sc = program("aud-l", m, first="2026-12-13")
    m.answer = (400, {"error": "no camera"})
    m.t = n13["start"] + 5 * 3600
    sc.step()
    m.t -= 4 * 3600
    sc.step()
    check("the clock steps back four hours after a try: the next try is not four hours away", len(m.starts) == 2, len(m.starts))
    # notes that do not change are not written at every look
    m = Machine()
    sc = program("aud-k", m, first="2026-12-13")
    m.t = utc("2026-12-13 12:10:00")
    sc.step()
    t0 = schedule.notes("aud-k")["updated"]
    for _ in range(19):   # (less than CLOCK_NOTE_S: the time of the clock is not noted again)
        m.t += 30
        sc.step()
    t1 = schedule.notes("aud-k")["updated"]
    m.t += schedule.REWRITE_S
    sc.step()
    check("notes that did not change are not written again at every look, only every REWRITE_S", t1 == t0 and schedule.notes("aud-k")["updated"] == m.t)
    # the code of the day, a scheduler alone, a fix at 0, 0
    a = schedule.code_sig()
    check("the signature of the code: the files of MeteorLink, the same when nothing changed", a == schedule.code_sig() and a[1] > 30 and a[2] > 100000, a)
    check("no scheduler for a camera that never had one", schedule.scheduler_alive("aud-k") is False and schedule.scheduler_pid("aud-k") is None)
    check("a GPS that answers 0, 0 has no position", site.gps_fix({"mode": 3, "lat": 0.0, "lon": 0.0}) is None)
    src = open(os.path.join(ROOT, "meteorlink", "campaign", "schedule.py")).read()
    check("the unit is never given up by systemd, and a night being started has the time to start",
          "StartLimitIntervalSec=0" in schedule.unit_text() and "TimeoutStopSec=300" in schedule.unit_text() and '"-B"] + sys.argv' in src)


def test_page():
    """What the page asks: the nights a schedule would record, what is wrong with a schedule, a schedule taken out of
    the list."""
    site.change({"lat": 48.85, "lon": 2.35, "force": True})
    real_gps = None
    from meteorlink.campaign import checks
    real_gps, checks.GPS = checks.GPS, type("G", (), {"get": staticmethod(lambda: None)})()
    try:
        p = schedule.preview({"first": ["2027-01-10"], "last": ["2027-01-11"], "twilight": ["civil"], "margin_min": ["15"]})
        n10 = twilight.night(dt.date(2027, 1, 10), 48.85, 2.35, "civil", 900)
        check("the nights a schedule would record: those of its evenings, no more, from the position used",
              p["error"] is None and [x["date"] for x in p["nights"]] == ["2027-01-10", "2027-01-11"] and abs(p["nights"][0]["start"] - n10["start"]) < 1
              and p["site"]["source"] == "typed (forced)" and p["nights"][0]["now"] is False, p)
        p = schedule.preview({})
        check("... nothing said: three nights from this evening, nautical", len(p["nights"]) == 3 and p["error"] is None, p)
        check("... a first evening in the year 9999: refused, no crash", "400 days" in schedule.preview({"first": ["9999-12-31"]})["error"]
              and schedule.check({"first": "9999-12-31"})[1])
        check("... a schedule that is wrong says why, no night", schedule.preview({"twilight": ["dark"]})["error"] and not schedule.preview({"margin_min": ["x"]})["nights"]
              and "before" in schedule.preview({"first": ["2027-01-10"], "last": ["2027-01-09"]})["error"])
        site.change({"lat": 69.65, "lon": 18.96, "force": True})
        p = schedule.preview({"first": ["2027-08-30"], "twilight": ["nautical"]})
        check("... the evenings without night before the first one are said", p["nights"][0]["date"] == "2027-09-01" and p["no_night"] == ["2027-08-30", "2027-08-31"], p)
        site.change({"clear": True})
        p = schedule.preview({})
        check("... no position: said, no night", p["site"] is None and "Machine > Site" in p["why_none"] and p["nights"] == [])
    finally:
        checks.GPS = real_gps
    now = 1000000.0
    v = {"runner": "cam", "camera_name": "East", "active": True, "scheduler_alive": True, "status": "waiting", "waiting": None, "error": None,
         "history": [], "created_t": now - 1000, "next": {"date": "x"}}
    check("a schedule that waits for its night: nothing wrong", schedule.problems(v, now) == [])
    check("a schedule that is not active: nothing said", schedule.problems(dict(v, active=False, scheduler_alive=False), now) == [])
    pr = schedule.problems(dict(v, scheduler_alive=False), now)
    check("its scheduler does not run: an error", len(pr) == 1 and pr[0][0] == "error" and "does not run" in pr[0][1] and pr[0][2] == "sched-dead|@cam", pr)
    check("... not said in the first 90 s of a schedule", schedule.problems(dict(v, scheduler_alive=False, created_t=now - 30), now) == [])
    check("... nor while it starts itself again (seen dead for a moment)", schedule.problems(dict(v, scheduler_alive=False, dead_s=20), now) == []
          and len(schedule.problems(dict(v, scheduler_alive=False, dead_s=120), now)) == 1)
    pr = schedule.problems(dict(v, unreadable="ValueError: x"), now)
    check("its file cannot be read: an error", len(pr) == 1 and pr[0][0] == "error" and "cannot be read" in pr[0][1], pr)
    pr = schedule.problems(dict(v, waiting="no position: the GPS has no fix and none is typed (Machine > Site)"), now)
    check("it waits for a position: a warning", len(pr) == 1 and pr[0][0] == "warn" and "is waiting: no position" in pr[0][1] and pr[0][2] == "sched-wait|@cam", pr)
    pr = schedule.problems(dict(v, waiting="the next try of this night", error="no camera"), now)
    check("the night does not start: an error, with why", len(pr) == 1 and pr[0][0] == "error" and "no camera" in pr[0][1], pr)
    h = [{"date": "2026-12-12", "outcome": "finished", "ended": now - 90000}, {"date": "2026-12-13", "outcome": "skipped", "detail": "no camera", "ended": now - 3600}]
    pr = schedule.problems(dict(v, history=h), now)
    check("the last evening was not recorded: a warning for a day", len(pr) == 1 and pr[0][0] == "warn" and "2026-12-13" in pr[0][1] and "no camera" in pr[0][1]
          and schedule.problems(dict(v, history=h), now + 90000) == [], pr)
    h[1]["detail"] = "no night: the Sun does not go 12 degrees under the horizon (nautical twilight)"
    check("... an evening without night is no warning", schedule.problems(dict(v, history=h), now) == [])
    # a schedule taken out of the list
    m = Machine()
    program("page-a", m, first="2026-12-13")
    check("a schedule that goes on cannot be removed", schedule.remove({"runner": "page-a"})[0] == 409 and schedule.read("page-a"))
    nightrun.write_json(schedule.paths("page-a")[0], dict(schedule.read("page-a"), stopped="2026-12-13T20:00:00Z"))
    nightrun.write_json(schedule.paths("page-a")[1], {"history": {"2026-12-13": {"done": True, "outcome": "finished"}}})
    code, r = schedule.remove({"runner": "page-a"})
    check("stopped: removed from the list, its evenings kept", code == 200 and not schedule.read("page-a") and schedule.view("page-a") is None
          and schedule.notes("page-a")["history"]["2026-12-13"]["done"] is True, r)
    # a schedule whose file cannot be read: shown, and cancelled all the same
    program("page-b", m, first="2026-12-13")
    with open(schedule.paths("page-b")[0], "w") as f:
        f.write("{ not json")
    v = schedule.view("page-b")
    check("a schedule that cannot be read is shown as such", v and v.get("unreadable") and v["active"] and schedule.problems(v, now), v)
    code, r = schedule.stop({"runner": "page-b"})
    check("... and can be cancelled: put aside", code == 200 and schedule.view("page-b") is None
          and os.path.exists(schedule.paths("page-b")[0] + ".unreadable"), r)
    check("... removed twice, or a runner that is not one", schedule.remove({"runner": "page-a"})[0] == 200 and schedule.remove({"runner": "../x"})[0] == 400
          and schedule.remove({})[0] == 400)
    from meteorlink.campaign import logs, units
    real_units, units.UNITS = units.UNITS, type("U", (), {"get": staticmethod(lambda: {"systemd": True, "units": [{"unit": "meteorlink-campaign.service", "user": True, "active": "active"}]})})()
    try:
        r = logs.journal("ssh.service; rm -rf /", 10)
        check("the journal of a service that is not one of the campaign is refused", r["lines"] == [] and "not a service of the campaign" in r["error"], r)
        r = logs.log_view("unit", 10, unit=None)
        check("... no service named: refused too", "not a service" in r["error"], r)
    finally:
        units.UNITS = real_units


def test_check():
    ok, err = schedule.check({})
    check("nothing said: from this evening, without end, nautical, no margin", err is None and ok == {"first": None, "last": None, "twilight": "nautical", "margin_s": 0}, ok)
    for bad, word in ((None, "schedule"), ({"first": "13/12/2026"}, "first"), ({"last": "2026-13-01"}, "last"), ({"first": "2026-12-14", "last": "2026-12-13"}, "before"),
                      ({"twilight": "dark"}, "twilight"), ({"margin_min": "30"}, "margin"), ({"margin_min": 361}, "margin"), ({"margin_min": True}, "margin"),
                      ({"margin_min": float("nan")}, "margin")):
        s, err = schedule.check(bad)
        if s is not None or word not in (err or ""):
            check("refused: %r" % (bad,), False, err)
    check("a date, a twilight or a margin that is wrong is refused", True)
    check("the same evening first and last: one night", schedule.check({"first": "2026-12-13", "last": "2026-12-13"})[1] is None)
    for bad in ("../x", "A", "", "a/b", "a" * 60):
        try:
            schedule.paths(bad)
            check("a runner id that is not one is refused: %r" % bad, False)
        except ValueError:
            pass
    check("a runner id that is not one never makes a path", True)
    check("the unit: one instance per camera, started again at boot, the night left alone when it stops",
          "schedule --runner %i" in schedule.unit_text() and "KillMode=process" in schedule.unit_text() and "WantedBy=default.target" in schedule.unit_text()
          and schedule.unit_of("cam-a") == "meteorlink-schedule@cam-a.service")


def test_real():
    """The real thing, without systemd: a dashboard in a folder of its own (the bench of dev/soak.py), a position typed
    where it is night now, a schedule sent to it, the scheduler it starts, its night, Stop night, the end."""
    import signal
    sys.path.insert(0, os.path.join(ROOT, "dev"))
    import soak
    work = os.path.join(TMP.name, "bench")
    os.makedirs(work)
    _, a = soak.arguments(["--dir", work])
    b = soak.Bench(a, work)
    old_tick = None
    pid = None
    try:
        b.setup()
        b.start_server()
        body = {"camera": a.camera, "settings": {}, "compress": "none", "fmdt_preset": "fmdt_soak", "time_log": True, "segment_s": 10, "min_free_gb": 0}
        code, r = b.call("/api/schedule", dict(body, schedule={}))
        check("no position: the schedule is refused, and says where to type one", code == 400 and "Machine > Site" in r.get("error", ""), r)
        # a place on the equator where the Sun set about three hours ago: it is night now, for hours
        h = (time.time() % 86400) / 3600.0
        lon = ((21.0 - h) * 15.0 + 180.0) % 360.0 - 180.0
        code, r = b.call("/api/machine/site", {"lat": 0.0, "lon": round(lon, 3), "force": True})
        check("a position typed through the dashboard", code == 200 and r["site"]["used"]["source"] == "typed (forced)", r)
        code, r = b.call("/api/machine/site")
        check("... read back", code == 200 and r["typed"]["lat"] == 0.0 and r["gps"] is None, r)
        code, r = b.call("/api/schedule", dict(body, schedule={"twilight": "dark"}))
        check("a schedule that is wrong is refused", code == 400 and "twilight" in r.get("error", ""), r)
        code, r = b.call("/api/schedule", dict(body, camera="soak:none", schedule={}))
        check("a schedule for a camera that is not there is refused, as a start is", code == 400
              and not any(f == "schedule.json" for _, _, fs in os.walk(b.state) for f in fs), (code, r))
        for bad in (dict(body, out=5, schedule={}), dict(body, schedule={"twilight": [1]}), dict(body, camera=7, schedule={}),
                    dict(body, schedule={"first": 20261213}), dict(body, junk="x" * 200000, schedule={}), dict(body, cameras="a", schedule={})):
            code, r = b.call("/api/schedule", bad)
            if code != 400:
                check("refused with a reason: %s" % str(bad)[:80], False, (code, r))
        check("a request of the wrong shape or too large is refused with a reason, nothing written",
              not any(f == "schedule.json" for _, _, fs in os.walk(b.state) for f in fs))
        code, r = b.call("/api/schedule", dict(body, schedule={"margin_min": 5}))
        rid = r.get("runner")
        check("the schedule is accepted: its camera, the night to come", code == 200 and rid and r["next"]["date"] and r["site"]["lat"] == 0.0, r)
        ndir = os.path.join(b.state, "nights", rid or "none")
        with open(os.path.join(ndir, "schedule.json")) as f:
            check("the schedule notes that its camera is simulated (its nights start whatever the clock)", json.load(f).get("simulated") is True)
        def notes():
            try:
                with open(os.path.join(ndir, "schedule_state.json")) as f:
                    return json.load(f)
            except (OSError, ValueError):
                return {}
        def wait(cond, s):
            t0 = time.monotonic()
            while time.monotonic() - t0 < s:
                if cond():
                    return True
                time.sleep(0.3)
            return cond()
        ok = wait(lambda: notes().get("status") == "recording" and any(x.get("status") == "running" for x in b.runs()), 60)
        pid = notes().get("pid")
        run = next((x for x in b.runs()), {})
        check("its scheduler started the night by itself", ok, (notes(), run.get("status"), open(b.log, errors="replace").read()[-400:]))
        code, r = b.call("/api/schedule")
        v = (r.get("schedules") or [{}])[0]
        check("the dashboard shows the schedule: recording, its scheduler alive", code == 200 and v.get("status") == "recording" and v.get("active")
              and v.get("scheduler_alive") and v.get("runner") == rid and v.get("twilight") == "nautical" and v.get("margin_s") == 300, v)
        out = run.get("out") or ""
        try:
            with open(os.path.join(out, "config", "schedule.json")) as f:
                sj = json.load(f)
        except (OSError, ValueError):
            sj = {}
        check("the night says its evening, its twilight and the position it was computed from", sj.get("site", {}).get("source") == "typed (forced)"
              and sj.get("twilight") == "nautical" and sj.get("date") == os.path.basename(os.path.dirname(out)), sj)
        plan = json.load(open(os.path.join(ndir, "plan.json")))
        left = dt.datetime.strptime(plan["until"], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp() - time.time()
        check("... it ends at the dawn of that place, hours away, and is resumed after a restart of the machine", 3 * 3600 < left < 14 * 3600
              and plan.get("restart_after_reboot") is True, left)
        code, r = b.call("/api/start", dict(body, night="2031-05-05", until="2099-01-01T00:00:00"))
        check("a night by hand for a camera that has a schedule is refused", code == 409 and "schedule" in r.get("error", ""), (code, r))
        code, r = b.call("/api/schedule", dict(body, schedule={"twilight": "civil"}))
        check("the schedule is changed while its night records: accepted, for the next night", code == 200 and r.get("runner") == rid, (code, r))
        ok = wait(lambda: notes().get("schedule_id") == json.load(open(os.path.join(ndir, "schedule.json")))["schedule_id"], 50)
        check("... the night going on is left alone", ok and any(x.get("status") == "running" for x in b.runs()) and len(notes().get("history") or {}) == 1, notes())
        code, r = b.call("/api/stop", {"runner": rid})
        ok = wait(lambda: any((e.get("outcome") == "finished") for e in (notes().get("history") or {}).values()), 90)
        e = next(iter((notes().get("history") or {}).values()), {})
        check("Stop night stops the night; the schedule notes it and does not start it again", code == 200 and ok and e.get("done") is True
              and "stopped from Campaign" in str(e.get("detail")), (code, r, e))
        time.sleep(3)
        check("... the scheduler started itself again and waits for the next evening", wait(lambda: notes().get("status") == "waiting" and bool(notes().get("next")), 50)
              and not any(x.get("status") == "running" for x in b.runs()) and notes().get("next", {}).get("date") != sj.get("date"), notes())
        pid = notes().get("pid")
        check("one scheduler per camera: a second one ends, as a failure", soak.subprocess.run(
            [sys.executable, "-B", os.path.join(ROOT, "campaign.py"), "schedule", "--runner", rid], env=b.env(), capture_output=True, timeout=60).returncode == 1
            and b.alive(pid) and notes().get("pid") == pid)
        code, r = b.call("/api/schedule/stop", {"runner": rid})
        check("the schedule is stopped: its scheduler ends", code == 200 and wait(lambda: not b.alive(pid), 20) and notes().get("status") == "stopped", (code, r, notes().get("status")))
        code, r = b.call("/api/schedule")
        v = (r.get("schedules") or [{}])[0]
        check("... shown as stopped, with its history", v.get("active") is False and v.get("stopped") and len(v.get("history") or []) == 1, v)
        code, r = b.call("/api/schedule/stop", {"runner": "../../x"})
        check("a runner id that is not one is refused", code == 400, (code, r))
    finally:
        try:   # the scheduler of the test, if it is still there: its pid is read from the folder of the bench
            for root, _, fs in os.walk(b.state):
                if "schedule_state.json" in fs:
                    p = json.load(open(os.path.join(root, "schedule_state.json"))).get("pid")
                    if p and b.alive(p) and "schedule --runner" in nightrun.command_of(p):
                        os.kill(p, signal.SIGTERM)
        except (OSError, ValueError):
            pass
        clean = b.stop()
        check("nothing of the test is left running", clean and not (pid and b.alive(pid)), b.ours())
    del old_tick


def main():
    for t in (test_site, test_evenings, test_failures, test_waiting, test_early_end, test_clock, test_manual_clock, test_linger, test_view_of_a_night_that_waits, test_stop_while_it_ends, test_no_night, test_audit,
              test_page, test_check, test_real):
        print(t.__name__)
        t()
    print("%d checks, %d failed" % (N[0], len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    rc = main()
    TMP.cleanup()
    sys.exit(rc)
