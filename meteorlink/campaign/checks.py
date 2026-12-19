"""Checks of the machine before a night: clock, GPS, camera on USB, and the pre-flight list."""

import json
import os
import re
import shutil

from meteorlink.review import segz
from meteorlink.machine import timesource

from meteorlink.core import CFG, Cached, GB_PER_HOUR, run
from meteorlink.campaign.disks import default_folder, folders, night_dir, write_folder
from meteorlink.campaign.procs import scan_procs
from meteorlink.campaign.runnight import default_night


CHOSEN_NOTE = {"internet": "Internet chosen as the time source: in the field choose the GPS (Machine tab, Chrony); ",
               "both": "no single time source chosen (GPS and Internet both possible): choose one (Machine tab, Chrony); ",
               "none": "no time source can be followed: choose one (Machine tab, Chrony); "}


def check_clock():
    rc, out = run(["chronyc", "tracking"], timeout=5)
    tr = {}
    for line in out.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            tr[k.strip()] = v.strip()
    rc2, src = run(["chronyc", "-n", "sources"], timeout=5)
    selected = None
    for line in src.splitlines():
        if len(line) > 2 and line[1] == "*":
            selected = line[2:].split()[0]
    offset = None
    m = re.match(r"([\d.]+) seconds (fast|slow)", tr.get("System time", ""))
    if m:
        offset = float(m.group(1)) * (1 if m.group(2) == "fast" else -1)
    leap = tr.get("Leap status", "?")
    chosen = timesource.config()["mode"]   # gps | internet | both | none (Machine tab, section Chrony)
    follows = None
    if rc2 == 0 and chosen in ("gps", "internet"):
        follows = (selected == "GPS") if chosen == "gps" else (selected not in (None, "GPS"))
    return {
        "ok": rc == 0 and leap == "Normal",
        "available": rc == 0,
        "leap": leap,
        "reference": tr.get("Reference ID", "?"),
        "stratum": tr.get("Stratum"),
        "offset_s": offset,
        "selected_source": selected,
        "gps_selected": selected == "GPS",
        "chosen": chosen,                 # the source chosen on the Machine tab
        "follows_choice": follows,        # chrony follows it now (None: no single source chosen, or chronyc failed)
        "tracking": out.strip(),
        "sources": src.strip(),
    }


def check_gps():
    rc, out = run(["gpspipe", "-w", "-n", "12"], timeout=6)
    tpv, sky = None, None
    for line in out.splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("class") == "TPV":
            tpv = o
        elif o.get("class") == "SKY" and ("satellites" in o or "nSat" in o or sky is None):
            sky = o
    r = {"available": rc in (0, 124) and tpv is not None, "mode": 0, "fix": "no data"}
    if tpv:
        mode = int(tpv.get("mode", 0))
        r.update(mode=mode, fix={0: "unknown", 1: "no fix", 2: "2D fix", 3: "3D fix"}.get(mode, str(mode)),
                 lat=tpv.get("lat"), lon=tpv.get("lon"), alt=tpv.get("altMSL", tpv.get("alt")),
                 time=tpv.get("time"))
    if sky:
        sats = sky.get("satellites") or []
        r["sats_seen"] = sky.get("nSat", len(sats) if sats else None)
        r["sats_used"] = sky.get("uSat", sum(1 for s in sats if s.get("used")) if sats else None)
    if rc not in (0, 124):
        r["error"] = out.strip()[-300:]
    r["ok"] = r["mode"] >= 2
    return r


def check_camera_usb():
    rc, out = run(["lsusb"], timeout=5)
    lines = [l for l in out.splitlines() if "2676:" in l]
    return {"ok": any("2676:ba02" in l for l in lines), "devices": lines}


CLOCK = Cached(10, check_clock)
CAM_USB = Cached(4, check_camera_usb)
NO_CAMERA = "camera 2676:ba02 not seen on USB: plug it in (or tick the Pylon camera emulator)"
GPS = Cached(20, check_gps)


def preflight(pixfmt="Mono12p", hours=None, folder=None, night=None):
    checks = []

    def add(name, level, detail):
        checks.append({"name": name, "level": level, "detail": detail})

    procs = scan_procs()
    rate = GB_PER_HOUR.get(pixfmt, 308)
    fl = [f for f in folders() if f["write"]]
    chosen = write_folder(folder) if folder else default_folder()
    for f in fl:   # the chosen folder of the nights (checked), the others for information
        is_chosen = bool(chosen) and f["key"] == chosen["key"]
        name = "Folder %s%s" % (f["name"], " (chosen)" if is_chosen else "")
        if f["state"] == "ok":
            h = max(0.0, f["free_gb"] - 20) / rate if f["free_gb"] is not None else 0.0
            lvl = "ok" if (hours is None or h >= hours) and h > 2 else ("warn" if h > 1 else "error")
            add(name, lvl if is_chosen else "ok", "%s, %.0f GB free of %.0f GB -> %.1f h of %s at ~%d GB/h%s"
                % (f["path"], f["free_gb"] or 0, f["total_gb"] or 0, h, pixfmt, rate,
                   "" if hours is None or not is_chosen else " (needed: %.1f h)" % hours))
        elif f["default"] or (folder and f["path"] == folder):
            add(name, "error", "%s (Machine > Disks and folders)" % f["state"])
    if not fl:
        add("Folder of the nights", "error", "none can be written: choose one in Machine > Disks and folders")
    elif not chosen:
        add("Folder of the nights", "error", "%s cannot be written now" % (folder or "the default folder"))
    # the night folder the launch would write to (Start form; by default the night of today)
    for n in [night if night and re.match(r"^[\w-]{1,32}$", night) else default_night()]:
        d = night_dir(n, chosen["path"]) if chosen else None
        segs = len(segz.list_segments(d)) if d else 0
        if segs:
            add("Night folder %s" % n, "warn", "%s already contains %d raw segments (a new launch appends)" % (d, segs))
    c = check_clock()
    if not c["available"]:
        add("Clock (chrony)", "error", "chronyc not available")
    else:
        lvl = "ok" if c["ok"] and c["follows_choice"] and c["chosen"] == "gps" else ("warn" if c["ok"] else "error")
        add("Clock (chrony)", lvl, "%sleap=%s, selected source=%s, reference=%s, offset=%s ms"
            % (CHOSEN_NOTE.get(c["chosen"], "") if c["follows_choice"] is not False else
               "chrony does not follow the chosen source (%s); " % c["chosen"],
               c["leap"], c["selected_source"], c["reference"],
               "?" if c["offset_s"] is None else "%.1f" % (c["offset_s"] * 1000)))
    g = check_gps()
    add("GPS", "ok" if g.get("mode", 0) == 3 else ("warn" if g.get("mode", 0) == 2 else "error"),
        "%s%s%s" % (g.get("fix"),
                    ", lat %.5f lon %.5f alt %.0f m" % (g["lat"], g["lon"], g.get("alt") or 0) if g.get("lat") else "",
                    ", %s/%s satellites used/seen" % (g.get("sats_used"), g.get("sats_seen"))
                    if g.get("sats_seen") is not None else ""))
    cam = check_camera_usb()
    add("Camera USB", "ok" if cam["ok"] else "error",
        "; ".join(cam["devices"]) if cam["devices"] else "no Basler device (2676:ba02) on USB")
    add("Pylon Viewer", "error" if procs["viewer"] else "ok",
        "running (pid %s): close it, only one application can open the camera" % procs["viewer"][0]["pid"]
        if procs["viewer"] else "not running")
    busy = procs["acq"] + procs["preview"] + procs["configure"] + procs["run_night"]
    add("Camera free", "error" if busy else "ok",
        "in use by: " + ", ".join("%s (%d)" % (os.path.basename(p["argv"][0]), p["pid"]) for p in busy)
        if busy else "no acquisition running")
    acq_bin = os.path.join(CFG["acq_dir"], "basler_meteor_night")
    fmdt_bin = CFG["fmdt_bin"]
    for name, p in (("basler_meteor_night", acq_bin), ("FMDT", fmdt_bin),
                    ("run_night.sh", os.path.join(CFG["acq_dir"], "run_night.sh"))):
        add(name, "ok" if os.access(p, os.X_OK) else "error", p if os.access(p, os.X_OK) else "%s not found" % p)
    try:
        with open("/sys/module/usbcore/parameters/usbfs_memory_mb") as f:
            mb = int(f.read())
        add("usbfs memory", "ok" if mb >= 1000 or mb == 0 else "warn", "%d MB" % mb)
    except (OSError, ValueError):
        pass
    add("tmux", "ok" if shutil.which("tmux") else "error", shutil.which("tmux") or "not installed")
    rc, out = run(["loginctl", "show-user", str(os.getuid()), "-p", "Linger"], timeout=5)
    if "Linger=no" in out:
        add("Session", "warn", "linger is off: do not log out of ALL sessions (RDP + SSH) during the night "
                               "(disconnecting is fine). 'loginctl enable-linger' removes this risk")
    return checks
