"""Campaign's side of the night runner (meteorlink/campaign/nightrun.py): write the plan of a night, start the runner
in its own systemd user unit, read what it says, ask it to stop or to restart FMDT.

The unit, meteorlink-night.service, is written by Campaign at each start (its ExecStart names this copy of
MeteorLink) and enabled, so that systemd starts the runner again after a crash of the runner or a restart of the
machine: the runner itself decides whether the night is resumed (nightrun.Runner.decide). Stopping or restarting the
dashboard never touches it. Without systemd (macOS, a container) the runner is started in a session of its own: it
outlives the dashboard too, but nothing starts it again.
"""

import os
import shutil
import signal
import subprocess
import sys
import time
import uuid

from meteorlink.campaign import nightrun
from meteorlink.core import HERE, STATE_DIR, iso, run

UNIT = "meteorlink-night.service"
UNIT_DIR = os.path.expanduser("~/.config/systemd/user")


def files():
    return nightrun.files(STATE_DIR)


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
ExecStart=%s %s run --state-dir %s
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


def plan():
    return nightrun.read_json(files()["plan"], {}) or {}


def state():
    """What the runner of the last plan says (run.json), {} when no night was ever planned."""
    p = plan()
    r = nightrun.read_json(files()["run"], {}) or {}
    return r if r.get("plan_id") and r.get("plan_id") == p.get("plan_id") else {}


def runner_alive(r=None):
    r = r if r is not None else state()
    return nightrun.alive((r.get("pids") or {}).get("runner"))


def running(r=None):
    """A night is going on: its runner is alive and has not ended its night."""
    r = r if r is not None else state()
    return bool(r) and r.get("status") not in nightrun.STATUS_FINAL + ("interrupted",) and runner_alive(r)


def start(new_plan):
    """Write the plan and start the runner; returns (plan_id, error)."""
    f = files()
    new_plan = dict(new_plan, plan_id=uuid.uuid4().hex[:12], created=time.time(), created_iso=iso(time.time()),
                    boot_id=nightrun.boot_id())   # a plan of another boot never starts a night by itself
    os.makedirs(f["dir"], exist_ok=True)
    for k in ("stop", "live", "paused"):   # nothing of the night before
        try:
            os.remove(f[k])
        except FileNotFoundError:
            pass
    nightrun.write_json(f["plan"], new_plan)
    if has_systemd():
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
        run(["systemctl", "--user", "enable", UNIT], timeout=20)   # at boot: the runner decides to resume or not
        run(["systemctl", "--user", "reset-failed", UNIT], timeout=10)
        rc, out = run(["systemctl", "--user", "start", UNIT], timeout=30)
        if rc != 0:
            return None, "systemctl --user start %s: %s" % (UNIT, out.strip()[-300:])
    else:
        log = open(os.path.join(f["dir"], "runner_console.log"), "ab")
        subprocess.Popen([sys.executable, os.path.join(HERE, "nightrun.py"), "run", "--state-dir", STATE_DIR],
                         stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, cwd=HERE)
    return new_plan["plan_id"], None


def wait_started(plan_id, timeout=20):
    """The state of the runner once it records or refused (or after timeout s): run.json."""
    t0 = time.time()
    r = {}
    while time.time() - t0 < timeout:
        r = nightrun.read_json(files()["run"], {}) or {}
        if r.get("plan_id") == plan_id and r.get("status") in ("running",) + nightrun.STATUS_FINAL:
            return r
        time.sleep(0.25)
    return r if r.get("plan_id") == plan_id else {}


def stop(force=False):
    """Ask the runner to stop the night: stop.json, then SIGTERM. Returns the pid signalled or None. Once asked, only
    force (Force the stop) signals it again: a second SIGTERM kills the driver at once."""
    p, r = plan(), state()
    if not p:
        return None
    if not force and ((nightrun.read_json(files()["stop"], {}) or {}).get("plan_id") == p.get("plan_id")):
        return (r.get("pids") or {}).get("runner")   # asked already (another page, end_watch): nothing more
    try:
        nightrun.write_json(files()["stop"], {"plan_id": p.get("plan_id"), "t": time.time(), "t_iso": iso(time.time())})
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


def signal_runner(sig):
    pid = (state().get("pids") or {}).get("runner")
    if nightrun.alive(pid):
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            return None
        return pid
    return None


def fmdt_restart():
    """New values in fmdt_live.json, or the pause file changed: the runner restarts FMDT (SIGUSR1)."""
    return signal_runner(signal.SIGUSR1)


def fmdt_retry():
    """FMDT given up after a crash loop: try it again (SIGUSR2)."""
    return signal_runner(signal.SIGUSR2)


def acknowledged():
    return nightrun.read_json(files()["ack"], {}) or {}


def acknowledge(error_ids):
    """The operator has seen these failures of the night: they no longer sound nor show as alerts (kept on the disk:
    a restart of Campaign does not raise them again)."""
    a = acknowledged()
    for e in error_ids:
        a[e] = iso(time.time())
    nightrun.write_json(files()["ack"], dict(list(a.items())[-50:]))
