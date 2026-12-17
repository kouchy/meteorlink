"""FMDT: detection settings and presets, live wrapper, pause, command and terminal output of each run."""

import datetime as dt
import glob
import os
import re
import shlex
import shutil
import signal
import threading
import time

from meteorlink.core import STATE_DIR, STATE_FILE, iso, read_json, tail_lines, write_json
from meteorlink.campaign.night import current_night
from meteorlink.campaign.options import FMDT_SCRIPT_OPTS, check_options
from meteorlink.campaign.runnight import expand_rn, run_night_defaults


def parse_fmdt_params(path):
    """fmdt_params.txt written by run_night.sh: 'hyst=55/80 knn=10 ddev=4 margin=15'."""
    try:
        with open(path) as f:
            txt = f.read()
    except OSError:
        return None
    m = re.search(r"hyst=([\d.]+)/([\d.]+)\s+knn=([\d.]+)\s+ddev=([\d.]+)", txt)
    if not m:
        return None
    o = re.search(r"\sopts=(.*)$", txt.strip())
    return {"hyst_lo": m.group(1), "hyst_hi": m.group(2), "knn_d": m.group(3), "trk_ddev": m.group(4),
            "opts": o.group(1).strip() if o else "", "raw": txt.strip()}


FMDT_CMD_DIR = os.path.join(STATE_DIR, "fmdt_cmd")
FMDT_PAUSE = os.path.join(STATE_DIR, "fmdt_paused")   # exists = FMDT stopped from the dashboard (see fmdt_pause)


def fmdt_live_wrapper(real):
    """run_night.sh sends the stdout of FMDT to tracks.txt: a file, so FMDT keeps its header and parameters in its
    buffer until the run ends. This small launcher (given to run_night.sh as FMDT_BIN) starts the same program with a
    line-buffered stdout (stdbuf -oL), so the FMDT console of the Logs tab shows them at once. Same process (exec),
    same arguments, same output files."""
    real = os.path.realpath(real)
    if not shutil.which("stdbuf") or not os.access(real, os.X_OK):
        return None
    path = os.path.join(STATE_DIR, "fmdt_live_stdout.sh")
    _, pidf = live_files()
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = path + ".tmp"   # new file then rename: a copy of the script still running keeps reading the old one
        with open(tmp, "w") as f:
            f.write("#!/bin/sh\n# written by the dashboard: FMDT with a line-buffered stdout (live console)\n"
                    "# FMDT stopped from the dashboard: while %s exists, wait here (the FIFO is not opened, the\n"
                    "# acquisition goes on without FMDT); leave when the acquisition is gone\n"
                    "P=%s; A=\"${ACQ_PIDFILE:-%s}\"\n"
                    "while [ -e \"$P\" ]; do\n"
                    "    pid=$(cat \"$A\" 2>/dev/null); [ -n \"$pid\" ] && kill -0 \"$pid\" 2>/dev/null || exit 0\n"
                    "    sleep 1\n"
                    "done\n"
                    "exec stdbuf -oL %s \"$@\"\n" % (os.path.basename(FMDT_PAUSE), shlex.quote(FMDT_PAUSE),
                                                    pidf, shlex.quote(real)))
        os.chmod(tmp, 0o755)
        os.replace(tmp, path)
    except OSError:
        return None
    return path


def fmdt_pause(p):
    """Stop / start FMDT during the night, the acquisition and the raw recording going on. Stop: create FMDT_PAUSE, then
    SIGUSR1 to basler_meteor_night (FIFO closed: FMDT ends cleanly); run_night.sh restarts the launcher, which waits
    while FMDT_PAUSE exists. Start: remove FMDT_PAUSE, the launcher starts FMDT within a second."""
    paused = bool(p.get("paused"))
    night, procs, state = current_night()
    if not night["running"] or not procs["run_night"] or not procs["acq"]:
        return 409, {"error": "no night running"}
    env = procs["run_night"][0]["env"]
    path = os.path.join(STATE_DIR, "fmdt_live_stdout.sh")
    if os.path.realpath(env.get("FMDT_BIN", "")) != os.path.realpath(path):
        return 409, {"error": "this night was not started from the dashboard (FMDT_BIN is not its launcher)"}
    with open(path) as f:
        cur = f.read()
    if os.path.basename(FMDT_PAUSE) not in cur:   # night started before this feature: same launcher + the wait
        m = re.search(r"exec stdbuf -oL (\S+)", cur)
        if not m or not fmdt_live_wrapper(shlex.split(m.group(1))[0]):
            return 500, {"error": "cannot update the FMDT launcher %s" % path}
    if not paused:
        try:
            os.remove(FMDT_PAUSE)
        except FileNotFoundError:
            pass
        return 200, {"ok": True, "paused": False}
    _, pidf = live_files(env)
    try:
        with open(pidf) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return 409, {"error": "no acquisition pid file %s" % pidf}
    if pid not in [a["pid"] for a in procs["acq"]]:
        return 409, {"error": "pid %d in %s is not the running basler_meteor_night" % (pid, pidf)}
    with open(FMDT_PAUSE, "w") as f:
        f.write(iso(time.time()) + "\n")
    if procs["fmdt"]:
        os.kill(pid, signal.SIGUSR1)   # FMDT ends cleanly (tracks written); its restart waits
    if state and state.get("tag") == env.get("DASHBOARD_LAUNCH"):
        state.setdefault("fmdt_applied", []).append({"t": iso(time.time()), "paused": True})   # not a crash
        write_json(STATE_FILE, state)
    return 200, {"ok": True, "paused": True}


def remember_fmdt_cmd(procs):
    """The command line of each running FMDT, kept by run name: shown at the top of the FMDT console, also after the run."""
    for pr in procs.get("fmdt", []):
        argv = pr.get("argv") or []
        if "--trk-roi-path" not in argv[:-1]:
            continue
        run = os.path.basename(os.path.dirname(argv[argv.index("--trk-roi-path") + 1]))
        path = os.path.join(FMDT_CMD_DIR, run + ".txt")
        if re.match(r"\d{8}_\d{6}_run_\d+$", run) and not os.path.exists(path):
            try:
                os.makedirs(FMDT_CMD_DIR, exist_ok=True)
                with open(path, "w") as f:
                    f.write(" ".join(shlex.quote(a) for a in argv) + "\n")
            except OSError:
                pass


class TermFile:
    """A growing text file read as a terminal would show it: only the new bytes are read at each call, a carriage
    return rewrites the current line (FMDT prints its progress that way), a line feed ends it."""
    CACHE = {}

    def __init__(self):
        self.pos, self.lines, self.cur = 0, [], ""

    @classmethod
    def read(cls, path, keep=5000):
        t = cls.CACHE.setdefault(path, cls())
        try:
            size = os.path.getsize(path)
            if size < t.pos:
                t.pos, t.lines, t.cur = 0, [], ""
            with open(path, "rb") as f:
                f.seek(t.pos)
                data = f.read(64 * 1024 * 1024)
                t.pos += len(data)
        except OSError:
            return []
        parts = data.decode(errors="replace").split("\n")
        for i, part in enumerate(parts):
            if "\r" in part:
                segs = part.split("\r")
                last = next((x for x in reversed(segs) if x), "")
                t.cur = last if segs[0] == "" or len(segs) > 1 else t.cur + last
            else:
                t.cur += part
            if i < len(parts) - 1:
                t.lines.append(t.cur)
                t.cur = ""
        del t.lines[:-keep]
        if len(cls.CACHE) > 8:
            for k in list(cls.CACHE)[:-8]:
                del cls.CACHE[k]
        return t.lines + ([t.cur] if t.cur else [])


def fmdt_info(out, started, procs):
    remember_fmdt_cmd(procs)
    runs = []
    for d in glob.glob(os.path.join(out, "fmdt", "*_run_*")):
        m = re.match(r"(\d{8}_\d{6})_run_(\d+)$", os.path.basename(d))
        if not m:
            continue
        t = dt.datetime.strptime(m.group(1), "%Y%m%d_%H%M%S").replace(tzinfo=dt.timezone.utc).timestamp()
        runs.append((t, m.group(1), int(m.group(2)), d))
    launch = None
    if runs:
        cand = [r for r in runs if started is None or r[0] >= started - 5]
        if cand:
            launch = max(cand)[1]
    mine = sorted([r for r in runs if r[1] == launch], key=lambda r: r[2])
    info = {"launch": launch, "runs": len(mine), "restarts": max(0, len(mine) - 1),
            "running": bool(procs["fmdt"]), "pids": [p["pid"] for p in procs["fmdt"]]}
    if mine:
        last = mine[-1][3]
        info["current_dir"] = last
        info["stderr_tail"] = terminal_lines(tail_lines(os.path.join(last, "stderr.log"), 15, 64 * 1024))
        try:
            info["tracks_bytes"] = os.path.getsize(os.path.join(last, "tracks.txt"))
        except OSError:
            pass
        cur = parse_fmdt_params(os.path.join(last, "fmdt_params.txt"))
        if cur:
            info["params"] = cur
    if procs["fmdt"]:   # options of the running FMDT, without the program and the paths set by run_night.sh
        argv, opts, skip = procs["fmdt"][0]["argv"][1:], [], False
        for i, a in enumerate(argv):
            if skip:
                skip = False
                continue
            if a in FMDT_SCRIPT_OPTS and a not in ("--log-trk-end",):
                skip = i + 1 < len(argv) and not argv[i + 1].startswith("--")
                continue
            if a != "--log-trk-end":
                opts.append(a)
        info["cmd_opts"] = " ".join(opts)
    return info


FMDT_PARAMS = [  # key, run_night.sh variable, FMDT option, (min, max), integer?
    ("hyst_lo", "FMDT_HYST_LO", "--ccl-hyst-lo", (0, 255), True),
    ("hyst_hi", "FMDT_HYST_HI", "--ccl-hyst-hi", (0, 255), True),
    ("knn_d", "FMDT_KNN_D", "--knn-d", (1, 1000), False),
    ("trk_ddev", "FMDT_TRK_DDEV", "--trk-ddev", (0.1, 100), False),
]
PRESETS_FILE = os.path.join(STATE_DIR, "fmdt_presets.json")
CAMPAIGN_PRESET, DEMO_PRESET = "acA1920-40um", "acA2040-55um"
PRESET_DEFS = {
    # campaign camera: follows run_night.sh until values are saved from the dashboard
    CAMPAIGN_PRESET: {"label": "acA1920-40um · campaign · 1920×1200", "follow": True},
    # demo videos: the settings calibrated on them (2026-12-10: 12/22 finds 8/8 meteors, 30/50 only 4/8)
    DEMO_PRESET: {"label": "acA2040-55um · demo · 2048×1536", "follow": False,
                  "values": {"hyst_lo": "12", "hyst_hi": "22", "knn_d": "40", "trk_ddev": "7"}},
}
PRESETS_LOCK = threading.Lock()


def rn_fmdt_params():
    rnd = run_night_defaults()
    return {k: expand_rn(rnd.get(var, "")) for k, var, _, _, _ in FMDT_PARAMS}


def check_fmdt_params(d):
    """Validate the 4 settings; returns (values as strings, error)."""
    out = {}
    for k, var, opt, (lo, hi), integer in FMDT_PARAMS:
        try:
            v = float(str(d.get(k, "")).strip())
        except ValueError:
            return None, "%s: not a number" % opt
        if not lo <= v <= hi or (integer and v != int(v)):
            return None, "%s must be %s between %g and %g" % (opt, "an integer" if integer else "a number", lo, hi)
        out[k] = "%d" % v if integer else "%g" % v
    if int(out["hyst_lo"]) > int(out["hyst_hi"]):
        return None, "--ccl-hyst-lo must be <= --ccl-hyst-hi"
    return out, None


def load_presets():
    saved = read_json(PRESETS_FILE, {}) or {}
    rn = rn_fmdt_params()
    res = {}
    for pid, d in PRESET_DEFS.items():
        cur = dict(d, **saved.get(pid, {}))
        if cur.get("follow"):
            cur["values"] = rn
        res[pid] = {"id": pid, "label": d["label"], "follow": bool(cur.get("follow")), "values": cur["values"],
                    "saved": cur.get("saved")}
    return res


def preset_values(pid):
    return load_presets().get(pid, {}).get("values") or rn_fmdt_params()


def live_files(env=None):
    """fmdt_live.env (re-read by run_night.sh at each FMDT start) and the acquisition pid file."""
    env = env or {}
    rnd = run_night_defaults()
    live = env.get("FMDT_LIVE") or expand_rn(rnd.get("FMDT_LIVE", "$HOME/.local/state/meteor_dashboard/fmdt_live.env"))
    pidf = env.get("ACQ_PIDFILE") or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid(),
                                                  "meteor_acq.pid")
    return live, pidf


def apply_fmdt_live(p):
    """Change the 4 FMDT settings (+ any other FMDT options, `opts`) of the running night without stopping the acquisition: write fmdt_live.env, then
    SIGUSR1 to basler_meteor_night, which closes the FIFO; FMDT ends cleanly and run_night.sh restarts it with them."""
    night, procs, state = current_night()
    if not night["running"] or not procs["run_night"] or not procs["acq"]:
        return 409, {"error": "no night running"}
    vals, err = check_fmdt_params(p.get("values") or {})
    if err:
        return 400, {"error": err}
    opts = " ".join(str(p.get("opts") or "").split())
    bad = [i for i in check_options({"fmdt_live": opts}) if i["field"] == "fmdt_live" and i["level"] == "error"]
    if bad:
        return 400, {"error": "; ".join(i["msg"] for i in bad)}
    env = procs["run_night"][0]["env"]
    live, pidf = live_files(env)
    try:
        with open(pidf) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return 409, {"error": "no acquisition pid file %s (run_night.sh too old?)" % pidf}
    if pid not in [a["pid"] for a in procs["acq"]]:
        return 409, {"error": "pid %d in %s is not the running basler_meteor_night" % (pid, pidf)}
    os.makedirs(os.path.dirname(live), exist_ok=True)
    tmp = live + ".tmp"
    with open(tmp, "w") as f:
        f.write("# written by the meteor dashboard %s (preset %s), re-read by run_night.sh at each FMDT start\n"
                % (iso(time.time()), p.get("preset") or "-"))
        for k, var, _, _, _ in FMDT_PARAMS:
            f.write("%s=%s\n" % (var, vals[k]))
        f.write("FMDT_LIVE_OPTS=%s\n" % opts)   # any other options (run_night.sh: safe characters only)
    os.replace(tmp, live)
    os.kill(pid, signal.SIGUSR1)
    if state and state.get("tag") == env.get("DASHBOARD_LAUNCH"):
        state.setdefault("fmdt_applied", []).append({"t": iso(time.time()), "values": vals, "opts": opts,
                                                      "preset": p.get("preset")})
        write_json(STATE_FILE, state)
    return 200, {"ok": True, "pid": pid, "file": live, "values": vals, "opts": opts}


def save_preset(p):
    pid = p.get("id")
    if pid not in PRESET_DEFS:
        return 400, {"error": "unknown preset"}
    with PRESETS_LOCK:
        saved = read_json(PRESETS_FILE, {}) or {}
        if p.get("reset"):
            saved.pop(pid, None)  # back to the built-in definition
        else:
            vals, err = check_fmdt_params(p.get("values") or {})
            if err:
                return 400, {"error": err}
            saved[pid] = {"follow": False, "values": vals, "saved": iso(time.time())}
        write_json(PRESETS_FILE, saved)
    return 200, {"ok": True, "presets": load_presets()}


def terminal_lines(lines):
    """As a terminal shows them: a carriage return (\\r) brings the cursor back, the following text overwrites the line
    (FMDT prints its progress on stderr as one line rewritten with \\r at every frame)."""
    out = []
    for line in lines:
        if "\r" in line:
            segs = [x for x in line.split("\r") if x]
            line = segs[-1] if segs else ""
        out.append(line)
    return out


def fmdt_runs(out):
    """FMDT run folders of a night, oldest first: [(name, path)]."""
    runs = []
    for d in glob.glob(os.path.join(out, "fmdt", "*_run_*")):
        m = re.match(r"(\d{8}_\d{6})_run_(\d+)$", os.path.basename(d))
        if m:
            runs.append((m.group(1), int(m.group(2)), d))
    return [(os.path.basename(d), d) for _, _, d in sorted(runs)]
