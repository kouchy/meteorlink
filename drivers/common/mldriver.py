"""The shared part of the MeteorLink camera drivers written in Python (contract 1: docs/dev/camera-drivers.md).

A camera driver is a separate program that MeteorLink Campaign runs with one command (probe, check, configure,
preview, acquire). Everything that does not depend on the camera is here, so that a driver only says how to find its
cameras, how to apply its settings and how to read one frame:

  - the command line of the contract, its exit codes and its JSON answers;
  - the manifest (driver.toml) and the settings file, checked against it;
  - the files of the night, in the folders of layout 2 (docs/users/night-layout.md): recording/seg_<UTC>.bin (or
    .binz, compressed by meteorlink/recording/segz.py) + .csv, acquisition/session_<UTC>.json and summary_<UTC>.txt,
    config/camera_config*.toml;
  - the status lines and messages that Campaign reads from acquisition.log (written on stderr);
  - the FMDT feed: 8-bit frames on a FIFO in the RAW-STREAM format of FMDT, with fmdt/live/fmdt_index.csv;
  - SIGTERM / SIGINT (clean stop) and SIGUSR1 (close the FIFO so that FMDT can be restarted);
  - FfmpegReader: the frames of an ffmpeg process that writes 8-bit gray rawvideo on its stdout.

A driver gives a Driver object (probe, check, configure, camera) to main():

    import mldriver
    class MyDriver(mldriver.Driver):
        def probe(self, args): return [{"id": "cam0", "model": "Some camera", "serial": ""}]
        def camera(self, cam_id, settings, stop): return MyCamera(cam_id, settings, stop)
    sys.exit(mldriver.main(os.path.join(HERE, "driver.toml"), MyDriver()))

This module never writes outside the --out folder of the command (and the FIFO it is given), and only Mono8 frames
can be sent to FMDT. Standard library only (Python 3.11 or newer: tomllib); compressed segments need meteorlink/recording/segz.py of this
repository and zstd (Python 3.14, or the zstandard package) or the lz4 package.
"""

import argparse
import collections
import datetime as dt
import errno
import json
import os
import queue
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import tomllib

CONTRACT = 1
EXIT_OK, EXIT_REFUSED, EXIT_FAILED = 0, 1, 2
# What the program that records does beyond the files of contract 1, said by itself in the answer of check and in
# session_*.json (docs/dev/camera-drivers.md, "check"). Nothing in Campaign asks for one yet: they are for what it
# may only do with a driver that says more than its files.
#   fmdt_run       FMDT_Session of fmdt_index.csv is the run the night runner announces in <fifo>.run
#   segment_lines  each segment opened is a line of the log, "(II) segment <file> first=<Frame_Index>"
FEATURES = ("fmdt_run", "segment_lines")

CSV_HEADER = "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n"
FMDT_HOLD_S = 300   # after a restart of FMDT, the run announced by the runner (<fifo>.run) is waited for: said once after this long
FIFO_SLICE_S = 0.2    # a full FIFO is waited for in slices of this long
FIFO_STUCK_S = 30     # a reader of the FIFO that took nothing for this long is said stuck, once
FIFO_STOP_S = 2       # when FMDT restarts or the acquisition stops, a reader that took nothing for this long is left
FIFO_STOP_MAX_S = 10  # ...and a slow one gets the frames that wait for it this long at most
FMDT_INDEX_HEADER = "FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black\n"
# bytes per pixel of the pixel formats (PFNC names) a frame driver may write; the readers of MeteorLink read Mono8,
# Mono12p, Mono12 and Mono16
BYTES_PER_PIXEL = {"Mono8": 1.0, "Mono10": 2.0, "Mono10p": 1.25, "Mono12": 2.0, "Mono12p": 1.5, "Mono16": 2.0}
SETTING_TYPES = ("int", "float", "enum", "bool", "string")
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
TIMEOUT = object()   # what Camera.read() gives when no frame came within its timeout
REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")   # the package meteorlink (recording/segz.py) is read from here

# where acquire and preview write, inside --out: the folders of a night, layout 2 (docs/users/night-layout.md)
RECORDING = "recording"                        # seg_<UTC>.bin / .binz + seg_<UTC>.csv
ACQUISITION = "acquisition"                    # session_<UTC>.json, summary_<UTC>.txt (acquisition.log: the launcher)
CONFIG = "config"                              # camera_config.toml, camera_config_applied.toml
FMDT_LIVE = os.path.join("fmdt", "live")       # fmdt_index.csv


class DriverError(Exception):
    """A refusal said to the user: logged as (EE), the command exits with EXIT_REFUSED and writes no segment."""


# ------------------------------------------------------------------------------------------------------------------ #
# Time and log
# ------------------------------------------------------------------------------------------------------------------ #

def fmt_ut(t_ns):
    """'YYYYmmdd_HHMMSS.uuuuuu' (UTC) of a time in ns since 1970: the time of a frame in its .csv and in file names."""
    s, us = divmod(t_ns // 1000, 1_000_000)
    return time.strftime("%Y%m%d_%H%M%S", time.gmtime(s)) + ".%06d" % us


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def parse_until(text):
    """Epoch seconds of 'YYYY-mm-ddTHH:MM:SS' (UTC); DriverError when it is not that."""
    try:
        return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        raise DriverError("--until must be YYYY-mm-ddTHH:MM:SS (UTC): %s" % text) from None


_LOG_LOCK = threading.Lock()


def log(msg):
    """One line of acquisition.log: '[YYYY-mm-ddTHH:MM:SSZ] (II|WW|EE) text', or a status line (see Status)."""
    with _LOG_LOCK:
        try:
            sys.stderr.write("[%s] %s\n" % (iso_now(), msg))
            sys.stderr.flush()
        except OSError as e:
            if not no_room(e):   # (the log is on the disk of the night: full, it must not end the acquisition. What could
                raise            # not be written is kept by sys.stderr, and written with a next line once there is room)


# ------------------------------------------------------------------------------------------------------------------ #
# Manifest and settings
# ------------------------------------------------------------------------------------------------------------------ #

def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_value(spec, v):
    """v as the setting spec wants it (a float setting takes an int too); DriverError when it does not fit."""
    t, name = spec["type"], spec["name"]
    ok = {"bool": isinstance(v, bool), "int": isinstance(v, int) and not isinstance(v, bool), "float": _number(v),
          "enum": isinstance(v, str), "string": isinstance(v, str)}[t]
    if not ok:
        raise DriverError("setting %s: %r is not a%s %s" % (name, v, "n" if t[0] in "aeiou" else "", t))
    if t == "float":
        v = float(v)
        if v != v or v in (float("inf"), float("-inf")):
            raise DriverError("setting %s: %r is not a finite number" % (name, v))
    if t == "enum" and v not in spec["choices"]:
        raise DriverError("setting %s: %r is not one of %s" % (name, v, ", ".join(spec["choices"])))
    if t in ("int", "float"):
        if "min" in spec and v < spec["min"]:
            raise DriverError("setting %s: %g is below its minimum %g" % (name, v, spec["min"]))
        if "max" in spec and v > spec["max"]:
            raise DriverError("setting %s: %g is above its maximum %g" % (name, v, spec["max"]))
    if t == "string" and "pattern" in spec and not re.fullmatch(spec["pattern"], v):
        raise DriverError("setting %s: %r does not match %s" % (name, v, spec["pattern"]))
    return v


def check_manifest(m):
    """The problems of a manifest (a dict read from driver.toml), [] when it follows the contract."""
    p = []
    if m.get("contract") != CONTRACT:
        p.append("contract must be %d" % CONTRACT)
    for k in ("name", "label", "binary", "description"):
        if not isinstance(m.get(k), str) or not m.get(k):
            p.append("%s: a text is needed" % k)
    if isinstance(m.get("name"), str) and not NAME_RE.match(m["name"]):
        p.append("name: lower case letters, digits, - and _ only")
    if not isinstance(m.get("platforms"), list) or not m.get("platforms"):
        p.append("platforms: a list of sys.platform values (linux, darwin, win32)")
    if m.get("kind") != "frames":
        p.append("kind: only 'frames' is defined by contract 1")
    if not isinstance(m.get("simulated"), bool):
        p.append("simulated: true or false")
    if not isinstance(m.get("fmdt"), bool):
        p.append("fmdt: true (the driver feeds FMDT with --fmdt-fifo) or false (not yet: capture only)")
    pf = m.get("pixel_formats")
    if not isinstance(pf, list) or not pf or any(f not in BYTES_PER_PIXEL for f in pf):
        p.append("pixel_formats: a list of %s" % ", ".join(BYTES_PER_PIXEL))
    codecs = m.get("codecs")
    if not isinstance(codecs, list) or "none" not in codecs or any(c not in ("none", "zstd", "lz4") for c in codecs):
        p.append("codecs: a list of none, zstd, lz4 that holds none")
    if "ram_mb" in m and (not isinstance(m["ram_mb"], int) or isinstance(m["ram_mb"], bool) or not 16 <= m["ram_mb"] <= 1048576):
        p.append("ram_mb: the frame pool of a night without --ram-mb, in MB (16 to 1048576)")
    if not isinstance(m.get("reset", False), bool):
        p.append("reset: true (configure --reset puts the camera controls back to their defaults) or false")
    if not isinstance(m.get("dedicated_core", False), bool):
        p.append("dedicated_core: true (its thread that takes the frames goes to METEORLINK_DEDICATED_CPUS) or false")
    if not isinstance(m.get("needs", []), list) or not all(isinstance(x, str) for x in m.get("needs", [])):
        p.append("needs: a list of program names")
    fr = m.get("frame")
    if not isinstance(fr, dict) or fr.get("size") not in ("settings", "camera", "input"):
        p.append("frame.size: settings, camera or input")
    else:
        for k in ("min", "max"):
            v = fr.get(k)
            if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, int) and x > 0 for x in v)):
                p.append("frame.%s: [width, height]" % k)
    for r in m.get("rates", []):
        try:
            need = r["width"] * r["height"] * BYTES_PER_PIXEL[r["pixel_format"]] * r["fps"] * 3600 / 1e9
            if abs(need - r["gb_per_hour"]) > max(0.1, 0.01 * need):
                p.append("rates: %s %dx%d at %g fps is %.1f GB/h, not %g"
                         % (r["pixel_format"], r["width"], r["height"], r["fps"], need, r["gb_per_hour"]))
        except (KeyError, TypeError):
            p.append("rates: each needs pixel_format, width, height, fps, gb_per_hour")
    if not m.get("rates"):
        p.append("rates: at least one")
    names = set()
    for s in m.get("settings", []):
        n = s.get("name")
        if not isinstance(n, str) or not NAME_RE.match(n) or n in names:
            p.append("settings: bad or repeated name %r" % n)
            continue
        names.add(n)
        if s.get("type") not in SETTING_TYPES:
            p.append("setting %s: type must be one of %s" % (n, ", ".join(SETTING_TYPES)))
            continue
        for k in ("label", "help"):
            if not isinstance(s.get(k), str) or not s.get(k):
                p.append("setting %s: %s needed" % (n, k))
        if s.get("applies") not in ("camera", "start"):
            p.append("setting %s: applies must be camera (configure sets it in the camera) or start (read when "
                     "frames start)" % n)
        if "files" in s and not (s["type"] == "string" and isinstance(s["files"], list) and s["files"] and
                                 all(isinstance(x, str) and x and not x.startswith("/") and ".." not in x.split("/")
                                     and os.path.splitext(x)[1] for x in s["files"])):
            p.append("setting %s: files is a list of file name patterns (*.ext, or folder/*.ext in the folder of the "
                     "driver) of a string setting" % n)
        if s["type"] == "enum" and not (isinstance(s.get("choices"), list) and s["choices"]):
            p.append("setting %s: choices needed" % n)
            continue
        if "default" not in s:
            p.append("setting %s: default needed" % n)
            continue
        try:
            check_value(s, s["default"])
        except DriverError as e:
            p.append("default of %s" % e)
    if "pixel_format" not in names:
        p.append("settings: a pixel_format setting is needed")
    sf = m.get("save_file")
    if sf is not None and not any(s.get("name") == sf and s.get("type") == "string" and s.get("files") for s in m.get("settings", [])):
        p.append("save_file: the name of a string setting that has files (configure --save writes such a file)")
    cnames = set()
    for c in m.get("checks", []):
        if not isinstance(c.get("name"), str) or c.get("name") in cnames:
            p.append("checks: bad or repeated name %r" % c.get("name"))
        cnames.add(c.get("name"))
        if c.get("level") not in ("error", "warn"):
            p.append("check %s: level is error or warn (what a failure means)" % c.get("name"))
        if not isinstance(c.get("what"), str) or not c.get("what"):
            p.append("check %s: what is needed" % c.get("name"))
    return p


def load_manifest(path):
    try:
        with open(path, "rb") as f:
            m = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise DriverError("cannot read the manifest %s: %s" % (path, e)) from None
    problems = check_manifest(m)
    if problems:
        raise DriverError("manifest %s: %s" % (path, "; ".join(problems)))
    return m


def read_settings(path, manifest):
    """Every setting of the manifest: from the settings file (TOML, one key per setting) or its default. Refuses a
    name the manifest does not declare, a wrong type, a value out of range."""
    specs = {s["name"]: s for s in manifest["settings"]}
    vals = {n: s["default"] for n, s in specs.items()}
    if not path:
        return vals
    try:
        with open(path, "rb") as f:
            given = tomllib.load(f)
    except OSError as e:
        raise DriverError("cannot read the settings file %s: %s" % (path, e.strerror)) from None
    except tomllib.TOMLDecodeError as e:
        raise DriverError("settings file %s: %s" % (path, e)) from None
    for k, v in given.items():
        if k not in specs:
            raise DriverError("unknown setting %r (this driver knows: %s)" % (k, ", ".join(sorted(specs))))
        vals[k] = check_value(specs[k], v)
    return vals


def toml_text(values, comment=None):
    """A flat TOML table of str / int / float / bool values (what a settings file holds)."""
    lines = ["# %s" % comment] if comment else []
    for k, v in values.items():
        if isinstance(v, bool):
            v = "true" if v else "false"
        elif isinstance(v, (int, float)):
            v = repr(v)
        else:
            v = json.dumps(str(v), ensure_ascii=False)   # a JSON string is a TOML basic string
        lines.append("%s = %s" % (k, v))
    return "\n".join(lines) + "\n"


def write_atomic(path, text):
    """Written to a hidden temporary file, then renamed: a reader never sees half a file."""
    tmp = os.path.join(os.path.dirname(path), ".%s.tmp" % os.path.basename(path))
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


# ------------------------------------------------------------------------------------------------------------------ #
# What a driver implements
# ------------------------------------------------------------------------------------------------------------------ #

class Camera:
    """One opened camera, as acquire and preview use it. open() is called once, then again after a lost camera.

    Attributes a driver sets: model, serial (written in session_*.json), simulated, timestamp_source and
    tick_hz (what Camera_Timestamp counts), input_over (True when read() gave None because the input is over, as a
    demo playlist without loop, not because the camera was lost), error (why the camera was lost)."""

    model, serial, simulated = "", "", False
    timestamp_source, tick_hz = "host-monotonic", 1_000_000_000
    input_over, error = False, None
    public_id = None   # the id written in session_*.json, when the id given is a path outside the night (a playlist)

    def open(self):
        """Open the camera, apply its settings. Returns {width, height, pixel_format, fps}; DriverError when it
        cannot."""
        raise NotImplementedError

    def read(self, timeout):
        """(frame bytes, camera timestamp or None, block id or None[, UTC in ns]); None at the end; TIMEOUT when no
        frame came within timeout seconds. None camera timestamp: the host monotonic clock in ns is written; None
        block id: the index of the frame. The UTC, when given, is the time of the frame (a camera that knows when it
        took it); else the time the frame was read."""
        raise NotImplementedError

    def applied(self):
        """The settings in use, as the camera took them: written in camera_config_applied.toml."""
        return {}

    def describe(self):
        """The text after '(II) camera settings: ' in acquisition.log."""
        return ""

    def close(self):
        pass


class Driver:
    """The commands of a driver. probe() and camera() are needed; check() and configure() have defaults."""

    def probe(self, args):
        """[{id, model, serial, ...}]: the cameras this driver sees now."""
        raise NotImplementedError

    def check(self, args, settings):
        """{check name of the manifest: (passed, detail)}."""
        return {}

    def configure(self, cam_id, settings):
        """Apply the settings of 'applies = camera' to the camera and change nothing else; returns what the camera
        took. Default: nothing to set (a camera without controls)."""
        return {}

    def reset(self, cam_id):
        """configure --reset (a manifest with reset = true): put the controls of the camera back to their defaults
        (those the camera gives), before the settings are applied; returns {control: value} as read back."""
        raise DriverError("this driver has no reset")

    def save(self, cam_id, settings, path):
        """configure --save PATH (a manifest with save_file): apply the settings as configure does, then write what
        the camera took into PATH, a file of the setting save_file names; returns what configure returns."""
        raise DriverError("this driver writes no file of settings")

    def camera(self, cam_id, settings, stop):
        """A Camera for acquire and preview; stop is a threading.Event set when the command must end."""
        raise NotImplementedError

    def codecs(self, manifest):
        """The codecs of the manifest this machine can write now. Default: those of meteorlink/recording/segz.py (this library)."""
        return available_codecs(manifest)

    def features(self, manifest):
        """What the program that records does beyond the files (FEATURES), as check says it. Default: what acquire()
        of this library does, and nothing for a driver whose own program records (it gives its own acquire()): that
        driver asks its program, since nothing else knows what the program built on this machine does."""
        return list(FEATURES) if type(self).acquire is Driver.acquire else []

    def acquire(self, args, manifest, preview):
        """acquire and preview. Default: the frames of camera(), written by this library. A driver whose own program
        records (basler_acquire) runs it here instead."""
        return acquire(args, manifest, self, preview)


# ------------------------------------------------------------------------------------------------------------------ #
# ffmpeg as a frame source
# ------------------------------------------------------------------------------------------------------------------ #

class FfmpegReader:
    """The frames of an ffmpeg process that writes rawvideo (8-bit gray) on its stdout, frame_bytes each. Its stderr
    goes to the log as (WW) lines; the last ones are kept to say why it ended."""

    def __init__(self, cmd, frame_bytes):
        self.cmd, self.fb = cmd, frame_bytes
        self.tail = collections.deque(maxlen=5)
        self.buf = bytearray()
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, start_new_session=True)
        except OSError as e:
            raise DriverError("cannot run %s: %s" % (cmd[0], e.strerror)) from None
        self.fd = self.proc.stdout.fileno()
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self):
        for raw in self.proc.stderr:
            line = raw.decode(errors="replace").rstrip()
            if line:
                self.tail.append(line)
                log("(WW) ffmpeg: %s" % line[:300])

    def read(self, timeout):
        """One frame (bytes), None at the end of the stream, TIMEOUT when none came within timeout seconds."""
        end = time.monotonic() + timeout
        while len(self.buf) < self.fb:
            left = end - time.monotonic()
            if left <= 0:
                return TIMEOUT
            r, _, _ = select.select([self.fd], [], [], left)
            if not r:
                return TIMEOUT
            chunk = os.read(self.fd, max(self.fb - len(self.buf), 1 << 16))
            if not chunk:
                return None
            self.buf += chunk
        data = bytes(self.buf[:self.fb])
        del self.buf[:self.fb]
        return data

    def why(self):
        """Why the stream ended: the exit status and the last lines of ffmpeg."""
        rc = self.proc.wait(timeout=5) if self.proc.poll() is None else self.proc.returncode
        return "ffmpeg ended (exit %s)%s" % (rc, ": " + " / ".join(self.tail) if self.tail else "")

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.proc.stdout.close()


def ffprobe_video(args):
    """{width, height, fps, frames} of the first video stream ffprobe finds with these input arguments (frames: None
    when ffprobe does not know). DriverError when ffprobe fails."""
    cmd = [os.environ.get("FFPROBE", "ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
           "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames", "-of", "json"] + args
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise DriverError("ffprobe failed: %s" % e) from None
    try:
        s = json.loads(r.stdout)["streams"][0]
    except (ValueError, KeyError, IndexError):
        raise DriverError("ffprobe could not read %s: %s" % (args[-1], (r.stderr or "no video stream").strip()[-300:]))
    fps = 0.0
    for k in ("avg_frame_rate", "r_frame_rate"):
        num, _, den = str(s.get(k, "0/0")).partition("/")
        try:
            fps = float(num) / float(den or 1)
        except (ValueError, ZeroDivisionError):
            continue
        if fps > 0:
            break
    n = s.get("nb_frames")
    return {"width": int(s["width"]), "height": int(s["height"]), "fps": fps,
            "frames": int(n) if str(n).isdigit() else None}


def ffmpeg_bin():
    return os.environ.get("FFMPEG", "ffmpeg")


# ------------------------------------------------------------------------------------------------------------------ #
# Compressed segments (.binz): the writer of meteorlink/recording/segz.py
# ------------------------------------------------------------------------------------------------------------------ #

def segz_module():
    """meteorlink.recording.segz of this repository, None when the driver runs without it."""
    if REPO not in sys.path:
        sys.path.append(REPO)
    try:
        from meteorlink.recording import segz
    except ImportError:
        return None
    return segz


def available_codecs(manifest):
    """The codecs of the manifest this machine can write now: 'none', and 'zstd' / 'lz4' when meteorlink/recording/segz.py and their
    library are there."""
    segz = segz_module()
    return [c for c in manifest["codecs"] if c == "none" or (segz and segz.codec_available(c)[0])]


# ------------------------------------------------------------------------------------------------------------------ #
# Acquisition: segments, session, status, FMDT
# ------------------------------------------------------------------------------------------------------------------ #

class Frame:
    __slots__ = ("data", "index", "block_id", "ut_ns", "mono", "cam_ts")

    def __init__(self, data, index, block_id, ut_ns, mono, cam_ts):
        self.data, self.index, self.block_id, self.ut_ns, self.mono, self.cam_ts = (
            data, index, block_id, ut_ns, mono, cam_ts)


class Stats:
    def __init__(self):
        self.grabbed = self.gaps = self.errors = self.overflow = self.written = self.skipped = 0
        self.reconnects = self.bytes_written = self.bytes_raw = 0
        self.raw_enabled = True
        self.raw_paused = False   # no segment is written for now: the disk is full; it starts again when it has room
        self.fmdt_connected = False
        self.fmdt_sent = self.fmdt_dropped = self.fmdt_offline = 0
        self.fmdt_black = 0
        self.fmdt_noise = None   # auto black: the noise of the background (robust std, raw units)


def free_gb(path):
    try:
        return shutil.disk_usage(path).free / 1e9
    except OSError:
        return -1.0


def no_room(e):
    """Whether an error of a write says that the disk is full (or the quota reached): the recording pauses then, and
    starts again when there is room. Any other error stops it."""
    for x in (e, e.__cause__, e.__context__):   # (the writer of a compressed segment wraps the error of the disk)
        if isinstance(x, OSError) and x.errno in (errno.ENOSPC, errno.EDQUOT):
            return True
    return False


class RawFile:
    """seg_<UTC>.bin: the frames as they came, back to back."""

    ext = ".bin"

    def __init__(self, path):
        self.f = open(path, "xb", buffering=0)

    def write(self, data):
        view = memoryview(data)
        while view:
            view = view[self.f.write(view):]
        return len(data)

    def close(self, ok=True):
        try:
            os.fsync(self.f.fileno())
            if hasattr(os, "posix_fadvise"):   # do not fill the page cache with the whole night
                os.posix_fadvise(self.f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        except OSError:
            pass
        self.f.close()


class ZFile:
    """seg_<UTC>.binz: every frame compressed on its own (docs/segment-format.md), by the writer of meteorlink/recording/segz.py. Mono8 is
    written with the identity transform: no pass of Python over the pixels, the codec does all the work."""

    ext = ".binz"

    def __init__(self, path, geo, codec, level):
        self.segz = segz = segz_module()
        tr = "identity" if geo["pixel_format"] == "Mono8" else None
        self.w = segz.Writer(path, geo["width"], geo["height"], geo["pixel_format"], geo["frame_bytes"], codec=codec,
                             level=level, transform=tr)

    def write(self, data):
        return self.segz.RECORD.size + self.w.write(data)

    def close(self, ok=True):
        f = self.w.f
        try:
            if f and ok:
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            pass
        self.w.close(finish=ok)   # after a failed write: no index, the file says by itself that it is not complete


class SegmentWriter(threading.Thread):
    """Writes the frames of its queue into recording/seg_<UTC>.bin (or .binz) + seg_<UTC>.csv, a new segment every
    segment_s seconds of frames. keep > 0 (preview): only the newest keep segments are left on the disk.

    The guard of the disk: no segment is opened with less than min_free_gb free, and a write the disk refuses for
    want of room closes the segment. The recording is then PAUSED, not stopped: the free space is asked again every
    FREE_CHECK_S, and a new segment is opened once there is min_free_gb plus a margin (resume_gb), so that it does not
    start and pause in turns. Any other error of the disk stops the recording until the end of the launch."""

    FREE_CHECK_S = 10.0

    def __init__(self, out, segment_s, min_free_gb, stats, pool, geo, codec="none", level=1, keep=0, lines=True):
        super().__init__(daemon=True)
        self.out, self.segment_s, self.min_free, self.stats, self.keep = out, segment_s, min_free_gb, stats, keep
        self.lines = lines   # each segment opened is a line of the log (not those of a preview)
        self.folder = os.path.join(out, RECORDING)
        self.geo, self.codec, self.level = geo, codec, level
        self.q = queue.Queue(maxsize=pool)
        self.pool = pool
        self.made = []   # the segments this writer created, oldest first (only these may be pruned)

    def put(self, frame):
        try:
            self.q.put_nowait(frame)
            return True
        except queue.Full:
            return False

    def _open(self, name):
        if self.codec == "none":
            return RawFile(name + RawFile.ext)
        return ZFile(name + ZFile.ext, self.geo, self.codec, self.level)

    def run(self):
        seg = csv = None
        name, seg_start = None, None

        def close(ok=True):
            # each one by itself, and never an error out of here: on a full disk a close fails too (what was not
            # written yet is tried again), and this thread must live to start again when there is room
            for f, args in ((seg, (ok,)), (csv, ())):
                if f:
                    try:
                        f.close(*args)
                    except Exception as e:   # noqa: BLE001
                        log("(EE) %s is not closed whole: %s" % (name, getattr(e, "strerror", None) or e))

        def whole(size):
            """After a write that failed: a segment that is not compressed is cut back to its frames that have a row
            (a part of a frame, or a frame without its row, would make the whole segment unreadable by its .csv)."""
            if self.codec == "none" and name:
                try:
                    os.truncate(name + RawFile.ext, seg_n * size)
                except OSError:
                    pass

        def stop_raw(msg):
            log(msg)
            self.stats.raw_enabled = False
            self.stats.skipped += 1

        resume_gb = self.min_free + max(1.0, 0.1 * self.min_free)
        check, seg_n = 0.0, 0

        def pause(fg, mono):
            nonlocal check
            log("(EE) only %.1f GB free on the output disk: RAW RECORDING PAUSED (FMDT feed continues); it starts again "
                "once %.1f GB are free" % (max(fg, 0.0), resume_gb))
            self.stats.raw_paused = True
            self.stats.skipped += 1
            check = mono + self.FREE_CHECK_S

        while True:
            fr = self.q.get()
            if fr is None:
                break
            if not self.stats.raw_enabled:
                self.stats.skipped += 1
                continue
            if self.stats.raw_paused:
                fg = free_gb(self.out) if fr.mono >= check else None
                if fg is None or 0 <= fg < resume_gb:   # (a disk that cannot tell its room is tried: the write will say)
                    if fg is not None:
                        check = fr.mono + self.FREE_CHECK_S
                    self.stats.skipped += 1
                    continue
                log("(II) %s on the output disk: raw recording starts again" % ("%.1f GB free" % fg if fg >= 0 else "free space not told"))
                self.stats.raw_paused = False
            if seg is None or fr.mono - seg_start >= self.segment_s:
                close()
                seg = csv = None
                fg = free_gb(self.out)
                if 0 <= fg < self.min_free:
                    pause(fg, fr.mono)
                    continue
                name = os.path.join(self.folder, "seg_" + fmt_ut(fr.ut_ns))
                try:
                    seg = self._open(name)
                    csv = open(name + ".csv", "x", buffering=1)
                    csv.write(CSV_HEADER)
                except Exception as e:   # OSError, or SegzError of the writer
                    close(False)
                    seg = csv = None
                    if no_room(e):
                        for ext in (RawFile.ext, ZFile.ext, ".csv"):   # (they hold no frame, and were not announced)
                            try:
                                os.remove(name + ext)
                            except OSError:
                                pass
                        pause(free_gb(self.out), fr.mono)
                        continue
                    stop_raw("(EE) cannot create segment %s: %s -> RAW RECORDING STOPPED" % (name, getattr(e, "strerror", None) or e))
                    continue
                seg_start, seg_n = fr.mono, 0
                self.made.append(name)
                self._prune()
                if self.lines:   # the segment opened, once the one before is closed: one line, written at once
                    log("(II) segment %s first=%d" % (os.path.basename(name) + seg.ext, fr.index))
            try:
                self.stats.bytes_written += seg.write(fr.data)
                self.stats.bytes_raw += len(fr.data)
                csv.write("%s,%d,OK,%d,%d\n" % (fmt_ut(fr.ut_ns), fr.block_id, fr.index, fr.cam_ts))
                self.stats.written += 1
                seg_n += 1
            except Exception as e:
                close(False)
                whole(len(fr.data))
                seg = csv = None
                if no_room(e):   # the disk filled up under this segment (another program writes on it too)
                    log("(EE) no room left for %s: its last frame is not written" % name)
                    pause(free_gb(self.out), fr.mono)
                    continue
                stop_raw("(EE) write error on %s: %s -> RAW RECORDING STOPPED (FMDT feed continues)"
                         % (name, getattr(e, "strerror", None) or e))
        close()

    def _prune(self):
        while self.keep and len(self.made) > self.keep:
            old = self.made.pop(0)
            for ext in (RawFile.ext, ZFile.ext, ".csv"):
                try:
                    os.remove(old + ext)
                except OSError:
                    pass


class FmdtFeed(threading.Thread):
    """8-bit frames to FMDT through a FIFO, in the RAW-STREAM format of FMDT: a 16-byte header ('FMDTRAW1', width,
    height as u32 little endian), then width * height bytes per frame. Never slows the recording: when FMDT is too
    slow, or stops reading without ending, the oldest waiting frames are dropped; when it is gone, the feed waits for
    a new reader. Each frame sent is a row of fmdt_index.csv (FMDT frame -> acquired frame)."""

    def __init__(self, fifo, out, width, height, pixel_format, shift, black, black_period, backlog, stats, restart,
                 black_offset=0, black_sigma=2.0, black_noise_free=8.0):
        super().__init__(daemon=True)
        if pixel_format != "Mono8":
            raise DriverError("the FMDT feed of this driver library takes Mono8 frames only (got %s)" % pixel_format)
        self.fifo, self.w, self.h, self.stats, self.restart = fifo, width, height, stats, restart
        self.shift = 0 if shift < 0 else shift
        self.auto = black == "auto"
        self.black = 0 if self.auto else int(black)
        self.period, self.backlog = black_period, backlog
        self.offset, self.sigma, self.noise_free = black_offset, black_sigma, black_noise_free
        self.q = collections.deque()
        self.cv = threading.Condition()
        self.closed = False
        self.taken, self.stuck, self.stop_seen = 0.0, False, None   # of _send(): when the reader last took bytes
        self.idx_path = os.path.join(out, FMDT_LIVE, "fmdt_index.csv")
        self.tables = {}
        stats.fmdt_black = self.black

    def put(self, frame):
        with self.cv:
            self.q.append(frame)
            while len(self.q) > self.backlog:
                self.q.popleft()
                self.stats.fmdt_dropped += 1
            self.cv.notify()

    def close(self):
        with self.cv:
            self.closed = True
            self.cv.notify()

    def qsize(self):
        return len(self.q)

    def _gray(self, data):
        key = (self.black, self.shift)
        t = self.tables.get(key)
        if t is None:
            t = self.tables[key] = bytes(max(0, v - self.black) >> self.shift for v in range(256))
        return data if key == (0, 0) else data.translate(t)

    def _measure(self, data, smooth):
        """The sky background (median of a sample of the frame), plus --fmdt-black-offset, plus an adaptive margin
        above the noise: max(0, sigma * noise - noise_free) gray8 levels, noise = 1.4826 MAD (as basler_acquire)."""
        sample = sorted(data[::97])
        m = sample[len(sample) // 2] if sample else 0
        dev = sorted(abs(v - m) for v in sample)
        noise = 1.4826 * dev[len(dev) // 2] if dev else 0.0
        unit = float(1 << self.shift)
        margin = max(0.0, self.sigma * noise / unit - self.noise_free) * unit
        self.stats.fmdt_noise = noise   # raw units, as basler_acquire prints it
        target = m + self.offset + margin
        smooth = target if smooth < 0 else 0.5 * smooth + 0.5 * target
        self.black = max(0, round(smooth))
        self.stats.fmdt_black = self.black
        return smooth

    def announced(self):
        """The run of FMDT the night runner announces in <fifo>.run just before it starts it (a whole number, from
        1), None when nothing announces one: a driver started by hand, a runner of before."""
        try:
            with open(self.fifo + ".run") as f:
                v = int(f.read(32).strip() or 0)
            return v if v > 0 else None
        except (OSError, ValueError):
            return None

    def _send(self, fd, data):
        """Bytes into the FIFO, which stays non-blocking: a reader that stops reading without ending (FMDT stuck) holds
        neither this thread, nor a restart of FMDT, nor the end of the acquisition. While the FIFO is full the wait is
        cut in slices. True: all written. False: given up on a reader that takes nothing (a restart is asked, or the
        acquisition stops); part of a frame may be in the FIFO, which must be closed. OSError: the reader is gone."""
        view = memoryview(data)
        while view:
            try:
                view = view[os.write(fd, view):]
            except BlockingIOError:
                pass
            else:
                self.taken = time.monotonic()
                if self.stuck:
                    self.stuck = False
                    log("(II) FMDT takes frames again")
                continue
            select.select([], [fd], [], FIFO_SLICE_S)
            now = time.monotonic()
            # a restart of FMDT is asked: a reader that still takes bytes gets this frame to its end, as always (FMDT
            # ends on a whole frame, and no frame is counted as dropped); one that takes nothing is not waited for
            if self.restart.is_set() and now - self.taken >= FIFO_STOP_S:
                return False
            if self.closed:   # the acquisition stops: FMDT gets the frames that wait, not for long
                if self.stop_seen is None:
                    self.stop_seen = now
                if now - self.taken >= FIFO_STOP_S or now - self.stop_seen >= FIFO_STOP_MAX_S:
                    return False
            if not self.stuck and now - self.taken >= FIFO_STUCK_S:
                self.stuck = True
                log("(WW) FMDT has taken no frame for %d s (stuck?): its frames are dropped, the recording goes on"
                    % FIFO_STUCK_S)
        return True

    def run(self):
        fd, session, n = -1, 0, 0
        next_try, last_black, smooth = 0.0, -1e9, -1.0
        held, hold_said = 0, 0.0   # after a restart: the session that was closed, and when to say its successor is late
        os.makedirs(os.path.dirname(self.idx_path), exist_ok=True)
        idx = open(self.idx_path, "a", buffering=1)
        idx.write(FMDT_INDEX_HEADER)   # at every start: the header separates the starts (their sessions count from 1)

        def restart_asked():
            """The FIFO was just closed for a restart of FMDT: when it may be opened again."""
            nonlocal held, hold_said, next_try
            log("(II) FMDT restart requested (SIGUSR1): FIFO closed, waiting for a new reader")
            # the old FMDT still holds the FIFO until it exits: reopening now would give it the new stream.
            # The runner announces the next run once the old one has ended: waited for, whatever the time
            # FMDT takes to end. Without a runner that announces, a fixed wait as before
            if self.announced() is None:
                next_try = time.monotonic() + 1.5
            else:
                held, hold_said, next_try = session, time.monotonic() + FMDT_HOLD_S, 0.0

        while True:
            with self.cv:
                while not self.q and not self.closed:
                    self.cv.wait(0.5)
                if not self.q and self.closed:
                    break
                fr = self.q.popleft()
            if self.restart.is_set():
                self.restart.clear()
                if fd >= 0:
                    os.close(fd)
                    fd = -1
                    self.stats.fmdt_connected = False
                    restart_asked()
            # (not while the acquisition stops: what is left of the queue is for nobody)
            if fd < 0 and not self.closed and time.monotonic() >= next_try:
                run = self.announced()
                # never the FIFO again while the run that ends is the one announced, however long: its reader may still
                # hold it, and a session given to it would shift every session after it. The runner ends an FMDT that
                # does not end; without the file any more (the runner could not write it), as before
                wait = bool(held) and run is not None and run <= held
                if wait and hold_said and time.monotonic() >= hold_said:
                    hold_said = 0.0
                    log("(II) no new FMDT run announced %d s after the restart (FMDT stopped, or slow to end): still waited for" % FMDT_HOLD_S)
                if wait:
                    next_try = time.monotonic() + 0.1   # the run that ends is still the one announced
                else:
                    held, next_try = 0, time.monotonic() + 0.5
                try:
                    if wait:
                        raise OSError(errno.ENXIO, "the next run of FMDT is not announced yet")
                    fd = os.open(self.fifo, os.O_WRONLY | os.O_NONBLOCK)   # ENXIO while no reader is there
                    self.taken, self.stuck = time.monotonic(), False
                    if not self._send(fd, struct.pack("<8sII", b"FMDTRAW1", self.w, self.h)):
                        # 16 bytes only wait in a FIFO that is full: the reader of before still holds it, stuck. A
                        # restart, or the end, was asked meanwhile
                        if self.restart.is_set():
                            self.restart.clear()
                            restart_asked()
                        raise OSError(errno.EPIPE, "given up")
                    # the session is the run of FMDT when the runner tells it: the Viewer places the tracks of run N
                    # with the frames of session N, also after a run that ended before it read anything. Read again
                    # now: the reader that just took the FIFO was announced before it started
                    run = self.announced()
                    session, n = run if run is not None and run > session else session + 1, 0
                    self.stats.fmdt_connected = True
                    log("(II) FMDT connected on %s (session %d)" % (self.fifo, session))
                except OSError as e:
                    if fd >= 0:
                        os.close(fd)
                    fd = -1
                    if e.errno not in (errno.ENXIO, errno.ENOENT, errno.EPIPE):
                        log("(WW) FMDT FIFO %s: %s" % (self.fifo, e.strerror))
            if self.auto and fr.mono - last_black >= self.period:
                last_black = fr.mono
                first = smooth < 0
                smooth = self._measure(fr.data, smooth)
                if first:
                    log("(II) FMDT auto black level: median of the frame -> black=%d" % self.black)
            if fd < 0:
                self.stats.fmdt_offline += 1
                continue
            try:
                sent = self._send(fd, self._gray(fr.data))
            except OSError as e:
                log("(WW) FMDT pipe closed (%s), waiting for a new reader" % e.strerror)
                os.close(fd)
                fd = -1
                self.stats.fmdt_connected = False
                self.stats.fmdt_offline += 1
                continue
            if not sent:   # given up on a reader that takes nothing: this frame is one more it did not get
                os.close(fd)
                fd = -1
                self.stats.fmdt_connected = False
                with self.cv:   # (put() counts the frames it drops there too, from the thread of the camera)
                    self.stats.fmdt_dropped += 1
                if self.restart.is_set():
                    self.restart.clear()
                    restart_asked()
                else:
                    log("(WW) FMDT does not take its last frames while the acquisition stops: FIFO closed")
                continue
            idx.write("%d,%d,%d,%d,%s,%d,%d\n" % (session, n, fr.index, fr.block_id, fmt_ut(fr.ut_ns), fr.cam_ts,
                                                   self.black))
            n += 1
            self.stats.fmdt_sent += 1
        if fd >= 0:
            os.close(fd)   # FMDT sees the end of its input, finishes and writes its tracks
        idx.close()


def status_line(st, written_fps, free, pool_free, pool, fmdt, auto_black):
    """The status line of acquisition.log, in the form Campaign parses (meteorlink/campaign/acqlog.py)."""
    s = ("grabbed=%d gaps=%d err=%d overflow=%d | disk: written=%d (%.1f fps) %sfree=%.1fGB pool_free=%d/%d"
         % (st.grabbed, st.gaps, st.errors, st.overflow, st.written, written_fps, "DISABLED " if not st.raw_enabled else "PAUSED " if st.raw_paused else "",
            free, pool_free, pool))
    if fmdt:
        s += (" | fmdt: %s sent=%d dropped=%d queue=%d black=%d%s"
              % ("on" if st.fmdt_connected else "OFF", st.fmdt_sent, st.fmdt_dropped, fmdt.qsize(), st.fmdt_black,
                 "(auto)" if auto_black else ""))
        if auto_black and st.fmdt_noise is not None:
            s += " noise=%.1f" % st.fmdt_noise
    return s


def summary_text(st, elapsed, fmdt, codec="none"):
    lines = ["", "=" * 40, "ACQUISITION SUMMARY", "-" * 40,
             "Duration:             %.2f s" % elapsed,
             "Frames grabbed:       %d (%.2f fps)" % (st.grabbed, st.grabbed / max(elapsed, 1e-9)),
             "Camera gaps (BlockID):%d" % st.gaps,
             "Grab errors:          %d" % st.errors,
             "RAM pool overflows:   %d" % st.overflow,
             "Frames written:       %d (%.2f GB)" % (st.written, st.bytes_written / 1e9),
             "Compression:          %s%s" % (codec, " (ratio %.2f)" % (st.bytes_raw / st.bytes_written)
                                                  if codec != "none" and st.bytes_written else ""),
             "Frames not written:   %d" % st.skipped,
             "Camera reconnections: %d" % st.reconnects]
    if fmdt:
        lines += ["FMDT frames sent:     %d" % st.fmdt_sent,
                  "FMDT frames dropped:  %d (FMDT too slow)" % st.fmdt_dropped,
                  "FMDT frames offline:  %d (no FMDT reader)" % st.fmdt_offline]
    return "\n".join(lines + ["=" * 40, ""])


def acquire(args, manifest, driver, preview=False):
    """acquire and preview: frames of the camera into raw segments of args.out until the end time, the end of the
    input, or SIGTERM / SIGINT. Returns the exit status."""
    stop, restart = threading.Event(), threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGUSR1, lambda *_: restart.set())
    if args.until and args.duration_min is not None:
        raise DriverError("--until and --duration-min: give one of them")
    end = parse_until(args.until) if args.until else None
    if end is not None and end <= time.time():
        raise DriverError("--until is in the past")
    t0 = time.monotonic()
    stop_at = t0 + args.duration_min * 60 if args.duration_min is not None else None
    if preview and stop_at is None and end is None:
        stop_at = t0 + 600   # a preview never runs for ever: 10 minutes unless told otherwise
    if args.compress not in manifest["codecs"]:
        raise DriverError("--compress %s: this driver writes %s" % (args.compress, ", ".join(manifest["codecs"])))
    if args.compress not in driver.codecs(manifest):
        raise DriverError("--compress %s: not possible on this machine (it can write: %s; zstd needs Python 3.14 or "
                          "the zstandard package, lz4 the lz4 package)" % (args.compress,
                                                                            ", ".join(driver.codecs(manifest))))
    if not 1 <= args.compress_level <= 19:
        raise DriverError("--compress-level: 1 to 19")
    fifo = getattr(args, "fmdt_fifo", None)
    if fifo and not manifest["fmdt"]:
        raise DriverError("this driver does not feed FMDT yet (fmdt = false in its manifest): no --fmdt-fifo")
    black = getattr(args, "fmdt_black", "0")
    if black != "auto" and not (black.isdigit() and int(black) <= 255):
        raise DriverError("--fmdt-black: 'auto' or an integer 0..255 (Mono8)")
    settings = read_settings(args.settings, manifest)
    if settings["pixel_format"] not in manifest["pixel_formats"]:
        raise DriverError("pixel format %s: this driver writes %s" % (settings["pixel_format"],
                                                                      ", ".join(manifest["pixel_formats"])))
    cam = driver.camera(args.camera, settings, stop)
    geo = cam.open()   # refused here: nothing written in --out
    w, h, pix, fps = geo["width"], geo["height"], geo["pixel_format"], geo["fps"]
    fb = int(w * h * BYTES_PER_PIXEL[pix])
    for d in (RECORDING, ACQUISITION, CONFIG):
        os.makedirs(os.path.join(args.out, d), exist_ok=True)
    log("(II) camera %s SN %s opened" % (cam.model, cam.serial or "-"))
    log("(II) camera settings: %s" % cam.describe())
    if args.settings:
        shutil.copyfile(args.settings, os.path.join(args.out, CONFIG, "camera_config.toml"))
    write_atomic(os.path.join(args.out, CONFIG, "camera_config_applied.toml"),
                 toml_text(cam.applied(), "settings in use, as the %s driver applied them" % manifest["name"]))
    stats = Stats()
    pool = max(16, min(65536, (args.ram_mb or (256 if preview else manifest.get("ram_mb", 1024))) * 1024 * 1024 // fb))
    log("(II) allocating RAM pool: %d frames of %d bytes" % (pool, fb))
    session = {
        "start_utc": iso_now(), "driver": manifest["name"], "driver_contract": CONTRACT,
        # (those in effect in this session: a preview, which keeps its newest segments only, writes no segment line)
        "driver_features": [f for f in FEATURES if f != "segment_lines" or not preview],
        "camera_id": cam.public_id or args.camera or "", "camera_model": cam.model, "camera_serial": cam.serial,
        "simulated": cam.simulated, "config": CONFIG + "/camera_config.toml" if args.settings else "",
        "settings": cam.applied(),
        "width": w, "height": h, "pixel_format": pix, "frame_bytes": fb, "frame_rate": fps,
        "resulting_frame_rate": fps, "timestamp_tick_frequency": cam.tick_hz, "timestamp_source": cam.timestamp_source,
        "segment_s": args.segment_s, "compression": args.compress,
        "compression_level": args.compress_level if args.compress != "none" else 0, "fmdt_feed": bool(fifo),
        "fmdt_shift": getattr(args, "fmdt_shift", -1), "fmdt_black": black if black == "auto" else int(black),
        "fmdt_black_offset": getattr(args, "fmdt_black_offset", 0), "fmdt_black_sigma": getattr(args, "fmdt_black_sigma", 2.0),
        "fmdt_black_noise_free": getattr(args, "fmdt_black_noise_free", 8.0),
        "ram_pool_frames": pool, "preview": preview,
    }
    write_atomic(os.path.join(args.out, ACQUISITION, "session_%s.json" % fmt_ut(time.time_ns())),
                 json.dumps(session, indent=2) + "\n")
    disk = SegmentWriter(args.out, args.segment_s, args.min_free_gb, stats, pool,
                         {"width": w, "height": h, "pixel_format": pix, "frame_bytes": fb}, args.compress,
                         args.compress_level, keep=getattr(args, "keep", 0), lines=not preview)
    disk.start()
    fmdt = None
    if fifo:
        fmdt = FmdtFeed(fifo, args.out, w, h, pix, args.fmdt_shift, black, args.fmdt_black_period, args.fmdt_backlog,
                        stats, restart, args.fmdt_black_offset, args.fmdt_black_sigma, args.fmdt_black_noise_free)
        fmdt.start()
    index, ret = 0, EXIT_OK
    last_status = last_frame = time.monotonic()
    last_written, last_block = 0, -1

    def time_is_up():
        return stop.is_set() or (stop_at is not None and time.monotonic() >= stop_at) or (
            end is not None and time.time() >= end)

    def status(now):
        """The status line, every status_s seconds: for each frame the camera gave, the ones that are not kept too."""
        nonlocal last_status, last_written
        if now - last_status >= args.status_s:
            el = now - last_status
            log(status_line(stats, (stats.written - last_written) / el, free_gb(args.out), pool - disk.q.qsize(), pool,
                            fmdt, black == "auto"))
            last_written, last_status = stats.written, now

    while not time_is_up():
        got = cam.read(1.0)
        now = time.monotonic()
        if got is TIMEOUT:
            if now - last_frame >= 2:
                log("(WW) no frame for 2 s")
                last_frame = now
            continue
        if got is None:
            if stop.is_set() or cam.input_over:
                if cam.input_over:
                    log("(II) end of the input: %s" % (cam.error or "no more frames"))
                break
            stats.reconnects += 1
            log("(EE) camera error: %s -> retry in %g s" % (cam.error or "no more frames", args.retry_s))
            cam.close()
            while not time_is_up():
                stop.wait(args.retry_s)
                if time_is_up():
                    break
                try:
                    g2 = cam.open()
                except DriverError as e:
                    log("(EE) camera error: %s -> retry in %g s" % (e, args.retry_s))
                    continue
                if (g2["width"], g2["height"], g2["pixel_format"]) != (w, h, pix):
                    log("(EE) frame size changed after reconnection, abort")
                    ret = EXIT_FAILED
                    stop.set()
                    break
                log("(II) camera %s SN %s opened again" % (cam.model, cam.serial or "-"))
                last_block = -1   # the counter of the camera starts again: not a gap
                break
            last_frame = time.monotonic()
            continue
        data, cam_ts, bid = got[:3]
        ut_ns = got[3] if len(got) > 3 and got[3] else time.time_ns()
        last_frame = now
        if len(data) != fb:
            stats.errors += 1
            status(now)
            continue
        bid = index if bid is None else bid
        if last_block >= 0 and bid > last_block + 1:
            stats.gaps += bid - last_block - 1
        last_block = bid
        stats.grabbed += 1
        fr = Frame(data, index, bid, ut_ns, now, time.monotonic_ns() if cam_ts is None else cam_ts)
        index += 1
        if not disk.put(fr):
            stats.overflow += 1
        if fmdt:
            fmdt.put(fr)
        status(now)
    log("(II) stopping, flushing queues...")
    cam.close()
    disk.q.put(None)
    if fmdt:
        fmdt.close()
    disk.join(timeout=60)
    if fmdt:
        fmdt.join(timeout=FIFO_STOP_MAX_S + 2)   # (it leaves a reader that does not take its last frames by itself)
    txt = summary_text(stats, time.monotonic() - t0, fmdt, args.compress)
    sys.stdout.write(txt)
    sys.stdout.flush()
    write_atomic(os.path.join(args.out, ACQUISITION, "summary_%s.txt" % fmt_ut(time.time_ns())), txt)
    return ret


# ------------------------------------------------------------------------------------------------------------------ #
# Command line
# ------------------------------------------------------------------------------------------------------------------ #

class _Parser(argparse.ArgumentParser):
    def error(self, message):   # a usage error is a refusal: exit status 1, as any other (argparse says 2)
        self.print_usage(sys.stderr)
        log("(EE) %s" % message)
        sys.exit(EXIT_REFUSED)


def parser(manifest):
    p = _Parser(prog=manifest["binary"], description="%s (MeteorLink camera driver, contract %d)"
                % (manifest["label"], CONTRACT))
    sub = p.add_subparsers(dest="command", required=True, parser_class=_Parser)
    common = lambda q: (q.add_argument("--camera", help="id of the camera, as probe gives it (default: the first)"),
                        q.add_argument("--settings", help="settings file (TOML), names and ranges in the manifest"))
    q = sub.add_parser("probe", help="the cameras this driver sees (JSON on stdout)")
    q.add_argument("--search", action="append", default=[], help="a folder to look in (drivers that need one)")
    q = sub.add_parser("check", help="the pre-flight checks of the manifest (JSON on stdout)")
    common(q)
    q.add_argument("--search", action="append", default=[])
    q = sub.add_parser("configure", help="apply the camera settings, change nothing else (JSON on stdout)")
    common(q)
    q.add_argument("--save", help="then write what the camera took into this file (a manifest with save_file)")
    q.add_argument("--reset", action="store_true",
                   help="first put the camera controls back to their defaults (a manifest with reset = true)")
    for name in ("preview", "acquire"):
        pv = name == "preview"
        q = sub.add_parser(name, help="frames for the live view, no night" if pv else "record a night")
        common(q)
        q.add_argument("--out", required=True, help="folder of the segments (created when missing)")
        q.add_argument("--until", help="stop at this UTC time, YYYY-mm-ddTHH:MM:SS")
        q.add_argument("--duration-min", type=float, help="stop after this many minutes")
        q.add_argument("--segment-s", type=float, default=2.0 if pv else 120.0, help="seconds of one raw segment")
        q.add_argument("--status-s", type=float, default=5.0 if pv else 10.0, help="seconds between status lines")
        q.add_argument("--min-free-gb", type=float, default=0.5 if pv else 20.0,
                       help="stop writing segments below this free space")
        q.add_argument("--ram-mb", type=int, default=None,
                       help="RAM for the frames waiting for the disk (default: the driver's; 1024, preview 256, here)")
        q.add_argument("--retry-s", type=float, default=5.0, help="seconds between two tries to reopen a lost camera")
        q.add_argument("--compress", default="none", help="codec of the segments (codecs of the manifest)")
        q.add_argument("--compress-level", type=int, default=1, help="zstd level (1: fastest) or lz4 acceleration")
        if pv:
            q.add_argument("--keep", type=int, default=2, help="segments left on the disk, the newest")
        else:
            q.add_argument("--fmdt-fifo", help="FIFO to feed FMDT (RAW-STREAM); none: no FMDT feed")
            q.add_argument("--fmdt-shift", type=int, default=-1, help="right shift to 8 bits (-1: from the format)")
            q.add_argument("--fmdt-black", default="0", help="black level subtracted before the shift, or auto")
            q.add_argument("--fmdt-black-period", type=float, default=1.0, help="auto black: seconds between measures")
            q.add_argument("--fmdt-black-offset", type=int, default=0, help="auto black: raw units added to the median")
            q.add_argument("--fmdt-black-sigma", type=float, default=2.0,
                           help="auto black: noise margin max(0, a * noise - b) above the median, a (gray8 levels)")
            q.add_argument("--fmdt-black-noise-free", type=float, default=8.0, help="auto black: b of the margin")
            q.add_argument("--fmdt-backlog", type=int, default=50, help="frames waiting for FMDT before dropping")
    return p


def run_check(args, manifest, driver):
    settings = read_settings(args.settings, manifest)
    res = driver.check(args, settings)
    out = []
    for c in manifest.get("checks", []):
        if c["name"] not in res:
            continue
        ok, detail = res[c["name"]]
        out.append({"name": c["name"], "level": "ok" if ok else c["level"], "detail": detail})
    unknown = set(res) - {c["name"] for c in manifest.get("checks", [])}
    if unknown:
        raise DriverError("checks not in the manifest: %s" % ", ".join(sorted(unknown)))
    print(json.dumps({"contract": CONTRACT, "driver": manifest["name"], "codecs": driver.codecs(manifest),
                      "features": driver.features(manifest), "checks": out}, indent=2))
    return EXIT_REFUSED if any(c["level"] == "error" for c in out) else EXIT_OK


def main(manifest_path, driver, argv=None):
    """Runs one command of the contract; returns the exit status (0 done, 1 refused, 2 failed while recording)."""
    try:
        manifest = load_manifest(manifest_path)
    except DriverError as e:
        log("(EE) %s" % e)
        return EXIT_REFUSED
    args = parser(manifest).parse_args(argv)
    try:
        if sys.platform not in manifest["platforms"]:
            raise DriverError("this driver runs on %s, not on %s" % (", ".join(manifest["platforms"]), sys.platform))
        if args.command == "probe":
            cams = driver.probe(args)
            for c in cams:
                c.setdefault("simulated", manifest["simulated"])
            print(json.dumps({"contract": CONTRACT, "driver": manifest["name"], "cameras": cams}, indent=2))
            return EXIT_OK
        if args.command == "check":
            return run_check(args, manifest, driver)
        if args.command == "configure":
            settings = read_settings(args.settings, manifest)
            reset = None
            if args.reset:
                if not manifest.get("reset"):
                    raise DriverError("--reset: this driver has no reset (no reset = true in its manifest)")
                reset = driver.reset(args.camera)
            if args.save:
                if not manifest.get("save_file"):
                    raise DriverError("--save: this driver writes no file of settings (no save_file in its manifest)")
                applied = driver.save(args.camera, settings, os.path.abspath(args.save))
                if not os.path.isfile(args.save):
                    raise DriverError("--save: %s was not written" % args.save)
            else:
                applied = driver.configure(args.camera, settings)
            print(json.dumps({"contract": CONTRACT, "driver": manifest["name"], "camera": args.camera,
                              "applied": applied, "saved": os.path.abspath(args.save) if args.save else None,
                              **({"reset": reset} if args.reset else {})}, indent=2))
            return EXIT_OK
        return driver.acquire(args, manifest, preview=args.command == "preview")
    except DriverError as e:
        log("(EE) %s" % e)
        return EXIT_REFUSED
