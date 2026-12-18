"""Time source of the machine (Machine tab, section Chrony): what chrony can follow, what it is set to follow, and
the change of one for the other.

The choice is between two sources and is never automatic: the GPS, or NTP servers (those that came with the system,
or addresses given by the operator, which take their place). The source that is not chosen stays watched
(noselect). The files of chrony are only read here; they are written by system/meteorlink-timesource, a small
program installed once as root (install step timesource) and run through pkexec.
"""

import json
import os
import re
import subprocess

ETC = "/etc/chrony"
GPS_CONF = "conf.d/gps.conf"
UBUNTU = "sources.d/ubuntu-ntp-pools.sources"
CUSTOM = "sources.d/meteorlink.sources"
HELPER = "/usr/local/sbin/meteorlink-timesource"
ACQUISITION = "basler_meteor"
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")
IPV6 = re.compile(r"[0-9A-Fa-f:]{2,39}")
MAX_SERVERS = 8
STATES = {"*": "followed", "+": "combined", "-": "not combined", "?": "not usable", "x": "false ticker", "~": "too variable"}


def _run(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, text=True, errors="replace")
        return p.returncode, p.stdout
    except FileNotFoundError:
        return 127, "%s: not found" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "timeout after %ss" % timeout


def _lines(etc, rel, kinds):
    """(file is there, [(name, selectable)]) for the source lines of a file of chrony."""
    try:
        with open(os.path.join(etc, rel)) as f:
            text = f.read()
    except OSError:
        return False, []
    out = []
    for line in text.splitlines():
        w = line.split()
        if w and w[0] in kinds and len(w) > 1:
            out.append((w[1], "noselect" not in w))
    return True, out


def config(etc=ETC):
    """What the files of chrony say: which source may be followed, and the servers given by the operator."""
    _, gps = _lines(etc, GPS_CONF, ("refclock",))
    _, ubuntu = _lines(etc, UBUNTU, ("pool", "server"))
    custom_there, custom = _lines(etc, CUSTOM, ("pool", "server"))
    gps_on = any(sel for _, sel in gps)
    ntp_on = any(sel for _, sel in ubuntu + custom)
    mode = "gps" if gps_on and not ntp_on else "internet" if ntp_on and not gps_on else "both" if gps_on else "none"
    return {"mode": mode, "gps_configured": bool(gps), "ubuntu": not custom_there, "ubuntu_there": bool(ubuntu),
            "servers": [n for n, _ in custom], "ubuntu_servers": [n for n, _ in ubuntu]}


def sources(text):
    """The sources chrony knows, from `chronyc -n -c sources` (one CSV line per source):
    mode, state, name, stratum, poll, reach, last rx, adjusted offset, measured offset, error."""
    out = []
    for line in text.splitlines():
        f = line.strip().split(",")
        if len(f) < 10 or f[0] not in ("^", "=", "#"):
            continue
        try:
            reach = int(f[5], 8)
            item = {"kind": "gps" if f[0] == "#" else "ntp", "name": f[2], "state": f[1], "state_text": STATES.get(f[1], f[1]),
                    "stratum": int(f[3]), "reach": reach, "reachable": reach != 0,
                    "last_rx_s": None if f[6] in ("-", "") else int(f[6]),
                    "offset_s": float(f[8]) if reach else None, "error_s": float(f[9]) if reach else None}
        except ValueError:
            continue
        out.append(item)
    return out


def state(etc=ETC, running=None):
    """Everything the section shows. running: is an acquisition running (asked to the system when None)."""
    c = config(etc)
    rc, text = _run(["chronyc", "-n", "-c", "sources"], timeout=5)
    src = sources(text) if rc == 0 else []
    gps = [s for s in src if s["kind"] == "gps"]
    ntp = [s for s in src if s["kind"] == "ntp"]
    followed = next((s for s in src if s["state"] == "*"), None)
    if running is None:
        running = _run(["pgrep", "-x", ACQUISITION], timeout=5)[0] == 0
    helper = os.access(HELPER, os.X_OK)
    why = None if helper else "the program that changes the source is not installed (install/install.sh --only timesource)"
    if running:
        why = "an acquisition is running: the time source is not changed during a night"
    c.update(chrony=rc == 0, helper=helper, can_change=helper and not running, why_not=why,
             gps={"configured": c.pop("gps_configured"), "reachable": any(s["reachable"] for s in gps),
                  "offset_s": gps[0]["offset_s"] if gps else None, "error_s": gps[0]["error_s"] if gps else None,
                  "state": gps[0]["state"] if gps else None},
             internet={"reachable": sum(s["reachable"] for s in ntp), "sources": ntp,
                       "best_error_s": min((s["error_s"] for s in ntp if s["error_s"] is not None), default=None)},
             followed=followed and {"kind": followed["kind"], "name": followed["name"]})
    return c


def follows_choice(st):
    """Is chrony following the kind of source that was chosen? None when no single source is chosen."""
    if st["mode"] not in ("gps", "internet"):
        return None
    return bool(st["followed"]) and st["followed"]["kind"] == ("gps" if st["mode"] == "gps" else "ntp")


def check_servers(servers):
    """The list sent by the page, checked before it goes anywhere: None (the servers of Ubuntu) or addresses."""
    if servers is None:
        return None
    if not isinstance(servers, list) or not 1 <= len(servers) <= MAX_SERVERS:
        raise ValueError("1 to %d servers" % MAX_SERVERS)
    out = []
    for a in servers:
        if not isinstance(a, str) or len(a) > 253 or not (HOST.fullmatch(a) or (":" in a and IPV6.fullmatch(a))):
            raise ValueError("not a server address: %r (a host name or an IP address)" % str(a)[:80])
        if a.lower() in (x.lower() for x in out):
            raise ValueError("server given twice: %s" % a)
        out.append(a)
    return out


def change(p):
    """POST /api/machine/timesource {mode: gps|internet, servers: null|[addresses]}."""
    mode = p.get("mode")
    if mode not in ("gps", "internet"):
        return 400, {"error": "mode: gps or internet"}
    try:
        servers = check_servers(p.get("servers"))
    except ValueError as e:
        return 400, {"error": str(e)}
    st = state()
    if not st["can_change"]:
        return 409, {"error": st["why_not"]}
    what = "%s, %s" % (mode, "servers of Ubuntu" if servers is None else ", ".join(servers))
    print("time source: asked for %s" % what, flush=True)   # the journal of the service keeps every change
    rc, out = _run(["pkexec", HELPER, "set", mode, "ubuntu" if servers is None else ",".join(servers)], timeout=40)
    last = out.strip().splitlines()[-1] if out.strip() else ""
    try:
        res = json.loads(last)
    except ValueError:
        res = {"ok": False, "error": last[-300:] or "no answer (exit %d)" % rc}
    if rc != 0 or not res.get("ok"):
        hint = " (the polkit rule of the install step timesource lets this user run it)" if rc in (126, 127) else ""
        print("time source: NOT changed: %s" % (res.get("error") or "exit %d" % rc), flush=True)
        return 500, {"error": "the time source was not changed: %s%s" % (res.get("error") or "exit %d" % rc, hint)}
    print("time source: now %s (files changed: %s; chrony restarted: %s)" % (what, ", ".join(res.get("changed", [])) or "none",
                                                                            "yes" if res.get("restarted") else "no"), flush=True)
    return 200, dict(state(), changed=res.get("changed", []), restarted=res.get("restarted", False))
