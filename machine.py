"""Machine tab: meteor's own settings that the dashboard can change without sudo.

- GNOME file indexer (localsearch-3): status, enable / disable (masked user units + autostart override), flush cache.
- Audio output of meteor: PipeWire sinks (Bluetooth, jack, HDMI), default sink, volume, test sound, output order
  with automatic fallback; Bluetooth speakers: scan, pair, connect, disconnect, forget, preferred speaker with
  automatic reconnection (a closed RDP session restarts PipeWire and drops the speaker).
- Configuration checklist: the settings of config_machine_meteor.md, checked read-only; what needs sudo is shown as
  a command for the operator, never run.

Every function here returns quickly and never raises into the HTTP handler; slow Bluetooth actions run in one
background job at a time. Nothing here touches the acquisition or FMDT.
"""
import glob
import json
import math
import os
import re
import shutil
import struct
import subprocess
import threading
import time
import wave

STATE_DIR = os.path.expanduser("~/.local/state/meteor_dashboard")
PREFS_FILE = os.path.join(STATE_DIR, "machine.json")
TEST_WAV = os.path.join(STATE_DIR, "machine_test.wav")
USER = os.environ.get("USER") or os.environ.get("LOGNAME") or "cassagnea"
HOME = os.path.expanduser("~")

IDX_UNITS = ["localsearch-3.service", "localsearch-control-3.service", "localsearch-writeback-3.service"]
IDX_CACHE = os.path.join(HOME, ".cache", "tracker3")
IDX_AUTOSTART = os.path.join(HOME, ".config", "autostart", "localsearch-3.desktop")
WP_USER_CONF = os.path.join(HOME, ".config", "wireplumber", "wireplumber.conf.d", "51-bluez-no-seat.conf")
KINDS = ["bluetooth", "jack", "hdmi"]
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x01|\x02")

night_running = lambda: False   # set by server.py: True while an acquisition runs
LOCK = threading.Lock()
JOB = {"busy": None, "started": None, "last": None}   # one Bluetooth action at a time
RECON = {"last_try": 0, "fails": 0, "last_msg": None, "events": []}


def run(cmd, timeout=10):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, text=True,
                           errors="replace")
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
        out = []
        for cmd, t in ((["pair", mac], 40), (["trust", mac], 10), (["connect", mac], 20)):
            rc, o = run(["bluetoothctl", "--timeout", str(t)] + cmd, timeout=t + 5)
            out.append(o.strip().splitlines()[-1] if o.strip() else "")
            if cmd[0] == "pair" and "Pairing successful" not in o and "AlreadyExists" not in o:
                return False, "pairing failed (is the speaker in pairing mode?): " + " / ".join(out)
        pr = load_prefs()
        if not pr.get("bt_preferred"):
            pr["bt_preferred"] = mac
            save_prefs(pr)
        return bt_info(mac)["connected"], " / ".join(out)

    def simple(cmd, t, want):
        def fn():
            rc, o = run(["bluetoothctl", "--timeout", str(t), cmd, mac], timeout=t + 5)
            return want in o, (o.strip().splitlines() or [""])[-1]
        return fn

    def remove():
        rc, o = run(["bluetoothctl", "remove", mac], timeout=10)
        pr = load_prefs()
        if pr.get("bt_preferred") == mac:
            pr["bt_preferred"] = None
            save_prefs(pr)
        return "removed" in o.lower() or rc == 0, (o.strip().splitlines() or [""])[-1]

    fns = {"pair": pair, "connect": simple("connect", 20, "Connection successful"),
           "disconnect": simple("disconnect", 10, "Successful disconnected"), "remove": remove}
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
    """400 ms of silence (wakes an A2DP link that went idle: without it the start of the sound is lost, test T1),
    then three rising beeps."""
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


keep_awake_state = lambda: {"last": None, "count": 0}   # replaced by server.py (the sound player sends the signal)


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
    """Every 30 s: reconnect the preferred speaker (backing off to 2 min after 10 failures), then apply the output
    order. A dashboard restart, a closed RDP session (PipeWire restarts) or a speaker switched off and on again all
    end up here."""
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
                    rc, o = run(["bluetoothctl", "--timeout", "12", "connect", mac], timeout=17)
                    if "Connection successful" in o:
                        RECON["fails"] = 0
                        event("speaker %s reconnected" % info["name"])
                    else:
                        RECON["fails"] += 1
                        RECON["last_msg"] = (o.strip().splitlines() or [""])[-1]
                elif info["connected"]:
                    RECON["fails"] = 0
            enforce_output()
        except Exception as e:
            print("machine watcher:", e, flush=True)
        time.sleep(10)


# ------------------------------------------------------------------------------------------------------------------ #
# Configuration checklist (read-only)
# ------------------------------------------------------------------------------------------------------------------ #

def checks():
    c = []
    def add(name, ok, detail, fix=None):
        c.append({"name": name, "ok": ok, "detail": detail, "fix": fix})

    rc, o = run(["systemctl", "is-enabled", "sleep.target", "suspend.target", "hibernate.target", "hybrid-sleep.target"])
    st = o.split()
    add("Sleep disabled", st == ["masked"] * 4, "sleep/suspend/hibernate targets: " + " ".join(st),
        "sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target")
    add("Linger (user services at boot)", os.path.exists("/var/lib/systemd/linger/" + USER),
        "/var/lib/systemd/linger/" + USER, "sudo loginctl enable-linger " + USER)
    rc, o = run(["systemctl", "--user", "is-enabled", "meteor-dashboard"])
    add("Dashboard service enabled", o.strip() == "enabled", "meteor-dashboard: " + o.strip(),
        "systemctl --user enable meteor-dashboard")
    rc, o = run(["chronyc", "-n", "tracking"], timeout=5)
    ref = (re.search(r"Reference ID\s*:\s*(.*)", o) or [None, o.strip()[:60]])[1]
    add("Clock on the GPS", "(GPS)" in (ref or ""), "chrony reference: %s" % ref,
        "see config_machine_meteor.md 7.14 (chrony GPS only)")
    if os.access("/etc/polkit-1/rules.d", os.R_OK):
        rules = glob.glob("/etc/polkit-1/rules.d/*meteor*")
        ok, det = bool(rules), ", ".join(rules) or "no polkit rule"
    else:   # root:polkitd 750: the rule cannot be read (nor tested with pkcheck, which refuses details to users)
        try:
            with open("/proc/self/mounts") as f:
                media = [l.split()[1].replace("\\040", " ") for l in f if l.split()[1].startswith("/run/media/" + USER)]
        except OSError:
            media = []
        ok, det = None, "rule not readable without sudo; mounted now: " + (", ".join(media) or "none")
    add("Disk mounting without a desktop session", ok, det,
        "sudo cp ~/workspace/dashboard/polkit-meteor-disks.rules /etc/polkit-1/rules.d/50-meteor-disks.rules")
    try:
        import grp
        g = grp.getgrgid(os.stat("/dev/rfkill").st_gid).gr_name
    except (OSError, KeyError):
        g = "?"
    add("Bluetooth panel in remote sessions (rfkill)", g == "plugdev", "/dev/rfkill group: " + g,
        "echo 'KERNEL==\"rfkill\", SUBSYSTEM==\"misc\", GROUP=\"plugdev\", MODE=\"0664\"' | sudo tee "
        "/etc/udev/rules.d/71-rfkill-plugdev.rules && sudo udevadm control --reload && "
        "sudo udevadm trigger --action=change /sys/class/misc/rfkill")
    add("Bluetooth audio without a local seat", os.path.exists(WP_USER_CONF), WP_USER_CONF,
        "see config_machine_meteor.md 7.16 (user WirePlumber config)")
    rc, o = run(["journalctl", "--user", "-b", "-u", "wireplumber", "--no-pager", "-n", "300"], timeout=8)
    tail = o[o.rfind("Started wireplumber"):] if "Started wireplumber" in o else o
    grab = "RegisterProfile() failed" in tail
    add("Bluetooth audio not held by the login screen", not grab,
        "the login screen's WirePlumber holds the Bluetooth audio" if grab else "no profile conflict since WirePlumber started",
        "see config_machine_meteor.md 7.16 (greeter WirePlumber: monitor.bluez = disabled)")
    rc, o = run(["id", "-nG"])
    aud = "audio" in o.split()
    add("Jack / HDMI usable (group audio)", aud, "groups: " + o.strip(),
        "sudo usermod -aG audio %s ; then add 'monitor.alsa = disabled' to "
        "/var/lib/gdm3/seat0/config/wireplumber/wireplumber.conf.d/51-no-bluez.conf and reboot meteor (not during a night)"
        % USER)
    idx = indexer_status()
    add("File indexer disabled", not idx["enabled"], "localsearch-3: " + idx["unit_state"], "Indexer section above")
    return c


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
    return {"indexer": indexer_status(), "sinks": lst, "default_sink": default, "adapter": bt_adapter(),
            "devices": bt_devices(), "prefs": load_prefs(), "job": jb, "events": ev, "reconnect": rec,
            "night_running": night_running(), "keep_awake": keep_awake_state()}


def start():
    threading.Thread(target=watcher, daemon=True).start()
