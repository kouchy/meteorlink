"""The camera drivers of this machine (docs/dev/camera-drivers.md): their manifests, the cameras they see, their
checks, and the settings files Campaign gives them. A driver is a folder of drivers/ with a driver.toml; Campaign
runs its binary, never imports it.

The manifest and a settings file are checked by drivers/common/mldriver.py, the library of the Python drivers, loaded
here from its file: one reading of the contract for the drivers and for Campaign.
"""

import copy
import glob
import importlib.util
import json
import re
import os
import sys
import threading
import time

from meteorlink.core import CFG, HERE, run

_LIB = {}
_MANIFESTS = {}       # path of a driver.toml -> ((its date, its size), manifest): read again when the file changes
_LOCK = threading.Lock()
_PROBE = {}          # driver -> (time, result)
_TOOK = {}           # driver -> seconds its last probe took
_LOOKING = set()     # drivers whose probe runs in the background (probe_cached)
_LOOK = {"t": 0.0, "busy": False}   # the look of camera_problems() in the background
PROBE_TTL_S = 10


def lib():
    """drivers/common/mldriver.py, loaded once."""
    if "m" not in _LIB:
        path = os.path.join(HERE, "drivers", "common", "mldriver.py")
        spec = importlib.util.spec_from_file_location("meteorlink_mldriver", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _LIB["m"] = m
    return _LIB["m"]


def drivers_dir():
    return CFG.get("drivers_dir") or os.path.join(HERE, "drivers")


def manifests():
    """{name: {"manifest", "dir", "binary", "error"}} of the drivers of drivers/ that run on this system. A manifest
    that is wrong is listed with its error (shown in Start), never used."""
    res = {}
    try:
        names = sorted(os.listdir(drivers_dir()))
    except OSError:
        return res
    for d in names:
        path = os.path.join(drivers_dir(), d, "driver.toml")
        try:
            st = os.stat(path)
        except OSError:
            continue
        # The status of the page asks the manifests each time, up to twice a second: a file is read and checked
        # again only when it changed (4 ms each on a Raspberry Pi 5). A caller gets its own copy. An error is never
        # kept: a file that could not be read for a moment is read at the next request.
        hit = _MANIFESTS.get(path)
        if not hit or hit[0] != (st.st_mtime_ns, st.st_size):
            try:
                hit = _MANIFESTS[path] = ((st.st_mtime_ns, st.st_size), lib().load_manifest(path))
            except Exception as e:   # DriverError, or anything a broken file gives
                _MANIFESTS.pop(path, None)
                res[d] = {"manifest": None, "dir": os.path.dirname(path), "binary": None, "error": str(e)}
                continue
        m = copy.deepcopy(hit[1])
        if sys.platform not in m["platforms"]:
            continue
        res[m["name"]] = {"manifest": m, "dir": os.path.dirname(path),
                          "binary": os.path.join(os.path.dirname(path), m["binary"]), "error": None}
    return res


def get(name):
    """The driver of this name, or None."""
    d = manifests().get(name)
    return d if d and d["manifest"] else None


def search_args(name):
    """--search folders for a driver that needs them: the playlists of the demo driver, those of campaign.py
    --demo-playlists (else of drivers/demo/playlists, or $METEORLINK_DEMO_DIR) and those of the user
    (<config folder>/drivers/demo/, where they stay whatever is deployed)."""
    if name != "demo":
        return []
    d = manifests().get(name) or {}
    first = CFG.get("demo_playlists") or os.environ.get("METEORLINK_DEMO_DIR") or \
        os.path.join(d.get("dir") or os.path.join(HERE, "drivers", "demo"), "playlists")
    return ["--search", first, "--search", user_files_dir(name)]


def _json_of(cmd, timeout):
    rc, out = run(cmd, timeout=timeout)
    start = out.find("{")
    try:
        return rc, json.loads(out[start:out.rfind("}") + 1]) if start >= 0 else None, out
    except ValueError:
        return rc, None, out


def probe(name, fresh=False):
    """The cameras one driver sees now: {"cameras": [...], "error": None | str}, kept PROBE_TTL_S seconds."""
    with _LOCK:
        hit = _PROBE.get(name)
        if hit and not fresh and time.time() - hit[0] < PROBE_TTL_S:
            return hit[1]
    d = get(name)
    if not d:
        return {"cameras": [], "error": "no driver %s" % name}
    if not os.access(d["binary"], os.X_OK):
        r = {"cameras": [], "error": "%s is not built or not executable (install/install.sh)" % d["binary"]}
    else:
        t0 = time.time()
        rc, js, out = _json_of([d["binary"], "probe"] + search_args(name), 20)
        r = ({"cameras": js.get("cameras") or [], "error": None} if rc == 0 and js else
             {"cameras": [], "error": last_line(out) or "probe failed (exit %s)" % rc})
        with _LOCK:
            _TOOK[name] = time.time() - t0
    with _LOCK:
        _PROBE[name] = (time.time(), r)
    return r


def probe_cached(name):
    """What one driver saw at its last probe, without waiting for one: None before the first, or when the last is too
    old to say anything. For what is asked at each refresh of the page (the status of a night): a probe may take
    seconds (the demo driver asks ffprobe about every video), and the page must not wait for it. A look older than
    PROBE_TTL_S is made again in the background, one at a time per driver, and no more often than ten times what the
    last one took: a slow probe does not take a core from the night."""
    now = time.time()
    with _LOCK:
        hit = _PROBE.get(name)
        every = max(PROBE_TTL_S, 10 * _TOOK.get(name, 0))
        look = (hit is None or now - hit[0] >= every) and name not in _LOOKING
        if look:
            _LOOKING.add(name)
    if look:
        threading.Thread(target=_look_one, args=(name,), daemon=True, name="camera-seen").start()
    return hit[1] if hit and now - hit[0] < 3 * every + 30 else None


def _look_one(name):
    try:
        probe(name, fresh=True)
    except Exception:   # noqa: BLE001 (a background look: the next one tries again)
        pass
    finally:
        with _LOCK:
            _LOOKING.discard(name)


def camera_problems(look_again_s=300, night_driver=None, look=True):
    """[{key, label, problem, level}] of the cameras the drivers saw last with a problem that asks for a notification
    (key alert of the camera: a Basler camera on USB 2), from the cache of probe: the request never waits. Outside a
    night (night_driver None) every driver is asked again in the background when the last look is older than
    look_again_s, unless look is False (a camera preview or configuration runs); during a night only its driver is (by
    camera_seen)."""
    now = time.time()
    with _LOCK:
        hits = dict(_PROBE)
        look = look and night_driver is None and not _LOOK["busy"] and now - _LOOK["t"] >= look_again_s
        if look:
            _LOOK.update(busy=True, t=now)
    if look:
        threading.Thread(target=_look_all, daemon=True, name="camera-look").start()
    res = []
    for name, (_, r) in sorted(hits.items()):
        if night_driver is not None and name not in ({night_driver} if isinstance(night_driver, str) else night_driver):
            continue
        for c in r.get("cameras") or []:
            if c.get("problem") and c.get("alert") in ("error", "warn"):
                res.append({"key": "%s:%s" % (name, c["id"]), "problem": c["problem"], "level": c["alert"],
                            "label": "%s%s" % (c.get("model") or c["id"], " SN %s" % c["serial"] if c.get("serial") else "")})
    return res


def _look_all():
    try:
        for name, d in manifests().items():
            if d["manifest"]:
                probe(name)
    except Exception:
        pass
    finally:
        with _LOCK:
            _LOOK["busy"] = False


def last_line(out):
    lines = [l for l in (out or "").splitlines() if l.strip()]
    errs = [l for l in lines if "(EE)" in l]
    return (errs or lines or [""])[-1].strip()[:300]


def cameras(fresh=False):
    """Every camera of every driver, for the list of Start: key "driver:id", name (camnames: the operator's, else the
    driver's) and where it comes from (name_from: user, driver), driver_name (the driver's own)."""
    from meteorlink.campaign import camnames
    res = []
    for name, d in manifests().items():
        if not d["manifest"]:
            res.append({"key": None, "driver": name, "error": d["error"]})
            continue
        m = d["manifest"]
        p = probe(name, fresh)
        if p["error"]:
            res.append({"key": None, "driver": name, "label": m["label"], "error": p["error"]})
        for c in p["cameras"]:
            res.append(dict(c, key="%s:%s" % (name, c["id"]), driver=name, driver_label=m["label"],
                            simulated=bool(c.get("simulated", m["simulated"]))))
    camnames.name_all([c for c in res if c.get("key")])   # in place
    return res


def same_camera(a, b):
    """Two ids name one camera: the same, or two paths of one device (/dev/video0 of before and its link of
    /dev/v4l/by-id/ now)."""
    a, b = str(a), str(b)
    if a == b:
        return True
    return a.startswith("/dev/") and b.startswith("/dev/") and os.path.realpath(a) == os.path.realpath(b)


def camera(key, fresh=False):
    """(driver, camera) of a key "driver:id" of cameras(), or (driver, None) when the driver does not see it now."""
    name, _, cid = (key or "").partition(":")
    d = get(name)
    if not d:
        return None, None
    return d, next((c for c in probe(name, fresh)["cameras"] if c["id"] == cid), None)


def view(d):
    """What the page needs of a driver: its manifest as is (settings with their types, bounds, defaults), and the
    files the settings that name a file may take."""
    m = d["manifest"]
    v = {k: m.get(k) for k in ("name", "label", "description", "simulated", "pixel_formats", "fmdt", "codecs",
                               "settings", "rates", "frame", "checks", "save_file", "ram_mb", "reset")}
    v["files"] = setting_files(d)
    return v


def user_files_dir(name):
    """Where the page saves the files of a driver (configure --save): <config folder>/drivers/<driver>/."""
    from meteorlink.campaign.disks import config_path   # disks.py is heavier: only here
    return os.path.join(os.path.dirname(config_path()), "drivers", name)


def setting_files(d):
    """{setting: [{"value", "label", "source"}]} for the settings of the manifest that name a file (key files):
    the files of the folder of the driver (value relative to it, as the driver reads it: configs/x.pfs), then those
    saved from the page (absolute value)."""
    m, res = d["manifest"], {}
    for s in m["settings"]:
        if not s.get("files"):
            continue
        found = []
        for folder, source in ((d["dir"], "driver"), (user_files_dir(m["name"]), "saved")):
            pats = s["files"] if source == "driver" else sorted({os.path.basename(x) for x in s["files"]})   # saved: flat
            names = sorted({f for pat in pats for f in glob.glob(os.path.join(glob.escape(folder), pat))})
            for f in names:
                if os.path.isfile(f):
                    found.append({"value": os.path.relpath(f, folder) if source == "driver" else f,
                                  "label": os.path.basename(f) + (" (saved from this page)" if source == "saved" else ""),
                                  "source": source})
        res[s["name"]] = found
    return res


SAVE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")


def save_path(d, name):
    """(path, error) of a file the page saves for this driver (configure --save), from the name typed."""
    m = d["manifest"]
    spec = next((s for s in m["settings"] if s["name"] == m.get("save_file")), None)
    if not spec:
        return None, "the %s driver writes no file of settings" % m["name"]
    name = (name or "").strip()
    if not SAVE_NAME_RE.fullmatch(name):
        return None, "file name: letters, digits, _ . - only (80 at most)"
    ext = os.path.splitext(spec["files"][0])[1]   # "*.pfs" -> ".pfs"
    if ext and not name.endswith(ext):
        name += ext
    return os.path.join(user_files_dir(m["name"]), name), None


def check_settings(d, values):
    """The settings sent by the page, checked against the manifest: (settings with their types, error)."""
    specs = {s["name"]: s for s in d["manifest"]["settings"]}
    out = {}
    for k, v in (values or {}).items():
        if k not in specs:
            return None, "unknown setting %r of the %s driver" % (k, d["manifest"]["name"])
        if v is None or v == "":
            continue   # the default of the manifest
        spec = specs[k]
        try:
            if spec["type"] == "int" and isinstance(v, str):
                v = int(v)
            elif spec["type"] == "float" and isinstance(v, (str, int)) and not isinstance(v, bool):
                v = float(v)
            elif spec["type"] == "bool" and isinstance(v, str):
                v = v.lower() in ("1", "true", "yes", "on")
            out[k] = lib().check_value(spec, v)
        except Exception as e:
            return None, "%s: %s" % (spec.get("label") or k, e)
    return out, None


def settings_file(path, d, values):
    """Write the settings file a command of the driver gets."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lib().write_atomic(path, lib().toml_text(values, "settings of the %s driver, written by MeteorLink Campaign"
                                                    % d["manifest"]["name"]))
    return path


def check(d, cam_id, settings_path):
    """<driver> check: {"codecs": [...], "checks": [...], "features": [...]} (an error check when the driver gives
    nothing). features: what the driver says it does beyond the files of the contract (camera-drivers.md, check);
    none for a driver that says nothing of it."""
    cmd = [d["binary"], "check"] + (["--camera", cam_id] if cam_id else []) + \
        (["--settings", settings_path] if settings_path else []) + search_args(d["manifest"]["name"])
    rc, js, out = _json_of(cmd, 60)
    if js and isinstance(js.get("checks"), list):
        said = js.get("features")
        return {"codecs": js.get("codecs") or ["none"], "checks": js["checks"],
                "features": sorted({f for f in said if isinstance(f, str) and f}) if isinstance(said, list) else []}
    return {"codecs": ["none"], "features": [], "checks": [{"name": "driver", "level": "error",
                                                           "detail": last_line(out) or "check failed (exit %s)" % rc}]}


def configure(d, cam_id, settings_path, save=None, reset=False):
    """`<driver> configure [--save FILE] [--reset]`: (ok, applied or error); with reset, the controls put back to their
    defaults come first in what is returned ("reset: <control>")."""
    cmd = [d["binary"], "configure"] + (["--camera", cam_id] if cam_id else []) + ["--settings", settings_path]
    if save:
        cmd += ["--save", save]
    if reset:
        cmd += ["--reset"]
    rc, js, out = _json_of(cmd, 120)
    if rc == 0 and js:
        res = {"reset: %s" % k: v for k, v in (js.get("reset") or {}).items()} if reset else {}
        if reset and not res:
            res["reset"] = "every control had its default already"
        return True, dict(res, **(js.get("applied") or {}))
    return False, last_line(out) or "configure failed (exit %s)" % rc


def rate_gb_h(d, settings, cam=None):
    """Raw data per hour for these settings: the [[rates]] of the manifest for this format, scaled to the frame size
    and rate asked when they are settings, else to those the camera says it has (probe: width, height, fps; the
    videos of a demo camera, a camera whose size is its own); None when the manifest gives no rate for this format."""
    m = d["manifest"]
    pix = settings.get("pixel_format") or m["pixel_formats"][0]
    rates = [r for r in m.get("rates") or [] if r["pixel_format"] == pix]
    bpp = lib().BYTES_PER_PIXEL
    if not rates and m.get("rates") and pix in bpp:   # another format of the same frames: scaled by its bytes per pixel
        r0 = m["rates"][0]
        rates = [dict(r0, pixel_format=pix, gb_per_hour=r0["gb_per_hour"] * bpp[pix] / bpp[r0["pixel_format"]])]
    if not rates:
        return None
    r = rates[0]
    num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None   # noqa: E731
    own = {k: num((cam or {}).get(k)) for k in ("width", "height", "fps")}
    w, h, fps = (settings.get(k) or own[k] or r[k] for k in ("width", "height", "fps"))
    try:
        return r["gb_per_hour"] * (float(w) * float(h) * float(fps)) / (r["width"] * r["height"] * r["fps"])
    except (TypeError, ValueError, ZeroDivisionError):
        return r["gb_per_hour"]
