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
    return [k for k, e in h.items() if e.get("done") and e.get("outcome") == "finished"]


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

    def position(self):
        from meteorlink.campaign import checks
        c = site.config()
        return site.position(None if c["force"] and c["lat"] is not None else checks.check_gps(), remember=True)

    def clock_ok(self, strict=False):
        """The clock may be used: synchronized, or nothing here can tell, or (not strict) the machine has been up for
        long. strict: before what cannot be undone (ending the schedule for good)."""
        from meteorlink.campaign import checks
        c = checks.check_clock()
        if c.get("ok") or (not c.get("available") and c.get("system_sync") is not False):   # (no chrony, and systemd
            return True                                                                    # does not say it is not)
        if strict:
            return False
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
        self.clock = False             # the clock was found good once: not asked again by this process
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
                 gone_since=None, starting=None, sid=e.get("sid") or ps.get("id"))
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
            self.save(n, status="recording", waiting=None, date=cur, next=None)
            return TICK_S
        if cur:
            e = h[cur]
            if r.get("plan_id") == e.get("plan_id") and r.get("status") in nightrun.STATUS_FINAL:
                e.update(outcome=r["status"], detail=r.get("outcome") or r.get("error"), ended=now, closed=e.get("plan_id"))
            else:   # its runner is gone without an outcome: its unit may resume it (a restart of the machine)
                since = e.get("gone_since")
                if not since or not self.born <= since <= now:   # (noted before this start of the scheduler, or by
                    since = now                                  # a clock that stepped back: waited for from now)
                if now < (e.get("end") or 0) and now - since < RESUME_WAIT_S:
                    e["gone_since"] = since
                    self.save(n, status="recording", waiting="the night runner to resume the night", date=cur)
                    return TICK_S
                e.update(outcome="interrupted", detail="its night runner ended without saying how", ended=now)
            # ended as planned or stopped from Campaign: done. Else tried again while the night lasts
            e["done"] = e["outcome"] == "finished"
            if not e["done"]:
                e.update(started=None, last_outcome=e["outcome"], outcome=None, error=e.get("detail"), retry_at=now + self.retry_s(e))
            # (not noted: looked at again, without starting itself again in a loop)
            return "again" if self.save(n, status="waiting", waiting=None, date=None) else TICK_S
        # --- the next night ---
        pos, why = self.position(now)
        if not pos:
            self.save(n, status="waiting", waiting=why, next=None)
            return TICK_S
        self.clock = self.clock or self.d.clock_ok()
        if not self.clock:
            self.save(n, status="waiting", waiting="the clock of the machine to be synchronized", next=None)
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
            if not self.d.clock_ok(strict=True):   # (a clock that is wrong must not end a schedule for good)
                self.save(n, status="waiting", waiting="the clock of the machine to be synchronized, before the schedule ends", next=None)
                return TICK_S
            n["ended"] = sid
            return self.end(n, "ended")
        nxt = {"date": date, "start": night["start"], "end": night["end"], "start_iso": iso(night["start"]), "end_iso": iso(night["end"]),
               "site": pos}
        if now < night["start"]:
            self.save(n, status="waiting", waiting=None, next=nxt, error=None)
            return max(1.0, min(TICK_S, night["start"] - now))
        e = h.setdefault(date, {})
        if e.get("sid") != sid:   # an evening another schedule tried: this one starts afresh
            e.clear()
            e["sid"] = sid
        retry_at = e.get("retry_at") or 0
        if now < retry_at <= now + RETRY_LONG_S:   # (further away: noted by a clock that stepped back since)
            self.save(n, status="waiting", waiting="the next try of this night", next=nxt, error=e.get("error"))
            return max(1.0, min(TICK_S, retry_at - now))
        e.update(start=night["start"], end=night["end"], tries=e.get("tries", 0) + 1, site=pos, starting=now, done=False, outcome=None)
        extra = {"site": pos, "schedule": {"id": sid, "date": date, "twilight": tw, "margin_s": s.get("margin_s") or 0,
                                           "dusk": night["dusk"], "dawn": night["dawn"]}}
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
    plan, err = launch.plan_of(dict(request, night=date, until=until_text(night["end"])))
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
             camera_key=plan.get("camera_key"), camera_name=plan.get("camera_name"), cfg={k: CFG.get(k) for k in CFG_KEYS})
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
    if not v.get("scheduler_alive"):
        # not seen for DEAD_S in a row: it starts itself again after each night, and systemd takes 30 s to start it again
        if v.get("dead_s", DEAD_S + 1) > DEAD_S and now - (v.get("created_t") or 0) > DEAD_S:
            out.append(("error", "%s: its scheduler does not run, no night will start (Logs, systemd services; cancel the "
                        "schedule and make it again from Start)" % who, "sched-dead|@%s" % v["runner"]))
        return out
    if v.get("status") == "waiting" and v.get("waiting") and "next try" not in v["waiting"] and "start of the night" not in v["waiting"]:
        out.append(("warn", "%s is waiting: %s" % (who, v["waiting"]), "sched-wait|@%s" % v["runner"]))
    if v.get("error") and v.get("status") == "waiting":
        out.append(("error", "%s: tonight's night does not start, tried again every few minutes: %s" % (who, v["error"]),
                    "sched-try|@%s" % v["runner"]))
    last = (v.get("history") or [])[-1:] or [{}]
    if last[0].get("outcome") in ("skipped", "failed") and "no night" not in str(last[0].get("detail")) \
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
                "systemd": SYSTEMD.get(), "unit": unit_of(rid), "history": [], "status": None, "next": None}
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
            "night_running": nightctl.running(rid=rid), "systemd": SYSTEMD.get(), "unit": unit_of(rid),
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
