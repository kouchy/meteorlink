"""The camera outside a night, through its driver: apply its settings (configure), and the preview of the live view
(preview: frames in a folder in RAM, of which the driver keeps the newest)."""

import os
import shutil
import signal
import subprocess
import threading
import time

from meteorlink.campaign import drivers, procs as P
from meteorlink.core import CFG, STATE_DIR, iso, read_json, utc_now, write_json
from meteorlink.campaign.night import current_nights
from meteorlink.campaign.procs import scan_procs

PREVIEW_FILE = os.path.join(STATE_DIR, "preview.json")   # the preview running: found again after a restart of Campaign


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
    path = drivers.settings_file(os.path.join(STATE_DIR, "camera_settings_%s.toml" % d["manifest"]["name"]), d, settings)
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
    """POST /api/configure {camera, settings, save_name?}: <driver> configure, the settings that apply to the camera,
    nothing recorded; with save_name, the configuration the camera took is also saved in a file of the driver
    (configure --save, a manifest with save_file), in the configuration folder, listed then in its setting."""
    procs = scan_procs()
    if procs["configure"]:
        return 409, {"error": "a configuration is in progress"}
    d, cam, path, err = _camera(p)
    if err:
        return 400, {"error": err}
    busy = recording(p.get("camera"))
    if busy:
        return 409, {"error": "camera busy: it records the night %s" % busy.get("out")}
    save = None
    if str(p.get("save_name") or "").strip():
        save, err = drivers.save_path(d, p.get("save_name"))
        if err:
            return 400, {"error": err}
        try:
            os.makedirs(os.path.dirname(save), exist_ok=True)
        except OSError as e:
            return 500, {"error": "cannot create %s: %s" % (os.path.dirname(save), e)}
    if procs["preview"]:
        stop_preview(wait=True)
    P.CONFIGURING["on"] = True
    try:
        ok, res = drivers.configure(d, cam["id"], path, save)
    finally:
        P.CONFIGURING["on"] = False
    return 200, {"ok": ok, "applied": res if ok else None, "output": res if not ok else
                 "\n".join("%s = %s" % kv for kv in res.items()), "cmd": "%s configure --camera %s --settings %s%s"
                 % (d["binary"], cam["id"], path, " --save %s" % save if save else ""),
                 "saved": save if ok and save else None, "save_setting": d["manifest"].get("save_file") if save else None,
                 "files": drivers.setting_files(d) if save else None}


def preview_info():
    """The preview running (preview.json, pid alive), else None."""
    i = read_json(PREVIEW_FILE, None)
    if i and P.alive(i.get("pid")):
        P.PREVIEW.update(pid=i["pid"], info=i)
        return i
    P.PREVIEW.update(pid=None, info=None)
    return None


def preview_folder(procs=None):
    i = preview_info()
    return i["folder"] if i else None


def preview_kind(pr=None):
    i = preview_info() or {}
    return ("simulated" if i.get("simulated") else "camera",
            "preview: %s%s" % (i.get("camera_label") or "camera", " (simulated)" if i.get("simulated") else ", REAL CAMERA"))


def night_source_label(night):
    return "night: %s%s, latest frame written on the disk (camera not disturbed)" % (
        night.get("camera") or "camera", " (simulated)" if night.get("simulated") else "")


def preview_state(procs):
    i = preview_info()
    if not i:
        return {"running": False}
    kind, label = preview_kind()
    return {"running": True, "pid": i["pid"], "folder": i["folder"], "end": iso(i.get("end")),
            "remaining_s": i["end"] - time.time() if i.get("end") else None, "kind": kind, "label": label,
            "camera": i.get("camera"), "simulated": i.get("simulated")}


def _reap(proc, folder):
    """Waits for the end of the preview, then removes its folder (only a folder of preview_root)."""
    proc.wait()
    if os.path.realpath(folder).startswith(os.path.realpath(CFG["preview_root"]) + os.sep):
        shutil.rmtree(folder, ignore_errors=True)
    i = read_json(PREVIEW_FILE, None)
    if i and i.get("pid") == proc.pid:
        try:
            os.remove(PREVIEW_FILE)
        except OSError:
            pass


def start_preview(p):
    """POST /api/preview/start {camera, settings, minutes, compress}: <driver> preview into a folder in RAM."""
    procs = scan_procs()
    if procs["preview"] or procs["configure"]:
        return 409, {"error": "camera busy (preview or configuration running)"}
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
    folder = os.path.join(CFG["preview_root"], utc_now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(os.path.join(folder, "acquisition"), exist_ok=True)
    cmd = [d["binary"], "preview", "--camera", cam["id"], "--settings", path, "--out", folder,
           "--duration-min", "%g" % minutes, "--compress", comp]
    log = open(os.path.join(folder, "acquisition", "acquisition.log"), "ab")
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                            cwd=d["dir"])
    info = {"pid": proc.pid, "folder": folder, "camera": p.get("camera"), "driver": d["manifest"]["name"],
            "camera_label": cam.get("model") or cam["id"], "simulated": bool(cam.get("simulated")),
            "start": time.time(), "end": time.time() + minutes * 60, "cmd": cmd}
    write_json(PREVIEW_FILE, info)
    P.PREVIEW.update(pid=proc.pid, info=info)
    threading.Thread(target=_reap, args=(proc, folder), daemon=True).start()
    return 200, {"ok": True, "pid": proc.pid, "folder": folder, "cmd": " ".join(cmd)}


def stop_preview(wait=False):
    i = preview_info()
    pids = [i["pid"]] if i else []
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if wait:
        for _ in range(100):
            if not preview_info():
                break
            time.sleep(0.1)
    return 200, {"ok": True, "signalled": pids}
