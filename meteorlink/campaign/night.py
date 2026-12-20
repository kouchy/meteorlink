"""State of the current night: what the night runner says, meteors found, history of the counters."""

import datetime as dt
import glob
import os
import time

from meteorlink.review import layout
from meteorlink.core import iso, read_json, write_json
from meteorlink.campaign import nightctl, nightrun
from meteorlink.campaign.procs import scan_procs


def newest(pattern):
    files = glob.glob(pattern)
    return max(files, key=lambda p: os.path.getmtime(p)) if files else None


def tag_time(tag):
    try:
        return dt.datetime.strptime(tag, "%Y%m%d_%H%M%S").replace(tzinfo=dt.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def end_override_file():
    return os.path.join(nightctl.files()["dir"], "end_override.json")


CAMPAIGN_START = time.time()


def runner_lost(run, quiet_s=120, settle_s=90):
    """The runner of a night that has not ended is gone (a crash that systemd did not or could not start again): the
    status it wrote last is not final, it is not alive, and it has written nothing for quiet_s. Not in the first
    settle_s of Campaign: at boot the runner may not have written yet (it resumes, or says why not)."""
    if not run or run.get("status") in nightrun.STATUS_FINAL + ("interrupted",) or nightctl.runner_alive(run):
        return False
    if time.time() - CAMPAIGN_START < settle_s:
        return False
    try:
        t = dt.datetime.strptime(run.get("updated") or "", "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return True
    return time.time() - t > quiet_s


def current_night():
    """The night planned last (plan.json) and what its runner says (run.json): (night, procs, state). state holds
    the plan and the run as they are on the disk."""
    plan, run = nightctl.plan(), nightctl.state()
    procs = scan_procs(run)
    running = nightctl.running(run)
    night = {"running": running, "from_dashboard": bool(plan), "out": plan.get("out")}
    if plan:
        stop = read_json(nightctl.files()["stop"], {}) or {}
        fm = run.get("fmdt") or {}
        night.update(
            status=run.get("status") or ("starting" if nightctl.runner_alive(run) else "not started"),
            started=tag_time(run.get("launch")) or plan.get("created"),   # this launch: the log is read from it
            night_started=tag_time((run.get("launches") or [None])[0]) or plan.get("created"),
            until=plan.get("until"), duration_min=plan.get("duration_min"), launch=run.get("launch"),
            resumes=run.get("resumes", 0), events=(run.get("events") or [])[-5:], error=run.get("error"),
            error_id=run.get("error_id"), waiting=run.get("waiting"), runner_lost=runner_lost(run),
            driver=(plan.get("driver") or {}).get("name"), camera=plan.get("camera_label") or plan.get("camera"),
            camera_name=plan.get("camera_name"),
            simulated=bool(plan.get("simulated")), restart_after_reboot=bool(plan.get("restart_after_reboot")),
            fmdt_state=fm.get("state"), fmdt_error=fm.get("error"), fmdt_error_id=fm.get("error_id"),
            fmdt_preset=((plan.get("fmdt") or {}).get("preset") or {}).get("name"),
            fmdt_enabled=bool((plan.get("fmdt") or {}).get("enabled")), fmdt_why_off=(plan.get("fmdt") or {}).get("why_off"),
            console_log=run.get("console_log"),
            stopping=running and (run.get("status") == "stopping" or stop.get("plan_id") == plan.get("plan_id")))
    else:
        night["stopping"] = False
    end = nightrun.plan_end(plan) if plan else None
    night["end_planned"] = end
    ov = read_json(end_override_file(), {}) or {}
    if running and ov.get("plan_id") == plan.get("plan_id") and ov.get("t") and (end is None or ov["t"] < end):
        end = ov["t"]
        night["end_override"] = True
    night["end"] = end
    return night, procs, {"plan": plan, "run": run}


def set_end_override(t):
    """The end moved earlier from Monitor (None: back to the planned end)."""
    plan = nightctl.plan()
    if t is None:
        try:
            os.remove(end_override_file())
        except FileNotFoundError:
            pass
    else:
        write_json(end_override_file(), {"plan_id": plan.get("plan_id"), "t": t, "set": iso(time.time())})


def meteors_info(out, launch, n=12):
    files = layout.Paths(out).clip_files()
    items = []
    for p in files:
        try:
            st = os.stat(p)
        except OSError:
            continue
        items.append((st.st_mtime, p, st.st_size))
    items.sort(reverse=True)
    now = time.time()
    mine = [i for i in items if launch and os.path.basename(i[1]).startswith(launch)]
    return {
        "total": len(items),
        "this_launch": len(mine),
        "last_hour": sum(1 for i in items if now - i[0] < 3600),
        "last_10min": sum(1 for i in items if now - i[0] < 600),
        "latest": [{"name": os.path.basename(p), "path": p, "mtime": iso(t), "size": s} for t, p, s in items[:n]],
    }


def history(status, max_points=600):
    """Per-interval rates for the charts (decimated)."""
    pts = []
    for a, b in zip(status, status[1:]):
        if a["t"] is None or b["t"] is None or b["t"] <= a["t"] or b["grabbed"] < a["grabbed"]:
            continue
        dtt = b["t"] - a["t"]
        pts.append({
            "t": b["t"],
            "grab_fps": round((b["grabbed"] - a["grabbed"]) / dtt, 2),
            "disk_fps": b["disk_fps"],
            "free_gb": b["free_gb"],
            "pool_used": round(100.0 * (1 - b["pool_free"] / max(1, b["pool"])), 1),
            "dropped": (b["dropped"] or 0) - (a["dropped"] or 0),
            "gaps": b["gaps"] - a["gaps"],
            "queue": b["queue"] or 0,
            "black": b.get("black"),
            "noise": b.get("noise"),
        })
    if len(pts) > max_points:
        step = len(pts) / max_points
        pts = [pts[int(i * step)] for i in range(max_points)]
    return pts


def delta_since(status, key, seconds):
    """Increase of a cumulative counter during the last `seconds` (within the same acquisition process)."""
    if not status:
        return 0
    last = status[-1]
    ref = None
    for s in reversed(status):
        if s["t"] is not None and last["t"] is not None and last["t"] - s["t"] > seconds:
            break
        if s[key] is not None and s[key] <= (last[key] or 0):
            ref = s
    if ref is None or last[key] is None:
        return 0
    return last[key] - (ref[key] or 0)
