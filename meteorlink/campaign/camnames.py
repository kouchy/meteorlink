"""The names the operator gives to the cameras of this machine (Camera / Replay): <config folder>/camera_names.json,
{"driver:id": "name"}. A name is shown in Start and Monitor and written in the night (config/camera.json); it is unique
on the machine, case ignored, and made of letters, digits, space _ . - so that it can name a folder (the cameras of a
night side by side, layout 3). A camera without one is named by its driver when the driver gives a name (a demo camera
of a playlist, the user-defined name of a Basler camera), else after its model and serial number (name_from
"default"): every camera has a name, the folder of its recordings in a night."""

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
    """(the name of the camera key, where it comes from: "user", "driver" or None). The name of a driver is taken only
    when it follows the rules of a name (a user-defined name of a Basler camera may hold any character)."""
    names = load() if names is None else names
    if names.get(key):
        return names[key], "user"
    if isinstance(driver_name, str) and not check_name(driver_name.strip()):
        return driver_name.strip(), "driver"
    return None, None


def name_all(cams, names=None):
    """Sets name, name_from and driver_name of each camera {key, name (the driver's), model, serial}: the operator's
    names first, then the drivers' that no other camera has (case ignored), then a name made of the model and serial
    number of the others ("default"): every camera has one, unique on the machine."""
    names = load() if names is None else names
    taken = {v.lower() for v in names.values()}
    for c in cams:
        c["driver_name"] = c.get("name")
        own, src = name_of(c["key"], c.get("name"), names)
        if src == "driver":
            if own.lower() in taken:
                own, src = None, None   # another camera has it: a default name below
            else:
                taken.add(own.lower())
        c["name"], c["name_from"] = own, src
    for c in cams:
        if not c["name"]:
            base = default_name(c)
            name, k = base, 2
            while name.lower() in taken:
                suffix = " %d" % k
                name, k = base[:40 - len(suffix)].rstrip(" .") + suffix, k + 1
            taken.add(name.lower())
            c["name"], c["name_from"] = name, "default"
    return cams


def default_name(c):
    """A name made of the model and serial number of a camera (only the characters of a name), else of its driver."""
    clean = lambda s: re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 _.-]", "", str(s or ""))).strip(" ._-")
    model, serial = clean(c.get("model")), clean(c.get("serial"))
    if serial and serial.lower() != model.lower():
        name = ("%s %s" % (model[:39 - len(serial)].rstrip(" ._-"), serial)).strip() if len(serial) < 36 else serial[:40]
    else:
        name = model[:40]
    name = name.strip(" ._-")
    if not name or check_name(name):
        name = clean(c.get("driver") or str(c.get("key", "")).partition(":")[0])[:30] or "camera"
        name = name if not check_name(name) else "camera"
    return name


def check_name(name):
    """Why a name cannot be used ('' when it can)."""
    if not NAME_RE.fullmatch(name):
        return "a name of 1 to 40 letters, digits, space _ . -, beginning with a letter or a digit"
    if name.strip() != name or name.endswith("."):
        return "no space at its end, no dot at its end"
    from meteorlink.review import layout
    return layout.camera_name_error(name)   # not a name of the folders of a night


def set_name(key, name, cameras):
    """Gives the camera key this name ('' or None: its own name again). cameras: the cameras seen now (drivers.cameras,
    named by name_all), for the names already taken. A name kept for a camera not seen now is taken over (a camera
    replaced, an id of before). Returns (200, {...}) or (400, {"error"})."""
    if name is not None and not isinstance(name, str):
        return 400, {"error": "a camera name is a text"}
    name = (name or "").strip()
    if not isinstance(key, str) or ":" not in key:
        return 400, {"error": "which camera? (driver:id)"}
    seen = {c["key"]: c for c in cameras if c.get("key")}
    if key not in seen and name:
        return 400, {"error": "camera %s: not seen by its driver now (plugged in? Look again)" % key}
    with _LOCK:
        names = load()
        given = lambda k, c: names.get(k) or (c.get("name") if c.get("name_from") != "default" else None)
        others = {k: given(k, c) for k, c in seen.items() if k != key and given(k, c)}   # seen now, named (not by default)
        if name:
            why = check_name(name)
            if why:
                return 400, {"error": "camera name %r: %s" % (name, why)}
            other = next((k for k, v in others.items() if v.lower() == name.lower()), None)
            if other:
                return 400, {"error": "the name %s is already the one of the camera %s" % (name, other)}
            for k in [k for k, v in names.items() if k != key and k not in seen and v.lower() == name.lower()]:
                del names[k]   # kept for a camera not seen now: given to this one
            names[key] = name
        else:
            own = (seen.get(key) or {}).get("driver_name")
            other = next((k for k, v in others.items() if own and v.lower() == own.strip().lower()), None)
            if other:
                return 400, {"error": "its own name %s is the one of the camera %s now: give it another name" % (own, other)}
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
