"""FMDT presets: one JSON file each, every setting FMDT gets during a night for one sensor and one lens.

    presets/fmdt/<name>.json                       shipped with MeteorLink (read only)
    <config folder>/fmdt_presets/<name>.json       made in the Start tab (~/.config/meteorlink/fmdt_presets)

A preset holds the four detection settings (params), the other numeric settings (more), any other options of
fmdt-detect (options), and how a frame goes to 8 bits for
FMDT (fmdt_shift, fmdt_black and the noise margin of the automatic black level). Start chooses one; the night runner
gets it in the plan and writes it in config/fmdt_preset.json of the night.

FMDT writes no clip of the meteors any more, in any night (it read no frame while each was encoded): the fields
clips and ext_margin of the presets made before are read and not used, clips is always given back false.
"""

import json
import os
import re
import time

from meteorlink.core import CFG, HERE, iso
from meteorlink.recording.fmdtparams import check_fmdt_more, check_fmdt_params, field_options

NAME_RE = re.compile(r"fmdt_[A-Za-z0-9_.-]{1,80}")
FORMAT = 1


def shipped_dir():
    return os.path.join(HERE, "presets", "fmdt")


def user_dir():
    from meteorlink.campaign.disks import config_path   # disks.py is heavier: only here
    return os.path.join(os.path.dirname(config_path()), "fmdt_presets")


def _read(path, source):
    try:
        with open(path) as f:
            p = json.load(f)
    except (OSError, ValueError) as e:
        return {"name": os.path.splitext(os.path.basename(path))[0], "source": source, "path": path, "error": str(e)}
    if not isinstance(p, dict):
        return {"name": os.path.splitext(os.path.basename(path))[0], "source": source, "path": path, "error": "not a JSON object"}
    p["name"] = os.path.splitext(os.path.basename(path))[0]
    p["source"] = source
    p["path"] = path
    return p


def all_presets():
    """{name: preset}, the shipped ones first; a user preset never hides a shipped one of the same name."""
    res = {}
    for d, source in ((shipped_dir(), "shipped"), (user_dir(), "user")):
        try:
            names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
        except OSError:
            continue
        for n in names:
            p = _read(os.path.join(d, n), source)
            if p["name"] not in res:
                res[p["name"]] = p
    return res


def get(name):
    p = all_presets().get(name)
    return p if p and not p.get("error") else None


def for_camera(model):
    """The name of the preset made for this camera model (its "camera"), else the first one."""
    ps = [p for p in all_presets().values() if not p.get("error")]
    hit = next((p for p in ps if model and p.get("camera") and str(p["camera"]).lower() in str(model).lower()), None)
    return (hit or (ps[0] if ps else {})).get("name")


def fmdt_known():
    """{option: takes a value?} of the FMDT of this machine (its --help), None when it cannot be read."""
    from meteorlink.campaign.options import help_options
    return help_options(CFG.get("fmdt_bin") or "", "fmdt")


def _num(v, lo, hi, integer, what):
    try:
        x = float(str(v).strip())
    except ValueError:
        raise ValueError("%s: not a number" % what) from None
    if x != x or not lo <= x <= hi or (integer and x != int(x)):
        raise ValueError("%s must be %s between %g and %g" % (what, "an integer" if integer else "a number", lo, hi))
    return int(x) if integer else x


def check(p, known="ask"):
    """A preset as sent by the page or read from a file: (clean preset, error)."""
    try:
        name = str(p.get("name") or "").strip()
        if not NAME_RE.fullmatch(name):
            raise ValueError("name: fmdt_ then letters, digits, _ . - (for instance fmdt_sen_acA1920-40um_lens_12_5mm_1_4f)")
        out = {"format": FORMAT, "name": name}
        for k, most in (("label", 120), ("description", 2000), ("camera", 80), ("lens", 80)):
            v = str(p.get(k) or "").strip()
            if len(v) > most:
                raise ValueError("%s: %d characters at most" % (k, most))
            out[k] = v
        out["label"] = out["label"] or name
        vals, err = check_fmdt_params(p.get("params") or {})
        if err:
            raise ValueError(err)
        out["params"] = vals
        if not isinstance(p.get("more") or {}, dict) or not isinstance(p.get("params") or {}, dict):
            raise ValueError("params and more: objects {setting: value}")
        more, err = check_fmdt_more({k: v for k, v in (p.get("more") or {}).items() if str(v).strip() != ""})
        if err:
            raise ValueError(err)
        out["more"] = more
        text = " ".join(str(p.get("options") or "").split())
        if text:
            k = fmdt_known() if known == "ask" else known
            toks, err = check_fmdt_options(text, k, more)
            if err:
                raise ValueError(err)
        out["options"] = text
        out["ext_margin"] = _num(p.get("ext_margin", 15), 0, 500, True, "frames around a meteor")
        out["clips"] = False   # (FMDT writes no clip any more, whatever a preset made before says)
        rh = _num(p.get("restart_h") or 0, 0, 168, False, "restart of FMDT (hours)")
        if 0 < rh < 0.25:
            raise ValueError("restart of FMDT: 0 (never), or 0.25 h at least")
        out["restart_h"] = rh
        sh = str(p.get("fmdt_shift", "auto")).strip().lower() or "auto"
        out["fmdt_shift"] = sh if sh == "auto" else _num(sh, 0, 16, True, "FMDT shift")
        bl = str(p.get("fmdt_black", "auto")).strip().lower() or "auto"
        out["fmdt_black"] = bl if bl == "auto" else _num(bl, 0, 65535, True, "FMDT black level")
        out["fmdt_black_offset"] = _num(p.get("fmdt_black_offset", 0), -65535, 65535, True, "black level offset")
        out["fmdt_black_sigma"] = _num(p.get("fmdt_black_sigma", 2), 0, 50, False, "noise margin factor (sigma)")
        out["fmdt_black_noise_free"] = _num(p.get("fmdt_black_noise_free", 8), 0, 255, False, "noise free margin")
    except ValueError as e:
        return None, str(e)
    return out, None


OPTS_RE = re.compile(r"[A-Za-z0-9_.:,+= -]*")
NIGHT_OPTS = {   # options the night runner sets itself
    "--vid-in-path": "the night runner feeds FMDT from the camera", "--vid-in-dec": "the night runner feeds FMDT (RAW-STREAM)",
    "--log-path": "the night runner sets the folder of the per-frame logs", "--log-trk-end": "the night runner gives it",
    "--trk-roi-path": "the night runner sets it", "--vid-ext-path": "FMDT writes no clip of the meteors: it would read no frame while each is encoded",
    "--vid-ext-margin": "FMDT writes no clip of the meteors", "--help": "FMDT would print its help and detect nothing",
    "--version": "FMDT would print its version and detect nothing",
    "--vid-in-stop": "FMDT would stop detecting after this frame", "--vid-in-loop": "the frames come from the camera",
    "--vid-in-skip": "FMDT would skip frames: fast meteors are lost", "--vid-out-play": "there is no screen",
    # the aliases of FMDT for the same options, and what would break the night or its readers
    "--in-video": "the night runner feeds FMDT from the camera (--vid-in-path)",
    "--out-stats": "the night runner sets the folder of the per-frame logs (--log-path)",
    "--out-frames": "would write files outside the night (--ccl-fra-path)",
    "--fra-end": "FMDT would stop detecting after this frame", "--fra-skip": "FMDT would skip frames: fast meteors are lost",
    "--video-loop": "the frames come from the camera", "--vid-in-start": "FMDT would ignore the first frames of each run",
    "--fra-start": "FMDT would ignore the first frames of each run",
    "--vid-in-buff": "FMDT would wait for the end of the stream (a night) before detecting", "--video-buff": "FMDT would wait for the end of the stream (a night) before detecting",
    "--log-hexa": "the per-frame logs must stay in decimal (the readers of MeteorLink)",
}


def check_fmdt_options(text, known, more=None):
    """Other options of fmdt-detect in a preset, or applied live: (tokens, error), checked against its --help (known:
    {option: takes a value?}; None: FMDT is not there to say, only the form is checked). Refused: what the night
    runner sets, what reads or writes a file (no path in a night), what has its own field."""
    text = " ".join(str(text or "").split())
    if len(text) > 400 or not OPTS_RE.fullmatch(text):
        return None, "other options: 400 characters at most, letters, digits and - _ . : , + = only (no path, no quote)"
    taken = field_options(more)
    toks, out, i = text.split(), [], 0
    while i < len(toks):
        t = toks[i]
        i += 1
        if not t.startswith("--"):
            return None, "other options: %r is not an option (options start with --)" % t
        if t in NIGHT_OPTS:
            return None, "other options: %s: %s" % (t, NIGHT_OPTS[t])
        if "path" in t:
            return None, "other options: %s reads or writes a file: not in a preset (a night names no path outside it)" % t
        if t in taken:
            return None, "other options: %s has its own field" % t
        if known is not None and t not in known:
            return None, "other options: %s is not an option of this FMDT (%s)" % (t, CFG.get("fmdt_bin") or "FMDT")
        out.append(t)
        valued = known[t] if known is not None else (i < len(toks) and not toks[i].startswith("--"))
        if valued:
            if i >= len(toks) or toks[i].startswith("--"):
                return None, "other options: %s needs a value" % t
            out.append(toks[i])
            i += 1
    names = [x for x in out if x.startswith("--")]
    if len(set(names)) != len(names):
        return None, "other options: an option given twice"
    return out, None


def save(p):
    """POST /api/fmdt/preset {preset}: write a preset of the user (a new one, or one of the user again)."""
    clean, err = check(p.get("preset") or {})
    if err:
        return 400, {"error": err}
    old = all_presets().get(clean["name"])
    if old and old["source"] == "shipped":
        return 409, {"error": "%s is a preset shipped with MeteorLink: save it under another name" % clean["name"]}
    if old and not p.get("overwrite"):
        return 409, {"error": "a preset %s exists: overwrite it?" % clean["name"], "exists": True}
    clean["saved"] = iso(time.time())
    d = user_dir()
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, clean["name"] + ".json")
    with open(path + ".tmp", "w") as f:
        json.dump(clean, f, indent=2)
        f.write("\n")
    os.replace(path + ".tmp", path)
    return 200, {"ok": True, "name": clean["name"], "path": path, "presets": listing()}


def delete(p):
    """POST /api/fmdt/preset/delete {name}: a preset of the user (the shipped ones stay)."""
    old = all_presets().get(str(p.get("name") or ""))
    if not old:
        return 404, {"error": "no such preset"}
    if old["source"] != "user":
        return 409, {"error": "a preset shipped with MeteorLink cannot be deleted"}
    try:
        os.remove(old["path"])
    except OSError as e:
        return 500, {"error": "cannot delete %s: %s" % (old["path"], e)}
    return 200, {"ok": True, "presets": listing()}


def listing():
    """What the page shows: every preset (the broken ones with their error), the folders, the bounds of the fields."""
    from meteorlink.recording.fmdtparams import FMDT_MORE, FMDT_PARAMS
    return {"presets": list(all_presets().values()), "shipped_dir": shipped_dir(), "user_dir": user_dir(),
            "params": [{"key": k, "opt": o, "min": r[0], "max": r[1], "int": i} for k, _, o, r, i in FMDT_PARAMS],
            "more": [{"key": k, "opt": o, "min": r[0], "max": r[1], "int": i, "help": h} for k, o, r, i, h in FMDT_MORE]}
