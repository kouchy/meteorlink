"""The names the operator gives to the cameras of this machine (Camera / Replay): <config folder>/camera_names.json,
{"driver:id": "name"}. A name is shown in Start and Monitor and written in the night (config/camera.json); it is unique
on the machine, case ignored, and made of letters, digits, space _ . - so that it can name a folder (the cameras of a
night side by side). A camera without one is named by its driver when the driver gives a name (a demo camera of a
playlist, the user-defined name of a Basler camera), else shown by its model and serial number."""

import json
import os
import re
import threading

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}")
_LOCK = threading.Lock()


def path():
    from meteorlink.campaign.disks import config_path   # disks.py is heavier: only here
    return os.path.join(os.path.dirname(config_path()), "camera_names.json")


def load():
    """{key: name} saved; {} when there is none or the file cannot be read."""
    try:
        with open(path()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str) and NAME_RE.fullmatch(v)} \
        if isinstance(d, dict) else {}


def name_of(key, driver_name=None, names=None):
    """(the name of the camera key, where it comes from: "user", "driver" or None)."""
    names = load() if names is None else names
    if names.get(key):
        return names[key], "user"
    if isinstance(driver_name, str) and driver_name.strip():
        return driver_name.strip()[:40], "driver"
    return None, None


def check_name(name):
    """Why a name cannot be used ('' when it can)."""
    if not NAME_RE.fullmatch(name):
        return "a name of 1 to 40 letters, digits, space _ . -, beginning with a letter or a digit"
    if name.strip() != name or name.endswith("."):
        return "no space at its end, no dot at its end"
    return ""


def set_name(key, name, cameras):
    """Gives the camera key this name ('' or None: its own name again). cameras: the cameras seen now (drivers.cameras),
    for the names already taken. Returns (200, {...}) or (400, {"error"})."""
    name = (name or "").strip()
    if not isinstance(key, str) or ":" not in key:
        return 400, {"error": "which camera? (driver:id)"}
    with _LOCK:
        names = load()
        if name:
            why = check_name(name)
            if why:
                return 400, {"error": "camera name %r: %s" % (name, why)}
            taken = {k: v for k, v in names.items() if k != key}
            for c in cameras:
                if c.get("key") and c["key"] != key and c["key"] not in taken and c.get("name"):
                    taken[c["key"]] = c["name"]
            other = next((k for k, v in taken.items() if v.lower() == name.lower()), None)
            if other:
                return 400, {"error": "the name %s is already the one of the camera %s" % (name, other)}
            names[key] = name
        else:
            names.pop(key, None)
        p = path()
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w") as f:
                json.dump(names, f, indent=1, sort_keys=True)
            os.replace(tmp, p)
        except OSError as e:
            return 500, {"error": "the camera name was not saved: %s" % e}
    return 200, {"ok": True, "key": key, "name": name or None}
