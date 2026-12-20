"""Camera presets: a named set of settings of a camera driver, for any driver (the fields of its manifest), made in
Start or in Camera / Replay and offered in both.

    <config folder>/camera_presets/<driver>/<name>.json     (~/.config/meteorlink/camera_presets)

A preset holds the settings typed (those left empty keep the default of the manifest), the driver, and the camera
model it was made for (Start and Camera / Replay offer the presets of the driver of the camera, those of its model
first). A setting a newer manifest no longer knows is dropped when the preset is loaded (and said).
"""

import json
import os
import re
import time

from meteorlink.core import iso
from meteorlink.campaign import drivers

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,59}")
FORMAT = 1


def user_dir():
    from meteorlink.campaign.disks import config_path   # disks.py is heavier: only here
    return os.path.join(os.path.dirname(config_path()), "camera_presets")


def _driver_dir(driver):
    return os.path.join(user_dir(), driver)


def _file(driver, name):
    """The file of a preset: its name made safe for any file system (lower case, the other characters as _), and a
    short hash of the name itself, so that two names never share a file (Slow sky / Slow_sky, Night / night)."""
    import hashlib
    safe = re.sub(r"[^a-z0-9.-]", "_", name.lower())
    return os.path.join(_driver_dir(driver), "%s_%s.json" % (safe, hashlib.sha1(name.encode()).hexdigest()[:6]))


def _existing(driver, name):
    """The file of the preset of this name of the driver, wherever it is (a file named by a version before too)."""
    return next((p["path"] for p in all_presets().get(driver, []) if p.get("name") == name and not p.get("error")), None)


def all_presets():
    """{driver: [preset, ...]} of every driver known now, sorted by name; a preset that cannot be read has its error."""
    out = {}
    for name, d in drivers.manifests().items():
        if not d["manifest"]:
            continue
        L = []
        try:
            files = sorted(f for f in os.listdir(_driver_dir(name)) if f.endswith(".json"))
        except OSError:
            files = []
        for f in files:
            path = os.path.join(_driver_dir(name), f)
            try:
                with open(path) as fh:
                    p = json.load(fh)
                if not isinstance(p, dict) or not isinstance(p.get("settings"), dict) or not p.get("name"):
                    raise ValueError("not a camera preset")
                known = {s["name"] for s in d["manifest"]["settings"]}
                dropped = sorted(k for k in p["settings"] if k not in known)
                L.append({"name": str(p["name"]), "driver": name, "model": p.get("model") or "",
                          "settings": {k: v for k, v in p["settings"].items() if k in known},
                          "dropped": dropped, "saved": p.get("saved"), "path": path})
            except (OSError, ValueError) as e:
                L.append({"name": f[:-5], "driver": name, "error": str(e), "path": path})
        out[name] = sorted(L, key=lambda p: p["name"].lower())
    return out


def listing():
    return {"presets": all_presets(), "user_dir": user_dir()}


def save(p):
    """POST /api/camera/preset {driver, name, settings, model, overwrite}: a preset of these settings, checked
    against the manifest of the driver."""
    d = drivers.get(str(p.get("driver") or ""))
    if not d:
        return 400, {"error": "unknown driver %r" % p.get("driver")}
    name = str(p.get("name") or "").strip()
    if not NAME_RE.fullmatch(name):
        return 400, {"error": "a name of 1 to 60 letters, digits, space _ . - (starting with a letter or a digit)"}
    settings, err = drivers.check_settings(d, p.get("settings") or {})
    if err:
        return 400, {"error": err}
    old = _existing(d["manifest"]["name"], name)
    path = old or _file(d["manifest"]["name"], name)
    if old and not p.get("overwrite"):
        return 409, {"error": "a preset %s exists for the %s driver: overwrite it?" % (name, d["manifest"]["name"]),
                     "exists": True}
    rec = {"format": FORMAT, "name": name, "driver": d["manifest"]["name"], "model": str(p.get("model") or "")[:80],
           "settings": settings, "saved": iso(time.time())}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(rec, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return 200, {"ok": True, "name": name, "path": path, "presets": all_presets()}


def delete(p):
    """POST /api/camera/preset/delete {driver, name}."""
    d = drivers.get(str(p.get("driver") or ""))
    name = str(p.get("name") or "").strip()
    if not d or not NAME_RE.fullmatch(name):
        return 404, {"error": "no such preset"}
    path = _existing(d["manifest"]["name"], name)
    if not path:
        return 404, {"error": "no such preset"}
    try:
        os.remove(path)
    except OSError as e:
        return 500, {"error": "cannot delete %s: %s" % (path, e)}
    return 200, {"ok": True, "presets": all_presets()}
