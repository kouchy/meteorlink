#!/usr/bin/env python3
"""Tests of the Bluetooth actions of the Machine tab (machine.py: pair, connect, disconnect) against a fake
bluetoothctl that behaves like bluez 5.85: `--timeout N` always lasts N seconds, a device found by a search is known
only while a search runs, and a device paired but not trusted is forgotten after 2 s.
Plain python3, no dependency:   python3 dev/test_bluetooth.py"""
import os
import stat
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from meteorlink.machine import machine as M        # noqa: E402

N = [0, 0]
MAC, KBD, OFF = "AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02", "AA:BB:CC:DD:EE:03"

FAKE = r'''#!/usr/bin/env python3
import json, os, sys, time, threading
ST = os.environ["BT_FAKE_STATE"]
AIR = {"AA:BB:CC:DD:EE:01": ("JBL Test", "audio-card"), "AA:BB:CC:DD:EE:02": ("Keys", "input-keyboard")}   # in pairing mode
def load():
    try:
        return json.load(open(ST))
    except (OSError, ValueError):
        return {}
def save(d):
    json.dump(d, open(ST + ".tmp", "w")); os.replace(ST + ".tmp", ST)
def out(s):
    sys.stdout.write("\r\x1b[0;94m[bluetoothctl]> \x1b[0m\r" + " " * 20 + "\r" + s + "\n\x1b[0;94m[bluetoothctl]> \x1b[0m"); sys.stdout.flush()
def known(d, mac, scanning):
    v = d.get(mac)
    if v and v.get("paired") and not v.get("trusted") and time.time() - v.get("t", 0) > 2:
        d.pop(mac); save(d); v = None   # paired, nobody took it: forgotten
    return v is not None or (scanning and mac in AIR)
def cmd(a, scanning):
    d = load()
    if a[0] == "show":
        out("Controller 00:11:22:33:44:55 (public)\n\tPowered: yes\n\tDiscovering: no"); return
    if a[0] == "devices":
        for m in list(d):
            if known(d, m, False): out("Device %s %s" % (m, AIR.get(m, ("?",))[0]))
        return
    if a[0] == "power":
        out("Changing power on succeeded"); return
    mac = a[1] if len(a) > 1 else ""
    if a[0] in ("info", "pair", "trust", "connect", "disconnect", "remove") and not known(d, mac, scanning):
        out("Device %s not available" % mac); return
    v = d.setdefault(mac, {})
    if a[0] == "info":
        out("Device %s (public)\n\tName: %s\n\tIcon: %s\n\tPaired: %s\n\tTrusted: %s\n\tConnected: %s" % (
            mac, AIR[mac][0], AIR[mac][1], *("yes" if v.get(k) else "no" for k in ("paired", "trusted", "connected"))))
    elif a[0] == "pair":
        out("Attempting to pair with " + mac); time.sleep(0.3)
        v.update(paired=True, t=time.time()); save(d); out("[CHG] Device %s Paired: yes" % mac); out("Pairing successful")
    elif a[0] == "trust":
        v["trusted"] = True; save(d); out("[CHG] Device %s Trusted: yes" % mac); out("Changing %s trust succeeded" % mac)
    elif a[0] == "connect":
        out("Attempting to connect to " + mac); time.sleep(0.3)
        if scanning:
            out("Failed to connect: org.bluez.Error.Failed br-connection-busy"); return
        v["connected"] = True; save(d); out("Connection successful")
    elif a[0] == "disconnect":
        v["connected"] = False; save(d); out("Successful disconnected")
    elif a[0] == "remove":
        d.pop(mac, None); save(d); out("Device has been removed")
args = sys.argv[1:]
wait = 0
if args[:1] == ["--timeout"]:
    wait, args = float(args[1]), args[2:]
if args:
    t0 = time.time(); cmd(args, False); time.sleep(max(0, wait - (time.time() - t0))); sys.exit(0)   # 5.85: the whole delay
out("Agent registered")
scanning = False
for line in sys.stdin:
    a = line.split()
    if not a: continue
    sys.stdout.write(line); sys.stdout.flush()   # the echo of the command
    if a[0] == "quit": break
    if a[:2] == ["scan", "on"]:
        scanning = True; out("Discovery started")
        def air():
            time.sleep(0.4)
            for m, (n, _) in AIR.items(): out("[NEW] Device %s %s" % (m, n))
        threading.Thread(target=air, daemon=True).start()
    elif a[:2] == ["scan", "off"]:
        scanning = False; out("Discovery stopped")
    else:
        cmd(a, scanning)
'''


def eq(got, want, what):
    N[0] += 1
    if got != want:
        N[1] += 1
        print("FAIL %s: got %r, want %r" % (what, got, want))


def act(action, mac, limit=40):
    """The action through the API function, then its result once the job is over: (ok, message, seconds)."""
    t0 = time.time()
    code, r = M.bt_action({"action": action, "mac": mac})
    eq(code, 200, "%s %s accepted (%r)" % (action, mac, r))
    while M.JOB["busy"] and time.time() - t0 < limit:
        time.sleep(0.05)
    last = M.JOB["last"] or {}
    return last.get("ok"), last.get("msg"), time.time() - t0


tmp = tempfile.mkdtemp(prefix="ml_bt_")
exe = os.path.join(tmp, "bluetoothctl")
with open(exe, "w") as f:
    f.write(FAKE.replace("#!/usr/bin/env python3", "#!" + sys.executable, 1))
os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR)
os.environ["PATH"] = tmp + os.pathsep + os.environ["PATH"]
os.environ["BT_FAKE_STATE"] = os.path.join(tmp, "state.json")
M.PREFS_FILE = os.path.join(tmp, "prefs.json")
M.STATE_DIR = tmp

try:
    # ---- the fake reproduces the fault: one command per call, each lasting its whole delay ----
    t0 = time.time()
    rc, o = M.run(["bluetoothctl", "--timeout", "1", "pair", MAC], timeout=5)
    eq(("not available" in o, time.time() - t0 >= 1), (True, True), "outside a search the device is unknown, and --timeout lasts")

    # ---- pair: found, paired, trusted and connected in one session, in a few seconds ----
    ok, msg, dt = act("pair", MAC)
    eq((ok, msg), (True, "paired and connected"), "a speaker in pairing mode is paired")
    eq(dt < 8, True, "pairing does not wait for delays (%.1f s)" % dt)
    i = M.bt_info(MAC)
    eq((i["paired"], i["trusted"], i["connected"], i["audio"]), (True, True, True, True), "paired, trusted, connected")
    eq(M.load_prefs().get("bt_preferred"), MAC, "the first speaker paired becomes the preferred one")
    time.sleep(2.2)
    eq(M.bt_info(MAC)["paired"], True, "trusted in time: still known after the delay that forgets")

    # ---- a keyboard is paired too, never preferred ----
    ok, msg, dt = act("pair", KBD)
    eq((ok, M.bt_info(KBD)["connected"], M.load_prefs().get("bt_preferred")), (True, True, MAC), "a keyboard is paired, the speaker stays preferred")

    # ---- a device that is not in pairing mode: a clear message (the wait is cut short for the test) ----
    real_wait = M.BtShell.wait
    M.BtShell.wait = lambda self, pats, secs: real_wait(self, pats, min(secs, 1.5))
    ok, msg, dt = act("pair", OFF)
    M.BtShell.wait = real_wait
    eq((ok, "pairing mode" in (msg or "")), (False, True), "a device not heard: %r" % (msg,))

    # ---- disconnect and connect answer as soon as bluez does ----
    ok, msg, dt = act("disconnect", MAC)
    eq((ok, M.bt_info(MAC)["connected"], dt < 3), (True, False, True), "disconnect (%.1f s, %r)" % (dt, msg))
    ok, msg, dt = act("connect", MAC)
    eq((ok, msg, M.bt_info(MAC)["connected"], dt < 3), (True, "Connection successful", True, True), "connect (%.1f s)" % dt)
    eq(M.bt_connect(OFF, 2), (False, "Device %s not available" % OFF), "connect to an unknown device")

    # ---- one action at a time, bad input ----
    code, r = M.bt_action({"action": "connect", "mac": MAC})
    code2, r2 = M.bt_action({"action": "disconnect", "mac": MAC})
    eq((code, code2, r2.get("error", "")[:5]), (200, 409, "busy:"), "a second action while one runs is refused")
    while M.JOB["busy"]:
        time.sleep(0.05)
    eq(M.bt_action({"action": "pair", "mac": "nope"})[0], 400, "bad address")
    eq(M.bt_action({"action": "explode", "mac": MAC})[0], 400, "unknown action")

    # ---- forget ----
    ok, msg, dt = act("remove", MAC)
    eq((ok, M.load_prefs().get("bt_preferred")), (True, None), "forgotten: no longer preferred")

    # ---- without bluetoothctl: an error, no exception ----
    os.remove(exe)
    os.environ["PATH"] = tmp
    ok, msg = M.bt_connect(MAC, 1)
    eq((ok, msg.startswith("bluetoothctl:")), (False, True), "without bluetoothctl: %r" % (msg,))
finally:
    for n in os.listdir(tmp):
        os.remove(os.path.join(tmp, n))
    os.rmdir(tmp)

print("%d checks, %d failed" % (N[0], N[1]))
sys.exit(1 if N[1] else 0)
