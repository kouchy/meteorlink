"""Time source of the machine (Machine tab, section Chrony): what chrony can follow, what it is set to follow, and
the change of one for the other.

The choice is between two sources and is never automatic: the GPS, or NTP servers (those that came with the system,
or addresses given by the operator, which take their place). The source that is not chosen stays watched
(noselect). The files of chrony are only read here; they are written by system/meteorlink-timesource, a small
program installed once as root (install step timesource) and run through pkexec.
"""

import ipaddress
import json
import os
import re
import subprocess
import threading
import time

ETC = "/etc/chrony"
GPS_CONF = "conf.d/gps.conf"
UBUNTU = "sources.d/ubuntu-ntp-pools.sources"
CUSTOM = "sources.d/meteorlink.sources"
DHCP_DIR = "/run/chrony-dhcp"   # servers given by a network through DHCP: only watched (install step timesource)
RTC_DIR = "/sys/class/rtc"      # the clocks a machine keeps while it is off (Linux)
HELPER = "/usr/local/sbin/meteorlink-timesource"
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")
MIN_INTERVAL_S = 10                     # two changes (two restarts of chrony) at least this far apart
CHANGE = {"lock": threading.Lock(), "last": -1e9}   # time.monotonic() of the last change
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
    except OSError as e:   # e.g. a program that became root through pkexec cannot be killed at the timeout
        return 126, "%s: %s" % (type(e).__name__, e)


def _lines(etc, rel, kinds):
    """(file is there, [(name, selectable)]) for the source lines of a file of chrony."""
    try:
        with open(os.path.join(etc, rel), errors="replace") as f:   # (a comment typed in another encoding)
            text = f.read()
    except OSError:
        return False, []
    out = []
    for line in text.splitlines():
        w = line.split()
        if w and w[0].lower() in kinds and len(w) > 1:   # chrony reads Server as server
            out.append((w[1], "noselect" not in w))
    return True, out


def rtc_kept(etc=ETC, rtc_dir=RTC_DIR):
    """chrony sets the clock the machine keeps while it is off: 'rtcsync' in chrony.conf, or in a file of its conf.d
    when chrony.conf names that folder ('confdir'). After a restart the machine starts from that clock: the night
    runner counts on it to tell a clock that went back in time (nightrun.Runner.keep_floor). True, False (no such
    line), or None: not known, or nothing to keep (no such clock on this machine, a file that cannot be read,
    'rtcfile': chrony follows that clock another way, 'include' or another 'confdir': more files than the ones read)."""
    def lines(path):
        with open(path, errors="replace") as f:   # (a comment typed in another encoding)
            return [w for w in (line.split() for line in f) if w]
    try:
        if not os.listdir(rtc_dir):
            return None
        conf, more = lines(os.path.join(etc, "chrony.conf")), False
        own = os.path.join(etc, "conf.d")
        for d in [d for w in conf if w[0].lower() == "confdir" for d in w[1:]]:
            if os.path.normpath(d) not in (own, os.path.join(ETC, "conf.d")):   # (etc: another root, for the tests)
                more = True
                continue
            try:
                names = sorted(n for n in os.listdir(own) if n.endswith(".conf"))
            except FileNotFoundError:
                names = []
            for n in names:
                more = more or any(w[0].lower() == "confdir" for w in lines(os.path.join(own, n)))   # (not followed)
                conf += lines(os.path.join(own, n))
    except OSError:
        return None
    first = {w[0].lower() for w in conf}
    return True if "rtcsync" in first else None if more or first & {"rtcfile", "include"} else False


def dhcp(folder=DHCP_DIR):
    """[(name, selectable)] of the servers that networks gave through DHCP (one file per interface)."""
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".sources") and not n.startswith(".")
                       and not os.path.islink(os.path.join(folder, n)))   # the files the root program manages
    except OSError:
        return []
    return [x for n in names for x in _lines(folder, n, ("pool", "server", "peer"))[1]]


def config(etc=ETC, dhcp_dir=DHCP_DIR, rtc_dir=RTC_DIR):
    """What the files of chrony say: which source may be followed, and the servers given by the operator. The
    servers given by DHCP do not count in the mode: they are listed apart, and dhcp_selectable says that one of them
    could be followed (written before the install step timesource, or by a DHCP client other than NetworkManager)."""
    _, gps = _lines(etc, GPS_CONF, ("refclock",))
    _, ubuntu = _lines(etc, UBUNTU, ("pool", "server"))
    custom_there, custom = _lines(etc, CUSTOM, ("pool", "server"))
    gps_on = any(sel for _, sel in gps)
    ntp_on = any(sel for _, sel in ubuntu + custom)
    mode = "gps" if gps_on and not ntp_on else "internet" if ntp_on and not gps_on else "both" if gps_on else "none"
    net = dhcp(dhcp_dir)
    return {"mode": mode, "gps_configured": bool(gps), "ubuntu": not custom_there, "ubuntu_there": bool(ubuntu),
            "rtc_kept": rtc_kept(etc, rtc_dir), "chrony_conf": os.path.join(etc, "chrony.conf"),
            "servers": [n for n, _ in custom], "ubuntu_servers": [n for n, _ in ubuntu],
            "dhcp": [{"name": n, "selectable": sel} for n, sel in net], "dhcp_selectable": any(sel for _, sel in net)}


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
    from_dhcp = {d["name"] for d in c["dhcp"]}   # only watched: they are not the Internet servers one can choose
    ntp = [s for s in src if s["kind"] == "ntp" and s["name"] not in from_dhcp]
    followed = next((s for s in src if s["state"] == "*"), None)
    if running is None:
        running = night_running()
    helper = os.access(HELPER, os.X_OK)
    why = None if helper else "the program that changes the source is not installed (install/install.sh --only timesource)"
    if running:
        why = "a night is running: the time source is not changed during a night"
    c.update(chrony=rc == 0, helper=helper, can_change=helper and not running, why_not=why,
             gps={"configured": c.pop("gps_configured"), "reachable": any(s["reachable"] for s in gps),
                  "offset_s": gps[0]["offset_s"] if gps else None, "error_s": gps[0]["error_s"] if gps else None,
                  "state": gps[0]["state"] if gps else None},
             internet={"reachable": sum(s["reachable"] for s in ntp), "sources": ntp,
                       "best_error_s": min((s["error_s"] for s in ntp if s["error_s"] is not None), default=None)},
             followed=followed and {"kind": followed["kind"], "name": followed["name"]})
    return c


def night_running(proc="/proc"):
    """The same test as the root program (system/meteorlink-timesource), so that the page and the program agree:
    the acquisition (not the camera preview, not a configuration) or the script of a night."""
    if not os.path.isdir(proc):
        return False
    for pid in os.listdir(proc):
        if not pid.isdigit():
            continue
        try:
            with open(os.path.join(proc, pid, "cmdline"), "rb") as f:
                argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        names = [os.path.basename(a) for a in argv[:3]]
        if names and names[0] == "basler_meteor_night" and "--configure-only" not in argv \
                and not any(a.startswith("/dev/shm/meteor_preview") for a in argv):
            return True
        if "nightrun.py" in names or "run_night.sh" in names:   # the night runner (run_night.sh: the nights before it)
            return True
    return False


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
        if not isinstance(a, str) or not a or len(a) > 253:
            raise ValueError("not a server address: %r (a host name or an IP address)" % str(a)[:80])
        if ":" in a or a.replace(".", "").isdigit():   # same rules as the root program
            if not re.fullmatch(r"[0-9A-Fa-f:.]+", a):   # no zone (fe80::1%eth0)
                raise ValueError("not an IP address: %r (digits, dots and colons only)" % a[:80])
            try:
                ip = ipaddress.ip_address(a)
            except ValueError:
                raise ValueError("not an IP address: %r" % a[:80])
            if ip.is_unspecified or ip.is_multicast:
                raise ValueError("not the address of a server: %s" % a)
            a = str(ip)
        elif not HOST.fullmatch(a) or a.lower() in ("noselect", "iburst", "prefer", "nts", "key", "offline"):
            raise ValueError("not a server address: %r (a host name or an IP address)" % a[:80])
        if a.lower() in (x.lower() for x in out):
            raise ValueError("server given twice: %s" % a)
        out.append(a)
    return out


NO_GPS = "no GPS is set up on this machine (install steps gps and chrony-gps): the clock follows Internet servers"


def change(p):
    """POST /api/machine/timesource {mode: gps|internet, servers: null|[addresses]}."""
    mode = p.get("mode")
    if mode not in ("gps", "internet"):
        return 400, {"error": "mode: gps or internet"}
    try:
        servers = check_servers(p.get("servers"))
    except ValueError as e:
        return 400, {"error": str(e)}
    if not CHANGE["lock"].acquire(blocking=False):
        return 409, {"error": "another change of the time source is in progress"}
    try:
        wait = CHANGE["last"] + MIN_INTERVAL_S - time.monotonic()   # the clock itself may jump at a change
        if wait > 0:
            return 429, {"error": "the time source was changed a moment ago: wait %d s (chrony restarts at every change)" % (wait + 1)}
        st = state()
        if not st["can_change"]:
            return 409, {"error": st["why_not"]}
        if mode == "gps" and not st["gps"]["configured"]:
            return 409, {"error": NO_GPS}
        CHANGE["last"] = time.monotonic()
        return _change(mode, servers)
    finally:
        CHANGE["lock"].release()


def _change(mode, servers):
    what = "%s, %s" % (mode, "servers of Ubuntu" if servers is None else ", ".join(servers))
    print("time source: asked for %s" % what, flush=True)   # the journal of the service keeps every change
    rc, out = _run(["pkexec", HELPER, "set", mode, "ubuntu" if servers is None else ",".join(servers)], timeout=120)   # longer than the
    # worst case of the program (restart of chrony 30 s, and 30 s more when the files are put back)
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
