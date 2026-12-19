"""Options typed by hand in the Start form: which ones the script sets itself, typos, missing values."""

from meteorlink.core import CFG
from meteorlink.campaign.runnight import DEFAULT_FMDT_OPTS, SAFE_OPTS_RE, expand_rn, help_options, run_night_defaults

# ---- options typed by hand in the Start form: what run_night.sh already sets is refused, typos are caught ----
FMDT_PRESET_OPTS = ("--ccl-hyst-lo", "--ccl-hyst-hi", "--knn-d", "--trk-ddev")
FMDT_SCRIPT_OPTS = {  # option -> why it cannot be typed
    "--vid-in-path": "run_night.sh feeds FMDT from the camera pipe",
    "--vid-in-dec": "run_night.sh feeds FMDT from the camera pipe (RAW-STREAM)",
    "--log-path": "run_night.sh sets the folder of the per-frame logs (the dashboard reads them there)",
    "--log-trk-end": "run_night.sh already passes it",
    "--trk-roi-path": "run_night.sh sets this file (the dashboard reads it)",
    "--vid-ext-path": "run_night.sh sets the folder of the meteor clips",
    "--vid-ext-margin": "set by run_night.sh (FMDT_EXT_MARGIN, 15 frames by default)",
    "--help": "FMDT would print its help and detect nothing",
    "--version": "FMDT would print its version and detect nothing",
}
FMDT_WARN_OPTS = {
    "--vid-in-start": "frame selection is meant for a video file, not for the live camera",
    "--vid-in-stop": "FMDT would stop detecting after this frame, then be restarted in a loop",
    "--vid-in-skip": "FMDT would analyse only one frame out of several: fast meteors are lost",
    "--vid-in-loop": "meant for a video file, not for the live camera",
    "--vid-in-buff": "meant for a video file: buffering a live stream fills the memory",
    "--vid-out-path": "FMDT would also encode the whole night as a video: CPU and disk load, frames may be dropped",
    "--vid-out-play": "needs a screen: without one FMDT may stop",
    "--ccl-fra-path": "writes one debug image per frame: millions of files in a night",
}
ACQ_FORM_OPTS = {  # basler_meteor_night option -> where it is really set
    "--out-dir": "use the Output folder field",
    "--night-dir": "use the Output folder field",
    "--config": "use the Camera .pfs field",
    "--pixel-format": "use the Raw format selector",
    "--segment-s": "set by run_night.sh (SEGMENT_S, 120 s by default)",
    "--fmdt-fifo": "run_night.sh sets the camera -> FMDT pipe",
    "--fmdt-shift": "use the FMDT_SHIFT field",
    "--fmdt-black": "use the FMDT_BLACK field",
    "--duration-min": "use the Duration field",
    "--until": "use the Stop time field",
    "--configure-only": "the camera would be configured and nothing recorded",
    "--help": "the program would print its help and record nothing",
}
ACQ_WARN_OPTS = {
    "--no-raw": "the raw frames are NOT recorded: only the FMDT clips remain, nothing to replay or re-analyse",
    "--save-pfs": "writes a camera configuration file at each start",
}


def _scan_opts(text, known, add):
    """Options of one field, in order; reports unknown ones and missing / unexpected values through add(level, msg)."""
    toks, found, i = text.split(), [], 0
    while i < len(toks):
        t = toks[i]
        i += 1
        if not t.startswith("--"):
            add("error", "'%s' is not an option (options start with --)" % t)
            continue
        found.append(t)
        valued = known.get(t) if known else None
        nxt = toks[i] if i < len(toks) else None
        has_val = nxt is not None and not nxt.startswith("--")
        if known is not None and t not in known:
            add("error", "%s does not exist%s" % (t, _closest(t, known)))
            i += has_val
        elif valued is None:  # option list not available: accept "--opt value"
            i += has_val
        elif valued and not has_val:
            add("error", "%s needs a value" % t)
        elif valued:
            i += 1
        elif has_val:
            add("error", "%s takes no value: remove '%s'" % (t, nxt))
            i += 1
    return found


def _closest(opt, known):
    import difflib
    m = difflib.get_close_matches(opt, list(known), n=1, cutoff=0.7)
    return " (did you mean %s?)" % m[0] if m else ""


def check_options(p):
    """Problems in the free-text option fields of the Start form: [{level: error|warn, field, label, msg}]."""
    issues = []
    rnd = run_night_defaults()
    demo = bool(p.get("demo"))

    def field(key, label, known, forbidden, warned, what):
        text = str(p.get(key) or "").strip()

        def add(level, msg):
            issues.append({"level": level, "field": key, "label": label, "msg": msg})
        if not SAFE_OPTS_RE.match(text):
            add("error", "forbidden character (allowed: letters, digits and _ - . = : / , +)")
            return []
        found = _scan_opts(text, known, add)
        for o in dict.fromkeys(found):
            if o in forbidden:
                add("error", "%s is not allowed here: %s" % (o, forbidden[o]))
            elif o in warned:
                add("warn", "%s: %s" % (o, warned[o]))
            if found.count(o) > 1:
                add("warn", "%s is given %d times" % (o, found.count(o)))
        if known is None and text:
            add("warn", "the option names could not be checked (%s --help did not answer)" % what)
        return found

    fmdt_known = help_options(expand_rn(rnd.get("FMDT_BIN", "")) or CFG["fmdt_bin"], "fmdt")
    acq_known = help_options(expand_rn(rnd.get("ACQ_BIN", "")), "acq")
    if acq_known is not None:
        acq_known = dict(acq_known, **{"--out-dir": True, "--night-dir": True, "--config": True, "--configure-only": False, "--help": False})
    preset = {o: "set it in the FMDT settings of this page (it can then be changed during the night with Apply now)"
              for o in FMDT_PRESET_OPTS}
    fmdt_forbidden = dict(FMDT_SCRIPT_OPTS, **preset)
    unknown_fmdt = "FMDT"
    f_opts = field("fmdt_opts", "FMDT options (FMDT_OPTS)", fmdt_known, fmdt_forbidden, FMDT_WARN_OPTS, unknown_fmdt)
    f_extra = field("fmdt_extra", "FMDT_EXTRA", fmdt_known, fmdt_forbidden, FMDT_WARN_OPTS, unknown_fmdt)
    for o in sorted(set(f_opts) & set(f_extra)):
        issues.append({"level": "warn", "field": "fmdt_extra", "label": "FMDT_EXTRA",
                       "msg": "%s is already in FMDT options" % o})
    if "fmdt_opts" in p:
        why = {"--trk-all": "FMDT then reports the meteors only: no stars and no noise in Replay",
               "--mtn-no-reg": "FMDT then compensates a camera motion: wrong for a fixed camera",
               "--vid-out-id": "the clips lose the track numbers", "--vid-out-frameid": "the clips lose the frame numbers",
               "--vid-out-legend": "the clips lose their legend"}
        for o in rnd.get("FMDT_OPTS", DEFAULT_FMDT_OPTS).split():
            if o.startswith("--") and o not in f_opts:
                issues.append({"level": "warn", "field": "fmdt_opts", "label": "FMDT options (FMDT_OPTS)",
                               "msg": "%s was removed from the default options%s" % (o, ": " + why[o] if o in why else "")})
    if "fmdt_live" in p:   # Monitor: any FMDT options applied live (they override FMDT_OPTS / FMDT_EXTRA)
        field("fmdt_live", "Other FMDT options (live)", fmdt_known, fmdt_forbidden, FMDT_WARN_OPTS, unknown_fmdt)
    a_cam = [] if demo else field("cam_opts", "Camera options (CAM_OPTS)", acq_known, ACQ_FORM_OPTS, ACQ_WARN_OPTS,
                                  "basler_meteor_night")
    a_extra = field("extra_args", "Extra basler_meteor_night arguments", acq_known, ACQ_FORM_OPTS, ACQ_WARN_OPTS,
                    "basler_meteor_night")
    for o in sorted(set(a_cam) & set(a_extra)):
        issues.append({"level": "warn", "field": "extra_args", "label": "Extra basler_meteor_night arguments",
                       "msg": "%s is also in Camera options: it is given twice" % o})
    if "--serial" in a_extra and demo:
        issues.append({"level": "error", "field": "extra_args", "label": "Extra basler_meteor_night arguments",
                       "msg": "--serial is not allowed for a demo night: it plays the demo videos, not a camera"})
    return issues


def check_options_api(p):
    return 200, {"issues": check_options(p)}
