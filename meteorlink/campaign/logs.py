"""Log view of the Logs tab: acquisition, night runner, preview and FMDT runs."""

import os

from meteorlink.recording import layout
from meteorlink.campaign.camera import preview_folder
from meteorlink.core import tail_lines
from meteorlink.campaign.fmdt import TermFile, fmdt_runs, terminal_lines
from meteorlink.campaign import nightctl
from meteorlink.campaign.night import current_night


def log_view(which, n, run="", runner=None, camera=None):
    """runner: the camera of Monitor ("" the runner of before); None: the one that records. camera: the preview of
    this camera key (which=preview; None: the oldest preview)."""
    if runner and runner not in nightctl.runner_ids():
        return {"path": None, "lines": [], "runs": [], "error": "no night of the runner %s" % runner}
    night, procs, _ = current_night(runner or None) if runner else current_night()
    res = {"path": None, "lines": [], "runs": []}
    out = night.get("out")
    if which == "acq" and out:
        res["path"] = os.path.join(layout.Paths(out).acquisition, "acquisition.log")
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
