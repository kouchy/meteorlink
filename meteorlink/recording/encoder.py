#!/usr/bin/env python3
"""The encoder of a night: the raw file of frames of each event is replaced by a checked H.264 video of its 8 high bits.

    python3 tools/encoder.py CAMERA_FOLDER [--launch N] [--every 5] [--once]

THE RAW FILE OF AN EVENT IS REMOVED once its video was checked: the low bits of its pixels are gone for good. Only the
events of a launch that asked for it are touched, and its record is what says so (launches.py, written by the night
runner): the mode "meteors" and

    "codec": {"quality": "lossless" or "high", "speed": one of encode.SPEEDS}

A launch of before, one that asked nothing, one whose record cannot be read: its events stay as they are. The segments
of recording/ are never touched here.

convert() replaces one event, in this order, so that a stop at any moment (the program killed, the power cut, the disk
full) leaves an event that reads back as one of its sheets says, and never the frames of an event in no file:

    1. the event is verified: its raw file read again from the disk is the one its sheet describes (events.verify);
    2. its video is made and compared with it, frame by frame (encode.encode_file, always at the level "compare");
    3. the video is read as the Viewer will read it (vidseg.frames): every frame, by its .csv;
    4. the sheet of the video is written (events.write_video): the sheet of the event and its .csv are not touched;
    5. the video is read again from the disk against its sheet (events.verify_video), and the names are on the disk;
    6. the raw file, which must not have changed since 1, is removed. LAST, and nothing else ever is but what a stop
       of this program left.

What a stop leaves: a .part (made again), a video without its sheet or that is not what its sheet says (removed, once the
raw file was verified, and made again), or a whole video next to its raw file (step 5 again, then 6). An event with a video
and no raw file is never touched.

The program goes on from one event to the next, one at a time and at a low priority (who starts it says so). It keeps
nothing in memory that counts: started again, it finds what is left to do in the folder, for every launch that asked.
One at a time for a camera (a lock in events/). With --launch it ends by itself once that launch is over, the keeper
has written its last event and nothing is left to encode. events/encoder.jsonl says what was done, and
events/encoder_state.json where it stands.

Needs ffmpeg with libx264; else standard library only.
"""

import argparse
import hashlib
import json
import os
import shutil
import signal
import stat
import sys
import threading
import time

from meteorlink.recording import encode, events, host, keeper, launches, layout, segz, vidseg

JOURNAL = "encoder.jsonl"
LOCK = "encoder.lock"
STATE = "encoder_state.json"
ROOM_LEFT = 256 << 20       # a video is started only when the disk keeps that much free next to it, were it as large as its raw file
TRIES = 3                   # an event that could not be encoded is tried that many times by one program
RETRY_S = 60.0              # ... after that long
QUIET_S = 60.0              # the launch is over, nothing to do and no keeper at work for that long: the program ends
STATE_S = 30.0
IDLE_MOST_S = 6 * 3600.0    # nothing to do and no keeper at work for that long, and nobody can say that the launch is over: the program ends too
FPS_MOST = 200.0            # of the times written in a video (no time of the night: the .csv has them); beyond, a reader could not tell its frames apart


class NotNow(Exception):
    """Nothing is wrong with the event: it waits (no room on the disk, a stop)."""


class NoRoom(NotNow):
    """The disk has not the room of the video of this event: a smaller one may still go, and make room."""


def _at(step):
    """Called before each step of convert() (the tests stop it there)."""


def asked(rec):
    """(quality, speed) when the record of a launch asks for its events in a video, else None."""
    c = rec.get("codec") if isinstance(rec, dict) and rec.get("mode") == launches.METEORS and not rec.get("unreadable") else None
    if not isinstance(c, dict) or not isinstance(c.get("quality"), str) or not isinstance(c.get("speed"), str):
        return None
    return (c["quality"], c["speed"]) if c["quality"] in encode.QUALITIES and c["speed"] in encode.SPEEDS else None


def _remove(folder, path):
    """Removes a file this program made in an earlier turn."""
    with host.writing(folder):
        events._refuse_read_only(folder)
        try:
            os.unlink(path)
        except FileNotFoundError:
            return
        events._sync_dir(folder)


def _reads(path, info, stop=None):
    """The video read as a night is read: every frame, in order (EventError otherwise)."""
    h = hashlib.sha256()
    try:
        for px in vidseg.frames(path, info["width"], info["height"], limit=encode._limit(info["frames"])):
            if stop and stop():
                raise encode.Stopped("stopped while %s was read back" % path)
            h.update(px)
    except vidseg.VideoError as e:
        raise events.EventError("its video does not read back: %s" % e)
    if info["quality"] == "lossless" and h.hexdigest() != info["pixels_sha256"]:
        raise events.EventError("its video does not read back as its frames")


def convert(folder, name, quality, speed, geometry=None, fps=25.0, threads=1, stop=None, say=None):
    """Replaces the raw file of an event by its video (see the top of this module). Returns {"raw_bytes", "bytes", ...}, None
    when the event has no raw file any more. EventError or EncodeError: the raw file is still there and is the event."""
    raw = events.images_path(folder, name)
    if raw is None or raw.endswith(events.VIDEO_EXT):
        return None
    st = os.lstat(raw)
    if not stat.S_ISREG(st.st_mode) or os.path.islink(folder):
        raise events.EventError("%s: not a plain file of events/" % name)
    _at("verify")
    events.verify(folder, name)
    video, vsheet = os.path.join(folder, name + events.VIDEO_EXT), os.path.join(folder, name + events.VIDEO_SHEET)
    whole = False
    if os.path.lexists(video):
        try:
            events.verify_video(folder, name)
            whole = True
        except events.Unreadable:
            raise
        except events.EventError:   # (or the disk could not tell: made again all the same, the raw file was just verified)
            pass
    t0 = time.monotonic()
    if not whole:
        for p in (vsheet, video):   # (what a stop left: the raw file, just verified, is the event)
            if os.path.lexists(p):
                _remove(folder, p)
        _at("encode")
        info = encode.encode_file(raw, quality, speed, check="compare", geometry=geometry, fps=fps, threads=threads, stop=stop, say=say)
        try:
            if "sha256" in info["source"] and info["source"]["sha256"] != events.read(folder, name)["images"]["sha256"]:
                raise events.EventError("%s: what was encoded is not what its sheet describes" % name)   # (a .bin has no CRC of its own)
            _at("read back")
            _reads(video, info, stop)
            _at("sheet")
            events.write_video(folder, name, info)
        except (events.Closed, events.Unreadable):
            raise
        except events.EventError:
            _remove(folder, video)
            raise
        _at("verify the video")
        events.verify_video(folder, name)
    info = events.read_video(folder, name)["video"]
    _at("raw")
    if stop and stop():
        raise encode.Stopped("stopped before the raw file of %s went" % name)
    with host.writing(folder):
        events._refuse_read_only(folder)
        now = os.lstat(raw)
        if (now.st_mode, now.st_size, now.st_mtime_ns) != (st.st_mode, st.st_size, st.st_mtime_ns):
            raise events.EventError("%s changed while it was encoded" % raw)
        os.unlink(raw)
    _at("gone")
    try:
        events._sync_dir(folder)
    except events.EventError:
        pass   # (gone all the same; a raw file that comes back after a power cut is the event again, and goes again)
    return {"raw_bytes": st.st_size, "bytes": info["bytes"], "frames": info["frames"], "quality": info["quality"], "speed": info["speed"],
            "max_diff": info["check"].get("max_diff"), "again": whole, "seconds": round(time.monotonic() - t0, 1)}


class Encoder:
    """The events of the folder of a camera that are to be encoded, and what became of them."""

    def __init__(self, folder, say=None, stop=None, threads=1, launch=None):
        self.paths = layout.Paths(folder, layout.LAYOUT)
        self.ev, self.threads, self.launch = self.paths.events, threads, launch
        self.say, self.stop = say or (lambda text: None), stop or (lambda: False)
        self.failed = {}   # event -> [tries, when, why]
        self.done, self.raw_bytes, self.bytes, self.busy, self.why = 0, 0, 0, None, None
        self.told, self.notes = [None, 0.0], set()

    def once(self, text):
        if text not in self.notes and len(self.notes) < 200:
            self.notes.add(text)
            self.say(text)

    def journal(self, **line):
        """One line of events/encoder.jsonl. Never in the way."""
        try:
            with host.writing(self.ev):
                events._refuse_read_only(self.ev)
                with open(os.path.join(self.ev, JOURNAL), "a+b") as f:
                    size, cut = f.seek(0, os.SEEK_END), b""
                    if size:   # (a line a stop cut: ended, so that this one is a line of its own)
                        f.seek(size - 1)
                        cut = b"" if f.read(1) == b"\n" else b"\n"
                    f.write(cut + (json.dumps(dict({"t": keeper.iso()}, **line)) + "\n").encode())
                    f.flush()
                    os.fsync(f.fileno())
        except (OSError, events.EventError, ValueError) as e:
            self.once("its journal cannot be written: %s" % e)

    def publish(self, waiting, force=False):
        """The state file: written when it changed, and every STATE_S. Never in the way."""
        now = {"launch": self.launch, "pid": os.getpid(), "waiting": waiting, "busy": self.busy, "done": self.done, "raw_bytes": self.raw_bytes,
               "bytes": self.bytes, "failed": sum(1 for f in self.failed.values() if f[0] >= TRIES), "why": self.why}
        if not force and now == self.told[0] and time.monotonic() - self.told[1] < STATE_S:
            return
        try:
            with host.writing(self.ev):
                events._refuse_read_only(self.ev)
                p = os.path.join(self.ev, STATE)
                with open(p + ".tmp", "w") as f:
                    json.dump(dict(now, t=time.time()), f)
                os.replace(p + ".tmp", p)
            self.told = [now, time.monotonic()]
        except (OSError, events.EventError):
            pass

    def todo(self):
        """([(event, its record, the next one)], how many of them wait for another try) of the events that have a raw
        file and whose launch asked for a video, in the order of their names. OSError when the folder cannot be listed."""
        recs = {r["n"]: r for r in launches.read(self.paths.acquisition)}
        try:
            files = set(os.listdir(self.ev))
        except FileNotFoundError:
            return [], 0
        out, later, now = [], 0, time.monotonic()
        for f in sorted(files):
            name, ext = os.path.splitext(f)
            m = events.NAME_RE.fullmatch(name) if ext in (segz.EXT, ".bin") else None
            rec = recs.get(int(m.group(2))) if m else None
            if rec is None or not asked(rec) or not {name + ".csv", name + ".json"} <= files:
                continue
            bad = self.failed.get(name)
            if bad and bad[0] >= TRIES:
                continue
            if bad and now - bad[1] < RETRY_S:
                later += 1
                continue
            out.append((name, rec, next((recs[n] for n in sorted(recs) if n > rec["n"] and not recs[n].get("unreadable")), None)))
        return out, later

    def _form(self, rec, after):
        """((width, height, pixel format) or None, frames per second) the driver of a launch said."""
        try:
            t0, t1 = keeper._epoch(rec.get("t")), keeper._epoch(after.get("t")) if after else None
            j = keeper.session_of(self.paths, t0, t1) if t0 is not None else None
            geometry = (j["width"], j["height"], j["pixel_format"])
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return None, 25.0
        try:
            fps = float(str(j.get("resulting_frame_rate") or 0).split()[0])
        except (ValueError, IndexError):
            fps = 0.0
        return geometry, fps if 1.0 <= fps <= FPS_MOST else 25.0

    def one(self, name, rec, after, waiting):
        """Encodes one event. True: done; False: nothing was (it failed: said, tried again later). NotNow: it waits."""
        raw = events.images_path(self.ev, name)
        try:
            size = os.path.getsize(raw) if raw else 0
            free = shutil.disk_usage(self.ev).free
        except OSError:
            size, free = 0, None
        if free is not None and free < size + ROOM_LEFT:
            raise NoRoom("no room on the disk for the video of an event")
        quality, speed = asked(rec)
        geometry, fps = self._form(rec, after)
        self.busy = name
        self.publish(waiting)
        try:
            got = convert(self.ev, name, quality, speed, geometry, fps, self.threads, self.stop, lambda *_: self.publish(waiting))
            if got is None and any(os.path.lexists(os.path.join(self.ev, name + x)) for x in (segz.EXT, ".bin")):
                raise events.EventError("%s: its raw file is there and is not a file that can be read" % name)
        except encode.Stopped:
            raise NotNow("stopped")
        except (events.EventError, encode.EncodeError, OSError) as e:
            if host.refusal(self.ev):
                raise NotNow(str(e))
            bad = self.failed.setdefault(name, [0, 0.0, ""])
            bad[:] = [bad[0] + 1, time.monotonic(), str(e)[:300]]
            self.journal(event=name, failed=bad[2], tries=bad[0])
            self.say("%s: not encoded, its raw file stays%s: %s" % (name, "" if bad[0] < TRIES else " (not tried again by this program)", e))
            return False
        finally:
            self.busy = None
        self.failed.pop(name, None)
        if got is None:   # (it went meanwhile)
            return False
        self.done, self.raw_bytes, self.bytes = self.done + 1, self.raw_bytes + got["raw_bytes"], self.bytes + got["bytes"]
        self.journal(event=name, encoded=True, **got)
        return True


def keeper_works(ev):
    """Whether a keeper holds its lock (it may still write events). None when it cannot be told. The lock is taken for an
    instant: a keeper that starts at that very moment waits for it, or is started again."""
    import fcntl
    try:
        fd = os.open(os.path.join(ev, keeper.LOCK), os.O_RDONLY)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return None
    finally:
        os.close(fd)


def main(argv=None):
    """The program: tools/encoder.py calls it, once the folders that are read only on this machine are known.
    Exit code: 0 done; 1 stopped, or an event could not be encoded; 2 left to the encoder of a later launch; 3 nothing is
    written in this folder; 4 another encoder works there."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="the folder of a camera (layout 2 or 3)")
    ap.add_argument("--launch", type=int, help="end by itself once this launch is over and its events are encoded (default: never)")
    ap.add_argument("--every", type=float, default=5.0, help="seconds between two looks at the folder (default 5)")
    ap.add_argument("--once", action="store_true", help="what there is to encode now, then end")
    ap.add_argument("--threads", type=int, default=1, help="threads of ffmpeg (default 1)")
    ap.add_argument("--with-parent", type=int, metavar="PID", help="end once this program is no more the child of that process")
    ap.add_argument("--boot", help="the boot of the machine, as the night runner notes it (to tell that a driver is over)")
    ap.add_argument("--quiet", type=float, default=QUIET_S, help=argparse.SUPPRESS)
    ap.add_argument("--idle", type=float, default=IDLE_MOST_S, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if not 0 <= a.every < 1e6 or not 1 <= a.threads <= 64:
        ap.error("--every: seconds; --threads: 1 to 64")
    say = lambda text: (sys.stderr.write("[%s] encoder: %s\n" % (keeper.iso(), text)), sys.stderr.flush())
    boot = a.boot
    if not boot:
        try:
            with open("/proc/sys/kernel/random/boot_id") as f:
                boot = f.read().strip()
        except OSError:
            pass
    end = threading.Event()
    stop = lambda: end.is_set() or (a.with_parent is not None and os.getppid() != a.with_parent)
    e = Encoder(os.path.abspath(a.folder), say, stop, a.threads, a.launch)
    if not os.path.isdir(e.paths.acquisition):
        say("%s is not the folder of a camera" % os.path.abspath(a.folder))
        return 3
    try:
        import fcntl
        events._refuse_read_only(e.ev)
        if not os.path.isdir(e.ev):
            os.mkdir(e.ev)
        lock = os.open(os.path.join(e.ev, LOCK), os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except events.EventError as err:
        say(str(err))
        return 3
    except OSError as err:
        say("another encoder works in %s, or its lock cannot be taken (%s)" % (e.ev, err))
        return 4
    try:
        signal.signal(signal.SIGTERM, lambda *_: end.set())
        signal.signal(signal.SIGINT, lambda *_: end.set())
    except ValueError:   # (not the main thread: the tests)
        pass
    e.journal(encoder="started", launch=a.launch)

    def over(rc, why=None):
        e.why = why
        e.publish(0 if rc == 0 else None, force=True)
        e.journal(encoder="ended", why=why, done=e.done, failed=sum(1 for f in e.failed.values() if f[0] >= TRIES))
        return rc

    def nap(s):
        t = time.monotonic() + s
        while not stop() and time.monotonic() < t:
            end.wait(min(1.0, max(0.05, t - time.monotonic())))

    def launch_over():
        """(the launch of this program is over, a later one lives that asked for its events in a video: it has an encoder
        of its own). Over too: no record, one that cannot be read (its events are not encoded), one without a driver."""
        recs = launches.read(e.paths.acquisition)
        mine = next((r for r in recs if r["n"] == a.launch), None)
        gone = mine is None or mine.get("unreadable") or not mine.get("driver") or launches.driver_over(mine, boot) is True
        return bool(gone), any(r["n"] > a.launch and asked(r) and launches.driver_over(r, boot) is not True for r in recs)

    quiet, idle = None, time.monotonic()
    while True:
        if stop():
            return over(1, "stopped")
        closed = host.refusal(e.ev)
        if closed:
            say(closed)
            return 3
        try:
            todo, later = e.todo()
            lack = encode.available() if todo else None
        except OSError as err:
            todo, later, lack = [], 1, "the events cannot be listed now (%s)" % err
        e.why = lack
        worked = False
        if lack:
            e.once("%s: the events stay as they are" % lack)
        else:
            for i, (name, rec, after) in enumerate(todo):
                if stop():
                    return over(1, "stopped")
                try:
                    worked = e.one(name, rec, after, len(todo) - i + later) or worked
                except NotNow as err:
                    if stop():
                        return over(1, "stopped")
                    e.why = lack = str(err)
                    e.once("%s: tried again later" % err)
                    if not isinstance(err, NoRoom):
                        break
        left = later + (len(todo) if lack else 0)
        e.publish(left)
        if a.once:
            return over(1 if e.failed or lack else 0, lack)
        if worked:
            quiet, idle = None, time.monotonic()
            continue   # (what came meanwhile, at once)
        if a.launch is not None:
            done, newer = launch_over()
            if done and newer:
                return over(2, "left to the encoder of a later launch")
            works = keeper_works(e.ev)
            if works or a.with_parent is not None:
                idle = time.monotonic()
            elif time.monotonic() - idle > a.idle:
                return over(1, "nothing says that the launch is over")
            if not done or works is not False or (left and not lack):
                quiet = None
            else:   # (what lacks may never come: ffmpeg, room on the disk. The events stay raw, for the next encoder)
                quiet = time.monotonic() if quiet is None else quiet
                if time.monotonic() - quiet >= a.quiet:
                    return over(1 if e.failed or lack else 0, lack)
        nap(max(0.2, a.every) if not lack else max(a.every, 30.0 if a.quiet >= 30 else 0.2))
