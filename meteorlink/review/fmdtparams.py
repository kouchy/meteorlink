"""The four detection settings of FMDT that an operator may change, their bounds, and their check: one copy for
MeteorLink Campaign (presets, launch of a night, demo) and MeteorLink Catalog (requests of computation, section 14.4
of the design: numbers checked against known bounds, never free text on a command line)."""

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
