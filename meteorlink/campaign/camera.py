"""Camera: configuration (--configure-only), .pfs files and black level, preview acquisition when no night runs."""

import glob
import os
import re
import shlex
import shutil
import signal
import subprocess
import threading
import time

from meteorlink.review import segz

from meteorlink.campaign.checks import NO_CAMERA, check_camera_usb
from meteorlink.core import CFG, DEMO, PFS_DIR, STATE_DIR, disk_free_gb, iso, run, utc_now
from meteorlink.campaign.night import current_night
from meteorlink.campaign.procs import arg_value, scan_procs
from meteorlink.campaign.runnight import DEFAULT_CAM_OPTS, DEFAULT_EXPOSURE_US, SAFE_OPTS_RE, acq_codecs, emulator_args, emulator_params


def configure_camera(p):
    p = emulator_params(p)
    p, err = with_black_level(p)
    if err:
        return 400, {"error": err}
    _, procs, _ = current_night()
    if procs["acq"] or procs["run_night"] or procs["configure"]:
        return 409, {"error": "camera busy: an acquisition is running"}
    if not p.get("emulator") and not check_camera_usb()["ok"]:
        return 409, {"error": NO_CAMERA}
    if procs["preview"]:
        stop_preview(wait=True)
    opts = p.get("cam_opts") or ""
    if not SAFE_OPTS_RE.match(opts):
        return 400, {"error": "forbidden character in camera options"}
    cmd = [os.path.join(CFG["acq_dir"], "basler_meteor_night"), "--configure-only"]
    pfs = (p.get("cam_pfs") or "").strip()
    if pfs:
        cmd += ["--config", pfs]
    cmd += emulator_args(shlex.split(opts), p.get("emulator"))
    save = (p.get("save_name") or "").strip()
    if save:
        if not re.fullmatch(r"[A-Za-z0-9_\-.]+", save):
            return 400, {"error": "bad file name"}
        if not save.endswith(".pfs"):
            save += ".pfs"
        os.makedirs(PFS_DIR, exist_ok=True)
        save = os.path.join(PFS_DIR, save)
        cmd += ["--save-pfs", save]
    env = dict(os.environ)
    if p.get("emulator"):
        env["PYLON_CAMEMU"] = "1"
    rc, out = run(cmd, timeout=90, env=env)
    return 200, {"ok": rc == 0, "rc": rc, "cmd": " ".join(shlex.quote(c) for c in cmd), "output": out,
                 "saved": save if rc == 0 and save else None}


BLACK_LINE_RE = re.compile(r"^(BlackLevel\t(?:\{[^}\n]*\}\t)?)(\S+)[ \t]*$", re.M)   # "BlackLevel<TAB>{BlackLevelSelector=All}<TAB>0.00000"


def pfs_black(path):
    """Black level written in a camera .pfs file (grey levels of the sensor), None when it has none or cannot be read."""
    try:
        with open(path, errors="replace") as f:
            m = BLACK_LINE_RE.search(f.read())
        return float(m.group(2)) if m else None
    except (OSError, ValueError):
        return None


def with_black_level(p):
    """A black level given in the form (black_level, empty = the value of the .pfs). The acquisition program has no
    option for it: the .pfs is copied in the state directory with its BlackLevel lines replaced, and that copy is loaded
    instead. Returns (p, error). Not for the emulator nor the demo videos, which load their own .pfs."""
    v = str(p.get("black_level") if p.get("black_level") is not None else "").strip()
    if not v or p.get("demo") or p.get("emulator"):
        return p, None
    try:
        b = float(v)
    except ValueError:
        return p, "black level: not a number (%s)" % v[:20]
    if not (0 <= b <= 65535) or b != b:
        return p, "black level out of range: %s" % v[:20]
    pfs = (p.get("cam_pfs") or "").strip()
    if not pfs or not os.path.isfile(pfs):
        return p, "a black level needs a camera .pfs file: it is written in a copy of it"
    try:
        with open(pfs, errors="replace") as f:
            txt = f.read()
        try:
            if [float(m.group(2)) for m in BLACK_LINE_RE.finditer(txt)].count(b) == len(BLACK_LINE_RE.findall(txt)) > 0:
                return p, None   # every BlackLevel line of the file already has this value: the file is used as it is
        except ValueError:
            pass
        new, n = BLACK_LINE_RE.subn(lambda m: m.group(1) + "%.5f" % b, txt)
        if not n:
            return p, "no BlackLevel line in %s: set it in the camera options or in another .pfs" % os.path.basename(pfs)
        folder = os.path.join(STATE_DIR, "pfs_black")
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, "%s.black%g.pfs" % (os.path.splitext(os.path.basename(pfs))[0], b))
        with open(out + ".tmp", "w") as f:
            f.write(new)
        os.replace(out + ".tmp", out)
    except OSError as e:
        return p, "black level: cannot write the copy of the .pfs (%s)" % e
    return dict(p, cam_pfs=out), None


def list_pfs():
    files = sorted(glob.glob(os.path.join(CFG["acq_dir"], "*.pfs")) + glob.glob(os.path.join(PFS_DIR, "*.pfs")))
    return files


PREVIEW = {"lock": threading.Lock(), "thread": None}


def preview_folder(procs):
    for pr in procs["preview"]:
        d = arg_value(pr["argv"], "--out-dir")
        if d:
            return d
    return None


def preview_kind(pr):
    """What a preview shows: the demo videos, the emulator test pattern or the real camera."""
    if DEMO and arg_value(pr["argv"], "--config") == DEMO["prep"].pfs:
        return "demo", "preview: demo videos (camera emulator, camera not used)"
    if "PYLON_CAMEMU" in pr.get("env", {}):
        return "emulator", "preview: camera emulator test pattern (camera not used)"
    return "camera", "preview: REAL CAMERA"


def night_source_label(night):
    if night.get("demo"):
        return "demo night: recorded videos (camera emulator), read from the raw files"
    if night.get("emulator"):
        return "night: camera emulator, read from the raw files"
    return "night: real camera, latest frame written on the disk (camera not disturbed)"


def preview_state(procs):
    if not procs["preview"]:
        return {"running": False}
    pr = procs["preview"][0]
    dur = arg_value(pr["argv"], "--duration-min")
    end = pr["start"] + float(dur) * 60 if dur and pr["start"] else None
    kind, label = preview_kind(pr)
    return {"running": True, "pid": pr["pid"], "folder": preview_folder(procs), "end": iso(end),
            "remaining_s": end - time.time() if end else None, "kind": kind, "label": label}


def _prune_preview(proc, folder):
    """Keep only the 2 newest segments while the preview runs, delete the preview folder at the end."""
    while proc.poll() is None:
        segs = segz.list_segments(folder)   # compressed or not
        for s in segs[:-2]:
            for p in (os.path.splitext(s)[0] + ".bin", os.path.splitext(s)[0] + segz.EXT, segz.csv_path(s)):
                try:
                    os.remove(p)
                except OSError:
                    pass
        time.sleep(1)
    # only our own RAM folder under preview_root
    if os.path.realpath(folder).startswith(os.path.realpath(CFG["preview_root"]) + os.sep):
        shutil.rmtree(folder, ignore_errors=True)


def start_preview(p):
    p = emulator_params(p)
    p, err = with_black_level(p)
    if err:
        return 400, {"error": err}
    night, procs, _ = current_night()
    if night["running"]:
        return 409, {"error": "a night is running: the live view reads its raw segments, no preview needed"}
    if procs["preview"] or procs["configure"]:
        return 409, {"error": "camera busy (preview or configuration running)"}
    if p.get("demo"):  # the demo videos through the camera emulator (RAM only, nothing on the disk)
        if not DEMO["prep"].ready():
            return 409, {"error": "the demo night is not prepared: Start tab -> tick Demo night -> Prepare demo night"}
        p = dict(p, cam_pfs=DEMO["prep"].pfs, cam_opts="--fps 25", emulator=True)
    if procs["viewer"] and not p.get("emulator"):
        return 409, {"error": "Pylon Viewer is running: close it first"}
    if not p.get("emulator") and not check_camera_usb()["ok"]:
        return 409, {"error": NO_CAMERA}
    opts = p.get("cam_opts") or DEFAULT_CAM_OPTS
    if not SAFE_OPTS_RE.match(opts):
        return 400, {"error": "forbidden character in camera options"}
    minutes = max(0.5, min(30.0, float(p.get("minutes", 10))))
    folder = os.path.join(CFG["preview_root"], utc_now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(folder, exist_ok=True)
    free, _ = disk_free_gb(folder)
    cmd = [os.path.join(CFG["acq_dir"], "basler_meteor_night")]
    pfs = (p.get("cam_pfs") or "").strip()
    if pfs:
        cmd += ["--config", pfs]
    elif "--exposure-us" not in opts:  # as run_night.sh: the exposure comes from the .pfs, else this one
        cmd += ["--exposure-us", str(DEFAULT_EXPOSURE_US)]
    if "--pixel-format" not in opts:  # run_night.sh no longer puts it in CAM_OPTS
        opts += " --pixel-format " + ("Mono8" if p.get("emulator") else (p.get("pixel_format") or "Mono12p"))
    cmd += emulator_args(shlex.split(opts), p.get("emulator")) + ["--out-dir", folder, "--segment-s", "2", "--duration-min", str(minutes),
                                "--ram-mb", "512", "--status-s", "5",
                                "--min-free-gb", "%.1f" % max(0.5, (free or 2) - 1.5)]
    comp = str(p.get("compress") or "none").strip()   # the preview can write compressed segments too: a way to try it
    if comp in ("zstd", "lz4"):
        if comp not in acq_codecs():
            return 400, {"error": "the acquisition program of this machine cannot write %s segments" % comp}
        cmd += ["--compress", comp]
    elif comp != "none":
        return 400, {"error": "compression must be none, zstd or lz4"}
    env = dict(os.environ)
    if p.get("emulator"):
        env["PYLON_CAMEMU"] = "1"
    log = open(os.path.join(folder, "acquisition.log"), "ab")
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True,
                            cwd=CFG["acq_dir"])
    t = threading.Thread(target=_prune_preview, args=(proc, folder), daemon=True)
    t.start()
    PREVIEW["thread"] = t
    return 200, {"ok": True, "pid": proc.pid, "folder": folder, "cmd": " ".join(shlex.quote(c) for c in cmd)}


def stop_preview(wait=False):
    procs = scan_procs()
    pids = [pr["pid"] for pr in procs["preview"]]
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if wait:
        for _ in range(100):
            if not scan_procs()["preview"]:
                break
            time.sleep(0.1)
    return 200, {"ok": True, "signalled": pids}
