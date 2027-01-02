#!/usr/bin/env python3
"""The encoder of a night: raw files of frames replaced by checked videos of their high bits.

    python3 tools/encoder.py CAMERA_FOLDER [--launch N] [--every 5] [--once]

THE RAW FILE IS REMOVED once its video was compared with it: the low bits of its pixels are gone for good. Only what a
launch that asked for it recorded is touched, and its record is what says so (launches.py, written by the night runner):

    "codec": {"quality": one of encode.QUALITIES, "speed": one of encode.speeds(quality)}

    mode "meteors"   its events (events/evt_*): convert(). Its segments are the buffer of the keeper, never touched here
    mode "full"      its segments (recording/seg_*), each one once it is closed: convert_segment()

A launch of before, one that asked nothing, one whose record cannot be read: everything stays as it is.

convert() replaces one event, in this order, so that a stop at any moment (the program killed, the power cut, the disk
full) leaves an event that reads back as one of its sheets says, and never the frames of an event in no file:

    1. the event is verified: its raw file read again from the disk is the one its sheet describes (events.verify);
    2. its video is made and compared with it, frame by frame (encode.encode_file, always at the level "compare");
    3. the video is read as the Viewer will read it (vidseg.frames): every frame, by its .csv;
    4. the sheet of the video is written (events.write_video): the sheet of the event and its .csv are not touched;
    5. the video is read again from the disk against its sheet (events.verify_video), and the names are on the disk;
    6. the raw file, which must not have changed since 1, is removed. LAST, and nothing else ever is but what a stop
       of this program left.

convert_segment() does the same with a segment, which has no sheet: its .binz says itself whether it reads right (a CRC-32
per frame), a few of its frames are compared once more as the Viewer reads them (3), and what the video is goes to a line
of recording/encoded.jsonl (encoded.py) in the place of the sheet (4), with what its .csv is: synced there, as the driver
does not do it, and looked at again with the video in 5.

A segment is taken when its launch is PROVEN to have written it (launches.Launches) and it is closed for good: its driver
announced a later one, or is over. The oldest first. One that a power cut left without its end (a .binz without its footer,
a .csv that has not one row per frame) stays raw.

What a stop leaves: a .part (made again), a video without its sheet or its line, or that is not what they say (removed,
once the raw file was read whole, and made again), or a whole video next to its raw file (step 5 again, then 6). A video
without a raw file is never touched.

The program goes on from one file to the next (who starts it says at what priority), one at a time (on four cores one encoding compared frame by
frame takes three, or two with --check-threads 1: two at the same time are not faster, measured). It keeps nothing in
memory that counts: started again, it finds what is left to do in the folder, for every launch that asked. One at a time
for a camera (a lock in events/). A program slower than the camera loses nothing: the raw files wait, take room on the
disk, and it says how late it is. With --launch it ends by itself once that launch is over, the keeper has written its last
event and nothing is left to encode. events/encoder.jsonl says what was done, and events/encoder_state.json where it stands.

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

from meteorlink.recording import encode, encoded, events, host, keeper, launches, layout, segz, vidseg

JOURNAL = "encoder.jsonl"
LOCK = "encoder.lock"
STATE = "encoder_state.json"
ROOM_LEFT = 256 << 20       # a video is started only when the disk keeps that much free next to it, were it as large as its raw file
TRIES = 3                   # an event that could not be encoded is tried that many times by one program
RETRY_S = 60.0              # ... after that long
QUIET_S = 60.0              # the launch is over, nothing to do and no keeper at work for that long: the program ends
STATE_S = 30.0
IDLE_MOST_S = 6 * 3600.0    # nothing to do and no keeper at work for that long, and nobody can say that the launch is over: the program ends too
FIRST_SHARE = 0.25          # of its raw file: what a video of 8 bits is taken for before one was made (0.02 to 0.1 measured on a night sky)
FIRST_SHARES = {(10, False): 0.5, (12, False): 0.5, (10, True): 0.9, (12, True): 1.5}   # ... of (bits, without loss): 0.3, 0.65 to 0.8, 1.3 to 1.4 measured
GROWS_LEFT = 20 * 10 ** 9   # kept free when a video may be larger than its raw file: each one then takes room, a camera may need what is left
WRITTEN_S = 30.0            # a segment that grew since then is being written
SPAN_MOST_S = 4000.0        # no segment lasts longer (an hour, launch.recording_options)
LATE_S = 600.0              # the oldest closed segment waits for that long: said, and again each time that doubles
FPS_MOST = 200.0            # of the times written in a video (no time of the night: the .csv has them); beyond, a reader could not tell its frames apart


class NotNow(Exception):
    """Nothing is wrong with the file: it waits (no room on the disk, a stop)."""


class NoRoom(NotNow):
    """The disk has not the room of the video of this file: a smaller one may still go, and make room."""


def _at(step):
    """Called before each step of convert() and convert_segment() (the tests stop it there)."""


def asked(rec):
    """(quality, speed) when the record of a launch asks for what it keeps in videos (its events, or its segments when it is
    recorded in full), else None."""
    c = rec.get("codec") if isinstance(rec, dict) and rec.get("mode") in (launches.METEORS, launches.FULL) and not rec.get("unreadable") else None
    if not isinstance(c, dict) or not isinstance(c.get("quality"), str) or not isinstance(c.get("speed"), str):
        return None
    return (c["quality"], c["speed"]) if c["quality"] in encode.QUALITIES and c["speed"] in encode.speeds(c["quality"]) else None


def first_share(quality):
    """What the video of a file is taken for, of its size, before one was made."""
    q = encode.QUALITIES[quality]
    return FIRST_SHARES.get((q.bits, q.lossless), FIRST_SHARE)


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
        for px in vidseg.frames(path, info["width"], info["height"], limit=encode._limit(info["frames"], info["quality"])):
            if stop and stop():
                raise encode.Stopped("stopped while %s was read back" % path)
            h.update(px)
    except vidseg.VideoError as e:
        raise events.EventError("its video does not read back: %s" % e)
    if encode.QUALITIES[info["quality"]].lossless and h.hexdigest() != info["pixels_sha256"]:
        raise events.EventError("its video does not read back as its frames")


def _raw_goes(folder, raw, st):
    """The last step: the raw file is removed, unless it is no more the one st describes."""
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
        pass   # (gone all the same; a raw file that comes back after a power cut is what counts again, and goes again)


LEAST = 0.8                 # ageing: a video that takes more than this of its raw file is not worth what it loses


class NotSmaller(Exception):
    """The video of an event would take (nearly) as much room as its raw file, which stays: (bytes of the raw file, of the video)."""


def _no_gain(folder, raw, st, made):
    """Removes a video that makes no room, once the raw file, the one that was verified, is seen to be there still."""
    now = os.lstat(raw)
    if (now.st_mode, now.st_size, now.st_mtime_ns) != (st.st_mode, st.st_size, st.st_mtime_ns):
        raise events.EventError("%s changed while it was encoded: its video stays beside it" % raw)
    for p in made:
        _remove(folder, p)


def convert(folder, name, quality, speed, geometry=None, fps=25.0, threads=1, stop=None, say=None, check_threads=None, smaller=False):
    """Replaces the raw file of an event by its video (see the top of this module). Returns {"raw_bytes", "bytes", ...}, None
    when the event has no raw file any more. EventError or EncodeError: the raw file is still there and is the event. smaller: it is
    done to make room: NotSmaller, the raw file as it was and no video, when the video makes none."""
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
        info = encode.encode_file(raw, quality, speed, check="compare", geometry=geometry, fps=fps, threads=threads, stop=stop, say=say, check_threads=check_threads)
        if smaller and info["bytes"] > LEAST * st.st_size:
            _no_gain(folder, raw, st, [video])
            raise NotSmaller(st.st_size, info["bytes"])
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
    if smaller and info["bytes"] > LEAST * st.st_size:   # (whole, left by a turn that was stopped; the raw file was verified above)
        _no_gain(folder, raw, st, [vsheet, video])
        raise NotSmaller(st.st_size, info["bytes"])
    _at("raw")
    if stop and stop():
        raise encode.Stopped("stopped before the raw file of %s went" % name)
    _raw_goes(folder, raw, st)
    return {"raw_bytes": st.st_size, "bytes": info["bytes"], "frames": info["frames"], "quality": info["quality"], "speed": info["speed"],
            "max_diff": info["check"].get("max_diff"), "again": whole, "seconds": round(time.monotonic() - t0, 1)}


def raw_files(folder, stem):
    """The raw files of a segment that are there: one, or none any more."""
    return [p for p in (os.path.join(folder, stem + x) for x in (segz.EXT, ".bin")) if os.path.lexists(p)]


def _shown(raw, video, source, info):
    """The first, the middle and the last frame of a segment, read in its video as the Viewer does, against its raw file."""
    n, w, h = info["frames"], info["width"], info["height"]
    try:
        if vidseg.probe(video) != {"w": w, "h": h, "frames": n}:
            raise events.EventError("%s does not list the frames of its segment" % video)
        for k in sorted({0, n // 2, n - 1}):
            if source.packed:
                data = segz.read_frame(raw, k)
            else:
                with open(raw, "rb") as f:
                    f.seek(k * source.fb)
                    data = f.read(source.fb)
            top, _ = encode._differ(vidseg.read_frame(video, k, w, h), encode.high_bits(data, w, h, source.fmt, info["bits"]), info["bits"])
            if top > encode.limits(info["quality"])[0]:
                raise events.EventError("%s: frame %d does not read back as the one of its segment" % (video, k))
    except (vidseg.VideoError, segz.SegzError) as e:
        raise events.EventError("the video of a segment does not read back: %s" % e)
    finally:
        vidseg.forget()   # (its blocks are not kept in memory)


def _on_disk(path):
    """{"bytes", "sha256"} of a file, synced then read from the disk; None when it is not there."""
    try:
        size, digest, _ = encode._on_disk(path)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise events.Unreadable("%s cannot be read: %s" % (path, e))
    return {"bytes": size, "sha256": digest}


def _holds(video, line):
    """Whether the video and its .csv, on the disk, are the ones this line of the register describes. Without its .csv,
    whole, no frame of a video can be read: it has to be on the disk too before the raw file goes."""
    if line["video"].get("check", {}).get("level") != "compare" or line.get("csv") is None \
            or _on_disk(video) != {k: line["video"][k] for k in ("bytes", "sha256")}:
        return False
    if _on_disk(segz.csv_path(video)) != line["csv"]:
        raise events.EventError("the .csv of %s is no more the one that was there when it was encoded" % video)
    return True


def convert_segment(folder, stem, quality, speed, launch=None, geometry=None, fps=25.0, threads=encode.THREADS, stop=None, say=None,
                    check_threads=None):
    """Replaces the raw file of a closed segment of recording/ by its video (see the top of this module). Returns what
    convert() does; None when it has no raw file any more. EventError or EncodeError: the raw file is still there."""
    raws = raw_files(folder, stem)
    if not raws:
        return None
    if len(raws) > 1:
        raise events.EventError("%s has two raw files: which one counts is not for this program to say" % stem)
    raw, t0 = raws[0], time.monotonic()
    st = os.lstat(raw)
    if not stat.S_ISREG(st.st_mode) or os.path.islink(folder):
        raise events.EventError("%s: not a plain file of recording/" % stem)
    video, line = os.path.join(folder, stem + encode.EXT), None
    if os.path.lexists(video):
        line = encoded.read(folder).get(stem)
        if line and (line["segment"], line["video"]["source"]["bytes"]) != (os.path.basename(raw), st.st_size):
            line = None
        if line and not _holds(video, line):
            line = None
    whole = line is not None
    if whole:   # (a stop may have come before the line was given to the disk)
        encoded.sync(folder)
        events._sync_dir(folder)
    else:
        if os.path.lexists(video):   # (what a stop left; it goes only once the raw file is known to read whole)
            _at("read the raw file")
            for _ in encode.Source(raw, geometry).pixels():
                if stop and stop():
                    raise encode.Stopped("stopped while %s was read" % raw)
            _remove(folder, video)
        _at("encode")
        info = encode.encode_file(raw, quality, speed, check="compare", geometry=geometry, fps=fps, threads=threads, stop=stop, say=say, check_threads=check_threads)
        try:
            _at("read back")
            _shown(raw, video, encode.Source(raw, geometry), info)
        except (events.EventError, encode.EncodeError):
            _remove(folder, video)
            raise
        _at("register")   # (after the video, whose name is on the disk)
        csv = segz.csv_path(raw)   # (a driver does not sync it: done here)
        line = {"segment": os.path.basename(raw), "launch": launch, "written": keeper.iso(), "csv": _on_disk(csv), "video": info}
        events._rows(csv, info["frames"], True)
        with host.writing(folder):
            events._refuse_read_only(folder)
            encoded.add(folder, line)
        events._sync_dir(folder)
        _at("verify the video")
        if not _holds(video, line):
            raise events.EventError("%s, or its .csv, is not on the disk as it was written" % video)
    info = line["video"]
    _at("raw")
    if stop and stop():
        raise encode.Stopped("stopped before the raw file of %s went" % stem)
    _raw_goes(folder, raw, st)
    return {"raw_bytes": st.st_size, "bytes": info["bytes"], "frames": info["frames"], "quality": info.get("quality"), "speed": info.get("speed"),
            "max_diff": (info.get("check") or {}).get("max_diff"), "again": whole, "seconds": round(time.monotonic() - t0, 1)}


class Encoder:
    """The events and the segments of the folder of a camera that are to be encoded, and what became of them."""

    def __init__(self, folder, say=None, stop=None, threads=1, launch=None, boot=None, check_threads=None):
        self.paths = layout.Paths(folder, layout.LAYOUT)
        self.ev, self.rec, self.threads, self.launch, self.boot = self.paths.events, self.paths.recording, threads, launch, boot
        self.check_threads = check_threads
        self.smaller, self.kept = False, None   # ageing: only a video that makes room; (raw, video) bytes of the last event left raw for that
        self.told_by = launches.Launches(self.paths.acquisition)
        self.say, self.stop = say or (lambda text: None), stop or (lambda: False)
        self.failed = {}   # event or segment -> [tries, when, why]
        self.last_failure = None   # (its name, why) of the last one given up
        self.done, self.raw_bytes, self.bytes, self.busy, self.why = 0, 0, 0, None, None
        self.told, self.notes = [None, 0.0], set()
        self.began = time.time() if launch is not None else 0.0   # what waited before (a night resumed) is not late yet
        self.open = None       # the segment a driver writes now
        self.since = None      # when the oldest segment that waits was closed (its date), None: none waits
        self.span, self.wait_bytes = 0.0, 0   # how long that one was recorded; the size of the raw files of all those that wait
        self.late = None       # how long it may wait before it is said again (None: it was not said)
        self.ended = False     # the program is over: its state file is its last word
        self.past = self._past()   # what the encoders of before did in this folder: [files, bytes of their raw files, bytes of the videos]
        # of the last segment: how many frames per second it took (the checks included), those of the camera, and (its
        # quality, the size of its video over the one of its raw file)
        self.rate, self.fps, self.ratio = None, None, None

    def _past(self):
        out = [0, 0, 0]
        try:
            with open(os.path.join(self.ev, JOURNAL), "rb") as f:
                for line in f:
                    try:
                        x = json.loads(line)
                        if x.get("encoded") is True:
                            out = [out[0] + 1, out[1] + int(x["raw_bytes"]), out[2] + int(x["bytes"])]
                    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                        continue
        except OSError:
            pass
        return out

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
               "bytes": self.bytes, "failed": sum(1 for f in self.failed.values() if f[0] >= TRIES), "why": self.why,
               "since": self.since, "rate": self.rate, "fps": self.fps, "began": self.began,
               # (what a video takes of its raw file: not said while files fail, their raw files stay)
               "share": self.ratio[1] if self.ratio and not self.failed else None, "late_after": self.late_after(),
               "waiting_bytes": self.wait_bytes, "ended": self.ended, "last_failure": self.last_failure,
               "total": {"files": self.past[0] + self.done, "raw_bytes": self.past[1] + self.raw_bytes, "bytes": self.past[2] + self.bytes}}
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
        """([(event or segment, the record of its launch, the next one)], how many of them wait for another try) of what
        has a raw file and whose launch asked for videos: the events, then the segments, by time. OSError when a folder
        cannot be listed."""
        recs = {r["n"]: r for r in launches.read(self.paths.acquisition)}
        try:
            files = set(os.listdir(self.ev))
        except FileNotFoundError:
            files = set()
        names = []
        for f in sorted(files):
            name, ext = os.path.splitext(f)
            m = events.NAME_RE.fullmatch(name) if ext in (segz.EXT, ".bin") else None
            rec = recs.get(int(m.group(2))) if m else None
            if rec is not None and rec.get("mode") == launches.METEORS and asked(rec) and {name + ".csv", name + ".json"} <= files:
                names.append((name, rec))
        names += self._segments(recs)
        out, later, now = [], 0, time.monotonic()
        for name, rec in names:
            bad = self.failed.get(name)
            if bad and bad[0] >= TRIES:
                continue
            if bad and now - bad[1] < RETRY_S:
                later += 1
                continue
            out.append((name, rec, next((recs[n] for n in sorted(recs) if n > rec["n"] and not recs[n].get("unreadable")), None)))
        return out, later

    def _segments(self, recs):
        """[(segment, the record of its launch)]: the closed segments, still raw, of the launches recorded in full that
        asked for videos and are proven to have written them. The oldest first."""
        self.since, self.open, self.span, self.wait_bytes = None, None, 0.0, 0
        if not any(r.get("mode") == launches.FULL and asked(r) for r in recs.values()):
            return []
        try:
            files = set(os.listdir(self.rec))
        except FileNotFoundError:
            return []
        out = []
        for e in self.told_by.refresh().list:
            rec = e["record"]
            if rec.get("mode") != launches.FULL or not asked(rec):
                continue
            if not e["proven"]:
                self.once("launch %d: %s: its segments stay raw" % (e["n"], e["why"]))
                continue
            stems = [x[0] for x in e["segments"]]
            if launches.driver_over(rec, self.boot) is not True:
                self.open = stems[-1] if stems else self.open
                stems = stems[:-1]   # (a driver announces a segment once the one before is closed: the last one is being written)
            out += [(x, rec) for x in stems if x + ".csv" in files and (x + segz.EXT in files or x + ".bin" in files)]
        out.sort(key=lambda x: x[0])   # (their names are their times)
        for stem, _ in out:
            if self.failed.get(stem, (0,))[0] >= TRIES:
                continue
            try:
                st = os.stat(raw_files(self.rec, stem)[0])
            except (OSError, IndexError):
                continue
            self.wait_bytes += st.st_size
            if self.since is None:
                self.since, began = st.st_mtime, keeper.keep._utc(stem[4:])
                self.span = st.st_mtime - began if began is not None and 0 < st.st_mtime - began < SPAN_MOST_S else 0.0   # (else a file copied, a clock put back)
        return out

    def late_after(self):
        """How long the oldest segment may wait before it is late: a segment takes about as long to encode as it lasted, and
        waits meanwhile."""
        return max(LATE_S, 2.0 * self.span)

    def lateness(self, waiting):
        """Says that the oldest segment has waited for long (late_after(), then each time that doubled), and that it is over."""
        wait, after = time.time() - max(self.since, self.began) if self.since is not None else 0.0, self.late_after()
        if wait >= (self.late or after):
            speed = " (%.0f frames/s, the camera gives %.0f)" % (self.rate, self.fps) if self.rate and self.fps else ""
            self.say("LATE: %d segment(s) wait to be encoded, the oldest for %.0f min%s; nothing is lost, the raw files take room on the disk meanwhile"
                     % (waiting, wait / 60, speed))
            self.journal(late_s=round(wait), waiting=waiting, rate=self.rate, fps=self.fps)
            self.late = self.late or after
            while self.late <= wait:
                self.late *= 2
        elif self.late and (self.since is None or wait < after / 2):
            self.late = None
            self.say("no longer late")
            self.journal(late_s=0, waiting=waiting)

    def _form(self, rec, after):
        """((width, height, pixel format) or None, the frames per second to write in the video, those of the camera or None) the
        driver of a launch said."""
        try:
            t0, t1 = keeper._epoch(rec.get("t")), keeper._epoch(after.get("t")) if after else None
            j = keeper.session_of(self.paths, t0, t1) if t0 is not None else None
            geometry = (j["width"], j["height"], j["pixel_format"])
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return None, 25.0, None
        try:
            fps = float(str(j.get("resulting_frame_rate") or 0).split()[0])
        except (ValueError, IndexError):
            fps = 0.0
        return geometry, fps if 1.0 <= fps <= FPS_MOST else 25.0, fps if 0 < fps < 1e5 else None

    def _recorded(self):
        """Whether a segment is being written now. Not while the driver waits for room on the disk: the encoder is then
        what makes some."""
        try:
            return self.open is not None and time.time() - max(os.stat(p).st_mtime for p in raw_files(self.rec, self.open)) < WRITTEN_S
        except (OSError, ValueError):
            return False

    def _room(self, quality, size):
        """The room to ask for the video of a segment whose raw file has this size."""
        share, first = self._share(quality), first_share(quality)
        if self._recorded():   # (the segment being written keeps its room; twice what the last video took, all of it when none was made)
            return size + size * (max(1.0, first) if share is None else max(1.2 * share, min(1.0, 2 * share)))
        # nothing is written: the driver may be waiting for room, which only the encoder can make. A video that does not
        # fit costs nobody anything then: little is asked
        return size * (first if share is None else 1.2 * share)

    def _share(self, quality):
        """The size of the last video of a segment of this quality over the one of its raw file, None when none was made:
        this program's, else the one the register says."""
        if self.ratio is None or self.ratio[0] != quality:
            try:
                v = [x["video"] for x in encoded.read(self.rec).values() if x["video"].get("quality") == quality]
            except OSError:
                v = []
            if not v:
                return None
            self.ratio = (quality, v[-1]["bytes"] / max(1, v[-1]["source"]["bytes"]))
        return self.ratio[1]

    def one(self, name, rec, after, waiting):
        """Encodes one event or one segment. True: done; False: nothing was (it failed: said, tried again later).
        NotNow: it waits."""
        segment = name.startswith("seg_")
        folder, key = (self.rec, "segment") if segment else (self.ev, "event")
        try:
            size = max([os.path.getsize(p) for p in raw_files(folder, name)] or [0])
            free = shutil.disk_usage(folder).free
        except OSError:
            size, free = 0, None
        quality, speed = asked(rec)
        grows = first_share(quality) if self._share(quality) is None else self._share(quality)
        need = self._room(quality, size) if segment else size * max(1.0, 1.2 * grows)
        if free is not None and free < need + (GROWS_LEFT if grows > 1 else ROOM_LEFT):
            raise NoRoom("no room on the disk for the video of %s%s" % ("a segment" if segment else "an event", "" if grows <= 1 else
                         " (larger than its raw file here: %d GB are kept free)" % (GROWS_LEFT / 1e9)))
        geometry, fps, given = self._form(rec, after)
        self.busy = name
        self.publish(waiting)
        tell = lambda *_: self.publish(waiting)
        try:
            if segment:
                got = convert_segment(folder, name, quality, speed, rec["n"], geometry, fps, self.threads, self.stop, tell, self.check_threads)
            else:
                got = convert(folder, name, quality, speed, geometry, fps, self.threads, self.stop, tell, self.check_threads, self.smaller)
            if got is None and raw_files(folder, name):
                raise events.EventError("%s: its raw file is there and is not a file that can be read" % name)
        except encode.Stopped:
            raise NotNow("stopped")
        except NotSmaller as e:
            self.kept = e.args
            self.journal(event=name, not_smaller=True, quality=quality, speed=speed, raw_bytes=e.args[0], bytes=e.args[1])
            self.say("%s: its raw file stays: its video takes %.1f MB, it takes %.1f" % (name, e.args[1] / 1e6, e.args[0] / 1e6))
            return False
        except (events.EventError, encode.EncodeError, OSError) as e:
            if host.refusal(folder) or self.stop():   # (a stop may reach ffmpeg first: it did not fail)
                raise NotNow(str(e))
            bad = self.failed.setdefault(name, [0, 0.0, ""])
            bad[:] = [bad[0] + 1, time.monotonic(), str(e)[:300]]
            if bad[0] >= TRIES:
                self.last_failure = {"name": name, "why": bad[2]}
            self.journal(**{key: name}, failed=bad[2], tries=bad[0])
            self.say("%s: not encoded, its raw file stays%s: %s" % (name, "" if bad[0] < TRIES else " (not tried again by this program)", e))
            return False
        finally:
            self.busy = None
        self.failed.pop(name, None)
        if got is None:   # (it went meanwhile)
            return False
        self.done, self.raw_bytes, self.bytes = self.done + 1, self.raw_bytes + got["raw_bytes"], self.bytes + got["bytes"]
        if segment and not got["again"]:
            self.rate, self.fps = round(got["frames"] / max(got["seconds"], 0.1), 1), given
            self.ratio = (quality, got["bytes"] / max(1, got["raw_bytes"]))
        self.journal(**{key: name}, encoded=True, **got)
        return True


def keeper_works(ev):
    """Whether a keeper holds its lock (it may still write events). None when it cannot be told."""
    return works(ev, keeper.LOCK)


def works(ev, lock):
    """Whether a program holds this lock of events/. None when it cannot be told. The lock is taken for an instant: a
    program that starts at that very moment waits for it, or is started again."""
    import fcntl
    try:
        fd = os.open(os.path.join(ev, lock), os.O_RDONLY)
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
    Exit code: 0 done; 1 stopped, or a file could not be encoded; 2 left to the encoder of a later launch; 3 nothing is
    written in this folder; 4 another encoder works there."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="the folder of a camera (layout 2 or 3)")
    ap.add_argument("--launch", type=int, help="end by itself once this launch is over and what it recorded is encoded (default: never)")
    ap.add_argument("--every", type=float, default=5.0, help="seconds between two looks at the folder (default 5)")
    ap.add_argument("--once", action="store_true", help="what there is to encode now, then end")
    ap.add_argument("--threads", type=int, default=1, help="threads of ffmpeg (default 1)")
    ap.add_argument("--check-threads", type=int, help="threads of ffmpeg when a video is checked (default: as many)")
    ap.add_argument("--with-parent", type=int, metavar="PID", help="end once this program is no more the child of that process")
    ap.add_argument("--boot", help="the boot of the machine, as the night runner notes it (to tell that a driver is over)")
    ap.add_argument("--quiet", type=float, default=QUIET_S, help=argparse.SUPPRESS)
    ap.add_argument("--idle", type=float, default=IDLE_MOST_S, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if not 0 <= a.every < 1e6 or not all(t is None or 1 <= t <= 64 for t in (a.threads, a.check_threads)):
        ap.error("--every: seconds; --threads, --check-threads: 1 to 64")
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
    e = Encoder(os.path.abspath(a.folder), say, stop, a.threads, a.launch, boot, a.check_threads)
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
        e.why, e.ended = why, True
        e.publish(0 if rc == 0 else None, force=True)
        e.journal(encoder="ended", why=why, done=e.done, failed=sum(1 for f in e.failed.values() if f[0] >= TRIES))
        return rc

    def nap(s):
        t = time.monotonic() + s
        while not stop() and time.monotonic() < t:
            end.wait(min(1.0, max(0.05, t - time.monotonic())))

    def launch_over():
        """(the launch of this program is over, a later one lives that asked for videos: it has an encoder of its own).
        Over too: no record, one that cannot be read (nothing of it is encoded), one without a driver."""
        recs = launches.read(e.paths.acquisition)
        mine = next((r for r in recs if r["n"] == a.launch), None)
        gone = mine is None or mine.get("unreadable") or not mine.get("driver") or launches.driver_over(mine, boot) is True
        return bool(gone), any(r["n"] > a.launch and asked(r) and launches.driver_over(r, boot) is not True for r in recs)

    def leaves(name):
        """Between two segments: the encoder of a launch that is over, at a low priority, does not keep the one of the
        launch that records now waiting for the lock."""
        return name.startswith("seg_") and a.launch is not None and a.with_parent is None and launch_over() == (True, True)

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
            todo, later, lack = [], 1, "the folder cannot be listed now (%s)" % err
        e.why = lack
        worked = False
        if lack:
            e.once("%s: the raw files stay as they are" % lack)
        else:
            for i, (name, rec, after) in enumerate(todo):
                if stop():
                    return over(1, "stopped")
                if leaves(name):
                    return over(2, "left to the encoder of a later launch")
                try:
                    worked = e.one(name, rec, after, len(todo) - i + later) or worked
                    if worked and name.startswith("seg_"):   # (the folder is looked at again: how late it is, what was closed meanwhile)
                        break
                except NotNow as err:
                    if stop():
                        return over(1, "stopped")
                    e.why = lack = str(err)
                    e.once("%s: tried again later" % err)
                    if not isinstance(err, NoRoom):
                        break
        left = later + (len(todo) if lack else 0)
        e.lateness(len(todo) + later)
        e.publish(left)
        if a.once and not worked:   # (a last look, when something was done)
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
