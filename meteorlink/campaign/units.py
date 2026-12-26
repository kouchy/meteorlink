"""The systemd units the campaign relies on, as systemd tells them now (Logs): the dashboard, the night runner of each
camera, the scheduler of the nights of each camera that has a schedule, the services MeteorLink installs for the machine (power meter, speed of the processor,
port 80, country of the Wi-Fi) and the ones that keep the clock and the network, with the processor and
the memory each one takes (its control group: every process it started). Read-only (systemctl show, /sys/fs/cgroup)."""

import os
import shutil
import time

from meteorlink.campaign import nightctl
from meteorlink.core import Cached, run

PROPS = ("Id", "Description", "LoadState", "ActiveState", "SubState", "Result", "NRestarts", "UnitFileState",
         "ActiveEnterTimestamp", "InactiveEnterTimestamp", "ControlGroup", "CPUUsageNSec", "MemoryCurrent")
CGROUP = "/sys/fs/cgroup"
RATE_MIN_S = 0.5   # two readings closer than this do not make a rate: the one told before is kept
SAMPLES = {}       # unit -> (when, seconds of processor, rate): the reading before, of the units listed now only
DASHBOARD = ("meteorlink-campaign.service",)
SYSTEM = (("meteorlink-power.service", "power meter"), ("meteorlink-cpu.service", "speed of the processor"),
          ("meteorlink-http.service", "port 80 to the dashboard"), ("meteorlink-wifi-country.service", "country of the Wi-Fi"),
          ("gpsd.service", "GPS receiver"), ("chrony.service", "clock"), ("NetworkManager.service", "network"))
JOURNAL = ("chrony", "gpsd", "meteorlink-")   # the system services whose journal the page shows: not the network's,
                                              # which names the Wi-Fi networks around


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


def _number(v):
    """A counter of `systemctl show`: None for '[not set]', and for the 2^64 - 1 systemd gives when it does not count."""
    v = (v or "").strip()
    return int(v) if v.isdigit() and int(v) < 2 ** 63 else None


def _stat(path, key):
    """The value of `key` in a file of a control group made of 'key value' lines (cpu.stat, memory.stat)."""
    try:
        with open(path) as f:
            for line in f:
                k, _, v = line.partition(" ")
                if k == key:
                    return int(v)
    except (OSError, ValueError):
        pass
    return None


def usage(d):
    """(seconds of processor since it started, bytes of memory) of a unit that runs, None for what cannot be told.
    Read in its control group, so every process of the service counts: the driver, FMDT and the encoders of a night.
    The memory is the one of the processes (anon): the files the kernel keeps in memory, which a night that writes
    its video fills by gigabytes and gives back when asked, are not counted. Else what systemd says, files included."""
    cg = d.get("ControlGroup") or ""
    cpu = mem = None
    if cg.startswith("/") and ".." not in cg and len(cg) > 1:
        base = os.path.join(CGROUP, cg.lstrip("/"))
        us = _stat(os.path.join(base, "cpu.stat"), "usage_usec")
        cpu = None if us is None else us / 1e6
        mem = _stat(os.path.join(base, "memory.stat"), "anon")
    if cpu is None:
        ns = _number(d.get("CPUUsageNSec"))
        cpu = None if ns is None else ns / 1e9
    if mem is None:
        mem = _number(d.get("MemoryCurrent"))
    return cpu, mem


def rate(unit, cpu, now):
    """Percent of one core the unit took since the reading before (100: a core kept busy; more with several cores);
    None for the first reading, and when the counter went back (the service was started again)."""
    if cpu is None:
        SAMPLES.pop(unit, None)
        return None
    old = SAMPLES.get(unit)
    if old and now - old[0] < RATE_MIN_S and cpu >= old[1]:
        return old[2]
    pct = round(100 * (cpu - old[1]) / (now - old[0]), 1) if old and cpu >= old[1] and now > old[0] else None
    SAMPLES[unit] = (now, cpu, pct)
    return pct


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
    units, now = [], time.monotonic()
    for user, wanted in ((True, what), (False, dict(SYSTEM))):
        for d in _show(wanted, user):
            if d.get("LoadState") != "loaded":
                continue   # not installed on this machine
            on = d.get("ActiveState") in ("active", "deactivating")
            cpu, mem = usage(d) if on and d.get("SubState") != "exited" else (None, None)   # exited: a setting applied once
            units.append({"unit": d["Id"], "user": user, "what": wanted.get(d["Id"], d.get("Description")),
                          "active": d.get("ActiveState"), "sub": d.get("SubState"), "result": d.get("Result"),
                          "enabled": d.get("UnitFileState"), "journal": user or d["Id"].startswith(JOURNAL), "restarts": int(d.get("NRestarts") or 0), "level": level(d),
                          "cpu": rate(d["Id"], cpu, now), "mem": mem,
                          "since": stamp(d.get("ActiveEnterTimestamp" if on else "InactiveEnterTimestamp"))})
    for gone in set(SAMPLES) - {u["unit"] for u in units}:   # a camera removed: its reading does not stay for ever
        del SAMPLES[gone]
    return {"systemd": True, "units": units}


UNITS = Cached(1, _read)   # several pages may ask it every second
