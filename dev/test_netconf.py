#!/usr/bin/env python3
"""Tests of the changes of the network (meteorlink/machine/netconf.py) on a fake nmcli and a fake busctl: what is
refused, the commands run, the checkpoint around them, its confirmation, its undoing, a failure in the middle.
Plain python3, no dependency:   python3 dev/test_netconf.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.machine import machine as M        # noqa: E402
from meteorlink.machine import netconf as NC       # noqa: E402
import net_samples as S    # noqa: E402

N = [0, 0]
PSK = "s3cret pass!"


def eq(got, want, what):
    N[0] += 1
    if got != want:
        N[1] += 1
        print("FAIL %s: got %r, want %r" % (what, got, want))


class NM:
    """The recorded outputs of meteor (net_samples), plus a NetworkManager that keeps its connections and checkpoints."""
    def __init__(self, fail=None, carrier=True, **over):
        if not carrier:
            over["ip_link"] = S.IP_LINK
        self.base = S.runner(**over)
        self.conns = {"ap-ssh": "802-11-wireless", "netplan-enp86s0": "802-3-ethernet", "lo": "loopback"}
        self.ck, self.n, self.calls, self.fail = set(), 0, [], fail
        self.rolled, self.destroyed = [], []

    def __call__(self, cmd, timeout=4):
        self.calls.append(list(cmd))
        c = " ".join(cmd)
        if cmd[0] == "busctl":
            if "get-property" in cmd:
                return 0, json.dumps({"type": "ao", "data": sorted(self.ck)})
            m = cmd[cmd.index("call") + 4]
            if m == "CheckpointCreate":
                self.n += 1
                p = "/org/freedesktop/NetworkManager/Checkpoint/%d" % self.n
                self.ck = {p}   # DESTROY_ALL
                return 0, json.dumps({"type": "o", "data": [p]})
            p = cmd[-1]
            if p not in self.ck:
                return 1, "Call failed: checkpoint does not exist"
            self.ck.discard(p)
            (self.rolled if m == "CheckpointRollback" else self.destroyed).append(p)
            return 0, "{}"
        if c.startswith("nmcli -g GENERAL.DBUS-PATH device show "):
            return 0, "/org/freedesktop/NetworkManager/Devices/%d\n" % {"enp86s0": 2, "enp87s0": 3, "wlp88s0f0": 4}.get(cmd[-1], 9)
        if c == "nmcli -t -f NAME,TYPE connection show":
            return 0, "".join("%s:%s\n" % kv for kv in self.conns.items())
        if c.startswith("nmcli -t -f 802-11-wireless.mode,connection.interface-name connection show "):
            return (0, "802-11-wireless.mode:ap\nconnection.interface-name:wlp88s0f0\n") if cmd[-1] == "ap-ssh" else (0, "")
        if cmd[:3] == ["nmcli", "connection", "add"]:
            if self.fail == "add":
                return 4, "Error: failed to add: " + c
            self.conns[cmd[cmd.index("con-name") + 1]] = {"ethernet": "802-3-ethernet", "wifi": "802-11-wireless"}[cmd[4]]
            return 0, "Connection successfully added.\n"
        if cmd[:3] == ["nmcli", "connection", "modify"]:
            return 0, ""
        if cmd[:3] == ["nmcli", "connection", "up"]:
            return (4, "Error: Connection activation failed: Secrets were required, but not provided (psk %s)\n" % PSK) if self.fail == "up" else (0, "Connection successfully activated\n")
        if cmd[:4] == ["ip", "-4", "route", "get"]:
            dev = "enp87s0" if cmd[4].startswith("10.44.") else "enp86s0" if cmd[4].startswith("192.168.12.") else "wlp88s0f0"
            return 0, "%s dev %s src 10.42.0.1 uid 1000\n    cache\n" % (cmd[4], dev)
        return self.base(cmd, timeout)

    def ran(self, verb):
        return [c for c in self.calls if c[:3] == ["nmcli", "connection", verb]]


def err(fn, *a, **k):
    try:
        fn(*a, **k)
    except NC.NetError as e:
        return e.code, str(e)
    return None


def reset():
    NC.STATE.update(pending=None, last=None)


M.event = lambda msg: EVENTS.append(msg)
EVENTS = []

# ---- the way back in ----
with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "network.toml")
    open(p, "w").write('# comment\nrescue = "enp87s0"\n')
    eq(NC.rescue_iface(p), "enp87s0", "rescue read")
    open(p, "w").write('rescue = "none"\n')
    eq(NC.rescue_iface(p), None, "rescue none")
    eq(NC.rescue_iface(os.path.join(d, "missing")), None, "no file")

# ---- what is refused, before anything runs ----
F = M.ifaces_gather(NM())
V = lambda req, rescue=None: err(NC.validate, req, F, rescue)
eq(V({"iface": "eth9", "role": "server"})[1], "no network interface 'eth9'", "unknown interface")
eq(V({"iface": "enp87s0", "role": "server"}, "enp87s0")[0], 403, "the way back in is never changed")
eq(V({"iface": "enp87s0", "role": "ap"})[1], "role of enp87s0: one of server, client", "an Ethernet port is no access point")
eq(V({"iface": "enp87s0", "role": "server", "address": "10.42.0.7/24"})[1],
   "address of the machine: 10.42.0.0/24 overlaps 10.42.0.0/24, a network the machine is already on", "server on the network of the access point")
eq(V({"iface": "enp87s0", "role": "server", "address": "8.8.8.1/24"})[1][:47], "address of the machine: a private address (10.x", "public address refused")
eq(V({"iface": "enp87s0", "role": "server", "address": "10.44.0.0/24"})[1][:58], "address of the machine: 10.44.0.0 is the address of the ne", "network address refused")
eq(V({"iface": "enp87s0", "role": "server", "address": "10.44.0.1"})[1], "address of the machine: give the prefix too, as 10.44.0.1/24", "prefix needed")
eq(V({"iface": "enp87s0", "role": "client", "method": "manual", "address": "192.168.5.20/24", "gateway": "192.168.6.1"})[1],
   "router: 192.168.6.1 is not on the network 192.168.5.0/24", "router off the network")
eq(V({"iface": "enp87s0", "role": "client", "method": "manual", "address": "192.168.5.20/24", "dns": "1.1.1.1, nope"})[1],
   "name servers: not an IPv4 address: 'nope'", "bad name server")
eq(V({"iface": "wlp88s0f0", "role": "client", "ssid": "x" * 33, "psk": PSK})[1], "network name (SSID): 1 to 32 bytes", "SSID too long")
eq(V({"iface": "wlp88s0f0", "role": "client", "ssid": "Obs", "psk": "short"})[1], "passphrase: 8 to 63 printable ASCII characters", "passphrase too short")
eq(V({"iface": "wlp88s0f0", "role": "client", "ssid": "Obs", "psk": "é" * 9})[1], "passphrase: 8 to 63 printable ASCII characters", "passphrase not ASCII")
eq(V({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor", "channel": 36})[1], "channel: auto (0) or 1 to 13 (2.4 GHz)", "no 5 GHz access point")
eq(V({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor", "width": "80"})[1], "channel width: auto, 20 or 40 MHz", "width")
eq(NC.validate({"iface": "enp87s0", "role": "client", "method": "manual", "address": "192.168.5.20/24", "gateway": "192.168.5.1", "dns": "192.168.5.1 1.1.1.1"}, F),
   {"iface": "enp87s0", "kind": "ethernet", "role": "client", "method": "manual", "address": "192.168.5.20/24", "gateway": "192.168.5.1", "dns": "192.168.5.1,1.1.1.1"},
   "a clean manual client")
eq(NC.validate({"iface": "enp87s0", "role": "server"}, F)["address"], "10.43.0.1/24", "the default address of a port that serves")

# ---- a change: checkpoint, commands, waiting, kept ----
reset()
nm = NM()
pv = NC.apply({"iface": "enp87s0", "role": "server", "address": "10.44.0.1/24"}, client="10.42.0.57", rn=nm, rescue=None, now=1000)
eq(nm.calls[[c[0] for c in nm.calls].index("busctl")][6:], ["CheckpointCreate", "aouu", "1", "/org/freedesktop/NetworkManager/Devices/3", "120", "3"],
   "a checkpoint on this interface only, rolled back by NetworkManager after 120 s")
i_ck = next(i for i, c in enumerate(nm.calls) if c[0] == "busctl")
i_add = next(i for i, c in enumerate(nm.calls) if c[:3] == ["nmcli", "connection", "add"])
eq(i_ck < i_add, True, "the checkpoint before any change")
eq(nm.ran("add")[0][3:13], ["type", "ethernet", "ifname", "enp87s0", "con-name", "meteorlink-enp87s0", "autoconnect", "yes", "connection.autoconnect-priority", "100"],
   "the connection made, started at boot first")
eq(nm.ran("add")[0][13:], ["ipv4.method", "shared", "ipv4.addresses", "10.44.0.1/24", "ipv4.gateway", "", "ipv4.dns", "", "ipv6.method", "disabled"], "serves a network")
eq(nm.ran("up"), [["nmcli", "connection", "up", "meteorlink-enp87s0"]], "started")
eq((pv["iface"], pv["remaining_s"], pv["through_you"], pv["what"]), ("enp87s0", 120, False, "enp87s0 serves a network, 10.44.0.1/24"), "waiting for its confirmation")
eq(err(NC.apply, {"iface": "enp86s0", "role": "client"}, rn=nm, rescue=None, now=1010)[0], 409, "one change at a time")
eq(NC.pending_view(nm, 1030)["remaining_s"], 90, "time left")
eq(NC.confirm(rn=nm, now=1040), {"kept": "enp87s0 serves a network, 10.44.0.1/24"}, "kept")
eq((nm.destroyed, nm.rolled, NC.STATE["pending"], NC.STATE["last"]["outcome"]), (["/org/freedesktop/NetworkManager/Checkpoint/1"], [], None, "kept"), "checkpoint destroyed")
eq(err(NC.confirm, rn=nm)[0], 409, "nothing more to confirm")
eq(EVENTS[-2:], ["network: enp87s0 serves a network, 10.44.0.1/24 (to confirm within 120 s)", "network: enp87s0 serves a network, 10.44.0.1/24, kept"], "events")

# a second change of the same interface: the connection is changed, not made again
NC.apply({"iface": "enp87s0", "role": "client"}, rn=nm, rescue=None, now=2000)
eq((len(nm.ran("add")), nm.ran("modify")[-1][3:6]), (1, ["meteorlink-enp87s0", "ipv4.method", "auto"]), "modified, not added twice")
eq(NC.undo(rn=nm, now=2010), {"undone": "enp87s0 client, address given by the network"}, "undone from the page")
eq((nm.rolled, NC.STATE["last"]["outcome"]), (["/org/freedesktop/NetworkManager/Checkpoint/2"], "undone from the page"), "rolled back")

# not confirmed: NetworkManager undoes it, the page learns it
NC.apply({"iface": "enp87s0", "role": "server", "address": "10.45.0.1/24"}, client="10.44.0.12", rn=nm, rescue=None, now=3000)
eq(NC.pending_view(nm, 3010)["through_you"], True, "the browser comes through this interface")
nm.ck.clear()   # NetworkManager rolled back at the deadline
eq(NC.pending_view(nm, 3125), None, "over")
eq(NC.STATE["last"]["outcome"], "undone by NetworkManager: not confirmed in time", "the outcome told")
eq(err(NC.confirm, rn=nm, now=3126), (409, "no change waits for its confirmation (the last one was undone: undone by NetworkManager: not confirmed in time)"), "too late to keep it")

# ---- a failure in the middle: rolled back at once, the passphrase never shown ----
reset()
nm = NM(fail="up")
e = err(NC.apply, {"iface": "wlp88s0f0", "role": "client", "ssid": "Observatory", "psk": PSK}, rn=nm, rescue=None, now=4000)
eq((e[0], "********" in e[1], PSK in e[1], NC.STATE["pending"]), (502, True, False, None), "activation failed: error without the passphrase")
eq(len(nm.rolled), 1, "rolled back at once")
add = nm.ran("add")[0]
eq((add[add.index("con-name") + 1], add[add.index("802-11-wireless.mode") + 1], add[add.index("wifi-sec.psk") + 1]),
   ("meteorlink-wifi-Observatory", "infrastructure", PSK), "Wi-Fi client connection")
nm = NM(fail="add")
e = err(NC.apply, {"iface": "wlp88s0f0", "role": "client", "ssid": "Obs", "psk": PSK}, rn=nm, rescue=None, now=4100)
eq((e[0], PSK in e[1], len(nm.rolled)), (502, False, 1), "add failed: rolled back, passphrase hidden")

# ---- no cable: a DHCP client cannot start now, it is not an error ----
reset()
nm = NM(fail="up", carrier=False)
pv = NC.apply({"iface": "enp87s0", "role": "client"}, rn=nm, rescue=None, now=5000)
eq((pv["iface"], nm.rolled), ("enp87s0", []), "no cable: waits for its cable, no rollback")
NC.undo(rn=nm, now=5001)

# ---- the access point: the connection of the install step is changed, not a second one made ----
reset()
nm = NM()
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor", "psk": "", "channel": 5, "width": "40"}, rn=nm, rescue=None, now=6000)
m = nm.ran("modify")[0]
eq((m[3], m[m.index("802-11-wireless.channel") + 1], m[m.index("802-11-wireless.channel-width") + 1], "wifi-sec.psk" in m, nm.ran("add")),
   ("ap-ssh", "5", "40mhz", False, []), "access point modified, passphrase kept when none given")
NC.undo(rn=nm, now=6001)
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor"}, rn=nm, rescue=None, now=6100)
m = nm.ran("modify")[-1]
eq((m[m.index("802-11-wireless.channel") + 1], m[m.index("802-11-wireless.channel-width") + 1]), ("", "auto"), "channel chosen by NetworkManager")
NC.undo(rn=nm, now=6101)

# ---- what nmcli never gets, whatever the request ----
eq(any("--show-secrets" in c or "sudo" in c for c in nm.calls), False, "no secret asked, no sudo")

# ---- the routes ----
reset()
code, obj = NC.api(lambda p, client: NC.apply(p, client, rn=NM(), rescue="enp87s0"))({"iface": "enp87s0", "role": "client"})
eq((code, obj["error"][:43]), (403, "enp87s0 is the way back in chosen at the in"), "route: the way back in refused")

print("%d checks, %d failed" % (N[0], N[1]))
sys.exit(1 if N[1] else 0)
