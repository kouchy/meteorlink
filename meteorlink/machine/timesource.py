"""Time source of the machine (Machine tab, section Chrony): what chrony can follow, what it is set to follow, and
the change of one for the other.

The choice is between two sources and is never automatic: the GPS, or NTP servers (those that came with the system,
or addresses given by the operator, which take their place). The source that is not chosen stays watched
(noselect). The files of chrony are only read here; they are written by system/meteorlink-timesource, a small
program installed once as root (install step timesource) and run through pkexec.

A third choice, manual: no source is followed and the clock is set by hand, from the clock of the device a page
runs on or from a watch. The page measures how far the two clocks are (clock_now) and sends that difference
(set_clock); the root program moves the clock by it. chrony says nothing of such a clock ("Not synchronised"), so
MeteorLink keeps its own note of it (NOTE): when and how the clock was set, and the last time it was seen. A
manual clock can be trusted (manual_clock) while it has been set and has not gone back before the last time seen,
which is what a machine without a clock battery does after a power cut. Once it is found wrong it stays so until
it is set again, even if it runs past that time later.

Standard library only, and nothing of the rest of MeteorLink: the night runner imports this module.
"""

import ipaddress
import json
import math
import os
import re
import secrets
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
NEEDS = 2                               # the LEVEL of the root program that knows manual, settime and keeprtc
OLD_HELPER = ("the program that changes the time source is older than this MeteorLink (it does not know the manual "
              "mode): run install/install.sh --only timesource again")
NOTE = os.path.join(os.path.expanduser("~/.local/state/meteorlink"), "manual_time.json")   # (core.STATE_DIR, not imported here)
NOTE_LOCK = threading.Lock()            # the note is read then written by one thread at a time (one Campaign per user)
HISTORY = 20                            # settings kept in the note
FLOOR_S = 600                           # the time seen is noted this often
RTC_S = 3600                            # the hardware clock is set again from the clock this often (manual mode)
RTC_RETRY_S = 300                       # ... and this often while it fails
NONCE = secrets.token_hex(8)            # names this run of Campaign in the token of a measure of the clock
MEASURE_MAX_S = 300                     # a measure of the clock made by a page is good for this long
MAX_UNCERTAINTY_S = 60                  # a measure less sure than this is not applied
BOOT_ID = "/proc/sys/kernel/random/boot_id"
TRACKING = ("ref_id", "ref_name", "stratum", "ref_time", "system_offset_s", "last_offset_s", "rms_offset_s", "freq_ppm",
            "residual_freq_ppm", "skew_ppm", "root_delay_s", "root_dispersion_s", "update_interval_s", "leap_status")
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")
MIN_INTERVAL_S = 10                     # two changes (two restarts of chrony) at least this far apart
CHANGE = {"lock": threading.Lock(), "last": -1e9, "stale": -1e9}   # time.monotonic() of the last change of the source, and the
# one before which a measure of the clock is stale: the last change of the source or setting of the clock, tried or done
KEEP = {"mono": None, "ok": None, "error": None}    # the last time the hardware clock was set from the clock, and how it went
LEVELS = {}                                         # path of a root program -> ((mtime, size), its LEVEL)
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
    mode = ("gps" if gps_on and not ntp_on else "internet" if ntp_on and not gps_on else "both" if gps_on
            else "manual" if gps or ubuntu or custom else "none")   # manual: sources, all only watched; none: no source known here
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


def helper_level(path=None):
    """What the root program installed knows: its LEVEL (1 for the ones of before it had one: they know neither
    'manual', 'settime' nor 'keeprtc'), None when it cannot be read. Read again only when the file changes."""
    path = path or HELPER
    try:
        st = os.stat(path)
        if LEVELS.get(path, (None,))[0] != (st.st_mtime_ns, st.st_size):
            with open(path, errors="replace") as f:
                m = re.search(r"^LEVEL = ([0-9]{1,6})\b", f.read(), re.M)
            LEVELS[path] = ((st.st_mtime_ns, st.st_size), int(m.group(1)) if m else 1)
        return LEVELS[path][1]
    except OSError:
        return None


def _num(v):
    """A number a request or a file may give: no true/false, no NaN, nothing too large for a float."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    try:
        return math.isfinite(v)
    except OverflowError:
        return False


def tracking():
    """`chronyc -c tracking` as a dict (TRACKING; the numbers as floats), None when chrony does not answer."""
    rc, out = _run(["chronyc", "-n", "-c", "tracking"], timeout=5)
    f = (out.strip().splitlines() or [""])[-1].split(",")
    if rc != 0 or len(f) != len(TRACKING):
        return None
    d = dict(zip(TRACKING, f))
    for k in TRACKING[2:-1]:
        try:
            d[k] = float(d[k])
        except ValueError:
            return None
    return d


def goes_by(t):
    """The source chrony says the clock is synchronized to (t: tracking()), None when it says nothing of the clock.
    It goes on saying so long after it stopped following that source. Its own clock ('local' in chrony.conf,
    7F7F0101) is no source."""
    if not t or t["leap_status"] == "Not synchronised" or t["ref_id"] in ("00000000", "7F7F0101"):
        return None   # (synchronized: Normal, or a leap second announced)
    return t["ref_name"] or t["ref_id"]


def boot_id(path=BOOT_ID):
    """What names this run of the machine (it changes at every restart); "" where the system does not say."""
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def uptime_s(path="/proc/uptime"):
    """How long the machine has been running, 0.0 where the system does not say."""
    try:
        with open(path) as f:
            return float(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0


def read_note(path=None):
    """The note of the clock set by hand, {} when there is none or when it cannot be read. Only what has the right
    shape is kept: a note damaged by a power cut is no note, and the clock is then to be set again.
    {"set": {"at": UTC seconds after the setting, "by": device | typed | chrony, "moved_s", "uncertainty_s",
    "source" (by chrony: what it followed), "boot"}, "history": the last settings, "seen": {"at", "boot"}: the last
    time the clock was seen good, "off_s", "restarts": since the setting, how long went by between the last time
    seen before a restart of the machine and its start (off, its clock kept by the hardware clock alone) and how
    many times it started, "rtc_ok": the hardware clock was set from the clock the last time it was tried (None:
    not tried, or no such clock), "lost": why the clock cannot be trusted any more, until it is set again}"""
    try:
        with open(path or NOTE) as f:
            raw = json.load(f)
    except (OSError, ValueError, RecursionError):
        return {}
    entry = lambda e: isinstance(e, dict) and _num(e.get("at")) and e.get("by") in ("device", "typed", "chrony")   # noqa: E731
    if not isinstance(raw, dict) or not entry(raw.get("set")):
        return {}
    seen = raw.get("seen")
    hist = raw.get("history")
    return {"set": raw["set"], "history": [e for e in hist if entry(e)][-HISTORY:] if isinstance(hist, list) else [raw["set"]],
            "seen": {"at": seen["at"], "boot": str(seen.get("boot") or "")} if isinstance(seen, dict) and _num(seen.get("at")) else None,
            "off_s": float(raw["off_s"]) if _num(raw.get("off_s")) and raw["off_s"] >= 0 else 0.0,
            "restarts": raw["restarts"] if _num(raw.get("restarts")) and isinstance(raw["restarts"], int) and raw["restarts"] >= 0 else 0,
            "rtc_ok": raw.get("rtc_ok") if isinstance(raw.get("rtc_ok"), bool) else None,
            "lost": raw["lost"][:400] if isinstance(raw.get("lost"), str) and raw["lost"] else None}


def write_note(note, path=None):
    """Written through a temporary file and flushed to the disk, the folder too: the note is what tells, after a
    power cut, that the clock went back in time."""
    path = path or NOTE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(note, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(os.path.dirname(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError:   # (a file system that does not flush folders)
        pass
    finally:
        os.close(fd)


def new_setting(note, entry, rtc_ok=None):
    """The note once the clock is set: this setting, the history, and everything counted or found wrong since
    starts again. rtc_ok: the hardware clock was set with it (None: not tried, or no such clock)."""
    return {"set": entry, "history": ((note.get("history") or []) + [entry])[-HISTORY:],
            "seen": {"at": entry["at"], "boot": entry.get("boot", "")}, "off_s": 0.0, "restarts": 0, "rtc_ok": rtc_ok, "lost": None}


def stamp(t):
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(t))
    except (OverflowError, OSError, ValueError):
        return "%r" % t


SET_IT = "set the time (Machine tab, Chrony)"
NEVER_SET = "the clock is in manual mode and was never set: " + SET_IT
LEFT_MANUAL = "a time source was chosen since the clock was last set by hand, and chrony is not synchronized: " + SET_IT
NO_RTC = "the machine restarted and has no hardware clock to keep the time while it is off: " + SET_IT


def manual_clock(mode, note, now=None, boot=None, uptime=None, rtc=None, followed=None):
    """What a clock set by hand is worth now. mode: config()["mode"]; note: read_note(); boot, uptime, rtc: this
    run of the machine, how long it has lasted, whether it has a hardware clock (asked to the system when None);
    followed: the source chrony follows, or still says the clock is synchronized to, when the caller knows of one.
    manual: the mode is manual; valid: the clock can be trusted to its last setting (None outside the manual
    mode); why: what is wrong; set: the last setting; age_s: how long ago; off_s, restarts: see read_note();
    lose: True when what is wrong stays wrong until the clock is set again (tick() writes it in the note).
    Within one run of the machine the clock must not say a time before the last one seen. After a restart, the
    clock must have started after that time (it is not enough that it has run past it since), from a hardware
    clock that was set from it: nothing else keeps the time of a machine that is off."""
    now = time.time() if now is None else now
    last = note.get("set")
    out = {"manual": mode == "manual", "valid": None, "why": None, "set": last, "age_s": now - last["at"] if last else None,
           "off_s": note.get("off_s", 0.0), "restarts": note.get("restarts", 0), "lose": False}
    if mode != "manual":
        return out
    if followed:   # (said first: nothing else can be done about the clock until chrony follows nothing)
        return dict(out, valid=False, why="chrony still goes by a source (%s) although Manual is chosen: chrony was not restarted, or "
                    "this source is written in a file MeteorLink does not manage (chrony.conf?). Choose Manual again" % followed)
    if not last:
        return dict(out, valid=False, why=NEVER_SET)
    if note.get("lost"):
        return dict(out, valid=False, why=note["lost"])
    seen = note.get("seen") or {"at": last["at"], "boot": last.get("boot", "")}
    floor, start, what = max(last["at"], seen["at"]), now, "it says"
    if seen["boot"] != (boot_id() if boot is None else boot):   # the machine restarted since the clock was last seen good
        if not (rtc_there() if rtc is None else rtc):
            return dict(out, valid=False, lose=True, why=NO_RTC)
        if note.get("rtc_ok") is False:
            return dict(out, valid=False, lose=True, why="the machine restarted while its hardware clock could not be set from "
                        "the clock: it may have kept a time of before the last setting. " + SET_IT[0].upper() + SET_IT[1:])
        start, what = now - (uptime_s() if uptime is None else uptime), "the machine started at"
    if start < floor:
        return dict(out, valid=False, lose=True, why="the clock went back in time: %s %s and the clock said %s before (a power "
                    "cut, and no battery for the clock of the machine?): %s" % (what, stamp(start), stamp(floor), SET_IT))
    return dict(out, valid=True)


def rtc_there(rtc_dir=RTC_DIR):
    try:
        return bool(os.listdir(rtc_dir))
    except OSError:
        return False


def state(etc=ETC, running=None, note=None):
    """Everything the section shows. running: is an acquisition running (asked to the system when None). note: the
    file of the note of the clock set by hand (NOTE when None)."""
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
    level = helper_level() if helper else None
    old = level is not None and level < NEEDS
    why = None if helper else "the program that changes the source is not installed (install/install.sh --only timesource)"
    # in manual mode chrony must say nothing of the clock: what it follows, or still goes by, would pass for the time set
    t = tracking() if c["mode"] == "manual" and rc == 0 else None
    by = (followed and followed["name"]) or goes_by(t)
    kept = read_note(note)
    clock = manual_clock(c["mode"], kept, followed=by)
    clock.pop("lose")
    # (chrony that runs and does not say what it follows, or whether the clock is synchronized: the root program would
    # refuse. Not running, or not installed any more: nothing would undo a clock set by hand)
    mute = t is None if rc == 0 else rc != 127 and "Cannot talk to daemon" not in text
    why_set = why or (OLD_HELPER if old else NOT_MANUAL if c["mode"] != "manual" else DHCP_FREE if c["dhcp_selectable"]
                      else clock["why"] if by else MUTE if mute else None)
    if running:
        why, why_set = "a night is running: the time source is not changed during a night", "a night is running: the clock is not set during a night"
    c.update(chrony=rc == 0, helper=helper, can_change=helper and not running, why_not=why,
             helper_level=level, helper_old=old, can_set=why_set is None, why_not_set=why_set,
             clock=dict(clock, rtc=rtc_there(), rtc_set={"ok": KEEP["ok"], "error": KEEP["error"]}, history=kept.get("history", [])),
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
NOT_MANUAL = "the clock is set by hand in manual mode only: choose Manual first"
MUTE = "chrony does not say whether the clock is synchronized: try again in a moment"
UNFINISHED = "a setting of the clock was started and its end is not known (the dashboard was stopped, or the answer was lost): " + SET_IT
DHCP_FREE = "chrony could follow a server given by the network (DHCP): choose Manual again, it will only be watched"


def change(p, note=None, etc=ETC):
    """POST /api/machine/timesource {mode: gps|internet|manual, servers: null|[addresses]}. manual: no source is
    followed, the servers (and the GPS) are only watched; the clock is then set with set_clock()."""
    mode = p.get("mode")
    if mode not in ("gps", "internet", "manual"):
        return 400, {"error": "mode: gps, internet or manual"}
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
        st = state(etc, note=note)
        if not st["can_change"]:
            return 409, {"error": st["why_not"]}
        if mode == "gps" and not st["gps"]["configured"]:
            return 409, {"error": NO_GPS}
        if mode == "manual" and st["helper_old"]:
            return 409, {"error": OLD_HELPER}
        # the clock chrony leaves when it stops following: synchronized, it is a clock set, by chrony, at that time
        was = tracking() if mode == "manual" else None
        CHANGE["last"] = time.monotonic()
        try:
            return _change(mode, servers, was, note, etc, st["mode"], bool(st["followed"]))
        finally:
            CHANGE["stale"] = time.monotonic()   # chrony may have moved the clock: a measure of before says nothing now
    finally:
        CHANGE["lock"].release()


def _helper(args, timeout):
    """The root program, through pkexec: (exit code, its answer: the JSON of its last line, or {"ok": False,
    "error", "unsure"}, with a word on polkit when pkexec itself refused). unsure: it may have acted all the same
    (it says so, or its answer did not come: a timeout, a crash), which a refusal of pkexec or of the program
    itself excludes."""
    rc, out = _run(["pkexec", HELPER] + args, timeout=timeout)
    last = out.strip().splitlines()[-1] if out.strip() else ""
    try:
        res = json.loads(last)
        if not isinstance(res, dict):
            raise ValueError
    except ValueError:
        res = None
    if rc == 0 and res and res.get("ok"):
        return rc, res
    if res:   # the program answered: it did nothing when it says so (a program of before the manual mode does not say)
        return rc, {"ok": False, "unsure": res.get("touched") is not False, "error": str(res.get("error") or "exit %d" % rc)}
    refusal = next((x.strip() for x in out.splitlines() if "Error executing command" in x), None)   # the line of pkexec
    if rc == 127 or rc == 126 and refusal:   # pkexec is not there, or refused: the program was not run
        return rc, {"ok": False, "unsure": False, "error": "%s (the polkit rule of the install step timesource lets this user run it)"
                    % (refusal or last[-300:] or "exit %d" % rc)}
    return rc, {"ok": False, "unsure": True, "error": last[-300:] or "no answer (exit %d)" % rc}


def _end(note, why):
    """What was set by hand is over, or may be: written in the note before the root program is asked, so that a
    dashboard stopped meanwhile or an answer that is lost leaves a clock to set again, never a setting that passes
    for good. True when it was written (False: no setting, or one that is over already)."""
    with NOTE_LOCK:
        n = read_note(note)
        if not n or n["lost"]:
            return False
        write_note(dict(n, lost=why), note)
        return True


def _back(note, why):
    """The root program refused without doing anything: what _end() wrote is taken back."""
    with NOTE_LOCK:
        try:
            n = read_note(note)
            if n and n["lost"] == why:
                write_note(dict(n, lost=None), note)
        except OSError as e:
            print("clock: the note of the clock set by hand was not written: %s" % e, flush=True)


def _change(mode, servers, was=None, note=None, etc=ETC, before=None, followed=False):
    what = "%s, %s" % (mode, "servers of Ubuntu" if servers is None else ", ".join(servers))
    print("time source: asked for %s" % what, flush=True)   # the journal of the service keeps every change
    # A clock set by hand is at stake when Manual is left or asked. It is over for sure when Manual is asked and chrony
    # went by a source until now: Manual is come to from another mode, or was chosen already and chrony followed a source
    # all the same (one of its own; a server given by a network), or had not been restarted. Synchronized, the clock is
    # then as chrony left it: a clock set, by chrony, now. (No setting by hand can be more recent than what chrony says:
    # the root program sets no clock while chrony says it is synchronized.)
    by = goes_by(was) if mode == "manual" else None
    over = mode == "manual" and bool(before != "manual" or by or followed)
    try:   # written before anything is asked: taken back only when it is sure that the setting still stands
        ended = (before == "manual" or mode == "manual") and _end(note, LEFT_MANUAL)
    except OSError as e:
        return 500, {"error": "the time source was not changed: the note of the clock set by hand cannot be written (%s)" % e}
    rc, res = _helper(["set", mode, "ubuntu" if servers is None else ",".join(servers)], 120)   # longer than the worst case
    # of the program (restart of chrony 30 s, and 30 s more when the files are put back)
    if not res["ok"]:
        if ended and not over and not res["unsure"]:
            _back(note, LEFT_MANUAL)   # nothing was done: the clock is still the one set by hand
        print("time source: NOT changed: %s" % res["error"], flush=True)
        return 500, {"error": "the time source was not changed: %s" % res["error"]}
    print("time source: now %s (files changed: %s; chrony restarted: %s)" % (what, ", ".join(res.get("changed", [])) or "none",
                                                                            "yes" if res.get("restarted") else "no"), flush=True)
    if by:
        entry = {"at": time.time(), "by": "chrony", "source": by, "moved_s": None, "boot": boot_id(),
                 "uncertainty_s": abs(was["system_offset_s"]) + was["root_dispersion_s"] + was["root_delay_s"] / 2}
        try:
            with NOTE_LOCK:
                write_note(new_setting(read_note(note), entry), note)
                KEEP.update(mono=None, ok=None, error=None)   # the hardware clock is set from the clock at the next look
            print("clock: manual from now on, as chrony left it (it followed %s, within %.3f s)" % (entry["source"], entry["uncertainty_s"]), flush=True)
        except OSError as e:   # (the note is no worse than before: over, or none)
            print("clock: the note of the clock set by hand was not written: %s" % e, flush=True)
    elif ended and not over and mode == "manual" and "went_by" in res and res["went_by"] is None \
            and not (res.get("restarted") and not res.get("changed")):
        _back(note, LEFT_MANUAL)   # Manual again, and the root program says that chrony went by no source: the setting stands
    return 200, dict(state(etc, note=note), changed=res.get("changed", []), restarted=res.get("restarted", False))


def clock_now():
    """GET /api/machine/clock: the clock of the machine now. A page asks it a few times and compares with the clock
    of its device: half the shortest round trip is how sure the difference is. token (this run of Campaign and
    the monotonic clock of the machine) comes back with the setting: it dates the measure, whatever is done to
    the clock meanwhile."""
    return {"utc": time.time(), "token": "%s:%r" % (NONCE, time.monotonic())}


def set_clock(p, note=None, etc=ETC):
    """POST /api/machine/clock {offset_s, uncertainty_s, by: device|typed, token}: the clock is moved by offset_s
    (what the device, or the watch, says minus what the machine says), in manual mode and outside a night. A
    difference and not a time: it stays true while the request travels. token: the one of the measure
    (clock_now). A measure of another run of Campaign (so, of the machine), older than MEASURE_MAX_S, or made
    before the last time the clock may have been moved (a setting, a change of the source, tried or done) is
    refused: no difference is applied twice, nor to a clock that is not the one that was measured."""
    off, unc, by, token = p.get("offset_s"), p.get("uncertainty_s"), p.get("by"), p.get("token")
    if not _num(off) or abs(off) >= 5e9:   # (more than the 75 years the clock may be set in; and 10 digits at most go to the root program)
        return 400, {"error": "offset_s: a number of seconds"}
    if not _num(unc) or not 0 <= unc <= MAX_UNCERTAINTY_S:
        return 400, {"error": "uncertainty_s: 0 to %d s (the machine answers this page too slowly to measure its clock: measure again)" % MAX_UNCERTAINTY_S}
    nonce, _, mono = token.partition(":") if isinstance(token, str) and len(token) < 80 else ("", "", "")
    try:
        mono = float(mono)
    except ValueError:
        mono = float("nan")
    if by not in ("device", "typed") or not nonce or not math.isfinite(mono):
        return 400, {"error": "by: device or typed; token: the one of /api/machine/clock"}
    if not CHANGE["lock"].acquire(blocking=False):
        return 409, {"error": "another change of the time source is in progress"}
    try:
        if nonce != NONCE or not 0 <= time.monotonic() - mono <= MEASURE_MAX_S:
            return 409, {"error": "this measure of the clock is too old, or from before a restart of the dashboard: measure again"}
        if mono <= CHANGE["stale"]:
            return 409, {"error": "the clock was set, or its source changed, after this measure: measure again"}
        st = state(etc, note=note)
        if not st["can_set"]:
            return 409, {"error": st["why_not_set"]}
        print("clock: asked to move it by %+.6f s (%s, within %.3f s)" % (off, by, unc), flush=True)   # the journal keeps every setting
        with NOTE_LOCK:   # (the watch of the note waits: it would see the clock moved and the note of before)
            try:   # the setting of before is over from here: put back if the root program refuses without moving the clock
                n0 = read_note(note)
                ended = bool(n0) and not n0["lost"]
                if ended:
                    write_note(dict(n0, lost=UNFINISHED), note)
            except OSError as e:
                return 500, {"error": "the clock was not set: the note of it cannot be written (%s)" % e}
            try:
                rc, res = _helper(["settime", "%+.6f" % off], 60)
            finally:
                CHANGE["stale"] = time.monotonic()   # done or not (an answer may be lost after the clock moved): measure again
            if not res["ok"]:
                print("clock: NOT set%s: %s" % (", or it is not known" if res["unsure"] else "", res["error"]), flush=True)
                if res["unsure"]:
                    return 500, {"error": "it is not known whether the clock was set (%s): measure and set it again" % res["error"]}
                if ended:
                    try:
                        write_note(n0, note)
                    except OSError as e:
                        print("clock: the note of the clock set by hand was not written: %s" % e, flush=True)
                return 500, {"error": "the clock was not set: %s" % res["error"]}
            at = res["utc"] if _num(res.get("utc")) else time.time()   # the clock just after it was moved, as the root program read it
            entry = {"at": at, "by": by, "moved_s": res["moved_s"] if _num(res.get("moved_s")) else off, "uncertainty_s": unc, "boot": boot_id()}
            try:
                write_note(new_setting(read_note(note), entry, res.get("rtc") if isinstance(res.get("rtc"), bool) else None), note)
            except OSError as e:
                print("clock: set, but the note of it was not written: %s" % e, flush=True)
                return 500, {"error": "the clock was set, but the note of it could not be written (%s): for MeteorLink the clock is still "
                                      "to be set" % e}
            finally:   # (under the lock: the watch must not put back what it found before this setting)
                KEEP.update(mono=time.monotonic(), ok=res.get("rtc") if isinstance(res.get("rtc"), bool) else None, error=res.get("rtc_error") or None, said=None)
        print("clock: moved by %+.6f s, now %s; hardware clock %s" % (entry["moved_s"], stamp(at), {True: "set", None: "none on this machine"}.get(
            res.get("rtc"), "NOT set: %s" % res.get("rtc_error"))), flush=True)
        return 200, dict(state(etc, note=note), moved_s=entry["moved_s"], rtc=res.get("rtc"), rtc_error=res.get("rtc_error") or None)
    finally:
        CHANGE["lock"].release()


def tick(etc=ETC, note=None, now=None, mono=None, uptime=None):
    """Called every minute by Campaign (start). While the clock is a manual one that can be trusted: the time seen
    is noted (every FLOOR_S, and at once after a restart of the machine, with how long it was off: the clock was
    then kept by the hardware clock alone, which drifts much more), and the hardware clock is set again from the
    clock (every RTC_S, sooner while it fails, by the root program: nothing else does it in manual mode). A clock
    found wrong is noted as lost: it stays so until it is set again, even if it runs past the last time seen. So
    is one set by hand before a source was chosen, however that was done. A clock that cannot be trusted is
    neither noted as seen nor copied. Returns manual_clock()."""
    boot = boot_id()
    with NOTE_LOCK:
        now = time.time() if now is None else now   # (read once the lock is held: a setting may just have moved the clock)
        mono = time.monotonic() if mono is None else mono
        uptime = uptime_s() if uptime is None else uptime
        n = read_note(note)
        mode = config(etc)["mode"]
        c = manual_clock(mode, n, now, boot, uptime)
        try:
            over = n and not n["lost"] and mode in ("gps", "internet", "both") and not CHANGE["lock"].locked()   # (a change
            # in progress may still be undone; "none": the files may only be unreadable for a moment)
            if c["lose"] or over:
                write_note(dict(n, lost=c["why"] or LEFT_MANUAL), note)
                print("clock: %s" % (c["why"] or "set by hand before, and a time source is chosen now: that setting is over"), flush=True)
            elif c["valid"]:
                seen = n["seen"] or {"at": n["set"]["at"], "boot": n["set"].get("boot", "")}
                if seen["boot"] != boot:
                    n["off_s"] += max(0.0, now - uptime - max(n["set"]["at"], seen["at"]))
                    n["restarts"] += 1
                if seen["boot"] != boot or now - seen["at"] >= FLOOR_S:
                    n["seen"] = {"at": now, "boot": boot}
                    write_note(n, note)
            KEEP.pop("note_error", None)
        except OSError as e:
            if KEEP.get("note_error") != str(e):   # said when it changes, not every minute
                print("clock: the note of the clock set by hand was not written: %s" % e, flush=True)
            KEEP["note_error"] = str(e)
    if not c["valid"]:
        return c
    level = helper_level() if os.access(HELPER, os.X_OK) else None
    if rtc_there() and level is not None and level >= NEEDS \
            and (KEEP["mono"] is None or mono - KEEP["mono"] >= (RTC_RETRY_S if KEEP["ok"] is False else RTC_S)):
        rc, res = _helper(["keeprtc"], 60)
        ok = (res.get("rtc") if isinstance(res.get("rtc"), bool) else None) if res["ok"] else False   # (None: no such clock after all)
        error = None if res["ok"] else res["error"]
        said = "NOT set from the clock: %s" % error if ok is False else "set from the clock, every %d min from now on" % (RTC_S // 60) if ok \
            else "not found by the root program"
        with NOTE_LOCK:   # kept in the note: after a restart, a hardware clock that was not set gave a time of before
            n = read_note(note)
            if n.get("set") != c["set"]:
                return c   # the clock was set meanwhile: what that setting did to the hardware clock is the news, not this
            if said != KEEP.get("said"):   # told when it changes, not every hour
                print("clock: hardware clock %s" % said, flush=True)
            KEEP.update(mono=mono, ok=ok, error=error, said=said)
            if n["rtc_ok"] != ok:
                try:
                    write_note(dict(n, rtc_ok=ok), note)
                except OSError:
                    pass   # (told by the next look at the time seen)
    return c


def start(period=60):
    """The watch of the clock set by hand (campaign.py): see tick()."""
    def loop():
        while True:
            time.sleep(period)
            try:
                tick()
            except Exception as e:   # never the end of the watch
                print("clock: %s" % e, flush=True)
    threading.Thread(target=loop, daemon=True, name="manual-clock").start()
