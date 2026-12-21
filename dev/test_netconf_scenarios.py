#!/usr/bin/env python3
"""Changes of the network played from end to end on the NetworkManager of the tests (net_fake.py): whole role changes
as an operator makes them, then thousands of random sequences (a change, then kept, undone, left to its deadline, or
Campaign restarted in the middle) on several machines, with what must hold after each step:

- a change undone, refused, failed or left to its deadline leaves NetworkManager exactly as it was: the same profiles,
  the same settings, the same passphrases, the same connection active;
- a change kept leaves the interface in the role asked, and no profile "-new";
- the way back in is never named by a command that changes something;
- an access point is never left without a passphrase, a passphrase never reaches the state, the events or an error.
Plain python3, no dependency:   python3 dev/test_netconf_scenarios.py [seed]"""
import copy
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.machine import machine as M        # noqa: E402
from meteorlink.machine import netconf as NC       # noqa: E402
from net_fake import NM, SECRET                    # noqa: E402

N = [0, 0]
EVENTS = []
M.event = lambda msg: EVENTS.append(msg)
WIFI, BOX, SPARE = "wlp88s0f0", "enp86s0", "enp87s0"
SECRETS = ["the passphrase of meteor", "lab passphrase 1", "a new passphrase", "another passphrase!"]


def eq(got, want, what):
    N[0] += 1
    if got != want:
        N[1] += 1
        print("FAIL %s: got %r, want %r" % (what, got, want))


def ok(cond, what):
    eq(bool(cond), True, what)


def reset():
    NC.STATE.update(pending=None, last=None, applying=0)
    NC.KNOWN_CACHE.update(t=0, known=None, ap=None)
    del EVENTS[:]


def tried(fn, *a, **k):
    try:
        return fn(*a, **k), None
    except NC.NetError as e:
        return None, e


# ---- the machines the scenarios start from ----
def meteor():
    """meteor as it is: the Wi-Fi is the access point, enp86s0 a client of the box, enp87s0 serves, without a cable."""
    return NM(carrier=False).profile("meteorlink-enp87s0", "802-3-ethernet", connection__interface_name=SPARE,
                                     ipv4__method="shared", ipv4__addresses="10.44.0.1/24")


def with_known(nm):
    nm.profile("meteorlink-wifi-Lab", "802-11-wireless", **{"802-11-wireless.ssid": "Lab", "802-11-wireless.mode": "infrastructure",
               "connection.interface-name": WIFI, "connection.autoconnect-priority": "100",
               "802-11-wireless-security.key-mgmt": "wpa-psk", SECRET: "lab passphrase 1"})
    nm.profile("Gare", "802-11-wireless", **{"802-11-wireless.ssid": "Gare", "802-11-wireless.mode": "infrastructure"})   # open, made by hand
    return nm


def wifi_client():
    """The Wi-Fi a client of the lab, its access point profile kept; a cable on both ports."""
    nm = with_known(NM())
    nm.active[WIFI] = "meteorlink-wifi-Lab"
    nm.profile("meteorlink-enp87s0", "802-3-ethernet", connection__interface_name=SPARE, ipv4__method="shared", ipv4__addresses="10.44.0.1/24")
    nm.active[SPARE] = "meteorlink-enp87s0"
    return nm


def bare():
    """A machine just installed: no access point profile, nothing of ours."""
    nm = NM()
    del nm.conns["ap-ssh"], nm.settings["ap-ssh"]
    nm.active.pop(WIFI)
    return nm


# ================= whole changes, as an operator makes them =================

# ---- 1. enp86s0, client of the box, made to serve a network; undone; made again and kept; changed again ----
reset()
nm = meteor()
before = nm.state()
pv = NC.apply({"iface": BOX, "role": "server", "address": "10.43.0.1/24"}, client="192.168.12.11", rn=nm, rescue=SPARE, now=1000)
eq((pv["iface"], pv["through_you"], nm.active[BOX]), (BOX, True, "meteorlink-enp86s0"), "1 the port serves; the browser came through it")
eq(nm.settings["meteorlink-enp86s0"]["ipv4.method"], "shared", "1 its own profile, shared")
eq(nm.settings["netplan-enp86s0"], before["settings"]["netplan-enp86s0"], "1 the profile of the system untouched")
NC.undo(rn=nm, now=1010)
eq(nm.state(), before, "1 undone: NetworkManager exactly as it was")
NC.apply({"iface": BOX, "role": "server", "address": "10.43.0.1/24"}, rn=nm, rescue=SPARE, now=1100)
NC.confirm(rn=nm, now=1150)
eq((nm.active[BOX], "netplan-enp86s0" in nm.conns, nm.settings["meteorlink-enp86s0"]["connection.autoconnect-priority"]),
   ("meteorlink-enp86s0", True, "100"), "1 kept: ours starts first at boot, the one of the system is left")
kept = nm.state()
pv = NC.apply({"iface": BOX, "role": "client", "method": "manual", "address": "192.168.12.50/24", "gateway": "192.168.12.1", "dns": "192.168.12.1"},
              rn=nm, rescue=SPARE, now=1200)
eq((len(nm.ran("add")), nm.ran("clone"), nm.settings["meteorlink-enp86s0"]["ipv4.method"]), (2, [], "manual"), "1 the profile active is changed in place")
nm.expire()   # nobody keeps it
eq((NC.pending_view(nm, 1318), nm.state()), (None, kept), "1 left to its deadline: back to the change kept before")
eq(NC.STATE["last"]["outcome"], "undone by NetworkManager: not confirmed in time", "1 the page is told")

# ---- 2. the Wi-Fi: access point -> client of a known network -> access point again ----
reset()
nm = with_known(meteor())
before = nm.state()
pv = NC.apply({"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, client="10.42.0.57", rn=nm, rescue=SPARE, now=2000)
eq((nm.active[WIFI], pv["through_you"]), ("meteorlink-wifi-Lab~new", True), "2 the Wi-Fi joins the lab with a clone of its profile")
eq(nm.settings["meteorlink-wifi-Lab~new"][SECRET], "lab passphrase 1", "2 the clone has the passphrase of the profile")
eq(nm.settings["meteorlink-wifi-Lab"], before["settings"]["meteorlink-wifi-Lab"], "2 the known profile untouched while the change waits")
NC.undo(rn=nm, now=2030)
eq(nm.state(), before, "2 undone: the access point back, the clone gone")
NC.apply({"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=2100)
NC.confirm(rn=nm, now=2160)
eq((nm.active[WIFI], sorted(n for n in nm.conns if "Lab" in n), nm.settings["meteorlink-wifi-Lab"][SECRET], nm.settings["ap-ssh"]),
   ("meteorlink-wifi-Lab", ["meteorlink-wifi-Lab"], "lab passphrase 1", before["settings"]["ap-ssh"]),
   "2 kept: one profile of the lab, its passphrase, the access point profile kept for later")
client = nm.state()
NC.apply({"iface": WIFI, "role": "ap", "ssid": "meteor", "psk": "", "channel": 6, "width": "20", "address": "10.42.0.1/24"}, rn=nm, rescue=SPARE, now=2200)
eq((nm.active[WIFI], nm.settings["ap-ssh~new"][SECRET], nm.settings["ap-ssh~new"]["802-11-wireless.channel"]),
   ("ap-ssh~new", "the passphrase of meteor", "6"), "2 back to the access point: a clone, the passphrase of the profile")
nm.expire()
eq((NC.pending_view(nm, 2330), nm.state()), (None, client), "2 not kept: a client of the lab again")
NC.apply({"iface": WIFI, "role": "ap", "ssid": "meteor", "psk": "", "channel": 6, "width": "20", "address": "10.42.0.1/24"}, rn=nm, rescue=SPARE, now=2400)
NC.confirm(rn=nm, now=2410)
eq((nm.active[WIFI], sorted(n for n in nm.conns if n.startswith("ap-ssh")), nm.settings["ap-ssh"][SECRET]),
   ("ap-ssh", ["ap-ssh"], "the passphrase of meteor"), "2 kept: the access point, one profile")

# ---- 3. a network out of reach, a wrong role, the way back in: nothing changes ----
reset()
nm = with_known(meteor())
nm.in_range = {"Lab"}
before = nm.state()
r, e = tried(NC.apply, {"iface": WIFI, "role": "client", "ssid": "Nowhere", "psk": "a new passphrase"}, rn=nm, rescue=SPARE, now=3000)
eq((e.code, "could not be found" in str(e), "a new passphrase" in str(e), nm.state(), NC.STATE["pending"]), (502, True, False, before, None),
   "3 a network out of reach: said, the access point back at once, nothing left")
r, e = tried(NC.apply, {"iface": SPARE, "role": "client"}, rn=nm, rescue=SPARE, now=3100)
eq((e.code, nm.state(), [c for c in nm.calls if "CheckpointCreate" in c][1:]), (403, before, []), "3 the way back in: refused before any checkpoint")
r, e = tried(NC.apply, {"iface": WIFI, "role": "client", "ssid": "Gare", "known": True, "security": "open"}, rn=nm, rescue=SPARE, now=3200)
eq((e.code, "(53)" in str(e)), (502, True), "3 a known open network out of reach fails on the activation, not before")
eq(nm.state(), before, "3 nothing left")

# ---- 4. a known open network joined again; a known network typed with the security left on its default ----
reset()
nm = with_known(meteor())
pv, e = tried(NC.apply, {"iface": WIFI, "role": "client", "ssid": "Gare", "known": True, "security": "open"}, rn=nm, rescue=SPARE, now=4000)
eq((e, nm.active.get(WIFI)), (None, "Gare~new"), "4 an open network already known is joined (no security setting to remove)")
NC.confirm(rn=nm, now=4010)
eq((nm.active[WIFI], "802-11-wireless-security.key-mgmt" in nm.settings["Gare"]), ("Gare", False), "4 kept, still open")
reset()
nm = with_known(meteor())
pv, e = tried(NC.apply, {"iface": WIFI, "role": "client", "ssid": "Gare", "known": True}, rn=nm, rescue=SPARE, now=4100)
eq((e, nm.active.get(WIFI), "802-11-wireless-security.key-mgmt" in nm.settings.get("Gare~new", {})), (None, "Gare~new", False),
   "4 known and open, no security said: the profile keeps its own (open), it is not made WPA2 without a passphrase")
NC.undo(rn=nm, now=4110)

# ---- 5. Campaign restarted while a change waits: NetworkManager undoes it alone, nothing is refused for ever ----
reset()
nm = with_known(meteor())
before = nm.state()
NC.apply({"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=5000)
reset()   # the state of Campaign is lost
r, e = tried(NC.apply, {"iface": BOX, "role": "server"}, rn=nm, rescue=SPARE, now=5020)
eq(e.code, 409, "5 a new change is refused while the checkpoint of the old one lives")
eq(NC.quiet(nm), False, "5 the watcher of the Internet sources keeps away too")
nm.expire()
eq(nm.state(), before, "5 NetworkManager put everything back, the clone deleted")
pv, e = tried(NC.apply, {"iface": BOX, "role": "server"}, rn=nm, rescue=SPARE, now=5200)
eq(e, None, "5 then changes are possible again")
NC.undo(rn=nm, now=5201)

# ---- 6. the confirmation that fails half-way: said, and the next change is not blocked silently ----
reset()
nm = with_known(meteor())
NC.apply({"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=6000)
real = nm.__call__


class Half:
    """The rename of the clone fails (NetworkManager busy): the old profile is deleted, the clone keeps its name."""
    def __call__(self, cmd, timeout=4):
        if cmd[:3] == ["nmcli", "connection", "modify"] and "connection.id" in cmd:
            nm.calls.append(list(cmd))
            return 1, "Error: Failed to modify connection: timeout\n"
        return nm(cmd, timeout)


out = NC.confirm(rn=Half(), now=6010)
ok("meteorlink-wifi-Lab~new" in out["kept"], "6 the page is told the profile keeps its temporary name for now")
eq((nm.active[WIFI], NC.STATE["pending"], "meteorlink-wifi-Lab" in nm.conns), ("meteorlink-wifi-Lab~new", None, False), "6 the change is kept all the same")
NC.finish_swaps(nm)   # the watcher, 15 s later
eq((nm.active[WIFI], sorted(n for n in nm.conns if "Lab" in n), [k["ssid"] for k in NC.known(nm)].count("Lab")),
   ("meteorlink-wifi-Lab", ["meteorlink-wifi-Lab"], 1), "6 the clone has the name of its profile again, the network is known")
# Campaign stopped between the confirmation and the swap: both profiles left, the clone in use
reset()
nm = with_known(meteor())
NC.apply({"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=6200)
nm.ck.clear()   # CheckpointDestroy went through, then nothing
reset()
n_clone = len(nm.ran("clone"))
pv, e = tried(NC.apply, {"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=6300)
eq((e, sorted(n for n in nm.conns if "Lab" in n), len(nm.ran("clone")) - n_clone, nm.active[WIFI]), (None, ["meteorlink-wifi-Lab"], 0, "meteorlink-wifi-Lab"),
   "6 the next change finishes the swap first, then changes the profile in use in place")
NC.undo(rn=nm, now=6301)
# a clone left beside its profile, neither in use (a change kept on a port without cable, a network out of reach):
# no checkpoint holds it, so it is a change in place: it takes the place of its profile, with its priority
reset()
nm = with_known(meteor())
nm.profile("meteorlink-wifi-Lab~new", "802-11-wireless", **dict(nm.settings["meteorlink-wifi-Lab"], **{"802-11-wireless.hidden": "yes", "connection.autoconnect-priority": "101"}))
r, e = tried(NC.apply, {"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=6400)
eq((e, sorted(n for n in nm.conns if "Lab" in n), nm.settings["meteorlink-wifi-Lab"].get("802-11-wireless.hidden"), nm.settings["meteorlink-wifi-Lab"]["connection.autoconnect-priority"]),
   (None, ["meteorlink-wifi-Lab", "meteorlink-wifi-Lab~new"], "yes", "100"), "6 a clone left, neither in use: it replaces its profile (never a dead end), then the change is made")
NC.undo(rn=nm, now=6401)
# the profile started again by hand while its clone was left: the clone is the one that goes
reset()
nm = with_known(meteor())
nm.profile("meteorlink-wifi-Lab~new", "802-11-wireless", **dict(nm.settings["meteorlink-wifi-Lab"], **{"802-11-wireless.hidden": "yes"}))
nm.active[WIFI] = "meteorlink-wifi-Lab"
NC.finish_swaps(nm)
eq((sorted(n for n in nm.conns if "Lab" in n), nm.settings["meteorlink-wifi-Lab"].get("802-11-wireless.hidden"), nm.active[WIFI]), (["meteorlink-wifi-Lab"], None, "meteorlink-wifi-Lab"),
   "6 the profile in use beside a clone that is not: the clone is deleted, the profile untouched")
# a profile made by hand whose name ends in -new is a profile like another
reset()
nm = meteor().profile("Lab-new", "802-11-wireless", **{"802-11-wireless.ssid": "Lab-new", "802-11-wireless.mode": "infrastructure"})
NC.finish_swaps(nm)
eq(("Lab-new" in nm.conns, [k["ssid"] for k in NC.known(nm)]), (True, ["Lab-new"]), "6 a network named ...-new is known, its profile untouched")


# ---- 7. what an independent reading of the engine found ----
# the checkpoints cannot be read while one lives (Campaign restarted during a change): never taken as "none"
reset()
nm = wifi_client()
before = nm.state()
NC.apply({"iface": WIFI, "role": "ap", "ssid": "meteor", "psk": "", "address": "10.42.0.1/24"}, rn=nm, rescue=SPARE, now=7000)
waiting = nm.state()
reset()
nm.broken = ["get-property"]
r, e = tried(NC.apply, {"iface": BOX, "role": "server"}, rn=nm, rescue=SPARE, now=7020)
eq((e.code, nm.state(), NC.quiet(nm)), (502, waiting, False), "7 checkpoints not readable: no change, the clone not settled under a live checkpoint")
nm.broken = []
nm.expire()
eq(nm.state(), before, "7 and NetworkManager still puts everything back")

# a cable plugged while a change of a port without cable waits: the new role starts, not the old one
reset()
nm = meteor()
NC.apply({"iface": SPARE, "role": "client"}, rn=nm, rescue="", now=7100)
nm.plug(SPARE)
eq((nm.active.get(SPARE), nm.settings["meteorlink-enp87s0~new"]["connection.autoconnect-priority"]), ("meteorlink-enp87s0~new", "1"), "7 the clone starts before its profile while both exist")
NC.confirm(rn=nm, now=7110)
eq((sorted(n for n in nm.conns if SPARE in n), nm.settings["meteorlink-enp87s0"]["ipv4.method"], nm.settings["meteorlink-enp87s0"]["connection.autoconnect-priority"], nm.active[SPARE]),
   (["meteorlink-enp87s0"], "auto", "0", "meteorlink-enp87s0"), "7 kept: one profile, its name and its priority back")

# the way back in is a Wi-Fi: the networks it joins by itself are not changed either
reset()
nm = with_known(meteor())
st = nm.state()
eq([tried(NC.set_known, p, rn=nm, rescue=WIFI)[1].code for p in ({"connection": "meteorlink-wifi-Lab", "priority": 5}, {"connection": "Gare", "delete": True})], [403, 403],
   "7 priority and removal of a network of the way back in: refused")
eq((nm.state(), tried(NC.set_known, {"connection": "Gare", "priority": 5}, rn=nm, rescue=SPARE)[1]), (st, None), "7 nothing changed; allowed when the way back in is a cable")
# a profile of that network bound to another interface is not taken from it
reset()
nm = with_known(meteor()).profile("other-card", "802-11-wireless", **{"802-11-wireless.ssid": "Obs", "802-11-wireless.mode": "infrastructure", "connection.interface-name": "wlan9",
                                                                      "802-11-wireless-security.key-mgmt": "wpa-psk", SECRET: "another passphrase!"})
other = dict(nm.settings["other-card"])
eq(str(tried(NC.apply, {"iface": WIFI, "role": "client", "ssid": "Obs", "known": True}, rn=nm, rescue=SPARE, now=7200)[1]), "Obs is not a known network: give its passphrase",
   "7 a network known on another card only is not known here")
NC.apply({"iface": WIFI, "role": "client", "ssid": "Obs", "psk": "a new passphrase"}, rn=nm, rescue=SPARE, now=7210)
NC.confirm(rn=nm, now=7215)
eq((nm.settings["other-card"], nm.active[WIFI]), (other, "meteorlink-wifi-Obs"), "7 its profile untouched, a profile of our own made")
c = {"iface": WIFI, "kind": "wifi", "role": "client", "ssid": "Gare", "psk": None, "security": None, "hidden": False}
eq(tried(NC.commands, c, nm, None, {"Gare": "wlan9"})[1].code, 409, "7 a profile in use on another interface is not moved")

# the former profile cannot be deleted when the change is kept: never two profiles of one name
reset()
nm = with_known(meteor())
NC.apply({"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=7300)
nm.broken = ["connection delete"]
out = NC.confirm(rn=nm, now=7310)
eq(("could not be deleted yet" in out["kept"], sorted(n for n in nm.conns if "Lab" in n), [c for c in nm.ran("modify") if "connection.id" in c]),
   (True, ["meteorlink-wifi-Lab", "meteorlink-wifi-Lab~new"], []), "7 the clone keeps its name while its profile is there")
nm.broken = []
NC.finish_swaps(nm)
eq((sorted(n for n in nm.conns if "Lab" in n), nm.active[WIFI], nm.settings["meteorlink-wifi-Lab"]["connection.autoconnect-priority"]),
   (["meteorlink-wifi-Lab"], "meteorlink-wifi-Lab", "100"), "7 settled at the next look")

# a read that fails is not "there is none"
reset()
nm = meteor()
st = nm.state()
for broken in ("-f NAME,TYPE connection show", "802-11-wireless.mode,connection.interface-name"):
    nm.broken = [broken]
    r, e = tried(NC.apply, {"iface": WIFI, "role": "ap", "ssid": "meteor", "psk": ""}, rn=nm, rescue=SPARE, now=7400)
    eq((e.code, "NetworkManager does not answer" in str(e), nm.state(), nm.ran("add"), len(nm.ck)), (502, True, st, [], 0), "7 %s not readable: no second access point made" % broken)
nm.broken = []

# the wall clock steps (chrony after a GPS fix): the change still waits its two minutes
reset()
nm = meteor()
NC.apply({"iface": BOX, "role": "server"}, rn=nm, rescue=SPARE)
real = NC.time.time
NC.time.time = lambda: real() + 3600
try:
    eq(NC.pending_view(nm) is not None, True, "7 a step of the clock does not end the change")
finally:
    NC.time.time = real
NC.undo(rn=nm)

# the answer of CheckpointDestroy is lost, yet it went through: the change is kept, not said undone
reset()
nm = with_known(meteor())
NC.apply({"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=7500)


def lossy(cmd, timeout=4):
    r = nm(cmd, timeout)
    return (1, "Failed to activate: timeout") if "CheckpointDestroy" in cmd else r


out, e = tried(NC.confirm, rn=lossy, now=7510)
eq((e, sorted(n for n in nm.conns if "Lab" in n), NC.STATE["last"]["outcome"]), (None, ["meteorlink-wifi-Lab"], "kept"), "7 kept although the answer was lost")
# NetworkManager restarted while a change waited: nothing was rolled back, and the page does not say "undone"
reset()
nm = with_known(meteor())
NC.apply({"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=7600)
nm.ck.clear()
eq((NC.pending_view(nm, 7630), NC.STATE["last"]["outcome"][:20]), (None, "in place, not undone"), "7 checkpoint lost, the profile made is there: in place")
NC.finish_swaps(nm)
eq((sorted(n for n in nm.conns if "Lab" in n), nm.active[WIFI]), (["meteorlink-wifi-Lab"], "meteorlink-wifi-Lab"), "7 and its profile is settled")

# the name of a network with a space at each end
reset()
nm = meteor().profile("by-hand", "802-11-wireless", **{"802-11-wireless.ssid": " Obs 3 ", "802-11-wireless.mode": "infrastructure",
                                                       "802-11-wireless-security.key-mgmt": "wpa-psk", SECRET: "another passphrase!"})
eq([k["ssid"] for k in NC.known(nm)], [" Obs 3 "], "7 known under its exact name")
pv, e = tried(NC.apply, {"iface": WIFI, "role": "client", "ssid": " Obs 3 ", "known": True}, rn=nm, rescue=SPARE, now=7700)
eq((e, nm.ran("add"), nm.settings["by-hand~new"]["802-11-wireless.ssid"]), (None, [], " Obs 3 "), "7 joined again with its profile, its name untouched")
NC.undo(rn=nm, now=7701)

# the network of a port that serves but is not connected (no address yet) is taken all the same
reset()
nm = meteor().profile("usb-port", "802-3-ethernet", connection__interface_name="enx00aa", ipv4__method="shared", ipv4__addresses="10.50.0.1/24")
r, e = tried(NC.apply, {"iface": BOX, "role": "server", "address": "10.50.0.9/24"}, rn=nm, rescue=SPARE, now=7800)
eq(str(e), "address of the machine: 10.50.0.0/24 overlaps 10.50.0.0/24, the network of the profile “usb-port” of enx00aa", "7 two ports never serve the same network")

# a known network keeps what the request does not say: hidden, a fixed address
reset()
nm = meteor().profile("hid", "802-11-wireless", **{"802-11-wireless.ssid": "Cave", "802-11-wireless.mode": "infrastructure", "802-11-wireless.hidden": "yes",
                                                   "ipv4.method": "manual", "ipv4.addresses": "10.60.0.7/24", "802-11-wireless-security.key-mgmt": "wpa-psk", SECRET: "another passphrase!"})
NC.apply({"iface": WIFI, "role": "client", "ssid": "Cave", "known": True, "hidden": False}, rn=nm, rescue=SPARE, now=7900)
NC.confirm(rn=nm, now=7905)
eq((nm.settings["hid"]["802-11-wireless.hidden"], nm.settings["hid"]["ipv4.method"], nm.settings["hid"]["ipv4.addresses"]), ("yes", "manual", "10.60.0.7/24"),
   "7 a hidden network known is joined again as it was")

# Keep and Undo name the change they were shown
reset()
nm = meteor()
pv = NC.apply({"iface": BOX, "role": "server"}, rn=nm, rescue=SPARE, now=8000)
eq([tried(f, rn=nm, now=8001, cid="0")[1].code for f in (NC.confirm, NC.undo)] + [len(nm.ck)], [409, 409, 1], "7 a page left open on an older change acts on none")
eq(tried(NC.inet_alerts, 8001)[0][0][2], "net-pending", "7 a change that waits is an alert, seen from every tab")
eq(tried(NC.undo, rn=nm, now=8002, cid=pv["id"])[1], None, "7 the right one is undone")

# a command that cannot even be run after the checkpoint: rolled back, nothing left waiting without its Undo
reset()
nm = meteor()
st = nm.state()


def dies(cmd, timeout=4):
    if cmd[:3] == ["nmcli", "connection", "up"]:
        raise OSError(24, "Too many open files")
    return nm(cmd, timeout)


r, e = tried(NC.apply, {"iface": BOX, "role": "server"}, rn=dies, rescue=SPARE, now=8100)
eq((e.code, nm.state(), len(nm.ck), NC.STATE["pending"]), (502, st, 0, None), "7 an exception in the middle of a change: undone at once")

# inputs at the edges
V = lambda req: str(tried(NC.apply, req, rn=meteor(), rescue=SPARE, now=8200)[1])
eq(V({"iface": WIFI, "role": "client", "ssid": "\ud800", "psk": "a new passphrase"}), "network name (SSID): not a text", "7 a name that is not a text is refused, not an error 500")
eq(V({"iface": BOX, "role": "client", "method": "manual", "address": "169.254.3.4/16"})[:44], "fixed address: 169.254.3.4 is not an address", "7 a link-local fixed address is refused")
eq(V({"iface": BOX, "role": "client", "method": "manual", "address": "192.168.7.4/24", "gateway": "192.168.7.4"})[:28], "router: 192.168.7.4 is not t", "7 the router is another machine")
d = os.path.dirname(os.path.abspath(__file__))
eq((tried(NC.rescue_iface, d, True)[1].code, NC.rescue_iface(d), NC.rescue_iface(os.path.join(d, "no-such-file"), True)), (502, None, None),
   "7 a way back in that cannot be read stops a change; no file is none chosen")


# ================= random sequences =================

def requests(rng):
    """A request, valid or not, on any interface."""
    psk = rng.choice(SECRETS[2:])
    return rng.choice([
        {"iface": BOX, "role": "server"},
        {"iface": BOX, "role": "server", "address": rng.choice(["10.43.0.1/24", "10.50.0.1/24", "10.42.0.9/24", "8.8.8.8/24", "nope"])},
        {"iface": BOX, "role": "client"},
        {"iface": BOX, "role": "client", "method": "manual", "address": "192.168.7.20/24", "gateway": rng.choice(["192.168.7.1", "", "10.0.0.1"]), "dns": "1.1.1.1"},
        {"iface": SPARE, "role": "server", "address": "10.44.0.1/24"},
        {"iface": SPARE, "role": "client"},
        {"iface": SPARE, "role": "client", "method": "manual", "address": "192.168.9.20/24"},
        {"iface": WIFI, "role": "ap", "ssid": rng.choice(["meteor", "field"]), "psk": rng.choice(["", psk]), "channel": rng.choice([0, 1, 13]),
         "width": rng.choice(["auto", "20", "40"]), "address": rng.choice(["10.42.0.1/24", "10.47.0.1/24"])},
        {"iface": WIFI, "role": "client", "ssid": "Lab", "known": True},
        {"iface": WIFI, "role": "client", "ssid": "Lab", "psk": psk},
        {"iface": WIFI, "role": "client", "ssid": "Gare", "known": True, "security": rng.choice(["open", "psk"])},
        {"iface": WIFI, "role": "client", "ssid": rng.choice(["Obs", " Obs 3 ", "Caf\u00e9:1"]), "psk": rng.choice([psk, ""]), "security": rng.choice(["psk", "sae"]),
         "hidden": rng.choice([True, False])},
        {"iface": WIFI, "role": "client", "ssid": "Free", "security": "open"},
        {"iface": "eth9", "role": "server"},
        {"iface": WIFI, "role": "server"},
    ])


def role_of(nm, ifc):
    s = nm.settings.get(nm.active.get(ifc), {})
    if ifc == WIFI:
        return "ap" if s.get("802-11-wireless.mode") == "ap" else "client"
    return "server" if s.get("ipv4.method") == "shared" else "client"


def invariants(nm, rescue, what):
    for c in nm.calls:   # the way back in: never in a command that changes something
        if c[:2] == ["nmcli", "connection"] and c[2] in ("add", "modify", "clone", "delete", "up") and rescue and \
                (rescue in c[3:] or any(x.startswith("meteorlink-" + rescue) for x in c[3:5])):
            ok(False, "%s: the way back in named by %r" % (what, c[:6]))
        if c[:3] == ["nmcli", "device", "modify"] and c[3] == rescue and "ipv4.method" in c:
            ok(False, "%s: the role of the way back in changed" % what)
    for n, s in nm.settings.items():
        if nm.conns.get(n) == "802-11-wireless" and s.get("802-11-wireless.mode") == "ap":
            ok(s.get("802-11-wireless-security.key-mgmt") and s.get(SECRET), "%s: the access point %s has a passphrase" % (what, n))
    text = json.dumps([NC.STATE, EVENTS], default=str)
    ok(not any(p in text for p in SECRETS), "%s: no passphrase in the state nor the events" % what)
    ok(len(nm.ck) <= 1, "%s: one checkpoint at most" % what)


def sequence(seed):
    rng = random.Random(seed)
    reset()
    nm = rng.choice([meteor, lambda: with_known(meteor()), wifi_client, bare])()
    rescue = rng.choice([SPARE, SPARE, None, BOX])
    now = 1000.0
    for step in range(rng.randint(3, 9)):
        what = "seed %d step %d" % (seed, step)
        req = requests(rng)
        nm.fail = rng.choice([None] * 8 + ["up", "add"])
        nm.in_range = rng.choice([None, None, {"Lab", "Gare", "Free", "Obs"}])
        if rng.random() < 0.2:
            port = rng.choice([BOX, SPARE])
            (nm.unplug if port in nm.carrier else nm.plug)(port)
        before, n_calls = nm.state(), len(nm.calls)
        now += rng.randint(1, 50)
        pv, e = tried(NC.apply, copy.deepcopy(req), client=rng.choice([None, "10.42.0.57", "192.168.12.11"]), rn=nm, rescue=rescue or "", now=now)
        nm.fail = None
        if e:
            eq(nm.state(), before, "%s: a change refused or failed (%s) leaves NetworkManager as it was; request %r" % (what, e, req))
            eq((NC.STATE["pending"], len(nm.ck)), (None, 0), "%s: nothing waits after a failure" % what)
            ok(not any(p in str(e) for p in SECRETS), "%s: no passphrase in the error" % what)
            if req["iface"] == rescue:
                eq((e.code, [c for c in nm.calls[n_calls:] if c[:2] == ["nmcli", "connection"] and c[2] in ("add", "modify", "clone", "delete", "up")]), (403, []),
                   "%s: the way back in refused, nothing run" % what)
        else:
            ok(req["iface"] != rescue, "%s: a change of the way back in was accepted" % what)
            eq(len(nm.ck), 1, "%s: a change waits inside one checkpoint" % what)
            end = rng.choice(["keep", "undo", "expire", "restart", "late"])
            now += rng.randint(1, 100)
            if end == "keep":
                out, e2 = tried(NC.confirm, rn=nm, now=now)
                eq(e2, None, "%s: kept" % what)
                ok(not any(n.endswith(NC.TMP) for n in nm.conns), "%s: no clone left once kept: %r" % (what, sorted(nm.conns)))
                if req["iface"] not in nm.active:   # an Ethernet port without a cable: its role comes when one is plugged
                    ok(req["iface"] != WIFI and req["iface"] not in nm.carrier, "%s: not active, so no cable: %r, active %r" % (what, req, nm.active))
                    nm.plug(req["iface"])
                eq(role_of(nm, req["iface"]), req["role"], "%s: the interface has the role asked: %r" % (what, req))
                for n, s in before["settings"].items():   # the profiles of the other interfaces: untouched
                    if s.get("connection.interface-name") not in (None, req["iface"]) and n in nm.settings:
                        eq(nm.settings[n], s, "%s: the profile %s of another interface untouched" % (what, n))
            else:
                if end == "undo":
                    out, e2 = tried(NC.undo, rn=nm, now=now)
                    eq(e2, None, "%s: undone" % what)
                elif end == "expire":
                    nm.expire()
                    eq(NC.pending_view(nm, now), None, "%s: the page learns the change is over" % what)
                elif end == "restart":
                    reset()
                    nm.expire()
                else:   # kept too late: NetworkManager has undone it already
                    nm.expire()
                    out, e2 = tried(NC.confirm, rn=nm, now=now + NC.ROLLBACK_S)
                    eq(e2 and e2.code, 409, "%s: kept too late is refused" % what)
                eq(nm.state(), before, "%s: %s leaves NetworkManager exactly as it was; request %r" % (what, end, req))
            eq((NC.STATE["pending"], len(nm.ck)), (None, 0), "%s: nothing waits after %s" % (what, end))
        invariants(nm, rescue, what)


SEEDS = [int(sys.argv[1])] if len(sys.argv) > 1 else range(3000)
for seed in SEEDS:
    f0 = N[1]
    sequence(seed)
    if N[1] != f0 and len(SEEDS) > 1 and N[1] > 40:
        print("... stopped at seed %d (python3 dev/test_netconf_scenarios.py %d to play it alone)" % (seed, seed))
        break

print("%d checks, %d failed" % (N[0], N[1]))
sys.exit(1 if N[1] else 0)
