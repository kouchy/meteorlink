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
eq((NC.pending_view(nm, 1300), nm.state()), (None, kept), "1 left to its deadline: back to the change kept before")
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
# a clone left that is NOT in use beside its profile: nothing is guessed
reset()
nm = with_known(meteor())
nm.profile("meteorlink-wifi-Lab~new", "802-11-wireless", **dict(nm.settings["meteorlink-wifi-Lab"]))
before = nm.state()
r, e = tried(NC.apply, {"iface": WIFI, "role": "client", "ssid": "Lab", "known": True}, rn=nm, rescue=SPARE, now=6400)
eq((e.code, nm.state()), (409, before), "6 a clone left that is not in use: refused, nothing deleted")
# a profile made by hand whose name ends in -new is a profile like another
reset()
nm = meteor().profile("Lab-new", "802-11-wireless", **{"802-11-wireless.ssid": "Lab-new", "802-11-wireless.mode": "infrastructure"})
NC.finish_swaps(nm)
eq(("Lab-new" in nm.conns, [k["ssid"] for k in NC.known(nm)]), (True, ["Lab-new"]), "6 a network named ...-new is known, its profile untouched")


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
