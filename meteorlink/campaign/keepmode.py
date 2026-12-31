"""Keep: what a night keeps of what it records, as the Start form asks it.

    full       "Full recording": every raw segment stays (the default; nothing here is used)
    meteors    "Meteors only": while the night records, a keeper (recording/keeper.py) writes the meteors as events,
               with a margin around each, and REMOVES the images of the raw segments that left the buffer and hold
               nothing more to keep. The .csv of every segment stays.

What Start sends with the rest of its form: keep ("full" or "meteors"), keep_margin_s (seconds kept before and after
a meteor) and keep_buffer_min (minutes of raw frames kept before anything may go). The plan of the night then holds

    "keep": {"mode": "meteors", "margin_s", "hole_s", "buffer_s", "by": "start"}

and the night runner starts the keeper that removes from it (the record of each launch says "meteors" too, and the
keeper asks both). The conditions of the mode are checked here for Start, again by the night runner when it starts
the keeper, and run by run by the keeper itself. A night that is not asked by hand (a scheduled evening) is never
refused for them: it is recorded in full, and says why.
"""

import os

from meteorlink.recording import fmdtlog, launches, layout, vidseg

FULL, METEORS = launches.FULL, launches.METEORS
BY = "start"
FEATURES = ("fmdt_run", "segment_lines")   # what the driver must say it does (drivers/common/mldriver.py)
MARGIN_S = (2.0, 0.0, 60.0)        # default, least, most
BUFFER_MIN = (60.0, 5.0, 1440.0)
HOLE_S = 30.0                      # a hole FMDT did not look at is kept as it is up to that long
SEGMENT_S = 120                    # the length of a segment given to the driver when Start gives none
SEGMENT_MOST_S = 300               # an event waits for its last segment to be closed
SEGMENTS_LEAST = 3                 # the buffer holds that many segments at least


def asked(p):
    """What the form asks: (None, None) for a full recording, (the "keep" of the plan, None) for the meteors only,
    (None, why not) when it cannot be read."""
    mode = str(p.get("keep") or FULL).strip().lower()
    if mode == FULL:
        return None, None
    if mode != METEORS:
        return None, 'keep: "%s" or "%s"' % (FULL, METEORS)
    vals = []
    for key, what, (default, lo, hi) in (("keep_margin_s", "margin around a meteor (s)", MARGIN_S),
                                         ("keep_buffer_min", "buffer (min)", BUFFER_MIN)):
        v = p.get(key)
        if v is None or str(v).strip() == "":
            vals.append(default)
            continue
        try:
            x = float(v)
            if x != x or not lo <= x <= hi:
                raise ValueError
        except (TypeError, ValueError):
            return None, "Meteors only, %s: %g to %g" % (what, lo, hi)
        vals.append(x)
    return {"mode": METEORS, "margin_s": vals[0], "hole_s": HOLE_S, "buffer_s": vals[1] * 60.0, "by": BY}, None


def by_start(plan):
    """The "keep" of a plan when Start asked for the meteors only, else None."""
    keep = plan.get("keep")
    return keep if isinstance(keep, dict) and keep.get("mode") == METEORS and keep.get("by") == BY else None


def refusal(keep, fmdt, features, segment_s):
    """Why a night cannot keep only its meteors, None when it can. keep: as asked() gives it; fmdt: the "fmdt" of the
    plan; features: what the driver said it does; segment_s: the length of its segments. Asks no disk anything."""
    try:
        if not (fmdt or {}).get("enabled"):
            return "Meteors only needs the detection: without FMDT nothing says which images hold a meteor"
        opts = str(((fmdt or {}).get("preset") or {}).get("options") or "").split()
        if not any(o in fmdtlog.FLAGS["trk_all"] for o in opts):
            return ("Meteors only needs an FMDT preset with the option --trk-all (Other FMDT options): without it FMDT "
                    "does not say what became of each track")
        lack = [f for f in FEATURES if f not in (features or [])]
        if lack:
            return "Meteors only: the driver of this camera does not say it does %s" % ", ".join(lack)
        seg, buf = float(segment_s or SEGMENT_S), float(keep["buffer_s"])
        if seg > SEGMENT_MOST_S:
            return "Meteors only: a segment of %d s at most (it is %g s)" % (SEGMENT_MOST_S, seg)
        if buf < BUFFER_MIN[1] * 60 or buf < SEGMENTS_LEAST * seg:
            return ("Meteors only: a buffer of %g min at least, and of %d segments (the buffer is %g min, a segment %g s)"
                    % (BUFFER_MIN[1], SEGMENTS_LEAST, buf / 60.0, seg))
        if not 0 <= float(keep["margin_s"]) <= MARGIN_S[2] or not 0 <= float(keep["hole_s"]) < 1e6:
            return "Meteors only: a margin of 0 to %g s" % MARGIN_S[2]
    except (KeyError, TypeError, ValueError) as e:
        return "Meteors only: its settings cannot be read (%s)" % e
    return None


def of_plan(plan):
    """refusal() for a plan whose "keep" was asked by Start."""
    return refusal(plan.get("keep") or {}, plan.get("fmdt"), (plan.get("driver") or {}).get("features"), plan.get("segment_s"))


def mixed(out, mode):
    """Why the folder of a camera cannot take a launch of this mode: it holds a recording of the other one. None
    when it can. A folder keeps one mode: what tells its segments apart would have to be read launch by launch."""
    paths = layout.Paths(out)
    try:
        recs = launches.read(paths.acquisition)
    except Exception as e:   # noqa: BLE001
        return "the launches of %s cannot be read (%s)" % (out, e)
    modes = {r.get("mode") if not r.get("unreadable") else None for r in recs}
    if mode == METEORS:
        if modes - {METEORS} or (not recs and os.path.isdir(paths.recording) and vidseg.list_segments(paths.recording)):
            return ("%s already holds a full recording: a folder keeps one mode. For a night that keeps only its "
                    "meteors, choose another night or a custom output folder" % out)
    elif METEORS in modes:
        return ("%s already holds a recording that keeps only its meteors: a folder keeps one mode. For a full "
                "recording, choose another night or a custom output folder" % out)
    return None
