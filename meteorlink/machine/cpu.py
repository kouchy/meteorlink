"""Speed of the processor of the machine (Machine tab, section Processor): the mode of Linux (automatic or
performance) and the highest frequency it may take.

Reading needs no right: the files of cpufreq, the same for Intel, AMD and ARM. Writing needs root: it is done by
system/meteorlink-cpu, a small program installed once as root (install step cpu) and run through pkexec, which also
sets the choice again at boot. Where Linux gives no hand on the frequency (a virtual machine, macOS), state() says so.

A third choice, "nights", is kept by the dashboard itself (PREF): performance while a night runs, automatic the rest of
the time. The root program knows nothing of it: sync() asks it for one mode or the other when a night starts
(launch.py) and, every few seconds, when what the processor does is not what the choice wants (a night that ended, a
machine that restarted).
"""

import glob
import json
import os
import re
import subprocess
import threading
import time

from meteorlink.core import STATE_DIR
from meteorlink.machine import timesource

HELPER = "/usr/local/sbin/meteorlink-cpu"
CONF = "etc/meteorlink/cpu.json"
MODES = ("automatic", "performance", "nights")   # nights: performance while a night runs, automatic otherwise
PREF = os.path.join(STATE_DIR, "cpu_nights.json")   # {"max_khz": null or the limit outside the nights}: present = the choice "nights"
RETRY_S = 300   # after a change the root program refused, sync() does not ask again before
DYNAMIC_POWERSAVE = ("intel_pstate", "amd-pstate-epp")   # drivers whose "powersave" slows down and speeds up by itself
SENSORS = ("cpu_thermal", "cpu-thermal", "x86_pkg_temp", "coretemp", "k10temp", "zenpower", "soc_thermal")
LOCK = threading.Lock()


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip("\0 \n")
    except (OSError, UnicodeDecodeError):
        return ""


def _int(path):
    v = _read(path)
    return int(v) if v.isdigit() else None


def model(root="/"):
    """The name of the processor, or of the board that has it (Raspberry Pi)."""
    m = re.search(r"^model name\s*:\s*(.+)$", _read(os.path.join(root, "proc/cpuinfo")), re.M)
    return m.group(1).strip() if m else _read(os.path.join(root, "proc/device-tree/model"))


def temperature(root="/"):
    """Temperature of the processor in °C, None when no sensor says it."""
    for t in sorted(glob.glob(os.path.join(root, "sys/class/thermal/thermal_zone*"))):
        if _read(t + "/type") in SENSORS and _int(t + "/temp"):
            return _int(t + "/temp") / 1000
    for h in sorted(glob.glob(os.path.join(root, "sys/class/hwmon/hwmon*"))):
        if _read(h + "/name") in SENSORS and _int(h + "/temp1_input"):
            return _int(h + "/temp1_input") / 1000
    return None


def frequencies(p, lo, hi):
    """The highest frequencies offered for a policy, in kHz: those of its driver, else steps of 100 MHz."""
    said = {int(x) for f in ("scaling_available_frequencies", "scaling_boost_frequencies")
            for x in _read("%s/%s" % (p, f)).split() if x.isdigit()}
    return sorted({x for x in (said or range(-(-lo // 100000) * 100000, hi, 100000)) if lo <= x <= hi} | {hi})


def mode_of(governor, driver):
    if governor == "performance":
        return "performance"
    if governor in ("schedutil", "ondemand", "conservative") or governor == "powersave" and driver in DYNAMIC_POWERSAVE:
        return "automatic"
    return "other"   # userspace, or the lowest frequency for ever


def policies(root="/"):
    """The groups of cores of cpufreq, each with its governor and its frequencies."""
    pols = []
    for p in sorted(glob.glob(os.path.join(root, "sys/devices/system/cpu/cpufreq/policy[0-9]*"))):
        gov, lo, hi = _read(p + "/scaling_governor"), _int(p + "/cpuinfo_min_freq"), _int(p + "/cpuinfo_max_freq")
        if gov and lo and hi:
            driver = _read(p + "/scaling_driver")
            pols.append({"path": p, "governor": gov, "driver": driver, "mode": mode_of(gov, driver), "min_khz": lo, "max_khz": hi,
                         "limit_khz": _int(p + "/scaling_max_freq") or hi, "cur_khz": _int(p + "/scaling_cur_freq")})
    return pols


def speed(root="/", pols=None):
    """The mode and the frequencies now (tile CPU of Monitor), None where Linux does not say them."""
    pols = policies(root) if pols is None else pols
    if not pols:
        return None
    top = max(pols, key=lambda p: p["max_khz"])   # the fastest cores: the others are limited within their own range
    modes, curs = {p["mode"] for p in pols}, [p["cur_khz"] for p in pols if p["cur_khz"]]
    return {"mode": modes.pop() if len(modes) == 1 else "other", "governors": sorted({p["governor"] for p in pols}),
            "cur_khz": [min(curs), max(curs)] if curs else None, "max_khz": top["max_khz"], "limit_khz": top["limit_khz"]}


def state(root="/"):
    """GET /api/machine/cpu: what the processor does now, what can be chosen, and whether it can be changed."""
    res = {"model": model(root), "cores": os.cpu_count(), "temp_c": temperature(root), "available": False, "can_change": False}
    pols = policies(root)
    if not pols:
        return dict(res, why_not="Linux does not let the frequency of this processor be chosen (virtual machine, or no "
                                 "cpufreq driver)")
    top = max(pols, key=lambda p: p["max_khz"])
    try:
        kept = json.loads(_read(os.path.join(root, CONF)))
        kept = {"mode": kept["mode"], "max_khz": kept["max_khz"]}
    except (ValueError, KeyError, TypeError):
        kept = None
    why = "" if os.path.exists(os.path.join(root, HELPER.lstrip("/"))) else \
        "the install step cpu lets this page change it: install/install.sh --only cpu"
    return dict(res, **speed(root, pols), available=True, drivers=sorted({p["driver"] for p in pols}),
                min_khz=min(p["min_khz"] for p in pols), freqs=frequencies(top["path"], top["min_khz"], top["max_khz"]), kept=kept,
                night=timesource.night_running(), can_change=not why, why_not=why, nights=nights_pref() is not None)


def nights_pref():
    """The choice "nights" when it is made: {"max_khz": the limit outside the nights, None for the full speed}."""
    try:
        with open(PREF) as f:
            p = json.load(f)
        return {"max_khz": p["max_khz"] if type(p.get("max_khz")) is int else None}
    except (OSError, ValueError, AttributeError):
        return None


def _keep_nights(pref):
    if pref is None:
        try:
            os.remove(PREF)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(PREF), exist_ok=True)
    with open(PREF + ".tmp", "w") as f:
        json.dump(pref, f)
    os.replace(PREF + ".tmp", PREF)


def _run(cmd, timeout):
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + r.stderr
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


def _apply(mode, khz):
    """Asks the root program for a mode (automatic or performance) and a highest frequency: None, or why not."""
    if not LOCK.acquire(blocking=False):
        return "another change of the processor is in progress"
    try:
        rc, out = _run(["pkexec", HELPER, "set", mode, "full" if khz is None else str(khz)], timeout=60)
    finally:
        LOCK.release()
    last = out.strip().splitlines()[-1] if out.strip() else ""
    try:
        res = json.loads(last)
    except ValueError:
        res = {"ok": False, "error": last[-300:] or "no answer (exit %d)" % rc}
    if rc != 0 or not res.get("ok"):
        hint = " (the polkit rule of the install step cpu lets this user run it)" if rc in (126, 127) else ""
        return "the processor was not changed: %s%s" % (res.get("error") or "exit %d" % rc, hint)
    print("processor: %s, highest frequency %s" % (mode, "full" if khz is None else "%d MHz" % (khz // 1000)), flush=True)
    return None


def change(p):
    """POST /api/machine/cpu {mode: automatic | performance | nights, max_khz: null (full speed) or one of freqs}.
    During a night only the full speed can be asked: a slower processor could lose frames. nights: performance now
    if a night runs, automatic (with this highest frequency) if none does, and sync() follows the nights after that."""
    st = state()
    mode, khz = p.get("mode"), p.get("max_khz")
    if mode not in MODES:
        return 400, {"error": "mode: automatic, performance or nights"}
    if not st["available"] or not st["can_change"]:
        return 409, {"error": st["why_not"]}
    if khz is not None and (type(khz) is not int or khz not in st["freqs"]):
        return 400, {"error": "max_khz: null or one of the frequencies offered"}
    if khz == st["max_khz"]:
        khz = None
    if st["night"] and (mode == "automatic" or khz is not None):
        return 409, {"error": "a night is running: the processor is not slowed down during a night"}
    now = "performance" if mode == "nights" and st["night"] else "automatic" if mode == "nights" else mode
    err = _apply(now, khz)
    if err:
        return (409 if "in progress" in err else 500), {"error": err}
    _keep_nights({"max_khz": khz} if mode == "nights" else None)
    SYNC["failed"] = 0
    return 200, state()


SYNC = {"failed": 0}


def sync(night=None):
    """With the choice "nights": performance at full speed while a night runs (night: True when one is about to
    start), automatic otherwise. Asks the root program only when the processor is not in the mode wanted. True when
    it asked and was heard."""
    pref = nights_pref()
    if pref is None or time.time() - SYNC["failed"] < RETRY_S:
        return False
    sp = speed()
    if sp is None or not os.path.exists(HELPER):
        return False
    night = timesource.night_running() if night is None else night
    want, khz = ("performance", None) if night else ("automatic", pref["max_khz"])
    if sp["mode"] == want and (night or sp["limit_khz"] == (khz or sp["max_khz"])):
        return False
    err = _apply(want, khz)
    if err:
        if "in progress" not in err:
            SYNC["failed"] = time.time()
            print("processor: the mode of the nights was not set (%s); tried again in %d min" % (err, RETRY_S // 60), flush=True)
        return False
    return True


def start(period=5):
    """The watch of the choice "nights" (campaign.py): a night that ends, or that started without this dashboard."""
    def loop():
        while True:
            try:
                sync()
            except Exception as e:   # never the end of the watch
                print("processor: %s" % e, flush=True)
            time.sleep(period)
    threading.Thread(target=loop, daemon=True, name="cpu-nights").start()
