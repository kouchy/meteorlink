"""Scheduled nights: every evening, between two dates or without end, the night of a camera is started at dusk and
ends at dawn, by itself.

A schedule belongs to a camera (to its runner, as its nights): STATE_DIR/nights/<runner>/schedule.json holds what
Start sent (camera, settings, FMDT preset, folder of the nights...), the first and the last evening, the twilight and
the margin. A scheduler per camera, `campaign.py schedule --runner <runner>`, lives in its own systemd user unit
(meteorlink-schedule@<runner>.service, enabled: started again at boot and after a crash): the dashboard may be
stopped, restarted or updated, the nights go on.

The scheduler keeps nothing in memory from one look to the next: every TICK_S it reads the schedule, the clock and
its own notes (schedule_state.json: the evenings done, skipped or tried), and decides again. Killed or restarted at
any time, it comes back to the same decision. Each evening:

    the position (site.py)  ->  the night of this evening (twilight.py)  ->  wait for its start
    ->  start the night as Start does (launch._start_night: same checks, same plan, same night runner)
    ->  wait for its end, note how it ended  ->  start itself again (os.execv: the code of the day)

A night is an ordinary night: Monitor follows it, Stop night stops it (the schedule goes on the next evening). An
evening is skipped, and said, when there is no night for the twilight chosen, or when the night could not be started
(camera or disk not there): tried again while the night lasts, every RETRY_S then every RETRY_LONG_S.

A night that runs is known by its plan (plan.json says the evening it is the night of): a scheduler that died while it
started one, or whose notes were lost, finds it again and never starts the same evening twice.
"""
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
import uuid

from meteorlink.campaign import nightctl, nightrun, site, twilight
from meteorlink.core import CFG, HERE, STATE_DIR, Cached, iso, run

UNIT = "meteorlink-schedule@.service"
TICK_S = 30            # the longest the scheduler sleeps between two looks
RETRY_S = 300          # a night that could not start, or that failed, is tried again this long after
RETRY_LONG_S = 900     # ... and this long after once TRIES_FAST tries failed, until the night is over
TRIES_FAST = 6
MIN_LEFT_S = 120       # a night with less than this left is not started
FIRST_MAX_DAYS = 400       # a first evening further than this is a typing mistake
RESUME_WAIT_S = 300    # a night whose runner is gone without an outcome may be resumed by its unit: waited this long
CLOCK_WAIT_S = 600     # after a boot, the clock is waited for this long before a night is planned with it
CLOCK_S = 600          # a clock found synchronized is asked again this long after
CLOCK_ASK_S = 120      # ... and one that is not, once the machine has been up for CLOCK_WAIT_S, this long after
CLOCK_NOTE_S = 600     # the last time the clock was synchronized is noted again this often (the disk)
CLOCK_BACK_S = 120     # not synchronized, and this long before the last time it was: wrong for sure, no night starts
# (manual time source) what the schedule waits for once its last night was stopped before its end: said, not an alert
STOPPED_WAIT = "the end of the night that was stopped: the night starts again if the clock is set by hand before"
STEP_S = 60            # a look during which the clock moved by more than this is made again (chrony stepped it)
HISTORY_MAX = 400      # evenings kept in the notes
ADOPT_DAYS = 2         # a night that ended is looked for in the plan of the runner this long after its evening
AHEAD_DAYS = 370       # how far the next night is looked for
POSITION_S = 600       # the position is asked again (the GPS) this long after it was got; at once while there is none
MOUNT_S = 60           # the disks are looked at this often during a night, when the dashboard does not run
REWRITE_S = 3600       # notes that did not change are written again this often only (the disk)
LOCK_WAIT_S = 10
CODE_STABLE_S = 60     # the code of MeteorLink changed (an update): the scheduler starts itself again once it is still
REQUEST_MAX = 65536    # bytes of the request a schedule keeps
MARGIN_MAX_MIN = twilight.MARGIN_MAX_S // 60
CFG_KEYS = ("config", "base", "drivers_dir", "fmdt_bin", "demo_playlists", "preview_root")
NOT_KEPT = ("schedule", "night", "until", "duration_min", "cameras", "out", "restart_after_reboot", "runner")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def sane(t):
    """A time read from a file: a number a date can be made of, else None."""
    return t if isinstance(t, (int, float)) and not isinstance(t, bool) and 0 < t < 1e11 else None


def unit_of(rid):
    return "meteorlink-schedule@%s.service" % rid


def paths(rid):
    if not isinstance(rid, str) or not re.fullmatch(nightrun.RUNNER_RE, rid):   # never a path made of what a request sent
        raise ValueError("runner id %r" % (rid,))
    d = nightctl.files(rid)["dir"]
    return os.path.join(d, "schedule.json"), os.path.join(d, "schedule_state.json")


def lock_path(rid):
    return os.path.join(os.path.dirname(paths(rid)[0]), "schedule.lock")


def load(rid):
    """(the schedule, None); ({}, None) when this camera has none; (None, why) when its file cannot be read now: that
    is not "no schedule" (a disk error one evening must not end the nights)."""
    try:
        with open(paths(rid)[0]) as f:
            s = json.load(f)
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError) as e:
        return None, "%s: %s" % (type(e).__name__, e)
    return (s, None) if isinstance(s, dict) and s else (None, "not a schedule")


def read(rid):
    return load(rid)[0] or {}


def notes(rid):
    """What the scheduler of rid noted: always {"history": {evening: {...}}, ...}, whatever the file holds."""
    n = nightrun.read_json(paths(rid)[1], {})
    n = n if isinstance(n, dict) else {}
    h = n.get("history")
    n["history"] = h = {k: v for k, v in h.items() if isinstance(v, dict) and DATE_RE.fullmatch(str(k))} if isinstance(h, dict) else {}
    for e in h.values():   # (a file written by something else: a time is a number, or it is not there)
        for k in ("start", "end", "started", "starting", "retry_at", "gone_since", "ended", "tries"):
            if k in e and e[k] is not None and (isinstance(e[k], bool) or not isinstance(e[k], (int, float)) or e[k] != e[k]):
                del e[k]
    return n


def active(rid):
    """A schedule of this runner is going on: written, not stopped, not past its last evening."""
    s = read(rid)
    return bool(s) and not s.get("stopped") and notes(rid).get("ended") != s.get("schedule_id")


def until_text(t):
    return dt.datetime.fromtimestamp(int(t), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def check(sch):
    """The part of a request that is the schedule: ({first, last, twilight, margin_s}, None) or (None, why not).
    first: the first evening, YYYY-MM-DD (none: this evening); last: the last one (none: without end)."""
    if not isinstance(sch, dict):
        return None, "schedule: {first, last, twilight, margin_min}"
    out = {}
    for k in ("first", "last"):
        v = sch.get(k)
        if v in (None, ""):
            out[k] = None
            continue
        try:
            out[k] = dt.datetime.strptime(v if isinstance(v, str) else "", "%Y-%m-%d").date().isoformat()
        except ValueError:
            return None, "schedule: %s must be the date of an evening, YYYY-MM-DD" % k
    if out["first"] and out["last"] and out["last"] < out["first"]:
        return None, "schedule: the last evening is before the first"
    far = (dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=FIRST_MAX_DAYS)).isoformat()
    if out["first"] and out["first"] > far:
        return None, "schedule: the first evening is %d days from now at most" % FIRST_MAX_DAYS
    tw = sch.get("twilight") or twilight.DEFAULT
    if not isinstance(tw, str) or tw not in twilight.TWILIGHTS:
        return None, "schedule: twilight is one of %s" % ", ".join(twilight.TWILIGHTS)
    m = sch.get("margin_min", 0)
    if isinstance(m, bool) or not isinstance(m, (int, float)) or m != m or abs(m) > MARGIN_MAX_MIN:
        return None, "schedule: the margin is a number of minutes, from -%d to %d" % (MARGIN_MAX_MIN, MARGIN_MAX_MIN)
    out.update(twilight=tw, margin_s=int(round(m * 60)))
    return out, None


def day(text):
    return dt.date(*map(int, text.split("-")))


def done_of(h):
    """The evenings of the history h that are never recorded again: those recorded to their end, or stopped from
    Campaign. An evening that was skipped (no camera, no night for a twilight) is over when its night is: before
    that (a clock that jumped, a new schedule) it is looked at again."""
    return [k for k, e in h.items() if e.get("done") and (e.get("outcome") == "finished" or e.get("stopped") is True)]


def next_night(s, pos, now, done=()):
    """(date of the evening "YYYY-MM-DD", its night, the evenings passed over without night [dates]): the first night
    of the schedule s that is not over at `now` (MIN_LEFT_S left at least) and not in `done`, seen from pos. (None,
    None, passed) when the schedule has no night left, or none in the AHEAD_DAYS to come."""
    d = twilight.evening(now, pos["lon"])
    if s.get("first"):
        d = max(d, day(s["first"]))
    last = day(s["last"]) if s.get("last") else None
    passed = []
    for _ in range(AHEAD_DAYS):
        if last and d > last:
            break
        if d.isoformat() not in done:
            n = twilight.night(d, pos["lat"], pos["lon"], s.get("twilight") or twilight.DEFAULT, s.get("margin_s") or 0)
            if n is None:
                passed.append(d.isoformat())
            elif n["end"] - now >= MIN_LEFT_S:
                return d.isoformat(), n, passed
        d += dt.timedelta(days=1)
    return None, None, passed


def code_sig():
    """What changes when MeteorLink is updated: the newest date, the count and the size of its Python files."""
    newest = count = size = 0
    files = [os.path.join(HERE, "campaign.py")]
    for root, dirs, names in os.walk(os.path.join(HERE, "meteorlink")):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        files += [os.path.join(root, f) for f in names if f.endswith(".py")]
    for f in files:
        try:
            st = os.stat(f)
        except OSError:
            continue
        newest, count, size = max(newest, st.st_mtime_ns), count + 1, size + st.st_size
    return newest, count, size


def dashboard_alive():
    """campaign.py serve of this user runs (it writes its pid in campaign.lock)."""
    try:
        with open(os.path.join(STATE_DIR, "campaign.lock")) as f:
            pid = int(f.read(32).strip() or 0)
    except (OSError, ValueError):
        return False
    return pid > 0 and nightrun.alive(pid) and "campaign.py" in nightrun.command_of(pid) and "serve" in nightrun.command_of(pid)


# ------------------------------------------------- the scheduler --------------------------------------------------- #

class Deps:
    """What the scheduler asks of the machine (a test gives its own)."""

    def __init__(self, rid):
        self.rid = rid
        self.hand = None

    def position(self):
        from meteorlink.campaign import checks
        c = site.config()
        return site.position(None if c["force"] and c["lat"] is not None else checks.check_gps(), remember=True)

    def clock_sync(self):
        """The clock can be trusted: True, False, None when nothing here can tell (no chrony, and systemd does not
        say). The answer the night runner gives too (timesource.trust): synchronized by chrony, or, when the time
        source is manual, set by hand and not lost since. With chrony installed and another source, it is what chrony
        says: a chrony that does not answer does not say the clock is synchronized."""
        from meteorlink.campaign import checks
        c = checks.check_clock()
        self.hand = c.get("why") if c.get("chosen") == "manual" and c.get("good") is False and isinstance(c.get("why"), str) else None
        if "good" in c:   # (never chrony alone: in manual mode it may say synchronized of its own clock, 'local' in chrony.conf)
            return c["good"]
        return True if c.get("ok") else False if c.get("installed") else c.get("system_sync")

    def clock_why(self):
        """Manual time source: why the clock set by hand cannot be trusted, as the last clock_sync() found it (it ends
        with what to do); None with another source, or when it can."""
        return self.hand

    def clock_set(self):
        """When the clock was last set by hand (Machine tab, Time: the note timesource keeps), None when it never
        was (no note, or one that is damaged: no note), False when the note is there and cannot be read now (not
        known)."""
        from meteorlink.machine import timesource
        try:
            note = timesource.read_note(strict=True)
        except OSError:
            return False
        return next((e["at"] for e in reversed(note.get("history") or []) if e.get("by") in ("device", "typed")), None)

    def by_hand(self):
        """The time source is manual: the clock is the one set by hand (Machine tab, Time)."""
        from meteorlink.machine import timesource
        try:
            return timesource.config()["mode"] == "manual"
        except (OSError, KeyError, ValueError):
            return False

    def clock_checked(self):
        """The night runner checks the clock before a night: it does where chronyc is, and with the manual time source
        (the clock set by hand, by its note: nightrun.Runner.look), chronyc there or not."""
        return shutil.which("chronyc") is not None or self.by_hand()

    def stop_asked(self, plan_id):
        """Stop night was asked for the night of this plan (stop.json of its runner)."""
        return bool(plan_id) and (nightrun.read_json(nightctl.files(self.rid)["stop"], {}) or {}).get("plan_id") == plan_id

    def up_long(self):
        """The machine has been up for long enough for chrony to have synchronized the clock, had it a source."""
        try:
            with open("/proc/uptime") as f:
                return float(f.read().split()[0]) > CLOCK_WAIT_S
        except (OSError, ValueError):
            return True

    def running(self):
        return nightctl.running(rid=self.rid)

    def run_state(self):
        return nightctl.state(self.rid)

    def plan(self):
        return nightctl.plan(self.rid)

    def mount(self):
        """The dashboard mounts the disks of the nights; when it does not run, the scheduler does: before a start,
        and while a night waits for its disk (resumed after a restart of the machine)."""
        if dashboard_alive():
            return
        try:
            from meteorlink.campaign import disks
            disks.automount_once()
        except Exception as x:
            print("automount: %s: %s" % (type(x).__name__, x), flush=True)

    def start(self, request, extra):
        from meteorlink.campaign import launch
        self.mount()
        return launch._start_night(request, scheduled=extra)

    def disable(self):
        if nightctl.has_systemd():
            run(["systemctl", "--user", "disable", unit_of(self.rid)], timeout=20)


class Scheduler:
    def __init__(self, rid, deps=None, now=time.time):
        self.rid, self.d, self.now = rid, deps or Deps(rid), now
        self.sfile, self.nfile = paths(rid)
        self.born = now()
        self.pos = self.pos_t = None   # the position got last and when: the GPS is not asked at every look
        self.sync = self.sync_t = None   # the clock can be trusted (None: nothing can tell), and when it was asked
        self.hand = None                 # manual time source: why the clock set by hand cannot be, when it cannot
        self.set_seen = ...              # the last setting by hand this scheduler saw (...: none looked at yet)
        self.written = self.written_t = None
        self.mounted = None
        self.starting = self.asked_to_end = False

    def position(self, now):
        if self.pos is None or not 0 <= now - self.pos_t < POSITION_S:
            self.pos, why = self.d.position()
            self.pos_t = now
            return self.pos, why
        return self.pos, None

    def save(self, n, **kw):
        """Note n. Written when something changed, else every REWRITE_S; a write that fails is said and tried again at
        the next look (the decisions are made again from the plan of the runner)."""
        n.update(kw)
        h = n.get("history") or {}
        for k in sorted(h)[:-HISTORY_MAX]:
            del h[k]
        now = self.now()
        what = json.dumps({k: v for k, v in n.items() if k not in ("pid", "updated", "updated_iso")}, sort_keys=True, default=str)
        if what == self.written and n.get("pid") == os.getpid() and 0 <= now - self.written_t < REWRITE_S:
            return True
        n.update(pid=os.getpid(), updated=now, updated_iso=iso(now))
        try:
            nightrun.write_json(self.nfile, n)
        except OSError as x:
            print("notes not written (%s: %s)" % (type(x).__name__, x), flush=True)
            return False
        self.written, self.written_t = what, now
        return True

    def look_at_clock(self, n, now, sid, behind=False):
        """Can the clock be trusted (synchronized by chrony; or, manual time source, set by hand and not lost): asked
        now and then, and noted (n["clock"]) with the last time it could, "at" (to CLOCK_NOTE_S). "wrong": it cannot,
        and it was seen before that time, or before the last time the night of the schedule wrote (behind: its
        runner says so, nightrun.Runner.clock). It is then wrong for sure (a machine without a clock of its own that
        lost its power starts again from an old date) and stays so until it is synchronized, or set by hand, even
        once it has gone past that time: late by as long as the machine was off. "long": still not good although
        the machine has been up for CLOCK_WAIT_S, or at once with a manual time source (nothing will come and set
        that clock). "why": manual time source, why the clock set by hand cannot be trusted. What a schedule noted
        is not for the next one (sid)."""
        c = n.get("clock") if isinstance(n.get("clock"), dict) and n["clock"].get("sid") == sid else {}
        at = sane(c.get("at"))
        suspect = bool(behind or c.get("wrong") is True or (at is not None and now < at - CLOCK_BACK_S))
        long = self.sync is False and bool(self.hand or self.d.up_long())
        every = CLOCK_S if self.sync is not False and not suspect else CLOCK_ASK_S if long and not suspect else 0
        if self.sync_t is None or not 0 <= now - self.sync_t < every:   # (waited for, or suspect: at each look)
            sync = self.d.clock_sync()
            self.sync, self.sync_t = (sync if isinstance(sync, bool) else None), now
            self.hand = (self.d.clock_why() or None) if self.sync is False else None
            now = self.now()   # (chrony may have stepped the clock while it was asked: the time noted is the one after)
        if self.sync and (at is None or not 0 <= now - at < CLOCK_NOTE_S):   # (a clock that can be trusted and stepped
            at = now                                                         # back is right)
        # (wrong only where the night runner checks the clock: without chrony it records whatever the clock)
        n["clock"] = {"synchronized": self.sync, "at": at, "wrong": bool(suspect and not self.sync and self.d.clock_checked()),
                      "long": self.sync is not True and bool(self.hand or self.d.up_long()), "sid": sid, "why": self.hand}
        return n["clock"]

    def reopens(self, s, k, e, now):
        """The evening k (e: what the history says of it) is one a setting of the clock by hand opens again: given
        for done, an evening of the schedule s (nothing would record another one again), and its night is not over
        by the clock of now. A night that ended at its end ("time") was recorded as long as asked, also when that end
        was moved from Monitor: its end is when it ended. An evening without night has no end."""
        if not isinstance(e, dict) or not e.get("done") or (s.get("first") and k < s["first"]) or (s.get("last") and k > s["last"]):
            return False
        end, at = sane(e.get("end")), sane(e.get("ended_at"))
        if end is not None and at is not None and e.get("ended_by") == "time":
            end = min(end, at)
        return end is not None and end > now + MIN_LEFT_S

    def clock_was_set(self, n, s, h, now):
        """The clock was set by hand since the last look (manual time source; n["clock_set"]: the setting the notes
        know of). A setting needs the night stopped, and may move the clock by hours or days: what the clock of
        before noted is looked at again. The clock is asked at once, and the evenings given for done whose night is
        not over by the clock of now are open again (reopens): the night that was stopped to set the clock is started
        again, and an evening recorded under a wrong date is not taken for done when it comes. Looked at once the
        night that ended is accounted for (step()), never while one runs. True when the clock was set."""
        at = self.d.clock_set()
        if at is False:   # the note cannot be read now: nothing is known, and what was known stands
            return False
        # (the first look that knows of settings has nothing to look at again; what this scheduler saw stands for notes
        # that could not be written)
        known = n["clock_set"] if "clock_set" in n else at if self.set_seen is ... else self.set_seen
        n["clock_set"] = self.set_seen = at
        if at is None or at == known:
            return False
        self.sync_t = None
        for k in sorted(h):
            e = h[k]
            if self.reopens(s, k, e, now):
                print("the clock was set by hand: the evening of %s, noted %s by the clock of before, is open again"
                      % (k, e.get("outcome") or "done"), flush=True)
                e.update(done=False, started=None, last_outcome=e.get("outcome"), outcome=None, stopped=None, retry_at=None,
                         tries=0, reopened=now)
        return True

    def end(self, n, status, **kw):
        """Nothing more to do: said, and the unit no longer starts at boot."""
        self.save(n, status=status, waiting=None, next=None, **kw)
        self.d.disable()
        return None

    def adopt(self, h, now, running, r):
        """The night the plan of the runner tells of, when the notes do not know it: the scheduler died while it
        started it, the notes were lost, or its unit resumed a night given for interrupted. It becomes the night of
        its evening again."""
        pl = self.d.plan() or {}
        ps = pl.get("schedule")
        date, pid = (ps.get("date") if isinstance(ps, dict) else None), pl.get("plan_id")
        if not pid or not isinstance(date, str) or not DATE_RE.fullmatch(date):
            return
        e = h.get(date) or {}
        if e.get("closed") == pid or (e.get("started") and not e.get("outcome") and e.get("plan_id") == pid):
            return   # known: accounted for, or followed
        over = r.get("plan_id") == pid and r.get("status") in nightrun.STATUS_FINAL
        try:
            recent = (dt.datetime.fromtimestamp(now, dt.timezone.utc).date() - day(date)).days <= ADOPT_DAYS
        except ValueError:
            return
        if not (running or (over and recent)):
            return
        e = h.setdefault(date, e)
        e.update(started=e.get("started") or now, outcome=None, done=False, plan_id=pid, out=pl.get("out"), retry_at=None,
                 gone_since=None, starting=None, sid=e.get("sid") or ps.get("id"), ended_by=None, ended_at=None)
        if not e.get("end"):
            try:
                e["end"] = dt.datetime.strptime(pl.get("until"), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
            except (TypeError, ValueError):
                pass

    def retry_s(self, e):
        return RETRY_S if e.get("tries", 1) <= TRIES_FAST else RETRY_LONG_S

    def step(self):
        """One look: decide, act, note. Returns the seconds to sleep before the next one, None when the scheduler has
        nothing more to do (stopped, or past its last evening), "again" when a night has just ended (it then starts
        itself again, with the code of the day)."""
        s, why = load(self.rid)
        n = notes(self.rid)
        if s is None:
            self.save(n, waiting="its schedule cannot be read now (%s)" % why)
            return TICK_S
        if not s:
            return self.end(n, "stopped")
        sid = s.get("schedule_id")
        if s.get("stopped"):
            return self.end(n, "stopped", schedule_id=sid)
        n["schedule_id"] = sid
        now, h = self.now(), n["history"]
        running, r = self.d.running(), self.d.run_state() or {}
        self.adopt(h, now, running, r)
        # --- the night of the schedule: going on, or how it ended ---
        cur = next((k for k in sorted(h, reverse=True) if h[k].get("started") and not h[k].get("outcome")), None)
        if (running or cur) and (self.mounted is None or not 0 <= time.monotonic() - self.mounted < MOUNT_S):
            self.mounted = time.monotonic()
            self.d.mount()
        if running:
            if cur:
                h[cur]["gone_since"] = None
            # (a clock that gets synchronized during the night: said; a night of this schedule, resumed, that waits
            # for a clock that went back in time: said too, and kept, for the nights after it)
            self.look_at_clock(n, now, sid, bool(cur and h[cur].get("sid") == sid and r.get("clock_behind") is True))
            self.save(n, status="recording", waiting=None, date=cur, next=None)
            return TICK_S
        if cur:
            e = h[cur]
            if r.get("plan_id") == e.get("plan_id") and r.get("status") in nightrun.STATUS_FINAL:
                e.update(outcome=r["status"], detail=r.get("outcome") or r.get("error"), ended=now, closed=e.get("plan_id"))
                if r.get("clock_behind") is True and e.get("sid") == sid:   # it ended while it waited for a clock that
                    self.look_at_clock(n, now, sid, True)                    # went back in time
                t = nightrun.when(r.get("driver_ended")) or nightrun.when(r.get("ended"))   # (not the time of this look:
                t = now if t is None or t > now else t                                    # the scheduler may come late)
                e.update(ended_by=r.get("ended_by"), ended_at=t)
                by_itself = r["status"] != "finished" or r.get("ended_by") == "driver"
                if by_itself and self.d.stop_asked(e.get("plan_id")):
                    # Stop night came while the night ended by itself: not started again against the Stop
                    e.update(stopped=True, detail="%s (Stop night was asked while it ended)" % (e.get("detail") or r["status"]))
                elif r["status"] == "finished" and r.get("ended_by") == "disk":
                    # its disk was full, and Start asked to stop then: this evening is over, the next one is tried
                    e.update(stopped=True, outcome="disk full")
                elif r["status"] == "finished" and r.get("ended_by") == "driver" and t < (e.get("end") or 0) - MIN_LEFT_S:
                    # the camera driver ended by itself with the code of a clean end (the end of its input) long before
                    # the end of the night: not the night that was asked for. Tried again, as a night that failed
                    e.update(outcome="ended early", detail="the camera driver ended by itself (exit code 0) at %s, before "
                             "the end of the night (%s)" % (iso(t), iso(e["end"])))
            else:   # its runner is gone without an outcome: its unit may resume it (a restart of the machine)
                since = e.get("gone_since")
                if not since or not self.born <= since <= now:   # (noted before this start of the scheduler, or by
                    since = now                                  # a clock that stepped back: waited for from now)
                if now < (e.get("end") or 0) and now - since < RESUME_WAIT_S:
                    e["gone_since"] = since
                    self.save(n, status="recording", waiting="the night runner to resume the night", date=cur)
                    return TICK_S
                e.update(outcome="interrupted", detail="its night runner ended without saying how", ended=now)
                if r.get("plan_id") == e.get("plan_id") and r.get("clock_behind") is True and e.get("sid") == sid:
                    self.look_at_clock(n, now, sid, True)
                if self.d.stop_asked(e.get("plan_id")):   # (nothing started it again to say so: no systemd, or its limit)
                    e.update(stopped=True, detail="its night runner ended without saying how (Stop night was asked)")
            # ended as planned or stopped from Campaign: done. Else tried again while the night lasts
            e["done"] = e["outcome"] == "finished" or e.get("stopped") is True
            if not e["done"]:
                e.update(started=None, last_outcome=e["outcome"], outcome=None, error=e.get("detail"), retry_at=now + self.retry_s(e))
            # (not noted: looked at again, without starting itself again in a loop)
            return "again" if self.save(n, status="waiting", waiting=None, date=None) else TICK_S
        # --- the next night ---
        self.clock_was_set(n, s, h, now)
        ck = self.look_at_clock(n, now, sid)
        by_hand = "the clock of the machine to be set by hand: %s" % ck["why"] if ck.get("why") else None   # (manual time source)
        pos, why = self.position(now)
        if not 0 <= self.now() - now < STEP_S:   # the clock was set while it was asked (chrony stepped it): nothing is
            return 1.0                           # decided with the time read before, the look is made again
        # (error=None in these waits: no night is tried, the failure of an earlier try is not said as one that goes on)
        if ck["wrong"]:
            self.save(n, status="waiting", next=None, error=None, waiting=by_hand or "the clock of the machine to be synchronized: it "
                      "said a time before the last one %s" % ("it was synchronized at (%s)" % iso(ck["at"]) if ck["at"] is not None
                                                              else "its night wrote"))
            return TICK_S
        if not pos:
            self.save(n, status="waiting", waiting=why, next=None, error=None)
            return TICK_S
        # Not synchronized, nor set by hand (manual time source): the night runner refuses the night, unless the
        # schedule was made with "Start even if the clock is not synchronized", the camera is simulated, or there is
        # no chrony to ask. Then the clock is used as it is, once chrony (or systemd) has had the time to synchronize
        # it; at once with a manual time source
        if ck["synchronized"] is False:
            sim = s["simulated"] if "simulated" in s else (self.d.plan() or {}).get("simulated")   # (a schedule of before)
            if not (ck["long"] and ((s.get("request") or {}).get("force") or sim or not self.d.clock_checked())):
                self.save(n, status="waiting", waiting=by_hand or "the clock of the machine to be synchronized", next=None, error=None)
                return TICK_S
        for k, e in h.items():   # the evenings whose night is over and was not recorded to its end: said
            if not e.get("done") and isinstance(e.get("end"), (int, float)) and now > e["end"] - MIN_LEFT_S:
                e.update(done=True, outcome="failed" if e.get("out") else "skipped", detail=e.get("error"), ended=now, retry_at=None)
        date, night, passed = next_night(s, pos, now, done_of(h))
        tw = s.get("twilight") or twilight.DEFAULT
        for k in passed:   # the evenings without night up to the next one: said once
            if twilight.evening(now, pos["lon"]).isoformat() >= k and (h.get(k) or {}).get("sid") != sid:
                h[k] = {"done": True, "outcome": "skipped", "ended": now, "sid": sid, "detail": "no night: the Sun does not go %g "
                        "degrees under the horizon (%s twilight)" % (twilight.TWILIGHTS[tw], tw)}
        if night is None:
            if ck["synchronized"] is False:   # (a clock that is wrong must not end a schedule for good)
                self.save(n, status="waiting", waiting="the clock of the machine to be %s, before the schedule ends"
                          % ("set by hand" if by_hand else "synchronized"), next=None, error=None)
                return TICK_S
            if self.d.by_hand() and any(self.reopens(s, k, e, now) for k, e in h.items()):
                # manual time source: a night is stopped to set the clock, and the setting opens its evening again
                # (clock_was_set). The schedule stays for it until that night is over
                self.save(n, status="waiting", waiting=STOPPED_WAIT, next=None, error=None)
                return TICK_S
            n["ended"] = sid
            return self.end(n, "ended")
        nxt = {"date": date, "start": night["start"], "end": night["end"], "start_iso": iso(night["start"]), "end_iso": iso(night["end"]),
               "site": pos}
        if now < night["start"]:
            self.save(n, status="waiting", waiting=None, next=nxt, error=None)
            return max(1.0, min(TICK_S, night["start"] - now))
        e = h.setdefault(date, {})
        if e.get("sid") != sid:   # an evening another schedule tried: this one starts afresh (the night that was
            closed = e.get("closed")   # accounted for stays so: adopt())
            e.clear()
            e.update({"sid": sid}, **({"closed": closed} if closed else {}))
        retry_at = e.get("retry_at") or 0
        if now < retry_at <= now + RETRY_LONG_S:   # (further away: noted by a clock that stepped back since)
            self.save(n, status="waiting", waiting="the next try of this night", next=nxt, error=e.get("error"))
            return max(1.0, min(TICK_S, retry_at - now))
        e.update(start=night["start"], end=night["end"], tries=e.get("tries", 0) + 1, site=pos, starting=now, done=False, outcome=None,
                 ended_by=None, ended_at=None)   # (how a try of before ended says nothing of this one: reopens())
        extra = {"site": pos, "schedule": {"id": sid, "date": date, "twilight": tw, "margin_s": s.get("margin_s") or 0,
                                           "dusk": night["dusk"], "dawn": night["dawn"],
                                           "clock_synchronized": ck["synchronized"]}}   # (when its start was decided)
        self.save(n, status="waiting", waiting="the start of the night", next=nxt)   # noted before the start
        self.starting = True
        try:
            code, obj = self.d.start(dict(s.get("request") or {}, night=date, until=until_text(night["end"])), extra)
            obj = obj if isinstance(obj, dict) else {}
        except Exception as x:   # a fault of the start itself must not end the schedule
            code, obj = 500, {"error": "%s: %s" % (type(x).__name__, x)}
        finally:
            self.starting = False
        if code == 200:
            e.update(started=now, out=obj.get("out"), plan_id=(self.d.plan() or {}).get("plan_id"), error=None, retry_at=None,
                     gone_since=None, starting=None)
            self.save(n, status="recording", waiting=None, date=date, next=None, error=None)
            return TICK_S
        e.update(error=str(obj.get("error") or code)[:500], retry_at=now + self.retry_s(e), starting=None)
        self.save(n, status="waiting", waiting="the next try of this night", next=nxt, error=e["error"])
        return float(TICK_S)

    def loop(self):
        def exit_code():   # asked to end while its schedule goes on (a kill): a failure, its unit starts it again
            try:
                return 1 if active(self.rid) else 0
            except Exception:
                return 1

        def term(signum, frame):
            self.asked_to_end = True
            if not self.starting:   # (a night being started is started to its end, and noted)
                raise SystemExit(exit_code())
        signal.signal(signal.SIGTERM, term)
        code, seen = code_sig(), None
        while True:
            try:
                d = self.step()
            except Exception:   # whatever it is, the schedule goes on: said, and looked at again
                traceback.print_exc()
                sys.stderr.flush()
                d = TICK_S
            if d is None:
                return 0
            if self.asked_to_end:
                return exit_code()
            new = code_sig()
            if new != code:   # MeteorLink was updated: started again with the new code, once its files are still
                if seen and seen[0] == new and time.monotonic() - seen[1] >= CODE_STABLE_S:
                    d = "again"
                elif not seen or seen[0] != new:
                    seen = (new, time.monotonic())
            if d == "again":
                print("starting itself again (a night ended, or the code of MeteorLink changed)", flush=True)
                os.execv(sys.executable, [sys.executable, "-B"] + sys.argv)
            time.sleep(d)


def main(rid):
    """campaign.py schedule --runner <rid>: the scheduler of one camera, until its schedule ends or is stopped."""
    os.makedirs(os.path.dirname(lock_path(rid)), exist_ok=True)
    fd = os.open(lock_path(rid), os.O_RDWR | os.O_CREAT, 0o600)   # one scheduler per camera (closed by os.execv, taken again)
    t0 = time.monotonic()
    while True:   # (the dashboard tries this lock for an instant to know whether a scheduler lives: tried again)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if time.monotonic() - t0 > LOCK_WAIT_S:
                print("another scheduler runs for %s: this one ends" % rid, flush=True)
                return 1   # a failure: its unit tries again later, and the schedule is never left without a scheduler
            time.sleep(0.2)
    try:
        os.ftruncate(fd, 0)
        os.pwrite(fd, b"%d\n" % os.getpid(), 0)
    except OSError:
        pass
    s = read(rid)
    print("scheduler of the nights of %s (pid %d)" % (s.get("camera_name") or rid, os.getpid()), flush=True)
    CFG.update({k: v for k, v in (s.get("cfg") or {}).items() if k in CFG_KEYS})   # as the dashboard that wrote it
    return Scheduler(rid).loop()


# ------------------------------------------------ Campaign's side -------------------------------------------------- #

def unit_text():
    return """# systemd user unit of the scheduler of the nights of MeteorLink Campaign: written by Campaign when a schedule starts.
# One instance per camera. It starts the night of each evening (meteorlink-night@<camera>) and never records itself.
[Unit]
Description=MeteorLink schedule: the night of each evening
After=default.target
# never given up: a fault that lasts (a disk that is full, an update half done) is tried again when it is over
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStart=%s -B %s schedule --runner %%i
Restart=on-failure
RestartSec=30
# a night being started is started to its end before the scheduler ends
TimeoutStopSec=300
# the scheduler alone: the night it started lives in its own unit and goes on
KillMode=process

[Install]
WantedBy=default.target
""" % (nightctl.unit_quote(sys.executable), nightctl.unit_quote(os.path.join(HERE, "campaign.py")))


def scheduler_alive(rid):
    """A scheduler holds the lock of this camera."""
    try:
        fd = os.open(lock_path(rid), os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def scheduler_pid(rid):
    try:
        with open(lock_path(rid)) as f:
            pid = int(f.read(32).strip() or 0)
    except (OSError, ValueError):
        return None
    return pid if pid > 0 and nightrun.alive(pid) and "schedule" in nightrun.command_of(pid) else None


def launch_scheduler(rid):
    """Start the scheduler of rid (its unit, else a process in a session of its own). Returns an error or None."""
    if nightctl.has_systemd():
        path = os.path.join(nightctl.UNIT_DIR, UNIT)
        try:
            os.makedirs(nightctl.UNIT_DIR, exist_ok=True)
            if (open(path).read() if os.path.exists(path) else None) != unit_text():
                with open(path + ".tmp", "w") as fo:
                    fo.write(unit_text())
                os.replace(path + ".tmp", path)
                run(["systemctl", "--user", "daemon-reload"], timeout=20)
        except OSError as e:
            return "cannot write the unit %s: %s" % (path, e)
        unit = unit_of(rid)
        run(["systemctl", "--user", "enable", unit], timeout=20)
        run(["systemctl", "--user", "reset-failed", unit], timeout=10)
        rc, out = run(["systemctl", "--user", "restart", "--no-block", unit], timeout=30)   # (it reads the new schedule at once)
        return None if rc == 0 else "systemctl --user restart %s: %s" % (unit, out.strip()[-300:])
    if scheduler_alive(rid):
        return None   # it reads the schedule again at its next look
    log = open(os.path.join(os.path.dirname(paths(rid)[0]), "schedule_console.log"), "ab")
    subprocess.Popen([sys.executable, "-B", os.path.join(HERE, "campaign.py"), "schedule", "--runner", rid],
                     stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, cwd=HERE)
    return None


def create(p):
    """POST /api/schedule: what Start sends for one camera, plus schedule: {first, last, twilight, margin_min}. Checked
    as a start is (the camera, its settings, the folder), for the first night of the schedule; then written, and the
    scheduler of the camera started. A schedule of the same camera is replaced: the new one is for the next night."""
    from meteorlink.campaign import checks, launch
    sch, err = check(p.get("schedule"))
    if err:
        return 400, {"error": err}
    if p.get("cameras") is not None:
        return 400, {"error": "a schedule is for one camera: one request per camera"}
    if p.get("out"):
        return 400, {"error": "a schedule records each night in the folder of the nights: no folder of its own (out)"}
    if not isinstance(p.get("camera"), str):
        return 400, {"error": "camera: the camera of the schedule"}
    request = {k: v for k, v in p.items() if k not in NOT_KEPT}
    if len(json.dumps(request)) > REQUEST_MAX:
        return 400, {"error": "the request of the schedule is too large"}
    pos, why = site.position(checks.GPS.get(), remember=True)
    if not pos:
        return 400, {"error": why}
    now = time.time()
    date, night, _ = next_night(sch, pos, now)
    if night is None:
        return 400, {"error": "no night in this schedule: its last evening is past, or the Sun does not go %g degrees under the "
                              "horizon at this place on these dates (%s twilight)" % (twilight.TWILIGHTS[sch["twilight"]], sch["twilight"])}
    plan, err = launch.plan_of(dict(request, night=date, until=until_text(night["end"])), unattended="schedule")
    if err:
        return 400, {"error": err}
    fold = launch._chosen_folder(request)
    if fold:   # the folder of the nights as chosen now: never another one, the evening its disk is not there
        request["folder"] = fold["path"]
    rid = nightctl.rid_for(plan.get("camera_key"), plan.get("camera_name"))
    if nightctl.running(rid=rid) and not nightctl.plan(rid).get("schedule"):
        return 409, {"error": "camera %s records a night started by hand: stop it first" % plan.get("camera_name")}
    # what is promised is what the scheduler will do: an evening this camera recorded already is not recorded again
    date, night, _ = next_night(sch, pos, now, done_of(notes(rid)["history"]))
    if night is None:
        return 400, {"error": "no night left in this schedule: the night of its last evening was recorded already, or stopped"}
    s = dict(sch, schedule_id=uuid.uuid4().hex[:12], created=now, created_iso=iso(now), runner=rid, request=request,
             camera_key=plan.get("camera_key"), camera_name=plan.get("camera_name"), cfg={k: CFG.get(k) for k in CFG_KEYS},
             simulated=bool(plan.get("simulated")))   # (a simulated camera starts whatever the clock: nightrun.Runner.clock)
    nightrun.write_json(paths(rid)[0], s)
    err = launch_scheduler(rid)
    if err:
        return 500, {"error": "the schedule is written, but its scheduler did not start: %s. Send it again, or stop it" % err}
    return 200, {"ok": True, "runner": rid, "camera_name": s["camera_name"],
                 "next": {"date": date, "start": iso(night["start"]), "end": iso(night["end"])}, "site": pos}


def stop(p):
    """POST /api/schedule/stop {runner}: no more nights for this camera. The night going on is not stopped (Stop night
    does it)."""
    rid = p.get("runner")
    if not isinstance(rid, str) or not re.fullmatch(nightrun.RUNNER_RE, rid):
        return 400, {"error": "runner: the id of the camera of the schedule"}
    s, why = load(rid)
    if s is None:   # its file cannot be read: its scheduler waits for ever and starts no night. Put aside, and stopped
        try:
            os.replace(paths(rid)[0], paths(rid)[0] + ".unreadable")
        except OSError as e:
            return 500, {"error": "the schedule of this camera cannot be read (%s) nor put aside (%s)" % (why, e)}
    elif not s:
        return 409, {"error": "no schedule for this camera"}
    elif not s.get("stopped"):
        nightrun.write_json(paths(rid)[0], dict(s, stopped=iso(time.time())))
    if nightctl.has_systemd():
        run(["systemctl", "--user", "disable", "--now", unit_of(rid)], timeout=30)
    else:
        pid = scheduler_pid(rid)
        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    t0 = time.time()
    while scheduler_alive(rid) and time.time() - t0 < 10:
        time.sleep(0.2)
    n = notes(rid)
    if n.get("status") != "stopped" and not scheduler_alive(rid):   # (stopped before its next look: said for it)
        nightrun.write_json(paths(rid)[1], dict(n, status="stopped", waiting=None, next=None, updated=time.time()))
    return 200, {"ok": True, "runner": rid, "night_running": nightctl.running(rid=rid)}


SYSTEMD = Cached(300, nightctl.has_systemd)   # asked by every status


def linger():
    """The services of this user start with the machine and outlive its sessions (loginctl enable-linger): without
    it a scheduler stops when the last session is closed, and is not there after a restart. The test of the Machine
    tab and of install.sh. None: nothing says (no systemd)."""
    if not SYSTEMD.get():
        return None
    try:
        import pwd
        return os.path.exists("/var/lib/systemd/linger/" + pwd.getpwuid(os.getuid()).pw_name)
    except (ImportError, KeyError, OSError):
        return None


def remove(p):
    """POST /api/schedule/remove {runner}: a schedule that is stopped or ended leaves the list. What its evenings were
    stays in the notes (an evening recorded is not recorded again by a later schedule)."""
    rid = p.get("runner")
    if not isinstance(rid, str) or not re.fullmatch(nightrun.RUNNER_RE, rid):
        return 400, {"error": "runner: the id of the camera of the schedule"}
    s, why = load(rid)
    if s is None:
        return 409, {"error": "the schedule of this camera cannot be read now (%s)" % why}
    if not s:
        return 200, {"ok": True, "runner": rid}
    if active(rid):
        return 409, {"error": "this schedule goes on: cancel it first"}
    try:
        os.remove(paths(rid)[0])
    except FileNotFoundError:
        pass
    return 200, {"ok": True, "runner": rid}


PREVIEW = {}   # the last preview computed, and what it was computed from
DEAD = {}      # runner: when its scheduler was first seen not running (monotonic), while it stays so
DEAD_S = 90


def preview(q):
    """GET /api/schedule/preview?first=&last=&twilight=&margin_min=: the nights such a schedule would record from
    here, before it is made (Start): {"site", "why_none", "nights": [the next three], "error"}."""
    def one(k):
        return (q.get(k) or [""])[0].strip()
    try:
        margin = float(one("margin_min") or 0)
    except ValueError:
        margin = float("nan")
    sch, err = check({"first": one("first"), "last": one("last"), "twilight": one("twilight") or None, "margin_min": margin})
    from meteorlink.campaign import checks
    pos, why = site.position(checks.GPS.get())
    out = {"site": pos, "why_none": why, "nights": [], "error": err}
    if err or not pos:
        return out
    # the evenings this camera recorded already, or that were stopped: the schedule will not record them again
    # (its runner is found as create() finds it: a schedule taken out of the list left its notes)
    rid = nightctl.rid_for(one("camera"), None) if one("camera") else None
    done = done_of(notes(rid)["history"]) if rid and re.fullmatch(nightrun.RUNNER_RE, rid) else []
    now, skipped = time.time(), []
    key = (json.dumps(sch, sort_keys=True), round(pos["lat"], 3), round(pos["lon"], 3), pos.get("source"), tuple(done), int(now // 60))
    last = PREVIEW.get("last")      # every page left on Start asks again: computed once a minute (a place and dates
    if last and last[0] == key:     # without night go through a year of evenings)
        return last[1]
    done = list(done)
    for _ in range(3):
        date, night, passed = next_night(sch, pos, now, done)
        skipped += [k for k in passed if k not in skipped]
        if night is None:
            break
        out["nights"].append({"date": date, "start": night["start"], "end": night["end"], "start_iso": iso(night["start"]),
                              "end_iso": iso(night["end"]), "now": night["start"] <= now})
        done.append(date)
    out["no_night"] = skipped[:10]   # evenings without night for this twilight, before the last night listed
    PREVIEW["last"] = (key, out)   # (one write: another thread reads the key and its answer together)
    return out


def problems(v, now=None):
    """What is wrong with the schedule a view tells of: [(level, message, key)] for the notification center."""
    now = time.time() if now is None else now
    who, out = "schedule of %s" % (v.get("camera_name") or v.get("runner")), []
    if not v.get("active"):
        return out
    if v.get("unreadable"):
        return [("error", "%s: its file cannot be read (%s), no night will start: cancel it (Monitor) and make it again "
                 "from Start" % (who, v["unreadable"]), "sched-unreadable|@%s" % v["runner"])]
    if v.get("linger") is False:
        out.append(("warn", "%s: linger is off for this user, so its scheduler stops when the last session is closed (SSH, "
                    "desktop) and is not started with the machine: no night would start. 'loginctl enable-linger', or "
                    "install.sh (step linger)" % who, "sched-linger|@%s" % v["runner"]))
    if not v.get("scheduler_alive"):
        # not seen for DEAD_S in a row: it starts itself again after each night, and systemd takes 30 s to start it again
        if v.get("dead_s", DEAD_S + 1) > DEAD_S and now - (v.get("created_t") or 0) > DEAD_S:
            out.append(("error", "%s: its scheduler does not run, no night will start (Logs, systemd services; cancel the "
                        "schedule and make it again from Start)" % who, "sched-dead|@%s" % v["runner"]))
        return out
    ck = v.get("clock") if isinstance(v.get("clock"), dict) else {}
    waits = bool(v.get("status") == "waiting" and v.get("waiting") and "next try" not in v["waiting"] and "start of the night" not in v["waiting"]
                 and v["waiting"] != STOPPED_WAIT)
    # (waited for before the schedule ends: nothing left to record, said as a schedule that waits)
    on_clock = waits and "clock of the machine" in v["waiting"] and "before the schedule ends" not in v["waiting"]
    wrong, long = ck.get("wrong") is True, ck.get("long") is True   # (long: not at the start of the machine, when
    hand = ck["why"] if isinstance(ck.get("why"), str) and ck["why"] else None   # chrony has not had its time yet)
    if hand and (wrong or on_clock) and long:   # manual time source: the clock set by hand was lost, or never set
        out.append(("error", "%s: no night starts until the clock of the machine is set: %s. Its nights start again by "
                    "themselves once it is" % (who, hand), "sched-clock|@%s" % v["runner"]))
    elif wrong and long and not v.get("night_clock_wrong"):   # (a night that waits for that clock says it itself, an
        at = sane(ck.get("at"))                                 # error too: status.camera_alerts)
        out.append(("error", "%s: the clock of the machine is wrong: it is not synchronized, and said a time before %s (a machine "
                    "without a clock battery, after a power cut?). No night starts or resumes until it is synchronized (a GPS "
                    "fix, Internet: Machine > Time). With no source of time: stop the night that waits, then choose Manual as "
                    "the time source and set the time (Machine tab, Time): the night of this evening is started again"
                    % (who, "%s, when it last was" % iso(at) if at is not None else "the last one its night wrote"),
                    "sched-clock|@%s" % v["runner"]))
    elif on_clock and long:
        out.append(("error", "%s: the clock of the machine is still not synchronized, long after the machine started (no GPS fix, no "
                    "Internet): no night starts until it is. With no source of time: choose Manual as the time source and set the "
                    "time (Machine tab, Time). To record by a clock that is not checked, make the schedule again with 'Start "
                    "even if the clock is not synchronized' ticked" % who, "sched-clock|@%s" % v["runner"]))
    elif ck.get("synchronized") is False and long and not waits and not wrong and not v.get("night_waits"):
        out.append(("warn", "%s: the clock of the machine %s: its nights are recorded all the same, by a clock that may be wrong, "
                    "and so are the times they write" % (who, "is set by hand and cannot be trusted (%s)" % hand if hand else
                                                         "is not synchronized (no GPS fix, no Internet)"), "sched-clock|@%s" % v["runner"]))
    if waits and not (on_clock and long):
        out.append(("warn", "%s is waiting: %s" % (who, v["waiting"]), "sched-wait|@%s" % v["runner"]))
    if v.get("error") and v.get("status") == "waiting":
        out.append(("error", "%s: tonight's night does not start, tried again every few minutes: %s" % (who, v["error"]),
                    "sched-try|@%s" % v["runner"]))
    last = (v.get("history") or [])[-1:] or [{}]
    if last[0].get("outcome") in ("skipped", "failed", "disk full") and "no night" not in str(last[0].get("detail")) \
            and now - (last[0].get("ended") or 0) < 86400:
        out.append(("warn", "%s: the night of %s was %s: %s" % (who, last[0].get("date"), "not recorded" if last[0]["outcome"] == "skipped"
                    else "not recorded to its end", last[0].get("detail") or "no reason noted"), "sched-skip|%s@%s" % (last[0].get("date"), v["runner"])))
    return out


def view(rid):
    """What the page shows of the schedule of a camera, None when it has none."""
    s, why = load(rid)
    if s is None:   # there is one, that cannot be read: shown, so that it can be cancelled
        return {"runner": rid, "camera_name": nightctl.plan(rid).get("camera_name") or rid, "camera_key": None, "unreadable": why,
                "active": True, "scheduler_alive": scheduler_alive(rid), "night_running": nightctl.running(rid=rid),
                "systemd": SYSTEMD.get(), "linger": linger(), "unit": unit_of(rid), "history": [], "status": None, "next": None}
    if not s:
        DEAD.pop(rid, None)
        return None
    n = notes(rid)
    h = n.get("history") or {}
    alive, act = scheduler_alive(rid), active(rid)
    if alive or not act:
        DEAD.pop(rid, None)
    dead_s = 0 if alive or not act else time.monotonic() - DEAD.setdefault(rid, time.monotonic())
    return {"runner": rid, "camera_key": s.get("camera_key"), "camera_name": s.get("camera_name"), "schedule_id": s.get("schedule_id"),
            "first": s.get("first"), "last": s.get("last"), "twilight": s.get("twilight"), "margin_s": s.get("margin_s"),
            "created": s.get("created_iso"), "created_t": s.get("created"), "stopped": s.get("stopped"), "active": act,
            "night_running": nightctl.running(rid=rid), "systemd": SYSTEMD.get(), "linger": linger(), "unit": unit_of(rid),
            "clock": n.get("clock") if isinstance(n.get("clock"), dict) else None,
            # its night, going on, waits before it records (a resume); for a clock that went back in time (nightrun.Runner.clock)
            "night_waits": bool(nightctl.running(rid=rid) and (nightctl.state(rid) or {}).get("waiting")),
            "night_clock_wrong": bool(nightctl.running(rid=rid) and (nightctl.state(rid) or {}).get("clock_wrong") is True),
            "scheduler_alive": alive, "dead_s": round(dead_s), "status": n.get("status"), "waiting": n.get("waiting"), "error": n.get("error"),
            "next": n.get("next"), "date": n.get("date"), "updated": n.get("updated_iso"),
            "history": [dict(h[k], date=k) for k in sorted(h)[-60:]]}


def views():
    """GET /api/schedule: the schedules of every camera, those stopped or ended too."""
    out = []
    try:
        names = sorted(os.listdir(nightctl.nights_dir()))
    except OSError:
        names = []
    for rid in names:
        try:
            v = view(rid)
        except ValueError:
            continue
        if v:
            out.append(v)
    return {"schedules": out}
