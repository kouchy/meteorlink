"""Start and stop of a night, its end time, and what the Start form begins with.

A start checks the request (destination, end, camera and its settings, FMDT preset), runs the checks of the driver,
writes the plan of the night and starts the night runner in its own systemd unit (nightctl, nightrun): from then on
the night does not depend on the dashboard.
"""

import contextlib
import datetime as dt
import fcntl
import json
import os
import tempfile
import threading
import time

from meteorlink.campaign import ageing, camnames, codec, drivers, keepkey, keepmode, nightctl, nightrun, presets
from meteorlink.campaign.camera import stop_preview
from meteorlink.core import CFG, SHARE_DIR, STATE_DIR, iso
from meteorlink.campaign.disks import campaign_nights, config_path, custom_out, default_folder, folders, night_dir, refusal, write_folder
from meteorlink.campaign.night import current_night, current_nights, runner_of, set_end_override
from meteorlink.campaign.nightname import default_day
from meteorlink.machine import cores, cpu
from meteorlink.recording import encode, layout

START_LOCK = threading.Lock()
START_LOCK_S = 180   # how long a start waits for the start of another process (the scheduler of another camera)
END_MAX_H = 48      # an end moved further away than this is a mistake of date
START_GRACE_S = 30  # a night started less than this ago may not show its runner yet
NO_FOLDER = "no folder of the nights yet: choose one in Machine > Disks and folders"


def start_night(p):
    """POST /api/start: one camera ({camera, settings, ...}: the Start form), or several at once ({cameras: [a dict
    per camera, its own choices], the common choices of the form}: Start, a tab per camera; see start_several)."""
    if not START_LOCK.acquire(blocking=False):
        return 409, {"error": "a start is already in progress"}
    try:
        if isinstance(p.get("cameras"), list):
            return start_several(p)
        return _start_night(p)   # (by hand: never as a night of a schedule)
    finally:
        START_LOCK.release()


def last_choices(key):
    """What a camera recorded with last (the plan of its runner): {settings, fmdt_preset, driver}, {} if never."""
    for rid in nightctl.runner_ids():
        pl = nightctl.plan(rid)
        if rid and pl.get("camera_key") == key:
            return {"settings": pl.get("settings") or {}, "driver": (pl.get("driver") or {}).get("name"),
                    "fmdt_preset": ((pl.get("fmdt") or {}).get("preset") or {}).get("name")}
    return {}


def start_several(p):
    """Several cameras at once (Start: a tab per camera). cameras: one entry per camera, {camera, settings, compress,
    segment_s, ram_mb, fmdt_preset, fmdt_off, folder} on top of the choices common to all (night, end, options; the
    folder of the nights of a camera that gives none); a
    key alone ("driver:id") takes the settings and preset of its last night (its driver's defaults and the preset of
    its model when it has none). One after the other; each says its result."""
    items = [x if isinstance(x, dict) else {"camera": x, "_last": x != p.get("camera")} for x in p["cameras"]
             if isinstance(x, (dict, str))]   # a bare key: the choices of its last night, the camera of the form its own
    keys = [x.get("camera") for x in items]
    if not items or not all(isinstance(k, str) and k for k in keys):
        return 400, {"error": "choose the cameras to start"}
    if len(set(keys)) != len(keys):
        return 400, {"error": "a camera is twice in the list"}
    if (p.get("out") or "").strip():
        return 400, {"error": "a custom output folder is the folder of one camera: start several cameras in a night"}
    res = []
    for item in items:
        key = item["camera"]
        q = dict(p)
        q.pop("cameras", None)
        q.update({k: v for k, v in item.items() if k != "_last" and k not in ("night", "out", "until", "duration_min")})
        if item.get("_last"):
            for k in ("codec", "codec_speed", "age_days", "age_free_gb", "age_codec", "age_speed"):   # (8 bits are chosen for a camera, never taken from the one of the form)
                q.pop(k, None)
            last = last_choices(key)
            q["settings"] = last.get("settings") or {}
            model = next((c.get("model") for c in drivers.cameras() if c.get("key") == key), None)
            q["fmdt_preset"] = last.get("fmdt_preset") or presets.for_camera(model) or p.get("fmdt_preset")
        code, r = _start_night(q)
        res.append(dict(r, camera=key, code=code))
    ok = [r for r in res if r["code"] == 200]
    return (200 if ok else 400), {"ok": bool(ok), "results": res, "started": len(ok), "out": ok[0]["out"] if ok else None,
                                  "error": None if ok else "; ".join("%s: %s" % (r["camera"], r.get("error")) for r in res)}


def plan_of(p, unattended=False):
    """The plan of a night from the Start form: (plan, error). Runs the checks of the driver. unattended: nobody is
    there to choose again (a scheduled evening): a night that cannot keep only its meteors, as it was asked, is
    recorded in full and says why, instead of being refused. unattended="schedule": a schedule is being made: the
    conditions of the mode are asked, but not what the folder of its first evening holds (that evening, and only
    it, would be recorded in full)."""
    nightn = str(p.get("night", "")).strip()
    out = (p.get("out") or "").strip()   # given: the folder of the camera itself (a test, a folder of its own)
    night_root = None
    if out:
        out, err = custom_out(out, (p.get("folder") or "").strip())
        if err:
            return None, err
        nightn = ""   # a folder of its own belongs to no night: named after itself
    else:
        try:
            dt.datetime.strptime(nightn, "%Y-%m-%d")
        except ValueError:
            return None, "night must be the date of its evening, YYYY-MM-DD (e.g. 2026-12-13)"
        fold = _chosen_folder(p)
        if not fold:
            return None, (NO_FOLDER if not (p.get("folder") or "").strip() and not folders() else
                          "the chosen folder of the nights cannot be written now (Machine > Disks and folders)")
        night_root = night_dir(nightn, fold["path"])
        if layout.is_layout2(night_root):
            return None, ("the night %s is in layout 2 (the files of one camera at its root): tools/night.py migrate --camera "
                          "NAME %s puts them in the folder of their camera first (docs/users/night-layout.md)"
                          % (nightn, night_root))
        out = night_root   # its camera below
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
    key = "%s:%s" % (d["manifest"]["name"], cam["id"])
    cam_name = next((c["name"] for c in drivers.cameras() if c.get("key") == key), None) \
        or camnames.name_of(key, cam.get("name"))[0] or camnames.default_name(dict(cam, key=key))
    if night_root:
        out = os.path.join(night_root, cam_name)   # layout 3: <night>/<camera>
    out = os.path.abspath(os.path.expanduser(out))
    closed = refusal(out)   # (a folder that is read only inside the one chosen; the runner asks again at each start)
    if closed:
        return None, closed
    other = other_camera(out, key, d["manifest"]["name"], cam["id"])
    if other:
        return None, ("%s holds the recording of another camera (%s): two cameras never share a folder; give this "
                      "camera another name (in the Viewer), or choose another night" % (out, other))
    settings, err = drivers.check_settings(d, p.get("settings") or {})
    if err:
        return None, err
    os.makedirs(nightctl.files()["dir"], exist_ok=True)   # a file of its own: the scheduler of each camera checks too
    fd, sfile = tempfile.mkstemp(prefix="check_settings.", suffix=".toml", dir=nightctl.files()["dir"])
    os.close(fd)
    try:
        chk = drivers.check(d, cam["id"], drivers.settings_file(sfile, d, settings))
    finally:
        with contextlib.suppress(OSError):
            os.remove(sfile)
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
    full = str(p.get("disk_full") or "pause")   # once the disk is full: the recording waits for room, or the night stops
    if full not in ("pause", "stop"):
        return None, "when the disk is full: pause or stop"
    campaign, err = layout.campaign_name(p.get("campaign"))
    if err:
        return None, err
    fm = {"enabled": False, "bin": CFG.get("fmdt_bin"),
          "logs_dir": os.path.join(SHARE_DIR, "fmdt_logs", *([nightn, cam_name] if night_root else [os.path.basename(out)]))}
    if not m["fmdt"]:
        fm["why_off"] = "the %s driver does not feed FMDT yet (fmdt = false in its manifest)" % m["name"]
    elif not os.access(fm["bin"] or "", os.X_OK):   # FMDT is optional: without it the night is recorded, and says so
        if not p.get("fmdt_off") and str(p.get("fmdt_preset") or ""):   # a page that still believes FMDT is there (it was removed since)
            return None, ("FMDT is not installed on this machine any more (%s; install steps fmdt-src and fmdt-build): the detection that "
                          "was asked cannot run. Reload the page, or tick \"No detection\"" % (fm["bin"] or "no path"))
        fm["why_off"] = "FMDT is not installed on this machine (install steps fmdt-src and fmdt-build)"
    elif p.get("fmdt_off"):
        fm["why_off"] = "detection turned off at the start"
    else:
        pre = presets.get(str(p.get("fmdt_preset") or ""))
        if not pre:
            return None, "choose an FMDT preset (Start, section Detection), or turn the detection off"
        pre, err = presets.check(pre, known=None)
        if err:
            return None, "FMDT preset %s: %s" % (p.get("fmdt_preset"), err)
        fm.update(enabled=True, preset=pre)
    plan = {"out": out, "night": nightn or os.path.basename(out), "layout": layout.NIGHT_LAYOUT if night_root else None,
            "until": until or None, "duration_min": dur or None,
            "driver": {"name": m["name"], "binary": d["binary"], "probe_args": drivers.search_args(m["name"]),
                       "dedicated_core": bool(m.get("dedicated_core")), "features": chk.get("features") or []}, "camera": cam["id"],
            "camera_label": "%s%s" % (cam.get("model") or cam["id"], " SN %s" % cam["serial"] if cam.get("serial") else ""),
            "camera_name": cam_name, "camera_key": key,
            "camera_model": cam.get("model"), "camera_serial": cam.get("serial"),
            "settings": settings, "compress": comp, "time_log": p.get("time_log", p.get("gps_log", True)) is not False,   # (gps_log: its name before)
            "cores": cores.config(),   # as chosen now: a change is for the nights started after it
            "force": bool(p.get("force")), "mount": nightrun.mount_of(out),
            # where the folders of the nights are kept (--config, --base): the runner asks them again at each of its
            # starts whether the folder of the night is read only
            "folders_cfg": {"config": os.path.abspath(config_path()), "base": CFG.get("base") or None},
            "simulated": bool(cam.get("simulated", m["simulated"])), "restart_after_reboot": bool(p.get("restart_after_reboot")),
            "fmdt": fm, "rate_gb_h": drivers.rate_gb_h(d, settings, cam)}
    plan.update(rec, **({"disk_full": full} if full == "stop" else {}))
    keep, err = keepmode.asked(p)   # Keep: the whole recording, or the meteors only (a keeper that removes)
    if err:
        return None, err
    if keep:
        plan.setdefault("segment_s", keepmode.SEGMENT_S)   # (given to the driver: what the buffer is counted in)
    why = keepmode.of_plan(dict(plan, keep=keep)) if keep else None
    if why and unattended is not True:
        return None, why
    there = keepmode.mixed(out, keep["mode"] if keep else keepmode.FULL)
    if there and not unattended:
        return None, there
    why = (why or there) if unattended is True else None
    if why:
        plan["keep"] = {"mode": keepmode.FULL, "why": "%s: this night is recorded in full" % why, "asked": keep["mode"] if keep else keepmode.FULL}
    elif keep:
        plan["keep"] = keep
    else:
        try:   # a witness keeper (it removes nothing): only for the night a trial key names (never in the way of a night)
            keep, why = keepkey.for_plan(plan)
        except Exception as e:   # noqa: BLE001
            keep, why = None, "the trial key of the keeper could not be looked at (%s: %s)" % (type(e).__name__, e)
        if keep or why:
            plan["keep"] = keep or {"mode": keepmode.FULL, "why": why}
    want, err = codec.asked(p)   # Codec: the raw files, or a checked video in their place (the encoder of the night)
    if err and unattended is not True:
        return None, err
    if want or err:
        kept = plan.get("keep") or {}
        why = err or codec.refusal(codec.pixel_format(m, settings), chk.get("features"), kept.get("mode") != keepmode.METEORS, want)
        if not why and kept.get("asked") == keepmode.METEORS and kept.get("mode") == keepmode.FULL:   # asked for the events, not for a whole night
            why = "the codec was chosen for the meteors only"
        if why and unattended is not True:
            return None, why
        if why:
            plan["codec_why"] = why   # (a scheduled evening: recorded raw, and said)
        else:
            plan["codec"] = want
    rule, err = ageing.asked(p, plan.get("keep"), plan.get("codec"), plan.get("min_free_gb"), codec.pixel_format(m, settings), out)   # what becomes of its events later
    if err and unattended is not True:
        return None, err
    if err:
        plan["ageing_why"] = err   # (a scheduled evening: its events stay as they are, and it is said)
    elif rule:
        plan["ageing"] = rule
    if campaign:
        plan["campaign"] = campaign   # written in night.json (layout 3): what the night is part of
    return plan, None


def other_camera(out, key, driver, cam_id):
    """The camera that recorded into the folder out before (its config/camera.json) when it is not this one, else None.
    The folder of a camera follows its name: a name given since to another camera must not mix their recordings."""
    try:
        with open(os.path.join(out, "config", "camera.json")) as f:
            cj = json.load(f) or {}
    except (OSError, ValueError):
        return None
    if not isinstance(cj, dict):
        return None
    if cj.get("camera_key"):   # driver:id, the id without a path of the machine (nightrun.public_id)
        drv, _, cid = str(cj["camera_key"]).partition(":")
        same = drv == driver and (cid in (str(cam_id), str(nightrun.public_id(cam_id))) or drivers.same_camera(cid, cam_id))
    else:   # written before camera_key: its driver and its id (a playlist of the demo by its file name)
        same = cj.get("driver") == driver and (cj.get("camera_id") in (cam_id, nightrun.public_id(cam_id))
                                               or drivers.same_camera(cj.get("camera_id"), cam_id))
    if same or not (cj.get("camera_key") or cj.get("camera_id")):
        return None
    return "%s, %s" % (cj.get("name") or "?", cj.get("label") or cj.get("camera_key") or cj.get("camera_id"))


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
    """({segment_s, min_free_gb, ram_mb, compress_level} given to /api/start, the others left to the driver), or (None,
    why not). compress_level has no field in Start: the level of zstd or the acceleration of lz4, 1 when not given. Bounds: a
    segment of 10 s to 1 h; a frame pool of 64 MB to pool_max_mb of the memory of the machine, the one of the driver
    (default_ram_mb, ram_mb of its manifest) too when none is given: the pool is taken whole when the night starts."""
    rec = {}
    for key, what, lo, hi, whole in (("segment_s", "segment length (s)", 10, 3600, True),
                                     ("min_free_gb", "free space to keep (GB)", 0, 100000, False),
                                     ("ram_mb", "RAM frame pool (MB)", 64, 1048576, True),
                                     ("compress_level", "compression level", 1, 19, True)):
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


def _start_night(p, scheduled=None):
    """One camera: its own runner. Refused when this camera, or the folder of its night, records already, and by hand
    when the camera has a schedule (schedule.py). scheduled: what the scheduler adds to the plan of its nights ({site,
    schedule}); such a night is resumed after a restart of the machine. One start at a time on the machine, whichever
    process asks: the dashboard, or the scheduler of each camera (they all start at the same dusk)."""
    os.makedirs(STATE_DIR, exist_ok=True)
    fd = os.open(os.path.join(STATE_DIR, "start.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        t0 = time.monotonic()
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() - t0 > START_LOCK_S:   # a start that hangs (a disk that no longer answers)
                    if not scheduled:
                        return 409, {"error": "another night has been starting for %d s: try again" % START_LOCK_S}
                    print("start: another start has held the lock for %d s, this night starts without it" % START_LOCK_S, flush=True)
                    break
                time.sleep(0.5)
        return _start_night_locked(p, scheduled)
    finally:
        os.close(fd)


def _start_night_locked(p, scheduled):
    nights = current_nights()
    busy = [n for n, _, _ in nights if n["running"] or n.get("status") == "stopping"]
    if any(n.get("camera_key") and n["camera_key"] == p.get("camera") for n in busy):
        n = next(n for n in busy if n.get("camera_key") == p.get("camera"))
        return 409, {"error": "camera %s records already (%s)" % (n.get("camera_name") or p.get("camera"), n.get("out"))}
    if any(n.get("runner") is None for n in busy):
        return 409, {"error": "the night of the runner of before records (%s): stop it first" % busy[0].get("out")}
    from meteorlink.campaign.procs import scan_procs
    procs = scan_procs(fresh=True)
    if procs["configure"]:
        return 409, {"error": "camera configuration in progress"}
    if any((pr.get("preview") or {}).get("camera") == p.get("camera") for pr in procs["preview"]):
        stop_preview(wait=True, camera=p.get("camera"))   # the preview of this camera (those of the others go on)
    plan, err = plan_of(p, unattended=bool(scheduled))
    if err:
        return 400, {"error": err}
    if any(os.path.realpath(n.get("out") or "") == os.path.realpath(plan["out"]) for n in busy):
        return 409, {"error": "%s is being recorded by another camera" % plan["out"]}
    rid = nightctl.rid_for(plan.get("camera_key"), plan.get("camera_name"))
    if any(n.get("runner") == rid for n in busy):
        return 409, {"error": "the runner %s records already" % rid}
    if scheduled:
        plan.update(site=scheduled.get("site"), schedule=scheduled.get("schedule"), restart_after_reboot=True)
    else:
        from meteorlink.campaign import schedule
        if schedule.active(rid):
            return 409, {"error": "camera %s has a schedule: its nights start by themselves. Stop the schedule to start "
                                  "a night by hand" % (plan.get("camera_name") or p.get("camera"))}
    set_end_override(rid, None)
    try:
        cpu.sync(night=True)   # "performance during the nights": before the camera starts (the watch of cpu.py undoes it if the start fails)
    except Exception as e:
        print("processor: %s" % e, flush=True)
    if scheduled:   # its schedule was stopped or replaced while this start went on: not its night any more
        from meteorlink.campaign import schedule
        now_s = schedule.read(rid)
        if now_s.get("stopped") or now_s.get("schedule_id") != (scheduled.get("schedule") or {}).get("id"):
            return 409, {"error": "the schedule was stopped or replaced while its night started"}
    plan_id, err = nightctl.start(plan, rid)
    if err:
        return 500, {"error": err}
    r = nightctl.wait_started(plan_id, rid, 25)
    if r.get("status") in ("refused", "failed"):
        return 400, {"error": r.get("error") or "the night was refused", "refused": True}
    return 200, {"ok": True, "out": plan["out"], "runner": rid, "camera_name": plan.get("camera_name"),
                 "status": r.get("status") or "starting", "waiting": r.get("waiting"),
                 "fmdt": plan["fmdt"].get("enabled"), "fmdt_why_off": plan["fmdt"].get("why_off"),
                 "console_log": r.get("console_log")}


def set_night_end(p):
    """Monitor: new end of the night of a camera (UTC), earlier or later than the planned one, or reset: back to the
    planned one. Written in end_override.json, which the runner of the night reads and applies by itself."""
    rid, err = runner_of(p)
    if err:
        return 400, {"error": err}
    night, procs, state = current_night(rid)
    if not night["running"]:
        return 409, {"error": "no night running"}
    if night.get("stopping"):
        return 409, {"error": "the night is stopping: its end cannot be moved any more"}
    if not (state.get("run") or {}).get("runner_ends"):
        return 409, {"error": "the night is not started yet, or an earlier version of MeteorLink started it: its end "
                              "cannot be moved (Stop night stops it)"}
    if p.get("reset"):
        planned = night.get("end_planned")
        if planned and planned < time.time() + 30:
            return 400, {"error": "the planned end is over: use Stop night to stop now"}
        set_end_override(rid, None)
        return 200, {"ok": True, "end": iso(night.get("end_planned"))}
    try:
        t = dt.datetime.strptime(str(p.get("until") or "").strip(), "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return 400, {"error": "the end time must be YYYY-mm-ddTHH:MM:SS (UTC)"}
    if t < time.time() + 30:
        return 400, {"error": "the end time is in the past (or less than 30 s away): use Stop night to stop now"}
    if t > time.time() + END_MAX_H * 3600:
        return 400, {"error": "the end time is more than %d h away: is the date right?" % END_MAX_H}
    set_end_override(rid, t)
    return 200, {"ok": True, "end": iso(t)}


def stop_night(p):
    """Stops the night of one camera (runner), of several (runners: [ids]), or of all of them (all: true). Nothing
    said: the one that records (refused when several do)."""
    if p.get("all"):
        rids = nightctl.running_ids()
    elif isinstance(p.get("runners"), list):
        known = nightctl.runner_ids()
        rids = [r or None for r in p["runners"] if (r is None or isinstance(r, str)) and (r or None) in known]
    else:
        rid, err = runner_of(p)
        if err:
            return 400, {"error": err}
        rids = [rid]
    rids = [r for r in rids if nightctl.running(nightctl.state(r))]
    if not rids:
        return 409, {"error": "no night running"}
    pids = [nightctl.stop(r, force=bool(p.get("escalate"))) for r in rids]
    return 200, {"ok": True, "signalled": [x for x in pids if x], "runners": [r or "" for r in rids]}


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
    plans = [nightctl.plan(r) for r in nightctl.runner_ids()]
    plan = max(plans, key=lambda x: x.get("created") or 0) if plans else {}
    return {"night": day.strftime("%Y-%m-%d"), "nights": campaign_nights(), "base": df["path"] if df else None,
            "until": (day.date() + dt.timedelta(days=1)).strftime("%Y-%m-%dT05:45:00"),
            "cameras": cams, "drivers": ds, "presets": presets.listing(),
            "preset_for": {c["key"]: presets.for_camera(c.get("model")) for c in cams if c.get("key")},
            "codec": {"why": encode.available(), "formats": sorted(encode.BITS), "speeds": list(encode.SPEEDS), "qualities": codec.qualities(), "speed": codec.SPEED, "margin": codec.MARGIN,
                      "known": codec.known()},
            "ageing": ageing.offers(),
            "last": dict({k: plan.get(k) for k in ("settings", "compress", "restart_after_reboot",
                                                   "segment_s", "min_free_gb", "disk_full", "ram_mb", "campaign")},
                         keep_margin_s=(plan.get("keep") or {}).get("margin_s") if keepmode.by_start(plan) else None,
                         keep_buffer_min=(plan.get("keep") or {}).get("buffer_s", 0) / 60.0 if keepmode.by_start(plan) else None,
                         time_log=plan.get("time_log", plan.get("gps_log")),
                         camera="%s:%s" % ((plan.get("driver") or {}).get("name"), plan.get("camera")))   # its key
            if plan else None,
            "last_preset": ((plan.get("fmdt") or {}).get("preset") or {}).get("name") if plan else None,
            "mem_mb": mem_mb(), "fmdt_bin": CFG.get("fmdt_bin"), "fmdt_built": os.access(CFG.get("fmdt_bin") or "", os.X_OK),
            "systemd": nightctl.has_systemd(), "unit": nightctl.UNIT, "state_dir": STATE_DIR,
            "folders": folders()}
