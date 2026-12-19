"""Demo mode: the demo videos played by the camera emulator, their analysis and their preparation."""

import os
import shlex
import shutil

from meteorlink.campaign import demo

from meteorlink.core import CFG, DEMO, DEMO_MAX_MIN
from meteorlink.campaign.disks import DEMO_DIRNAME, demo_roots
from meteorlink.campaign.fmdt import DEMO_PRESET, FMDT_PARAMS, check_fmdt_params, preset_values
from meteorlink.campaign.night import current_night
from meteorlink.campaign.runnight import expand_rn, run_night_defaults


def demo_fmdt_cmd(params=None):
    """FMDT command for the timeline markers: the 4 detection settings given (default: demo preset), the other
    options as in run_night.sh."""
    rnd = run_night_defaults()
    v = lambda k, d: expand_rn(rnd.get(k, d))
    params = params or preset_values(DEMO_PRESET)
    opts = [o for o in shlex.split(v("FMDT_OPTS", "--mtn-no-reg")) if not o.startswith("--vid-out")]
    cmd = [CFG["fmdt_bin"]]
    for k, _, opt, _, _ in FMDT_PARAMS:
        cmd += [opt, params[k]]
    return cmd + opts + shlex.split(v("FMDT_EXTRA", ""))


def params_from_query(q):
    d = {k: q[k][0] for k, _, _, _, _ in FMDT_PARAMS if k in q}
    if len(d) != len(FMDT_PARAMS):
        return None
    vals, err = check_fmdt_params(d)
    return vals


def demo_info(q=None):
    lib, an, prep = DEMO["lib"], DEMO["analyzer"], DEMO["prep"]
    params = params_from_query(q or {}) or preset_values(DEMO_PRESET)
    cmd = demo_fmdt_cmd(params)
    done, total = an.analyzed(cmd)
    n, size = 0, 0
    roots = [r for r in demo_roots() if os.path.isdir(r)]
    for root, _, files in (w for r in roots for w in os.walk(r)):
        for f in files:
            try:
                size += os.path.getsize(os.path.join(root, f))
                n += 1
            except OSError:
                pass
    return {"folder": lib.folder, "error": lib.error, "fps": demo.FPS, "videos": lib.summary(), "total": lib.total,
            "tracks": an.tracks(cmd), "analysis": an.state, "analyzed": done, "analyzable": total,
            "fmdt_cmd": " ".join(shlex.quote(c) for c in cmd), "frames_ready": prep.ready(), "prep": prep.state,
            "frames_dir": prep.dir, "night_out": ", ".join(roots) or (demo_roots() or ["(no folder of the nights yet: Machine > Disks and folders)"])[0], "night_outs": roots,
            "night_data_gb": size / 1e9, "night_files": n,
            "max_min": DEMO_MAX_MIN, "params": params}


def demo_analyze(p):
    if not DEMO["lib"].summary():
        return 404, {"error": DEMO["lib"].error or "no video in %s" % DEMO["lib"].folder}
    params = None
    if p.get("fmdt_params"):
        params, err = check_fmdt_params(p["fmdt_params"])
        if err:
            return 400, {"error": err}
    if not DEMO["analyzer"].start(demo_fmdt_cmd(params), force=bool(p.get("force"))):
        return 409, {"error": "analysis already running"}
    return 200, {"ok": True}


def demo_prepare(p):
    if not DEMO["lib"].summary():
        return 404, {"error": DEMO["lib"].error or "no video in %s" % DEMO["lib"].folder}
    if not shutil.which("ffmpeg"):
        return 500, {"error": "ffmpeg not installed"}
    if not DEMO["prep"].start():
        return 409, {"error": "preparation already running"}
    return 200, {"ok": True}


def demo_cleanup(p):
    """Delete the data written by demo nights (only the dashboard's own demo folders)."""
    night, _, _ = current_night()
    if night["running"] and night.get("demo"):
        return 409, {"error": "a demo night is running: stop it first"}
    removed = []
    for root in demo_roots() + [DEMO["logs_root"]]:
        if os.path.isdir(root) and os.path.basename(root) in (DEMO_DIRNAME, "demo_night_logs"):
            shutil.rmtree(root, ignore_errors=True)
            removed.append(root)
    return 200, {"ok": True, "removed": removed}
