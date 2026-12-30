"""Campaign's side of the night runners (meteorlink/campaign/nightrun.py): write the plan of a night, start its runner
in its own systemd user unit, read what it says, ask it to stop or to restart FMDT.

One runner per camera that records: several cameras record at the same time, each with its runner, its plan and
its state in STATE_DIR/nights/<runner>/ (<runner>: an id made of the name of the camera, kept for that camera). The
template unit meteorlink-night@.service is written by Campaign at each start (its ExecStart names this copy of
MeteorLink); its instance meteorlink-night@<runner>.service is enabled, so that systemd starts the runner again after
a crash of the runner or a restart of the machine: the runner itself decides whether the night is resumed
(nightrun.Runner.decide). Stopping or restarting the dashboard never touches it. Without systemd (macOS, a container)
the runner is started in a session of its own: it outlives the dashboard too, but nothing starts it again.

STATE_DIR/night/ and meteorlink-night.service: the one runner of before; still read (a night of before shows in
Monitor), never started again; its unit is disabled at the first start of a runner.
"""

import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid

from meteorlink.campaign import nightrun
from meteorlink.core import HERE, STATE_DIR, iso, run

UNIT = "meteorlink-night@.service"         # the template: one instance per runner
LEGACY_UNIT = "meteorlink-night.service"   # the one runner of before
UNIT_DIR = os.path.expanduser("~/.config/systemd/user")


def unit_of(rid):
    return "meteorlink-night@%s.service" % rid if rid else LEGACY_UNIT


def files(rid=None):
    if rid and not re.fullmatch(nightrun.RUNNER_RE, rid):   # never a path made of what a request sent
        raise ValueError("runner id %r" % rid)
    return nightrun.files(STATE_DIR, rid)


def nights_dir():
    return os.path.join(STATE_DIR, "nights")


def runner_ids():
    """The runners that have a plan: their ids, sorted; None for the one runner of before (STATE_DIR/night/)."""
    out = []
    try:
        names = sorted(os.listdir(nights_dir()))
    except OSError:
        names = []
    for n in names:
        if re.fullmatch(nightrun.RUNNER_RE, n) and os.path.isfile(os.path.join(nights_dir(), n, "plan.json")):
            out.append(n)
    if os.path.isfile(files(None)["plan"]):
        out.append(None)
    return out


def rid_for(key, name):
    """The runner of a camera ("driver:id"): the one that recorded it last, or the one of its schedule (schedule.py: a
    camera may have a schedule before its first night), else a new id made of its name."""
    for rid in runner_ids():
        if rid and plan(rid).get("camera_key") == key:
            return rid
    try:
        names = sorted(os.listdir(nights_dir()))
    except OSError:
        names = []
    for rid in names:
        if re.fullmatch(nightrun.RUNNER_RE, rid) and \
                (nightrun.read_json(os.path.join(nights_dir(), rid, "schedule.json"), {}) or {}).get("camera_key") == key:
            return rid
    base = re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (name or "camera").lower())).strip("-")[:40] or "camera"
    if not re.match(r"[a-z0-9]", base):
        base = "camera-" + base
    taken = set(r for r in runner_ids() if r)
    try:
        taken |= set(os.listdir(nights_dir()))
    except OSError:
        pass
    rid, k = base, 2
    while rid in taken:
        rid, k = "%s-%d" % (base, k), k + 1
    return rid


def unit_quote(s):
    """A word of a systemd command line: quoted, \\ and \" escaped, % doubled (a path with a space or a %)."""
    return '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")


def unit_text():
    return """# systemd user unit of the night runner of MeteorLink Campaign: written by Campaign at each start of a night.
# The night (camera driver, FMDT, GPS log) lives here, never in the unit of the dashboard (meteorlink-campaign).
# Started again after a crash of the runner, and at boot: the runner resumes the night when its plan says so.
[Unit]
Description=MeteorLink night: camera driver, FMDT, GPS log
After=default.target
StartLimitIntervalSec=600
StartLimitBurst=5

[Service]
Type=simple
ExecStart=%s %s run --state-dir %s --runner %%i
Restart=on-failure
RestartSec=5
# SIGTERM to the runner only: it stops the driver, lets FMDT write its tracks, then ends
KillMode=mixed
TimeoutStopSec=300

[Install]
WantedBy=default.target
""" % (unit_quote(sys.executable), unit_quote(os.path.join(HERE, "nightrun.py")), unit_quote(STATE_DIR))


def has_systemd():
    return bool(shutil.which("systemctl")) and run(["systemctl", "--user", "show-environment"], timeout=5)[0] == 0


def plan(rid=None):
    return nightrun.read_json(files(rid)["plan"], {}) or {}


def state(rid=None, p=None):
    """What the runner of the last plan of rid says (run.json), {} when no night was ever planned. p: that plan, for
    who has just read it."""
    p = plan(rid) if p is None else p
    r = nightrun.read_json(files(rid)["run"], {}) or {}
    return r if r.get("plan_id") and r.get("plan_id") == p.get("plan_id") else {}


def runner_alive(r):
    return nightrun.alive((r.get("pids") or {}).get("runner"))


def running(r=None, rid=None):
    """The night of a runner is going on: it is alive and has not ended its night. No r nor rid: any runner."""
    if r is None and rid is None:
        return any(running(rid=x) for x in runner_ids() if x) or running(state(None))
    r = r if r is not None else state(rid)
    return bool(r) and r.get("status") not in nightrun.STATUS_FINAL + ("interrupted",) and runner_alive(r)


def running_ids():
    """The runners recording now (None: the one of before)."""
    return [x for x in runner_ids() if running(state(x))]


def retire_legacy():
    """The unit of the one runner of before: disabled once it records no more (it would start it again at boot)."""
    if not os.path.exists(os.path.join(UNIT_DIR, LEGACY_UNIT)) or running(state(None)):
        return
    p, r = plan(None), state(None)
    if (p.get("restart_after_reboot") and r.get("status") not in nightrun.STATUS_FINAL
            and (nightrun.plan_end(p) is None or nightrun.plan_end(p) > time.time())):
        return   # interrupted, to be resumed at the next boot by that unit: kept until its night is over
    run(["systemctl", "--user", "disable", LEGACY_UNIT], timeout=20)
    try:
        os.remove(os.path.join(UNIT_DIR, LEGACY_UNIT))
    except OSError:
        pass


def start(new_plan, rid):
    """Write the plan of the runner rid and start it; returns (plan_id, error)."""
    if not rid or not re.fullmatch(nightrun.RUNNER_RE, rid):
        return None, "runner id %r: %s" % (rid, nightrun.RUNNER_RE)
    f = files(rid)
    new_plan = dict(new_plan, plan_id=uuid.uuid4().hex[:12], created=time.time(), created_iso=iso(time.time()),
                    boot_id=nightrun.boot_id(), runner=rid)   # a plan of another boot never starts a night by itself
    os.makedirs(f["dir"], exist_ok=True)
    for k in ("stop", "live", "paused", "end"):   # nothing of the night before
        try:
            os.remove(f[k])
        except FileNotFoundError:
            pass
    nightrun.write_json(f["plan"], new_plan)
    if has_systemd():
        retire_legacy()
        unit = unit_of(rid)
        path = os.path.join(UNIT_DIR, UNIT)
        try:
            os.makedirs(UNIT_DIR, exist_ok=True)
            old = open(path).read() if os.path.exists(path) else None
            if old != unit_text():
                with open(path + ".tmp", "w") as fo:
                    fo.write(unit_text())
                os.replace(path + ".tmp", path)
                run(["systemctl", "--user", "daemon-reload"], timeout=20)
        except OSError as e:
            return None, "cannot write the unit %s: %s" % (path, e)
        run(["systemctl", "--user", "enable", unit], timeout=20)   # at boot: the runner decides to resume or not
        run(["systemctl", "--user", "reset-failed", unit], timeout=10)
        rc, out = run(["systemctl", "--user", "start", unit], timeout=30)
        if rc != 0:
            return None, "systemctl --user start %s: %s" % (unit, out.strip()[-300:])
    else:
        path = os.path.join(f["dir"], "runner_console.log")
        cut_console(path)
        with open(path, "ab") as log:   # (the runner keeps its own copy of the file: this one is closed)
            subprocess.Popen([sys.executable, os.path.join(HERE, "nightrun.py"), "run", "--state-dir", STATE_DIR, "--runner", rid],
                             stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, cwd=HERE)
    return new_plan["plan_id"], None


CONSOLE_MAX = 1 << 20   # runner_console.log (without systemd): cut to its second half when a start finds it larger


def cut_console(path, limit=None):
    """The console of the runners of nights started without systemd is one file that every start adds to: kept under
    `limit` bytes (its last half stays, from the start of a line). Never raises: a start does not wait for it."""
    limit = CONSOLE_MAX if limit is None else limit
    try:
        if os.path.getsize(path) <= limit:
            return
        with open(path, "rb") as fi:
            fi.seek(-(limit // 2), os.SEEK_END)
            tail = fi.read()
        tail = tail[tail.find(b"\n") + 1:]
        with open(path + ".tmp", "wb") as fo:
            fo.write(tail)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def wait_started(plan_id, rid, timeout=20):
    """The state of the runner once it records or refused (or after timeout s): run.json."""
    t0 = time.time()
    r = {}
    while time.time() - t0 < timeout:
        r = nightrun.read_json(files(rid)["run"], {}) or {}
        if r.get("plan_id") == plan_id and r.get("status") in ("running",) + nightrun.STATUS_FINAL:
            return r
        time.sleep(0.25)
    return r if r.get("plan_id") == plan_id else {}


def stop(rid, force=False):
    """Ask the runner rid to stop its night: stop.json, then SIGTERM. Returns the pid signalled or None. Once asked,
    only force (Force the stop) signals it again: a second SIGTERM kills the driver at once."""
    p, r = plan(rid), state(rid)
    if not p:
        return None
    if not force and ((nightrun.read_json(files(rid)["stop"], {}) or {}).get("plan_id") == p.get("plan_id")):
        return (r.get("pids") or {}).get("runner")   # asked already (another page): nothing more
    if not force and r.get("status") == "stopping":   # at its end, by the runner itself: a SIGTERM now would kill the driver
        # Noted all the same, without a signal: the runner reads it when it says how the night ended. A night of a
        # schedule whose driver ended by itself, or failed, is then not started again against the Stop
        try:
            nightrun.write_json(files(rid)["stop"], {"plan_id": p.get("plan_id"), "t": time.time(), "t_iso": iso(time.time()), "force": False})
        except OSError:
            pass
        return (r.get("pids") or {}).get("runner")
    try:
        nightrun.write_json(files(rid)["stop"], {"plan_id": p.get("plan_id"), "t": time.time(), "t_iso": iso(time.time()),
                                                 "force": bool(force)})
    except OSError:   # the internal disk full: the night is stopped anyway (marked interrupted, not stopped from here)
        pass
    pid = (r.get("pids") or {}).get("runner")
    if nightrun.alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)   # a second one while it stops: the driver is killed (Force the stop)
        except ProcessLookupError:
            return None
        return pid
    return None


def signal_runner(sig, rid):
    pid = (state(rid).get("pids") or {}).get("runner")
    if nightrun.alive(pid):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            return None
        return pid
    return None


def fmdt_restart(rid):
    """New values in fmdt_live.json, or the pause file changed: the runner restarts FMDT (SIGUSR1)."""
    return signal_runner(signal.SIGUSR1, rid)


def fmdt_retry(rid):
    """FMDT given up after a crash loop: try it again (SIGUSR2)."""
    return signal_runner(signal.SIGUSR2, rid)


def ack_file():
    return os.path.join(nights_dir(), "acknowledged.json")


def acknowledged():
    """{error id: when} of every runner (the file of the one runner of before too)."""
    return dict(nightrun.read_json(files(None)["ack"], {}) or {}, **(nightrun.read_json(ack_file(), {}) or {}))


def acknowledge(error_ids):
    """The operator has seen these failures of the night: they no longer sound nor show as alerts (kept on the disk:
    a restart of Campaign does not raise them again)."""
    a = acknowledged()
    for e in error_ids:
        a[e] = iso(time.time())
    os.makedirs(nights_dir(), exist_ok=True)
    nightrun.write_json(ack_file(), dict(list(a.items())[-200:]))
