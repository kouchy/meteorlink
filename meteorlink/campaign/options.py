"""The options of fmdt-detect as its --help says them, and the check of the options typed in the page (the other
options of an FMDT preset, the options applied live in Monitor)."""

import os

from meteorlink.core import CFG, run
from meteorlink.recording.fmdtparams import parse_fmdt_help

_HELP_CACHE = {}


def help_options(binary, kind="fmdt"):
    """{option: takes a value?} read from the program's own --help, None when it cannot be read."""
    try:
        key = (binary, os.path.getmtime(binary))
    except OSError:
        return None
    if key not in _HELP_CACHE:
        rc, out = run([binary, "--help"], timeout=10)
        _HELP_CACHE.clear()
        _HELP_CACHE[key] = parse_fmdt_help(out)   # the same reading as the runner of MeteorLink Catalog
    return _HELP_CACHE[key]


def check_options_api(p):
    """POST /api/start/check {options | fmdt_live, more}: the problems of FMDT options typed in the page, as the
    preset editor and Monitor show them while they are typed."""
    from meteorlink.campaign.presets import check_fmdt_options
    issues = []
    for key, label in (("options", "Other FMDT options"), ("fmdt_live", "Other FMDT options (live)")):
        if key in p and str(p[key] or "").strip():
            _, err = check_fmdt_options(p[key], help_options(CFG.get("fmdt_bin") or ""), p.get("more"))
            if err:
                issues.append({"level": "error", "field": key, "label": label, "msg": err})
    return 200, {"issues": issues}
