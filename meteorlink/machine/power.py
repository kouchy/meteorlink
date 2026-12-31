"""Power used by the machine, for the tile Power of Monitor: the watts measured, what they cover, and what the USB devices
of a Raspberry Pi may ask. No machine measures everything, so each source says what it covers:

- a battery that is being used (laptop): the whole machine, read without any right;
- system/meteorlink-power, a small root program (install step power): the board of a Raspberry Pi 5, an NVIDIA
  Jetson, or the processor of an Intel or AMD machine (RAPL). Another kind of machine: one more reader there, or in READERS here;
- the USB ports of a Raspberry Pi: not a measure, the most the devices say they can ask."""

import glob
import json
import os
import re
import time

MEASURED = "run/meteorlink-power/state.json"   # written every 5 s by system/meteorlink-power
WISH = "run/meteorlink-power/period"           # how often a page wants it, in seconds: made by that program, for our group
UNIT = "etc/systemd/system/meteorlink-power.service"
STALE_S = 20
LOW_SUPPLY_V = 4.8                             # a Raspberry Pi warns below about 4.63 V, and its USB devices suffer before

# What a Raspberry Pi gives to all its USB ports together, in mA: (model, usual, with a supply that says it gives 5 A)
PI_USB_MA = (("Raspberry Pi 5", 600, 1600), ("Raspberry Pi 4", 1200, 1200))


def usb_power(devices="/sys/bus/usb/devices", tree="/proc/device-tree"):
    """(mA the devices powered by the ports of this Raspberry Pi may ask, mA the ports give, [(name, mA)]), None on
    another machine. What is behind a hub with its own power supply is not counted."""
    def read(*p):
        try:
            with open(os.path.join(*p), "rb") as f:
                return f.read()
        except OSError:
            return b""
    model = read(tree, "model").decode(errors="replace")
    limit = next((x for x in PI_USB_MA if model.startswith(x[0])), None)
    if not limit:
        return None
    try:
        names = sorted(n for n in os.listdir(devices) if re.fullmatch(r"\d+-\d+(\.\d+)*", n))
    except OSError:
        return None

    def text(n, f):
        return read(devices, n, f).decode(errors="replace").strip()
    powered = [n for n in names if text(n, "bDeviceClass") == "09" and int(text(n, "bmAttributes") or "0", 16) & 0x40]
    found = []
    for n in names:
        ma = re.match(r"\d+", text(n, "bMaxPower"))
        if ma and int(ma.group()) and not any(n.startswith(h + ".") for h in powered):
            found.append((text(n, "product") or n, int(ma.group())))
    return sum(x[1] for x in found), limit[2] if any(read(tree, "chosen/power/usb_max_current_enable")) else limit[1], found


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip("\0 \n")
    except (OSError, UnicodeDecodeError):
        return ""


def battery(root="/"):
    """The power taken from the batteries, None when none is being used."""
    watts = []
    for b in glob.glob(os.path.join(root, "sys/class/power_supply/*")):
        if _read(b + "/type") != "Battery" or _read(b + "/scope") == "Device" or _read(b + "/status") != "Discharging":
            continue   # scope Device: the battery of a mouse
        w, a, v = (_read(b + "/" + f).lstrip("-") for f in ("power_now", "current_now", "voltage_now"))
        if w.isdigit():
            watts.append(int(w) / 1e6)
        elif a.isdigit() and v.isdigit():
            watts.append(int(a) * int(v) / 1e12)
    return {"watts": sum(watts), "source": "battery", "covers": "the whole machine"} if watts else None


def measured(root="/", now=None):
    """What the root program measured last, None when it does not run."""
    try:
        d = json.loads(_read(os.path.join(root, MEASURED)))
        age = (time.monotonic() if now is None else now) - d["mono"]
        return {k: d.get(k) for k in ("watts", "source", "covers", "supply_v")} if d["source"] and 0 <= age < STALE_S else None
    except (ValueError, KeyError, TypeError):
        return None


def ask(every, root="/"):
    """Ask the root program to measure every `every` seconds (0.5 to 5) for the next seconds; None: nothing special."""
    if every is None:
        return
    try:
        with open(os.path.join(root, WISH), "r+") as f:   # r+: never made here
            f.write("%g\n" % every)
            f.truncate()
    except OSError:
        pass   # not installed, or an older one: every 5 s


READERS = (battery, measured)   # the first that answers; the one that covers the most comes first


def state(root="/"):
    """{watts, source, covers, supply_v, usb: {asked_ma, given_ma, devices} or None, note}; watts None: not measured."""
    got = next((g for g in (r(root) for r in READERS) if g), None) or {"watts": None, "source": None, "covers": None}
    usb = usb_power(os.path.join(root, "sys/bus/usb/devices"), os.path.join(root, "proc/device-tree"))
    note = ""
    if got["source"] is None:
        note = "no sensor for this machine" if os.path.exists(os.path.join(root, UNIT)) else "install step power: not installed"
    return dict({"supply_v": None}, **got, low_supply=bool(got.get("supply_v")) and got["supply_v"] < LOW_SUPPLY_V, note=note,
                usb=usb and {"asked_ma": usb[0], "given_ma": usb[1], "devices": [list(x) for x in usb[2]]})
