"""Machine tab: the settings of the acquisition machine that the dashboard can change without sudo.

- GNOME file indexer (localsearch-3): status, enable / disable (masked user units + autostart override), flush cache.
- Audio output of the machine: PipeWire sinks (Bluetooth, jack, HDMI), default sink, volume, test sound, output order
  with automatic fallback; Bluetooth speakers: scan, pair, connect, disconnect, forget, preferred speaker with
  automatic reconnection (a closed RDP session restarts PipeWire and drops the speaker).
- Configuration checklist: the settings the install steps put in place (install/install.sh: sleep-off, linger,
  polkit-disks, bt-audio-user...), checked read-only; what is not as expected is shown as the command of the install
  step that does it (install_step), for the operator to run, never run from here.
- Network: the Wi-Fi access point (NetworkManager + iw) and the RDP server (GNOME Remote Desktop), read-only. No
  password or credential is ever read: nmcli is asked for named fields only, grdctl never gets --show-credentials.

Every function here returns quickly and never raises into the HTTP handler; slow Bluetooth actions run in one
background job at a time. Nothing here touches the acquisition or FMDT.
"""
import glob
import ipaddress
import json
import math
import os
import pwd
import re
import select
import shlex
import shutil
import struct
import subprocess
import threading
import time
import wave

from meteorlink.core import HERE, STATE_DIR
from meteorlink.machine import timesource

PREFS_FILE = os.path.join(STATE_DIR, "machine.json")
TEST_WAV = os.path.join(STATE_DIR, "machine_test.wav")
USER = os.environ.get("USER") or os.environ.get("LOGNAME") or pwd.getpwuid(os.getuid()).pw_name   # the account that runs it
HOME = os.path.expanduser("~")

IDX_UNITS = ["localsearch-3.service", "localsearch-control-3.service", "localsearch-writeback-3.service"]
IDX_CACHE = os.path.join(HOME, ".cache", "tracker3")
IDX_AUTOSTART = os.path.join(HOME, ".config", "autostart", "localsearch-3.desktop")
WP_USER_CONF = os.path.join(HOME, ".config", "wireplumber", "wireplumber.conf.d", "51-bluez-no-seat.conf")
KINDS = ["bluetooth", "jack", "hdmi"]
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x01|\x02")

night_running = lambda: False   # set by campaign.py: True while an acquisition runs
LOCK = threading.Lock()
JOB = {"busy": None, "started": None, "last": None}   # one Bluetooth action at a time
RECON = {"last_try": 0, "fails": 0, "last_msg": None, "events": []}


def run(cmd, timeout=10, env=None):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, text=True,
                           errors="replace", env=env)
        return p.returncode, ANSI.sub("", p.stdout)
    except FileNotFoundError:
        return 127, "%s: not found" % cmd[0]
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return 124, ANSI.sub("", out) + "\n(timeout after %ss)" % timeout


def load_prefs():
    p = {"bt_preferred": None, "auto_reconnect": True, "auto_output": True, "order": list(KINDS),
         "keep_awake": True, "keep_awake_min": 5}
    try:
        with open(PREFS_FILE) as f:
            p.update(json.load(f))
    except (OSError, ValueError):
        pass
    p["order"] = [k for k in p.get("order", []) if k in KINDS] + [k for k in KINDS if k not in p.get("order", [])]
    return p


def save_prefs(p):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = PREFS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(p, f, indent=1)
    os.replace(tmp, PREFS_FILE)


def event(msg):
    with LOCK:
        RECON["events"] = (RECON["events"] + [{"t": time.time(), "msg": msg}])[-20:]


# ------------------------------------------------------------------------------------------------------------------ #
# GNOME file indexer
# ------------------------------------------------------------------------------------------------------------------ #

def dir_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def has(*programs):
    """One of these programs is installed. Ubuntu Server has neither GNOME nor PipeWire: what they need is not shown."""
    return any(shutil.which(p, path=NET_PATH) for p in programs)


def indexer_status():
    rc, out = run(["systemctl", "--user", "is-enabled", IDX_UNITS[0]])
    masked = out.strip() == "masked"
    rc2, _ = run(["pgrep", "-u", USER, "-x", "localsearch-3"])
    return {"enabled": not masked, "unit_state": out.strip(), "running": rc2 == 0,
            "cache_bytes": dir_size(IDX_CACHE) if os.path.isdir(IDX_CACHE) else 0, "cache": IDX_CACHE}


def indexer_stop():
    run(["systemctl", "--user", "stop"] + IDX_UNITS, timeout=20)
    rc, out = run(["pgrep", "-u", USER, "-x", "localsearch-3"])
    for pid in out.split():
        try:
            os.kill(int(pid), 15)
        except (ValueError, OSError):
            pass


def indexer_set(p):
    on = bool(p.get("enable"))
    if on and night_running() and not p.get("force"):
        return 409, {"error": "a night is running: the indexer can use a full core and write a lot to the internal disk",
                     "need_force": True}
    if on:
        run(["systemctl", "--user", "unmask"] + IDX_UNITS, timeout=20)
        try:
            os.remove(IDX_AUTOSTART)
        except OSError:
            pass
        run(["systemctl", "--user", "start", IDX_UNITS[0]], timeout=20)
    else:
        indexer_stop()
        run(["systemctl", "--user", "mask"] + IDX_UNITS, timeout=20)
        os.makedirs(os.path.dirname(IDX_AUTOSTART), exist_ok=True)
        with open(IDX_AUTOSTART, "w") as f:
            f.write("[Desktop Entry]\nHidden=true\n")
    return 200, indexer_status()


def indexer_flush(p):
    if night_running() and not p.get("force"):
        return 409, {"error": "a night is running: deleting a large cache writes to the internal disk", "need_force": True}
    st = indexer_status()
    if st["running"]:
        indexer_stop()
    freed = st["cache_bytes"]
    shutil.rmtree(IDX_CACHE, ignore_errors=True)
    if st["enabled"]:
        run(["systemctl", "--user", "start", IDX_UNITS[0]], timeout=20)
    return 200, dict(indexer_status(), freed_bytes=freed)


# ------------------------------------------------------------------------------------------------------------------ #
# Audio output (PipeWire) and Bluetooth (bluez)
# ------------------------------------------------------------------------------------------------------------------ #

def sink_kind(props):
    name = props.get("node.name", "")
    if props.get("device.api") == "bluez5" or name.startswith("bluez_"):
        return "bluetooth"
    if "hdmi" in name.lower() or "hdmi" in props.get("node.description", "").lower():
        return "hdmi"
    return "jack"


def sinks():
    rc, out = run(["pw-dump"], timeout=8)
    if rc != 0:
        return None, None
    try:
        objs = json.loads(out)
    except ValueError:
        return None, None
    default = None
    for o in objs:
        if o.get("type") == "PipeWire:Interface:Metadata" and (o.get("props") or {}).get("metadata.name") == "default":
            for m in o.get("metadata") or []:
                if m.get("key") == "default.audio.sink":
                    v = m.get("value")
                    default = (v.get("name") if isinstance(v, dict) else None) or default
    res = []
    for o in objs:
        info = o.get("info") or {}
        pr = info.get("props") or {}
        if o.get("type") != "PipeWire:Interface:Node" or pr.get("media.class") != "Audio/Sink":
            continue
        if pr.get("node.name", "").startswith("auto_null") or pr.get("factory.name") == "support.null-audio-sink":
            continue
        rc, v = run(["wpctl", "get-volume", str(o["id"])], timeout=3)
        m = re.search(r"Volume:\s*([\d.]+)", v)
        res.append({"id": o["id"], "name": pr.get("node.name"), "desc": pr.get("node.description") or pr.get("node.name"),
                    "kind": sink_kind(pr), "state": info.get("state"), "default": pr.get("node.name") == default,
                    "volume": float(m.group(1)) if m else None, "muted": "MUTED" in v,
                    "codec": pr.get("api.bluez5.codec"), "address": pr.get("api.bluez5.address")})
    return res, default


def bt_adapter():
    rc, out = run(["bluetoothctl", "show"], timeout=5)
    if rc != 0 or "Controller" not in out:
        return {"present": False}
    g = lambda k: (re.search(r"^\s*%s:\s*(.*)$" % k, out, re.M) or [None, None])[1]
    return {"present": True, "address": (re.search(r"Controller\s+([0-9A-F:]{17})", out) or [None, None])[1],
            "powered": g("Powered") == "yes", "discovering": g("Discovering") == "yes"}


def bt_info(mac):
    rc, out = run(["bluetoothctl", "info", mac], timeout=5)
    g = lambda k: (re.search(r"^\s*%s:\s*(.*)$" % k, out, re.M) or [None, None])[1]
    rssi = re.search(r"RSSI:.*?(-?\d+)\)?\s*$", out, re.M)
    uuids = re.findall(r"UUID:\s*(.+?)\s*\(", out)
    cls = g("Class")
    major_av = False
    try:
        major_av = cls is not None and ((int(cls, 16) >> 8) & 0x1F) == 0x04   # major class Audio/Video
    except ValueError:
        pass
    icon = g("Icon") or ""
    return {"mac": mac, "name": g("Name") or g("Alias") or mac, "icon": icon, "paired": g("Paired") == "yes",
            "trusted": g("Trusted") == "yes", "connected": g("Connected") == "yes",
            "rssi": int(rssi.group(1)) if rssi else None,
            "audio": icon.startswith("audio") or major_av or any(u.startswith("Audio Sink") for u in uuids)}


def bt_devices():
    rc, out = run(["bluetoothctl", "devices"], timeout=5)
    macs = re.findall(r"Device\s+([0-9A-F:]{17})", out)
    return [bt_info(m) for m in macs]


MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
BT_NOISE = re.compile(r"\r|\x08|\[[^\]\n]*\]> ")   # the prompt bluetoothctl redraws around each line


class BtShell:
    """One bluetoothctl session fed line by line, its answers read as they come. Since bluez 5.8x
    `bluetoothctl --timeout N command` always lasts N seconds: after a pairing the device was forgotten before the
    next command (not trusted, not connected, bluez drops it within seconds). Here a step ends as soon as its answer
    is read, and the search stays on while a device is paired (a device found by a search is forgotten 30 s after
    it)."""

    def __init__(self):
        self.p = subprocess.Popen(["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT)
        self.buf, self.last = "", ""

    def send(self, cmd):
        try:
            os.write(self.p.stdin.fileno(), (cmd + "\n").encode())
        except OSError:
            pass

    def wait(self, pats, secs):
        """The first of `pats` found in a line within `secs` seconds, else None. `last` keeps the last line read
        that is not the echo of a command."""
        end = time.time() + secs
        while True:
            while "\n" in self.buf:
                line, self.buf = self.buf.split("\n", 1)
                line = BT_NOISE.sub("", ANSI.sub("", line)).strip()
                if not line:
                    continue
                for q in pats:
                    if q in line and not line.startswith(("pair ", "trust ", "connect ", "disconnect ", "scan ")):
                        self.last = line
                        return q
            left = end - time.time()
            if left <= 0:
                return None
            r, _, _ = select.select([self.p.stdout], [], [], min(left, 0.5))
            if r:
                d = os.read(self.p.stdout.fileno(), 4096)
                if not d:
                    return None
                self.buf += d.decode(errors="replace")

    def ask(self, cmd, good, bad, secs):
        """Sends `cmd`: (True, line) on one of `good`, (False, line) on one of `bad`, (False, "no answer...")."""
        self.send(cmd)
        q = self.wait(tuple(good) + tuple(bad), secs)
        if q is None:
            return False, "no answer to '%s' in %d s" % (cmd.split()[0], secs)
        return q in good, self.last

    def close(self):
        self.send("quit")
        try:
            self.p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        for h in (self.p.stdin, self.p.stdout):
            try:
                h.close()
            except OSError:
                pass


def bt_shell(fn):
    """fn(shell) inside one bluetoothctl session, closed whatever happens."""
    try:
        sh = BtShell()
    except OSError as e:
        return False, "bluetoothctl: %s" % e
    try:
        sh.wait(("Agent registered",), 3)
        return fn(sh)
    finally:
        sh.close()


BT_GONE = ("not available",)


def bt_connect(mac, secs=20):
    return bt_shell(lambda sh: sh.ask("connect " + mac, ("Connection successful",),
                                      ("Failed to connect",) + BT_GONE, secs))


def job(label, fn):
    with LOCK:
        if JOB["busy"]:
            return 409, {"error": "busy: " + JOB["busy"]}
        JOB.update(busy=label, started=time.time())

    def work():
        try:
            ok, msg = fn()
        except Exception as e:
            ok, msg = False, "%s: %s" % (type(e).__name__, e)
        with LOCK:
            JOB.update(busy=None, last={"label": label, "ok": ok, "msg": msg, "t": time.time()})
        event(("✔ " if ok else "✘ ") + label + (": " + msg if msg else ""))
    threading.Thread(target=work, daemon=True).start()
    return 200, {"started": label}


def bt_scan(p):
    if night_running() and not p.get("force"):
        return 409, {"error": "a night is running: a Bluetooth scan shares the radio with the Wi-Fi access point",
                     "need_force": True}
    secs = max(5, min(30, int(p.get("seconds") or 15)))

    def fn():
        run(["bluetoothctl", "power", "on"], timeout=5)
        rc, out = run(["bluetoothctl", "--timeout", str(secs), "scan", "on"], timeout=secs + 10)
        n = len(set(re.findall(r"NEW\]\s+Device\s+([0-9A-F:]{17})", out)))
        return True, "%d device(s) seen in %d s" % (n, secs)
    return job("scan", fn)


def bt_action(p):
    mac, act = (p.get("mac") or "").upper(), p.get("action")
    if not MAC_RE.match(mac):
        return 400, {"error": "bad address"}
    if act == "prefer":
        pr = load_prefs()
        pr["bt_preferred"] = mac
        save_prefs(pr)
        return 200, {"ok": True}

    def pair():
        def talk(sh):
            # the search on: the device must be heard now (pairing mode), and bluez keeps it while the search lasts
            sh.send("scan on")
            heard = sh.wait(("Device " + mac,), 20)
            ok, msg = sh.ask("pair " + mac, ("Pairing successful", "AlreadyExists"), ("Failed to pair",) + BT_GONE, 40)
            if not ok:
                return False, ("pairing failed (is the device in pairing mode?): " + msg if heard else
                               "not heard in 20 s: put the device in pairing mode again")
            sh.ask("trust " + mac, ("trust succeeded",), ("Failed",) + BT_GONE, 8)
            sh.send("scan off")   # a search in progress disturbs the connection of the audio profiles
            sh.wait(("Discovery stopped", "Failed to stop"), 3)
            ok, msg = sh.ask("connect " + mac, ("Connection successful",), ("Failed to connect",) + BT_GONE, 25)
            return ok, ("paired and connected" if ok else "paired, not connected: " + msg)
        run(["bluetoothctl", "power", "on"], timeout=5)
        ok, msg = bt_shell(talk)   # the search ends with the session that asked for it
        info = bt_info(mac)
        pr = load_prefs()
        if info["paired"] and not pr.get("bt_preferred") and info["audio"]:   # reconnected by itself: never a keyboard
            pr["bt_preferred"] = mac
            save_prefs(pr)
        return ok and info["connected"], msg

    def disconnect():
        return bt_shell(lambda sh: sh.ask("disconnect " + mac, ("Successful disconnected", "Disconnection successful"),
                                          ("Failed to disconnect",) + BT_GONE, 10))

    def remove():
        rc, o = run(["bluetoothctl", "remove", mac], timeout=10)
        pr = load_prefs()
        if pr.get("bt_preferred") == mac:
            pr["bt_preferred"] = None
            save_prefs(pr)
        return "removed" in o.lower() or rc == 0, (o.strip().splitlines() or [""])[-1]

    fns = {"pair": pair, "connect": lambda: bt_connect(mac), "disconnect": disconnect, "remove": remove}
    if act not in fns:
        return 400, {"error": "unknown action"}
    if act == "disconnect":   # a deliberate disconnection must not be undone by the reconnection watcher
        with LOCK:
            RECON["paused_until"] = time.time() + 600
    if act == "connect":
        with LOCK:
            RECON["paused_until"] = 0
    return job("%s %s" % (act, bt_info(mac)["name"]), fns[act])


def make_test_wav():
    """400 ms of silence (wakes an A2DP link that went idle: without it a Bluetooth speaker loses the start of the
    sound), then three rising beeps."""
    if os.path.exists(TEST_WAV):
        return
    os.makedirs(STATE_DIR, exist_ok=True)
    r, fr = 48000, []
    def tone(f, d=0.12):
        n, fade = int(r * d), int(r * 0.005)
        for i in range(n):
            a = min(1.0, i / fade, (n - 1 - i) / fade)
            fr.append(0.5 * a * math.sin(2 * math.pi * f * i / r))
    def sil(d):
        fr.extend([0.0] * int(r * d))
    sil(0.4); tone(660); sil(0.18); tone(880); sil(0.18); tone(1100); sil(0.1)
    with wave.open(TEST_WAV + ".tmp", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(r)
        w.writeframes(b"".join(struct.pack("<h", int(x * 32767)) for x in fr))
    os.replace(TEST_WAV + ".tmp", TEST_WAV)


def audio_set(p):
    act = p.get("action")
    if act == "order":
        order = [k for k in p.get("order") or [] if k in KINDS]
        pr = load_prefs()
        pr["order"] = order + [k for k in KINDS if k not in order]
        if "auto_output" in p:
            pr["auto_output"] = bool(p["auto_output"])
        save_prefs(pr)
        enforce_output()
        return 200, {"ok": True}
    if act == "auto_reconnect":
        pr = load_prefs()
        pr["auto_reconnect"] = bool(p.get("on"))
        save_prefs(pr)
        return 200, {"ok": True}
    if act == "keep_awake":
        pr = load_prefs()
        if "on" in p:
            pr["keep_awake"] = bool(p["on"])
        if "minutes" in p:
            try:
                pr["keep_awake_min"] = max(0.5, min(60.0, float(p["minutes"])))
            except (TypeError, ValueError):
                return 400, {"error": "bad period"}
        save_prefs(pr)
        return 200, {"ok": True}
    try:
        sid = int(p.get("id"))
    except (TypeError, ValueError):
        return 400, {"error": "bad sink id"}
    if act == "default":
        rc, o = run(["wpctl", "set-default", str(sid)], timeout=5)
        return (200, {"ok": True}) if rc == 0 else (500, {"error": o.strip()})
    if act == "volume":
        v = max(0.0, min(1.0, float(p.get("volume") or 0)))
        rc, o = run(["wpctl", "set-volume", str(sid), "%.2f" % v], timeout=5)
        return (200, {"ok": True}) if rc == 0 else (500, {"error": o.strip()})
    if act == "test":
        make_test_wav()
        lst, _ = sinks()
        s = next((x for x in lst or [] if x["id"] == sid), None)
        if not s:
            return 404, {"error": "no such output"}
        subprocess.Popen(["pw-play", "--target", s["name"], TEST_WAV], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return 200, {"ok": True}
    return 400, {"error": "unknown action"}


keep_awake_state = lambda: {"last": None, "count": 0}   # replaced by campaign.py (the sound player sends the signal)


def keep_awake_period():
    """Seconds between two keep-awake signals; 0 = disabled."""
    pr = load_prefs()
    try:
        return float(pr.get("keep_awake_min") or 0) * 60 if pr.get("keep_awake") else 0
    except (TypeError, ValueError):
        return 0


def battery_output():
    """True when the default output is a Bluetooth speaker: the only kind that switches itself off when idle."""
    lst, _ = sinks()
    return any(s["default"] and s["kind"] == "bluetooth" for s in lst or [])


def enforce_output():
    """Automatic output: the first kind of the order that has a sink becomes the default sink."""
    pr = load_prefs()
    if not pr.get("auto_output"):
        return
    lst, _ = sinks()
    if not lst:
        return
    for k in pr["order"]:
        cand = [s for s in lst if s["kind"] == k]
        if k == "bluetooth" and pr.get("bt_preferred"):
            cand.sort(key=lambda s: (s.get("address") or "").upper() != pr["bt_preferred"])
        if cand:
            if not cand[0]["default"] and not any(s["default"] and s["kind"] == k for s in lst):
                rc, _ = run(["wpctl", "set-default", str(cand[0]["id"])], timeout=5)
                if rc == 0:
                    event("audio output → %s (%s)" % (cand[0]["desc"], k))
            return


def watcher():
    """Every 10 s: reconnect the preferred speaker (one try every 30 s at most, every 2 min after 10 failures in a
    row), then apply the output order. A dashboard restart, a closed RDP session (PipeWire restarts) or a speaker
    switched off and on again all end up here."""
    make_test_wav()
    while True:
        try:
            pr = load_prefs()
            mac = pr.get("bt_preferred")
            with LOCK:
                paused = RECON.get("paused_until", 0) > time.time() or JOB["busy"]
            wait = 30 if RECON["fails"] < 10 else 120
            if mac and pr.get("auto_reconnect") and not paused and time.time() - RECON["last_try"] >= wait:
                info = bt_info(mac)
                ad = bt_adapter()
                if info["paired"] and not info["connected"] and ad.get("powered") and not ad.get("discovering"):
                    RECON["last_try"] = time.time()
                    ok, msg = bt_connect(mac, 12)
                    if ok:
                        RECON["fails"] = 0
                        event("speaker %s reconnected" % info["name"])
                    else:
                        RECON["fails"] += 1
                        RECON["last_msg"] = msg
                elif info["connected"]:
                    RECON["fails"] = 0
            enforce_output()
        except Exception as e:
            print("machine watcher:", e, flush=True)
        time.sleep(10)


# ------------------------------------------------------------------------------------------------------------------ #
# Configuration checklist (read-only)
# ------------------------------------------------------------------------------------------------------------------ #

def install_step(*steps, here=None, home=None):
    """The command that puts a setting in place: the step(s) of the installer of this very copy of MeteorLink, to
    run in a terminal on the machine (it asks before each change, and calls sudo itself when a step needs it)."""
    here, home = here or HERE, home or HOME
    script = os.path.join(here, "install", "install.sh")
    if not os.path.exists(script):   # a copy without its installer: the command as the documentation gives it
        return "install/install.sh --profile campaign --only %s (from the folder of MeteorLink)" % ",".join(steps)
    if script.startswith(home + os.sep) and re.fullmatch(r"[A-Za-z0-9_./+-]+", script[len(home):]):
        script = "~" + script[len(home):]
    else:
        script = shlex.quote(script)
    return "%s --profile campaign --only %s" % (script, ",".join(steps))


def check_step(cmd):
    """The command that only looks at what a command of install_step() would put in place (--check: it changes
    nothing and prints the state of these steps); None for any other command."""
    return cmd.replace(" --profile ", " --check --profile ", 1) if cmd and "install.sh --profile " in cmd else None


def checks():
    c = []
    def add(name, ok, detail, fix=None, before=None, after=None):
        # fix: the command alone (the page copies it as it is); before / after: what to read around it
        c.append({"name": name, "ok": ok, "detail": detail, "fix": fix, "fix_check": check_step(fix), "fix_before": before, "fix_after": after})

    rc, o = run(["systemctl", "is-enabled", "sleep.target", "suspend.target", "hibernate.target", "hybrid-sleep.target"])
    st = o.split()
    add("Sleep disabled", st == ["masked"] * 4, "sleep/suspend/hibernate targets: " + " ".join(st),
        install_step("sleep-off"))
    add("Linger (user services at boot)", os.path.exists("/var/lib/systemd/linger/" + USER),
        "/var/lib/systemd/linger/" + USER, install_step("linger"))
    rc, o = run(["systemctl", "--user", "is-enabled", "meteorlink-campaign"])
    add("Dashboard service enabled", o.strip() == "enabled", "meteorlink-campaign: %s" % o.strip(),
        install_step("service"))
    rc, o = run(["chronyc", "-n", "tracking"], timeout=5)
    ref = (re.search(r"Reference ID\s*:\s*(.*)", o) or [None, o.strip()[:60]])[1]
    chosen = timesource.config()["mode"]
    on_gps = "(GPS)" in (ref or "")
    ok = on_gps if chosen == "gps" else (rc == 0 and not on_gps and "0.0.0.0" not in (ref or "")) if chosen == "internet" else False
    add("Clock on the chosen source", ok, "chosen: %s; chrony reference: %s" % ({"gps": "GPS", "internet": "Internet"}.get(chosen, chosen), ref),
        install_step("timesource"), before="choose the source in the section Chrony of this tab; if its buttons are refused:")
    if os.access("/etc/polkit-1/rules.d", os.R_OK):
        rules = [r for r in glob.glob("/etc/polkit-1/rules.d/*meteor-disks*")]
        ok, det = bool(rules), ", ".join(rules) or "no polkit rule"
    else:   # root:polkitd 750: the rule cannot be read (nor tested with pkcheck, which refuses details to users)
        try:
            with open("/proc/self/mounts") as f:
                media = [l.split()[1].replace("\\040", " ") for l in f if l.split()[1].startswith("/run/media/" + USER)]
        except OSError:
            media = []
        ok, det = None, "rule not readable without sudo; mounted now: " + (", ".join(media) or "none")
    add("Disk mounting without a desktop session", ok, det,
        install_step("polkit-disks"))
    desktop = has("gnome-shell")
    if not desktop and not has("pw-dump"):   # Ubuntu Server without the step audio: no sound, no Bluetooth, no indexer
        return c
    if desktop:   # the Bluetooth panel of GNOME; Campaign itself goes through BlueZ
        try:
            import grp
            g = grp.getgrgid(os.stat("/dev/rfkill").st_gid).gr_name
        except (OSError, KeyError):
            g = "?"
        add("Bluetooth panel in remote sessions (rfkill)", g == "plugdev", "/dev/rfkill group: " + g,
            install_step("rfkill-udev"))
    add("Bluetooth audio without a local seat", os.path.exists(WP_USER_CONF), WP_USER_CONF,
        install_step("bt-audio-user"))
    if desktop:
        rc, o = run(["journalctl", "--user", "-b", "-u", "wireplumber", "--no-pager", "-n", "300"], timeout=8)
        tail = o[o.rfind("Started wireplumber"):] if "Started wireplumber" in o else o
        grab = "RegisterProfile() failed" in tail
        add("Bluetooth audio not held by the login screen", not grab,
            "the login screen's WirePlumber holds the Bluetooth audio" if grab else "no profile conflict since WirePlumber started",
            install_step("audio-greeter"))
    rc, o = run(["id", "-nG"])
    aud = "audio" in o.split()
    add("Jack / HDMI usable (group audio)", aud, "groups: " + o.strip(),
        install_step(*(("audio-group", "audio-greeter") if desktop else ("audio-group",))), after="then reboot the machine (not during a night)")
    if not desktop:
        return c
    idx = indexer_status()
    add("File indexer disabled", not idx["enabled"], "localsearch-3: " + idx["unit_state"],
        install_step("indexer-off"), after="or the switch of the Indexer section above")
    return c


# ------------------------------------------------------------------------------------------------------------------ #
# Network: Wi-Fi access point and RDP server (read-only)
#
# Three layers, so that the parsers are tested on recorded outputs and the demo server reuses them:
#   parse_*()      text of one tool -> values, tolerant (unknown lines are skipped, a missing value is None);
#   net_gather(rn) runs the tools through rn(cmd) -> (rc, output) and returns the facts (cached a few seconds);
#   net_view()     facts + the address of the browser -> what the page shows (lines with a level, like checks()).
# A later step will change these settings (with an automatic rollback): the facts keep the identifiers it will need
# (interface, connection uuid), nothing here writes anything.
# ------------------------------------------------------------------------------------------------------------------ #

NET_TTL = 5.0
NET_CACHE = {"t": 0.0, "facts": None}
NET_LOCK = threading.Lock()   # one gathering at a time: several browsers polling do not multiply the subprocesses
NET_PATH = os.pathsep.join([os.environ.get("PATH", ""), "/usr/sbin", "/sbin", "/usr/bin", "/bin"])   # iw, ss live in sbin
RDP_PKG = "gnome-remote-desktop"
RDP_DEFAULT_PORT = 3389
SECRET_LINE = re.compile(r"user\s*name|password|credential|psk|secret", re.I)


def net_run(cmd, timeout=4):
    """A tool of the network section: found in PATH or sbin, C locale (the parsers read English), short timeout."""
    exe = shutil.which(cmd[0], path=NET_PATH)
    if not exe:
        return 127, "%s: not found" % cmd[0]
    return run([exe] + cmd[1:], timeout=timeout, env=dict(os.environ, LC_ALL="C", LANG="C"))


def first_line(out):
    """First line of a tool's message, for display; never a line that could carry a credential."""
    for l in (out or "").splitlines():
        if l.strip() and not SECRET_LINE.search(l):
            return l.strip()[:160]
    return ""


def tool_state(rc, out):
    return {"ok": rc == 0, "missing": rc == 127, "msg": None if rc == 0 else first_line(out) or "exit status %d" % rc}


def nm_split(line):
    """Fields of one line of `nmcli -t`: separated by ':', with ':' and '\\' inside a value escaped by a backslash."""
    out, cur, i = [], "", 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            cur += line[i + 1]
            i += 2
            continue
        if ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    out.append(cur)
    return out


def parse_nm_table(out, cols):
    """`nmcli -t -f A,B,C …` -> list of dicts; lines with fewer fields than asked are skipped."""
    res = []
    for l in (out or "").splitlines():
        f = nm_split(l.rstrip("\r"))
        if len(f) >= len(cols) and f[0].strip():
            res.append({c: f[i].strip() for i, c in enumerate(cols)})
    return res


def parse_nm_props(out):
    """`nmcli -t -f a.b,c.d connection show X` -> {"a.b": value}; '' and '--' (the non-terse empty) become None."""
    d = {}
    for l in (out or "").splitlines():
        f = nm_split(l.rstrip("\r"))
        if len(f) < 2 or not re.match(r"^[A-Za-z0-9_.\-\[\]]+$", f[0].strip()):
            continue
        v = ":".join(f[1:]).strip()
        d[f[0].strip().lower()] = None if v in ("", "--") else v
    return d


def wifi_band(freq, nm_band=None):
    if freq:
        return "2.4 GHz" if freq < 3000 else "5 GHz" if freq < 5925 else "6 GHz" if freq < 7200 else "%.0f GHz" % (freq / 1000)
    return {"bg": "2.4 GHz", "a": "5 GHz", "6ghz": "6 GHz"}.get((nm_band or "").lower())


def parse_iw_info(out):
    """`iw dev X info` (or one block of `iw dev`). The channel line is absent while the interface is down."""
    g = lambda rx: re.search(rx, out or "", re.M)
    num = lambda m, i=1: float(m.group(i)) if m else None
    ch = g(r"^\s*channel\s+(\d+)\s+\((\d+)\s*MHz\)(?:.*?width:\s*(\d+)\s*MHz)?")
    m_if, m_ad, m_ss, m_ty = g(r"^\s*Interface\s+(\S+)"), g(r"^\s*addr\s+([0-9A-Fa-f:]{17})"), g(r"^\s*ssid\s+(.+?)\s*$"), g(r"^\s*type\s+(.+?)\s*$")
    return {"iface": m_if.group(1) if m_if else None, "mac": m_ad.group(1).lower() if m_ad else None,
            "ssid": m_ss.group(1) if m_ss else None, "type": m_ty.group(1) if m_ty else None,
            "channel": int(ch.group(1)) if ch else None, "freq_mhz": int(ch.group(2)) if ch else None,
            "width_mhz": int(ch.group(3)) if ch and ch.group(3) else None,
            "txpower_dbm": num(g(r"^\s*txpower\s+(-?[\d.]+)\s*dBm"))}


def parse_iw_dev(out):
    """`iw dev` -> the network interfaces (the P2P device has no name: 'Unnamed/non-netdev interface')."""
    blocks = re.split(r"(?m)^(?=\s*Interface\s+\S)", out or "")
    return [d for d in (parse_iw_info(b) for b in blocks if re.match(r"\s*Interface\s", b)) if d["iface"]]


def parse_stations(out):
    """`iw dev X station dump` -> one dict per associated device. Signal is 'signal: -52 dBm' or '-52 [-52, -60] dBm'."""
    res = []
    for b in re.split(r"(?m)^(?=Station\s)", out or ""):
        m = re.match(r"Station\s+([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})", b)
        if not m:
            continue
        def g(key, rx=r"(-?[\d.]+)"):
            x = re.search(r"^\s*%s:\s*%s" % (key, rx), b, re.M)
            return float(x.group(1)) if x else None
        ints = lambda v: None if v is None else int(v)
        res.append({"mac": m.group(1).lower(), "signal_dbm": ints(g("signal")), "signal_avg_dbm": ints(g("signal avg")),
                    "tx_mbps": g("tx bitrate"), "rx_mbps": g("rx bitrate"), "connected_s": ints(g("connected time")),
                    "inactive_ms": ints(g("inactive time"))})
    return res


def parse_neigh(out):
    """`ip neigh show dev X` -> {ip: mac}; entries without a link address (FAILED, INCOMPLETE) are skipped."""
    d = {}
    for l in (out or "").splitlines():
        m = re.match(r"\s*(\S+)\s.*?\blladdr\s+([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5})\b", l)
        if m and "FAILED" not in l:
            d[m.group(1).lower()] = m.group(2).lower()
    return d


def parse_ip_addr(out):
    """`ip -o -4 addr show dev X` -> (address, prefix length) of the first IPv4 address, or (None, None)."""
    m = re.search(r"\binet\s+(\d+\.\d+\.\d+\.\d+)(?:/(\d+))?", out or "")
    return (m.group(1), int(m.group(2)) if m.group(2) else None) if m else (None, None)


def wifi_security(key_mgmt, proto=None):
    """NetworkManager key-mgmt -> (label, level). None = no security setting on the connection = open network."""
    km, pr = (key_mgmt or "").lower(), (proto or "").lower().replace(" ", "")
    if not km:
        return "open (no password)", "warn"
    if km == "wpa-psk":   # WPA2 unless the connection restricts the protocol to the first WPA
        return ("WPA (TKIP era, obsolete)", "warn") if pr == "wpa" else ("WPA2-Personal", "ok")
    known = {"sae": ("WPA3-Personal", "ok"), "wpa-eap": ("WPA2-Enterprise", "ok"), "wpa-eap-suite-b-192": ("WPA3-Enterprise", "ok"),
             "owe": ("Enhanced Open (OWE): encrypted, no password", "warn"), "none": ("WEP (obsolete)", "warn"),
             "ieee8021x": ("dynamic WEP (obsolete)", "warn")}
    return known.get(km, (km, "info"))


def wifi_gather(rn):
    w = {"tools": {}, "iface": None, "state": None, "connection": None, "uuid": None, "mode": None, "nm_mode": None,
         "ssid": None, "key_mgmt": None, "proto": None, "security": None, "security_level": None, "nm_band": None,
         "nm_channel": None, "band": None, "channel": None, "freq_mhz": None, "width_mhz": None, "txpower_dbm": None,
         "mac": None, "address": None, "prefix": None, "ipv4_method": None, "autoconnect": None, "stations": None, "neigh": {}}
    rc, o = rn(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"])
    w["tools"]["nmcli"] = tool_state(rc, o)
    dev = None
    if rc == 0:   # the Wi-Fi interface is found by its type; a connected one wins when the machine has several
        devs = [d for d in parse_nm_table(o, ["device", "type", "state", "connection"]) if d["type"] == "wifi"]
        devs.sort(key=lambda d: not d["state"].startswith("connected"))
        dev = devs[0] if devs else None
    if dev:
        w.update(iface=dev["device"], state=dev["state"], connection=dev["connection"] or None)
    else:   # without NetworkManager, iw still tells the interface, the network and the devices
        rc2, o2 = rn(["iw", "dev"])
        w["tools"]["iw"] = tool_state(rc2, o2)
        cand = parse_iw_dev(o2) if rc2 == 0 else []
        cand.sort(key=lambda d: d["type"] != "AP")
        if cand:
            w["iface"] = cand[0]["iface"]
    if not w["iface"]:
        return w
    if w["connection"]:
        rc, o = rn(["nmcli", "-t", "-f", "NAME,UUID,TYPE,DEVICE", "connection", "show", "--active"])
        act = [c for c in parse_nm_table(o, ["name", "uuid", "type", "device"]) if c["device"] == w["iface"]] if rc == 0 else []
        w["uuid"] = act[0]["uuid"] if act else None
        ref = w["uuid"] or w["connection"]
        # named fields only: the key (802-11-wireless-security.psk) is never asked for
        rc, o = rn(["nmcli", "-t", "-f", "connection.id,connection.autoconnect,802-11-wireless.mode,802-11-wireless.ssid,"
                    "802-11-wireless.band,802-11-wireless.channel,ipv4.method,ipv4.addresses", "connection", "show", ref])
        p = parse_nm_props(o) if rc == 0 else {}
        if rc != 0:
            w["tools"]["nmcli"] = tool_state(rc, o)
        w["nm_mode"] = p.get("802-11-wireless.mode")
        w["ssid"], w["nm_band"], w["ipv4_method"] = p.get("802-11-wireless.ssid"), p.get("802-11-wireless.band"), p.get("ipv4.method")
        try:
            w["nm_channel"] = int(p.get("802-11-wireless.channel") or 0)
        except ValueError:
            pass
        ac = (p.get("connection.autoconnect") or "").lower()
        w["autoconnect"] = True if ac in ("yes", "true") else False if ac in ("no", "false") else None
        w["address"], w["prefix"] = parse_ip_addr("inet " + (p.get("ipv4.addresses") or "").split(",")[0].strip())
        # asked apart: an open network has no security setting, and nmcli may then refuse the whole request
        rc, o = rn(["nmcli", "-t", "-f", "802-11-wireless-security.key-mgmt,802-11-wireless-security.proto", "connection", "show", ref])
        if rc == 0:
            s = parse_nm_props(o)
            w["key_mgmt"], w["proto"] = s.get("802-11-wireless-security.key-mgmt"), s.get("802-11-wireless-security.proto")
            w["security"], w["security_level"] = wifi_security(w["key_mgmt"], w["proto"])
    rc, o = rn(["iw", "dev", w["iface"], "info"])
    w["tools"]["iw"] = tool_state(rc, o)
    iw = parse_iw_info(o) if rc == 0 else {}
    for k in ("channel", "freq_mhz", "width_mhz", "txpower_dbm", "mac"):
        w[k] = iw.get(k)
    w["ssid"] = w["ssid"] or iw.get("ssid")
    w["band"] = wifi_band(w["freq_mhz"], w["nm_band"])
    ity = (iw.get("type") or "").lower()
    nm_mode = {"ap": "ap", "infrastructure": "client", "adhoc": "adhoc", "mesh": "mesh"}.get((w["nm_mode"] or "").lower())
    iw_mode = {"ap": "ap", "managed": "client", "ibss": "adhoc", "mesh point": "mesh"}.get(ity) if iw.get("ssid") or ity == "ap" else None
    connected = (w["state"] or "").startswith("connected") if w["state"] is not None else bool(iw_mode)
    w["mode"] = (nm_mode or iw_mode) if connected else "off"
    rc, o = rn(["ip", "-o", "-4", "addr", "show", "dev", w["iface"]])
    w["tools"]["ip"] = tool_state(rc, o)
    if rc == 0 and parse_ip_addr(o)[0]:   # the address really on the interface wins over the one of the profile
        w["address"], w["prefix"] = parse_ip_addr(o)
    if w["mode"] == "ap":   # in client mode the only "station" is the access point itself
        rc, o = rn(["iw", "dev", w["iface"], "station", "dump"])
        w["stations"] = parse_stations(o) if rc == 0 else None
        if rc != 0 and w["tools"]["iw"]["ok"]:
            w["tools"]["iw"] = tool_state(rc, o)
        rc, o = rn(["ip", "neigh", "show", "dev", w["iface"]])
        w["neigh"] = parse_neigh(o) if rc == 0 else {}
    return w


# ---- every network interface: its role, its address, its link, the devices it serves; Internet and <name>.local ----
USB_TETHER_DRIVERS = ("rndis_host", "cdc_ether", "cdc_ncm", "ipheth", "cdc_mbim", "qmi_wwan")   # a phone shared by USB
NET_SKIP_TYPES = ("loopback", "wifi-p2p", "bridge", "tun", "dummy", "veth")


def parse_ip_addrs(out):
    """`ip -o -4 addr show` -> {interface: (address, prefix length)} (the first IPv4 address of each)."""
    d = {}
    for l in (out or "").splitlines():
        m = re.match(r"\s*\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)", l)
        if m and m.group(1) not in d:
            d[m.group(1)] = (m.group(2), int(m.group(3)))
    return d


def parse_ip_links(out):
    """`ip -o link show` -> {interface: {"carrier": bool, "up": bool, "mac": ...}} (NO-CARRIER: no cable, or nothing at
    the other end)."""
    d = {}
    for l in (out or "").splitlines():
        m = re.match(r"\s*\d+:\s+([^:@\s]+)(?:@\S+)?:\s+<([^>]*)>", l)
        if not m:
            continue
        flags = m.group(2).split(",")
        mac = re.search(r"link/ether\s+([0-9a-f:]{17})", l)
        d[m.group(1)] = {"carrier": "NO-CARRIER" not in flags and "LOWER_UP" in flags, "up": "UP" in flags,
                         "mac": mac.group(1) if mac else None}
    return d


def parse_routes(out):
    """`ip -4 route show default` -> [{"dev", "via", "metric"}], the one in use first (lowest metric)."""
    res = []
    for l in (out or "").splitlines():
        m = re.match(r"\s*default\s+(?:via\s+(\S+)\s+)?dev\s+(\S+)", l)
        if not m:
            continue
        me = re.search(r"\bmetric\s+(\d+)", l)
        r = {"dev": m.group(2), "via": m.group(1), "metric": int(me.group(1)) if me else 0}
        if r not in res:
            res.append(r)
    return sorted(res, key=lambda r: r["metric"])


def parse_avahi_conf(out):
    """avahi-daemon.conf -> the interfaces <name>.local is limited to (None: every interface), and those left out."""
    allow = deny = None
    sec = None
    for l in (out or "").splitlines():
        l = l.split("#")[0].strip()
        m = re.match(r"^\[(\S+)\]$", l)
        if m:
            sec = m.group(1).lower()
            continue
        m = re.match(r"^(allow|deny)-interfaces\s*=\s*(.*)$", l)
        if m and sec == "server":
            v = [x.strip() for x in m.group(2).split(",") if x.strip()]
            if m.group(1) == "allow":
                allow = v
            else:
                deny = v
    return allow, deny


def ifaces_gather(rn):
    """The facts of every network interface (not the loopback, not the P2P device of the Wi-Fi), of the default
    routes, of the connectivity NetworkManager found, and of Avahi (<name>.local)."""
    f = {"devices": [], "conns": {}, "addrs": {}, "links": {}, "routes": [], "connectivity": None, "speed": {},
         "driver": {}, "neigh": {}, "hostname": None, "avahi": None, "avahi_allow": None, "avahi_deny": None, "tools": {}}
    rc, o = rn(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"])
    f["tools"]["nmcli"] = tool_state(rc, o)
    devs = [d for d in parse_nm_table(o, ["device", "type", "state", "connection"]) if d["type"] not in NET_SKIP_TYPES] if rc == 0 else []
    rc, o = rn(["ip", "-o", "link", "show"])
    f["tools"]["ip"] = tool_state(rc, o)
    f["links"] = parse_ip_links(o) if rc == 0 else {}
    if not devs:   # without NetworkManager: the interfaces of ip, their kind unknown
        devs = [{"device": n, "type": "wifi" if os.path.isdir("/sys/class/net/%s/wireless" % n) else "ethernet", "state": "", "connection": ""}
                for n in f["links"] if n != "lo"]
    f["devices"] = devs
    rc, o = rn(["nmcli", "-t", "-f", "NAME,UUID,TYPE,DEVICE", "connection", "show", "--active"])
    act = {c["device"]: c for c in parse_nm_table(o, ["name", "uuid", "type", "device"]) if c["type"] != "vpn"} if rc == 0 else {}   # a VPN names its parent device
    for d in devs:
        a = act.get(d["device"])
        if not a:
            continue
        # named fields only, never a secret
        rc, o = rn(["nmcli", "-t", "-f", "connection.id,connection.type,connection.autoconnect,connection.autoconnect-priority,"
                    "ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns", "connection", "show", a["uuid"]])
        f["conns"][d["device"]] = dict(parse_nm_props(o), uuid=a["uuid"]) if rc == 0 else {"uuid": a["uuid"]}
    rc, o = rn(["ip", "-o", "-4", "addr", "show"])
    f["addrs"] = parse_ip_addrs(o) if rc == 0 else {}
    rc, o = rn(["ip", "-4", "route", "show", "default"])
    f["routes"] = parse_routes(o) if rc == 0 else []
    rc, o = rn(["nmcli", "-t", "networking", "connectivity"])
    f["connectivity"] = o.strip().lower() if rc == 0 and o.strip() else None
    for d in devs:
        n = d["device"]
        rc, o = rn(["cat", "/sys/class/net/%s/speed" % n])
        try:
            f["speed"][n] = int(o.strip()) if rc == 0 and int(o.strip()) > 0 else None
        except ValueError:
            f["speed"][n] = None
        rc, o = rn(["readlink", "-f", "/sys/class/net/%s/device/driver" % n])
        f["driver"][n] = os.path.basename(o.strip()) if rc == 0 and o.strip() else None
        c = f["conns"].get(n) or {}
        if (c.get("ipv4.method") or "").lower() == "shared" and d["type"] != "wifi":   # an Ethernet that serves: its devices
            rc, o = rn(["ip", "neigh", "show", "dev", n])
            f["neigh"][n] = parse_neigh(o) if rc == 0 else None
    rc, o = rn(["hostname"])
    f["hostname"] = o.strip().split(".")[0] if rc == 0 and o.strip() else None
    rc, o = rn(["systemctl", "is-active", "avahi-daemon.service"])
    f["avahi"] = None if rc in (124, 127) else o.strip().splitlines()[0] if o.strip() else "unknown"
    rc, o = rn(["cat", "/etc/avahi/avahi-daemon.conf"])
    if rc == 0:
        f["avahi_allow"], f["avahi_deny"] = parse_avahi_conf(o)
    return f


def iface_kind(dev, driver):
    if dev["type"] == "wifi":
        return "wifi"
    if driver in USB_TETHER_DRIVERS:
        return "usb"
    if dev["type"] in ("ethernet", "802-3-ethernet"):
        return "ethernet"
    if dev["type"] in ("gsm", "cdma", "modem"):
        return "usb"
    return "other"


def ifaces_view(f, w, client_dev=None, client_ip=None):
    """The interfaces as the page lists them, the source of Internet and where <name>.local is announced.
    w: the Wi-Fi of net_view (its mode, network, devices), client_dev / client_ip: the interface and the address the
    browser comes through / from."""
    routes = f["routes"]
    inet_dev = routes[0]["dev"] if routes else None
    allow, deny = f["avahi_allow"], f["avahi_deny"]
    avahi_up = f["avahi"] == "active"
    res = []
    order = {"ethernet": 0, "wifi": 1, "usb": 2, "other": 3}
    for d in f["devices"]:
        n = d["device"]
        kind = iface_kind(d, f["driver"].get(n))
        c = f["conns"].get(n) or {}
        link = f["links"].get(n) or {}
        addr = f["addrs"].get(n)
        meth = (c.get("ipv4.method") or "").lower()
        st = (d["state"] or "").lower()
        connected = st.startswith("connected") or (not d["state"] and bool(addr))
        if kind == "wifi" and w.get("iface") == n and w.get("mode") == "ap":
            role, text = "ap", "access point “%s”" % (w.get("ssid") or "?")
        elif kind == "wifi" and connected:
            role, text = "client", "client of “%s”" % (w.get("ssid") or c.get("connection.id") or "?")
        elif not connected:
            role = "unplugged" if kind == "ethernet" and link and not link.get("carrier") else "off"
            text = "no cable (or nothing at the other end)" if role == "unplugged" else \
                "unavailable" if st == "unavailable" else "not connected" if kind != "wifi" else "off"
        elif meth == "shared":
            role, text = "server", "serves the network: DHCP server and Internet shared (NAT)"
        elif meth == "manual":
            role, text = "client", "client, fixed address"
        else:
            role, text = "client", "client, address given by the network (DHCP)"
        # the devices it serves: the Wi-Fi stations of the access point, the neighbours of an Ethernet that serves
        devices = None
        if role == "ap":
            devices = [{"mac": s["mac"], "ip": s.get("ip"), "you": s.get("you", False),
                        "detail": "%s dBm" % s["signal_dbm"] if s.get("signal_dbm") is not None else None} for s in (w.get("stations") or [])] \
                if w.get("stations") is not None else None
        elif role == "server":
            nb = f["neigh"].get(n)
            devices = None if nb is None else [{"mac": mac, "ip": ip, "you": ip == client_ip, "detail": None}
                                               for ip, mac in sorted(nb.items()) if ":" not in ip]
        if kind == "wifi":
            spd = "%s, channel %s, %s MHz" % (w.get("band") or "?", w.get("channel"), w.get("width_mhz")) if w.get("channel") and w.get("iface") == n else None
        else:
            sp = f["speed"].get(n)
            spd = (("%d Gb/s" % (sp // 1000)) if sp and sp >= 1000 and sp % 1000 == 0 else "%d Mb/s" % sp) if sp else None
            if not spd and connected and link and not link.get("carrier"):   # a port that serves stays up without its cable
                spd = "no cable"
        if not avahi_up:
            mdns = False
        else:
            mdns = (allow is None or n in allow) and not (deny and n in deny)
        prio = c.get("connection.autoconnect-priority")
        res.append({"iface": n, "kind": kind, "label": {"wifi": "Wi-Fi", "ethernet": "Ethernet", "usb": "USB (phone)", "other": d["type"]}[kind],
                    "role": role, "role_text": text, "connection": c.get("connection.id") or (d["connection"] or None),
                    "method": meth or None, "address": addr[0] if addr else None, "prefix": addr[1] if addr else None,
                    "gateway": next((r["via"] for r in routes if r["dev"] == n), None), "link": spd,
                    "dns": (c.get("ipv4.dns") or None) if meth == "manual" else None,
                    "mac": link.get("mac") or (w.get("mac") if kind == "wifi" else None),
                    "priority": int(prio) if prio and re.match(r"^-?\d+$", prio) else None,
                    "internet": n == inet_dev, "mdns": mdns, "devices": devices, "you": n == client_dev,
                    "driver": f["driver"].get(n)})
    res.sort(key=lambda x: (order[x["kind"]], x["iface"]))
    conn = f["connectivity"]
    if not routes:
        inet = {"level": "warn", "iface": None, "text": "no Internet: no interface gives a way out (no default route)"}
    else:
        i = next((x for x in res if x["iface"] == inet_dev), None)
        what = "%s %s" % (i["label"], inet_dev) if i else inet_dev
        lvl = {"full": "ok", "limited": "warn", "portal": "warn", "none": "warn"}.get(conn, "info")
        inet = {"level": lvl, "iface": inet_dev, "via": routes[0]["via"],
                "text": "through %s%s" % (what, " (router %s)" % routes[0]["via"] if routes[0]["via"] else "") +
                ({"full": ": Internet answers", "limited": ": the network answers but not Internet",
                  "portal": ": a login page of the network (captive portal) is in the way", "none": ": nothing answers"}.get(conn, ""))}
    inet["connectivity"] = conn
    inet["others"] = [r["dev"] for r in routes[1:]]
    name = f["hostname"]
    mdns = {"name": "%s.local" % name if name else None, "running": f["avahi"],
            "everywhere": avahi_up and allow is None and not deny,
            "ifaces": [x["iface"] for x in res if x["mdns"]]}
    return {"ifaces": res, "internet": inet, "mdns": mdns, "tools": f["tools"]}


def parse_grdctl(out):
    """`grdctl status` -> {section: {key: value}}, keys in lower case. The values of the Username and Password lines
    are dropped here: only 'empty or not' is kept (grdctl prints '(empty)' or '(hidden)' without --show-credentials)."""
    secs, cur = {}, None
    for l in (out or "").splitlines():
        if not l.strip():
            continue
        m = re.match(r"^(\S[^:]*):\s*$", l)
        if m:
            cur = secs.setdefault(m.group(1).strip().lower(), {})
            continue
        m = re.match(r"^\s+([^:]+):\s*(.*)$", l)
        if m and cur is not None:
            k, v = m.group(1).strip().lower(), m.group(2).strip()
            cur[k] = ("set" if v and v.lower() != "(empty)" else "empty") if SECRET_LINE.search(k) else v
    return secs


def parse_ss(out):
    """`ss -H -ltnp` -> [{"addr", "port", "process"}]. The process is only given for the sockets of the same user."""
    res = []
    for l in (out or "").splitlines():
        if "LISTEN" not in l:
            continue
        loc = next((m for m in (re.match(r"^(.*):(\d+)$", t) for t in l.split()[1:]) if m), None)
        if not loc:
            continue
        pr = re.search(r'users:\(\("([^"]+)"', l)
        res.append({"addr": loc.group(1), "port": int(loc.group(2)), "process": pr.group(1) if pr else None})
    return res


def rdp_gather(rn):
    r = {"installed": False, "version": None, "tools": {}, "status_ok": None, "enabled": None, "port": None, "auth": None,
         "view_only": None, "negotiate_port": None, "tls_cert": None, "tls_fingerprint": None, "credentials_set": None,
         "user_unit": None, "headless_unit": None, "system_unit": None, "system_enabled": None, "listeners": None}
    rc, o = rn(["grdctl", "status"])   # never --show-credentials
    r["tools"]["grdctl"] = tool_state(rc, o)
    yes = lambda v: None if v is None else v.strip().lower() in ("yes", "true", "enabled")
    if rc != 127:
        r["installed"] = True
        sec = parse_grdctl(o) if rc == 0 else {}
        rdp = sec.get("rdp")
        r["status_ok"] = rdp is not None
        if rdp is not None:
            r["enabled"], r["view_only"], r["negotiate_port"] = yes(rdp.get("status")), yes(rdp.get("view-only")), yes(rdp.get("negotiate port"))
            try:
                r["port"] = int(rdp.get("port") or 0) or None
            except ValueError:
                pass
            r["auth"], r["tls_cert"], r["tls_fingerprint"] = rdp.get("authentication methods") or None, rdp.get("tls certificate") or None, rdp.get("tls fingerprint") or None
            if "username" in rdp or "password" in rdp:
                r["credentials_set"] = rdp.get("username") == "set" and rdp.get("password") == "set"
        rc, o = rn(["dpkg-query", "-W", "-f=${Version}", RDP_PKG])
        r["version"] = first_line(o) if rc == 0 and re.match(r"^[\w.:~+\-]+$", o.strip()) else None
    unit = lambda *a: (lambda rc, o: None if rc in (124, 127) else (o.strip().splitlines() or ["unknown"])[0].strip())(*rn(["systemctl"] + list(a)))
    r["user_unit"] = unit("--user", "is-active", "gnome-remote-desktop.service")
    r["headless_unit"] = unit("--user", "is-active", "gnome-remote-desktop-headless.service")
    r["system_unit"] = unit("is-active", "gnome-remote-desktop.service")
    r["system_enabled"] = unit("is-enabled", "gnome-remote-desktop.service")
    rc, o = rn(["ss", "-H", "-ltnp"])
    r["tools"]["ss"] = tool_state(rc, o)
    r["listeners"] = parse_ss(o) if rc == 0 else None
    return r


def net_gather(rn=net_run):
    return {"t": time.time(), "wifi": wifi_gather(rn), "rdp": rdp_gather(rn), "ifaces": ifaces_gather(rn)}


def client_iface(rn, client):
    """The interface a browser at this address is reached through (ip route get), None for the machine itself."""
    cip = norm_ip(client)
    try:
        ca = ipaddress.ip_address(cip) if cip else None
    except ValueError:
        return None
    if ca is None or ca.is_loopback or ca.version != 4:
        return None
    rc, o = rn(["ip", "-4", "route", "get", cip])
    m = re.search(r"\bdev\s+(\S+)", o or "") if rc == 0 else None
    return m.group(1) if m and m.group(1) != "lo" else None


def norm_ip(a):
    a = (a or "").strip().lower().split("%")[0]
    return a[7:] if a.startswith("::ffff:") else a


def net_view(facts, client=None, host=None, client_dev=None):
    """What the page shows. client = address of the browser (to tell 'you are on this Wi-Fi' and mark its line),
    host = the name the browser used to reach the dashboard (address to give to an RDP client when Wi-Fi has none)."""
    w, r = dict(facts["wifi"]), dict(facts["rdp"])
    neigh = w.pop("neigh", {}) or {}
    cip = norm_ip(client)
    you = {"address": cip or None, "local": False, "via_wifi": False, "mac": None}
    try:
        ca = ipaddress.ip_address(cip) if cip else None
    except ValueError:
        ca = None
    if ca is not None:
        you["local"] = ca.is_loopback or cip == w["address"]
        try:
            net = ipaddress.ip_network("%s/%s" % (w["address"], w["prefix"] or 24), strict=False) if w["address"] else None
        except ValueError:
            net = None
        you["mac"] = None if you["local"] else neigh.get(cip)
        you["via_wifi"] = not you["local"] and bool((net and ca.version == 4 and ca in net) or you["mac"])
    ip_of = {}
    for ip, mac in neigh.items():   # an IPv4 address is more useful to read than a link-local IPv6 one
        if mac not in ip_of or (":" in ip_of[mac] and ":" not in ip):
            ip_of[mac] = ip
    sts = None if w["stations"] is None else [dict(s, ip=ip_of.get(s["mac"]), you=bool(you["mac"]) and s["mac"] == you["mac"])
                                              for s in w["stations"]]
    w["stations"] = sts

    def rows_of():
        c = []
        def add(key, name, level, value, detail=None, cmd=None):
            c.append({"key": key, "name": name, "level": level, "value": value, "detail": detail, "cmd": cmd, "cmd_check": check_step(cmd)})
        return c, add

    # ---- Wi-Fi ----
    c, add = rows_of()
    t = w["tools"]
    nm = t.get("nmcli") or {}
    if nm.get("missing"):
        add("nmcli", "NetworkManager", "warn", "nmcli is not installed", "the access point cannot be described without it",
            "sudo apt install network-manager")
    elif nm and not nm.get("ok"):
        add("nmcli", "NetworkManager", "warn", "nmcli does not answer", nm.get("msg"), "systemctl status NetworkManager")
    iwt = t.get("iw") or {}
    if iwt.get("missing"):
        add("iw", "iw", "warn", "iw is not installed", "the actual channel and the connected devices cannot be read", install_step("packages"))
    elif iwt and not iwt.get("ok"):
        add("iw", "iw", "warn", "iw does not answer", iwt.get("msg"))
    if (t.get("ip") or {}).get("missing"):
        add("ip", "ip", "warn", "ip is not installed", "the address of the machine on this network cannot be read", install_step("packages"))
    mode_lbl = {"ap": "access point", "client": "client of another network", "off": "off", "adhoc": "ad hoc", "mesh": "mesh"}
    if not w["iface"]:
        if nm.get("ok") or iwt.get("ok"):
            add("iface", "Interface", "warn", "no Wi-Fi interface", "no device of type wifi is known to the system")
    else:
        add("iface", "Interface", "ok" if w["mode"] not in (None, "off") else "info", w["iface"],
            ", ".join(x for x in [w["state"], w["connection"] and "connection “%s”" % w["connection"], w["mac"]] if x) or None)
        add("mode", "Mode", "ok" if w["mode"] == "ap" else "warn" if w["mode"] in ("client", "off") else "info",
            mode_lbl.get(w["mode"], "unknown"),
            "the machine is the network: the devices connect to it" if w["mode"] == "ap" else
            "the machine is connected to an existing network and is reached through it" if w["mode"] == "client" else
            "no Wi-Fi connection is active: nothing can reach the dashboard by Wi-Fi" if w["mode"] == "off" else None)
        if w["mode"] != "off" and (w["connection"] or w["ssid"]):
            add("ssid", "Network name (SSID)", "ok" if w["ssid"] else "info", w["ssid"] or "unknown")
            if w["security"]:
                add("security", "Security", w["security_level"], w["security"],
                    "key-mgmt %s; the password is neither read nor shown" % w["key_mgmt"] if w["key_mgmt"] else "anyone in range can connect")
            elif nm.get("ok"):
                add("security", "Security", "info", "unknown", "NetworkManager did not give the security setting of this connection")
            if w["channel"]:
                add("channel", "Band and channel", "ok", "%s, channel %d (%d MHz)" % (w["band"] or "?", w["channel"], w["freq_mhz"]),
                    ", ".join(x for x in [w["width_mhz"] and "%d MHz wide" % w["width_mhz"],
                                          w["txpower_dbm"] is not None and "%.0f dBm" % w["txpower_dbm"],
                                          "chosen automatically (no channel set in NetworkManager)" if w["nm_channel"] == 0 and w["uuid"] else
                                          w["nm_channel"] and "set in NetworkManager"] if x) or None)
            else:
                add("channel", "Band and channel", "info", w["band"] or "unknown",
                    "channel %d set in NetworkManager" % w["nm_channel"] if w["nm_channel"] else "the actual channel is given by iw")
            add("address", "Address of the machine", "ok" if w["address"] else "warn",
                ("%s/%s" % (w["address"], w["prefix"]) if w["prefix"] else w["address"]) if w["address"] else "none",
                {"shared": "the machine gives the addresses to the devices (method shared)", "auto": "given by the network (DHCP)",
                 "manual": "fixed address"}.get(w["ipv4_method"] or "", w["ipv4_method"] and "method " + w["ipv4_method"]))
            if w["autoconnect"] is not None:
                add("autoconnect", "Started at boot", "ok" if w["autoconnect"] else "warn", "yes" if w["autoconnect"] else "no",
                    "autoconnect of the connection “%s”" % w["connection"] if w["autoconnect"] else
                    "after a reboot this network does not come back: nobody could reach the dashboard",
                    None if w["autoconnect"] else "sudo nmcli connection modify %s connection.autoconnect yes" % shlex.quote(w["uuid"] or w["connection"] or "<connection>"))
        if w["mode"] == "ap":
            add("stations", "Devices connected", "info" if sts is None else "ok", "unknown" if sts is None else str(len(sts)),
                "iw did not give the list" if sts is None else None)
    if you["via_wifi"]:
        add("you", "This page", "info", "reached through this Wi-Fi", "your address: %s%s" % (cip, "" if you["mac"] else " (not matched to a device of the list)"))
    elif you["local"]:
        add("you", "This page", "info", "opened on the machine itself", None)
    elif cip and w["iface"]:
        add("you", "This page", "info", "not reached through this Wi-Fi", "your address: %s" % cip)
    w["rows"], w["you"] = c, you

    # ---- RDP ----
    c, add = rows_of()
    port = r["port"] or RDP_DEFAULT_PORT
    ls = r["listeners"]
    hit = None if ls is None else [l for l in ls if l["port"] == port]
    listening = None if hit is None else bool(hit)
    sys_up, user_up, head_up = r["system_unit"] == "active", r["user_unit"] == "active", r["headless_unit"] == "active"
    host = (host or "").strip()
    hname = re.sub(r":\d+$", "", host).strip("[]")
    addr = w["address"] or (hname if hname and hname not in ("localhost", "127.0.0.1", "::1") else None)
    connect = "%s:%d" % ("[%s]" % addr if ":" in addr else addr, port) if addr else None
    set_cred = "grdctl rdp set-credentials <username> <password>"
    if not r["installed"]:
        summary = {"level": "info", "text": "GNOME Remote Desktop is not installed: no RDP server on this machine."}
        add("installed", "GNOME Remote Desktop", "info", "GNOME Remote Desktop is not installed", "package " + RDP_PKG, install_step("rdp"))
        if listening:
            add("port", "Port %d" % port, "info", "listening", "another RDP server answers on this port")
    else:
        add("installed", "GNOME Remote Desktop", "ok", "installed" + (", version " + r["version"] if r["version"] else ""), None)
        add("system", "Remote login (system service)", "ok" if sys_up else "info",
            (r["system_unit"] or "unknown") + (", %s at boot" % r["system_enabled"] if r["system_enabled"] in ("enabled", "disabled") else ""),
            "the login screen over RDP, with no session open on the machine; its settings and credentials are not readable from here",
            "grdctl --system status")
        if not r["status_ok"]:
            add("user", "Session sharing (user level)", "info", "status not readable", (r["tools"].get("grdctl") or {}).get("msg") or
                "grdctl status gave no RDP section", "grdctl status")
        else:
            st = "enabled" if r["enabled"] else "disabled" if r["enabled"] is False else "unknown"
            add("user", "Session sharing (user level)", "ok" if user_up and r["enabled"] else "info",
                "%s, service %s" % (st, r["user_unit"] or "unknown"),
                ", ".join(x for x in ["shares the session already open on the machine", "port %d" % port,
                                      r["negotiate_port"] and "next free port if taken",
                                      "view only" if r["view_only"] else "control allowed" if r["view_only"] is False else None,
                                      r["auth"] and "authentication: " + r["auth"]] if x))
            if head_up:
                add("headless", "Headless session (user level)", "ok", "service active", "a session without screen, opened by the RDP connection",
                    "grdctl --headless status")
            cs = r["credentials_set"]
            add("credentials", "Credentials (user level)", "info" if cs is None else "ok" if cs else "warn" if user_up else "info",
                "unknown" if cs is None else "set" if cs else "not set",
                "as reported by grdctl; never read nor shown here" if cs else
                "nobody can open the shared session over RDP" + ("" if user_up else " (not in use: its service is not running)") if cs is False else None,
                None if cs else set_cred)
        expect = sys_up or user_up or head_up
        add("port", "Port %d" % port, "info" if listening is None else "ok" if listening else "warn" if expect else "info",
            "unknown" if listening is None else "listening" if listening else "not listening",
            ((r["tools"].get("ss") or {}).get("msg") or "ss gave no answer") if listening is None else
            ", ".join(sorted(set("%s:%d" % (l["addr"], l["port"]) + (" (%s)" % l["process"] if l["process"] else "") for l in hit))) if listening else
            "a service is active but nothing answers on its port" if expect else "no RDP service is running",
            None if listening is not False else "ss -ltn | grep %d" % port)
        if connect:
            add("connect", "To connect", "ok" if listening else "info", connect,
                "address to give to the RDP client (Remmina, Microsoft Remote Desktop, xfreerdp)" + ("" if listening else "; nothing answers there now"))
        if r["tls_fingerprint"]:
            add("fingerprint", "TLS fingerprint (user level)", "info", r["tls_fingerprint"],
                "to compare with the certificate warning of the RDP client" +
                ("; the remote login service has its own certificate, given by the command" if sys_up else ""), "grdctl --system status" if sys_up else None)
        add("set", "Change the credentials", "info", "by hand, in a terminal on the machine", "user level, then system level (remote login); never done by the dashboard",
            set_cred + "\ngrdctl --system rdp set-credentials <username> <password>")
        if sys_up and listening:
            summary = {"level": "ok", "text": "Remote login is up: the system service answers on port %d (login screen, no session needs to be open on the machine)."
                       " Its credentials are those of the system level." % port +
                       (" Session sharing of the user is configured but not running." if r["enabled"] and not user_up else "")}
        elif (user_up or head_up) and listening:
            summary = {"level": "ok" if r["credentials_set"] is not False else "warn",
                       "text": ("Session sharing" if user_up else "The headless session") + " is up on port %d" % port +
                       (": the open session can be reached." if r["credentials_set"] is not False else
                        ", but no credentials are set: nobody can log in.")}
        elif expect and listening is False:
            summary = {"level": "warn", "text": "A GNOME Remote Desktop service is active but nothing listens on port %d: RDP clients cannot connect." % port}
        elif expect:
            summary = {"level": "info", "text": "A GNOME Remote Desktop service is active; whether port %d answers could not be checked." % port}
        elif listening:
            summary = {"level": "info", "text": "Something listens on port %d, but no GNOME Remote Desktop service is active." % port}
        else:
            summary = {"level": "warn", "text": "No RDP server is running: the machine cannot be reached by remote desktop."}
    r.update(rows=c, summary=summary, listening=listening, connect=connect, effective_port=port,
             listeners=None if ls is None else [l for l in ls if l["port"] == port or (l["process"] or "").startswith("gnome-remote")])
    net = ifaces_view(facts["ifaces"], w, client_dev, cip) if facts.get("ifaces") else None
    if net is not None:
        net["you"] = {"address": cip or None, "local": you["local"], "iface": client_dev,
                      "via": next((x["label"] + " " + x["iface"] for x in net["ifaces"] if x["iface"] == client_dev), None)}
    return {"t": facts["t"], "wifi": w, "rdp": r, "net": net}


def net_status(client=None, host=None):
    """GET /api/machine/net. The tools run at most once every NET_TTL seconds, whatever the number of browsers."""
    try:
        with NET_LOCK:
            if NET_CACHE["facts"] is None or time.time() - NET_CACHE["t"] > NET_TTL:
                NET_CACHE.update(facts=net_gather(), t=time.time())
            facts = NET_CACHE["facts"]
        return net_view(facts, client, host, client_iface(net_run, client))
    except Exception as e:   # a parser surprised by a tool must not take the page down
        return {"error": "%s: %s" % (type(e).__name__, e)}


def status():
    try:
        lst, default = sinks()
    except Exception:
        lst, default = None, None
    with LOCK:
        jb = dict(JOB)
        ev = list(RECON["events"])
        rec = {"fails": RECON["fails"], "last_msg": RECON["last_msg"],
               "paused": RECON.get("paused_until", 0) > time.time()}
    return {"desktop": has("gnome-shell"), "audio": has("pw-dump"), "bluetooth": has("bluetoothctl"), "indexer": indexer_status(), "sinks": lst, "default_sink": default, "adapter": bt_adapter(),
            "devices": bt_devices(), "prefs": load_prefs(), "job": jb, "events": ev, "reconnect": rec,
            "night_running": night_running(), "keep_awake": keep_awake_state()}


def start():
    threading.Thread(target=watcher, daemon=True).start()
