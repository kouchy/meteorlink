"""The files Campaign makes for a page before it can send them: a video of a passage, a ZIP of its frames.

A page asks one (start()), follows it (state()), may stop it (stop()), and downloads it once it is made (path_of()): a passage may take
hours, and no browser waits that long for the first byte of a download. Each is made by a thread of its own, in STATE_DIR/making/, and
waits for its turn: one long video, one short one and one ZIP at a time (the lock its caller gives). Its thread has a low priority from its
start: a camera that begins to record hours later goes first. A file that was made waits KEEP_S for its page, LEFT_S once it was sent, then goes
(loop()). Nothing is written in a night.

estimate() says how large a video will be and how long it takes, from what was measured on real nights, then from the videos made here.
"""

import os
import re
import secrets
import shutil
import threading
import time

from meteorlink.core import STATE_DIR
from meteorlink.machine import cores

KEEP_S = 24 * 3600
LEFT_S = 3600
MOST, MOST_SEEN = 12, 4         # files asked and not taken yet; of them, by the observers: the other places are the operators'
PRUNE_S = 60.0
ROOM = 10 ** 9                  # kept free on the disk of the state folder
LOOK_FRAMES = 50                # the room is looked at again every so many frames
ID_RE = re.compile(r"[0-9a-f]{24}")
# of a video: bytes per pixel of it, seconds per frame, seconds per million pixels (Raspberry Pi 5, a dark sky, video.py)
BYTES_PX, FRAME_S, MPIX_S = 0.082, 0.035, 0.026
JOBS, LOCK = {}, threading.Lock()
SEEN = {}                       # folder -> [bytes per pixel, how much slower than FRAME_S and MPIX_S] of the last video made of it


class Stopped(Exception):
    """Asked to stop, by the page or for want of room."""


class Refused(ValueError):
    """(HTTP code, why) a file cannot be asked now."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code = code


def folder():
    return os.path.join(STATE_DIR, "making")


def sweep():
    """What a Campaign that ended left: its jobs are gone, so are their files."""
    shutil.rmtree(folder(), ignore_errors=True)


def free():
    return shutil.disk_usage(STATE_DIR).free


def promised():
    """The bytes the files being made, or that wait for their turn, still have to write."""
    n = 0
    for j in list(JOBS.values()):
        if j["state"] in ("waiting", "making"):
            try:
                n += max(0, j["need"] - os.path.getsize(j["path"]))
            except OSError:
                n += j["need"]
    return n


def room():
    """What a new file may take on the disk of the state folder: the files that had to go are gone, the room of the others is kept."""
    prune()
    return free() - promised() - ROOM


def prune():
    with LOCK:
        _prune(time.monotonic())


def loop():
    while True:
        time.sleep(PRUNE_S)
        try:
            prune()
        except OSError:
            pass


def estimate(night, frames, w, h):
    """(bytes, seconds) about, of a video of that many frames of w x h."""
    px, slow = SEEN.get(night) or (BYTES_PX, 1.0)
    return int(frames * w * h * px), frames * (FRAME_S + MPIX_S * w * h / 1e6) * slow


def learn(night, frames, w, h, size, seconds):
    if frames >= 20 and size > 0 and seconds > 0:
        if len(SEEN) > 200:
            SEEN.clear()
        SEEN[night] = (size / (frames * w * h), max(0.05, min(50.0, seconds / (frames * (FRAME_S + MPIX_S * w * h / 1e6)))))


def _prune(now):
    for i, j in list(JOBS.items()):
        if j["state"] in ("made", "failed", "stopped") and now - j["t1"] > (LEFT_S if j["sent"] or j["state"] != "made" else KEEP_S):
            shutil.rmtree(j["dir"], ignore_errors=True)
            del JOBS[i]


def start(kind, total, lock, make, ctype, done=None, need=0, operator=True):
    """Asks a file: make(path, folder, say) writes it and returns {"name"}; say(done, total) is to be called often, and stops it by raising.
    lock: one at a time of those that share it. done(seconds, bytes): called once it is made. need: the bytes it will take, about.
    operator: False for an observer, who has fewer places. Returns its id. Refused."""
    with LOCK:
        _prune(time.monotonic())
        held = [j for j in JOBS.values() if j["state"] in ("waiting", "making") or (j["state"] == "made" and not j["sent"])]
        if len(held) >= MOST or (not operator and sum(1 for j in held if not j["operator"]) >= MOST_SEEN):
            raise Refused(503, "%d files are being made or wait to be downloaded: try again later" % len(held))
        i = secrets.token_hex(12)
        d = os.path.join(folder(), i)
        os.makedirs(d)
        j = JOBS[i] = {"id": i, "kind": kind, "state": "waiting", "done": 0, "total": total, "error": None, "dir": d, "path": os.path.join(d, "file"), "name": None,
                       "ctype": ctype, "stop": threading.Event(), "t": time.monotonic(), "t0": None, "t1": None, "sent": False, "bytes": None,
                       "need": need, "operator": bool(operator)}
    try:
        threading.Thread(target=_run, args=(j, lock, make, done), daemon=True, name="making").start()
    except RuntimeError as e:   # (the machine has no thread left)
        with LOCK:
            del JOBS[i]
        shutil.rmtree(d, ignore_errors=True)
        raise Refused(503, "it cannot be begun now: %s" % e)
    return i


def _run(j, lock, make, done):
    said = [0]

    def say(n, total):
        j["done"], j["total"] = n, total
        if j["stop"].is_set():
            raise Stopped("stopped")
        if n - said[0] >= LOOK_FRAMES:
            said[0] = n
            if free() < ROOM:
                raise Stopped("no room left on the disk of the machine")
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
    if state != "made":
        shutil.rmtree(j["dir"], ignore_errors=True)
    with LOCK:
        if state == "made" and j["stop"].is_set():   # (... or at that very moment)
            state, error = "stopped", "stopped"
            shutil.rmtree(j["dir"], ignore_errors=True)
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
            shutil.rmtree(j["dir"], ignore_errors=True)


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
