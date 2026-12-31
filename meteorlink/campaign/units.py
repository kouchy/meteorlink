"""The systemd units the campaign relies on, as systemd tells them now (Logs): the dashboard, the night runner of each
camera, the scheduler of the nights of each camera that has a schedule, the services MeteorLink installs for the machine (power meter, speed of the processor,
port 80, country of the Wi-Fi) and the ones that keep the clock and the network, with the processor and
the memory each one takes (its control group: every process it started). Read-only (systemctl show, /sys/fs/cgroup).

A night that runs also says its programs, one by one (`procs`: the runner, the camera driver, FMDT, the keeper, the encoder, the GPS
log), and the works a night leaves behind when it ends are listed while they run (the last pass of the keeper, the
packing of the logs of FMDT, a buffer removed from Monitor): units of their own, made by systemd-run."""

import os
import re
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
# the works that outlive the night that started them (nightrun.py, keepleft.py): units made by systemd-run --collect,
# which systemd forgets when they end
AFTER = (("meteorlink-keep-", "keeper, last pass", True), ("meteorlink-encode-", "encoder, last pass", True),
         ("meteorlink-pack-", "logs of FMDT, packing", True),
         ("meteorlink-keepleft-", "buffer left, removal", False))   # True: named after the runner of its night
MEMBERS = (("runner", "night runner"), ("driver", "camera driver"), ("fmdt", "FMDT"), ("gps", "GPS log"), ("keeper", "keeper"), ("encoder", "encoder"))
SCRIPTS = {"nightrun.py": "night runner", "keeper.py": "keeper", "encoder.py": "encoder", "logz.py": "logs of FMDT, packing", "gpspipe": "GPS log"}
try:
    CLK_TCK = os.sysconf("SC_CLK_TCK")
except (OSError, ValueError, AttributeError):
    CLK_TCK = 100
PROC = "/proc"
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
    Read in its control group, so every process of the service counts: the driver and FMDT of a night.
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


def _btime():
    """When the machine started, as the kernel says it now: it moves with the clock when the clock is set (a machine
    that starts with a wrong time), so it is read each time and not kept. 0 when it cannot be read."""
    try:
        with open("%s/stat" % PROC) as f:
            return next(int(line.split()[1]) for line in f if line.startswith("btime"))
    except (OSError, ValueError, StopIteration, IndexError):
        return 0


def _pid(pid, boot):
    """(seconds of processor, bytes of memory of its own, when it started, its command line) of a process; None when
    it is gone. The memory is the one of the process (RssAnon), as for a service."""
    try:
        with open("%s/%d/stat" % (PROC, pid)) as f:
            fields = f.read().rsplit(")", 1)[1].split()
        cpu, start = (int(fields[11]) + int(fields[12])) / CLK_TCK, boot + int(fields[19]) / CLK_TCK
        with open("%s/%d/cmdline" % (PROC, pid), "rb") as f:
            argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
    except (OSError, ValueError, IndexError):
        return None
    mem = None
    try:
        with open("%s/%d/status" % (PROC, pid)) as f:
            for line in f:
                if line.startswith("RssAnon:"):   # "RssAnon:      4660 kB"
                    mem = int(line.split()[1]) * 1024
                    break
    except (OSError, ValueError, IndexError):
        pass
    return cpu, mem, start, argv


def _name(argv):
    """What a program of a night is called when the runner did not say it: by its script, else its file."""
    names = [os.path.basename(a) for a in argv[:3]]
    for n in names:
        if n in SCRIPTS:
            return SCRIPTS[n]
    if names and names[0].startswith("python") and len(names) > 1:
        return names[1]
    return names[0] if names else "?"


def members(d, state, now):
    """The programs of a night that runs: every process of its control group, named by what the runner says of them
    (run.json: its pid, the driver's, FMDT's, the GPS log's, the keeper's), else by its command line. The runner first,
    then in the order they started. [] for what cannot be read."""
    cg = d.get("ControlGroup") or ""
    if not cg.startswith("/") or ".." in cg or len(cg) < 2:
        return []
    try:
        with open(os.path.join(CGROUP, cg.lstrip("/"), "cgroup.procs")) as f:
            pids = [int(x) for x in f.read().split()]
    except (OSError, ValueError):
        return []
    known = dict((state or {}).get("pids") or {}, **{k: ((state or {}).get(k) or {}).get("pid") for k in ("keeper", "encoder")})
    by_pid = {known.get(k): what for k, what in MEMBERS if known.get(k)}
    out, boot = [], _btime()
    for pid in pids:
        p = _pid(pid, boot)
        if p is None:
            continue
        cpu, mem, start, argv = p
        what = by_pid.get(pid) or _name(argv)
        if pid not in by_pid and what == MEMBERS[0][1] and known.get("runner") in pids:
            continue   # a child of the runner about to become another program: it still has its command line
        n = re.search(r"_run_(\d+)(?:/|$)", " ".join(argv)) if what == "FMDT" else None   # the folder of its logs
        out.append({"pid": pid, "what": what + (" (run %s)" % n.group(1) if n else ""), "since": int(start) if boot else None,
                    "cpu": rate("%s#%d" % (d["Id"], pid), cpu, now), "mem": mem})
    rank = {what: i for i, (_, what) in enumerate(MEMBERS)}
    return sorted(out, key=lambda m: (rank.get(m["what"].split(" (")[0], len(rank)), m["since"] or 0, m["pid"]))


def _after(rids):
    """The works of the end of a night that run now: {unit: what}. Units of a moment, found by their name."""
    patterns = [a[0] + "*" for a in AFTER]
    text = run(["systemctl", "--user", "list-units", "--all", "--plain", "--no-legend", "--"] + patterns, timeout=8)[1]
    out = {}
    for line in (text or "").splitlines():
        unit = (line.split() or [""])[0]
        for prefix, what, named in AFTER:
            if unit.startswith(prefix) and unit.endswith(".service"):
                rest = unit[len(prefix):]
                rid = next((r for r in sorted(filter(None, rids), key=len, reverse=True) if rest.startswith(r + "-")), None) if named else None
                cam = (nightctl.plan(rid) or {}).get("camera_name") if rid else None
                out[unit] = "%s%s" % (what, " (%s)" % cam if cam else "")
    return out


def _show(names, user):
    cmd = ["systemctl"] + (["--user"] if user else []) + ["show", "--timestamp=unix", "--property=" + ",".join(PROPS)]
    return parse_show(run(cmd + ["--"] + list(names), timeout=8)[1])


def _read():
    if not shutil.which("systemctl"):
        return {"systemd": False, "units": []}
    what = {u: "dashboard" for u in DASHBOARD}
    rids, nights = nightctl.runner_ids(), {}
    for rid in rids:
        cam = (nightctl.plan(rid) or {}).get("camera_name")
        what[nightctl.unit_of(rid)] = "night of %s" % cam if cam else "night"
        nights[nightctl.unit_of(rid)] = rid
    try:
        after = _after(rids)
    except Exception:   # (never the table for the works of the end)
        after = {}
    what.update(after)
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
            if d["Id"] in after and d.get("ActiveState") == "inactive":
                continue   # a work that ended: systemd is about to forget it (one that failed too, most of the time)
            units.append({"unit": d["Id"], "user": user, "what": wanted.get(d["Id"], d.get("Description")),
                          "active": d.get("ActiveState"), "sub": d.get("SubState"), "result": d.get("Result"),
                          "enabled": d.get("UnitFileState"), "restarts": int(d.get("NRestarts") or 0), "level": level(d),
                          # (a work of the end of a night writes in the log of the runner of its night, not in a journal)
                          "journal": (user or d["Id"].startswith(JOURNAL)) and d["Id"] not in after,
                          "cpu": rate(d["Id"], cpu, now), "mem": mem,
                          "since": stamp(d.get("ActiveEnterTimestamp" if on else "InactiveEnterTimestamp"))})
            if on and d["Id"] in nights:   # a night that runs: its programs, one by one
                try:
                    units[-1]["procs"] = members(d, nightctl.state(nights[d["Id"]]), now)
                except Exception:   # (never the table for a program that left meanwhile)
                    units[-1]["procs"] = []
    seen = {u["unit"] for u in units} | {"%s#%d" % (u["unit"], m["pid"]) for u in units for m in u.get("procs", ())}
    for gone in set(SAMPLES) - seen:   # a camera removed, a program that ended: its reading does not stay for ever
        del SAMPLES[gone]
    return {"systemd": True, "units": units}


UNITS = Cached(1, _read)   # several pages may ask it every second
