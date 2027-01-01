"""Ageing, in Campaign: what the start of a night may ask, and the look taken now and then at the nights that asked it.

What a start sends (not in the form yet): age_days and/or age_free_gb, with age_codec and age_speed (as codec and codec_speed). Only
with the meteors only, and not with a codec: the events are then videos from the start. The plan holds the rule of
recording/ageing.py under "ageing", which the night runner writes in the record of each launch.

WITNESS: nothing is encoded. Every EVERY_S, when no camera records, loop() looks at the nights and keeps what would be done
(GET /api/ageing).
"""

import os
import shutil
import threading
import time

from meteorlink.recording import ageing, encode, encoder

from meteorlink.campaign import codec, disks, keepmode, nightctl

EVERY_S = 600.0
QUALITY = "h264_10_high"
_STATE = {"witness": True, "waiting": "not looked at yet"}   # what state() gives
_LOCK = threading.Lock()


def asked(p, keep=None, codec_asked=None, min_free_gb=None, fmt=None, out=None):
    """The "ageing" of the plan: (None, None) when nothing is asked, (the rule, None), (None, why not). keep: the "keep" of the
    plan; codec_asked: its "codec"; min_free_gb: the room under which the driver stops writing (None: its own); fmt: the pixel format
    of the camera, None when it is not known; out: the folder of the night."""
    given = {k: p.get(k) for k in ("age_days", "age_free_gb") if p.get(k) is not None and str(p.get(k)).strip() != ""}
    if not given:
        return None, None
    if (keep or {}).get("mode") != keepmode.METEORS:
        return None, "ageing: only for a night that keeps its meteors only"
    if codec_asked:
        return None, "ageing: the events of this night are videos already (Codec)"
    q = str(p.get("age_codec") or QUALITY).strip().lower()
    if q not in encode.QUALITIES:
        return None, "codec of the ageing: %s" % ", ".join(encode.QUALITIES)
    if encoder.first_share(q) >= 1:
        return None, "codec of the ageing: a video in %s is larger than the raw files" % encode.title(q)
    why = codec.refusal(fmt, [], False, {"quality": q})   # (no ffmpeg, a codec it has not, more bits than the camera gives)
    if why:
        return None, "ageing, " + why.split(" Choose Raw")[0].rstrip(".")
    speed = str(p.get("age_speed") or "").strip().lower() or (codec.SPEED if codec.SPEED in encode.speeds(q) else encode.speeds(q)[0])
    rule = {"quality": q, "speed": speed}
    for k, name, what, (lo, hi) in (("days", "age_days", "age (days)", ageing.DAYS), ("free_gb", "age_free_gb", "free space (GB)", ageing.FREE_GB)):
        try:
            rule[k] = float(given[name]) if name in given else None
        except (TypeError, ValueError):
            rule[k] = float("nan")
        if rule[k] is not None and not lo <= rule[k] <= hi:
            return None, "ageing, %s: %g to %g" % (what, lo, hi)
    there = out
    while there and not os.path.isdir(there) and os.path.dirname(there) != there:
        there = os.path.dirname(there)   # (the folder of the night is not made yet)
    if there and ageing.place(there) is None:
        return None, "ageing: nothing names the disk of this folder: a copy of the night could not be told from the night"
    least = codec_min_free(min_free_gb)
    least += max(1.0, 0.1 * least)   # (from where a driver that waits for room records again)
    if rule["free_gb"] is not None and rule["free_gb"] <= least:
        return None, "ageing, free space: more than %g GB (the camera stops recording under %g GB)" % (least, codec_min_free(min_free_gb))
    try:
        total = shutil.disk_usage(there).total / 1e9 if there and rule["free_gb"] is not None else None
    except OSError:
        total = None
    if total is not None and rule["free_gb"] > 0.9 * total:
        return None, "ageing, free space: %g GB is nearly all of this disk (%.0f GB)" % (rule["free_gb"], total)
    got = ageing.checked(rule)
    return (got, None) if got else (None, "ageing: speed of the codec: %s" % ", ".join(encode.speeds(q)))


def codec_min_free(v):
    """The free space the driver keeps (GB): its own default when the plan gives none."""
    try:
        return 20.0 if v is None else float(v)
    except (TypeError, ValueError):
        return 20.0


def state():
    with _LOCK:
        return dict(_STATE)


def _set(**k):
    with _LOCK:
        _STATE.clear()
        _STATE.update(k, witness=True)


def _synced():
    from meteorlink.campaign import checks
    c = checks.check_clock()
    return c["good"] if "good" in c else True if c.get("ok") else False if c.get("installed") else c.get("system_sync")


def turn(clock, synced=_synced, running=None):
    """One look, unless a camera records (the last answer then stays, with why no newer one comes)."""
    running = running or nightctl.running
    if running():
        _set(**dict(state(), waiting="a camera records"))
        return
    _set(**dict(state(), looking=time.time()))   # (a disk that does not answer: how long it has been waited for)
    why = clock.good(synced())
    s = ageing.survey(ageing.recordings(disks.night_bases()), ageing.boot_id(), clock=why, stop=running)
    if s is None:
        _set(**dict(state(), waiting="a camera records", looking=None))
    else:
        _set(**dict(ageing.summary(s), waiting=None, looking=None))


def loop(every=EVERY_S, first=60.0):
    clock = ageing.Clock()
    time.sleep(first)   # (the disks of the nights are mounted meanwhile)
    while True:
        try:
            turn(clock)
        except Exception as e:   # noqa: BLE001 (never in the way of Campaign)
            _set(waiting="it failed: %s: %s" % (type(e).__name__, e))
        time.sleep(every)
