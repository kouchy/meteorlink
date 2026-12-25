"""The systemd units the campaign relies on, as systemd tells them now (Logs): the dashboard, the night runner of each
camera, the scheduler of the nights of each camera that has a schedule, and the services of the machine that keep the clock and the network. Read-only (systemctl show)."""

import shutil

from meteorlink.campaign import nightctl
from meteorlink.core import Cached, run

PROPS = ("Id", "Description", "LoadState", "ActiveState", "SubState", "Result", "NRestarts", "UnitFileState",
         "ActiveEnterTimestamp", "InactiveEnterTimestamp")
DASHBOARD = ("meteorlink-campaign.service",)
SYSTEM = (("gpsd.service", "GPS receiver"), ("chrony.service", "clock"), ("NetworkManager.service", "network"))


def parse_show(text):
    """The answer of `systemctl show` for several units: a dict per unit (blocks separated by an empty line)."""
    out = []
    for block in text.strip().split("\n\n"):
        d = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        if d.get("Id"):
            out.append(d)
    return out


def stamp(v):
    """'@1797952455' (--timestamp=unix) as a Unix time, None for a state never entered."""
    v = (v or "").strip().lstrip("@")
    return int(v) if v.isdigit() and int(v) > 0 else None


def level(d):
    """How a state reads: error (it failed), warn (systemd is starting it again), ok (it runs), '' (it does not run,
    which is normal for a night that is over)."""
    if d.get("ActiveState") == "failed":
        return "error"
    if d.get("SubState") == "auto-restart":
        return "warn"
    return "ok" if d.get("ActiveState") == "active" else ""


def _show(names, user):
    cmd = ["systemctl"] + (["--user"] if user else []) + ["show", "--timestamp=unix", "--property=" + ",".join(PROPS)]
    return parse_show(run(cmd + ["--"] + list(names), timeout=8)[1])


def _read():
    if not shutil.which("systemctl"):
        return {"systemd": False, "units": []}
    what = {u: "dashboard" for u in DASHBOARD}
    for rid in nightctl.runner_ids():
        cam = (nightctl.plan(rid) or {}).get("camera_name")
        what[nightctl.unit_of(rid)] = "night of %s" % cam if cam else "night"
    from meteorlink.campaign import schedule
    for v in schedule.views()["schedules"]:   # the scheduler of the nights of each camera that has a schedule
        what[v["unit"]] = "schedule of %s" % (v.get("camera_name") or v["runner"])
    units = []
    for user, wanted in ((True, what), (False, dict(SYSTEM))):
        for d in _show(wanted, user):
            if d.get("LoadState") != "loaded":
                continue   # not installed on this machine
            on = d.get("ActiveState") in ("active", "deactivating")
            units.append({"unit": d["Id"], "user": user, "what": wanted.get(d["Id"], d.get("Description")),
                          "active": d.get("ActiveState"), "sub": d.get("SubState"), "result": d.get("Result"),
                          "enabled": d.get("UnitFileState"), "journal": user or d["Id"].startswith(("chrony", "gpsd")), "restarts": int(d.get("NRestarts") or 0), "level": level(d),
                          "since": stamp(d.get("ActiveEnterTimestamp" if on else "InactiveEnterTimestamp"))})
    return {"systemd": True, "units": units}


UNITS = Cached(1, _read)   # several pages may ask it every second
