"""The four detection settings of FMDT that an operator may change, their bounds, and their check: one copy for
MeteorLink Campaign (presets, launch of a night, demo) and MeteorLink Catalog (requests of computation, section 14.4
of the design: numbers checked against known bounds, never free text on a command line). The other options a request
of the Catalog may give (FMDT_MORE, FMDT_EXTRA) are checked here too, FMDT_EXTRA against the --help of the FMDT
that will run."""

import re

FMDT_PARAMS = [  # key, run_night.sh variable, FMDT option, (min, max), integer?
    ("hyst_lo", "FMDT_HYST_LO", "--ccl-hyst-lo", (0, 255), True),
    ("hyst_hi", "FMDT_HYST_HI", "--ccl-hyst-hi", (0, 255), True),
    ("knn_d", "FMDT_KNN_D", "--knn-d", (1, 1000), False),
    ("trk_ddev", "FMDT_TRK_DDEV", "--trk-ddev", (0.1, 100), False),
]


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


# More settings of FMDT that a request of MeteorLink Catalog may give (its runner, catalog/runner.py): numbers only,
# checked against these bounds, put on the command line before the fixed options of the runner (FMDT keeps the first
# occurrence of an option: they override those). Absent: the fixed options (as during the night) hold.
FMDT_MORE = [  # key, FMDT option, (min, max), integer?, what it is
    ("trk_angle", "--trk-angle", (1, 180), False, "largest angle of a meteor's turn between frames (degrees; the night: 10)"),
    ("mrp_s_min", "--mrp-s-min", (1, 10000), True, "smallest region kept (pixels; the night: 6)"),
    ("mrp_s_max", "--mrp-s-max", (1, 1000000), True, "largest region kept (pixels)"),
    ("trk_meteor_min", "--trk-meteor-min", (2, 100), True, "frames of a track before it may be a meteor (FMDT's --trk-meteor-max is 100)"),
    ("knn_k", "--knn-k", (1, 100), True, "neighbours looked at to associate the regions of two frames"),
]


MRP_S_MAX_DEFAULT = 1000   # FMDT's own --mrp-s-max when none is given (FMDT exits when min > max)


def check_fmdt_more(d):
    """Validate the optional settings of FMDT_MORE (absent or empty: not given); returns (values as strings, error)."""
    out = {}
    d = d if isinstance(d, dict) else {}
    for k, opt, (lo, hi), integer, _ in FMDT_MORE:
        raw = d.get(k)
        if raw is None or str(raw).strip() == "":
            continue
        if isinstance(raw, bool):
            return None, "%s: not a number" % opt
        try:
            v = float(str(raw).strip())
        except ValueError:
            return None, "%s: not a number" % opt
        if v != v or not lo <= v <= hi or (integer and v != int(v)):
            return None, "%s must be %s between %g and %g" % (opt, "an integer" if integer else "a number", lo, hi)
        out[k] = "%d" % v if integer else "%g" % v
    unknown = set(d) - {k for k, *_ in FMDT_MORE}
    if unknown:
        return None, "unknown setting(s): %s" % ", ".join(sorted(str(x)[:40] for x in unknown))
    if "mrp_s_min" in out and int(out["mrp_s_min"]) > int(out.get("mrp_s_max", MRP_S_MAX_DEFAULT)):
        return None, "--mrp-s-min must be <= --mrp-s-max (%s)" % out.get("mrp_s_max", "%d by default" % MRP_S_MAX_DEFAULT)
    return out, None


def parse_fmdt_help(text):
    """{option: takes a value?} from the --help of fmdt-detect (a line "  --opt   what it does [default]": an option
    shown with a default takes a value), None when it does not look like one. Shared by MeteorLink Campaign (its
    Start form) and the runner of MeteorLink Catalog."""
    opts = {}
    for line in (text or "").splitlines():
        m = re.match(r"\s+(--[a-z0-9-]+)", line)
        if m:
            opts[m.group(1)] = line.rstrip().endswith("]")
    return opts if len(opts) > 5 else None


# FMDT_EXTRA of a request of MeteorLink Catalog: options a validator types, checked against the --help of the FMDT
# the runner will run. Refused: what the runner sets, what reads or writes files (any option with "path" in its
# name), what changes which frames FMDT reads, what would stop the live view of the run, a screen.
EXTRA_FORBIDDEN = {
    "--vid-in-path": "the runner feeds FMDT the frames of the session", "--in-video": "the runner feeds FMDT the frames of the session",
    "--vid-in-dec": "the runner feeds FMDT the frames of the session (RAW-STREAM)",
    "--vid-in-start": "the frames are those of the whole session", "--fra-start": "the frames are those of the whole session",
    "--vid-in-stop": "the frames are those of the whole session", "--fra-end": "the frames are those of the whole session",
    "--vid-in-skip": "the frames are those of the whole session", "--fra-skip": "the frames are those of the whole session",
    "--vid-in-loop": "the frames are read once", "--video-loop": "the frames are read once",
    "--vid-in-buff": "the frames come from a pipe", "--video-buff": "the frames come from a pipe",
    "--log-path": "the runner sets it (the live view of the run reads it)", "--out-stats": "the runner sets it",
    "--log-trk-end": "the live view of the run needs the tracks in every log", "--log-hexa": "the live view of the run reads the logs in decimal",
    "--vid-out-play": "there is no screen", "--help": "FMDT would print its help and detect nothing", "-h": "FMDT would print its help",
    "--version": "FMDT would print its version and detect nothing", "-v": "FMDT would print its version",
}
EXTRA_MAX = 300
EXTRA_RE = re.compile(r"[A-Za-z0-9_.:,+= -]*")


def check_fmdt_extra(text, known, taken=()):
    """FMDT_EXTRA of a request: (tokens, error). known: {option: takes a value?} of the FMDT that will run (None: not
    known, then nothing may be added); taken: the options already given by the fields of the form (aliases included)."""
    text = (text or "").strip() if isinstance(text, str) else None
    if text is None:
        return None, "FMDT_EXTRA: a text"
    if not text:
        return [], None
    if len(text) > EXTRA_MAX or not EXTRA_RE.fullmatch(text):
        return None, "FMDT_EXTRA: %d characters at most, letters, digits and - _ . : , + = only (no path, no quote)" % EXTRA_MAX
    if not known:
        return None, "FMDT_EXTRA: the options of the FMDT that will run are not known yet (the runner says them when it starts)"
    toks, out, i = text.split(), [], 0
    while i < len(toks):
        t = toks[i]
        i += 1
        if not t.startswith("-") or re.fullmatch(r"-?\d[\d.e+-]*", t):
            return None, "FMDT_EXTRA: %r is not an option (options start with --)" % t
        if t in EXTRA_FORBIDDEN:
            return None, "FMDT_EXTRA: %s cannot be given here: %s" % (t, EXTRA_FORBIDDEN[t])
        if "path" in t or t.startswith("--vid-out") or t.startswith("--vid-ext"):
            return None, "FMDT_EXTRA: %s reads or writes files: not from a request" % t
        if t in taken:
            return None, "FMDT_EXTRA: %s has its own field above" % t
        if t not in known:
            return None, "FMDT_EXTRA: %s is not an option of the FMDT that will run" % t
        out.append(t)
        if known[t]:
            if i >= len(toks) or (toks[i].startswith("-") and not re.fullmatch(r"-\d[\d.e+-]*", toks[i])):
                return None, "FMDT_EXTRA: %s needs a value" % t
            out.append(toks[i])
            i += 1
    if len(set(x for x in out if x.startswith("--"))) != sum(1 for x in out if x.startswith("--")):
        return None, "FMDT_EXTRA: an option given twice"
    return out, None


# the options the fields of a request set, with the other names FMDT knows them by (its --help: "--new, --old")
FIELD_ALIASES = {"--ccl-hyst-lo": ("--light-min",), "--ccl-hyst-hi": ("--light-max",), "--knn-d": ("--max-dist",),
                 "--trk-ddev": ("--diff-dev",), "--trk-angle": ("--angle-max",), "--mrp-s-min": ("--surface-min",),
                 "--mrp-s-max": ("--surface-max",), "--trk-meteor-min": ("--fra-meteor-min",), "--knn-k": ("-k",)}


def field_options(more=None):
    """The options the four settings and the more settings given set (with their aliases): not again in FMDT_EXTRA."""
    opts = [opt for _, _, opt, _, _ in FMDT_PARAMS] + [opt for k, opt, *_ in FMDT_MORE if more and k in more]
    return set(opts) | {a for o in opts for a in FIELD_ALIASES.get(o, ())}
