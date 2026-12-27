"""The camera outside a night, through its driver: apply its settings (configure), and the preview of the live view
(preview: frames in a folder in RAM, of which the driver keeps the newest). A preview per camera: several cameras
can be previewed at once (STATE_DIR/previews/<id>.json each, the id made of the camera key)."""

import hashlib
import os
import re
import shutil
import signal
import subprocess
import threading
import time

from meteorlink.campaign import drivers, procs as P
from meteorlink.core import CFG, STATE_DIR, iso, read_json, utc_now, write_json
from meteorlink.campaign.night import current_nights
from meteorlink.campaign.procs import scan_procs



def preview_id(key):
    """The id of the preview of a camera key: its file, its folder (never a path made of what a request sent)."""
    return hashlib.sha1(str(key).encode()).hexdigest()[:12]


def preview_file(key):
    return os.path.join(P.PREVIEWS_DIR, preview_id(key) + ".json")


def _camera(p):
    """(driver, camera, settings path, error) of the camera and settings a request names."""
    d, cam = drivers.camera(p.get("camera"), fresh=True)
    if not d:
        return None, None, None, "choose a camera"
    if not cam:
        return d, None, None, "camera %s: the %s driver does not see it now" % (p.get("camera"), d["manifest"]["name"])
    settings, err = drivers.check_settings(d, p.get("settings") or {})
    if err:
        return d, cam, None, err
    path = drivers.settings_file(os.path.join(STATE_DIR, "camera_settings_%s_%s.toml" % (d["manifest"]["name"],
                                                                                          preview_id(p.get("camera")))),
                                 d, settings)   # a file per camera: two previews of one driver at once
    return d, cam, path, None


def set_camera_name(p):
    """POST /api/camera/name {key, name}: the name of a camera on this machine (camnames); empty: its own again."""
    from meteorlink.campaign import camnames
    return camnames.set_name(p.get("key"), p.get("name"), drivers.cameras())


def recording(key):
    """The night of the camera key ("driver:id") when it records now (or stops), else None. A night of the runner of
    before knew one camera only: it keeps every camera busy."""
    return next((n for n, _, _ in current_nights() if (n["running"] or n.get("stopping"))
                 and (not n.get("camera_key") or n.get("camera_key") == key)), None)


def configure_camera(p):
    """POST /api/configure {camera, settings, save_name?, reset?}: <driver> configure, the settings that apply to the
    camera, nothing recorded; with reset (a driver with reset = true), its controls are first put back to their defaults; with save_name, the configuration the camera took is also saved in a file of the driver
    (configure --save, a manifest with save_file), in the configuration folder, listed then in its setting."""
    procs = scan_procs(fresh=True)
    if procs["configure"]:
        return 409, {"error": "a configuration is in progress"}
    d, cam, path, err = _camera(p)
    if err:
        return 400, {"error": err}
    busy = recording(p.get("camera"))
    if busy:
        return 409, {"error": "camera busy: it records the night %s" % busy.get("out")}
    reset = bool(p.get("reset"))
    if reset and not d["manifest"].get("reset"):
        return 400, {"error": "the %s driver has no reset" % d["manifest"]["name"]}
    save = None
    if str(p.get("save_name") or "").strip():
        save, err = drivers.save_path(d, p.get("save_name"))
        if err:
            return 400, {"error": err}
        try:
            os.makedirs(os.path.dirname(save), exist_ok=True)
        except OSError as e:
            return 500, {"error": "cannot create %s: %s" % (os.path.dirname(save), e)}
    if preview_info(p.get("camera")):
        stop_preview(wait=True, camera=p.get("camera"))   # the preview of this camera (those of the others go on)
    P.CONFIGURING["on"] = True
    try:
        ok, res = drivers.configure(d, cam["id"], path, save, reset)
    finally:
        P.CONFIGURING["on"] = False
    return 200, {"ok": ok, "applied": res if ok else None, "output": res if not ok else
                 "\n".join("%s = %s" % kv for kv in res.items()), "cmd": "%s configure --camera %s --settings %s%s%s"
                 % (d["binary"], cam["id"], path, " --save %s" % save if save else "", " --reset" if reset else ""),
                 "saved": save if ok and save else None, "save_setting": d["manifest"].get("save_file") if save else None,
                 "files": drivers.setting_files(d) if save else None}


def previews():
    """The previews running, the oldest first."""
    return P.preview_infos()


def preview_info(camera=None):
    """The preview of this camera key when it runs, else None; with no key, the oldest preview running."""
    L = previews()
    if camera is None:
        return L[0] if L else None
    return next((i for i in L if i.get("camera") == camera), None)


def preview_folder(procs=None, camera=None):
    i = preview_info(camera)
    return i["folder"] if i else None


def preview_kind(pr=None):
    i = (pr or {}).get("preview") or preview_info() or {}
    return ("simulated" if i.get("simulated") else "camera",
            "preview: %s%s" % (i.get("camera_name") or i.get("camera_label") or "camera",
                               " (simulated)" if i.get("simulated") else ", REAL CAMERA"))


def night_source_label(night):
    return "night: %s%s, latest frame written on the disk (camera not disturbed)" % (
        night.get("camera") or "camera", " (simulated)" if night.get("simulated") else "")


def _one_state(i):
    kind, label = preview_kind({"preview": i})
    return {"running": True, "pid": i["pid"], "folder": i["folder"], "end": iso(i.get("end")),
            "remaining_s": i["end"] - time.time() if i.get("end") else None, "kind": kind, "label": label,
            "camera": i.get("camera"), "camera_name": i.get("camera_name"), "simulated": i.get("simulated")}


def preview_state(procs):
    """The oldest preview running (what the pages of before read), and list: every preview running."""
    L = [_one_state(i) for i in previews()]
    return dict(L[0], list=L) if L else {"running": False, "list": []}


def _reap(proc, folder, file):
    """Waits for the end of the preview, then removes its folder (only a folder of preview_root) and its file."""
    proc.wait()
    if os.path.realpath(folder).startswith(os.path.realpath(CFG["preview_root"]) + os.sep):
        from meteorlink.campaign import disks
        # its program is gone, so nothing says any more that this folder is written: it may have been marked read only
        # since (--preview-root in a folder of the nights). Then what is left of the preview stays there
        with disks.CHANGE:
            try:
                closed = disks.refusal(folder)
            except Exception as e:
                closed = str(e)
            if not closed:
                shutil.rmtree(folder, ignore_errors=True)
    i = read_json(file, None)
    if i and i.get("pid") == proc.pid:
        try:
            os.remove(file)
        except OSError:
            pass


PREVIEW_EARLY_S = 1.5   # how long a new preview is watched before it is said running


def early_error(log):
    """What a driver that stopped at once said last: its lines of error, else its last lines (a short text)."""
    try:
        with open(log, errors="replace") as f:
            lines = [x.strip() for x in f.read()[-4000:].splitlines() if x.strip()]
    except OSError:
        return ""
    bad = [x for x in lines if re.search(r"\(EE\)|error|cannot|denied|failed", x, re.I)]
    return " / ".join((bad or lines)[-2:])[:400]


def start_preview(p):
    """POST /api/preview/start {camera, settings, minutes, compress}: <driver> preview into a folder in RAM. Each
    camera its own preview, several at once; the preview of this camera already running starts again with these
    settings."""
    procs = scan_procs(fresh=True)
    if procs["configure"]:
        return 409, {"error": "camera busy (a configuration is running)"}
    d, cam, path, err = _camera(p)
    if err:
        return 400, {"error": err}
    if recording(p.get("camera")):
        return 409, {"error": "this camera records a night: the live view (Monitor) reads its segments, no preview needed"}
    if procs["viewer"] and not cam.get("simulated"):
        return 409, {"error": "Pylon Viewer is running: close it first"}
    try:
        minutes = max(0.2, min(30.0, float(p.get("minutes", 10))))
    except (TypeError, ValueError):
        return 400, {"error": "minutes: a number"}
    comp = str(p.get("compress") or "none").strip()
    if comp not in d["manifest"]["codecs"]:
        return 400, {"error": "compression %s: the %s driver writes %s" % (comp, d["manifest"]["name"],
                                                                           ", ".join(d["manifest"]["codecs"]))}
    from meteorlink.campaign import disks   # (here only: disks.py is heavier)
    closed = disks.refusal(CFG["preview_root"])   # in RAM, unless the server was told another folder (--preview-root)
    if closed:
        return 403, {"error": "the folder of the previews: " + closed}
    if preview_info(p.get("camera")):   # this camera again, with these settings (all checked above)
        stop_preview(wait=True, camera=p.get("camera"))
        if preview_info(p.get("camera")):
            return 409, {"error": "the preview of this camera does not stop: try again in a few seconds"}
    with disks.CHANGE:   # asked again, and the preview known (its file) before the mark of its folder can change
        return _start_preview(p, d, cam, path, minutes, comp)


def _start_preview(p, d, cam, path, minutes, comp):
    from meteorlink.campaign import disks
    closed = disks.refusal(CFG["preview_root"])
    if closed:
        return 403, {"error": "the folder of the previews: " + closed}
    if preview_info(p.get("camera")):   # (asked twice at once: the second would hide the first, which goes on)
        return 409, {"error": "a preview of this camera starts already"}
    folder = os.path.join(CFG["preview_root"], "%s_%s" % (utc_now().strftime("%Y%m%d_%H%M%S"), preview_id(p.get("camera"))))
    os.makedirs(os.path.join(folder, "acquisition"), exist_ok=True)
    cmd = [d["binary"], "preview", "--camera", cam["id"], "--settings", path, "--out", folder,
           "--duration-min", "%g" % minutes, "--compress", comp]
    log = open(os.path.join(folder, "acquisition", "acquisition.log"), "ab")
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                            cwd=d["dir"])
    info = {"pid": proc.pid, "folder": folder, "camera": p.get("camera"), "driver": d["manifest"]["name"],
            "camera_label": cam.get("model") or cam["id"], "camera_name": next((c.get("name") for c in drivers.cameras() if c.get("key") == p.get("camera")), None),
            "simulated": bool(cam.get("simulated")), "start": time.time(), "end": time.time() + minutes * 60, "cmd": cmd}
    t0 = time.time()
    while proc.poll() is None and time.time() - t0 < PREVIEW_EARLY_S:   # a driver that cannot open the camera stops at once
        time.sleep(0.1)
    if proc.returncode is not None:
        log.close()
        tail = early_error(os.path.join(folder, "acquisition", "acquisition.log"))
        shutil.rmtree(folder, ignore_errors=True)
        return 500, {"error": "the %s driver stopped at once (exit code %s)%s" % (d["manifest"]["name"], proc.returncode,
                                                                                ": " + tail if tail else "")}
    file = preview_file(p.get("camera"))
    os.makedirs(P.PREVIEWS_DIR, exist_ok=True)
    write_json(file, info)
    threading.Thread(target=_reap, args=(proc, folder, file), daemon=True).start()
    return 200, {"ok": True, "pid": proc.pid, "folder": folder, "cmd": " ".join(cmd)}


def stop_preview(wait=False, camera=None):
    """Stops the preview of this camera key, or every preview (camera None)."""
    L = [i for i in previews() if camera is None or i.get("camera") == camera]
    pids = [i["pid"] for i in L]
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if wait:
        for _ in range(100):
            if not any(i["pid"] in pids for i in previews()):
                break
            time.sleep(0.1)
    return 200, {"ok": True, "signalled": pids}
