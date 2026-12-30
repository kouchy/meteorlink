"""What is left of the buffer of a night that kept the meteors only.

A night that keeps the meteors only removes the images that hold nothing to keep, a buffer late; when it reaches its
end, the last turn of its keeper removes what is left of that buffer. A night that does NOT reach its end (stopped by
hand, a driver that failed, the machine shut down) keeps its buffer: nothing is removed on a guess. This module tells
which nights are in that case, and removes what is left when someone asks for it (Monitor):

    left(out)       None, or what is left in the folder of a camera: the launch to run the keeper for, the margin, the
                    hole and the buffer its own keepers were started with, how many segments still hold images, and
                    what the last keeper asked to remove them said when it could not
    note(out)       the night runner: this night keeps the meteors only and records (kept in STATE_DIR/keep_left.json, the last
                    MAX nights: a file that never grows)
    listing(shown)  for Monitor: the nights noted and the nights shown that still have something left
    drain(p)        /api/keeper/drain: run the keeper once more on such a night, with --mode meteors --drain
    empty_for(key)  the night runner, when a camera is launched again: the same for the nights noted of that camera
                    (never more than one buffer kept for a camera)

Only a night listed can be emptied: never a path that is merely sent. The keeper itself asks the record of each launch
again, and removes nothing from a folder that is read only.
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from meteorlink.core import STATE_DIR
from meteorlink.recording import keeper, launches, layout

FILE = "keep_left.json"
MAX = 20                      # nights remembered (the oldest is forgotten: its buffer stays, the log of the night says how)
_SEEN = {}                    # out -> (what its folders looked like, left(out)): asked at each status


def _file(state_dir=None):
    return os.path.join(state_dir or STATE_DIR, FILE)


def noted(state_dir=None):
    try:
        with open(_file(state_dir), encoding="utf-8") as f:
            v = json.load(f)
        return [x for x in v if isinstance(x, str) and os.path.isabs(x)][:MAX] if isinstance(v, list) else []
    except (OSError, ValueError):
        return []


def note(out, state_dir=None, prune=True):
    """This night may end, or ended, with its buffer (the night runner notes it as soon as it records: a power cut
    writes nothing at the end). prune: a night noted before is forgotten when it is KNOWN to have nothing left (one
    whose disk is not there now stays); not for the night runner, which asks nothing of the other nights. The list
    is read and written under a lock: two runners, or a runner and Campaign, lose no night of each other. Never
    raises (a night does not wait for it)."""
    try:
        out = os.path.abspath(out)
        folder = state_dir or STATE_DIR
        gone = {x for x in noted(state_dir) if x != out and _ask(x) == (True, None)} if prune else set()   # (the disks: asked before the lock)
        with open(os.path.join(folder, FILE + ".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            v = [out] + [x for x in noted(state_dir) if x != out and x not in gone]
            fd, tmp = tempfile.mkstemp(dir=folder, prefix=FILE + ".")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(v[:MAX], f)
            os.replace(tmp, _file(state_dir))
    except Exception:   # noqa: BLE001
        pass


def _stamp(P):
    out = []
    for p in (os.path.join(P.events, keeper.JOURNAL), P.recording, P.acquisition, os.path.join(P.acquisition, launches.LOG)):
        try:
            st = os.stat(p)
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


def left(out):
    """None, or {"launch", "margin_s", "hole_s", "buffer_s", "segments", "why"}: launches of this folder kept the
    meteors only, wrote segments, were followed by a keeper of their own, and no keeper removed what was left of
    their buffer; segments of theirs still hold their images. launch: the last of them (the keeper run for it does
    the ones before too), with the margin, the hole and the buffer its own keepers were started with. why: what the
    last keeper asked to remove it said, when it could not. Never raises."""
    return _ask(out)[1]


def _ask(out):
    """(known, left(out)): known is False when it cannot be told now (a disk that is not there, a file that cannot
    be read): never kept, asked again the next time."""
    try:
        P = layout.Paths(out)
        at = _stamp(P)
        if _SEEN.get(out, (None,))[0] == at:
            return True, _SEEN[out][1]
        got = _left(P)
        if got[0]:
            if len(_SEEN) > 4 * MAX:
                _SEEN.clear()
            _SEEN[out] = (at, got[1])
        return got
    except Exception:   # noqa: BLE001
        return False, None


def _left(P):
    if not os.path.isdir(P.acquisition) or not os.path.isdir(P.recording):
        return False, None
    L = launches.Launches(P.acquisition)
    L.refresh()
    if L.problem or not L.list or any((e.get("record") or {}).get("unreadable") for e in L.list):
        return False, None   # (a folder that could not be listed, a record that cannot be read: not "nothing left")
    try:
        _done, drained, own = keeper.journal_facts(P.events)
    except FileNotFoundError:
        return True, None   # no keeper ever followed this night
    # (a launch that wrote no segment has nothing to remove: a night tried again whose driver failed at once)
    todo = [e for e in L.list if e.get("segments") and (e.get("record") or {}).get("mode") == launches.METEORS
            and e["n"] in own and not drained.get(e["n"])]
    if not todo:
        return True, None
    theirs = {launches.stem(s[0]) for e in todo for s in e["segments"]}
    segments = sum(1 for name in os.listdir(P.recording)
                   if launches.SEGMENT_NAME_RE.fullmatch(name) and launches.stem(name) in theirs)
    if not segments:
        return True, None
    n = todo[-1]["n"]
    m, h, b = own[n]
    return True, {"launch": n, "margin_s": m, "hole_s": h, "buffer_s": b, "segments": segments, "why": _tried(P.events, n)}


def _tried(ev, n):
    """None, or what the last keeper asked to remove what was left of launch n said, when it did not end well."""
    why, asked = None, False
    try:
        with open(os.path.join(ev, keeper.JOURNAL), "rb") as f:
            for line in f:
                try:
                    x = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(x, dict) or x.get("launch") != n:
                    continue
                if x.get("keeper") == "started":
                    asked, why = x.get("mode") == launches.METEORS and x.get("drain") is True, None
                elif x.get("keeper") == "ended" and asked:
                    ok = x.get("ok") and x.get("over") and not x.get("why") and not x.get("missing") and not x.get("unread")
                    why = None if ok else str(x.get("why") or ("the launch is not over" if not x.get("over") else "see the journal of the keeper"))[:200]
                    if ok and x.get("refused"):   # (the labels changed during its turn, most of the time: the next try settles it)
                        why = ("%d segment(s) still hold their images: %s" % (x["refused"], x.get("refused_why") or "see the journal of the keeper"))[:200]
                    elif ok and x.get("would_remove"):
                        why = "it was stopped before it removed everything"
    except OSError:
        return None
    return why


def busy(out):
    """A keeper works in this night now (it holds its lock)."""
    try:
        with open(os.path.join(layout.Paths(out).events, keeper.LOCK), "rb") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(f, fcntl.LOCK_UN)
    except OSError:
        pass
    return False


def listing(shown=(), recording=(), state_dir=None):
    """For Monitor: [{"out", "segments", "launch", "why", "busy", "read_only"}] of the nights noted and of the nights
    shown (`shown`: their folders) that still have something left, the nights that record now (`recording`) left out.
    A night shown that has something left is noted (after a power cut the night runner noted nothing)."""
    from meteorlink.campaign import disks
    was = noted(state_dir)
    out, seen, rec = [], set(), {os.path.realpath(x) for x in recording if x}
    for o in [os.path.abspath(x) for x in shown if x] + was:
        if o in seen or os.path.realpath(o) in rec:
            continue
        seen.add(o)
        got = left(o)
        if got:
            if o not in was:
                note(o, state_dir)
            out.append({"out": o, "segments": got["segments"], "launch": got["launch"], "why": got["why"], "busy": busy(o),
                        "read_only": disks.read_only(o)})
    return out[:MAX]


def camera_of(out):
    """The key of the camera that recorded the night in this folder (its config/camera.json), None when it does not
    say it."""
    try:
        with open(os.path.join(layout.Paths(out).config, "camera.json"), encoding="utf-8") as f:
            key = json.load(f).get("camera_key")
        return key if isinstance(key, str) and key else None
    except (OSError, ValueError, AttributeError):
        return None


def empty_for(camera_key, but=None, state_dir=None, say=None, last=True, skip=()):
    """A camera is launched again: what the nights noted of THAT camera left of their buffer is removed, as the button of
    Monitor does (drain: the same refusals; the keeper asks each record and each folder again). `but`: the folder
    of the night that starts (its own buffer is its own business: its keeper sees to the launches before it when
    the night reaches its end). A night whose camera cannot be told is left.
    Returns (the folders a keeper was started for, whether one was refused and may be asked again later); a refusal
    is said only when `last` (the caller does not ask again). `skip`: the folders a keeper was started for at an
    earlier try. A night whose disk is not there, or cannot tell now, may be asked again too. Never raises. It asks the disks of those nights: not
    for a loop that must not wait (the night runner calls it from a thread of its own)."""
    done, again = [], False
    try:
        if not isinstance(camera_key, str) or not camera_key:
            return done, False
        mine = os.path.realpath(but) if but else None
        for o in noted(state_dir):
            if os.path.realpath(o) == mine or o in skip:
                continue
            if not os.path.isdir(o):   # (its disk is not there now)
                again = True
                continue
            if camera_of(o) != camera_key:
                continue
            known, got = _ask(o)
            if not known:
                again = True
            if not got:
                continue
            code, r = drain({"out": o}, state_dir, "asked by a later launch of the same camera")
            if code == 200:
                done.append(o)
            else:
                again = True
            if say and (code == 200 or last):
                say("(II) keeper: this camera is launched again: a keeper removes what was left of the buffer of %s" % o if code == 200
                    else "(WW) keeper: what is left of the buffer of %s stays (%s)" % (o, r.get("error")))
    except Exception as e:   # noqa: BLE001
        again = True
        if say and last:
            say("(WW) keeper: the buffers left by earlier nights were not looked at (%s: %s)" % (type(e).__name__, str(e)[:200]))
    return done, again


N = [0]   # (the units started by this program: a number each)


def drain(p, state_dir=None, who="asked from Monitor"):
    """/api/keeper/drain {"out": the folder of a camera}: remove what is left of the buffer of a night that kept the
    meteors only and did not reach its end. The keeper is run once more for its last launch, with the margin, the hole
    and the buffer its own keepers were started with: it writes the events the end settled, then removes the images
    of the segments that hold nothing to keep, of that launch and of the ones before. It works by itself, in a process
    of its own; Monitor shows when it is done. The keeper asks again, for each launch, that its record says "meteors"
    and that its folder is not read only."""
    from meteorlink.campaign import disks, nightrun
    from meteorlink.campaign.night import current_nights, recording_outs
    from meteorlink.core import CFG
    from meteorlink.machine import cores
    want = os.path.abspath(str(p.get("out") or ""))
    recording = recording_outs()
    known = [x["out"] for x in listing([n.get("out") for n, _procs, _state in current_nights()], recording, state_dir)]
    if os.path.realpath(want) in [os.path.realpath(x) for x in recording if x]:
        return 409, {"error": "this night records now: its keeper removes by itself"}
    got = left(want)
    if want not in known or not got:
        return 409, {"error": "nothing is left to remove in this night"}
    why = disks.read_only(want)
    if why:
        return 409, {"error": "nothing is removed there: " + why}
    recs, boot = launches.read(layout.Paths(want).acquisition), nightrun.boot_id()
    rec = next((r for r in recs if r["n"] == got["launch"]), {"unreadable": "gone"})
    # (a runner that crashed: its driver may still record, of this launch or of a later one)
    if launches.driver_over(rec, boot) is not True or any(launches.driver_over(r, boot) is False for r in recs):
        return 409, {"error": "the camera driver of this night may still run: stop it first"}
    if busy(want):
        return 409, {"error": "a keeper works in this night now: wait for it to end"}
    cmd = [sys.executable, "-B", nightrun.KEEPER, want, "--launch", str(got["launch"]), "--boot", str(boot or ""), "--margin", "%g" % got["margin_s"],
           "--hole", "%g" % got["hole_s"], "--buffer", "%g" % got["buffer_s"], "--mode", launches.METEORS, "--drain", "--catchup",
           "--give-up", str(nightrun.KEEPER_LAST_S)]
    env = {"METEORLINK_CAMPAIGN_CONFIG": os.path.abspath(disks.config_path())}
    if CFG.get("base"):
        env["METEORLINK_CAMPAIGN_BASE"] = str(CFG["base"])
    log = os.path.join(layout.Paths(want).acquisition, "night_runner.log")
    try:
        with open(log, "ab") as lf:
            lf.write(("[%s] (II) keeper: %s to remove what is left of the buffer (launch %d, margin %g s)\n"
                      % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), who, got["launch"], got["margin_s"])).encode())
            lf.flush()
            if os.environ.get("INVOCATION_ID") and shutil.which("systemd-run"):   # Campaign is a systemd unit
                N[0] += 1
                unit = "meteorlink-keepleft-%s-%d-%d" % (time.strftime("%Y%m%d_%H%M%S", time.gmtime()), os.getpid(), N[0])
                e = dict(env, XDG_CONFIG_HOME=os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"))
                if os.environ.get("HOME"):
                    e["HOME"] = os.environ["HOME"]
                stay = (["-p", "CPUAffinity=" + " ".join(map(str, sorted(cores.others(STATE_DIR))))]
                        if cores.claims(STATE_DIR) else [])   # a camera records on a core of its own
                r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--unit", unit, *stay, "-p", "Nice=15",
                                    "-p", "IOSchedulingClass=idle", "-E", "MLKEEP_LOG=" + log,
                                    *[x for k, v in e.items() for x in ("-E", "%s=%s" % (k, v))], "--",
                                    "/bin/sh", "-c", 'exec "$@" >> "$MLKEEP_LOG" 2>&1', "sh"] + cmd,
                                   capture_output=True, text=True, timeout=10)
                if r.returncode != 0:
                    return 500, {"error": "the keeper could not be started (systemd-run: %s)" % (r.stderr.strip()[-200:] or r.returncode)}
                return 200, {"ok": True, "unit": unit}
            subprocess.Popen((["nice", "-n", "15"] if shutil.which("nice") else []) + cmd, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=lf, cwd=nightrun.ROOT, start_new_session=True,
                             env=dict(os.environ, **env))
    except (OSError, subprocess.SubprocessError) as e:
        return 500, {"error": "the keeper could not be started (%s)" % e}
    return 200, {"ok": True, "unit": None}
