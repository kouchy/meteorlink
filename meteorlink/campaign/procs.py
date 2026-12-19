"""Processes of the night, read from /proc (works whoever started the night), and the tmux session."""

import os

from meteorlink.core import CFG, run

TMUX = ["tmux", "-L", "meteorlink"]
TMUX_LEGACY = ["tmux", "-L", "geminids"]   # the server of a night started by the first versions (2026)
TMUX_SESSION = "night"


try:
    CLK_TCK = os.sysconf("SC_CLK_TCK")
    with open("/proc/stat") as _f:
        BOOT_TIME = next(int(l.split()[1]) for l in _f if l.startswith("btime"))
except (OSError, ValueError, StopIteration, AttributeError):
    CLK_TCK, BOOT_TIME = 100, 0


def proc_start(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            fields = f.read().rsplit(")", 1)[1].split()
        return BOOT_TIME + int(fields[19]) / CLK_TCK
    except (OSError, ValueError, IndexError):
        return None


def proc_ppid(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return int(f.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def proc_env(pid):
    try:
        with open("/proc/%d/environ" % pid, "rb") as f:
            items = f.read().split(b"\0")
    except OSError:
        return {}
    env = {}
    for it in items:
        if b"=" in it:
            k, v = it.split(b"=", 1)
            env[k.decode(errors="replace")] = v.decode(errors="replace")
    return env


def scan_procs():
    """Return the processes of interest: run_night, acq, preview, configure, fmdt, gps, viewer."""
    res = {k: [] for k in ("run_night", "acq", "preview", "configure", "fmdt", "gps", "viewer")}
    me = os.getpid()
    for d in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if not d.isdigit() or int(d) == me:
            continue
        pid = int(d)
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        if not argv:
            continue
        b0 = os.path.basename(argv[0])
        info = {"pid": pid, "argv": argv, "start": proc_start(pid)}
        if b0 in ("bash", "sh", "run_night.sh") and any(os.path.basename(a) == "run_night.sh" for a in argv[:3]):
            info["env"] = proc_env(pid)
            info["ppid"] = proc_ppid(pid)
            res["run_night"].append(info)
        elif b0 == "basler_meteor_night":
            if "--configure-only" in argv:
                res["configure"].append(info)
            elif any(a.startswith(CFG.get("preview_root", "/dev/shm/meteor_preview")) for a in argv):
                info["env"] = proc_env(pid)
                res["preview"].append(info)
            else:
                res["acq"].append(info)
        elif b0.startswith("fmdt-detect"):
            res["fmdt"].append(info)
        elif b0 == "gpspipe" and "-n" not in argv:
            res["gps"].append(info)
        else:
            low = " ".join(argv[:2]).lower()
            if "pylonviewer" in low or "pylon viewer" in low or b0.lower().startswith("pylonviewer"):
                res["viewer"].append(info)
    # run_night.sh forks subshells (FIFO watcher) with the same command line: keep the top-level script only
    rn_pids = {p["pid"] for p in res["run_night"]}
    res["run_night"] = [p for p in res["run_night"] if p.get("ppid") not in rn_pids]
    return res


def arg_value(argv, name):
    for i, a in enumerate(argv[:-1]):
        if a == name:
            return argv[i + 1]
    return None


def tmux_server():
    """The tmux server that holds the session of the night (ours, or that of a night started by a first version),
    or None."""
    for t in (TMUX, TMUX_LEGACY):
        if run(t + ["has-session", "-t", TMUX_SESSION], timeout=5)[0] == 0:
            return t
    return None


def tmux_attach():
    """The command that opens the console of the night."""
    return " ".join((tmux_server() or TMUX) + ["attach", "-t", TMUX_SESSION])
