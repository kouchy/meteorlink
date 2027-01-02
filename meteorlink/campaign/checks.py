"""Checks of the machine before a night: clock, GPS, the camera through its driver, and the pre-flight list."""

import json
import os
import re
import shutil

from meteorlink.recording import layout, vidseg
from meteorlink.machine import timesource
from meteorlink.machine.power import usb_power

from meteorlink.core import CFG, Cached, GB_PER_HOUR, STATE_DIR, disk_free_gb, run
from meteorlink.campaign import nightrun
from meteorlink.campaign.disks import custom_out, default_folder, folders, night_dir, write_folder
from meteorlink.campaign.procs import scan_procs
from meteorlink.campaign.nightname import default_night

EVENTS_SHARE = 0.05   # meteors only: what the events of a night are counted as, of its raw data (2 to 5 % measured)


CHOSEN_NOTE = {"internet": "Internet chosen as the time source: in the field choose the GPS (Machine tab, Time); ",
               "both": "no single time source chosen (GPS and Internet both possible): choose one (Machine tab, Time); ",
               "manual": "manual time source: chrony follows nothing, the clock is set by hand (Machine tab, Time); ",
               "none": "no time source can be followed: choose one (Machine tab, Time); "}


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
    conf = timesource.config()
    chosen = conf["mode"]   # gps | internet | manual | both | none (Machine tab, section Time)
    follows = None
    if rc2 == 0 and chosen in ("gps", "internet"):
        follows = (selected == "GPS") if chosen == "gps" else (selected not in (None, "GPS"))
    ok, installed = rc == 0 and leap == "Normal", rc == 0 or shutil.which("chronyc") is not None
    sys_sync = None if rc == 0 else system_sync()
    # the one answer to "can the clock be trusted" (the night runner asks the same, nightrun.Runner.look): by chrony, by
    # hand, or not. Manual mode without chrony: nothing sets the clock but the hand, whatever systemd says
    t = timesource.trust(ok if installed else None if chosen == "manual" else sys_sync, followed=selected, mode=chosen,
                         local=timesource.LOCAL_REF in tr.get("Reference ID", ""))
    why = t["why"]
    if t["good"] is not True and not t["manual"]:   # (said as it is here: trust() knows only whether chrony says so)
        why = "chronyc does not answer (is the service chrony running?)" if installed and rc != 0 else why if installed else \
            {False: "the system says the clock is not synchronized (chrony is not installed)"}.get(sys_sync, "%s (chrony is not installed)" % timesource.SILENT)
    hand, far = t["manual"], None
    if hand and rc2 == 0:   # manual mode: what the best source that is only watched says of the clock set by hand
        rc3, csv = run(["chronyc", "-n", "-c", "sources"], timeout=5)
        far = timesource.watched(csv) if rc3 == 0 else None
    return {
        "ok": ok,
        "good": t["good"],                # the clock can be trusted: True, False, None (nothing tells)
        "by": "system" if t["by"] == "chrony" and not ok else t["by"],   # chrony | manual | system (no chrony) | None
        "why": why,                       # what is wrong, when it is not good
        # the clock set by hand (manual mode): what it is worth, whether it was set long ago, the best source that is only
        # watched and whether it sees the clock far from its time, the hardware clock that keeps it and its battery
        "manual": hand and dict(hand, old=bool(hand["valid"] and hand["age_s"] is not None and hand["age_s"] > timesource.OLD_S),
                                watched=far, far=timesource.far_off(far), rtc=timesource.rtc_there(), battery=timesource.rtc_battery()),
        "available": rc == 0,
        "installed": installed,           # not installed: nothing to check; installed and silent: a fault
        "system_sync": sys_sync,          # what systemd says of the clock, where chrony does not
        "leap": leap,
        "reference": tr.get("Reference ID", "?"),
        "stratum": tr.get("Stratum"),
        "offset_s": offset,
        "selected_source": selected,
        "gps_selected": selected == "GPS",
        "chosen": chosen,                 # the source chosen on the Machine tab
        "follows_choice": follows,        # chrony follows it now (None: no single source chosen, or chronyc failed)
        "rtc_kept": conf["rtc_kept"],     # chrony sets the clock the machine keeps while it is off (None: not known, none)
        "chrony_conf": conf["chrony_conf"],
        "tracking": out.strip(),
        "sources": src.strip(),
    }


def gps_set_up():
    """A GPS is a time source of this machine: its refclock is in the files of chrony (install step chrony-gps)."""
    try:
        return bool(timesource.config()["gps_configured"])
    except (OSError, KeyError, ValueError):
        return True


def system_sync():
    """What systemd says of the clock where there is no chrony: True (synchronized), False, None (not known)."""
    rc, out = run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"], timeout=5)
    return {"yes": True, "no": False}.get(out.strip()) if rc == 0 else None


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


CLOCK = Cached(10, check_clock)
GPS = Cached(20, check_gps)


def camera_seen(key):
    """The camera of a night ("driver:id") was seen by its driver at its last probe: True, False, or None when the
    driver cannot say or has not looked yet. Never waits: the probe is made again in the background
    (drivers.probe_cached), the status of the night is asked at each refresh of the page."""
    from meteorlink.campaign import drivers
    name = (key or "").partition(":")[0]
    if not drivers.get(name):
        return None
    p = drivers.probe_cached(name)
    if p is None or p["error"]:
        return None
    cid = key.partition(":")[2]
    return any(drivers.same_camera(c["id"], cid) for c in p["cameras"])


def preflight(camera=None, settings=None, hours=None, folder=None, night=None, keep_gb=None, out=None, schedule=False, keep_mode=None):
    """The checks before a night, for the camera and settings of the Start form: the folders of the nights and their
    free space, the night folder, the clock and the GPS, the camera (the checks of its driver), FMDT, systemd.
    keep_mode: what Start asks to keep, as it sends it ({keep, keep_margin_s, keep_buffer_min, segment_s, fmdt_off,
    fmdt_preset, codec, codec_speed, age_days, age_free_gb, age_codec, age_speed}); for the meteors only (keepmode.py) the room is the one of the buffer and of the events, and the
    conditions of the mode are a check."""
    from meteorlink.campaign import ageing, codec, keepmode
    from meteorlink.campaign import drivers
    from meteorlink.campaign.nightctl import has_systemd
    checks = []

    def add(name, level, detail, **more):
        checks.append(dict({"name": name, "level": level, "detail": detail}, **more))

    def appends(name, where):   # a folder that already holds a recording: the page asks before it adds to it ("appends")
        segs = len(vidseg.list_segments(os.path.join(where, "recording")))   # (raw, compressed or encoded)
        if segs:
            add(name, "warn", "%s already contains %d segments: a new launch adds its files to this recording" % (where, segs), appends=where)
        return segs

    procs = scan_procs(fresh=True)
    d, cam = drivers.camera(camera, fresh=True) if camera else (None, None)
    vals, err = drivers.check_settings(d, settings or {}) if d else ({}, None)
    rate = (drivers.rate_gb_h(d, vals or {}, cam) if d else None) or GB_PER_HOUR["Mono12p"]
    what = (vals or {}).get("pixel_format") or "raw"
    keep = 20.0 if keep_gb is None else keep_gb   # --min-free-gb: no segment is written below it
    mo, mo_err = keepmode.asked(keep_mode) if isinstance(keep_mode, dict) else (None, None)
    buf_gb = mo["buffer_s"] / 3600.0 * rate if mo else 0.0   # meteors only: the raw frames wait there, then go
    mo_note = (" (meteors only: a buffer of %.0f GB, then the events, counted as %d %% of the raw data: an estimate)"
               % (buf_gb, round(100 * EVENTS_SHARE))) if mo else ""

    # in videos, recorded in full: what stays on the disk, when the encoder was measured for this camera
    co, co_err = codec.asked(keep_mode) if isinstance(keep_mode, dict) else (None, None)
    shape = codec.shape(d["manifest"], vals or {}, cam) if d else (None,) * 4
    speed = codec.known(camera) if co and camera else {}
    m = codec.measured(speed, co, shape) if co and not mo else None
    stays = codec.rate_left(rate, m, shape[3] or speed["fps"]) if m else rate
    if m:
        mo_note = " (encoded: about %.0f GB/h stay, fewer when the raw files are compressed: an estimate from the frames measured)" % stays

    def room(free_gb):   # (level, hours of recording) of a disk
        if mo:   # the buffer must fit; past it only the events stay
            left = (free_gb - keep - buf_gb) if free_gb is not None else 0.0
            h = max(0.0, left) / (rate * EVENTS_SHARE)
            return ("error" if left <= 0 else "ok" if hours is None or h >= hours else "warn"), h
        h = max(0.0, free_gb - keep) / stays if free_gb is not None else 0.0
        return ("ok" if (hours is None or h >= hours) and h > 2 else "warn" if h > 1 else "error"), h

    typed, refused, night_out = out, None, None   # night_out: the folder of the camera, when it can be told
    if out:   # a folder of its own, instead of a folder of the nights
        out, refused = custom_out(out, folder)
    if refused:   # a name inside a folder of the nights that cannot hold it
        out = typed
        add("Output folder", "error", refused)
    elif out:
        why = nightrun.disk_missing(out)
        free, total = disk_free_gb(out)
        lvl, h = room(free)
        add("Output folder", "error" if why else lvl, why or "%s, on the disk mounted at %s, %.0f GB free of %.0f GB -> %.1f h of %s at ~%.0f GB/h%s"
            % (out, nightrun.mount_of(out) or "?", free or 0, total or 0, h, what, rate, ("" if hours is None else " (needed: %.1f h)" % hours) + mo_note))
        appends("Output folder (not empty)", out)
        night_out = out
    fl = [] if out else [f for f in folders() if f["write"]]
    chosen = None if out else write_folder(folder) if folder else default_folder()
    for f in fl:   # the chosen folder of the nights (checked), the others for information
        is_chosen = bool(chosen) and f["key"] == chosen["key"]
        name = "Folder %s%s" % (f["name"], " (chosen)" if is_chosen else "")
        if f["state"] == "ok":
            lvl, h = room(f["free_gb"])
            add(name, lvl if is_chosen else "ok", "%s%s, %.0f GB free of %.0f GB -> %.1f h of %s at ~%.0f GB/h%s"
                % (f["path"], "" if f["disk"] else " (internal disk, shared with the system)", f["free_gb"] or 0, f["total_gb"] or 0, h, what, rate,
                   ("" if hours is None or not is_chosen else " (needed: %.1f h)" % hours) + (mo_note if is_chosen else "")))
        elif f["default"] or (folder and f["path"] == folder):
            add(name, "error", "%s (Machine > Disks and folders)" % f["state"])
    if out:
        pass
    elif not fl:
        add("Folder of the nights", "error", "none can be written: choose one in Machine > Disks and folders")
    elif not chosen:
        add("Folder of the nights", "error", "%s cannot be written now" % (folder or "the default folder"))
    for n in [night if night and re.match(r"^[\w-]{1,32}$", night) else default_night()]:
        root = night_dir(n, chosen["path"]) if chosen else None
        cname = next((c["name"] for c in drivers.cameras() if c.get("key") == camera), None) if camera else None
        if root and layout.is_layout2(root):
            add("Night folder %s" % n, "error", "%s is in layout 2 (the files of one camera at its root): tools/night.py "
                "migrate --camera NAME puts them in the folder of their camera first" % root)
            continue
        nd = os.path.join(root, cname) if root and cname else None
        if nd:
            night_out = nd
        if nd and appends("Night folder %s" % n, nd):
            pass
        elif root and cname:
            add("Night folder %s" % n, "ok", "%s" % nd)
    simulated = bool(cam and cam.get("simulated"))
    c = check_clock()
    sim = " (a simulated camera: not needed)" if simulated else ""
    g = check_gps()
    gps_here = gps_set_up() or g.get("available")   # no GPS on this machine: Internet is the time source, and enough
    if c.get("manual") and c.get("by") != "chrony":   # manual mode: chrony follows nothing (it may even be stopped, or go by
        # its own clock), the clock is the one set by hand
        add("Clock (set by hand)", *timesource.hand_check(c["manual"], bool(gps_here), simulated))   # (invalid: the night runner
        # refuses the night, as with a clock that is not synchronized)
    elif not c["available"] and c["installed"]:   # chrony is there and does not answer: a fault of this machine
        add("Clock (chrony)", "warn" if simulated else "error", "chronyc does not answer (is the service chrony running?)" + sim)
    elif not c["available"]:   # the night runner records without it too
        add("Clock (chrony)", "warn", "chrony is not installed: the clock of the machine is not checked, and its offset is "
            "not known (%s)" % {True: "the system says it is synchronized", False: "the system says it is NOT synchronized",
                                None: "nothing says whether it is synchronized"}[c["system_sync"]])
    else:
        lvl = "ok" if c["ok"] and c["follows_choice"] and (c["chosen"] == "gps" or not gps_here) else ("warn" if c["ok"] or simulated else "error")
        add("Clock (chrony)", lvl, "%sleap=%s, selected source=%s, reference=%s, offset=%s ms"
            % (CHOSEN_NOTE.get(c["chosen"], "") if c["follows_choice"] is not False else
               "chrony does not follow the chosen source (%s); " % c["chosen"],
               c["leap"], c["selected_source"], c["reference"],
               "?" if c["offset_s"] is None else "%.1f" % (c["offset_s"] * 1000)))
    if gps_here:   # without a GPS there is nothing to check: no line
        add("GPS", "ok" if g.get("mode", 0) == 3 else ("warn" if g.get("mode", 0) == 2 or simulated else "error"),
            "%s%s%s%s" % (g.get("fix"),
                          ", lat %.5f lon %.5f alt %.0f m" % (g["lat"], g["lon"], g.get("alt") or 0) if g.get("lat") else "",
                          ", %s/%s satellites used/seen" % (g.get("sats_used"), g.get("sats_seen"))
                          if g.get("sats_seen") is not None else "", sim if g.get("mode", 0) < 2 else ""))
    if not camera:
        add("Camera", "error", "no camera chosen (Start, section Camera)")
    elif not d:
        add("Camera", "error", "no driver %s" % camera.partition(":")[0])
    elif not cam:
        add("Camera", "error", "%s: not seen by the %s driver now" % (camera, d["manifest"]["name"]))
    elif err:
        add("Camera settings", "error", err)
    else:
        add("Camera", "warn" if simulated else "ok", "%s%s (driver %s)%s" % (
            cam.get("model") or cam["id"], " SN %s" % cam["serial"] if cam.get("serial") else "", d["manifest"]["name"],
            ": SIMULATED, not an observation" if simulated else ""))
        sfile = drivers.settings_file(os.path.join(STATE_DIR, "preflight_settings.toml"), d, vals)
        chk = drivers.check(d, cam["id"], sfile)
        for x in chk["checks"]:
            add("Camera: %s" % x["name"], x["level"], x["detail"])
        if mo or mo_err:   # Keep = Meteors only: its conditions, as the start will ask them
            why = mo_err
            if not why:
                from meteorlink.campaign import presets
                pre = None if keep_mode.get("fmdt_off") else presets.get(str(keep_mode.get("fmdt_preset") or ""))
                on = bool(pre) and bool(d["manifest"]["fmdt"]) and os.access(CFG.get("fmdt_bin") or "", os.X_OK)
                try:
                    seg = float(str(keep_mode.get("segment_s") or "").strip() or keepmode.SEGMENT_S)
                except ValueError:
                    seg = keepmode.SEGMENT_S   # (refused with the other recording options)
                why = keepmode.refusal(mo, {"enabled": on, "preset": pre}, chk.get("features"), seg)
                there = None if why or not night_out else keepmode.mixed(night_out, keepmode.METEORS)
                if there and schedule:   # (a schedule is not refused for what the folder of one evening holds)
                    add("Keep: this first night", "warn", "%s: this night is recorded in full, the next ones keep only their meteors" % there)
                elif there:
                    why = there
            add("Keep: Meteors only", "error" if why else "warn", why or (
                "the images that hold no meteor are REMOVED during the night, once they are %g min old: the meteors stay, "
                "with %g s before and after each" % (mo["buffer_s"] / 60.0, mo["margin_s"])))
        elif night_out and (there := keepmode.mixed(night_out, keepmode.FULL)):
            add("Keep: Full recording", "warn" if schedule else "error", there + (": the schedule is made all the same" if schedule else ""))
        if co or co_err:
            why = co_err or codec.refusal(codec.pixel_format(d["manifest"], vals), chk.get("features"), not mo, co)
            try:
                seg = float(str(keep_mode.get("segment_s") or "").strip() or codec.SEGMENT_S)
            except ValueError:
                seg = codec.SEGMENT_S
            for name, level, text in ([("Codec", "error", why)] if why else codec.say(co, not mo, speed, shape, rate, hours, seg, keep)):
                add(name, level, text)
        if isinstance(keep_mode, dict):   # what becomes of the events later: refused here as the start would
            why = ageing.asked(keep_mode, {"mode": keepmode.METEORS} if mo else None, co, keep_gb, codec.pixel_format(d["manifest"], vals), night_out)[1]
            if why:
                add("Old events", "error", why)
        if not d["manifest"]["fmdt"]:
            add("Detection (FMDT)", "warn", "the %s driver does not feed FMDT yet (fmdt = false): the night is recorded "
                                            "without detection" % d["manifest"]["name"])
    if procs["viewer"]:
        add("Pylon Viewer", "error", "running (pid %s): close it, only one application can open the camera"
            % procs["viewer"][0]["pid"])
    from meteorlink.campaign import nightctl

    def ours(pr):   # a process of the night of this camera (a runner of before knew one camera: any camera)
        rid = pr.get("runner")
        return rid is None or not camera or nightctl.plan(rid).get("camera_key") in (None, camera)
    busy = [pr for pr in procs["acq"] + procs["run_night"] if ours(pr)] + procs["configure"] + \
        [pr for pr in procs["preview"] if not camera or (pr.get("preview") or {}).get("camera") in (None, camera)]
    others = len({pr.get("runner") for pr in procs["run_night"]} - {pr.get("runner") for pr in busy})
    mine = schedule and busy and all(pr.get("runner") and nightctl.plan(pr["runner"]).get("schedule")
                                     for pr in busy)   # a new schedule, the camera recording the night of the one it has
    add("Camera free", "ok" if mine else "error" if busy else "ok",
        "it records the night of its schedule: the new schedule is for the next night" if mine else "in use by: " + ", ".join("%s (%s)" % (os.path.basename((pr["argv"] or ["?"])[0]), pr["pid"]) for pr in busy)
        if busy else "no acquisition on this camera" + (" (%d other camera(s) record)" % others if others else ""))
    fmdt_bin = CFG.get("fmdt_bin") or ""
    add("FMDT", "ok" if os.access(fmdt_bin, os.X_OK) else "warn", fmdt_bin if os.access(fmdt_bin, os.X_OK) else
        "not installed (%s; install steps fmdt-src and fmdt-build): the nights are recorded without detection" % fmdt_bin)
    try:
        with open("/sys/module/usbcore/parameters/usbfs_memory_mb") as f:
            mb = int(f.read())
        add("usbfs memory", "ok" if mb >= 1000 or mb == 0 else "warn", "%d MB" % mb)
    except (OSError, ValueError):
        pass
    usb = usb_power()
    if usb and usb[2]:
        asked, given, devs = usb
        add("USB power", "warn" if asked > given else "ok", "%s: %d mA at most, this Raspberry Pi gives %d mA to all its ports%s" % (
            " + ".join("%s %d" % x for x in devs), asked, given, "" if asked <= given else
            ". The camera or the disk may be cut during the night: put the disk or the camera on a USB 3 hub with its own power supply"))
    if has_systemd():
        add("Night runner", "ok", "systemd user unit meteorlink-night@<camera>.service: the night of each camera does not "
                                  "depend on the dashboard")
        rc, out = run(["loginctl", "show-user", str(os.getuid()), "-p", "Linger"], timeout=5)
        if "Linger=no" in out:
            add("Session", "warn", "linger is off: the night stops if ALL sessions (RDP + SSH) are logged out, and it is "
                                   "not restarted after a reboot. 'loginctl enable-linger' removes this risk")
    else:
        add("Night runner", "warn", "no systemd user session: the night runs in a session of its own (it outlives the "
                                    "dashboard, but is never restarted after a crash or a reboot)")
    return checks

