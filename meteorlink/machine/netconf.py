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

import hashlib
import ipaddress
import json
import os
import re
import tempfile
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
KNOWN_CACHE = {"t": 0, "known": None, "ap": None, "radio": {}}
SCAN_T = {"t": 0}
STATE = {"pending": None, "last": None}
UP_TIMEOUT = 60         # more than the 45 s NetworkManager gives DHCP
TMP = "~new"            # end of the name of a clone while its change waits ('~': in no name made here, unlikely in one made by hand)


class NetError(Exception):
    def __init__(self, msg, code=400):
        Exception.__init__(self, msg)
        self.code = code


def conf_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "meteorlink", "network.toml")


def rescue_iface(path=None, strict=False):
    """The way back in chosen at the installation: an interface the page never changes (None: none chosen, no file).
    strict (before a change): a file that is there and cannot be read is an error, not "none"."""
    try:
        with open(path or conf_path()) as f:
            for line in f:
                m = re.match(r'^\s*rescue\s*=\s*"([^"]*)"', line)
                if m:
                    return None if m.group(1) in ("", "none") else m.group(1)
    except FileNotFoundError:
        pass
    except (OSError, UnicodeDecodeError) as e:
        if strict:
            raise NetError("the way back in cannot be read (%s: %s): nothing is changed" % (path or conf_path(), type(e).__name__), 502)
    return None


def clock(now=None):
    """The time a change is counted on: not moved by a step of the wall clock (chrony after a GPS fix)."""
    return time.monotonic() if now is None else now


def wall(now=None):
    return time.time() if now is None else now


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
    if a.ip.is_loopback or a.ip.is_multicast or a.ip.is_link_local or a.ip.is_reserved or a.ip.is_unspecified or int(a.ip) >> 24 == 0:
        raise NetError("%s: %s is not an address a machine can have on a network" % (what, a.ip))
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
    s = s or ""   # not stripped: a space at either end is part of the name of the network
    try:
        size = len(s.encode())
    except UnicodeEncodeError:
        raise NetError("network name (SSID): not a text")
    if not s.strip() or size > 32:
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
    """others: [(network, what it is)], the networks of the other interfaces."""
    for n, why in others:
        if n.overlaps(a.network):
            raise NetError("%s: %s overlaps %s, %s" % (what, a.network, n, why))


def validate(req, facts, rescue=None, extra=()):
    """The request as sent by the page -> a clean one, or NetError. facts: machine.ifaces_gather(); extra: the networks
    of the profiles of the other interfaces (profile_nets), which have no address while they are not connected."""
    req = dict(req) if isinstance(req, dict) else {}
    for k in ("iface", "role", "address", "method", "gateway", "dns", "ssid", "psk", "width", "security", "band"):
        if req.get(k) is not None and not isinstance(req[k], str):
            raise NetError("%s: a text" % k)
    if not isinstance(req.get("force", False), bool):
        raise NetError("force: true or false")
    ch = req.get("channel")
    if ch is not None and (isinstance(ch, bool) or not isinstance(ch, (int, str)) or not re.fullmatch(r"\d{1,3}", str(ch).strip() or "0")):
        raise NetError(CHANNEL_ERR)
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
    others = [(ipaddress.IPv4Interface("%s/%s" % a).network, "a network the machine is already on") for n, a in facts["addrs"].items() if n not in (ifc, "lo")]
    others += list(extra)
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
            if gw and ipaddress.IPv4Address(gw[0]) in ((a.network.network_address, a.network.broadcast_address) if a.network.prefixlen < 31 else ()) + (a.ip,):
                raise NetError("router: %s is not the address of another machine of the network %s" % (gw[0], a.network))
            out.update(method="manual", address=str(a), gateway=gw[0] if gw else "", dns=",".join(ipv4_list(req.get("dns"), "name servers")))
    elif role == "client":
        out["ssid"] = check_ssid(req.get("ssid"))
        sec = req.get("security") or None   # as the scan shows it: psk (WPA2, WPA2/3), sae (WPA3 only), open; not said: see commands()
        if sec not in (None, "psk", "sae", "open"):
            raise NetError("security: psk (WPA2), sae (WPA3) or open")
        if not isinstance(req.get("hidden", False), bool):
            raise NetError("hidden: true or false")
        if sec == "open" and req.get("psk"):
            raise NetError("passphrase: none for an open network")
        out.update(security=sec, hidden=bool(req.get("hidden")))
        out["psk"] = None if sec == "open" else check_psk(req.get("psk"), required=not req.get("known"))
    else:   # access point
        out["ssid"] = check_ssid(req.get("ssid"))
        out["psk"] = check_psk(req.get("psk"), required=False)
        band = req.get("band") or None   # bg: 2.4 GHz, a: 5 GHz; not said: that of the channel, or the one set
        if band not in (None, "bg", "a"):
            raise NetError("band: bg (2.4 GHz) or a (5 GHz)")
        said = band is not None
        if ch is not None:   # not said: an existing access point keeps its channel and band (one set by hand)
            ch = int(str(ch).strip() or 0)
            if band is None and ch:
                band = "a" if ch in AP5 else "bg"
            if ch and not (ch in AP5 if band == "a" else 1 <= ch <= 13):
                raise NetError(CHANNEL_ERR)
        elif said:
            raise NetError("band: given with the channel (0: auto)")
        w = req.get("width") or None   # not said: kept, as the channel
        if w not in (None, "auto", "20", "40") + (("80",) if band == "a" or ch is None else ()):   # channel kept: commands() knows the band
            raise NetError("channel width: auto, 20 or 40 MHz, and 80 MHz on 5 GHz")
        if ch == 165 and w in ("40", "80"):
            raise NetError("channel width: channel 165 is 20 MHz wide only")
        if band == "a" and ch in UPPER5 and w in ("40", "80"):
            # NetworkManager always puts the second channel of a pair above the main one: asked on the upper one, the
            # access point starts 20 MHz wide whatever the profile says (seen on a Raspberry Pi 5, NetworkManager 1.54)
            raise NetError("channel width: %d is the upper channel of its pair, the access point would be 20 MHz wide: "
                           "with 40 or 80 MHz choose channel %d" % (ch, ch - 4))
        if said and ch == 0 and w not in (None, "auto"):   # NetworkManager refuses a width without a channel
            raise NetError("channel width: choose a channel to choose its width")
        out.update(channel=ch, width=w, band=band, force=bool(req.get("force")))
        out["address"] = str(served(req.get("address"), "10.42.0.1/24", others, "address of the machine on the access point"))
    return out


# ---- what is run ----

def unread(what, rc, o):
    """A read of NetworkManager that failed is never taken as "there is none": a second access point, a profile made
    twice would follow."""
    return NetError("NetworkManager does not answer (%s: %s): nothing is changed, try again" % (what, M.first_line(o) or "exit status %d" % rc), 502)


def conn_names(rn):
    rc, o = rn(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"])
    if rc:
        raise unread("its connections", rc, o)
    return {c["name"]: c["type"] for c in M.parse_nm_table(o, ["name", "type"])}


def conn_props(rn, name, fields):
    """The settings of a profile, {} when it does not exist any more (deleted since it was listed)."""
    rc, o = rn(["nmcli", "-t", "-f", ",".join(fields), "connection", "show", name])
    if rc == 10:   # nmcli: connection, device or access point does not exist
        return {}, ""
    if rc:
        raise unread("the connection %s" % name, rc, o)
    return M.parse_nm_props(o), o


def raw_prop(o, key):
    """A value as nmcli -t printed it, its spaces kept (the name of a Wi-Fi network may start or end with one)."""
    for l in (o or "").splitlines():
        f = M.nm_split(l.rstrip("\r\n"))
        if len(f) >= 2 and f[0].strip().lower() == key:
            return ":".join(f[1:]) or None
    return None


def profile_nets(rn, names, skip):
    """The networks of the profiles of the other interfaces that start by themselves with an address of their own (a
    port that serves, a fixed address): a port without its cable has no address, yet its network is taken."""
    out = []
    for n in names:
        if n.endswith(TMP):
            continue
        p, _ = conn_props(rn, n, ("connection.interface-name", "connection.autoconnect", "ipv4.method", "ipv4.addresses"))
        dev = p.get("connection.interface-name")
        if not dev or dev == skip or p.get("connection.autoconnect") == "no" or p.get("ipv4.method") not in ("shared", "manual"):
            continue
        for a in (p.get("ipv4.addresses") or "").split(","):
            try:
                out.append((ipaddress.IPv4Interface(a.strip()).network, "the network of the profile “%s” of %s" % (n, dev)))
            except ValueError:
                pass
    return out


def ap_connection(rn, ifc, names):
    """The NetworkManager connection in access point mode for this interface (that of the install step wifi-ap)."""
    loose = None
    for n, t in names.items():
        if t != "802-11-wireless" or n.endswith(TMP):
            continue
        p, _ = conn_props(rn, n, ("802-11-wireless.mode", "connection.interface-name"))
        if p.get("802-11-wireless.mode") != "ap":
            continue
        if ifc is None or p.get("connection.interface-name") == ifc:
            return n
        if p.get("connection.interface-name") is None:
            loose = loose or n   # bound to no interface: used when none is bound to this one
    return loose


def safe_name(s):
    return re.sub(r"[^A-Za-z0-9._-]", "_", s)[:40]


# The 5 GHz channels. An access point is put without a question on those the radio allows (radio()) outside 52 to 144,
# which are shared with the radars (a minute of listening before the access point starts, and it leaves the channel
# when one is heard; few cards do it as an access point). The others are tried only when the request forces them.
AP5 = tuple(range(36, 65, 4)) + tuple(range(100, 145, 4)) + tuple(range(149, 166, 4))
RADAR5 = range(52, 145)
UPPER5 = tuple(c + 4 for c in (36, 44, 52, 60, 100, 108, 116, 124, 132, 140, 149, 157))   # the upper channel of each 40 MHz pair
CHANNEL_ERR = "channel: auto (0), 1 to 13 (2.4 GHz), or 36 to 64, 100 to 144 and 149 to 165 by steps of 4 (5 GHz)"


def radio(rn, ifc):
    """What the Wi-Fi card of this interface may do on 5 GHz, as the kernel says it now (its rules follow the country
    of the radio): {"ap5": the channels of AP5 an access point may use without being forced, "w80": 80 MHz wide, "country": two letters
    or None when no country is set}."""
    out = {"ap5": [], "w80": False, "country": None}
    rc, o = rn(["iw", "dev", ifc, "info"])
    m = re.search(r"^\s*wiphy (\d+)", o or "", re.M) if rc == 0 else None
    if not m:
        return out
    rc, o = rn(["iw", "phy", "phy" + m.group(1), "channels"])
    for blk in re.split(r"^\s*\* ", o or "", flags=re.M)[1:] if rc == 0 else ():
        h = re.match(r"\d+(?:\.\d+)? MHz \[(\d+)\]", blk)
        if h and int(h.group(1)) in AP5 and int(h.group(1)) not in RADAR5 and not re.search(r"disabled|no IR|radar", blk, re.I):
            out["ap5"].append(int(h.group(1)))
            out["w80"] = out["w80"] or "VHT80" in blk
    rc, o = rn(["iw", "reg", "get"])
    if rc == 0:   # the rules of this card when it has its own, else those of the machine
        own = re.search(r"^phy#%s\b(.*)\ncountry (\S+?):" % m.group(1), o, re.M)
        glob = [] if own and "self" in own.group(1) else re.findall(r"^global\ncountry (\S+?):", o, re.M)   # a self-managed card ignores it
        for c in ([own.group(2)] if own else []) + glob:
            if re.fullmatch(r"[A-Z]{2}", c):
                out["country"] = c
                break
    return out


def ap_radio_check(c, cur, rd_of):
    """The band and the width an access point request leads to (cur: ap_settings() or None), or NetError when its
    radio (rd_of() -> radio()) forbids a change on 5 GHz that the request does not force."""
    ifc = c["iface"]
    was = (cur.get("band") or "bg", cur["channel"], cur["width"]) if cur else ("bg", None, None)
    band = c.get("band") or was[0]   # auto, band not said: the band set is kept
    width = c["width"]
    new = (band, (was[1] if c["channel"] is None else c["channel"]) or 0, was[2] if width is None else width)
    if band == "a" and new != (was[0], was[1] or 0, was[2]) and not c.get("force"):
        rd = rd_of()   # a change on 5 GHz: the card says what it may do, with the country its radio has now
        if c["channel"] is not None and (not rd["ap5"] or (c["channel"] and c["channel"] not in rd["ap5"])):
            raise NetError("%s may not start an access point on %s: %s. Forced, the change is tried all the same"
                           % (ifc, "the 5 GHz channel %d" % c["channel"] if c["channel"] else "5 GHz",
                              "a channel shared with the radars" if c["channel"] in RADAR5 and rd["ap5"] else
                              "the rules of its radio forbid it (those of its country: install/install.sh --only wifi-country; "
                              "or a card that never allows it)"), 409)
        if width == "80" and not rd["w80"]:
            raise NetError("%s has no 80 MHz channel on 5 GHz. Forced, the change is tried all the same" % ifc, 409)
    if width == "80" and band != "a":
        raise NetError("channel width: 80 MHz on 5 GHz only")
    if width is None and band != "a" and was[2] == "80":   # back to 2.4 GHz: never the 80 MHz of the 5 GHz profile
        width = "auto"
    return band, width


def radios(rn):
    """{interface: radio()} of the Wi-Fi interfaces."""
    rc, o = rn(["nmcli", "-t", "-f", "DEVICE,TYPE", "device"])
    return {d: radio(rn, d) for d in re.findall(r"^([^:\n]+):wifi$", o or "", re.M)} if rc == 0 else {}


AP_FIELDS = ("802-11-wireless.ssid", "802-11-wireless.channel", "802-11-wireless.channel-width", "802-11-wireless.band", "ipv4.addresses",
             "connection.interface-name")


def ap_settings(rn, ifc=None, names=None):
    """The access point profile of the machine as it is set (not as it runs): for the form, and to keep its band."""
    names = conn_names(rn) if names is None else names
    n = ap_connection(rn, ifc, names)
    if not n:
        return None
    p, o = conn_props(rn, n, AP_FIELDS)
    w = re.match(r"\d+", p.get("802-11-wireless.channel-width") or "")   # "20mhz", "20", "20 (20mhz)" by the version of nmcli
    try:
        ch = int(p.get("802-11-wireless.channel") or 0)
    except ValueError:
        ch = 0
    return {"connection": n, "iface": p.get("connection.interface-name"), "ssid": raw_prop(o, "802-11-wireless.ssid"), "channel": ch,
            "width": w.group(0) if w and int(w.group(0)) else "auto",   # 80, 160: kept by the form, not offered
            "band": p.get("802-11-wireless.band"), "address": (p.get("ipv4.addresses") or "").split(",")[0].strip() or None}


def client_profile(rn, ssid, names, ifc=None):
    """The connection to use for a network to join, and what is known of it: the existing client profile of that name
    of network (made here, by the installer or by hand; not one bound to another interface, which keeps it), else a
    new name and None; two networks never share one (safe_name alike: a short hash)."""
    for k in known(rn, names):
        if k["ssid"] == ssid and k["iface"] in (None, ifc):
            return k["connection"], k
    name = PREFIX + "wifi-" + safe_name(ssid)
    if name in names:
        name = name[:33] + "-" + hashlib.sha1(ssid.encode()).hexdigest()[:6]
    return name, None


def commands(c, rn, active=None, elsewhere=None):
    """The nmcli commands of a clean request: (connection started, [argv, ...], (old, new, priority) or None); the
    last command starts the connection. active: the connection active on the interface now; elsewhere: {connection:
    interface} for those active on the other interfaces. A checkpoint restores the profile active on its device and
    deletes the profiles made after it, nothing else: the profile active now is changed in place; another existing
    one is cloned first and the clone changed (deleted by NetworkManager if the change is undone; it replaces the old
    one once the change is kept: the pair is returned). The clone starts by itself before its profile while both
    exist (its priority + 1, given back with its name): a cable plugged while the change waits starts the new role."""
    names = conn_names(rn)
    ifc = c["iface"]
    drop_sec = False
    if c["kind"] == "ethernet":
        name, typ = PREFIX + ifc, "ethernet"
        if c["role"] == "server":
            s = ["ipv4.method", "shared", "ipv4.addresses", c["address"], "ipv4.gateway", "", "ipv4.dns", "", "ipv6.method", "disabled"]
        elif c["method"] == "dhcp":
            s = ["ipv4.method", "auto", "ipv4.addresses", "", "ipv4.gateway", "", "ipv4.dns", "", "ipv6.method", "auto"]
        else:
            s = ["ipv4.method", "manual", "ipv4.addresses", c["address"], "ipv4.gateway", c["gateway"], "ipv4.dns", c["dns"], "ipv6.method", "auto"]
    elif c["role"] == "client":
        (name, kn), typ = client_profile(rn, c["ssid"], names, ifc), "wifi"
        s = ["802-11-wireless.ssid", c["ssid"], "802-11-wireless.mode", "infrastructure"]
        if not kn:   # a known network keeps what is not asked here: a fixed address set by hand, its hidden flag
            s += ["802-11-wireless.hidden", "yes" if c.get("hidden") else "no", "ipv4.method", "auto", "ipv6.method", "auto"]
        elif c.get("hidden"):
            s += ["802-11-wireless.hidden", "yes"]
        sec = c.get("security")
        if sec is None and (c["psk"] or not kn):
            sec = "psk"
        if sec in ("psk", "sae"):   # not said, for a known network without a new passphrase: its profile keeps its own
            if not c["psk"] and not kn:
                raise NetError("%s is not a known network: give its passphrase" % c["ssid"])
            if not c["psk"] and not kn["secured"]:   # never a profile that asks for a passphrase it does not have
                raise NetError("%s is known as an open network: give its passphrase, or choose open" % c["ssid"])
            s += ["wifi-sec.key-mgmt", "sae" if sec == "sae" else "wpa-psk"] + (["wifi-sec.psk", c["psk"]] if c["psk"] else [])
        drop_sec = sec == "open" and bool(kn and kn["secured"])   # a profile that had a passphrase: its security setting goes
    else:
        cur = ap_settings(rn, ifc, names)
        name, typ = cur["connection"] if cur else PREFIX + ifc + "-ap", "wifi"
        s = ["802-11-wireless.ssid", c["ssid"], "802-11-wireless.mode", "ap"]
        band, width = ap_radio_check(c, cur, lambda: radio(rn, ifc))
        if c["channel"] is not None or not cur:
            s += ["802-11-wireless.band", band, "802-11-wireless.channel", str(c["channel"]) if c["channel"] else ""]
        if width is not None or not cur:
            s += ["802-11-wireless.channel-width", {"auto": "auto", "20": "20mhz", "40": "40mhz", "80": "80mhz"}[width or "auto"]]
        s += ["ipv4.method", "shared", "ipv4.addresses", c["address"]]
        if c["psk"]:
            s += ["wifi-sec.key-mgmt", "wpa-psk", "wifi-sec.psk", c["psk"]]
    if name not in names and c["role"] == "ap" and not c["psk"]:   # never open by omission
        raise NetError("passphrase: needed for a new access point")
    if name in names and name != active and name in (elsewhere or {}):   # never taken from the interface that runs it
        raise NetError("the profile “%s” is in use on %s: it is not moved to %s from here" % (name, elsewhere[name], ifc), 409)
    s = ["connection.interface-name", ifc] + s   # an existing profile bound to no device is bound here
    swap = None
    if name in names and name == active:
        cmds = [["nmcli", "connection", "modify", name] + s]
    elif name in names:
        new = name + TMP
        if new in names:   # (finish_swaps() settles a clone left: this one could not be)
            raise NetError("a profile “%s” is left from an earlier change, beside “%s”: delete the one that is not in use (nmcli connection delete NAME)" % (new, name), 409)
        p, _ = conn_props(rn, name, ("connection.autoconnect-priority",))
        try:
            prio = int(p.get("connection.autoconnect-priority") or 0)
        except ValueError:
            prio = 0
        cmds = [["nmcli", "connection", "clone", name, new], ["nmcli", "connection", "modify", new] + s + ["connection.autoconnect-priority", str(prio + 1)]]
        swap, name = (name, new, prio), new
    else:
        cmds = [["nmcli", "connection", "add", "type", typ, "ifname", ifc, "con-name", name, "autoconnect", "yes",
                 "connection.autoconnect-priority", "0" if c.get("role") == "ap" else PRIORITY] + s]   # a known network before the access point
    if drop_sec:
        cmds.append(["nmcli", "connection", "modify", name, "remove", "802-11-wireless-security"])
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
    if c["role"] == "ap":
        return "%s access point “%s”%s" % (c["iface"], c["ssid"], " on 5 GHz" if c.get("band") == "a" else "")
    return "%s client of “%s”" % (c["iface"], c["ssid"])


# ---- the change, its confirmation, its undoing ----

def swap_back(rn, old, new, prio=None):
    """The clone takes the name of its profile, and its priority (the clone had one more). -> (rc, output)."""
    if prio is None:
        p, _ = conn_props(rn, new, ("connection.autoconnect-priority",))
        try:
            prio = int(p.get("connection.autoconnect-priority") or 1) - 1
        except ValueError:
            prio = None
    return rn(["nmcli", "connection", "modify", new, "connection.id", old] + ([] if prio is None else ["connection.autoconnect-priority", str(prio)]), timeout=10)


def finish_swaps(rn, names=None):
    """A clone left under its temporary name (its renaming failed when the change was kept, Campaign stopped in
    between, or NetworkManager restarted while the change waited) is settled. Only called while NetworkManager holds
    no checkpoint and no change waits: a clone left then is a change in place (undone, NetworkManager would have
    deleted it). It takes the place of its profile, unless that profile is the one in use and the clone is not
    (started again by hand): the clone is then deleted. -> the names of the connections after."""
    names = conn_names(rn) if names is None else names
    left = [n for n in names if n.endswith(TMP)]
    if not left:
        return names
    rc, o = rn(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"])
    active = [M.nm_split(l)[0] for l in (o or "").splitlines()] if rc == 0 else None
    for new in left:
        old = new[:-len(TMP)]
        if old in names:
            if active is None or (new in active and old in active):
                continue   # not known, or both in use (two interfaces): the operator decides
            if old in active:
                if rn(["nmcli", "connection", "delete", new], timeout=10)[0] == 0:
                    M.event("network: the profile %s, left by a change and not in use, is deleted" % new)
                continue
            if rn(["nmcli", "connection", "delete", old], timeout=10)[0]:
                continue
        if swap_back(rn, old, new)[0] == 0:
            M.event("network: the profile %s has its name again" % old)
    KNOWN_CACHE["t"] = 0
    return conn_names(rn)


def lost_outcome(rn, p):
    """The checkpoint of a change ended well before its time: undone by somebody else, or lost by NetworkManager (it
    restarted), the change then being in place. Told from the profile the change made, when it made one."""
    made = p.get("made")
    try:
        names = conn_names(rn) if made else None
    except NetError:
        names = None
    if names is None:
        return "its checkpoint ended before its time: undone, unless NetworkManager restarted (the change is then in place)"
    return "in place, not undone: NetworkManager lost its checkpoint (restarted?)" if made in names else "undone: its checkpoint was rolled back before its time"


def pending_view(rn=None, now=None):
    """The change waiting for its confirmation, or None. Past its deadline, or gone from NetworkManager, it is over."""
    p, t = STATE["pending"], clock(now)
    cks = checkpoints(rn) if p and rn else None   # None: not known (busctl failed), not "gone"
    gone = p is not None and cks is not None and p["checkpoint"] not in cks
    if p and (t > p["until"] + 2 or gone):
        outcome = "undone by NetworkManager: not confirmed in time"
        if gone and t < p["until"] - 5:
            outcome = lost_outcome(rn, p)
        STATE["last"] = dict(p, outcome=outcome, t_end=wall(now))
        STATE["pending"] = p = None
        M.event("network: change %s" % outcome)
        M.NET_CACHE["t"] = KNOWN_CACHE["t"] = 0
    if not p:
        return None
    return {k: p[k] for k in ("id", "iface", "what", "through_you", "started", "deadline")} | {"remaining_s": max(0, int(p["until"] - t))}


def same_change(p, cid):
    """Keep and Undo name the change they were shown: a page left open acts on no other one."""
    if cid is not None and cid != p["id"]:
        raise NetError("this is not the change that waits now (another one was made since): look at the page again", 409)


def apply(req, client=None, rn=None, rescue=None, now=None):
    """Make the change inside a checkpoint; it waits for confirm() for ROLLBACK_S seconds."""
    with INET_LOCK:
        STATE["applying"] = STATE.get("applying", 0) + 1
    try:
        return apply_locked(req, client, rn, rescue, now)
    finally:
        with INET_LOCK:
            STATE["applying"] -= 1
        KNOWN_CACHE["t"] = 0


def apply_locked(req, client, rn, rescue, now):
    rn = rn or M.net_run
    with LOCK:
        if pending_view(rn, now):
            raise NetError("a change waits for its confirmation: keep it or undo it first", 409)
        cks = checkpoints(rn)
        if cks is None:   # not known is not "none": a clone must not be settled, a second checkpoint made, under one
            raise NetError("NetworkManager does not answer (its checkpoints cannot be read): nothing is changed, try again", 502)
        if cks:
            raise NetError("NetworkManager holds a checkpoint already (a change made before Campaign restarted?): it is "
                           "undone by itself within %d s; try again then" % ROLLBACK_S, 409)
        names = finish_swaps(rn)   # before the facts are read: the profile in use has its name
        facts = M.ifaces_gather(rn)
        c = validate(req, facts, rescue_iface(strict=True) if rescue is None else rescue,
                     profile_nets(rn, names, req.get("iface") if isinstance(req, dict) else None))
        rc, o = rn(["nmcli", "-g", "GENERAL.DBUS-PATH", "device", "show", c["iface"]])
        dev = (o or "").strip().splitlines()[0] if rc == 0 and (o or "").strip() else ""
        if not dev.startswith("/org/freedesktop/NetworkManager/Devices/"):
            raise NetError("NetworkManager does not know the interface %s" % c["iface"], 502)
        conns = facts["conns"]
        name, cmds, swap = commands(c, rn, (conns.get(c["iface"]) or {}).get("connection.id"),
                                    {v["connection.id"]: d for d, v in conns.items() if d != c["iface"] and (v or {}).get("connection.id")})
        you = M.client_iface(rn, client) if client else None   # before the change moves the routes
        t0, w0 = clock(now), wall(now)   # NetworkManager counts from the checkpoint
        ck = (bus(rn, "CheckpointCreate", "aouu", 1, dev, ROLLBACK_S, CK_FLAGS) or [None])[0]
        if not ck:
            raise NetError("NetworkManager made no checkpoint: nothing changed", 502)
        failed = None
        try:
            for cmd in cmds:
                up = cmd[2] == "up"
                rc, o = rn(cmd, timeout=UP_TIMEOUT if up else 10)
                if rc and up and c["kind"] == "ethernet" and not (facts["links"].get(c["iface"]) or {}).get("carrier", True):
                    break   # no cable: the connection starts by itself when one is plugged
                if rc:
                    msg = next((x.strip() for x in redact(o, c).splitlines() if x.strip()), "")[:200]   # nmcli says why: "Secrets were required"
                    failed = "%s: %s" % (" ".join(cmd[:3]), msg or "exit status %d" % rc)
                    break
        except Exception as e:   # a command that could not even be run: never a change half made left without its Undo
            failed = "the change could not be made (%s)" % type(e).__name__
        if failed:
            try:
                bus(rn, "CheckpointRollback", "o", ck)
            except NetError as e:
                raise NetError("%s; and its undoing failed (%s): NetworkManager undoes it by itself within %d s" % (failed, e, ROLLBACK_S), 502)
            finally:
                M.NET_CACHE["t"] = 0
            raise NetError("%s; the interface is back as it was" % failed, 502)
        STATE["pending"] = {"id": "%x" % int(w0 * 1000), "checkpoint": ck, "iface": c["iface"], "what": describe(c), "connection": name,
                            "made": name if cmds[0][2] in ("add", "clone") else None, "swap": swap, "through_you": you == c["iface"],
                            "started": w0, "deadline": w0 + ROLLBACK_S, "until": t0 + ROLLBACK_S}
        M.NET_CACHE["t"] = 0
        M.event("network: %s (to confirm within %d s)" % (describe(c), ROLLBACK_S))
        return pending_view(None, t0)


def confirm(rn=None, now=None, cid=None):
    rn = rn or M.net_run
    KNOWN_CACHE["t"] = 0
    with LOCK:
        p = STATE["pending"]
        if not pending_view(rn, now):
            last = STATE["last"]
            raise NetError("no change waits for its confirmation" + (" (the last one: %s)" % last["outcome"] if last and not last.get("outcome", "").startswith("kept") else ""), 409)
        same_change(p, cid)
        try:
            bus(rn, "CheckpointDestroy", "o", p["checkpoint"])
        except NetError:   # an answer lost is not a refusal: the checkpoint gone well before its time was destroyed
            cks = checkpoints(rn)
            if cks is None or p["checkpoint"] in cks or clock(now) > p["until"] - 5:
                raise
        note = ""
        if p.get("swap"):   # the clone becomes the profile: the old one deleted, the clone given its name and priority
            old, new, prio = p["swap"]
            rc, o = rn(["nmcli", "connection", "delete", old], timeout=10)
            if rc:   # never two profiles of one name: the clone keeps its own until the old one can go (finish_swaps)
                note = "; the former profile “%s” could not be deleted yet, the new one is named “%s” for now (%s)" % (old, new, M.first_line(o) or "exit status %d" % rc)
            else:
                for _ in range(2):   # a clone that keeps its temporary name is named again later (finish_swaps)
                    rc, o = swap_back(rn, old, new, prio)
                    if rc == 0:
                        break
                if rc:
                    note = "; its profile is named “%s” for now (%s)" % (new, M.first_line(o) or "exit status %d" % rc)
        STATE["last"], STATE["pending"] = dict(p, outcome="kept" + note, t_end=wall(now)), None
        M.NET_CACHE["t"] = 0
        M.event("network: %s, kept" % p["what"])
        return {"kept": p["what"] + note}


def undo(rn=None, now=None, cid=None):
    rn = rn or M.net_run
    KNOWN_CACHE["t"] = 0
    with LOCK:
        p = STATE["pending"]
        if not pending_view(rn, now):
            raise NetError("no change waits for its confirmation", 409)
        same_change(p, cid)
        bus(rn, "CheckpointRollback", "o", p["checkpoint"])
        STATE["last"], STATE["pending"] = dict(p, outcome="undone from the page", t_end=wall(now)), None
        M.NET_CACHE["t"] = 0
        M.event("network: %s, undone" % p["what"])
        return {"undone": p["what"]}


# ---- the Wi-Fi networks: those seen around, those known (the client connections made here) ----

def scan(iface, rn=None, rescan=False):
    """The networks the Wi-Fi interface sees, strongest first, one line per name. While it is an access point the card
    does not scan: the list then holds that network only, and the name of another one has to be typed."""
    rn = rn or M.net_run
    now = time.time()
    rescan = rescan and now - SCAN_T["t"] > 30   # anybody may ask (a GET): one rescan every 30 s at most
    if rescan:
        SCAN_T["t"] = now
    rc, o = rn(["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY,CHAN,IN-USE", "device", "wifi", "list", "ifname", iface,
                "--rescan", "yes" if rescan else "auto"], timeout=20)
    if rc:
        raise NetError("the networks around cannot be listed: %s" % (M.first_line(o) or "exit status %d" % rc), 502)
    seen = {}
    for l in (o or "").splitlines():   # a hidden network (no name) is left out
        f = M.nm_split(l.rstrip("\r"))
        if len(f) < 5:
            continue
        x = dict(zip(("ssid", "signal", "security", "chan", "use"), [f[0]] + [v.strip() for v in f[1:5]]))   # the name as it is
        s = x["ssid"]
        if not (x["signal"] or "0").isdigit() or not (x["chan"] or "0").isdigit():
            continue
        if not s or s in seen and int(seen[s]["signal"]) >= int(x["signal"] or 0):
            continue
        sec = x["security"] if x["security"] not in ("", "--") else ""
        seen[s] = {"ssid": s, "signal": int(x["signal"] or 0), "security": sec, "channel": int(x["chan"] or 0), "in_use": x["use"] == "*",
                   "kind": "open" if not sec else "sae" if "WPA3" in sec and "WPA2" not in sec and "WPA1" not in sec else "psk"}
    return sorted(seen.values(), key=lambda n: -n["signal"])


def known(rn=None, names=None):
    """The Wi-Fi networks the machine joins by itself: every client profile (made here, by the installer or by hand),
    their priority."""
    rn = rn or M.net_run
    out = []
    for n, typ in (conn_names(rn) if names is None else names).items():
        if typ != "802-11-wireless" or n.endswith(TMP):
            continue
        p, o = conn_props(rn, n, ("802-11-wireless.ssid", "802-11-wireless.mode", "connection.autoconnect-priority",
                                  "802-11-wireless-security.key-mgmt", "connection.interface-name"))
        if not p or p.get("802-11-wireless.mode") in ("ap", "adhoc", "mesh"):
            continue
        try:
            prio = int(p.get("connection.autoconnect-priority") or 0)
        except ValueError:
            prio = 0
        km = p.get("802-11-wireless-security.key-mgmt")
        out.append({"connection": n, "ssid": raw_prop(o, "802-11-wireless.ssid") or n, "priority": prio, "secured": bool(km), "iface": p.get("connection.interface-name"),
                    "kind": "open" if not km else "sae" if km == "sae" else "psk" if km == "wpa-psk" else "other"})
    return sorted(out, key=lambda k: (-k["priority"], k["ssid"]))


def is_wifi(rn, dev):
    rc, o = rn(["nmcli", "-t", "-f", "DEVICE,TYPE", "device"])
    return rc != 0 or any(d["device"] == dev and d["type"] == "wifi" for d in M.parse_nm_table(o, ["device", "type"]))   # not known: taken as one


def set_known(p, rn=None, rescue=None):
    """Priority of a known network (the highest one in reach is joined first), or its removal. Neither touches the
    network in use: a removal of the one in use is refused (switch the Wi-Fi to the access point first). The networks
    of the way back in are not changed from here either: what it joins at the next boot is part of it."""
    rn = rn or M.net_run
    name = (p or {}).get("connection") or ""
    if not isinstance(name, str):
        raise NetError("connection: a text")
    with LOCK:
        if STATE["pending"] is not None:   # a change that waits may hold a clone of this very profile
            raise NetError("a change waits for its confirmation: keep it or undo it first", 409)
        kn = next((k for k in known(rn) if k["connection"] == name), None)
        if not kn:
            raise NetError("no known network %r" % name, 404)
        rescue = rescue_iface(strict=True) if rescue is None else rescue
        if rescue and (kn["iface"] == rescue or (kn["iface"] is None and is_wifi(rn, rescue))):
            raise NetError("%s is the way back in chosen at the installation: the networks it joins are not changed from this page" % rescue, 403)
        if p.get("delete"):
            rc, o = rn(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"])
            if rc or name in [M.nm_split(l)[0] for l in o.splitlines()]:
                raise NetError("this network is in use: set the Wi-Fi to the access point first", 409)
            cmd, what = ["nmcli", "connection", "delete", name], "removed"
        else:
            try:
                prio = p.get("priority")
                if isinstance(prio, bool) or not isinstance(prio, (int, str)):
                    raise TypeError
                prio = int(prio)
            except (TypeError, ValueError):
                raise NetError("priority: a whole number from 1 to 999")
            if not 1 <= prio <= 999:
                raise NetError("priority: a whole number from 1 to 999")
            cmd, what = ["nmcli", "connection", "modify", name, "connection.autoconnect-priority", str(prio)], "priority %d" % prio
        rc, o = rn(cmd, timeout=10)
        if rc:
            raise NetError("%s: %s" % (" ".join(cmd[:3]), M.first_line(o) or "exit status %d" % rc), 502)
        M.event("network: known network %s: %s" % (name, what))
        KNOWN_CACHE["t"] = 0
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
def change_id(p):
    cid = p.get("id") if isinstance(p, dict) else None
    return cid if isinstance(cid, str) else None


api_confirm = api(lambda p, client: confirm(cid=change_id(p)))
api_undo = api(lambda p, client: undo(cid=change_id(p)))
api_known = api(lambda p, client: set_known(p))
api_order = api(lambda p, client: api_order_fn(p))


def status():
    """For GET /api/machine/net: the change waiting, the last one, the way back in, the known Wi-Fi networks."""
    if STATE.get("applying"):   # a change being made takes up to a minute: the page does not wait for it
        pv = {"busy": True, "what": "a change is being made", "remaining_s": ROLLBACK_S}
    elif LOCK.acquire(timeout=20):   # Keep, Undo, a priority: seconds
        try:
            pv = pending_view(M.net_run)
        finally:
            LOCK.release()
    else:
        pv = {"busy": True, "what": "a change is being made", "remaining_s": ROLLBACK_S}
    last = STATE["last"]
    now = time.time()
    if now - KNOWN_CACHE["t"] > 10 or STATE["pending"]:
        try:
            names = conn_names(M.net_run)
            KNOWN_CACHE.update(t=now, known=known(M.net_run, names), ap=ap_settings(M.net_run, None, names), radio=radios(M.net_run))
        except Exception:   # a list that cannot be read must not hide the rest
            KNOWN_CACHE.update(t=now, known=None, ap=None, radio={})
    kn = KNOWN_CACHE["known"]
    return {"pending": pv, "last": None if not last else {k: last.get(k) for k in ("what", "outcome", "t_end")} | {"age_s": max(0, int(now - last["t_end"]))},
            "rescue": rescue_iface(), "rollback_s": ROLLBACK_S, "known": kn, "ap": KNOWN_CACHE["ap"], "radio": KNOWN_CACHE["radio"], "order": order_load(),
            "inet": {k: INET[k] for k in ("iface", "ok", "since", "lost_since", "was", "fallback_since", "prefer", "prefer_key")}}


# ---- where Internet comes from: an order of the sources, and a watch on the one in use ----
# The order is a list of interfaces, "usb" standing for any phone shared by USB (its interface name changes with the
# phone; found by its driver, so a USB Ethernet adapter driven by cdc_ether / cdc_ncm counts as one too). The source
# in use is the default route of lowest metric. The watcher gives each interface of the list that has a default route
# the metric of its rank, 20, 25, 30...: below every default of NetworkManager (100 Ethernet, 600 Wi-Fi), so a listed
# source always wins over one left out, which keeps its own. It is set on the device only (`nmcli device modify`: the
# connection as applied, not the stored profile, no reconnection), so nothing stays once an interface leaves the list
# or reconnects: the watcher sets it again then.
METRIC_BASE, METRIC_STEP = 20, 5
INET = {"iface": None, "ok": None, "since": None, "lost_since": None, "was": None, "ever": False, "fallback_since": None,
        "prefer": None, "prefer_key": None, "cand": None, "seen": 0, "cand_t": None}
SETTLE_TICKS = 3          # a change of the source or of its state is believed after 3 looks in a row (about 45 s)
FALLBACK_ALERT_S = 600    # a source further in the order: told for 10 minutes (the event stays in the log)
RETRY_S = 300             # a metric that cannot be set: tried again after 5 minutes, one event per new failure
ENFORCED = {}             # device -> metric set by the watcher; FAILED: device -> (metric, message, time)
FAILED = {}
TRIED = {}                # device -> (metric asked, metric of the route then): a route that does not move is a failure
SYS_NET = "/sys/class/net"
INET_LOCK = threading.Lock()


def kind_key(dev, sys_net=None):
    """The key of an interface in the order: "usb" for a phone shared by USB (by its driver), else its name."""
    drv = os.path.basename(os.path.realpath(os.path.join(sys_net or SYS_NET, dev, "device", "driver")))
    return "usb" if drv in M.USB_TETHER_DRIVERS else dev


def order_path():
    return os.path.join(os.path.dirname(conf_path()), "internet.json")


def order_load(path=None):
    try:
        with open(path or order_path()) as f:
            o = json.load(f).get("order") or []
        return [x for x in o if isinstance(x, str)][:12]
    except (OSError, ValueError, AttributeError):
        return []


def order_save(p, path=None):
    o = (p or {}).get("order")
    if not isinstance(o, list) or len(o) > 12 or any(not isinstance(x, str) or not re.fullmatch(r"usb|[A-Za-z0-9._-]{1,15}", x) for x in o) or len(set(o)) != len(o):
        raise NetError("order: a list of interface names (and usb for a phone), each once")
    path = path or order_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".internet-")
    with os.fdopen(fd, "w") as f:
        json.dump({"order": o}, f)
    os.replace(tmp, path)
    M.event("network: order of the Internet sources: %s" % (", ".join(o) or "the one of NetworkManager"))
    with INET_LOCK:
        INET.update(fallback_since=None, prefer=None, prefer_key=None)   # a new order: the source in use is the reference again
    FAILED.clear()
    TRIED.clear()
    return {"order": o}


def wanted_metric(key, order):
    return METRIC_BASE + METRIC_STEP * order.index(key) if key in order else None


PENALTY = 20000   # added by NetworkManager to the default route of a device whose connectivity is not "full"


def base_metric(m):
    return m - PENALTY if m >= PENALTY else m


def enforce_order(rn, order=None, now=None, key=kind_key, exists=None):
    """Give each interface of the order that has a default route the metric of its rank, on the device only; give
    back its own to one the watcher changed and that left the order. -> the changes made, as text."""
    order = order_load() if order is None else order
    now = now or time.time()
    exists = exists or (lambda d: os.path.exists(os.path.join(SYS_NET, d)))
    rc, o = rn(["ip", "-4", "route", "show", "default"])
    if rc:
        return []
    cur = {}
    for r in M.parse_routes(o):
        cur.setdefault(r["dev"], base_metric(r["metric"]))   # the lowest of the device, without the penalty
    done = []
    for dev, metric in cur.items():
        want = wanted_metric(key(dev), order)
        if want is None:
            if dev not in ENFORCED:
                continue
            if metric != ENFORCED[dev]:   # reconnected since: NetworkManager gave its own again
                ENFORCED.pop(dev)
                continue
            want = -1   # left the order: back to the metric of NetworkManager
        elif metric == want:
            ENFORCED[dev] = want   # set before a restart of Campaign: still ours to give back
            TRIED.pop(dev, None)
            if FAILED.pop(dev, None):   # it held this time: said now, not at each new try
                done.append("%s metric %s" % (dev, want))
            continue
        f = FAILED.get(dev)
        if f and f[0] == want and now - f[2] < RETRY_S:
            continue
        tr = TRIED.get(dev)
        if tr and tr[0] == want and tr[1] == metric and want != -1:   # set, yet the route did not move (a route of its own)
            msg = "the route keeps the metric %d" % metric
            if not f or f[1] != msg:
                done.append("%s metric %s failed: %s" % (dev, want, msg))
            FAILED[dev] = (want, msg, now)
            TRIED.pop(dev, None)   # set again after RETRY_S: the device may only have reconnected right after
            continue
        rc, o = rn(["nmcli", "device", "modify", dev, "ipv4.route-metric", str(want), "ipv6.route-metric", str(want)], timeout=15)
        if rc == 0:
            again = bool(f) and f[0] == want and want != -1   # a new try of a metric that did not hold: told once it holds
            if not again:
                FAILED.pop(dev, None)
            TRIED[dev] = (want, metric)
            if want == -1:
                ENFORCED.pop(dev, None)
                TRIED.pop(dev, None)
            else:
                ENFORCED[dev] = want
            if not again:
                done.append("%s metric %s" % (dev, "of NetworkManager" if want == -1 else want))
        else:
            msg = M.first_line(o) or "exit status %d" % rc
            if not f or f[1] != msg or f[0] != want:   # one event per new failure, not one per look
                done.append("%s metric %s failed: %s" % (dev, want, msg))
            FAILED[dev] = (want, msg, now)
    for dev in [d for d in ENFORCED if d not in cur and not exists(d)]:   # gone (unplugged): NetworkManager starts afresh
        ENFORCED.pop(dev)
        TRIED.pop(dev, None)
    if done:
        M.event("network: Internet order: " + ", ".join(done))
        M.NET_CACHE["t"] = 0
    return done


def inet_tick(rn, now=None, order=None, key=kind_key):
    """Follow the source of Internet: which interface, whether Internet answers; an event when it changes, once the
    change has lasted SETTLE_TICKS looks (NetworkManager says "unknown" or "limited" for a moment after a route moves)."""
    now = now or time.time()
    rc, o = rn(["ip", "-4", "route", "show", "default"])
    routes = M.parse_routes(o) if rc == 0 else []
    rc, o = rn(["nmcli", "-t", "networking", "connectivity"])
    conn = o.strip().lower() if rc == 0 and o.strip() else None
    ifc = routes[0]["dev"] if routes else None
    ok = bool(ifc) and conn not in ("none", "limited", "portal")   # "unknown" or no answer: a route is taken as Internet
    order = order_load() if order is None else order
    with INET_LOCK:
        cand = (ifc, ok)
        if INET["since"] is not None and cand != (INET["iface"], INET["ok"]):
            if INET["cand"] == cand:
                INET["seen"] += 1
            else:
                INET.update(cand=cand, seen=1, cand_t=now)
            if INET["seen"] < SETTLE_TICKS:
                return dict(INET)
            now = INET["cand_t"]   # the change dates from when it was first seen
        if INET["since"] is None or cand != (INET["iface"], INET["ok"]):
            if INET["since"] is not None:
                M.event("network: Internet %s" % ("through %s" % ifc if ok else "not answering (route through %s)" % ifc if ifc else
                                                  "lost (it came through %s)" % INET["iface"] if INET["ok"] else "lost"))
            if not ok and INET["ok"]:
                INET["lost_since"], INET["was"] = now, INET["iface"]
            if ok:
                INET["lost_since"] = None
            INET.update(iface=ifc, ok=ok, since=now)
        INET.update(cand=None, seen=0)
        INET["ever"] = INET["ever"] or ok
        rank = lambda k: order.index(k) if k in order else len(order)
        k = key(ifc) if ifc else None
        if ok and (INET["prefer_key"] is None or rank(k) <= rank(INET["prefer_key"])):
            INET.update(prefer=ifc, prefer_key=k, fallback_since=None)   # the best source seen in use: the one to come back to
        elif ok and rank(k) > rank(INET["prefer_key"]):
            INET["fallback_since"] = INET["fallback_since"] or now
        return dict(INET)


def inet_alerts(now=None):
    """For the alerts of Campaign: Internet lost after it was there, or coming from a source further in the order."""
    now = now or time.time()
    with INET_LOCK:
        s = dict(INET)
    out = []
    p = STATE["pending"]
    if p:   # seen from every tab: the banner is in the Machine tab only
        out.append(("warn", "Network: “%s” waits to be kept (Machine tab, Network): undone by itself at %s UTC"
                    % (p["what"], time.strftime("%H:%M:%S", time.gmtime(p["deadline"]))), "net-pending"))
    if s["ever"] and s["ok"] is False and s["lost_since"]:
        out.append(("warn", "Internet LOST since %s UTC (it came through %s): the clock keeps its source, the dashboard works on the local networks"
                    % (time.strftime("%H:%M", time.gmtime(s["lost_since"])), s["was"] or "?"), "inet-lost"))
    if s["ok"] and s["fallback_since"] and now - s["fallback_since"] < FALLBACK_ALERT_S:
        out.append(("warn", "Internet now comes through %s: %s, higher in the order, stopped at %s UTC (Machine tab, Network)"
                    % (s["iface"], s["prefer_key"] if s["prefer_key"] == "usb" else s["prefer"], time.strftime("%H:%M", time.gmtime(s["fallback_since"]))), "inet-fallback"))
    return out


def quiet(rn):
    """No change being made or waiting, no checkpoint of NetworkManager (one left before a restart of Campaign
    included): the metrics may be set."""
    if STATE["pending"] is not None or STATE.get("applying"):
        return False
    cks = checkpoints(rn)
    return cks is not None and not cks   # not known (busctl failed): not this time


def enforce_now(rn, order):
    if LOCK.acquire(blocking=False):
        try:
            if quiet(rn):
                try:
                    finish_swaps(rn)
                except NetError:   # NetworkManager busy: next look
                    pass
                return enforce_order(rn, order)
        finally:
            LOCK.release()
    return None


def api_order_fn(p):
    r = order_save(p)
    done = enforce_now(M.net_run, r["order"])
    return dict(r, applied=done, later=done is None)


def watcher(rn=None, period=15):
    rn = rn or M.net_run
    while True:
        try:
            enforce_now(rn, None)
            inet_tick(rn)
        except Exception as e:
            print("network watcher:", e, flush=True)
        time.sleep(period)


def start():
    threading.Thread(target=watcher, daemon=True).start()


def scan_api(q):
    """GET /api/machine/net/scan?iface=&rescan=1."""
    try:
        ifc = (q.get("iface") or [""])[0]
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,15}", ifc):
            raise NetError("interface: a name of up to 15 letters, digits, '.', '_' or '-'")
        return 200, {"networks": scan(ifc, rescan=(q.get("rescan") or ["0"])[0] == "1")}
    except NetError as e:
        return e.code, {"error": str(e)}
