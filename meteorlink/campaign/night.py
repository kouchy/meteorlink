"""State of the current night: session, running processes, meteors found, history of the counters."""

import datetime as dt
import glob
import os
import time

from meteorlink.core import STATE_FILE, iso, read_json
from meteorlink.campaign.procs import arg_value, scan_procs


def newest(pattern):
    files = glob.glob(pattern)
    return max(files, key=lambda p: os.path.getmtime(p)) if files else None


def session_info(out):
    """Latest session_*.json of the night folder (frame size, pixel format)."""
    p = newest(os.path.join(out, "session_*.json"))
    return read_json(p, {}) if p else {}


def current_night():
    """Describe the running night (if any) or the last one started from the dashboard."""
    procs = scan_procs()
    state = read_json(STATE_FILE, {}) or {}
    rn = procs["run_night"][0] if procs["run_night"] else None
    acq = procs["acq"][0] if procs["acq"] else None
    night = {"running": bool(rn or acq), "from_dashboard": False}
    out = None
    if rn:
        env = rn["env"]
        out = env.get("OUT")
        night["run_night_pid"] = rn["pid"]
        night["started"] = rn["start"]
        night["from_dashboard"] = bool(state.get("tag")) and env.get("DASHBOARD_LAUNCH") == state.get("tag")
        night["until"] = arg_value(rn["argv"], "--until")
        night["duration_min"] = arg_value(rn["argv"], "--duration-min")
        night["emulator"] = env.get("PYLON_CAMEMU") is not None
        night["demo"] = env.get("DASHBOARD_DEMO") == "1"
    if acq:
        out = out or arg_value(acq["argv"], "--out-dir")
        night["acq_pid"] = acq["pid"]
        night["acq_started"] = acq["start"]
        night.setdefault("started", acq["start"])
        if not night.get("until"):
            night["until"] = arg_value(acq["argv"], "--until")
        if not night.get("duration_min"):
            night["duration_min"] = arg_value(acq["argv"], "--duration-min")
    if not night["running"] and state:
        out = state.get("out")
        night["from_dashboard"] = True
        night.update(started=state.get("started"), until=state.get("until"), duration_min=state.get("duration_min"),
                     emulator=state.get("emulator", False))
    if night["running"] and night["from_dashboard"]:
        night["console_log"] = state.get("console_log")
    elif not night["running"] and state:
        night["console_log"] = state.get("console_log")
    night["out"] = out
    night["stopping"] = bool(state.get("stop_requested") and night["running"]
                             and state.get("stop_requested", 0) >= (night.get("started") or 0))
    # end time
    end = None
    if night.get("until"):
        try:
            end = dt.datetime.strptime(night["until"], "%Y-%m-%dT%H:%M:%S").replace(
                tzinfo=dt.timezone.utc).timestamp()
        except ValueError:
            pass
    elif night.get("duration_min") and night.get("started"):
        try:
            end = night["started"] + float(night["duration_min"]) * 60
        except ValueError:
            pass
    # end moved EARLIER from the dashboard (Monitor): valid for this acquisition process only
    night["end_planned"] = end
    ov = state.get("end_override") or {}
    if night["running"] and acq and ov.get("acq_pid") == acq["pid"] and ov.get("t") and (end is None or ov["t"] < end):
        end = ov["t"]
        night["end_override"] = True
    night["end"] = end
    return night, procs, state


def meteors_info(out, launch, n=12):
    files = glob.glob(os.path.join(out, "meteors", "*.mp4"))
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
