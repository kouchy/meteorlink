"""The processes of the night, from what the night runner says (run.json: its pid, the driver's, FMDT's, the GPS
log's), the preview Campaign started, and a few programs found by name in /proc (Pylon Viewer holds the camera)."""

import os

from meteorlink.campaign import nightctl
from meteorlink.campaign.nightrun import alive
from meteorlink.core import STATE_DIR, read_json

try:
    CLK_TCK = os.sysconf("SC_CLK_TCK")
    with open("/proc/stat") as _f:
        BOOT_TIME = next(int(l.split()[1]) for l in _f if l.startswith("btime"))
except (OSError, ValueError, StopIteration, AttributeError):
    CLK_TCK, BOOT_TIME = 100, 0

PREVIEWS_DIR = os.path.join(STATE_DIR, "previews")   # a preview per camera (camera.start_preview): <id>.json
LEGACY_PREVIEW = os.path.join(STATE_DIR, "preview.json")   # the one preview of the versions before
CONFIGURING = {"on": False}


def proc_start(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            fields = f.read().rsplit(")", 1)[1].split()
        return BOOT_TIME + int(fields[19]) / CLK_TCK
    except (OSError, ValueError, IndexError):
        return None


def proc_argv(pid):
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
    except OSError:
        return []


def preview_infos():
    """The previews running (one per camera), the oldest first: what each preview file says, its pid alive."""
    out = []
    try:
        names = sorted(n for n in os.listdir(PREVIEWS_DIR) if n.endswith(".json"))
    except OSError:
        names = []
    for path in [os.path.join(PREVIEWS_DIR, n) for n in names] + [LEGACY_PREVIEW]:
        pv = read_json(path, None)
        if not isinstance(pv, dict) or not os.path.exists(path):
            continue
        argv = proc_argv(pv.get("pid")) if alive(pv.get("pid")) else None
        if argv is None or (argv and "preview" not in argv):   # over (Campaign restarted meanwhile), or its pid reused
            try:
                os.remove(path)
            except OSError:
                pass
            continue
        out.append(dict(pv, file=path))
    return sorted(out, key=lambda pv: pv.get("start") or 0)


def info(pid, start=None):
    return {"pid": pid, "argv": proc_argv(pid), "start": proc_start(pid) or start}


def scan_procs(run=None):
    """{run_night, acq, preview, configure, fmdt, gps, viewer}: lists of {pid, argv, start}. run_night is the night
    runner, acq the camera driver (the names of the first versions, kept for the page)."""
    res = {k: [] for k in ("run_night", "acq", "preview", "configure", "fmdt", "gps", "viewer")}
    runs = [run] if run is not None else [dict(nightctl.state(x), runner=x) for x in nightctl.runner_ids()]   # every runner
    for r in runs:
        pids = r.get("pids") or {}
        for key, name in (("run_night", "runner"), ("acq", "driver"), ("fmdt", "fmdt"), ("gps", "gps")):
            if alive(pids.get(name)) and (name == "runner" or alive(pids.get("runner"))):
                res[key].append(dict(info(pids[name]), runner=r.get("runner")))
    for pv in preview_infos():   # camera.start_preview
        res["preview"].append(dict(info(pv["pid"], pv.get("start")), preview=pv))
    if CONFIGURING["on"]:
        res["configure"].append({"pid": None, "argv": ["configure"], "start": None})
    for d in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if not d.isdigit():
            continue
        argv = proc_argv(int(d))
        low = " ".join(argv[:2]).lower()
        if argv and ("pylonviewer" in low or "pylon viewer" in low):
            res["viewer"].append({"pid": int(d), "argv": argv, "start": proc_start(int(d))})
    return res


def arg_value(argv, name):
    for i, a in enumerate(argv[:-1]):
        if a == name:
            return argv[i + 1]
    return None
