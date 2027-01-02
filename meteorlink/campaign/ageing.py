"""Ageing, in Campaign: what the start of a night may ask, and the turn taken now and then at the nights that asked it.

What a start sends (Start, 3 Keep): age_days and/or age_free_gb, with age_codec and age_speed (as codec and codec_speed). Only
with the meteors only, and not with a codec: the events are then videos from the start. The plan holds the rule of
recording/ageing.py under "ageing", which the night runner writes in the record of each launch.

Every EVERY_S, when no camera records, turn() looks at the nights (recording/ageing.survey) and, when something is to be done, starts a
program of its own for it, tools/ageing.py --do, at the lowest priority. It is stopped as soon as a camera records, or when the ageing
is paused (change(), kept in STATE_DIR/ageing.json), and ends with Campaign: what it was at is left as it was, and the next turn goes
on. state() says it all (GET /api/ageing).
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time

from meteorlink.core import STATE_DIR, read_json, write_json
from meteorlink.recording import ageing, encode, encoder

from meteorlink.campaign import codec, disks, keepmode, nightctl

EVERY_S = 600.0
NEXT = 10                     # events named to Monitor: the next ones
QUALITY = "h264_10_high"
STOP_S = 10.0          # the program is asked to stop, then killed (what it was at is left whole either way)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROGRAM = os.path.join(ROOT, "tools", "ageing.py")
THREADS = max(1, (os.cpu_count() or 2) // 2)   # (the other half stays cool, and free for the page)
MAKING = "a file is being made for a download, or waits for it"
_STATE = {"waiting": "not looked at yet"}   # what state() gives, with the file
_LOCK, _FILE = threading.Lock(), threading.Lock()
_WAKE = threading.Event()   # something was asked: the next look does not wait for its time
_HOLD, _LAST = threading.Event(), {}   # paused from the page since Campaign started; the totals last read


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


def offers():
    """What the form offers: the codec when none is chosen, those that make a file smaller, the least and the most of each number."""
    return {"quality": QUALITY, "qualities": [q for q in encode.QUALITIES if encoder.first_share(q) < 1], "days": list(ageing.DAYS), "free_gb": list(ageing.FREE_GB)}


def codec_min_free(v):
    """The free space the driver keeps (GB): its own default when the plan gives none."""
    try:
        return 20.0 if v is None else float(v)
    except (TypeError, ValueError):
        return 20.0


def _file():
    return os.path.join(STATE_DIR, "ageing.json")


def _kept():
    """{"paused", "done", "raw_bytes", "bytes"}: the choice made, and what was done since ever on this machine. A file that is there and
    cannot be read: paused (nobody knows what was chosen)."""
    j = read_json(_file())
    if not isinstance(j, dict):
        there = os.path.lexists(_file())
        return dict(_LAST if there and _LAST else {"done": 0, "raw_bytes": 0, "bytes": 0}, paused=there or _HOLD.is_set())
    n = lambda k: j[k] if isinstance(j.get(k), int) and not isinstance(j.get(k), bool) else 0
    _LAST.update(done=n("done"), raw_bytes=n("raw_bytes"), bytes=n("bytes"))
    return {"paused": j.get("paused") is not False or _HOLD.is_set(), "done": n("done"), "raw_bytes": n("raw_bytes"), "bytes": n("bytes")}


def state():
    k = _kept()
    with _LOCK:
        # (trial_day_s: a trial shortened the days of the rules, recording/ageing.trial_day; Monitor says so)
        return dict(_STATE, paused=k.pop("paused"), total=k, **({"trial_day_s": ageing.DAY} if ageing.DAY != 86400.0 else {}))


def change(p):
    """POST /api/ageing {"paused": true or false}: nothing is encoded while it is paused, and what is going on stops."""
    if not isinstance(p.get("paused"), bool):
        return 400, {"error": "paused: true or false"}
    _HOLD.set() if p["paused"] else _HOLD.clear()   # (at once, and even when the file cannot be written)
    with _FILE:
        try:
            write_json(_file(), dict(_kept(), paused=p["paused"]))
        except OSError as e:
            return 500, {"error": ("paused now, but this cannot be kept for the next start of Campaign: %s" if p["paused"] else "still paused: this cannot be written: %s") % e}
    _WAKE.set()
    return 200, state()


def shown():
    """What Monitor shows, None when no night asked for it, nothing was ever done, nothing is paused and no trial shortens the days."""
    s = state()
    w = s.get("work") or {}
    if not (s.get("trial_day_s") or s.get("folders") or s.get("ruled") or s.get("left_count") or s["total"]["done"] or s["paused"] or w.get("failed") or w.get("kept")):
        return None
    return dict(s, first=(s.get("first") or [])[:NEXT], left=(s.get("left") or [])[:5])


def _count(x):
    with _FILE:
        k, j = _kept(), read_json(_file())
        if not isinstance(j, dict) and os.path.lexists(_file()):
            return   # (a file that cannot be read is left as it is)
        # (the choice that is written is the one of the file, or the pause that could not be: never "go on" when it is not known)
        paused = _HOLD.is_set() or (isinstance(j, dict) and j.get("paused") is not False)
        write_json(_file(), dict(k, paused=paused, done=k["done"] + 1, raw_bytes=k["raw_bytes"] + x["raw_bytes"], bytes=k["bytes"] + x["bytes"]))


def _set(**k):
    with _LOCK:
        _STATE.clear()
        _STATE.update(k)


def _put(**k):
    with _LOCK:
        _STATE.update(k)


def _synced():
    from meteorlink.campaign import checks
    c = checks.check_clock()
    return c["good"] if "good" in c else True if c.get("ok") else False if c.get("installed") else c.get("system_sync")


def command(clock_good):
    low = (["nice", "-n", "19"] if shutil.which("nice") else []) + (["ionice", "-c", "3"] if shutil.which("ionice") else [])
    return low + [sys.executable, "-B", PROGRAM, "--do", "--json", "--threads", str(THREADS), "--with-parent", str(os.getpid())] + (["--clock-good"] if clock_good else [])


def work(cmd, held):
    """Runs the program until it ends, or until held() says why it must not go on. Its lines go to state(), under "work"."""
    env = dict(os.environ, METEORLINK_CAMPAIGN_CONFIG=os.path.abspath(disks.config_path()))
    if disks.CFG.get("base"):
        env["METEORLINK_CAMPAIGN_BASE"] = disks.CFG["base"]
    w = {"since": time.time(), "busy": None, "folder": None, "done": 0, "failed": 0, "kept": 0, "raw_bytes": 0, "bytes": 0, "last_failure": None, "ended": None}
    _put(work=dict(w))
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=ROOT, env=env)
    except OSError as e:
        w.update(until=time.time(), ended="its program could not be started: %s" % e)
        return _put(work=dict(w))
    said = []

    def lines():
        for line in p.stdout:
            try:
                x = json.loads(line)
                if "busy" in x:
                    w.update(busy=x["busy"], folder=x["folder"])
                elif "done" in x:
                    w.update(busy=None, folder=None, done=w["done"] + 1, raw_bytes=w["raw_bytes"] + x["raw_bytes"], bytes=w["bytes"] + x["bytes"])
                    _count(x)
                elif "kept" in x:   # (its video makes no room)
                    w.update(busy=None, folder=None, kept=w["kept"] + 1)
                elif "failed" in x:
                    w.update(busy=None, folder=None, failed=w["failed"] + 1, last_failure={"event": x["failed"], "folder": x["folder"], "why": x["why"]})
                elif "ended" in x:
                    w.update(ended=x["ended"])
            except (ValueError, KeyError, TypeError, OSError):
                continue
            _put(work=dict(w))

    def errors():
        for line in p.stderr:
            said.append(line.decode("utf-8", "replace").strip()[:300])
            del said[:-5]
    T = [threading.Thread(target=f, daemon=True) for f in (lines, errors)]
    why, asked_at = None, None
    try:
        for t in T:
            t.start()
        while p.poll() is None:
            if why is None:
                why = held()
                if why:
                    p.terminate()
                    asked_at = time.monotonic()
            elif time.monotonic() - asked_at > STOP_S:
                p.kill()
            try:
                p.wait(1.0)
            except subprocess.TimeoutExpired:
                pass
    finally:
        if p.poll() is None:   # (never left alone, whatever went wrong here)
            p.kill()
            p.wait()
    for t in T:
        t.join(5)
    if why or (p.returncode not in (0, 1) and not w["ended"]):
        w["ended"] = why or "the program ended with %d: %s" % (p.returncode, said[-1] if said else "")
    w.update(busy=None, folder=None, until=time.time())
    _put(work=dict(w))


def records():
    """Whether a camera records: a night runner goes on, or a driver does without its runner."""
    return nightctl.running() or bool(disks.running_outs())


def turn(clock, synced=_synced, running=None, cmd=command):
    """One look and what it asks for, unless a camera records (the last answer then stays, with why no newer one comes)."""
    running = running or records
    if running():
        return _put(waiting="a camera records", looking=None)
    if disks.MAKING:   # (its room comes back soon: no event is encoded for want of it)
        return _put(waiting=MAKING, looking=None)
    _put(looking=time.time())   # (a disk that does not answer: how long it has been waited for)
    why = clock.good(synced())
    look = lambda: ageing.survey(ageing.recordings(disks.night_bases()), ageing.boot_id(), clock=why, stop=running)
    s = look()
    if s is None:
        return _put(waiting="a camera records", looking=None)
    _set(**dict(ageing.summary(s), waiting=None, looking=None, work=state().get("work")))
    held = lambda: "a camera records" if running() else "paused" if _kept()["paused"] else MAKING if disks.MAKING else None
    if s["todo"] and not held():
        work(cmd(why is None and clock.good(synced()) is None), held)   # (asked again: the look may have been long)
        _put(looking=time.time())
        s = look()   # (what is left to do, for who reads it: nothing more is begun in this turn)
        _put(**(dict(ageing.summary(s), looking=None) if s is not None else {"waiting": "a camera records", "looking": None}))


def loop(every=EVERY_S, first=60.0):
    clock = ageing.Clock()
    time.sleep(first)   # (the disks of the nights are mounted meanwhile)
    while True:
        try:
            turn(clock)
        except Exception as e:   # noqa: BLE001 (never in the way of Campaign)
            _put(waiting="it failed: %s: %s" % (type(e).__name__, e), looking=None)
        _WAKE.wait(every)
        _WAKE.clear()
