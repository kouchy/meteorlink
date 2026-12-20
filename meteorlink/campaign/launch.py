"""Start and stop of a night, its end time, and what the Start form begins with.

A start checks the request (destination, end, camera and its settings, FMDT preset), runs the checks of the driver,
writes the plan of the night and starts the night runner in its own systemd unit (nightctl, nightrun): from then on
the night does not depend on the dashboard.
"""

import datetime as dt
import os
import threading
import time

from meteorlink.campaign import camnames, drivers, nightctl, presets
from meteorlink.campaign.camera import stop_preview
from meteorlink.core import CFG, SHARE_DIR, STATE_DIR, iso
from meteorlink.campaign.disks import campaign_nights, default_folder, folders, night_dir, write_folder
from meteorlink.campaign.night import current_night, set_end_override
from meteorlink.campaign.nightname import default_day

START_LOCK = threading.Lock()
START_GRACE_S = 30  # a night started less than this ago may not show its runner yet
NO_FOLDER = "no folder of the nights yet: choose one in Machine > Disks and folders"


def start_night(p):
    if not START_LOCK.acquire(blocking=False):
        return 409, {"error": "a start is already in progress"}
    try:
        return _start_night(p)
    finally:
        START_LOCK.release()


def plan_of(p):
    """The plan of a night from the Start form: (plan, error). Runs the checks of the driver."""
    nightn = str(p.get("night", "")).strip()
    out = (p.get("out") or "").strip()
    if not out:
        try:
            dt.datetime.strptime(nightn, "%Y-%m-%d")
        except ValueError:
            return None, "night must be the date of its evening, YYYY-MM-DD (e.g. 2026-12-13)"
        fold = _chosen_folder(p)
        if not fold:
            return None, (NO_FOLDER if not (p.get("folder") or "").strip() and not folders() else
                          "the chosen folder of the nights cannot be written now (Machine > Disks and folders)")
        out = night_dir(nightn, fold["path"])
    out = os.path.abspath(os.path.expanduser(out))
    until = (p.get("until") or "").strip()
    dur = str(p.get("duration_min") or "").strip()
    if until:
        try:
            end = dt.datetime.strptime(until, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
        except ValueError:
            return None, "the stop time must be YYYY-mm-ddTHH:MM:SS (UTC)"
        if end <= time.time():
            return None, "the stop time is in the past"
        dur = ""
    elif dur:
        try:
            if float(dur) <= 0:
                raise ValueError
        except ValueError:
            return None, "the duration must be a positive number of minutes"
    d, cam = drivers.camera(p.get("camera"), fresh=True)
    if not d:
        return None, "choose a camera (Start, section Camera)"
    if not cam:
        return None, "camera %s: the %s driver does not see it now (plugged in? used by another program?)" % (
            p.get("camera"), d["manifest"]["name"])
    if cam.get("problem"):
        return None, "camera %s: %s" % (cam.get("model") or cam["id"], cam["problem"])
    settings, err = drivers.check_settings(d, p.get("settings") or {})
    if err:
        return None, err
    sfile = drivers.settings_file(os.path.join(nightctl.files()["dir"], "check_settings.toml"), d, settings)
    chk = drivers.check(d, cam["id"], sfile)
    bad = [c for c in chk["checks"] if c["level"] == "error"]
    if bad:
        return None, "; ".join("%s: %s" % (c["name"], c["detail"]) for c in bad[:3])
    comp = str(p.get("compress") or "none").strip()
    if comp not in chk["codecs"]:
        return None, "compression %s: this driver can write %s on this machine" % (comp, ", ".join(chk["codecs"]))
    m = d["manifest"]
    rec, err = recording_options(p, m.get("ram_mb"))
    if err:
        return None, err
    fm = {"enabled": False, "bin": CFG.get("fmdt_bin"), "logs_dir": os.path.join(SHARE_DIR, "fmdt_logs", os.path.basename(out))}
    if not m["fmdt"]:
        fm["why_off"] = "the %s driver does not feed FMDT yet (fmdt = false in its manifest)" % m["name"]
    elif p.get("fmdt_off"):
        fm["why_off"] = "detection turned off at the start"
    else:
        pre = presets.get(str(p.get("fmdt_preset") or ""))
        if not pre:
            return None, "choose an FMDT preset (Start, section Detection), or turn the detection off"
        pre, err = presets.check(pre, known=None)
        if err:
            return None, "FMDT preset %s: %s" % (p.get("fmdt_preset"), err)
        if not os.access(fm["bin"] or "", os.X_OK):
            return None, "FMDT %s is not built (install/install.sh, steps fmdt-*): build it, or turn the detection off" % fm["bin"]
        fm.update(enabled=True, preset=pre)
    plan = {"out": out, "night": nightn or os.path.basename(out), "until": until or None, "duration_min": dur or None,
            "driver": {"name": m["name"], "binary": d["binary"], "probe_args": drivers.search_args(m["name"])}, "camera": cam["id"],
            "camera_label": "%s%s" % (cam.get("model") or cam["id"], " SN %s" % cam["serial"] if cam.get("serial") else ""),
            "camera_name": camnames.name_of("%s:%s" % (m["name"], cam["id"]), cam.get("name"))[0],
            "camera_model": cam.get("model"), "camera_serial": cam.get("serial"),
            "settings": settings, "compress": comp, "gps_log": p.get("gps_log", True) is not False,
            "force": bool(p.get("force")), "allow_internal": bool(p.get("allow_internal")),
            "simulated": bool(cam.get("simulated", m["simulated"])), "restart_after_reboot": bool(p.get("restart_after_reboot")),
            "fmdt": fm, "rate_gb_h": drivers.rate_gb_h(d, settings)}
    plan.update(rec)
    return plan, None


def mem_mb():
    """The memory of this machine in MB, None when it cannot be read."""
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1048576
    except (ValueError, OSError, AttributeError):
        return None


def pool_max_mb(mem):
    """The largest frame pool for a machine of mem MB: 80 % of it, and 1.5 GB left for the rest."""
    return int(min(0.8 * mem, mem - 1536))


def recording_options(p, default_ram_mb=None):
    """({segment_s, min_free_gb, ram_mb} given in Start, the others left to the driver), or (None, why not). Bounds: a
    segment of 10 s to 1 h; a frame pool of 64 MB to pool_max_mb of the memory of the machine, the one of the driver
    (default_ram_mb, ram_mb of its manifest) too when none is given: the pool is taken whole when the night starts."""
    rec = {}
    for key, what, lo, hi, whole in (("segment_s", "segment length (s)", 10, 3600, True),
                                     ("min_free_gb", "free space to keep (GB)", 0, 100000, False),
                                     ("ram_mb", "RAM frame pool (MB)", 64, 1048576, True)):
        v = p.get(key)
        if v is None or str(v).strip() == "":
            continue
        try:
            x = float(v)
            if x != x or not lo <= x <= hi or (whole and x != int(x)):
                raise ValueError
        except (TypeError, ValueError):
            return None, "%s: %s%s to %s" % (what, "a whole number, " if whole else "", lo, hi)
        rec[key] = int(x) if whole else x
    mem, ram = mem_mb(), rec.get("ram_mb") or default_ram_mb
    if ram and mem and ram > pool_max_mb(mem):
        return None, ("RAM frame pool: %d MB%s leaves too little of the memory of this machine (%d MB; at most %d MB: "
                      "80 %%, and 1.5 GB left for the system, FMDT and Campaign): give a smaller one (Start, under the "
                      "compression)" % (ram, "" if rec.get("ram_mb") else ", the driver's,", mem, pool_max_mb(mem)))
    return rec, None


def _start_night(p):
    night, procs, _ = current_night()
    if night["running"]:
        return 409, {"error": "a night is already running (%s)" % night.get("out")}
    if procs["configure"]:
        return 409, {"error": "camera configuration in progress"}
    if procs["preview"]:
        stop_preview(wait=True)
    plan, err = plan_of(p)
    if err:
        return 400, {"error": err}
    set_end_override(None)
    plan_id, err = nightctl.start(plan)
    if err:
        return 500, {"error": err}
    r = nightctl.wait_started(plan_id, 25)
    if r.get("status") in ("refused", "failed"):
        return 400, {"error": r.get("error") or "the night was refused", "refused": True}
    return 200, {"ok": True, "out": plan["out"], "status": r.get("status") or "starting", "waiting": r.get("waiting"),
                 "fmdt": plan["fmdt"].get("enabled"), "fmdt_why_off": plan["fmdt"].get("why_off"),
                 "console_log": r.get("console_log")}


def set_night_end(p):
    """Monitor: new end of the running night (UTC). Earlier than its planned end: the dashboard stops the night itself
    at that time (end_watch). Later: impossible, the driver stops itself at its --until."""
    night, procs, state = current_night()
    if not night["running"]:
        return 409, {"error": "no night running"}
    if p.get("reset"):
        set_end_override(None)
        return 200, {"ok": True, "end": iso(night.get("end_planned"))}
    try:
        t = dt.datetime.strptime(str(p.get("until") or "").strip(), "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return 400, {"error": "the end time must be YYYY-mm-ddTHH:MM:SS (UTC)"}
    if t < time.time() + 30:
        return 400, {"error": "the end time is in the past (or less than 30 s away): use Stop night to stop now"}
    planned = night.get("end_planned")
    if planned and t > planned:
        return 400, {"error": "the night was started to end at %s UTC and the driver stops itself then: a later end "
                              "cannot be set while it runs" % iso(planned)[:19].replace("T", " ")}
    set_end_override(t)
    return 200, {"ok": True, "end": iso(t)}


def end_watch():
    """Stops the running night at the end set from Monitor (earlier than its planned end)."""
    while True:
        try:
            night, _, _ = current_night()
            if (night["running"] and night.get("end_override") and night.get("end")
                    and time.time() >= night["end"] and not night.get("stopping")):
                print("end of the night set from the dashboard reached: stopping", flush=True)
                stop_night({})
        except Exception as e:  # keep watching whatever happens
            print("end_watch:", e, flush=True)
        time.sleep(2)


def stop_night(p):
    night, _, state = current_night()
    if not night["running"]:
        return 409, {"error": "no night running"}
    pid = nightctl.stop(force=bool(p.get("escalate")))
    return 200, {"ok": True, "signalled": [pid] if pid else []}


def _chosen_folder(p):
    """The folder of the nights a start records in: the one sent (folder), else the default one; None when it
    cannot be written now."""
    want = (p.get("folder") or "").strip()
    return write_folder(want) if want else default_folder()


def defaults():
    """What the Start form begins with: the night, its end, the folders, the cameras and their drivers, the presets."""
    day = default_day()
    df = default_folder()
    cams = drivers.cameras()
    ds = {n: drivers.view(d) for n, d in drivers.manifests().items() if d["manifest"]}
    plan = nightctl.plan()
    return {"night": day.strftime("%Y-%m-%d"), "nights": campaign_nights(), "base": df["path"] if df else None,
            "until": (day.date() + dt.timedelta(days=1)).strftime("%Y-%m-%dT05:45:00"),
            "cameras": cams, "drivers": ds, "presets": presets.listing(),
            "preset_for": {c["key"]: presets.for_camera(c.get("model")) for c in cams if c.get("key")},
            "last": dict({k: plan.get(k) for k in ("settings", "compress", "restart_after_reboot", "gps_log",
                                                   "segment_s", "min_free_gb", "ram_mb")},
                         camera="%s:%s" % ((plan.get("driver") or {}).get("name"), plan.get("camera")))   # its key
            if plan else None,
            "last_preset": ((plan.get("fmdt") or {}).get("preset") or {}).get("name") if plan else None,
            "mem_mb": mem_mb(), "fmdt_bin": CFG.get("fmdt_bin"), "fmdt_built": os.access(CFG.get("fmdt_bin") or "", os.X_OK),
            "systemd": nightctl.has_systemd(), "unit": nightctl.UNIT, "state_dir": STATE_DIR,
            "logs_base": os.path.join(SHARE_DIR, "fmdt_logs"), "folders": folders()}
