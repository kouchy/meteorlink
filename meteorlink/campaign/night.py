"""State of the current night: what the night runner says, meteors found, history of the counters."""

import datetime as dt
import glob
import os
import time

from meteorlink.recording import layout
from meteorlink.core import iso, read_json, write_json
from meteorlink.campaign import nightctl, nightrun
from meteorlink.campaign.procs import scan_procs


def newest(pattern):
    files = glob.glob(pattern)
    return max(files, key=lambda p: os.path.getmtime(p)) if files else None


def final_summary(out, started=None):
    """What the camera driver counted when the night in out ended, {path, text}: its newest summary file, if it is of the
    launch that began at started. None while the night runs, and for a night that did not end cleanly."""
    try:
        path = newest(os.path.join(layout.Paths(out).acquisition, "summary_*.txt"))
        if not path or (started and os.path.getmtime(path) < started):
            return None
        with open(path, errors="replace") as f:
            return {"path": path, "text": f.read().strip("\n")}   # (the file starts with an empty line)
    except OSError:
        return None


def tag_time(tag):
    try:
        return dt.datetime.strptime(tag, "%Y%m%d_%H%M%S").replace(tzinfo=dt.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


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


def error_id(rid, e):
    """The id of a failure of a runner as the page and acknowledged.json know it: <runner>/<id> (unique among the
    runners; the ids of the one runner of before as they were)."""
    return "%s/%s" % (rid, e) if rid and e else e


def deleted(plan, run):
    """The recording of a night that finished well was deleted since: its folder is gone while its disk is there. Not
    for a night that failed or was refused (its error is still to be seen), nor for a disk that is unplugged."""
    out = plan.get("out")
    return bool(out) and run.get("status") == "finished" and not os.path.isdir(out) and \
        not nightrun.disk_missing(out, plan.get("mount"))


def nights_shown():
    """The runners Monitor shows: those that record, else that are stopping or waiting, and those of the last night
    (the name of the night of the newest plan) that have ended and whose recording was not deleted since. Recording
    first, then the newest."""
    out = []
    for rid in nightctl.runner_ids():
        plan = nightctl.plan(rid)
        out.append((rid, plan, nightctl.state(rid, plan)))
    if not out:
        return []
    last = max(out, key=lambda x: x[1].get("created") or 0)[1].get("night")
    keep = [x for x in out if nightctl.running(x[2]) or nightctl.runner_alive(x[2])
            or (x[1].get("night") == last and not deleted(x[1], x[2]))]
    keep.sort(key=lambda x: (not nightctl.running(x[2]), -(x[1].get("created") or 0)))
    return keep


def current_nights():
    """[(night, procs, state)] of the runners Monitor shows (nights_shown)."""
    return [night_of(rid, plan, run) for rid, plan, run in nights_shown()]


def recording_outs():
    """The folders of the runners that record now, the newest night first: the `out` of the nights current_nights()
    gives as running, in its order. For who only asks that (each request of the Viewer, through recordinghost): the
    plan and the state of each runner are read, and nothing is asked about their processes nor about the other
    programs of the machine, which current_nights() does for Monitor (15 ms on a Raspberry Pi 5)."""
    found = []
    for rid in nightctl.runner_ids():
        plan = nightctl.plan(rid)
        if plan.get("out") and nightctl.running(nightctl.state(rid, plan)):
            found.append((-(plan.get("created") or 0), plan["out"]))
    found.sort(key=lambda x: x[0])   # (a stable sort, as the one of nights_shown: the same order for the same date)
    return [out for _, out in found]


def current_night(rid=False):
    """(night, procs, state) of the runner rid; rid not given: the first one Monitor shows (one that records), or
    nothing planned."""
    if rid is not False:
        return night_of(rid, nightctl.plan(rid), nightctl.state(rid))
    shown = nights_shown()
    if shown:
        return night_of(*shown[0])
    return night_of(None, {}, {})


def night_of(rid, plan, run):
    """The night of the runner rid (its plan.json) and what it says (run.json): (night, procs, state). state holds the
    plan and the run as they are on the disk."""
    procs = scan_procs(dict(run, runner=rid))
    running = nightctl.running(run)
    night = {"running": running, "from_dashboard": bool(plan), "out": plan.get("out"), "runner": rid,
             "night": plan.get("night"), "camera_key": plan.get("camera_key"), "campaign": plan.get("campaign"),
             "scheduled": bool(plan.get("schedule"))}   # started by the schedule of its camera (schedule.py)
    if plan:
        stop = read_json(nightctl.files(rid)["stop"], {}) or {}
        fm = run.get("fmdt") or {}
        night.update(
            status=run.get("status") or ("starting" if nightctl.runner_alive(run) else "not started"),
            started=tag_time(run.get("launch")) or plan.get("created"),   # this launch: the log is read from it
            night_started=tag_time((run.get("launches") or [None])[0]) or plan.get("created"),
            until=plan.get("until"), duration_min=plan.get("duration_min"), launch=run.get("launch"),
            resumes=run.get("resumes", 0), events=(run.get("events") or [])[-5:], error=run.get("error"),
            error_id=error_id(rid, run.get("error_id")), waiting=run.get("waiting"), ended_by=run.get("ended_by"), disk_full_at=run.get("disk_full_at"), runner_lost=runner_lost(run),
            clock_wrong=run.get("clock_wrong") is True,   # resumed, it waits for a clock that went back in time
            driver=(plan.get("driver") or {}).get("name"), camera=plan.get("camera_label") or plan.get("camera"),
            camera_name=plan.get("camera_name"),
            simulated=bool(plan.get("simulated")), restart_after_reboot=bool(plan.get("restart_after_reboot")),
            fmdt_state=fm.get("state"), fmdt_run_started=fm.get("started"), fmdt_error=fm.get("error"), fmdt_error_id=error_id(rid, fm.get("error_id")),
            fmdt_preset=((plan.get("fmdt") or {}).get("preset") or {}).get("name"),
            fmdt_enabled=bool((plan.get("fmdt") or {}).get("enabled")), fmdt_why_off=(plan.get("fmdt") or {}).get("why_off"),
            console_log=run.get("console_log"),
            stopping=running and (run.get("status") == "stopping" or stop.get("plan_id") == plan.get("plan_id")))
    else:
        night["stopping"] = False
    end = nightrun.plan_end(plan) if plan else None
    night["end_planned"] = end
    if plan:
        end, moved = nightrun.night_end(plan, nightctl.files(rid)["end"])
        if moved:
            night["end_override"] = "later" if night["end_planned"] is not None and end > night["end_planned"] else "earlier"
    night["end"] = end
    return night, procs, {"plan": plan, "run": run}


def runner_of(p):
    """(the runner a request of Monitor is about: p["runner"], else the one that records; error). "" names the
    runner of before."""
    if "runner" in p and p["runner"] is not None:
        rid = p["runner"] or None
        if rid not in nightctl.runner_ids():
            return None, "no night of the runner %s" % rid
        return rid, None
    running = nightctl.running_ids()
    if len(running) > 1:
        return None, "%d cameras record: which one? (runner)" % len(running)
    return (running[0] if running else current_night()[0].get("runner")), None


def set_end_override(rid, t):
    """The end of the night of the runner rid set from Monitor, earlier or later (None: back to the planned end);
    the runner reads it."""
    plan = nightctl.plan(rid)
    if t is None:
        try:
            os.remove(nightctl.files(rid)["end"])
        except FileNotFoundError:
            pass
    else:
        write_json(nightctl.files(rid)["end"], {"plan_id": plan.get("plan_id"), "t": t, "set": iso(time.time())})


_COUNTED = {}   # night folder -> [(time, meteors counted in its runs without clips)], as seen by this server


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
    # the runs that write no clip: counted from what FMDT says, and their pace from the counts seen here since
    counted = layout.meteors_without_clips(out)
    extra = sum(counted.values())
    seen = _COUNTED.setdefault(out, [])
    if seen:   # FMDT may take a meteor back (a track that turns into noise): the count shown never goes down
        extra = max(extra, seen[-1][1])
    if counted:
        if not seen or seen[-1][1] != extra:
            seen.append((now, extra))
        del seen[:max(0, len(seen) - 5000)]
    since = lambda s: extra - next((c for t, c in reversed(seen) if now - t >= s), seen[0][1] if seen else extra)
    return {
        "total": len(items) + extra,
        "this_launch": len(mine) + min(extra, sum(c for r, c in counted.items() if launch and r.startswith(launch))),
        "last_hour": sum(1 for i in items if now - i[0] < 3600) + since(3600),
        "last_10min": sum(1 for i in items if now - i[0] < 600) + since(600),
        "latest": [{"name": os.path.basename(p), "path": p, "mtime": iso(t), "size": s} for t, p, s in items[:n]],
        "clips": not (launch and any(r.startswith(launch) for r in counted)),   # False: this launch writes no clip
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
