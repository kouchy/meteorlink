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
    """The recorded outputs of meteor (net_samples), plus a NetworkManager that keeps its connections and checkpoints
    as the real one does: a checkpoint restores the profile active on its device and deletes the profiles made after
    it; a profile changed while inactive stays changed. settings: {connection: {property: value}}."""
    def __init__(self, fail=None, carrier=True, active=None, **over):
        if not carrier:
            over["ip_link"] = S.IP_LINK
        self.base = S.runner(**over)
        self.conns = {"ap-ssh": "802-11-wireless", "netplan-enp86s0": "802-3-ethernet", "lo": "loopback"}
        self.settings = {n: {} for n in self.conns}
        self.settings["ap-ssh"] = {"802-11-wireless.ssid": "meteor", "802-11-wireless.mode": "ap"}
        self.active = active or {"wlp88s0f0": "ap-ssh", "enp86s0": "netplan-enp86s0"}
        self.ck, self.n, self.calls, self.fail = set(), 0, [], fail
        self.rolled, self.destroyed, self.snap = [], [], {}

    def __call__(self, cmd, timeout=4):
        self.calls.append(list(cmd))
        c = " ".join(cmd)
        if cmd[0] == "busctl":
            if "get-property" in cmd:
                return 0, json.dumps({"type": "ao", "data": sorted(self.ck)})
            m = cmd[cmd.index("call") + 4]
            if m == "CheckpointCreate":
                if self.ck:
                    return 1, "Call failed: device already in a checkpoint"
                self.n += 1
                p = "/org/freedesktop/NetworkManager/Checkpoint/%d" % self.n
                dev = {"/org/freedesktop/NetworkManager/Devices/%d" % v: k for k, v in {"enp86s0": 2, "enp87s0": 3, "wlp88s0f0": 4}.items()}[cmd[-3]]
                act = self.active.get(dev)
                self.snap = {"names": set(self.conns), "active": act, "settings": dict(self.settings.get(act, {})), "dev": dev}
                self.ck = {p}
                return 0, json.dumps({"type": "o", "data": [p]})
            p = cmd[-1]
            if p not in self.ck:
                return 1, "Call failed: checkpoint does not exist"
            self.ck.discard(p)
            if m == "CheckpointRollback":
                self.rolled.append(p)
                self.rollback()
            else:
                self.destroyed.append(p)
            return 0, "{}"
        if c.startswith("nmcli -g GENERAL.DBUS-PATH device show "):
            return 0, "/org/freedesktop/NetworkManager/Devices/%d\n" % {"enp86s0": 2, "enp87s0": 3, "wlp88s0f0": 4}.get(cmd[-1], 9)
        if c == "nmcli -t -f NAME,UUID,TYPE,DEVICE connection show --active":   # what is active is what this NetworkManager says
            return 0, "".join("%s:%s:%s:%s\n" % (n, UUIDS.get(n, n), self.conns[n], d) for d, n in self.active.items() if n in self.conns) + "lo:%s:loopback:lo\n" % UUIDS["lo"]
        if c.startswith("nmcli -t -f connection.id,connection.type,") and cmd[-1] in self.conns:
            return 0, "connection.id:%s\nconnection.type:%s\n" % (cmd[-1], self.conns[cmd[-1]]) + "".join("%s:%s\n" % kv for kv in self.settings[cmd[-1]].items() if kv[0].startswith("ipv4."))
        if c == "nmcli -t -f NAME,TYPE connection show":
            return 0, "".join("%s:%s\n" % kv for kv in self.conns.items())
        if c.startswith("nmcli -t -f 802-11-wireless.mode,connection.interface-name connection show "):
            return (0, "802-11-wireless.mode:ap\nconnection.interface-name:wlp88s0f0\n") if cmd[-1] == "ap-ssh" else (0, "")
        if cmd[:3] == ["nmcli", "connection", "add"]:
            if self.fail == "add":
                return 4, "Error: failed to add: " + c
            n = cmd[cmd.index("con-name") + 1]
            self.conns[n] = {"ethernet": "802-3-ethernet", "wifi": "802-11-wireless"}[cmd[4]]
            self.settings[n] = dict(zip(cmd[13::2], cmd[14::2]))
            return 0, "Connection successfully added.\n"
        if cmd[:3] == ["nmcli", "connection", "modify"]:
            s = self.settings.setdefault(cmd[3], {})
            for k, v in zip(cmd[4::2], cmd[5::2]):
                if k == "connection.id":
                    self.conns[v] = self.conns.pop(cmd[3])
                    self.settings[v] = self.settings.pop(cmd[3])
                else:
                    s[k] = v
            return 0, ""
        if cmd[:3] == ["nmcli", "connection", "clone"]:
            self.conns[cmd[4]] = self.conns[cmd[3]]
            self.settings[cmd[4]] = dict(self.settings[cmd[3]])
            return 0, ""
        if cmd[:3] == ["nmcli", "connection", "delete"]:
            self.conns.pop(cmd[3], None)
            self.settings.pop(cmd[3], None)
            return 0, ""
        if cmd[:3] == ["nmcli", "connection", "up"]:
            if self.fail == "up":
                return 4, "Error: Connection activation failed: Secrets were required, but not provided (psk %s)\n" % PSK
            self.active[self.settings.get(cmd[3], {}).get("connection.interface-name") or self.snap.get("dev")] = cmd[3]
            return 0, "Connection successfully activated\n"
        if cmd[:4] == ["ip", "-4", "route", "get"]:
            dev = "enp87s0" if cmd[4].startswith("10.44.") else "enp86s0" if cmd[4].startswith("192.168.12.") else "wlp88s0f0"
            return 0, "%s dev %s src 10.42.0.1 uid 1000\n    cache\n" % (cmd[4], dev)
        return self.base(cmd, timeout)

    def rollback(self):
        s = self.snap
        for n in set(self.conns) - s["names"]:   # DELETE_NEW_CONNECTIONS
            del self.conns[n]
            self.settings.pop(n, None)
        if s["active"]:
            self.settings[s["active"]] = dict(s["settings"])
        self.active[s["dev"]] = s["active"]

    def ran(self, verb):
        return [c for c in self.calls if c[:3] == ["nmcli", "connection", verb]]


UUIDS = {"ap-ssh": "01996a2f-5650-47af-8f2e-6d0909737650", "netplan-enp86s0": "78726eb1-282c-32c9-9ecf-1556ab2dad8d", "lo": "51ed5454-a9ab-413a-95da-15d1b5682065"}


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
eq(next(c for c in nm.calls if "call" in c)[6:], ["CheckpointCreate", "aouu", "1", "/org/freedesktop/NetworkManager/Devices/3", "120", "2"],
   "a checkpoint on this interface only, rolled back by NetworkManager after 120 s")
i_ck = next(i for i, c in enumerate(nm.calls) if "call" in c)
i_add = next(i for i, c in enumerate(nm.calls) if c[:3] == ["nmcli", "connection", "add"])
eq(i_ck < i_add, True, "the checkpoint before any change")
eq(nm.ran("add")[0][3:13], ["type", "ethernet", "ifname", "enp87s0", "con-name", "meteorlink-enp87s0", "autoconnect", "yes", "connection.autoconnect-priority", "100"],
   "the connection made, started at boot first")
eq(nm.ran("add")[0][13:15], ["connection.interface-name", "enp87s0"], "bound to its device")
eq(nm.ran("add")[0][15:], ["ipv4.method", "shared", "ipv4.addresses", "10.44.0.1/24", "ipv4.gateway", "", "ipv4.dns", "", "ipv6.method", "disabled"], "serves a network")
eq(nm.ran("up"), [["nmcli", "connection", "up", "meteorlink-enp87s0"]], "started")
eq((pv["iface"], pv["remaining_s"], pv["through_you"], pv["what"]), ("enp87s0", 120, False, "enp87s0 serves a network, 10.44.0.1/24"), "waiting for its confirmation")
eq(err(NC.apply, {"iface": "enp86s0", "role": "client"}, rn=nm, rescue=None, now=1010)[0], 409, "one change at a time")
eq(NC.pending_view(nm, 1030)["remaining_s"], 90, "time left")
eq(NC.confirm(rn=nm, now=1040), {"kept": "enp87s0 serves a network, 10.44.0.1/24"}, "kept")
eq((nm.destroyed, nm.rolled, NC.STATE["pending"], NC.STATE["last"]["outcome"]), (["/org/freedesktop/NetworkManager/Checkpoint/1"], [], None, "kept"), "checkpoint destroyed")
eq(err(NC.confirm, rn=nm)[0], 409, "nothing more to confirm")
eq(EVENTS[-2:], ["network: enp87s0 serves a network, 10.44.0.1/24 (to confirm within 120 s)", "network: enp87s0 serves a network, 10.44.0.1/24, kept"], "events")

# a second change of the same interface (its profile active now): changed in place, not made again
NC.apply({"iface": "enp87s0", "role": "client"}, rn=nm, rescue=None, now=2000)
eq((len(nm.ran("add")), nm.ran("modify")[-1][3], nm.ran("modify")[-1][6:8], nm.ran("clone")), (1, "meteorlink-enp87s0", ["ipv4.method", "auto"], []), "modified in place, not added twice")
eq(NC.undo(rn=nm, now=2010), {"undone": "enp87s0 client, address given by the network"}, "undone from the page")
eq((nm.rolled, NC.STATE["last"]["outcome"]), (["/org/freedesktop/NetworkManager/Checkpoint/2"], "undone from the page"), "rolled back")

# not confirmed: NetworkManager undoes it, the page learns it, also before the deadline
NC.apply({"iface": "enp87s0", "role": "server", "address": "10.45.0.1/24"}, client="10.44.0.12", rn=nm, rescue=None, now=3000)
eq(NC.pending_view(nm, 3010)["through_you"], True, "the browser comes through this interface")
eq(NC.pending_view(nm, 3010)["deadline"], 3120, "the deadline counted from the checkpoint")
nm.ck.clear()   # NetworkManager rolled back
eq(NC.pending_view(nm, 3050), None, "seen as over before the deadline")
eq(NC.STATE["last"]["outcome"], "undone by NetworkManager: not confirmed in time", "the outcome told")
eq(err(NC.confirm, rn=nm, now=3051), (409, "no change waits for its confirmation (the last one was undone: undone by NetworkManager: not confirmed in time)"), "too late to keep it")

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

# ---- a profile that is not active is cloned: a rollback cannot restore it, a kept change replaces it ----
reset()
nm = NM(active={"wlp88s0f0": "meteorlink-wifi-Obs", "enp86s0": "netplan-enp86s0"})
nm.conns["meteorlink-wifi-Obs"] = "802-11-wireless"; nm.settings["meteorlink-wifi-Obs"] = {"802-11-wireless.ssid": "Obs"}
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor2", "psk": "n3w passphrase"}, rn=nm, rescue=None, now=7000)
eq((nm.ran("clone")[0][3:], nm.ran("modify")[0][3], nm.ran("up")[0][3]), (["ap-ssh", "ap-ssh-new"], "ap-ssh-new", "ap-ssh-new"), "the inactive access point cloned, the clone changed and started")
NC.undo(rn=nm, now=7010)
eq((nm.settings["ap-ssh"]["802-11-wireless.ssid"], "ap-ssh-new" in nm.conns, nm.active["wlp88s0f0"]), ("meteor", False, "meteorlink-wifi-Obs"), "undone: the access point as it was, the clone gone")
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor2", "psk": "n3w passphrase"}, rn=nm, rescue=None, now=7100)
eq(NC.confirm(rn=nm, now=7110)["kept"], "wlp88s0f0 access point “meteor2”", "kept")
eq((nm.settings.get("ap-ssh", {}).get("802-11-wireless.ssid"), "ap-ssh-new" in nm.conns), ("meteor2", False), "kept: the clone took the name of the old profile")
eq(any(PSK in json.dumps(x, default=str) or "n3w passphrase" in json.dumps(x, default=str) for x in (NC.STATE, EVENTS)), False, "no passphrase kept in the state nor the events")

# ---- a checkpoint left from before (Campaign restarted while a change waited): refused, never made permanent ----
reset()
nm = NM()
nm.ck = {"/org/freedesktop/NetworkManager/Checkpoint/9"}
eq(err(NC.apply, {"iface": "enp87s0", "role": "server"}, rn=nm, rescue=None, now=8000)[0], 409, "a checkpoint already there: refused")
eq((nm.ran("add"), nm.ran("modify")), ([], []), "nothing changed")

# ---- the other checks of the audit ----
eq(V({"iface": "wlp88s0f0", "role": "ap", "ssid": "m", "address": "8.8.8.1/24"})[1].startswith("address of the machine on the access point: a private address"), True, "access point: public address refused")
eq(V({"iface": "wlp88s0f0", "role": "ap", "ssid": "m", "address": "10.50.0.1/32"})[1][-24:], "a prefix from /16 to /30", "access point: /32 refused")
eq(V({"iface": "enp87s0", "role": "client", "method": "manual", "address": "10.42.0.9/24"})[1], "fixed address: 10.42.0.0/24 overlaps 10.42.0.0/24, a network the machine is already on", "fixed address on another network of the machine")
eq(V({"iface": "enp87s0", "role": "server", "address": "127.0.0.2/24"})[1][:40], "address of the machine: a private addres", "loopback refused")
eq(V({"iface": 5, "role": "server"}), (400, "iface: a text"), "a number for the interface")
eq(V({"iface": "wlp88s0f0", "role": "ap", "ssid": "m", "channel": "x"})[0], 400, "channel not a number")
eq(V({"iface": "wlp88s0f0", "role": "ap", "ssid": "m", "channel": 5.9})[0], 400, "channel not whole")
eq(V("not a dict")[1], "no network interface ''", "not an object")
reset()
nm = NM()
eq(err(NC.apply, {"iface": "wlp88s0f0", "role": "client", "ssid": "Nowhere", "known": True}, rn=nm, rescue=None, now=9000)[1], "Nowhere is not a known network: give its passphrase", "known claimed, not known")
eq(err(NC.apply, {"iface": "wlp88s0f0", "role": "ap", "ssid": "x"}, rn=NM(), rescue=None, now=9001) is None, True, "the existing access point keeps its passphrase")
reset()

# ---- what nmcli never gets, whatever the request ----
eq(any("--show-secrets" in c or "sudo" in c for c in nm.calls), False, "no secret asked, no sudo")

# ---- the routes ----
reset()
code, obj = NC.api(lambda p, client: NC.apply(p, client, rn=NM(), rescue="enp87s0"))({"iface": "enp87s0", "role": "client"})
eq((code, obj["error"][:43]), (403, "enp87s0 is the way back in chosen at the in"), "route: the way back in refused")

print("%d checks, %d failed" % (N[0], N[1]))
sys.exit(1 if N[1] else 0)
