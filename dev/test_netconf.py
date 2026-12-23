#!/usr/bin/env python3
"""Tests of the changes of the network (meteorlink/machine/netconf.py) on a fake nmcli and a fake busctl (net_fake.py):
what is refused, the commands run, the checkpoint around them, its confirmation, its undoing, a failure in the middle.
Whole role changes and random sequences of them: test_netconf_scenarios.py.
Plain python3, no dependency:   python3 dev/test_netconf.py"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.machine import machine as M        # noqa: E402
from meteorlink.machine import netconf as NC       # noqa: E402
from net_fake import NM, PSK, SECRET    # noqa: E402
import net_samples as S    # noqa: E402

N = [0, 0]


def eq(got, want, what):
    N[0] += 1
    if got != want:
        N[1] += 1
        print("FAIL %s: got %r, want %r" % (what, got, want))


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
AP = {"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor"}
eq(V(dict(AP, channel=50))[1], NC.CHANNEL_ERR, "50 is not a 5 GHz channel")
eq(V(dict(AP, channel=36, force="yes"))[1], "force: true or false", "force")
eq(V(dict(AP, channel=36, band="bg"))[1], NC.CHANNEL_ERR, "channel 36 is not on 2.4 GHz")
eq(V(dict(AP, channel=6, band="a"))[1], NC.CHANNEL_ERR, "channel 6 is not on 5 GHz")
eq(V(dict(AP, channel=6, band="x"))[1], "band: bg (2.4 GHz) or a (5 GHz)", "band")
eq(NC.validate(dict(AP, channel=100, band="a", force=True), F)["force"], True, "100, a radar channel: accepted here, forced or refused in commands")
eq(V(dict(AP, channel=165, band="a", width="40"))[1], "channel width: channel 165 is 20 MHz wide only", "165 alone")
eq(V(dict(AP, channel=48, band="a", width="80"))[1], "channel width: 48 is the upper channel of its pair, the access point would be 20 MHz wide: with 40 or 80 MHz choose channel 44", "48 in 80 MHz: refused, 44 named")
eq(V(dict(AP, channel=161, band="a", width="40"))[1][-11:], "channel 157", "161 in 40 MHz: 157 named")
eq([NC.validate(dict(AP, channel=c, band="a", width=w), F)["channel"] for c, w in ((48, "20"), (48, "auto"), (44, "80"), (36, "40"))], [48, 48, 44, 36], "48 in 20 MHz and the lower channels pass")
eq(NC.UPPER5, tuple(c for c in NC.AP5 if c != 165 and NC.AP5.index(c) % 2 == 1), "the upper channels: one in two of the list")
eq(NC.validate(dict(AP, channel=157), F)["band"], "a", "157 is on 5 GHz")
eq(V(dict(AP, band="a"))[1], "band: given with the channel (0: auto)", "a band without a channel")
eq(V(dict(AP, width="80")), None, "80 MHz with the channel kept: the band of the profile decides (commands)")
eq(V(dict(AP, width="160"))[1], "channel width: auto, 20 or 40 MHz, and 80 MHz on 5 GHz", "width")
eq(V(dict(AP, channel=6, band="bg", width="80"))[1], "channel width: auto, 20 or 40 MHz, and 80 MHz on 5 GHz", "no 80 MHz on 2.4 GHz")
eq(V(dict(AP, channel=0, band="a", width="80"))[1], "channel width: choose a channel to choose its width", "a width needs a channel")
c5 = NC.validate(dict(AP, channel=36, band="a", width="80"), F)
eq((c5["band"], c5["channel"], c5["width"]), ("a", 36, "80"), "5 GHz, channel 36, 80 MHz")
eq(NC.validate(dict(AP, channel=44), F)["band"], "a", "the band not said is that of the channel")
eq((NC.validate(dict(AP, channel=0), F)["band"], NC.validate(dict(AP), F)["band"]), (None, None), "auto or nothing said: the band is not chosen here")
eq(NC.describe(c5), "wlp88s0f0 access point “meteor” on 5 GHz", "the change in words")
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
nm.ck.clear()   # NetworkManager rolled back, at its time (seen a little before ours)
eq(NC.pending_view(nm, 3118), None, "seen as over before the deadline")
eq(NC.STATE["last"]["outcome"], "undone by NetworkManager: not confirmed in time", "the outcome told")
eq(err(NC.confirm, rn=nm, now=3119), (409, "no change waits for its confirmation (the last one: undone by NetworkManager: not confirmed in time)"), "too late to keep it")
# a checkpoint gone well before its time (NetworkManager restarted, somebody else rolled it back): never "not confirmed in time"
NC.apply({"iface": "enp87s0", "role": "server", "address": "10.45.0.1/24"}, rn=nm, rescue=None, now=3200)
nm.ck.clear()
eq((NC.pending_view(nm, 3230), NC.STATE["last"]["outcome"]), (None, "its checkpoint ended before its time: undone, unless NetworkManager restarted (the change is then in place)"),
   "a profile changed in place: cannot be told, said so")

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
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor", "channel": 0, "width": "auto"}, rn=nm, rescue=None, now=6100)
m = nm.ran("modify")[-1]
eq((m[m.index("802-11-wireless.channel") + 1], m[m.index("802-11-wireless.channel-width") + 1]), ("", "auto"), "channel chosen by NetworkManager")
NC.undo(rn=nm, now=6101)
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor"}, rn=nm, rescue=None, now=6150)
m = nm.ran("modify")[-1]
eq([k for k in m if k in ("802-11-wireless.channel", "802-11-wireless.band", "802-11-wireless.channel-width")], [], "channel and width not said: those of the profile are kept (a 5 GHz channel set by hand)")
NC.undo(rn=nm, now=6101)

# ---- a profile that is not active is cloned: a rollback cannot restore it, a kept change replaces it ----
reset()
nm = NM(active={"wlp88s0f0": "meteorlink-wifi-Obs", "enp86s0": "netplan-enp86s0"})
nm.conns["meteorlink-wifi-Obs"] = "802-11-wireless"; nm.settings["meteorlink-wifi-Obs"] = {"802-11-wireless.ssid": "Obs"}
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor2", "psk": "n3w passphrase"}, rn=nm, rescue=None, now=7000)
eq((nm.ran("clone")[0][3:], nm.ran("modify")[0][3], nm.ran("up")[0][3]), (["ap-ssh", "ap-ssh~new"], "ap-ssh~new", "ap-ssh~new"), "the inactive access point cloned, the clone changed and started")
NC.undo(rn=nm, now=7010)
eq((nm.settings["ap-ssh"]["802-11-wireless.ssid"], "ap-ssh~new" in nm.conns, nm.active["wlp88s0f0"]), ("meteor", False, "meteorlink-wifi-Obs"), "undone: the access point as it was, the clone gone")
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor2", "psk": "n3w passphrase"}, rn=nm, rescue=None, now=7100)
eq(NC.confirm(rn=nm, now=7110)["kept"], "wlp88s0f0 access point “meteor2”", "kept")
eq((nm.settings.get("ap-ssh", {}).get("802-11-wireless.ssid"), "ap-ssh~new" in nm.conns), ("meteor2", False), "kept: the clone took the name of the old profile")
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
eq(V({"iface": "enp87s0", "role": "server", "address": "127.0.0.2/24"})[1][:40], "address of the machine: 127.0.0.2 is not", "loopback refused")
eq(V({"iface": 5, "role": "server"}), (400, "iface: a text"), "a number for the interface")
eq(V({"iface": "wlp88s0f0", "role": "ap", "ssid": "m", "channel": "x"})[0], 400, "channel not a number")
eq(V({"iface": "wlp88s0f0", "role": "ap", "ssid": "m", "channel": 5.9})[0], 400, "channel not whole")
eq(V("not a dict")[1], "no network interface ''", "not an object")
reset()
nm = NM()
eq(err(NC.apply, {"iface": "wlp88s0f0", "role": "client", "ssid": "Nowhere", "known": True}, rn=nm, rescue=None, now=9000)[1], "Nowhere is not a known network: give its passphrase", "known claimed, not known")
eq(err(NC.apply, {"iface": "wlp88s0f0", "role": "ap", "ssid": "x"}, rn=NM(), rescue=None, now=9001) is None, True, "the existing access point keeps its passphrase")
reset()

# ---- the Wi-Fi as client: open, WPA3, hidden; the profile of a network reused; two names never share one ----
reset()
nm = NM()
nm.conns["netplan-wlp88s0f0-Lab"] = "802-11-wireless"
nm.settings["netplan-wlp88s0f0-Lab"] = {"802-11-wireless.ssid": "Lab", "802-11-wireless.mode": "infrastructure", "connection.autoconnect-priority": "0",
                                        "802-11-wireless-security.key-mgmt": "wpa-psk", SECRET: "lab passphrase"}
eq([(k["connection"], k["ssid"]) for k in NC.known(nm)], [("netplan-wlp88s0f0-Lab", "Lab")], "a client profile made elsewhere is known; the access point is not")
eq(NC.ap_settings(nm), {"connection": "ap-ssh", "iface": "wlp88s0f0", "ssid": "meteor", "channel": 13, "width": "20", "band": "bg", "address": "10.42.0.1/24"}, "the access point as it is set")
NC.apply({"iface": "wlp88s0f0", "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=None, now=10000)
eq((nm.ran("add"), nm.ran("clone")[0][3:]), ([], ["netplan-wlp88s0f0-Lab", "netplan-wlp88s0f0-Lab~new"]), "the existing profile of that network is used, not a second one")
eq("wifi-sec.psk" in nm.ran("modify")[0], False, "known: its passphrase kept")
NC.undo(rn=nm, now=10010)
NC.apply({"iface": "wlp88s0f0", "role": "client", "ssid": "Gare", "security": "open"}, rn=nm, rescue=None, now=10100)
a = nm.ran("add")[-1]
eq(("wifi-sec.key-mgmt" in a, a[a.index("802-11-wireless.hidden") + 1], a[a.index("connection.autoconnect-priority") + 1]), (False, "no", "100"), "an open network asked for: no security, priority 100")
NC.undo(rn=nm, now=10110)
NC.apply({"iface": "wlp88s0f0", "role": "client", "ssid": " Obs 3 ", "psk": "wpa3 passphrase", "security": "sae", "hidden": True}, rn=nm, rescue=None, now=10200)
a = nm.ran("add")[-1]
eq((a[a.index("con-name") + 1], a[a.index("802-11-wireless.ssid") + 1], a[a.index("wifi-sec.key-mgmt") + 1], a[a.index("802-11-wireless.hidden") + 1]),
   ("meteorlink-wifi-_Obs_3_", " Obs 3 ", "sae", "yes"), "WPA3 only, hidden, the name with its spaces")
NC.confirm(rn=nm, now=10210)
NC.apply({"iface": "wlp88s0f0", "role": "client", "ssid": "_Obs_3_", "psk": "other passphrase"}, rn=nm, rescue=None, now=10300)
eq(nm.ran("add")[-1][nm.ran("add")[-1].index("con-name") + 1], "meteorlink-wifi-_Obs_3_-" + __import__("hashlib").sha1(b"_Obs_3_").hexdigest()[:6], "a network whose safe name is taken: its own profile")
NC.undo(rn=nm, now=10310)
eq(V({"iface": "wlp88s0f0", "role": "client", "ssid": "x", "security": "open", "psk": "12345678"})[1], "passphrase: none for an open network", "open with a passphrase")
eq(V({"iface": "wlp88s0f0", "role": "client", "ssid": "x", "security": "wep", "psk": "12345678"})[0], 400, "WEP refused")
eq(V({"iface": "wlp88s0f0", "role": "client", "ssid": "x", "psk": "12345678", "hidden": "yes"})[0], 400, "hidden: a boolean")
eq(V({"iface": "wlp88s0f0", "role": "client", "ssid": "   ", "psk": "12345678"})[0], 400, "a name of spaces only")
# the access point: a new one comes after the known networks; the band is kept with the channel on auto
reset()
nm = NM(active={"wlp88s0f0": "meteorlink-wifi-Obs", "enp86s0": "netplan-enp86s0"})
del nm.conns["ap-ssh"]
nm.conns["meteorlink-wifi-Obs"] = "802-11-wireless"; nm.settings["meteorlink-wifi-Obs"] = {"802-11-wireless.ssid": "Obs"}
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor", "psk": "new ap passphrase"}, rn=nm, rescue=None, now=11000)
a = nm.ran("add")[-1]
eq(a[a.index("connection.autoconnect-priority") + 1], "0", "a new access point: priority 0, a known network wins")
reset()
nm = NM(active={"wlp88s0f0": "meteorlink-wifi-Obs", "enp86s0": "netplan-enp86s0"})
nm.settings["ap-ssh"]["802-11-wireless.band"] = "a"
NC.apply({"iface": "wlp88s0f0", "role": "ap", "ssid": "meteor", "channel": 0}, rn=nm, rescue=None, now=11100)
m = nm.ran("modify")[0]
eq(m[m.index("802-11-wireless.band") + 1], "a", "channel auto: the band set is kept")
reset()

# ---- 5 GHz: what the radio allows (iw phy channels, iw reg get), the commands, a card that forbids it ----
nm = NM()
eq(NC.radio(nm, "wlp88s0f0"), {"ap5": [36, 40, 44, 48, 153], "w80": True, "country": "FR"},
   "the radio: 36 to 48 and 153; not 52 (radar), 149 (disabled), nor 100 (a radar channel, whatever the card says)")
NC.apply(dict(AP, channel=44, band="a", width="80"), rn=nm, rescue=None, now=12000)
m = nm.ran("modify")[0]
eq([m[m.index("802-11-wireless." + k) + 1] for k in ("band", "channel", "channel-width")], ["a", "44", "80mhz"], "5 GHz access point: band, channel, width")
reset()
nm = NM()
NC.apply(dict(AP, channel=0, band="a"), rn=nm, rescue=None, now=12100)
m = nm.ran("modify")[0]
eq([m[m.index("802-11-wireless." + k) + 1] for k in ("band", "channel")], ["a", ""], "5 GHz, channel chosen by NetworkManager")
reset()
NOIR = S.IW_CHANNELS.replace("Channel widths: 20MHz HT40- HT40+ VHT80", "No IR\n\t  Channel widths: 20MHz HT40- HT40+ VHT80")
nm = NM(iw_channels=NOIR, iw_reg="global\ncountry 00: DFS-UNSET\n\t(2402 - 2472 @ 40), (6, 20), (N/A)\n")
eq(NC.radio(nm, "wlp88s0f0"), {"ap5": [], "w80": False, "country": None}, "a radio without a country: no 5 GHz access point")
e = err(NC.apply, dict(AP, channel=36, band="a"), rn=nm, rescue=None, now=12200)
eq((e[0], e[1][:59], nm.ran("modify"), NC.STATE["pending"]), (409, "wlp88s0f0 may not start an access point on the 5 GHz channe", [], None), "refused before anything is changed")
NC.apply(dict(AP, channel=36, band="a", force=True), rn=nm, rescue=None, now=12250)
m = nm.ran("modify")[0]
eq([m[m.index("802-11-wireless." + k) + 1] for k in ("band", "channel")], ["a", "36"], "forced: tried all the same")
reset()
nm = NM()
eq(err(NC.apply, dict(AP, channel=100, band="a"), rn=nm, rescue=None, now=12260)[1][:94], "wlp88s0f0 may not start an access point on the 5 GHz channel 100: a channel shared with the ra", "a radar channel: refused unless forced")
NC.apply(dict(AP, channel=100, band="a", force=True), rn=nm, rescue=None, now=12270)
eq(nm.ran("modify")[0][nm.ran("modify")[0].index("802-11-wireless.channel") + 1], "100", "a radar channel, forced")
reset()
reset()
nm = NM(iw_channels=S.IW_CHANNELS.replace("\t* 5240 MHz [48] \n", "\t* 5240 MHz [48] (disabled)\n").replace("VHT80", ""))
eq(err(NC.apply, dict(AP, channel=48, band="a"), rn=nm, rescue=None, now=12300)[1][:66], "wlp88s0f0 may not start an access point on the 5 GHz channel 48: t", "a channel the radio forbids")
eq(err(NC.apply, dict(AP, channel=36, band="a", width="80"), rn=nm, rescue=None, now=12400)[1], "wlp88s0f0 has no 80 MHz channel on 5 GHz. Forced, the change is tried all the same", "no 80 MHz on this card")
eq(NC.radio(NM(iw_reg="global\ncountry 00: DFS-UNSET\n\nphy#0 (self-managed)\ncountry DE: DFS-ETSI\n"), "wlp88s0f0")["country"], "DE", "a card with its own rules: its country")
eq(NC.radio(NM(iw_reg="global\ncountry FR: DFS-ETSI\n\nphy#0 (self-managed)\ncountry 00: DFS-UNSET\n"), "wlp88s0f0")["country"], None, "... which ignores the country of the machine")
# a profile set by hand on a channel that is not offered (149, 80 MHz): its name changes, the rest is kept; back to 2.4 GHz, no 80 MHz left
nm = NM(iw_channels=NOIR)
nm.settings["ap-ssh"].update({"802-11-wireless.band": "a", "802-11-wireless.channel": "149", "802-11-wireless.channel-width": "80mhz"})
NC.apply(dict(AP, ssid="field", width="80"), rn=nm, rescue=None, now=12500)
m = nm.ran("modify")[0]
eq(("802-11-wireless.channel" in m, m[m.index("802-11-wireless.channel-width") + 1], m[m.index("802-11-wireless.ssid") + 1]), (False, "80mhz", "field"), "channel kept, 80 MHz as it was: accepted, the radio is not asked")
reset()
nm = NM()
nm.settings["ap-ssh"].update({"802-11-wireless.band": "a", "802-11-wireless.channel": "36", "802-11-wireless.channel-width": "80mhz"})
NC.apply(dict(AP, channel=6), rn=nm, rescue=None, now=12600)
m = nm.ran("modify")[0]
eq([m[m.index("802-11-wireless." + k) + 1] for k in ("band", "channel", "channel-width")], ["bg", "6", "auto"], "back to 2.4 GHz: the 80 MHz of the profile goes")
reset()
eq(err(NC.apply, dict(AP, width="80"), rn=NM(), rescue=None, now=12700)[1], "channel width: 80 MHz on 5 GHz only", "80 MHz on a 2.4 GHz profile whose channel is kept")
nm = NM(iw_channels=NOIR)
nm.settings["ap-ssh"].update({"802-11-wireless.band": "a", "802-11-wireless.channel": "0"})
eq(err(NC.apply, dict(AP, ssid="field", channel=0, band="a"), rn=nm, rescue=None, now=12800), None, "a 5 GHz profile on a radio that forbids it now: its name can still be changed")
reset()
eq(NC.radio(NM(iw=S.MISSING), "wlp88s0f0"), {"ap5": [], "w80": False, "country": None}, "without iw: nothing is offered")
reset()

# ---- the networks around: names as they are, the kind of security, a rescan at most every 30 s ----
out = "meteor:100:WPA2:13:*\n Obs 3 :71:WPA3:1: \nLab\\:2:60:WPA2 WPA3:6: \nGare:40::11: \n:30:WPA2:1: \nLab\\:2:20:WPA2:6: \n"
sc = []
rn = lambda cmd, timeout=4: (sc.append(cmd), (0, out))[1]
NC.SCAN_T["t"] = 0
res = NC.scan("wlp88s0f0", rn, rescan=True)
eq([(n["ssid"], n["kind"], n["in_use"]) for n in res], [("meteor", "psk", True), (" Obs 3 ", "sae", False), ("Lab:2", "psk", False), ("Gare", "open", False)],
   "names kept, ':' unescaped, the strongest of a name, hidden left out, the kind of security")
NC.scan("wlp88s0f0", rn, rescan=True)
eq([c[-1] for c in sc], ["yes", "auto"], "a second rescan within 30 s: not done")

# ---- the state the page reads while a change is being made, and the cache of the lists ----
NC.STATE["applying"] = 1
eq(NC.status()["pending"]["busy"], True, "a change being made: busy, the page does not wait")
NC.STATE["applying"] = 0

# ---- the order of the Internet sources ----
with tempfile.TemporaryDirectory() as d:
    f = os.path.join(d, "meteorlink", "internet.json")
    eq(NC.order_load(f), [], "no order yet")
    for bad in ({"order": "enp86s0"}, {"order": ["enp86s0", "enp86s0"]}, {"order": ["a b"]}, {"order": [1]}, {}):
        eq(err(NC.order_save, bad, f)[0], 400, "order refused: %r" % (bad,))
    eq(NC.order_save({"order": ["usb", "enp86s0", "wlp88s0f0"]}, f), {"order": ["usb", "enp86s0", "wlp88s0f0"]}, "order saved")
    eq(NC.order_load(f), ["usb", "enp86s0", "wlp88s0f0"], "order read")
eq((NC.wanted_metric("enp86s0", ["usb", "enp86s0"]), NC.wanted_metric("usb", ["usb"]), NC.wanted_metric("enp87s0", ["usb"])),
   (25, 20, None), "metric of a rank, under every default of NetworkManager; out of the order: left to NetworkManager")


class Routes:
    """ip route as the kernel has it, and nmcli device modify that changes it (runtime only)."""
    def __init__(self, routes, fail=None, penalty=(), fixed=None):
        self.r, self.calls, self.fail, self.pen, self.fixed = dict(routes), [], fail, set(penalty), fixed or {}

    def __call__(self, cmd, timeout=4):
        self.calls.append(list(cmd))
        if cmd[:2] == ["ip", "-4"]:
            return 0, "".join("default via 10.0.0.1 dev %s proto dhcp metric %d\n" % (d, m + (NC.PENALTY if d in self.pen else 0)) for d, m in self.r.items()) + \
                "".join("default via 10.0.0.1 dev %s proto static metric %d\n" % kv for kv in self.fixed.items())
        if cmd[:3] == ["nmcli", "device", "modify"]:
            if self.fail and cmd[3] in self.fail:
                return 1, "Error: Reapplying connection to device '%s' failed: Can't reapply changes\n" % cmd[3]
            m = int(cmd[5])
            self.r[cmd[3]] = {"enp86s0": 100, "wlp88s0f0": 600}.get(cmd[3], 100) if m == -1 else m
            return 0, "Connection successfully reapplied to device '%s'.\n" % cmd[3]
        return 1, "unexpected"


KEY = lambda d: "usb" if d.startswith("enx") else d
NC.ENFORCED.clear(); NC.FAILED.clear(); EVENTS.clear()
r = Routes({"enp86s0": 100, "wlp88s0f0": 600})
eq(NC.enforce_order(r, ["wlp88s0f0"], 1000, KEY), ["wlp88s0f0 metric 20"], "a listed source goes under an unlisted one")
eq([c for c in r.calls if c[1] == "device"], [["nmcli", "device", "modify", "wlp88s0f0", "ipv4.route-metric", "20", "ipv6.route-metric", "20"]], "on the device only: the profile untouched")
eq(NC.enforce_order(r, ["wlp88s0f0"], 1015, KEY), [], "the route has it: nothing done")
eq(NC.enforce_order(r, [], 1030, KEY), ["wlp88s0f0 metric of NetworkManager"], "out of the order: its own metric back")
eq((r.r["wlp88s0f0"], NC.ENFORCED), (600, {}), "as before")
r = Routes({"enp86s0": 100, "enx0a1b": 100}, fail={"enp86s0"})
eq(sorted(NC.enforce_order(r, ["usb", "enp86s0"], 2000, KEY)), ["enp86s0 metric 25 failed: Error: Reapplying connection to device 'enp86s0' failed: Can't reapply changes", "enx0a1b metric 20"], "the phone first; a failure said")

n = len(r.calls)
eq((NC.enforce_order(r, ["usb", "enp86s0"], 2015, KEY), len(r.calls) - n), ([], 1), "a failure is not tried again at once, nor said again")
eq(NC.enforce_order(r, ["usb", "enp86s0"], 2000 + NC.RETRY_S + 1, KEY), [], "tried again after 5 minutes, the same failure not said again")
del r.r["enx0a1b"]
NC.enforce_order(r, ["usb", "enp86s0"], 2400, KEY, exists=lambda d: True)
eq("enx0a1b" in NC.ENFORCED, True, "a route missing for one look: still ours")
NC.enforce_order(r, ["usb", "enp86s0"], 2415, KEY, exists=lambda d: False)
eq("enx0a1b" in NC.ENFORCED, False, "a phone unplugged is forgotten")
# the penalty of NetworkManager on a source without Internet: not a mismatch
NC.ENFORCED.clear(); NC.FAILED.clear(); NC.TRIED.clear()
r = Routes({"enp86s0": 100}, penalty={"enp86s0"})
NC.enforce_order(r, ["enp86s0"], 3000, KEY)
eq((NC.enforce_order(r, ["enp86s0"], 3015, KEY), len([c for c in r.calls if c[1] == "device"])), ([], 1), "metric 20 + 20000: set, not set again every look")
eq(NC.enforce_order(r, [], 3030, KEY), ["enp86s0 metric of NetworkManager"], "penalised and out of the order: given back")
# a default route of its own that the metric does not move: one try, then a failure said once
NC.ENFORCED.clear(); NC.FAILED.clear(); NC.TRIED.clear()
r = Routes({}, fixed={"enp86s0": 5})
NC.enforce_order(r, ["wlp88s0f0", "enp86s0"], 4000, KEY)
eq(NC.enforce_order(r, ["wlp88s0f0", "enp86s0"], 4015, KEY), ["enp86s0 metric 25 failed: the route keeps the metric 5"], "a route that does not move")
eq((NC.enforce_order(r, ["wlp88s0f0", "enp86s0"], 4030, KEY), len([c for c in r.calls if c[1] == "device"])), ([], 1), "not tried every look")
eq((NC.enforce_order(r, ["wlp88s0f0", "enp86s0"], 4400, KEY), len([c for c in r.calls if c[1] == "device"])), ([], 2), "tried again after RETRY_S: one command, no new event")
# a route that went back to its own metric right after it was set (the link dropped, a phone plugged again)
NC.ENFORCED.clear(); NC.FAILED.clear(); NC.TRIED.clear()
r = Routes({"enp86s0": 100})
NC.enforce_order(r, ["enp86s0"], 5000, KEY)
r.r["enp86s0"] = 100   # reconnected: NetworkManager gave its own again
NC.enforce_order(r, ["enp86s0"], 5015, KEY)
eq((NC.enforce_order(r, ["enp86s0"], 5320, KEY), r.r["enp86s0"]), ([], 20), "set again after RETRY_S, not given up for ever")
eq((NC.enforce_order(r, ["enp86s0"], 5335, KEY), NC.FAILED), (["enp86s0 metric 20"], {}), "and said once it holds")
NC.ENFORCED.clear(); NC.FAILED.clear(); NC.TRIED.clear()
r = Routes({"enp86s0": 100})
NC.enforce_order(r, ["enp86s0"], 5000, KEY); r.r["enp86s0"] = 100; NC.enforce_order(r, ["enp86s0"], 5015, KEY)
import tempfile as _tf
NC.order_save({"order": ["enp86s0"]}, path=os.path.join(_tf.mkdtemp(), "internet.json"))
eq(NC.enforce_order(r, ["enp86s0"], 5030, KEY), ["enp86s0 metric 20"], "an order saved again is tried at once")
# set before a restart of Campaign: still given back when it leaves the order
NC.ENFORCED.clear(); NC.FAILED.clear(); NC.TRIED.clear()
r = Routes({"enp86s0": 20})
eq(NC.enforce_order(r, ["enp86s0"], 5000, KEY), [], "already at its rank")
eq(NC.enforce_order(r, [], 5015, KEY), ["enp86s0 metric of NetworkManager"], "owned, so given back")

# ---- the watch on the source of Internet ----
NC.INET.update(iface=None, ok=None, since=None, lost_since=None, was=None, ever=False, fallback_since=None, prefer=None, prefer_key=None, cand=None, seen=0)
EVENTS.clear()
R = lambda routes, conn="full": (lambda cmd, timeout=4: (0, routes) if cmd[:2] == ["ip", "-4"] else (0, conn + "\n"))
order = ["usb", "enp86s0", "wlp88s0f0"]
tick = lambda routes, t0, conn="full", n=NC.SETTLE_TICKS: [NC.inet_tick(R(routes, conn), t0 + 15 * i, order, KEY) for i in range(n)][-1]
PH, BOX = "default via 192.168.42.129 dev enx0a1b metric 20\n", "default via 192.168.12.1 dev enp86s0 metric 25\n"
tick(PH, 1000, n=1)
eq((NC.INET["iface"], NC.INET["ok"], NC.INET["prefer_key"], EVENTS), ("enx0a1b", True, "usb", []), "first look: no event")
NC.inet_tick(R(BOX), 1015, order, KEY)
eq((NC.INET["iface"], EVENTS), ("enx0a1b", []), "one look is not believed")
NC.inet_tick(R(PH, "unknown"), 1030, order, KEY)
eq((NC.INET["ok"], EVENTS), (True, []), "'unknown' (NetworkManager checking again): still Internet")
tick(BOX, 1045)
eq((NC.INET["iface"], NC.INET["fallback_since"], EVENTS[-1]), ("enp86s0", 1045, "network: Internet through enp86s0"), "the phone unplugged: the box takes over, seen as a fallback")
eq([a[2] for a in NC.inet_alerts(1100)], ["inet-fallback"], "told")
eq("usb" in NC.inet_alerts(1100)[0][1], True, "named as the phone")
eq(NC.inet_alerts(1045 + NC.FALLBACK_ALERT_S + 1), [], "for 10 minutes, from when it was first seen")
NC.inet_tick(R(BOX, "limited"), 1200, order, KEY); NC.inet_tick(R(BOX), 1215, order, KEY)
eq((NC.INET["ok"], len(EVENTS)), (True, 1), "a flap of the connectivity: nothing")
tick("", 1300)
eq((NC.INET["ok"], NC.INET["was"], [a[2] for a in NC.inet_alerts(1400)], EVENTS[-1]), (False, "enp86s0", ["inet-lost"], "network: Internet lost (it came through enp86s0)"), "Internet lost")
tick(PH, 1400)
eq((NC.INET["ok"], NC.inet_alerts(1500), NC.INET["fallback_since"]), (True, [], None), "back through the phone: no alert")
tick(BOX, 1500, "limited")
eq((NC.INET["ok"], EVENTS[-1]), (False, "network: Internet not answering (route through enp86s0)"), "a route but no Internet")
NC.INET.update(iface=None, ok=None, since=None, lost_since=None, was=None, ever=False, fallback_since=None, prefer=None, prefer_key=None, cand=None, seen=0)
tick("", 2000)
eq(NC.inet_alerts(2100), [], "never had Internet (the field): no alert")

# ---- an open network joined with a known profile that is not active: the clone loses its passphrase ----
reset()
nm = NM()
nm.conns["meteorlink-wifi-Cafe"] = "802-11-wireless"
nm.settings["meteorlink-wifi-Cafe"] = {"802-11-wireless.ssid": "Cafe", "802-11-wireless.mode": "infrastructure", "802-11-wireless-security.key-mgmt": "wpa-psk"}
NC.apply({"iface": "wlp88s0f0", "role": "client", "ssid": "Cafe", "security": "open"}, rn=nm, rescue=None, now=12000)
eq(nm.ran("modify")[-1][3:], ["meteorlink-wifi-Cafe~new", "remove", "802-11-wireless-security"], "the security setting removed from the clone")
NC.undo(rn=nm, now=12010)
# two access point profiles: the one bound to this interface
nm.conns["Hotspot"] = "802-11-wireless"
nm.settings["Hotspot"] = {"802-11-wireless.mode": "ap"}
eq(NC.ap_connection(nm, "wlp88s0f0", dict(sorted(nm.conns.items()))), "ap-ssh", "bound to this interface, before one bound to none")
reset()

# ---- a known network: the security of its profile, kept when none is said; the known list closed while a change waits ----
reset()
nm = NM()
nm.profile("Gare", "802-11-wireless", **{"802-11-wireless.ssid": "Gare", "802-11-wireless.mode": "infrastructure"})
nm.profile("Obs3", "802-11-wireless", **{"802-11-wireless.ssid": "Obs3", "802-11-wireless.mode": "infrastructure", "802-11-wireless-security.key-mgmt": "sae", SECRET: "wpa3 passphrase"})
nm.profile("Univ", "802-11-wireless", **{"802-11-wireless.ssid": "Univ", "802-11-wireless.mode": "infrastructure", "802-11-wireless-security.key-mgmt": "wpa-eap", SECRET: "(its own secrets)"})
eq({k["ssid"]: k["kind"] for k in NC.known(nm)}, {"Gare": "open", "Obs3": "sae", "Univ": "other"}, "the kind of security of the known networks")
eq(err(NC.apply, {"iface": "wlp88s0f0", "role": "client", "ssid": "Gare", "known": True, "security": "psk"}, rn=nm, rescue=None, now=13000),
   (400, "Gare is known as an open network: give its passphrase, or choose open"), "never a profile that asks for a passphrase it does not have")
eq(nm.ran("clone"), [], "refused before anything is changed")
NC.apply({"iface": "wlp88s0f0", "role": "client", "ssid": "Gare", "known": True, "security": "open"}, rn=nm, rescue=None, now=13100)
eq([m for m in nm.ran("modify") if "remove" in m], [], "an open profile joined as open: no security setting to remove")
NC.undo(rn=nm, now=13101)
NC.apply({"iface": "wlp88s0f0", "role": "client", "ssid": "Univ", "known": True}, rn=nm, rescue=None, now=13200)
eq(any("wifi-sec.key-mgmt" in m for m in nm.ran("modify")), False, "security not said: the profile keeps its own (WPA-Enterprise made by hand)")
eq(err(NC.set_known, {"connection": "Gare", "priority": 5}, rn=nm)[0], 409, "the known networks are not changed while a change waits")
NC.undo(rn=nm, now=13201)
NC.apply({"iface": "wlp88s0f0", "role": "client", "ssid": "Obs3", "known": True, "security": "psk", "psk": "new passphrase"}, rn=nm, rescue=None, now=13300)
m = nm.ran("modify")[-1]
eq((m[m.index("wifi-sec.key-mgmt") + 1], m[m.index("wifi-sec.psk") + 1]), ("wpa-psk", "new passphrase"), "a new passphrase: the security asked")
NC.undo(rn=nm, now=13301)
reset()

# ---- the order saved while a change waits: applied later by the watcher ----
reset()
nm = NM()
NC.apply({"iface": "enp87s0", "role": "server"}, rn=nm, rescue=None, now=time.time())
eq(NC.enforce_now(nm, ["enp86s0"]), None, "not while a change waits")
NC.undo(rn=nm)
nm.ck = {"/org/freedesktop/NetworkManager/Checkpoint/9"}
eq(NC.enforce_now(nm, ["enp86s0"]), None, "not while NetworkManager holds a checkpoint")
reset()

# ---- what nmcli never gets, whatever the request ----
eq(any("--show-secrets" in c or "sudo" in c for c in nm.calls), False, "no secret asked, no sudo")

# ---- the routes ----
reset()
code, obj = NC.api(lambda p, client: NC.apply(p, client, rn=NM(), rescue="enp87s0"))({"iface": "enp87s0", "role": "client"})
eq((code, obj["error"][:43]), (403, "enp87s0 is the way back in chosen at the in"), "route: the way back in refused")

print("%d checks, %d failed" % (N[0], N[1]))
sys.exit(1 if N[1] else 0)
