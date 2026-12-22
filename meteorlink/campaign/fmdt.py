"""FMDT during a night: its runs, the values applied live, pause, the terminal output of each run."""

import datetime as dt
import os
import re
import time

from meteorlink.recording import layout
from meteorlink.campaign import nightctl, presets
from meteorlink.core import iso, tail_lines, write_json
from meteorlink.campaign.night import current_night, runner_of
from meteorlink.recording.fmdtparams import check_fmdt_params  # shared with MeteorLink Catalog (its requests of computation)


def parse_fmdt_params(path):
    """fmdt_params.txt written by the night runner: 'hyst=55/80 knn=10 ddev=4 margin=15'."""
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


def fmdt_pause(p):
    """Stop / start FMDT during the night, the recording going on. Stop: the file fmdt_paused, then SIGUSR1 to the night
    runner (the driver closes the FIFO: FMDT ends cleanly, its tracks written; the runner does not start it again
    while the file is there). Start: the file removed, the runner starts FMDT within a second."""
    paused = bool(p.get("paused"))
    rid, err = runner_of(p)
    if err:
        return 400, {"error": err}
    night, procs, _ = current_night(rid)
    if not night["running"]:
        return 409, {"error": "no night running"}
    if not night.get("fmdt_enabled"):
        return 409, {"error": "no detection during this night: %s" % (night.get("fmdt_why_off") or "FMDT off")}
    f = nightctl.files(rid)
    if not paused:
        try:
            os.remove(f["paused"])
        except FileNotFoundError:
            pass
        if night.get("fmdt_state") == "given_up":
            nightctl.fmdt_retry(rid)
        return 200, {"ok": True, "paused": False}
    with open(f["paused"], "w") as fo:
        fo.write(iso(time.time()) + "\n")
    if procs["fmdt"]:
        nightctl.fmdt_restart(rid)
    return 200, {"ok": True, "paused": True}


def fmdt_retry(p):
    """FMDT given up after a crash loop: the night runner tries it again."""
    rid, err = runner_of(p)
    if err:
        return 400, {"error": err}
    night, _, _ = current_night(rid)
    if not night["running"] or night.get("fmdt_state") != "given_up":
        return 409, {"error": "FMDT was not given up"}
    nightctl.fmdt_retry(rid)
    return 200, {"ok": True}


def apply_fmdt_live(p):
    """Change the 4 FMDT settings (and any other FMDT options, `opts`) of the running night without stopping the
    recording: fmdt_live.json, then SIGUSR1 to the night runner, which restarts FMDT with them (FMDT ends cleanly)."""
    rid, err = runner_of(p)
    if err:
        return 400, {"error": err}
    night, procs, state = current_night(rid)
    if not night["running"]:
        return 409, {"error": "no night running"}
    if not night.get("fmdt_enabled"):
        return 409, {"error": "no detection during this night: %s" % (night.get("fmdt_why_off") or "FMDT off")}
    vals, err = check_fmdt_params(p.get("values") or {})
    if err:
        return 400, {"error": err}
    opts = " ".join(str(p.get("opts") or "").split())
    if opts:
        pre = (state["plan"].get("fmdt") or {}).get("preset") or {}
        _, err = presets.check_fmdt_options(opts, presets.fmdt_known(), pre.get("more"))
        if err:
            return 400, {"error": err}
    write_json(nightctl.files(rid)["live"], {"values": vals, "opts": opts, "t": iso(time.time()), "preset": p.get("preset")})
    pid = nightctl.fmdt_restart(rid)
    if not pid:
        return 409, {"error": "the night runner does not answer"}
    return 200, {"ok": True, "pid": pid, "file": nightctl.files(rid)["live"], "values": vals, "opts": opts}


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
    runs = []
    for d in layout.Paths(out).run_dirs():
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
    if mine:
        try:   # the command of the run (the night runner writes it), without the program and the paths it sets
            argv = open(os.path.join(mine[-1][3], "command.txt")).read().split()
        except OSError:
            argv = []
        argv = argv[argv.index("--vid-in-dec"):] if "--vid-in-dec" in argv else []
        opts, i = [], 0
        while i < len(argv):
            a = argv[i]
            i += 1
            if a in presets.NIGHT_OPTS:
                i += 1 if i < len(argv) and not argv[i].startswith("--") else 0
                continue
            opts.append(a)
        info["cmd_opts"] = " ".join(opts)
    return info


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
    for d in layout.Paths(out).run_dirs():
        m = re.match(r"(\d{8}_\d{6})_run_(\d+)$", os.path.basename(d))
        if m:
            runs.append((m.group(1), int(m.group(2)), d))
    return [(os.path.basename(d), d) for _, _, d in sorted(runs)]
