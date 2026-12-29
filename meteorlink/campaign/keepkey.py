"""The trial key of the keeper: the one way, for now, to have a night run with a keeper (recording/keeper.py).

A file of its own next to the configuration of Campaign, `keeper_trial.json`, written by hand:

    {"camera": "East", "folder": "/media/disk/trials", "mode": "witness"}
    (optional: "margin_s" 2, "hole_s" 30, "buffer_s" 360)

It names ONE camera (its name in the nights, or its key) and ONE folder of nights: a night of that camera recorded
under that folder is given a keeper in witness mode (it writes the events and tells what could go; it removes
nothing). Every other night is recorded as always.

    "mode": "meteors"    THE KEEPER REMOVES: while the night records, the images of the segments that left the
                         buffer and hold nothing more to keep are removed (their frames to keep are in the
                         events, their .csv stays). The launches of that night are recorded as "meteors"
                         launches. The key taken away, saying "witness" or naming another night stops that keeper within seconds. What is
                         left of the buffer when a launch ends is kept (by hand: python3 tools/keeper.py
                         FOLDER --launch N --mode meteors --drain). For trials, on nights that may be lost.

No file: no keeper anywhere. The key is read where the plan of
a night is made, and again by the night runner each time it starts the keeper: a key that is gone or names
another place stops the keeper from being started (the keeper itself refuses a folder that is read only).

Refused: a folder that is read only, that holds one or is inside one; a mode that is neither "witness" nor "meteors"; a night
without detection; a driver that does not say it announces its segments and follows the runs of FMDT.
"""

import json
import os

from meteorlink.campaign import disks
from meteorlink.recording import host

NAME = "keeper_trial.json"
MODE = "witness"
MODES = (MODE, "meteors")   # meteors: the keeper removes (recording/keeper.py, launches.METEORS)
FEATURES = ("fmdt_run", "segment_lines")   # what the driver must say it does (drivers/common/mldriver.py)
LIMITS = {"margin_s": (2.0, 0.0, 60.0), "hole_s": (30.0, 0.0, 600.0), "buffer_s": (360.0, 0.0, 86400.0)}   # default, least, most


def path():
    return os.path.join(os.path.dirname(os.path.abspath(disks.config_path())), NAME)


def read():
    """(the key, None), (None, None) when there is no key, (None, why) when the file is not a key."""
    p = path()
    try:
        with open(p, "rb") as f:
            raw = f.read(65536)
    except FileNotFoundError:
        return None, None
    except OSError as e:
        return None, "%s cannot be read (%s)" % (p, e)
    try:
        k = json.loads(raw)
        if not isinstance(k, dict):
            raise ValueError("not an object")
        cam, folder = k.get("camera"), k.get("folder")
        if not isinstance(cam, str) or not cam.strip():
            raise ValueError("camera: the name of one camera")
        if not isinstance(folder, str) or not os.path.isabs(folder):
            raise ValueError("folder: the full path of one folder of nights")
        if k.get("mode") not in MODES:
            raise ValueError('mode: "%s" or "%s"' % MODES)
        out = {"camera": cam.strip(), "folder": os.path.abspath(folder), "mode": k["mode"]}   # (no disk is asked anything here)
        for name, (default, lo, hi) in LIMITS.items():
            v = k.get(name, default)
            if type(v) not in (int, float) or not lo <= v <= hi:
                raise ValueError("%s: a number of seconds from %g to %g" % (name, lo, hi))
            out[name] = float(v)
        return out, None
    except (ValueError, RecursionError) as e:
        return None, "%s is not a trial key of the keeper (%s)" % (p, e)


def names(plan):
    """The key, when it names the night of this plan: (key, None); (None, why) when the file is not a key; (None,
    None) when there is no key or it names another night. Reads the key and nothing else: no disk is asked
    anything (the night runner calls it while a driver records)."""
    key, why = read()
    if key is None:
        return None, why
    out = plan.get("out")
    if key["camera"] not in (plan.get("camera_name"), plan.get("camera_key")) or not isinstance(out, str):
        return None, None
    real, key["folder"] = os.path.realpath(out), os.path.realpath(key["folder"])   # (only once the camera is the one of the key)
    if not (real + os.sep).startswith(key["folder"].rstrip(os.sep) + os.sep) or real == key["folder"]:
        return None, None
    return key, None


def for_plan(plan):
    """What the key gives the night of this plan: ({"mode", "margin_s", "hole_s", "buffer_s"}, None) when its
    keeper may run, (None, why) when there is a key and it may not, (None, None) when no key names this night."""
    key, why = names(plan)
    if key is None:
        return None, why
    why = host.read_only(key["folder"], tree=True) or host.read_only(os.path.realpath(plan["out"]))
    if why:
        return None, "the trial key of the keeper names a folder where nothing is written (%s)" % why
    if not (plan.get("fmdt") or {}).get("enabled"):
        return None, "the trial key of the keeper names this night, which has no detection: no keeper"
    said = (plan.get("driver") or {}).get("features") or []
    lack = [f for f in FEATURES if f not in said]
    if lack:
        return None, "the trial key of the keeper names this night, but its driver does not say it does %s: no keeper" % ", ".join(lack)
    return {k: key[k] for k in ("mode", "margin_s", "hole_s", "buffer_s")}, None
