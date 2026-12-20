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

A Wi-Fi passphrase goes to nmcli as an argument (NetworkManager keeps it); it is never logged, never returned to the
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
CK_FLAGS = 3            # NM_CHECKPOINT_CREATE_FLAG_DESTROY_ALL | DELETE_NEW_CONNECTIONS
NM_BUS = ["org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager", "org.freedesktop.NetworkManager"]
ROLES = {"ethernet": ("server", "client"), "wifi": ("ap", "client")}
LOCK = threading.Lock()
STATE = {"pending": None, "last": None}
UP_TIMEOUT = 45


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


def validate(req, facts, rescue=None):
    """The request as sent by the page -> a clean one, or NetError. facts: machine.ifaces_gather()."""
    req = dict(req or {})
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
        a = ipv4_iface(req.get("address") or "10.43.0.1/24", "address of the machine")
        if not a.ip.is_private:
            raise NetError("address of the machine: a private address (10.x, 172.16-31.x, 192.168.x), not %s" % a.ip)
        if not 16 <= a.network.prefixlen <= 30:
            raise NetError("address of the machine: a prefix from /16 to /30")
        clash = next((n for n in others if n.overlaps(a.network)), None)
        if clash:
            raise NetError("address of the machine: %s overlaps %s, a network the machine is already on" % (a.network, clash))
        out["address"] = str(a)
    elif kind == "ethernet":
        if (req.get("method") or "dhcp") == "dhcp":
            out["method"] = "dhcp"
        else:
            a = ipv4_iface(req.get("address"), "fixed address")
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
        ch = int(req.get("channel") or 0)
        if not 0 <= ch <= 13:
            raise NetError("channel: auto (0) or 1 to 13 (2.4 GHz)")
        w = str(req.get("width") or "auto")
        if w not in ("auto", "20", "40"):
            raise NetError("channel width: auto, 20 or 40 MHz")
        out.update(channel=ch, width=w)
        a = ipv4_iface(req.get("address") or "10.42.0.1/24", "address of the machine on the access point")
        clash = next((n for n in others if n.overlaps(a.network)), None)
        if clash:
            raise NetError("address of the machine: %s overlaps %s, a network the machine is already on" % (a.network, clash))
        out["address"] = str(a)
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


def commands(c, rn):
    """The nmcli commands of a clean request: (connection name, [argv, ...]); the last one starts the connection."""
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
    if name in names:
        cmds = [["nmcli", "connection", "modify", name] + s]
    else:
        cmds = [["nmcli", "connection", "add", "type", typ, "ifname", ifc, "con-name", name, "autoconnect", "yes",
                 "connection.autoconnect-priority", PRIORITY] + s]
    return name, cmds + [["nmcli", "connection", "up", name]]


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
    if p and (now > p["deadline"] + 2 or (rn and p["checkpoint"] not in (checkpoints(rn) or {p["checkpoint"]}))):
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
        rc, o = rn(["nmcli", "-g", "GENERAL.DBUS-PATH", "device", "show", c["iface"]])
        dev = (o or "").strip().splitlines()[0] if rc == 0 and (o or "").strip() else ""
        if not dev.startswith("/org/freedesktop/NetworkManager/Devices/"):
            raise NetError("NetworkManager does not know the interface %s" % c["iface"], 502)
        name, cmds = commands(c, rn)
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
        now = now or time.time()
        you = M.client_iface(rn, client) if client else None
        STATE["pending"] = {"id": "%x" % int(now * 1000), "checkpoint": ck, "iface": c["iface"], "what": describe(c), "connection": name,
                            "through_you": you == c["iface"], "started": now, "deadline": now + ROLLBACK_S}
        M.NET_CACHE["t"] = 0
        M.event("network: %s (to confirm within %d s)" % (describe(c), ROLLBACK_S))
        return pending_view(None, now)


def confirm(rn=None, now=None):
    rn = rn or M.net_run
    with LOCK:
        p = STATE["pending"]
        if not pending_view(rn, now):
            raise NetError("no change waits for its confirmation" + (" (the last one was undone: %s)" % STATE["last"]["outcome"]
                                                                     if STATE["last"] and STATE["last"].get("outcome", "").startswith("undone") else ""), 409)
        bus(rn, "CheckpointDestroy", "o", p["checkpoint"])
        STATE["last"], STATE["pending"] = dict(p, outcome="kept", t_end=now or time.time()), None
        M.NET_CACHE["t"] = 0
        M.event("network: %s, kept" % p["what"])
        return {"kept": p["what"]}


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


def status():
    """For GET /api/machine/net: the change waiting, the last one, the way back in."""
    with LOCK:
        pv = pending_view(M.net_run)
    last = STATE["last"]
    return {"pending": pv, "last": None if not last else {k: last.get(k) for k in ("what", "outcome", "t_end")},
            "rescue": rescue_iface(), "rollback_s": ROLLBACK_S}
