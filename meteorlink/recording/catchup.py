#!/usr/bin/env python3
"""A second look of FMDT at frames it did not see: one passage of the segments of a launch, given to a run of FMDT
of its own, at low priority, beside the one that follows the camera.

FMDT is sometimes away while a night records (it crashed, it was stopped, it could not follow). The frames it did
not look at are in the segments, as long as they are: this program reads them again, converts them to 8 bits as
the camera driver does, and gives them to a run of FMDT through a FIFO. What that run finds is read as the logs of
any run are (keep.py). IT REMOVES NOTHING and changes nothing of the segments: it only writes its own folder.

    python3 tools/catchup.py RUN_FOLDER [--with-parent PID]

(--with-parent: the passage stops by itself once this program is no more the child of that process: the keeper
that asked for it is gone.) RUN_FOLDER holds job.json, written by who asks for the passage:

    {"version": 1, "launch": 2,
     "sources": [[segment, place of its first frame, how many], ...]   the frames, in the order they are given
     "width": 1920, "height": 1200, "pixel_format": "Mono12p", "fps": 25.0,
     "shift": 4, "black": "auto" (or a number), "black_period": 1.0, "black_offset": 0, "black_sigma": 2.0,
     "black_noise_free": 8.0,            the conversion to 8 bits: the options --fmdt-* the driver of the launch had
     "fmdt": [program, option, ...],     FMDT and its options, without those of its input and of its logs
     "logs": folder where FMDT makes the folder of its logs, log/, one file per frame (the only thing this program
             writes outside RUN_FOLDER, with a FIFO in the temporary folder of the system)}

and the program writes beside it what the night runner writes for a run that follows the camera, so that the same
readers read both:

    command.txt, tracks.txt, stderr.log, log_path.txt
    index.csv      one row per frame FMDT took whole, as fmdt_index.csv: session 1, its frame, its Frame_Index and
                   what the .csv of its segment says of it, the black level subtracted
    state.json     {"state": "running" | "ended" | "failed", "frames": given whole, "of": to give, "why": ...}

"ended": every frame was given and FMDT ended by itself with code 0. Anything else is "failed", and says why: who
reads the run decides what its frames are worth (the rows and the logs tell which ones FMDT read). A program that
was killed dead leaves "running" and a pid that is no more. A passage that is refused before it starts (a job or a
segment that is not right, a folder that holds a passage already or is read only) writes NOTHING, no state either:
the program says why on its error output and ends with code 2 (0: ended, 1: failed).

The conversion is the one of the drivers, max(0, raw - black) >> shift, and the automatic black level is measured
as the common library of the drivers does (the median of a sample of the frame, every black_period seconds of the
frames, smoothed). A camera driver of its own may measure it differently (the Basler one takes the noise from
neighbouring pixels): the second look is not, pixel for pixel, what the first one would have been. Frames of more
than 8 bits need numpy. shift and black are always told: nothing is taken from the format.

FMDT is never waited for without end: the FIFO is opened without blocking, and a reader that takes nothing for
STUCK_S seconds is killed. The program ends FMDT when it is itself asked to end (SIGTERM, SIGINT).

Nothing is written where the folder of the run or the one of the logs is read only (host.read_only). Standard library; numpy for more than 8 bits.
"""

import errno
import json
import os
import select
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time

from meteorlink.recording import events, host, segz

try:
    import numpy as np
except ImportError:
    np = None

VERSION = 1
JOB, STATE, INDEX = "job.json", "state.json", "index.csv"
INDEX_HEADER = b"FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black\n"   # as the drivers write it
OPEN_S = 600.0     # FMDT must open its input within that long (it runs in the idle class: slow beside a busy machine)
STUCK_S = 600.0    # ... and a reader that takes nothing for that long is killed
END_S = 600.0      # once its input is closed, FMDT has that long to write its tracks and end
SLICE_S = 0.2
FRAMES_MAX = 1 << 22   # frames of one passage, at most (two days at 25 frames a second)
FAIL_S = 5.0       # ... and that long when the passage failed (it may still write what it has)
BITS = {"Mono8": 8, "Mono10": 10, "Mono12": 12, "Mono16": 16, "Mono12p": 12}
# Options of FMDT a job must not give, under each of their names: its input and which frames of it it reads, what
# it writes and how it names it. (Of an option given twice FMDT takes the first; of two names of one option, the
# old name wins wherever it is: one given in a job would win over what this program adds.) Besides these, every
# option whose name holds "path" or starts with --out- is refused (refused()): the names of other builds of FMDT.
REFUSED = frozenset((
    "--vid-in-path", "--in-video", "--vid-in-dec", "--vid-in-start", "--fra-start", "--vid-in-stop", "--fra-end",
    "--vid-in-skip", "--fra-skip", "--vid-in-loop", "--video-loop", "--vid-in-buff", "--video-buff", "--log-path",
    "--out-stats", "--log-trk-end", "--log-hexa", "--trk-roi-path", "--ccl-fra-path", "--out-frames", "--vid-out-path",
    "--vid-out-play", "--vid-ext-path", "--help", "-h", "--version", "-v"))


def refused(word):
    return word in REFUSED or (word.startswith("--") and ("path" in word or word.startswith("--out-")))


class CatchupError(Exception):
    """The passage cannot be done, or did not go to its end."""


def _whole(v, lo, hi):
    return type(v) is int and lo <= v <= hi


def check_job(job):
    """The job as this program takes it; CatchupError when something of it cannot be true. Nothing is guessed."""
    if not isinstance(job, dict) or job.get("version") != VERSION:
        raise CatchupError("job.json is not a job of this version (%d)" % VERSION)
    w, h, fmt = job.get("width"), job.get("height"), job.get("pixel_format")
    if not _whole(w, 1, 1 << 16) or not _whole(h, 1, 1 << 16):
        raise CatchupError("the size of a frame is not told")
    if not isinstance(fmt, str) or fmt not in BITS:
        raise CatchupError("pixel format %r: not one this program converts to 8 bits" % (fmt,))
    if fmt != "Mono8" and np is None:
        raise CatchupError("frames of %s need numpy to be converted to 8 bits" % fmt)
    fps = job.get("fps")
    if type(fps) not in (int, float) or not 0 < fps < 1e5:
        raise CatchupError("the rate of the frames is not told")
    shift, black = job.get("shift"), job.get("black")
    if not _whole(shift, 0, 8):   # (never from the format: what Campaign gives a driver is not the default of the drivers)
        raise CatchupError("shift %r: the shift to 8 bits the driver of the launch had must be told" % (shift,))
    if black != "auto" and not _whole(black, 0, 1 << 16):
        raise CatchupError("black level %r" % (black,))
    num = {}
    for key, default, lo, hi in (("black_period", 1.0, 0.0, 3600.0), ("black_offset", 0, -(1 << 16), 1 << 16),
                                 ("black_sigma", 2.0, 0.0, 100.0), ("black_noise_free", 8.0, 0.0, 255.0)):
        v = job.get(key, default)
        if type(v) not in (int, float) or not lo <= v <= hi:
            raise CatchupError("%s %r" % (key, v))
        num[key] = v
    cmd = job.get("fmdt")
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x and "\0" not in x for x in cmd):
        raise CatchupError("the command of FMDT is not told")
    for x in cmd[1:]:
        if refused(x):
            raise CatchupError("the command of FMDT must not give %s: its input and what it writes are for this program to say" % x)
    logs = job.get("logs")
    if not isinstance(logs, str) or not os.path.isabs(logs) or "\0" in logs:
        raise CatchupError("the folder of the logs is not told (an absolute path)")
    src, total = [], 0
    for s in job.get("sources") if isinstance(job.get("sources"), list) else [None]:
        if not (isinstance(s, list) and len(s) == 3 and isinstance(s[0], str) and os.path.isabs(s[0])
                and "\0" not in s[0] and _whole(s[1], 0, 1 << 40) and _whole(s[2], 1, FRAMES_MAX)):
            raise CatchupError("the frames to give are not told")
        src.append((s[0], s[1], s[2]))
        total += s[2]
    if not src or total > FRAMES_MAX:
        raise CatchupError("%d frames to give" % total)
    return dict(num, width=w, height=h, pixel_format=fmt, fps=float(fps), shift=shift, black=black, fmdt=list(cmd),
                logs=logs, sources=src, frames=total)


def frame_bytes(w, h, fmt):
    return {"Mono8": w * h, "Mono12p": (w * h * 3 + 1) // 2}.get(fmt, 2 * w * h)


def values(data, w, h, fmt):
    """The pixels of a frame of more than 8 bits, as numbers (numpy)."""
    n = w * h
    if fmt == "Mono12p":   # PFNC: p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4
        b = np.frombuffer(data, np.uint8, 3 * (n // 2)).reshape(-1, 3).astype(np.uint16)
        out = np.empty(n, np.uint16)
        out[0:2 * len(b):2] = b[:, 0] | ((b[:, 1] & 0x0F) << 8)
        out[1:2 * len(b):2] = (b[:, 1] >> 4) | (b[:, 2] << 4)
        if n % 2:   # (the last pixel of an odd frame: a byte and a half)
            t = data[3 * (n // 2):3 * (n // 2) + 2]
            out[n - 1] = t[0] | ((t[1] & 0x0F) << 8)
        return out
    return np.frombuffer(data, "<u2", n)


class Gray:
    """Frames to 8 bits as the drivers give them to FMDT: max(0, raw - black) >> shift, black fixed or measured
    (drivers/common/mldriver.py, FmdtFeed: the same sample, the same margin above the noise, the same smoothing)."""

    def __init__(self, job):
        self.w, self.h, self.fmt, self.shift = job["width"], job["height"], job["pixel_format"], job["shift"]
        self.auto = job["black"] == "auto"
        self.black = 0 if self.auto else job["black"]
        self.period, self.offset = job["black_period"] * job["fps"], job["black_offset"]
        self.sigma, self.noise_free = job["black_sigma"], job["black_noise_free"]
        self.smooth, self.measured, self.tables = -1.0, None, {}

    def gap(self):
        """The next frame does not follow the one before in time: the black level is measured anew."""
        self.smooth, self.measured = -1.0, None

    def _measure(self, pix):
        sample = sorted(pix[::97]) if self.fmt == "Mono8" else np.sort(pix[::97]).tolist()
        m = sample[len(sample) // 2] if sample else 0
        dev = sorted(abs(v - m) for v in sample)
        noise = 1.4826 * dev[len(dev) // 2] if dev else 0.0
        unit = float(1 << self.shift)
        target = m + self.offset + max(0.0, self.sigma * noise / unit - self.noise_free) * unit
        self.smooth = target if self.smooth < 0 else 0.5 * self.smooth + 0.5 * target
        self.black = max(0, round(self.smooth))

    def of(self, k, data):
        """Frame k of the passage (0, 1, ...) as 8-bit gray; self.black is then what was subtracted."""
        pix = data[:self.w * self.h] if self.fmt == "Mono8" else values(data, self.w, self.h, self.fmt)
        if self.auto and (self.measured is None or k - self.measured >= self.period):
            self.measured = k
            self._measure(pix)
        if self.fmt == "Mono8":
            key = (self.black, self.shift)
            if key == (0, 0):
                return bytes(pix)
            t = self.tables.get(key)
            if t is None:
                if len(self.tables) > 64:
                    self.tables.clear()
                t = self.tables[key] = bytes(max(0, v - self.black) >> self.shift for v in range(256))
            return bytes(pix).translate(t)
        v = np.where(pix > self.black, pix - np.uint16(min(self.black, 65535)), 0).astype(np.uint16) >> self.shift
        return np.minimum(v, 255).astype(np.uint8).tobytes()


def sources_of(job):
    """The sources of a job, looked at before anything is started: [(segment, place, count, the rows of its .csv
    for those frames, as bytes)]. CatchupError when a segment is not what the job says: its size, its format, a
    .csv that is not as a driver writes it, frames whose row is not SURELY theirs (events._rows, asked as the keeper
    asks it: a row lost would give every frame after it the row of its neighbour), or frames whose Frame_Index does
    not grow from one to the next over the whole passage."""
    fb, out, last = frame_bytes(job["width"], job["height"], job["pixel_format"]), [], -1
    for path, place, count in job["sources"]:
        try:
            if segz.is_compressed(path):
                r = segz.Reader(path)
                n, closed = r.refresh(), r.complete
                if r.fb != fb or (r.w, r.h, r.fmt) != (job["width"], job["height"], job["pixel_format"]):
                    raise CatchupError("%s: frames of %d x %d %s, not what the job says" % (path, r.w, r.h, r.fmt))
            else:
                size = os.path.getsize(path)
                if size % fb:
                    raise CatchupError("%s: %d bytes are not whole frames of %d bytes: not what the job says" % (path, size, fb))
                n, closed = size // fb, False   # (nothing in a raw file says it was closed)
            rows, _, sure = events._rows(segz.csv_path(path), frames=n, closed=closed)
        except events.EventError as e:
            raise CatchupError(str(e))
        except (OSError, ValueError, segz.SegzError) as e:
            raise CatchupError("%s cannot be read: %s" % (path, e))
        if place + count > min(n, sure):
            raise CatchupError("%s: frames %d to %d asked, it has %d frames, and %d rows that are surely theirs"
                               % (path, place, place + count - 1, n, sure))
        rows = rows[place:place + count]
        if int(rows[0].split(b",")[3]) <= last:
            raise CatchupError("%s: its frames do not come after those of the source before: the frames of a passage are given in order" % path)
        last = int(rows[-1].split(b",")[3])
        out.append((path, place, count, rows))
    return out


def frames_of(job, sources):
    """(frame of the passage, the bytes of the frame, its row) of each frame to give, in order (sources: of
    sources_of). CatchupError when a segment cannot be read any more."""
    fb, k = frame_bytes(job["width"], job["height"], job["pixel_format"]), 0
    for path, place, count, rows in sources:
        try:
            if segz.is_compressed(path):
                r = segz.Reader(path)
                if r.refresh() < place + count or r.fb != fb:
                    raise CatchupError("%s cannot be read: it is not the file it was" % path)
                for i in range(count):
                    yield k, bytes(r.read(place + i)), rows[i].rstrip(b"\r\n").split(b",")
                    k += 1
            else:
                with open(path, "rb") as f:
                    f.seek(place * fb)
                    for i in range(count):
                        data = f.read(fb)
                        if len(data) != fb:
                            raise CatchupError("%s cannot be read: it ends before the frames asked" % path)
                        yield k, data, rows[i].rstrip(b"\r\n").split(b",")
                        k += 1
        except (OSError, segz.SegzError) as e:
            raise CatchupError("%s cannot be read: %s" % (path, e))


def _write_json(path, value):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(value, f)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Stopped(Exception):
    pass


class Passage:
    """One passage: Passage(run folder).run() returns the state it wrote (see the top of this module)."""

    def __init__(self, folder, say=None):
        self.dir, self.say = os.path.abspath(folder), say or (lambda text: None)
        self.stopping, self.child, self.sent, self.parent = False, None, 0, None
        self.taken = 0.0

    def stop(self, *_):
        self.stopping = True

    def _asked(self):
        """Whether the passage is to stop: it was asked to, or the process that started it (parent) is gone."""
        if not self.stopping and self.parent is not None:
            try:
                self.stopping = os.getppid() != self.parent
            except OSError:
                self.stopping = True
        return self.stopping

    def _state(self, state, **more):
        st = dict({"version": VERSION, "state": state, "frames": self.sent, "of": self.total, "pid": os.getpid(),
                   "t": time.time()}, **more)
        _write_json(os.path.join(self.dir, STATE), st)
        return st

    def _send(self, fd, data):
        """Bytes into the FIFO, which never blocks: Stopped when this program is asked to end, CatchupError when
        FMDT is gone or takes nothing for STUCK_S."""
        view = memoryview(data)
        self.taken = time.monotonic()   # (the time it took to read the frame from the disk is not FMDT's)
        while view:
            try:
                n = os.write(fd, view)
                view = view[n:]
                self.taken = time.monotonic()
                continue
            except BlockingIOError:
                pass
            except OSError as e:
                raise CatchupError("FMDT closed its input (%s)" % (e.strerror or e))
            if self._asked():
                raise Stopped()
            if self.child.poll() is not None:
                raise CatchupError("FMDT ended (code %s) before it read every frame" % self.child.returncode)
            if time.monotonic() - self.taken >= STUCK_S:
                raise CatchupError("FMDT took nothing for %d s (stuck)" % STUCK_S)
            select.select([], [fd], [], SLICE_S)

    def _open(self, fifo):
        t0 = time.monotonic()
        while True:
            try:
                return os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as e:
                if e.errno != errno.ENXIO:   # (ENXIO: no reader yet)
                    raise CatchupError("the FIFO of FMDT: %s" % (e.strerror or e))
            if self._asked():
                raise Stopped()
            if self.child.poll() is not None:
                raise CatchupError("FMDT ended (code %s) before it opened its input" % self.child.returncode)
            if time.monotonic() - t0 >= OPEN_S:
                raise CatchupError("FMDT did not open its input within %d s" % OPEN_S)
            time.sleep(0.05)

    def _end_child(self, wait_s):
        """FMDT ends: waited for wait_s, then asked (SIGTERM), then killed. (its exit code, whether it had to be told)"""
        c = self.child
        if c is None:
            return None, False
        t0 = time.monotonic()
        while c.poll() is None and time.monotonic() - t0 < wait_s and not self._asked():
            time.sleep(0.05)
        if c.poll() is not None:
            return c.returncode, False
        c.terminate()
        try:
            c.wait(5)
        except subprocess.TimeoutExpired:
            c.kill()
            c.wait()
        return c.returncode, True

    def run(self):
        self.total = 0
        try:
            host.announce(self.dir)   # (said first, asked second: who marks the folder read only meanwhile sees it)
            closed = host.refusal(self.dir)
            if closed:
                raise CatchupError(closed)
            with open(os.path.join(self.dir, JOB)) as f:
                job = check_job(json.load(f))
            host.announce(job["logs"])
            closed = host.refusal(job["logs"])
            if closed:
                raise CatchupError(closed)
            if os.path.exists(os.path.join(self.dir, STATE)) or os.path.exists(os.path.join(self.dir, INDEX)):
                raise CatchupError("%s holds a passage already: a passage is never done twice in one folder" % self.dir)
            self.total = job["frames"]
            sources = sources_of(job)
            logs = os.path.join(job["logs"], "log")   # (as the night runner: FMDT makes this folder itself)
            if os.path.lexists(logs):
                raise CatchupError("%s exists: the logs of another run" % logs)
            tmp = tempfile.mkdtemp(prefix="meteorlink-catchup-")   # (a FIFO cannot be made on every disk of a night)
        except (OSError, ValueError, TypeError, RecursionError) as e:
            raise CatchupError("the passage cannot start: %s" % e)
        index = os.path.join(self.dir, INDEX)
        try:   # the folder is taken: of two programs started on it, one only goes on
            f = open(index, "xb")
        except OSError as e:   # (a file that is there is the one of the other program: left alone)
            shutil.rmtree(tmp, ignore_errors=True)
            raise CatchupError("%s holds a passage already: a passage is never done twice in one folder" % self.dir
                               if isinstance(e, FileExistsError) else "the passage cannot start: %s" % e)
        try:
            with f:
                f.write(INDEX_HEADER)
        except OSError as e:   # (our own file, just made: nothing is left of a passage that did not start)
            shutil.rmtree(tmp, ignore_errors=True)
            try:
                os.remove(index)
            except OSError:
                pass
            raise CatchupError("the passage cannot start: %s" % e)
        fifo, fd, why, rc, told, fatal = os.path.join(tmp, "frames.fifo"), None, None, None, False, None
        try:
            os.mkfifo(fifo)
            os.makedirs(job["logs"], exist_ok=True)
            cmd = job["fmdt"] + ["--vid-in-dec", "RAW-STREAM", "--vid-in-path", fifo,
                                 "--log-path", logs, "--log-trk-end", "--trk-roi-path", os.path.join(self.dir, "tracks_2_rois.txt")]
            with open(os.path.join(self.dir, "command.txt"), "w") as f:
                f.write(" ".join(shlex.quote(x) for x in cmd) + "\n")
            with open(os.path.join(self.dir, "log_path.txt"), "w") as f:
                f.write(logs + "\n")
            self._state("running")
            self.say("(II) second look: %d frames of launch %s to FMDT" % (self.total, job.get("launch")))
            with open(os.path.join(self.dir, "tracks.txt"), "wb") as out, open(os.path.join(self.dir, "stderr.log"), "wb") as err:
                try:
                    self.child = subprocess.Popen(cmd, stdout=out, stderr=err, stdin=subprocess.DEVNULL)
                except OSError as e:
                    raise CatchupError("FMDT cannot be started: %s" % e)
            fd = self._open(fifo)
            self.taken = time.monotonic()
            self._send(fd, b"FMDTRAW1" + struct.pack("<II", job["width"], job["height"]))
            gray, noted, before = Gray(job), time.monotonic(), None
            with open(os.path.join(self.dir, INDEX), "ab") as idx:
                for k, data, row in frames_of(job, sources):
                    if self._asked():
                        raise Stopped()
                    fi = int(row[3])
                    if before is not None and fi - before > max(1.0, gray.period):   # (a frame the camera dropped is no gap)
                        gray.gap()
                    before = fi
                    self._send(fd, gray.of(k, data))
                    # (a row only for a frame that went whole into the FIFO, as the drivers do)
                    idx.write(b"1,%d,%d,%s,%s,%s,%d\n" % (k, fi, row[1].strip(), row[0].strip(), row[4].strip(), gray.black))
                    idx.flush()
                    self.sent = k + 1
                    if time.monotonic() - noted >= 5:
                        noted = time.monotonic()
                        self._state("running")
        except Stopped:
            why = "stopped before its end"
        except CatchupError as e:
            why = str(e)
        except Exception as e:   # (a disk that is full, anything: FMDT is ended and the state says failed, always)
            why = "%s: %s" % (type(e).__name__, e)
        except BaseException as e:   # (the program is ending: the same, then it ends)
            why, fatal, self.stopping = "stopped before its end", e, True
        finally:
            if fd is not None:
                try:
                    os.close(fd)   # (FMDT sees the end of its input, and writes its tracks)
                except OSError:
                    pass
            rc, told = self._end_child(END_S if why is None else FAIL_S)
            shutil.rmtree(tmp, ignore_errors=True)
        if self.stopping and why is None and (told or rc != 0):
            why = "stopped before its end"
        elif self.stopping and why is not None and not why.startswith("stopped"):
            why = "stopped before its end (%s)" % why   # (who stopped it may have stopped FMDT too: both are said)
        elif why is None and told:
            why = "FMDT did not end within %d s of the end of its input" % END_S
        elif why is None and rc != 0:
            why = "FMDT ended with code %s" % rc
        more = dict({"rc": rc}, **({} if why is None else {"why": why}))
        try:
            st = self._state("ended" if why is None else "failed", **more)
        except OSError as e:   # (the state on the disk still says "running", with a pid that is no more)
            st = dict({"state": "failed", "frames": self.sent, "of": self.total}, **more)
            st["why"] = "%s; its state could not be written (%s)" % (why or "every frame was given", e)
        self.say("(II) second look: %s, %d frames of %d given%s" % (st["state"], self.sent, self.total,
                                                                   "" if st["state"] == "ended" else " (%s)" % st["why"]))
        if fatal is not None:
            raise fatal
        return st


def _aside():
    """This program and the FMDT it starts keep out of the way of the night that records: the idle class of the
    scheduler (next to nothing of a processor something else wants: nice 19 still takes a share), and one processor
    only, the second of those this program may use (the others are left whole to the driver and to the FMDT that
    follows the camera; not the first, where the system does its own work, nor the last, the first one given to a
    camera as its own). Where the system has neither, nothing: the low priority stays."""
    try:
        os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))
    except (AttributeError, OSError):
        pass
    try:
        may = sorted(os.sched_getaffinity(0))
        if len(may) > 1:
            os.sched_setaffinity(0, {may[1]})
    except (AttributeError, OSError):
        pass


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    parent = None
    if len(argv) == 3 and argv[1] == "--with-parent" and argv[2].isdigit():
        parent, argv = int(argv[2]), argv[:1]
    if len(argv) != 1 or argv[0].startswith("-"):
        sys.stderr.write(__doc__.split("\n\n")[0] + "\n\n    python3 tools/catchup.py RUN_FOLDER [--with-parent PID]   (the folder holds job.json)\n")
        return 2
    try:
        os.nice(19)   # beside the recording and the FMDT that follows the camera: only what they leave
    except OSError:
        pass
    _aside()
    p = Passage(argv[0], say=lambda text: print("[%s] %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), text), flush=True))
    p.parent = parent
    signal.signal(signal.SIGTERM, p.stop)
    signal.signal(signal.SIGINT, p.stop)
    try:
        return 0 if p.run()["state"] == "ended" else 1
    except (CatchupError, OSError) as e:
        sys.stderr.write("(EE) %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())
