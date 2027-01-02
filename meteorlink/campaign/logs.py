"""Log view of the Logs tab: acquisition, night runner, encoder, preview and FMDT runs."""

import os
import re

from meteorlink.recording import encoder, layout
from meteorlink.campaign.camera import preview_folder
from meteorlink.core import run, tail_lines
from meteorlink.campaign.fmdt import TermFile, fmdt_runs, terminal_lines
from meteorlink.campaign import codec, nightctl, nightrun
from meteorlink.campaign.night import current_night, final_summary


def journal(unit, n):
    """The last n lines of the journal of a systemd service of the campaign (one of units.UNITS: never another)."""
    from meteorlink.campaign.units import UNITS
    u = next((x for x in UNITS.get().get("units") or [] if x["unit"] == unit), None)
    if u and not u.get("journal"):   # the journal of the network names the Wi-Fi networks around: not for every page
        return {"path": None, "lines": [], "runs": [], "error": "the journal of %s is not shown here (on the machine: journalctl -u %s)" % (unit, unit)}
    if not u:
        return {"path": None, "lines": [], "runs": [], "error": "%s is not a service of the campaign" % (unit,)}
    cmd = ["journalctl"] + (["--user"] if u["user"] else []) + ["-u", unit, "-n", str(max(1, int(n))), "--no-pager", "-o", "short-iso"]
    rc, out = run(cmd, timeout=15)
    lines = out.splitlines()
    res = {"path": " ".join(cmd[:-5]) + " -f", "lines": lines, "runs": [], "unit": unit, "active": u["active"]}
    if rc != 0:
        res["error"] = "journalctl: %s" % (lines[-1] if lines else "exit code %d" % rc)
    return res


def log_view(which, n, run="", runner=None, camera=None, unit=None):
    """runner: whose night it is ("-": the one runner of before, which has no id); None: the one that records. camera: the preview of
    this camera key (which=preview; None: the oldest preview). unit: the service whose journal is asked (which=unit)."""
    if which == "unit":
        return journal(unit, n)
    if which == "schedule":   # the scheduler of the nights of this camera, without systemd: its console
        rid = runner if runner and re.fullmatch(nightrun.RUNNER_RE, runner) and os.path.isdir(nightctl.files(runner)["dir"]) else None
        path = os.path.join(nightctl.files(rid)["dir"], "schedule_console.log") if rid else None
        return {"path": path, "runs": [], "lines": terminal_lines(tail_lines(path, n, 4 * 1024 * 1024)) if path and os.path.exists(path) else []}
    rid = None if runner == "-" else runner
    if runner and rid not in nightctl.runner_ids():
        return {"path": None, "lines": [], "runs": [], "error": "no night of the runner %s" % runner}
    night, procs, _ = current_night(rid) if runner else current_night()
    res = {"path": None, "lines": [], "runs": []}
    out = night.get("out")
    if which == "acq" and out:
        res["path"] = os.path.join(layout.Paths(out).acquisition, "acquisition.log")
        summ = final_summary(out, night.get("started"))
        if summ:
            res["summary"] = summ   # the night is over: what its driver counted, shown above its log
    elif which == "encoder" and out:   # its journal, said in words
        res["path"] = os.path.join(layout.Paths(out).events, encoder.JOURNAL)
        if os.path.exists(res["path"]):
            res["lines"] = codec.log_lines(tail_lines(res["path"], n, 4 * 1024 * 1024))
        return res
    elif which == "console":
        res["path"] = night.get("console_log")
    elif which == "preview" and preview_folder(procs, camera):
        res["path"] = os.path.join(preview_folder(procs, camera), "acquisition", "acquisition.log")
    elif which.startswith("fmdt") and out:
        runs = fmdt_runs(out)
        res["runs"] = [r[0] for r in runs]
        d = dict(runs).get(run) or (runs[-1][1] if runs else None)
        if not d:
            return res
        res["run"] = os.path.basename(d)
        err, std = os.path.join(d, "stderr.log"), os.path.join(d, "tracks.txt")
        res["running"] = any(d in " ".join(pr.get("argv") or []) for pr in procs["fmdt"])
        if which == "fmdt_err":
            res["path"], lines = err, TermFile.read(err)
        elif which == "fmdt_out":
            res["path"], lines = std, terminal_lines(tail_lines(std, 100000, 8 * 1024 * 1024))
        else:
            # What a terminal would show: the command, then stdout and stderr together. stdout (header, parameters, and
            # at the end the tracks table) goes to a file, so FMDT keeps it in its buffer until the run ends: while it
            # runs only stderr (the progress line) exists. Terminal order once it is all there: header and parameters,
            # progress, then tracks and statistics.
            e = TermFile.read(err)
            o = terminal_lines(tail_lines(std, 100000, 8 * 1024 * 1024))
            cut = next((i + 1 for i, l in enumerate(o) if "program is running" in l), 0)
            res["path"] = "%s + %s" % (std, err)
            try:
                with open(os.path.join(d, "command.txt")) as f:   # written by the night runner
                    cmd = ["$ " + f.read().strip(), ""]
            except OSError:
                cmd = []
            res["stdout_pending"] = not o
            lines = cmd + o[:cut] + e + o[cut:]
        res["lines"] = lines[-n:]
        return res
    if res["path"]:
        res["lines"] = terminal_lines(tail_lines(res["path"], n, 4 * 1024 * 1024))
    return res
