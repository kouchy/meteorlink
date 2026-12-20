"""Changes of the network from the Machine tab: the role of an interface (an Ethernet port that serves a network or is
a client of one, the Wi-Fi as access point or as client of another network), applied through NetworkManager.

Every change is made inside a NetworkManager checkpoint (D-Bus CheckpointCreate, through busctl): unless the page
confirms it within ROLLBACK_S seconds, NetworkManager itself puts the interface back as it was, its profiles
included, and deletes the connections the change made. The rollback does not depend on this process: a change that
cuts the browser off undoes itself even if Campaign stops. Only one change waits for its confirmation at a time.

Rights: NetworkManager allows these calls to the user of Campaign through the polkit rule of the install step
polkit-net; nothing here uses sudo. The interface chosen as the way back in (install step net-roles,
~/.config/meteorlink/network.toml) is never changed from here. The connections made here are named
meteorlink-<interface> (meteorlink-<interface>-ap, meteorlink-wifi-<network> for the Wi-Fi) and start at boot
before those of the system (autoconnect priority 100).

A Wi-Fi passphrase goes to nmcli as an argument (NetworkManager keeps it): it is readable by a local user in the
process list while nmcli runs (meteor has a single user); it is never logged, never kept here, never returned to the
page, and replaced by ******** in an error message."""

import ipaddress
import json
import os
import re
import threading
import time

from meteorlink.machine import machine as M

ROLLBACK_S = 120
PREFIX = "meteorlink-"
PRIORITY = "100"
CK_FLAGS = 2            # NM_CHECKPOINT_CREATE_FLAG_DELETE_NEW_CONNECTIONS; not DESTROY_ALL: a checkpoint left (Campaign
                        # restarted while a change waited) is never silently made permanent by a new one
NM_BUS = ["org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager"]
ROLES = {"ethernet": ("server", "client"), "wifi": ("ap", "client")}
LOCK = threading.Lock()
STATE = {"pending": None, "last": None}
UP_TIMEOUT = 60         # more than the 45 s NetworkManager gives DHCP


class NetError(Exception):
    def __init__(self, msg, code=400):
        Exception.__init__(self, msg)
        self.code = code


def conf_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "meteorlink", "network.toml")


def rescue_iface(path=None):
    """The way back in chosen at the installation: an interface the page never changes (None: none chosen)."""
    try:
        with open(path or conf_path()) as f:
            for line in f:
                m = re.match(r'^\s*rescue\s*=\s*"([^"]*)"', line)
                if m:
                    return None if m.group(1) in ("", "none") else m.group(1)
    except OSError:
        pass
    return None


# ---- what is checked before anything is changed ----

def ipv4_iface(s, what):
    try:
        a = ipaddress.IPv4Interface((s or "").strip())
    except ValueError:
        raise NetError("%s: not an IPv4 address with its prefix, as 10.43.0.1/24: %r" % (what, s))
    if "/" not in (s or ""):
        raise NetError("%s: give the prefix too, as %s/24" % (what, s.strip()))
    n = a.network
    if a.ip in (n.network_address, n.broadcast_address) and n.prefixlen < 31:
        raise NetError("%s: %s is the address of the network itself, not of a machine on it" % (what, a.ip))
    return a


def ipv4_list(s, what):
    out = []
    for x in re.split(r"[,\s]+", (s or "").strip()):
        if not x:
            continue
        try:
            out.append(str(ipaddress.IPv4Address(x)))
        except ValueError:
            raise NetError("%s: not an IPv4 address: %r" % (what, x))
    return out


def check_ssid(s):
    s = (s or "").strip()
    if not s or len(s.encode()) > 32:
        raise NetError("network name (SSID): 1 to 32 bytes")
    if any(ord(c) < 32 for c in s):
        raise NetError("network name (SSID): no control character")
    return s


def check_psk(s, required=True):
    if not s:
        if required:
            raise NetError("passphrase: 8 to 63 characters")
        return None
    if re.fullmatch(r"[0-9A-Fa-f]{64}", s):
        return s
    if not (8 <= len(s) <= 63) or any(not (32 <= ord(c) < 127) for c in s):
        raise NetError("passphrase: 8 to 63 printable ASCII characters")
    return s


PRIVATE = [ipaddress.IPv4Network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def served(s, default, others, what):
    """The address of meteor on a network it serves (Ethernet that serves, access point): private, /16 to /30, apart
    from every network the machine is already on."""
    a = ipv4_iface(s or default, what)
    if not any(a.ip in n for n in PRIVATE):
        raise NetError("%s: a private address (10.x, 172.16-31.x, 192.168.x), not %s" % (what, a.ip))
    if not 16 <= a.network.prefixlen <= 30:
        raise NetError("%s: a prefix from /16 to /30" % what)
    apart(a, others, what)
    return a


def apart(a, others, what):
    clash = next((n for n in others if n.overlaps(a.network)), None)
    if clash:
        raise NetError("%s: %s overlaps %s, a network the machine is already on" % (what, a.network, clash))


def validate(req, facts, rescue=None):
    """The request as sent by the page -> a clean one, or NetError. facts: machine.ifaces_gather()."""
    req = dict(req) if isinstance(req, dict) else {}
    for k in ("iface", "role", "address", "method", "gateway", "dns", "ssid", "psk", "width"):
        if req.get(k) is not None and not isinstance(req[k], str):
            raise NetError("%s: a text" % k)
    ch = req.get("channel")
    if ch is not None and (isinstance(ch, bool) or not isinstance(ch, (int, str)) or not re.fullmatch(r"\d{1,2}", str(ch).strip() or "0")):
        raise NetError("channel: auto (0) or 1 to 13 (2.4 GHz)")
    ifc = (req.get("iface") or "").strip()
    dev = next((d for d in facts["devices"] if d["device"] == ifc), None)
    if not dev:
        raise NetError("no network interface %r" % ifc)
    kind = M.iface_kind(dev, facts["driver"].get(ifc))
    if kind not in ROLES:
        raise NetError("%s is a %s interface: its role is not chosen here" % (ifc, kind))
    if rescue and ifc == rescue:
        raise NetError("%s is the way back in chosen at the installation: it is never changed from this page "
                       "(install/install.sh --only net-roles to choose another one)" % ifc, 403)
    role = req.get("role")
    if role not in ROLES[kind]:
        raise NetError("role of %s: one of %s" % (ifc, ", ".join(ROLES[kind])))
    out = {"iface": ifc, "kind": kind, "role": role}
    others = [ipaddress.IPv4Interface("%s/%s" % a).network for n, a in facts["addrs"].items() if n not in (ifc, "lo")]
    if kind == "ethernet" and role == "server":
        out["address"] = str(served(req.get("address"), "10.43.0.1/24", others, "address of the machine"))
    elif kind == "ethernet":
        if (req.get("method") or "dhcp") == "dhcp":
            out["method"] = "dhcp"
        else:
            a = ipv4_iface(req.get("address"), "fixed address")
            apart(a, others, "fixed address")   # nor the network of another interface (the way back in among them)
            gw = ipv4_list(req.get("gateway"), "router")
            if len(gw) > 1:
                raise NetError("router: one address")
            if gw and ipaddress.IPv4Address(gw[0]) not in a.network:
                raise NetError("router: %s is not on the network %s" % (gw[0], a.network))
            out.update(method="manual", address=str(a), gateway=gw[0] if gw else "", dns=",".join(ipv4_list(req.get("dns"), "name servers")))
    elif role == "client":
        out["ssid"] = check_ssid(req.get("ssid"))
        out["psk"] = check_psk(req.get("psk"), required=not req.get("known"))
    else:   # access point
        out["ssid"] = check_ssid(req.get("ssid"))
        out["psk"] = check_psk(req.get("psk"), required=False)
        ch = int(str(ch or 0).strip() or 0)
        if not 0 <= ch <= 13:
            raise NetError("channel: auto (0) or 1 to 13 (2.4 GHz)")
        w = str(req.get("width") or "auto")
        if w not in ("auto", "20", "40"):
            raise NetError("channel width: auto, 20 or 40 MHz")
        out.update(channel=ch, width=w)
        out["address"] = str(served(req.get("address"), "10.42.0.1/24", others, "address of the machine on the access point"))
    return out


# ---- what is run ----

def conn_names(rn):
    rc, o = rn(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"])
    return {} if rc else {c["name"]: c["type"] for c in M.parse_nm_table(o, ["name", "type"])}


def ap_connection(rn, ifc, names):
    """The NetworkManager connection in access point mode for this interface (that of the install step wifi-ap)."""
    for n, t in names.items():
        if t != "802-11-wireless":
            continue
        rc, o = rn(["nmcli", "-t", "-f", "802-11-wireless.mode,connection.interface-name", "connection", "show", n])
        p = M.parse_nm_props(o) if rc == 0 else {}
        if p.get("802-11-wireless.mode") == "ap" and p.get("connection.interface-name") in (None, ifc):
            return n
    return None


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9._-]", "_", s)[:40]


def commands(c, rn, active=None):
    """The nmcli commands of a clean request: (connection started, [argv, ...], (old, new) or None); the last command
    starts the connection. active: the connection active on the interface now. A checkpoint restores the profile
    active on its device and deletes the profiles made after it, nothing else: the profile active now is changed in
    place; another existing one is cloned first and the clone changed (deleted by NetworkManager if the change is
    undone; it replaces the old one once the change is kept: the pair is returned)."""
    names = conn_names(rn)
    ifc = c["iface"]
    if c["kind"] == "ethernet":
        name, typ = PREFIX + ifc, "ethernet"
        if c["role"] == "server":
            s = ["ipv4.method", "shared", "ipv4.addresses", c["address"], "ipv4.gateway", "", "ipv4.dns", "", "ipv6.method", "disabled"]
        elif c["method"] == "dhcp":
            s = ["ipv4.method", "auto", "ipv4.addresses", "", "ipv4.gateway", "", "ipv4.dns", "", "ipv6.method", "auto"]
        else:
            s = ["ipv4.method", "manual", "ipv4.addresses", c["address"], "ipv4.gateway", c["gateway"], "ipv4.dns", c["dns"], "ipv6.method", "auto"]
    elif c["role"] == "client":
        name, typ = PREFIX + "wifi-" + safe_name(c["ssid"]), "wifi"
        s = ["802-11-wireless.ssid", c["ssid"], "802-11-wireless.mode", "infrastructure", "ipv4.method", "auto", "ipv6.method", "auto"]
        if c["psk"]:
            s += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", c["psk"]]
    else:
        name, typ = ap_connection(rn, ifc, names) or PREFIX + ifc + "-ap", "wifi"
        s = ["802-11-wireless.ssid", c["ssid"], "802-11-wireless.mode", "ap", "802-11-wireless.band", "bg",
             "802-11-wireless.channel", str(c["channel"]) if c["channel"] else "", "802-11-wireless.channel-width",
             {"auto": "auto", "20": "20mhz", "40": "40mhz"}[c["width"]], "ipv4.method", "shared", "ipv4.addresses", c["address"]]
        if c["psk"]:
            s += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", c["psk"]]
    if name not in names and c["kind"] == "wifi" and not c.get("psk"):   # never an open network by omission
        raise NetError("passphrase: needed for a new access point" if c["role"] == "ap" else "%s is not a known network: give its passphrase" % c["ssid"])
    s = ["connection.interface-name", ifc] + s   # an existing profile bound to another device is brought here
    swap = None
    if name in names and name == active:
        cmds = [["nmcli", "connection", "modify", name] + s]
    elif name in names:
        new = name + "-new"
        if new in names:
            raise NetError("a profile %s is left from an earlier change: delete it first (nmcli connection delete %s)" % (new, new), 409)
        cmds = [["nmcli", "connection", "clone", name, new], ["nmcli", "connection", "modify", new] + s]
        swap, name = (name, new), new
    else:
        cmds = [["nmcli", "connection", "add", "type", typ, "ifname", ifc, "con-name", name, "autoconnect", "yes",
                 "connection.autoconnect-priority", PRIORITY] + s]
    return name, cmds + [["nmcli", "connection", "up", name]], swap


def redact(text, c):
    p = c.get("psk")
    return (text or "").replace(p, "********") if p else (text or "")


def bus(rn, method, sig, *args):
    rc, o = rn(["busctl", "--json=short", "call"] + NM_BUS + [method, sig] + [str(a) for a in args], timeout=10)
    if rc:
        raise NetError("NetworkManager refused %s: %s" % (method, M.first_line(o) or "exit status %d" % rc), 502)
    try:
        return json.loads(o or "{}").get("data")
    except ValueError:
        return None


def checkpoints(rn):
    rc, o = rn(["busctl", "--json=short", "get-property"] + NM_BUS + ["Checkpoints"])
    try:
        return set(json.loads(o)["data"]) if rc == 0 else None
    except (ValueError, KeyError, TypeError):
        return None


def describe(c):
    if c["kind"] == "ethernet":
        return "%s serves a network, %s" % (c["iface"], c["address"]) if c["role"] == "server" else \
            "%s client, address given by the network" % c["iface"] if c["method"] == "dhcp" else \
            "%s client, fixed address %s" % (c["iface"], c["address"])
    return "%s access point “%s”" % (c["iface"], c["ssid"]) if c["role"] == "ap" else "%s client of “%s”" % (c["iface"], c["ssid"])


# ---- the change, its confirmation, its undoing ----

def pending_view(rn=None, now=None):
    """The change waiting for its confirmation, or None. Past its deadline, or gone from NetworkManager, it is over."""
    p, now = STATE["pending"], now or time.time()
    cks = checkpoints(rn) if p and rn else None   # None: not known (busctl failed), not "gone"
    if p and (now > p["deadline"] + 2 or (cks is not None and p["checkpoint"] not in cks)):
        STATE["last"] = dict(p, outcome="undone by NetworkManager: not confirmed in time", t_end=now)
        STATE["pending"] = p = None
        M.event("network: change undone by NetworkManager (not confirmed in time)")
        M.NET_CACHE["t"] = 0
    if not p:
        return None
    return {k: p[k] for k in ("id", "iface", "what", "through_you", "started", "deadline")} | {"remaining_s": max(0, int(p["deadline"] - now))}


def apply(req, client=None, rn=None, rescue=None, now=None):
    """Make the change inside a checkpoint; it waits for confirm() for ROLLBACK_S seconds."""
    rn = rn or M.net_run
    with LOCK:
        if pending_view(rn, now):
            raise NetError("a change waits for its confirmation: keep it or undo it first", 409)
        facts = M.ifaces_gather(rn)
        c = validate(req, facts, rescue_iface() if rescue is None else rescue)
        if checkpoints(rn):
            raise NetError("NetworkManager holds a checkpoint already (a change made before Campaign restarted?): it is "
                           "undone by itself within %d s; try again then" % ROLLBACK_S, 409)
        rc, o = rn(["nmcli", "-g", "GENERAL.DBUS-PATH", "device", "show", c["iface"]])
        dev = (o or "").strip().splitlines()[0] if rc == 0 and (o or "").strip() else ""
        if not dev.startswith("/org/freedesktop/NetworkManager/Devices/"):
            raise NetError("NetworkManager does not know the interface %s" % c["iface"], 502)
        name, cmds, swap = commands(c, rn, (facts["conns"].get(c["iface"]) or {}).get("connection.id"))
        you = M.client_iface(rn, client) if client else None   # before the change moves the routes
        t0 = now or time.time()   # NetworkManager counts from the checkpoint
        ck = (bus(rn, "CheckpointCreate", "aouu", 1, dev, ROLLBACK_S, CK_FLAGS) or [None])[0]
        if not ck:
            raise NetError("NetworkManager made no checkpoint: nothing changed", 502)
        for cmd in cmds:
            up = cmd[2] == "up"
            rc, o = rn(cmd, timeout=UP_TIMEOUT if up else 10)
            if rc and up and c["kind"] == "ethernet" and not (facts["links"].get(c["iface"]) or {}).get("carrier", True):
                break   # no cable: the connection starts by itself when one is plugged
            if rc:
                try:
                    bus(rn, "CheckpointRollback", "o", ck)
                finally:
                    M.NET_CACHE["t"] = 0
                msg = next((x.strip() for x in redact(o, c).splitlines() if x.strip()), "")[:200]   # nmcli says why: "Secrets were required"
                raise NetError("%s: %s; the interface is back as it was" % (" ".join(cmd[:3]), msg or "exit status %d" % rc), 502)
        STATE["pending"] = {"id": "%x" % int(t0 * 1000), "checkpoint": ck, "iface": c["iface"], "what": describe(c), "connection": name,
                            "swap": swap, "through_you": you == c["iface"], "started": t0, "deadline": t0 + ROLLBACK_S}
        M.NET_CACHE["t"] = 0
        M.event("network: %s (to confirm within %d s)" % (describe(c), ROLLBACK_S))
        return pending_view(None, now or t0)


def confirm(rn=None, now=None):
    rn = rn or M.net_run
    with LOCK:
        p = STATE["pending"]
        if not pending_view(rn, now):
            raise NetError("no change waits for its confirmation" + (" (the last one was undone: %s)" % STATE["last"]["outcome"]
                                                                     if STATE["last"] and STATE["last"].get("outcome", "").startswith("undone") else ""), 409)
        bus(rn, "CheckpointDestroy", "o", p["checkpoint"])
        note = ""
        if p.get("swap"):   # the clone becomes the profile: the old one deleted, the clone given its name
            old, new = p["swap"]
            for cmd in (["nmcli", "connection", "delete", old], ["nmcli", "connection", "modify", new, "connection.id", old]):
                rc, o = rn(cmd, timeout=10)
                if rc:
                    note = "; the profiles %s and %s are both left (%s)" % (old, new, M.first_line(o) or "exit status %d" % rc)
                    break
        STATE["last"], STATE["pending"] = dict(p, outcome="kept" + note, t_end=now or time.time()), None
        M.NET_CACHE["t"] = 0
        M.event("network: %s, kept" % p["what"])
        return {"kept": p["what"] + note}


def undo(rn=None, now=None):
    rn = rn or M.net_run
    with LOCK:
        p = STATE["pending"]
        if not pending_view(rn, now):
            raise NetError("no change waits for its confirmation", 409)
        bus(rn, "CheckpointRollback", "o", p["checkpoint"])
        STATE["last"], STATE["pending"] = dict(p, outcome="undone from the page", t_end=now or time.time()), None
        M.NET_CACHE["t"] = 0
        M.event("network: %s, undone" % p["what"])
        return {"undone": p["what"]}


# ---- the Wi-Fi networks: those seen around, those known (the client connections made here) ----

def scan(iface, rn=None, rescan=False):
    """The networks the Wi-Fi interface sees, strongest first, one line per name. While it is an access point the card
    does not scan: the list then holds that network only, and the name of another one has to be typed."""
    rn = rn or M.net_run
    rc, o = rn(["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY,CHAN,IN-USE", "device", "wifi", "list", "ifname", iface,
                "--rescan", "yes" if rescan else "auto"], timeout=20)
    if rc:
        raise NetError("the networks around cannot be listed: %s" % (M.first_line(o) or "exit status %d" % rc), 502)
    seen = {}
    for x in M.parse_nm_table(o, ["ssid", "signal", "security", "chan", "use"]):   # a hidden network (no name) is left out
        s = x["ssid"]
        if not s or s in seen and int(seen[s]["signal"]) >= int(x["signal"] or 0):
            continue
        seen[s] = {"ssid": s, "signal": int(x["signal"] or 0), "security": x["security"], "channel": int(x["chan"] or 0), "in_use": x["use"] == "*"}
    return sorted(seen.values(), key=lambda n: -n["signal"])


def known(rn=None):
    """The Wi-Fi networks this page made the machine a client of: meteorlink-wifi-<name>, their priority."""
    rn = rn or M.net_run
    out = []
    for n, typ in conn_names(rn).items():
        if typ != "802-11-wireless" or not n.startswith(PREFIX + "wifi-"):
            continue
        rc, o = rn(["nmcli", "-t", "-f", "802-11-wireless.ssid,connection.autoconnect-priority,802-11-wireless-security.key-mgmt", "connection", "show", n])
        p = M.parse_nm_props(o) if rc == 0 else {}
        try:
            prio = int(p.get("connection.autoconnect-priority") or 0)
        except ValueError:
            prio = 0
        out.append({"connection": n, "ssid": p.get("802-11-wireless.ssid") or n[len(PREFIX) + 5:], "priority": prio,
                    "secured": bool(p.get("802-11-wireless-security.key-mgmt"))})
    return sorted(out, key=lambda k: (-k["priority"], k["ssid"]))


def set_known(p, rn=None):
    """Priority of a known network (the highest one in reach is joined first), or its removal. Neither touches the
    network in use: a removal of the one in use is refused (switch the Wi-Fi to the access point first)."""
    rn = rn or M.net_run
    name = (p or {}).get("connection") or ""
    with LOCK:
        if not name.startswith(PREFIX + "wifi-") or name not in conn_names(rn):
            raise NetError("no known network %r" % name, 404)
        if p.get("delete"):
            rc, o = rn(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"])
            if rc == 0 and name in o.split():
                raise NetError("this network is in use: set the Wi-Fi to the access point first", 409)
            cmd, what = ["nmcli", "connection", "delete", name], "removed"
        else:
            try:
                prio = int(p.get("priority"))
            except (TypeError, ValueError):
                raise NetError("priority: a whole number from 1 to 999")
            if not 1 <= prio <= 999:
                raise NetError("priority: a whole number from 1 to 999")
            cmd, what = ["nmcli", "connection", "modify", name, "connection.autoconnect-priority", str(prio)], "priority %d" % prio
        rc, o = rn(cmd, timeout=10)
        if rc:
            raise NetError("%s: %s" % (" ".join(cmd[:3]), M.first_line(o) or "exit status %d" % rc), 502)
        M.event("network: known network %s: %s" % (name[len(PREFIX) + 5:], what))
        return {"connection": name, "done": what}


def api(fn):
    """A POST route: (code, object), the NetError as its code and message."""
    def route(p, client=None):
        try:
            return 200, fn(p, client)
        except NetError as e:
            return e.code, {"error": str(e)}
    return route


api_apply = api(lambda p, client: apply(p, client))
api_confirm = api(lambda p, client: confirm())
api_undo = api(lambda p, client: undo())
api_known = api(lambda p, client: set_known(p))


def status():
    """For GET /api/machine/net: the change waiting, the last one, the way back in, the known Wi-Fi networks."""
    if LOCK.acquire(blocking=False):   # a change being made holds the lock up to a minute: the page does not wait for it
        try:
            pv = pending_view(M.net_run)
        finally:
            LOCK.release()
    else:
        pv = {"busy": True, "what": "a change is being made", "remaining_s": ROLLBACK_S}
    last = STATE["last"]
    try:
        kn = known()
    except Exception:   # a list that cannot be read must not hide the rest
        kn = None
    return {"pending": pv, "last": None if not last else {k: last.get(k) for k in ("what", "outcome", "t_end")},
            "rescue": rescue_iface(), "rollback_s": ROLLBACK_S, "known": kn}


def scan_api(q):
    """GET /api/machine/net/scan?iface=&rescan=1."""
    try:
        ifc = (q.get("iface") or [""])[0]
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,15}", ifc):
            raise NetError("interface: a name of up to 15 letters, digits, '.', '_' or '-'")
        return 200, {"networks": scan(ifc, rescan=(q.get("rescan") or ["0"])[0] == "1")}
    except NetError as e:
        return e.code, {"error": str(e)}
