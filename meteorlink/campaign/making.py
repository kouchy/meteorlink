"""The files Campaign makes for a page before it can send them: a video of a passage, a ZIP of its frames.

A page asks one (start()), follows it (state()), may stop it (stop()), and downloads it once it is made (path_of()): a passage may take
hours, and no browser waits that long for the first byte of a download. Each is made by a thread of its own, and
waits for its turn: one long video, one short one and one ZIP at a time (the lock its caller gives). Its thread has a low priority from its
start: a camera that begins to record hours later goes first. A file that was made waits KEEP_S for its page, LEFT_S once it was sent, then goes
(loop()).

Where: in a hidden folder (SUB) of the default folder of the nights (Machine > Disks and folders), on a disk that is large and fast. Never when it is
read only, nor while a night records on its disk: one that begins there ends what is being made, and what waits there goes. Else in STATE_DIR/making/. Nothing is written in a night itself. disks.MAKING holds the folder of each file there for as long as it
exists: nobody marks it read only, nor unmounts its disk, under a file being made; one that only waits is let go (leave()).

estimate() says how large a video will be and how long it takes, from what was measured on real nights, then from the videos made here.
"""

import hashlib
import os
import re
import secrets
import shutil
import socket
import threading
import time

from meteorlink.campaign import disks
from meteorlink.core import STATE_DIR
from meteorlink.machine import cores

KEEP_S = 24 * 3600
LEFT_S = 3600
MOST, MOST_SEEN = 12, 4         # files asked and not taken yet; of them, by the observers: the other places are the operators'
PRUNE_S = 60.0
ROOM = 10 ** 9                  # kept free on the disk of the state folder
NIGHTS_ROOM = 50 * 10 ** 9     # ... on the disk of the nights: well above what a driver stops recording under (20 GB)
SUB = ".meteorlink-making"      # in a folder of the nights
NIGHT_S = 5.0                   # whether a night records on that disk is asked again every so many seconds
ON = {"nights": False}          # the folders of the nights are used (on_nights(): Campaign; not the demo, nor a test)
LOOK_FRAMES = 50                # the room is looked at again every so many frames
ID_RE = re.compile(r"[0-9a-f]{24}")
# of a video: bytes per pixel of it, seconds per frame, seconds per million pixels (Raspberry Pi 5, a dark sky, video.py)
BYTES_PX, FRAME_S, MPIX_S = 0.082, 0.035, 0.026
JOBS, LOCK, ASK = {}, threading.Lock(), threading.Lock()
HEVC = (0.36, 3.9)              # ... in H.265: its bytes and its time, against those of H.264
# of frames encoded as the codec of a night: bytes per pixel, frames of 1920 x 1200 encoded and compared per second, on
# 12 bits, superfast (Raspberry Pi 5, real nights): one for each of encode.QUALITIES
CODED = {"lossless": (0.028, 25), "high": (0.0083, 22), "h264_10_lossless": (0.257, 6), "h264_10_high": (0.052, 9), "h265_8_lossless": (0.030, 3.5),
         "h265_8_high": (0.0039, 4), "h265_10_high": (0.046, 1.6), "h265_12_high": (0.045, 1.4), "h265_10_lossless": (0.288, 1.4),
         "h265_12_lossless": (0.564, 1.3), "ffv1_8": (0.046, 49), "ffv1_10": (0.315, 13), "ffv1_12": (0.513, 8)}
READ_S = 0.05                   # ... and to read each of them in the night first
SEEN = {}                       # (folder, how) -> (bytes per pixel, how much slower than expected) of the last one made of it


class Stopped(Exception):
    """Asked to stop, by the page or for want of room."""


class Refused(ValueError):
    """(HTTP code, why) a file cannot be asked now."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code = code


def folder():
    return os.path.join(STATE_DIR, "making")


def on_nights():
    """Campaign starts: the files may be made on the disks of the nights."""
    ON["nights"] = True
    if leave not in disks.LEAVE:
        disks.LEAVE.append(leave)


def sweep():
    """What a Campaign that ended left: its jobs are gone, so are their files."""
    shutil.rmtree(folder(), ignore_errors=True)
    sweep_nights()


def _own():
    """The name of the folder of this Campaign in SUB: a disk goes from a machine to another, and each removes only its own files."""
    return hashlib.sha1(("%s\n%s" % (socket.gethostname(), STATE_DIR)).encode()).hexdigest()[:12]


def sweep_nights():
    """The same on the disks of the nights, which may be plugged in later: looked at again by loop()."""
    if not ON["nights"]:
        return
    for f in disks.folders(count=False):
        if not (f["write"] and f["state"] == "ok"):
            continue
        root = os.path.join(f["path"], SUB, _own())
        try:
            names = [n for n in os.listdir(root) if ID_RE.fullmatch(n)] if not os.path.islink(root) else []
        except OSError:
            continue
        for d in (os.path.join(root, n) for n in names):
            with disks.CHANGE:   # (no mark changes meanwhile; a file of a job is in MAKING before its folder exists)
                if os.path.basename(d) in {os.path.basename(m) for m in list(disks.MAKING)} or disks.read_only(d) is not None:
                    continue
                disks.MAKING.append(d)   # (held while it goes, without keeping who saves a label waiting)
            try:
                _rm(d)
            finally:
                disks.MAKING.remove(d)


def _rm(d):
    shutil.rmtree(d, ignore_errors=True)
    if os.path.basename(os.path.dirname(os.path.dirname(d))) == SUB:   # (the two hidden folders above it, once empty)
        for up in (os.path.dirname(d), os.path.dirname(os.path.dirname(d))):
            try:
                os.rmdir(up)
            except OSError:
                break


def _drop(j):
    """Its files go."""
    if not j["night"]:
        return shutil.rmtree(j["dir"], ignore_errors=True)
    try:
        if disks.read_only(j["dir"]) is None:   # (the file of the folders changed by hand: what was there stays)
            _rm(j["dir"])
    finally:
        if j["dir"] in disks.MAKING:
            disks.MAKING.remove(j["dir"])


def leave(path):
    """The folder of the nights `path` is to be marked read only, or its disk unmounted: the files that only wait there go."""
    with LOCK:
        for j in JOBS.values():
            if j["night"] and j["state"] == "made" and disks._holds(path, j["dir"]):
                j.update(state="stopped", t1=time.monotonic())
                _drop(j)


def _make_room():
    """A night records on the disk of files that only wait: they go, its room is the night's."""
    with LOCK:
        held = [j for j in JOBS.values() if j["night"] and j["state"] == "made"]
        for j in held:
            if _records(j["dev"]):
                j.update(state="stopped", t1=time.monotonic())
                _drop(j)


def _dev(path):
    try:
        return os.stat(path).st_dev
    except OSError:
        return None


def _records(dev):
    """Whether a night records on that disk."""
    return any(_dev(o) in (dev, None) for o in disks.running_outs())


def roots():
    """Where a file may be made now, the best first: [(folder, whether it is the one of the nights, room)]."""
    found = []
    if ON["nights"]:
        outs = {_dev(o) for o in disks.running_outs()}
        for f in (f for f in disks.folders(count=False) if f["default"] and f["write"] and f["state"] == "ok"):
            dev = _dev(f["path"])
            if dev is not None and dev not in outs and None not in outs and disks.read_only(f["path"]) is None:
                try:
                    found.append((f["path"], True, free(f["path"]) - promised(dev) - NIGHTS_ROOM))
                except OSError:
                    pass
    return found + [(STATE_DIR, False, free(STATE_DIR) - promised(_dev(STATE_DIR)) - ROOM)]


def free(root):
    return shutil.disk_usage(root).free


def promised(dev):
    """The bytes the files being made on that disk, or that wait for their turn, still have to write."""
    n = 0
    for j in list(JOBS.values()):
        if j["state"] in ("waiting", "making") and j["dev"] == dev:
            try:
                n += max(0, j["need"] - os.path.getsize(j["path"]))
            except OSError:
                n += j["need"]
    return n


def room():
    """What a new file may take, on the disk that has the most: the files that had to go are gone, the room of the others is kept."""
    prune()
    return max(r for _, _, r in roots())


def _claim(i, need):
    """(folder of the file, whether it is in a folder of the nights, disk): made, and noted in disks.MAKING."""
    for root, night, left in roots():
        if need and left < need:
            continue
        if not night:
            d = os.path.join(folder(), i)
            os.makedirs(d)
            return d, False, _dev(d)
        d = os.path.join(root, SUB, _own(), i)
        with disks.CHANGE:   # noted, then asked: who marks it read only marks, then looks at the notes
            disks.MAKING.append(d)
            try:
                f = disks.folder_of(d)   # (still in the list, still for writing)
                if f and f["write"] and disks.read_only(d) is None:
                    os.makedirs(d)
                    return d, True, _dev(d)
            except OSError:
                pass
            disks.MAKING.remove(d)
    raise Refused(507, "not enough room on the disks of the machine to make it")


def prune():
    with LOCK:
        _prune(time.monotonic())


def loop():
    while True:
        time.sleep(PRUNE_S)
        for f in (prune, _make_room, sweep_nights):
            try:
                f()
            except Exception:   # noqa: BLE001 (asked again in a minute)
                pass


def _expected(how, w, h):
    """(bytes per pixel, seconds per frame) measured once: a video as it is shown ("h264", "h265"), frames encoded ((quality, speed))."""
    if isinstance(how, tuple):
        px, fps = CODED[how[0]]
        return px, w * h / (1920 * 1200) * (READ_S + 1 / fps / (2 if how == ("h264_10_lossless", "ultrafast") else 1))
    small, slow = HEVC if how == "h265" else (1, 1)
    return BYTES_PX * small, (FRAME_S + MPIX_S * w * h / 1e6) * slow


def estimate(night, frames, w, h, how="h264"):
    """(bytes, seconds) about, of that many frames of w x h made so."""
    px, s = _expected(how, w, h)
    px, slow = SEEN.get((night, how)) or (px, 1.0)
    return int(frames * w * h * px), frames * s * slow


def learn(night, frames, w, h, size, seconds, how="h264"):
    if frames >= 20 and size > 0 and seconds > 0:
        if len(SEEN) > 200:
            SEEN.clear()
        SEEN[night, how] = (size / (frames * w * h), max(0.05, min(50.0, seconds / (frames * _expected(how, w, h)[1]))))


def _prune(now):
    for i, j in list(JOBS.items()):
        if j["state"] in ("made", "failed", "stopped") and now - j["t1"] > (LEFT_S if j["sent"] or j["state"] != "made" else KEEP_S):
            if j["state"] == "made":
                _drop(j)
            del JOBS[i]


def start(*a, **k):
    with ASK:   # (one asked at a time: the places and the room are counted before its own is taken)
        return _start(*a, **k)


def _start(kind, total, lock, make, ctype, done=None, need=0, operator=True):
    """Asks a file: make(path, folder, say) writes it and returns {"name"}; say(done, total) is to be called often, and stops it by raising.
    lock: one at a time of those that share it. done(seconds, bytes): called once it is made. need: the bytes it will take, about.
    operator: False for an observer, who has fewer places. Returns its id. Refused."""
    i = secrets.token_hex(12)
    with LOCK:
        _prune(time.monotonic())
        held = [j for j in JOBS.values() if j["state"] in ("waiting", "making") or (j["state"] == "made" and not j["sent"])]
        if len(held) >= MOST or (not operator and sum(1 for j in held if not j["operator"]) >= MOST_SEEN):
            raise Refused(503, "%d files are being made or wait to be downloaded: try again later" % len(held))
    d, night, dev = _claim(i, need)   # (without LOCK: leave() takes it under disks.CHANGE)
    with LOCK:
        j = JOBS[i] = {"id": i, "kind": kind, "state": "waiting", "done": 0, "total": total, "error": None, "dir": d, "path": os.path.join(d, "file"), "name": None,
                       "ctype": ctype, "stop": threading.Event(), "t": time.monotonic(), "t0": None, "t1": None, "sent": False, "bytes": None,
                       "need": need, "operator": bool(operator), "night": night, "dev": dev, "asked": time.monotonic()}
    try:
        threading.Thread(target=_run, args=(j, lock, make, done), daemon=True, name="making").start()
    except RuntimeError as e:   # (the machine has no thread left)
        with LOCK:
            del JOBS[i]
            _drop(j)
        raise Refused(503, "it cannot be begun now: %s" % e)
    return i


def _run(j, lock, make, done):
    said = [0]

    def say(n, total):
        j["done"], j["total"] = n, total
        if j["stop"].is_set():
            raise Stopped("stopped")
        late = time.monotonic() - j["asked"] >= NIGHT_S
        if late or n - said[0] >= LOOK_FRAMES:
            said[0] = n
            if free(j["dir"]) < (NIGHTS_ROOM if j["night"] else ROOM):
                raise Stopped("no room left on the disk of the machine")
        if late:
            j["asked"] = time.monotonic()
            if j["night"] and _records(j["dev"]):
                raise Stopped("a night began to record on the disk where it was being made: ask it again")
    state, error = "failed", None
    cores.lower_thread()
    try:
        while not lock.acquire(timeout=0.5):
            if j["stop"].is_set():
                raise Stopped("stopped")
        try:
            j["state"], j["t0"] = "making", time.monotonic()
            say(0, j["total"])
            j["name"] = make(j["path"], j["dir"], say)["name"]
        finally:
            lock.release()
        j["bytes"] = os.path.getsize(j["path"])
        if j["stop"].is_set():   # (asked after its last frame)
            raise Stopped("stopped")
        state = "made"
        if done:
            try:
                done(time.monotonic() - j["t0"], j["bytes"])
            except Exception:   # noqa: BLE001 (the file is good all the same)
                pass
    except Stopped as e:
        state, error = ("stopped" if j["stop"].is_set() else "failed"), str(e)
    except Exception as e:   # noqa: BLE001 (whatever it is, the page is told)
        state, error = "failed", str(e) or type(e).__name__
    with LOCK:
        if state != "made":
            _drop(j)
        if state == "made" and j["stop"].is_set():   # (... or at that very moment)
            state, error = "stopped", "stopped"
            _drop(j)
        j.update(error=error, t1=time.monotonic(), state=state)


def state(i):
    """How far it is, for its page. {"state": "unknown"} for an id of nobody, or of before a restart of Campaign."""
    with LOCK:
        _prune(time.monotonic())
        j = JOBS.get(i)
        if j is None:
            return {"state": "unknown"}
        r = {k: j[k] for k in ("state", "kind", "done", "total", "error", "name", "bytes")}
        took = time.monotonic() - j["t0"] if j["t0"] and j["state"] == "making" else 0
        r["left_s"] = round(took / j["done"] * (j["total"] - j["done"])) if took > 2 and j["done"] else None
        return r


def stop(i):
    """Stops it, or lets go of the file when it is made."""
    with LOCK:
        j = JOBS.get(i)
        if j is None:
            return
        j["stop"].set()
        if j["state"] == "made":
            j.update(state="stopped", t1=time.monotonic())
            _drop(j)


def path_of(i):
    """(path, name, type) of a file that is made, None otherwise."""
    with LOCK:
        j = JOBS.get(i)
        return (j["path"], j["name"], j["ctype"]) if j and j["state"] == "made" else None


def sent(i):
    """It went to the end: kept for a while more (a download begun again)."""
    with LOCK:
        if i in JOBS and not JOBS[i]["sent"]:
            JOBS[i].update(sent=True, t1=time.monotonic())
