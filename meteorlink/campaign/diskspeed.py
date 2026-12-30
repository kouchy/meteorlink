"""How fast the disks of the nights read and write (Monitor, Disk free): measured once when a disk is mounted, and
again when an operator asks (Machine > Disks and folders).

One file of SIZE bytes is written from its start to its end in a folder of the nights of the disk, synced as it
goes, read again from its start to its end, and removed: the way a night writes its segments and the Viewer reads
them. The read is timed only where the system can first forget the file (Linux), else no read speed is given: read
from memory it would say nothing of the disk. Each of the two stops after MAX_S: a slow disk is measured on what
it did in that time.

A night comes first. Nothing is measured while a camera records (a disk mounted meanwhile is measured once nothing
records), and a measure stops at once, with nothing kept, when a night starts. Nothing is written in a folder that
is read only: the file goes in a folder of the nights open for writing, and a disk that has none is not measured
(the internal disk, without such a folder, is measured in the folder of the files of the dashboard). While a folder
is measured it cannot be marked read only nor removed from the list, and its disk cannot be unmounted
(disks.MEASURED). Nothing is written either on a disk found not properly unmounted (disks.UNCLEAN), nor before
that is known: writing on damaged tables can lose files.

The file is named .meteorlink-speed-<pid>.tmp. One that an earlier run left (the program killed) is removed by the
next measure in the same folder.

What was measured is kept per disk in STATE_DIR/disk_speed.json, the last KEPT disks only.
"""

import os
import re
import sys
import threading
import time

from meteorlink.campaign import disks
from meteorlink.core import STATE_DIR, iso, read_json, write_json
from meteorlink.recording import host

SIZE = 256 * 2 ** 20      # bytes written, then read
CHUNK = 4 * 2 ** 20
SYNC = 32 * 2 ** 20       # synced this often: the time of the writing is the time of the disk, and it can be stopped
MAX_S = 10.0              # the writing stops there, and so does the reading: what was done is what is measured
ROOM = 2 * SIZE           # free bytes asked before anything is written
KEPT = 32
PERIOD_S = 10             # how often the disks are looked at, for one that was just mounted
ASK_S = 0.25              # whether a night records is asked this often while a file is measured (it reads files)
NAME_RE = re.compile(r"\.meteorlink-speed-\d+\.tmp$")
STORE = os.path.join(STATE_DIR, "disk_speed.json")
_LOCK = threading.Lock()
# the disks seen mounted at the last look, those to measure, those said to wait for a check
_WATCH = {"seen": None, "pending": set(), "said": set()}


class Stopped(ValueError):
    """A night started: the measure ended, its file is removed, nothing is kept."""


class Unclean(ValueError):
    """The disk was found not properly unmounted: not written until it is checked, or writing is allowed."""


class NotYet(ValueError):
    """Whether the disk was properly unmounted is not known yet (the kernel log is being read): asked again."""


def _unsure(t):
    """Raises when the external disk of this target must not be written: found not properly unmounted (ValueError),
    or not looked at yet (NotYet). An operator who allows writing on it (Machine) takes it out of disks.UNCLEAN."""
    if t["internal"]:
        return
    ext = disks.external_disks(fresh=True)   # (not what was seen up to 2 s ago: a disk mounted since)
    if disks.lsblk_failed() and sys.platform.startswith("linux"):
        raise NotYet("the external disks cannot be listed now: try again in a moment")
    at = os.path.realpath(t["mount"])
    d = next((d for d in ext if d["mount"] and (d["uuid"] == t.get("uuid") or os.path.realpath(d["mount"]) == at)), None)
    if not d:
        if t.get("uuid"):   # a folder of an external disk the list does not show mounted: not known
            raise NotYet("this disk is not listed as mounted yet: try again in a moment")
        return   # (not an external disk of this machine: a second internal disk, a share)
    if d["uuid"] in disks.UNCLEAN:
        raise Unclean("this disk was not properly unmounted: nothing is written on it until it is checked (Machine > Disks and folders)")
    if d["fs"] in disks.NO_JOURNAL and d["uuid"] not in disks.LOOKED:
        raise NotYet("whether this disk was properly unmounted is not known yet: try again in a moment")


def _mounted(i):
    """Whether the disk kept under this id (disks.disk_id) is still mounted."""
    if i == "internal":
        return True
    if any(d["uuid"] == i and d["mount"] for d in disks.external_disks()):
        return True
    return os.path.isabs(i) and os.path.ismount(i)


def targets():
    """[{id, mount, name, internal, folder}]: one per disk Disk free shows with numbers, and the folder the file is
    written in: its first folder of the nights that can be written (the default one first). The internal disk comes
    last, with the folder of the files of the dashboard, when no folder of the nights is on it."""
    out, seen = [], set()
    for f in sorted(disks.folders(count=False), key=lambda f: not f["default"]):
        if not f["write"] or f["state"] != "ok":
            continue
        mount = disks.disk_of(f["path"]) or disks.fs_root(f["path"])
        if mount in seen:
            continue
        seen.add(mount)
        inner = disks.on_internal(f["path"])
        out.append({"id": disks.disk_id(mount, inner), "mount": mount, "internal": inner, "uuid": "" if inner else f.get("disk") or "",
                    "name": "Internal" if inner else f["label"] or os.path.basename(mount.rstrip("/")) or mount, "folder": f["path"]})
    if not any(t["internal"] for t in out):
        out.append({"id": "internal", "mount": disks.fs_root(STATE_DIR), "internal": True, "name": "Internal", "folder": STATE_DIR})
    return out


def known():
    """{id of a disk: {write_mbs, read_mbs (None: not measured), bytes, when}} as measured last."""
    got = read_json(STORE, {})
    return {k: v for k, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}


def _keep(i, res):
    got = known()
    got[i] = res
    last = sorted(got, key=lambda k: str(got[k].get("when") or ""))[-KEPT:]
    write_json(STORE, {k: got[k] for k in last})


def _forget(f):
    """True when what is read of this file afterwards comes from the disk (Linux)."""
    if not hasattr(os, "posix_fadvise"):
        return False
    try:
        os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    except OSError:
        return False
    return True


def measure_folder(folder, stop=None):
    """Writes, reads again and removes one file in `folder`. stop(): true when it must end now (Stopped is raised).
    Returns {write_mbs, read_mbs, bytes}; OSError or ValueError (with what to tell) when it cannot be done. The
    file is removed in every case. The folder must not be read only: asked by the caller."""
    def go_on():
        if stop and stop():
            raise Stopped("a night started: not measured")
    for name in os.listdir(folder):   # what a run that was killed left: ours by its name
        if NAME_RE.fullmatch(name):
            os.remove(os.path.join(folder, name))
    st = os.statvfs(folder)
    if st.f_bavail * st.f_frsize < SIZE + ROOM:
        raise ValueError("less than %d MB free: not measured" % ((SIZE + ROOM) // 2 ** 20))
    path = os.path.join(folder, ".meteorlink-speed-%d.tmp" % os.getpid())
    block = os.urandom(CHUNK)   # (nothing a disk or a file system could compress)
    try:
        n, synced, t0 = 0, 0, time.monotonic()
        with open(path, "xb", buffering=0) as f:
            while n < SIZE and (not n or time.monotonic() - t0 < MAX_S):
                go_on()
                n += f.write(block[:SIZE - n])
                if n - synced >= SYNC:
                    os.fsync(f.fileno())
                    synced = n
            os.fsync(f.fileno())
        t_write = time.monotonic() - t0
        read = None
        with open(path, "rb", buffering=0) as f:
            if _forget(f):
                got, t0 = 0, time.monotonic()
                while not got or time.monotonic() - t0 < MAX_S:
                    go_on()
                    b = f.read(CHUNK)
                    if not b:
                        if got != n:
                            raise ValueError("%d bytes read back of %d written" % (got, n))
                        break
                    got += len(b)
                read = got / max(time.monotonic() - t0, 1e-6) / 1e6
    finally:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
    return {"write_mbs": round(n / max(t_write, 1e-6) / 1e6, 1), "read_mbs": None if read is None else round(read, 1), "bytes": n}


def _measure(t, recording):
    """One disk (an entry of targets()): measured and kept. Returns what was measured; OSError, ValueError."""
    if recording():
        raise Stopped("a night is recording: not measured")
    if t["folder"] == STATE_DIR:
        os.makedirs(STATE_DIR, exist_ok=True)
    last = {"t": 0.0}

    def stop():   # (asked for every block of the file: answered from the files of the runners, a few times a second)
        if time.monotonic() - last["t"] >= ASK_S:
            last["t"] = time.monotonic()
            return bool(recording())
        return False
    # The lock of the marks is held for the question only, never for the measure (it is the one of every label
    # saved and of every change of the folders): the folder is noted as measured under it, and who marks a folder
    # read only looks at that note under the same lock (disks._written_now).
    with host.writing(t["folder"]):
        # the folders may have changed since the list was made (one disk takes up to 20 s): a folder taken out of the
        # list, a disk unmounted whose mount point is now a plain folder of the internal disk
        _unsure(t)
        if not any(x["id"] == t["id"] and x["folder"] == t["folder"] for x in targets()):
            raise NotYet("the folders of the nights changed: try again in a moment")
        why = disks.refusal(t["folder"])
        if why:
            raise ValueError(why)
        disks.MEASURED.append(t["folder"])
    try:
        res = dict(measure_folder(t["folder"], stop), when=iso(time.time()))
    finally:
        disks.MEASURED.remove(t["folder"])
    _keep(t["id"], res)
    return res


def measure(p, recording=None):
    """POST /api/disks/speed {mount: one disk, default every disk}: measures and keeps. recording(): the folders of
    the nights that record now (default: disks.running_outs). Returns (200, {disks: [{mount, name, speed |
    error}]}), or why nothing was measured."""
    recording = recording or disks.running_outs
    want = p.get("mount")
    if want is not None and not isinstance(want, str):
        return 400, {"error": "mount: a text is expected"}
    if recording():
        return 409, {"error": "a night is recording: the disks are measured when nothing records"}
    if not _LOCK.acquire(blocking=False):
        return 409, {"error": "the disks are being measured already"}
    try:
        todo = [t for t in targets() if want is None or t["mount"] == want]
        if not todo:
            return 404, {"error": "no disk to measure%s" % (" at %s" % want if want else "")}
        out = []
        for t in todo:
            line = {"mount": t["mount"], "name": t["name"]}
            try:
                line["speed"] = _measure(t, recording)
                _WATCH["pending"].discard(t["id"])   # (mounted a moment ago: not measured a second time by the watch)
            except (OSError, ValueError) as e:
                line["error"] = str(e)
            out.append(line)
        return 200, {"disks": out}
    finally:
        _LOCK.release()


def watch_once(recording=None, say=print):
    """One look at the disks: a disk that was not there at the look before was just mounted, and is measured. At
    the first look (Campaign starts) only the disks never measured are. Nothing while a night records: the disk
    waits, and is measured at the first look when nothing records. Returns the ids measured.
    A disk is forgotten only once it is no longer mounted: a folder that cannot be written for a moment, a list of
    the folders that changes, do not make it a new disk. A look that cannot tell (lsblk failed, the configuration
    cannot be read) concludes nothing."""
    recording = recording or disks.running_outs
    todo = targets()
    if disks.load()[1] or (disks.lsblk_failed() and sys.platform.startswith("linux")):
        return []
    ids = {t["id"] for t in todo}
    if _WATCH["seen"] is None:
        have = known()
        _WATCH["pending"] |= {i for i in ids if i not in have}
        _WATCH["seen"] = set(ids)
    else:
        _WATCH["pending"] |= ids - _WATCH["seen"]
        _WATCH["seen"] = {i for i in _WATCH["seen"] if i in ids or _mounted(i)} | ids
    _WATCH["pending"] = {i for i in _WATCH["pending"] if i in ids or _mounted(i)}   # (not a disk that left)
    done = []
    if not _WATCH["pending"] or recording() or not _LOCK.acquire(blocking=False):
        return done
    try:
        for t in todo:
            if t["id"] not in _WATCH["pending"]:
                continue
            try:
                r = _measure(t, recording)
                say("disk speed %s: writes %s MB/s, reads %s MB/s" % (t["name"], r["write_mbs"], r["read_mbs"] if r["read_mbs"] is not None else "?"), flush=True)
                done.append(t["id"])
            except Stopped:
                break   # (a night started: the disks left wait)
            except NotYet:
                continue   # (it waits for the next look)
            except Unclean as e:   # it waits until it is mounted again clean, or writing is allowed: said once
                if t["id"] not in _WATCH["said"]:
                    _WATCH["said"].add(t["id"])
                    say("disk speed %s: not measured: %s" % (t["name"], e), flush=True)
                continue
            except (OSError, ValueError) as e:   # not tried again until it is mounted again, or an operator asks
                say("disk speed %s: not measured: %s" % (t["name"], e), flush=True)
            _WATCH["pending"].discard(t["id"])
            _WATCH["said"].discard(t["id"])
    finally:
        _LOCK.release()
    return done


def watch_loop(period=PERIOD_S):
    """watch_once() at start, then every `period` s (a thread of campaign.py serve)."""
    while True:
        try:
            watch_once()
        except Exception as e:   # noqa: BLE001 (the thread must live as long as Campaign)
            print("disk speed: %s: %s" % (type(e).__name__, e), flush=True)
        time.sleep(period)
