"""A file of raw frames (a segment or an event, .bin or .binz) and its .csv -> a checked 8-bit H.264 video next to it.

    seg_<UTC>.binz + seg_<UTC>.csv   ->   seg_<UTC>.mkv      (the .csv is not touched: row k is frame k of the video)

The format is in docs/video-format.md. In short: Matroska, H.264 (libx264) in gray, the 8 HIGH BITS of every pixel
(a Mono12 or Mono12p value >> 4, Mono10 >> 2, Mono16 >> 8, Mono8 as it is), one frame out for each frame in, a key
frame every KEYINT frames. Two qualities: "lossless" (crf 0: the 8 high bits come back bit for bit) and "high"
(crf 8: a few gray levels of difference at most). Going to 8 bits cannot be undone: the low bits are not in the video.

This module makes ONE video and says what it is; it removes nothing and keeps no register. The raw file is only
read. What decides that a raw file may go, and when, is its caller.

encode_file() does it in this order, so that a stop at any moment (ffmpeg killed, the power cut, the disk full)
leaves the raw file as it was and no video that counts:

    1. the source is looked at: a .binz must be closed (its footer), a .bin must hold a whole number of frames, and
       the .csv must be as a driver writes it, with exactly one row per frame (events._rows);
    2. ffmpeg writes the video under a temporary name (<name>.mkv.part), from the frames given on its standard
       input; the SHA-256 of what it was given is kept;
    3. the file is synced, then read again FROM THE DISK (the cache of the system dropped where the system can):
       its size and SHA-256;
    4. it is checked, at the level asked (CHECKS):
         "count"    ffprobe finds H.264 frames of the right size, as many as the source holds;
         "read"     also: ffmpeg decodes the whole file without an error, and gives that many frames;
         "compare"  also: the decoded frames are compared with the source. Lossless: the same SHA-256 as what was
                    given. High: the source is read a second time, and no pixel is further than MAX_DIFF gray
                    levels from it, nor the mean of a frame further than MEAN_DIFF;
    5. the source and its .csv are looked at again: one that changed size or date meanwhile gives no video;
    6. the video is given its name, never in the place of a file that has it, and the folder is synced. A folder
       that cannot be synced is an error, and the video is removed: its name is not known to be on the disk.

"read" says that the file decodes whole, not that its pixels are the ones of the source: who removes a raw file
for good asks for "compare". (Lossless is compared with what was read of the source once: each frame of a .binz
was checked against its CRC-32 then; a .bin has none.)

Nothing is written, named or removed where the application says the folder is read only (host.read_only, asked
under host.writing before the temporary file is made and before the name is given, and every 25 frames meanwhile:
ffmpeg is then stopped, and what it wrote is left as it is, a .part). As events.write, this is for a program that
ends (the runner of a night, a tool), which announces the folder once: a server that announced it could never
have it marked read only again. One program at a time encodes in a folder: a .part of the same name found there is
what a stop left, and is removed first.

ffmpeg (5.1 or later, for -fps_mode) and ffprobe are programs apart, found on the PATH; they get their arguments
as a list, never through a shell. numpy, when it is installed, makes the 8 high bits and the comparison several times faster; without it the
same is done in plain Python.
"""

import hashlib
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time

from meteorlink.recording import events, host, segz, video
from meteorlink.recording.formats import video as videofiles
from meteorlink.recording.frames import frame_to_hi_lo

try:
    import numpy as np
except ImportError:   # the plain Python ways below do the same, slower
    np = None

VERSION = 1
EXT = ".mkv"
PART = ".part"
QUALITIES = {"lossless": 0, "high": 8}                     # name -> crf of libx264
SPEEDS = ("ultrafast", "superfast", "veryfast", "fast")    # presets of libx264 that are offered
CHECKS = ("count", "read", "compare")                      # each one does what the ones before do
BITS = {"Mono8": 8, "Mono10": 10, "Mono12": 12, "Mono12p": 12, "Mono16": 16}   # pixel formats that can be encoded
KEYINT = 25            # a key frame every 25 frames: any frame is found in a fraction of a second (measured)
THREADS = 2            # of libx264: more brings nothing next to the detection (measured)
MAX_DIFF = 16          # "high": gray levels (of 255) between a pixel and its source, at most (2 measured on a night sky, 8 on the demo videos)
MEAN_DIFF = 1.0        # ... and between the mean of the absolute differences of a frame
TIMEOUT_S = 120        # ffmpeg is stopped beyond this, plus TIMEOUT_FRAME_S per frame
TIMEOUT_FRAME_S = 2.0
FRAMES_MAX = events.FRAMES_MAX
CHUNK = 1 << 22
_VERSIONS = {}         # ffmpeg path -> the first line of its -version (cached: asking costs a process)


class EncodeError(ValueError):
    """A video that cannot be made as asked, or that did not pass its check: the raw file is as it was."""


class Stopped(EncodeError):
    """The caller asked to stop (stop() said so): nothing is left."""


def _at(step):
    """Called before each step of encode_file() (the tests stop it there)."""


def frame_bytes(w, h, fmt):
    """Bytes of a raw frame of this size and pixel format, None when the format cannot be encoded."""
    if fmt not in BITS or w < 1 or h < 1:
        return None
    n = w * h
    if fmt == "Mono8":
        return n
    if fmt == "Mono12p":
        return None if n % 2 else 3 * n // 2
    return 2 * n


def refusal(fmt):
    """None, or why frames of this pixel format cannot be encoded (for the page that offers the codec)."""
    if fmt in BITS:
        return None
    return "the pixel format %s cannot be encoded in 8-bit gray (only %s)" % (fmt or "?", ", ".join(sorted(BITS)))


def tools():
    """(ffmpeg, ffprobe) when a video can be encoded and checked here. EncodeError otherwise, with what is missing."""
    ff, fp = videofiles.tools()
    if not ff or not fp:
        raise EncodeError("%s is not installed: no video can be encoded" % ("ffmpeg" if not ff else "ffprobe"))
    if video.encoder(ff) != "libx264":
        raise EncodeError("this ffmpeg has no libx264 (H.264): no video can be encoded")
    return ff, fp


def available():
    """None when videos can be encoded here, else why not."""
    try:
        tools()
    except EncodeError as e:
        return str(e)
    return None


def ffmpeg_version(ff):
    if ff not in _VERSIONS:
        try:
            out = subprocess.run([ff, "-version"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        _VERSIONS[ff] = " ".join(out.split("\n")[0].split()[:3])[:60]
    return _VERSIONS[ff]


# ------------------------------------------------------------------------------------------------------------------ #
# The 8 high bits
# ------------------------------------------------------------------------------------------------------------------ #

def high8(data, w, h, fmt):
    """The 8 high bits of every pixel of a raw frame, as bytes (w * h of them)."""
    n = w * h
    if fmt == "Mono8":
        return bytes(data[:n])
    if np is not None:
        if fmt == "Mono12p":   # PFNC: p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4
            b = np.frombuffer(data, np.uint8, 3 * n // 2).reshape(-1, 3)
            out = np.empty((n // 2, 2), np.uint8)
            out[:, 0] = (b[:, 0] >> 4) | ((b[:, 1] & 0x0F) << 4)
            out[:, 1] = b[:, 2]
            return out.tobytes()
        return (np.frombuffer(data, "<u2", n) >> (BITS[fmt] - 8)).astype(np.uint8).tobytes()   # (a value over its bits: cut)
    if fmt == "Mono10":   # little endian 16-bit container: (low >> 2) | (high & 3) << 6
        l8, h8 = data[0:2 * n:2], data[1:2 * n:2]
        x, y = int.from_bytes(l8, "big"), int.from_bytes(h8, "big")
        m3, m63 = int.from_bytes(b"\x03" * n, "big"), int.from_bytes(b"\x3f" * n, "big")
        return (((x >> 2) & m63) | ((y & m3) << 6)).to_bytes(n, "big")
    return bytes(frame_to_hi_lo(data, w, h, fmt)[0])


def _differ(a, b):
    """(largest, sum) of the absolute differences between two frames of 8-bit pixels."""
    if a == b:
        return 0, 0
    if np is not None:
        x, y = np.frombuffer(a, np.uint8), np.frombuffer(b, np.uint8)
        d = np.maximum(x, y)
        d -= np.minimum(x, y)   # (in 8 bits: twice as fast as the difference of wider numbers)
        return int(d.max()), int(d.sum(dtype=np.uint64))
    top = total = 0
    for x, y in zip(a, b):
        if x != y:
            d = x - y if x > y else y - x
            total += d
            if d > top:
                top = d
    return top, total


# ------------------------------------------------------------------------------------------------------------------ #
# The source
# ------------------------------------------------------------------------------------------------------------------ #

def _ahead(gen, depth=4):
    """What gen gives, made by a thread up to `depth` items ahead. Its error is raised at its place; the thread is over
    when this ends, whatever ends it."""
    q, over = queue.Queue(depth), threading.Event()

    def put(x):
        while not over.is_set():
            try:
                q.put(x, timeout=0.2)
                return True
            except queue.Full:
                pass
        return False

    def work():
        try:
            for x in gen:
                if not put((x, None)):
                    return
            put((None, None))
        except BaseException as e:   # noqa: BLE001 (raised where the frames are read)
            put((None, e))
        finally:
            gen.close()
    t = threading.Thread(target=work, name="encode-read", daemon=True)
    t.start()
    try:
        while True:
            x, e = q.get()
            if e is not None:
                raise e
            if x is None:
                return
            yield x
    finally:
        over.set()
        t.join()


class Source:
    """A closed file of raw frames and its .csv, only ever read. geometry: (width, height, pixel format) of a .bin
    (a .binz says its own)."""

    def __init__(self, path, geometry=None):
        self.path = path
        self.packed = segz.is_compressed(path)
        if not self.packed and not path.endswith(".bin"):
            raise EncodeError("%s is not a file of raw frames (.bin or %s)" % (path, segz.EXT))
        try:
            if self.packed:
                self.reader = segz.Reader(path)
                n = self.reader.refresh()
                if not self.reader.complete:
                    raise EncodeError("%s was not closed (no footer): it is not encoded" % path)
                self.w, self.h, self.fmt, self.fb = self.reader.w, self.reader.h, self.reader.fmt, self.reader.fb
            else:
                if not geometry:
                    raise EncodeError("%s is not compressed: the size and the pixel format of its frames must be given" % path)
                try:
                    self.w, self.h, self.fmt = geometry
                except (TypeError, ValueError):
                    raise EncodeError("%s: %r is not (width, height, pixel format)" % (path, geometry))
                self.fb = None
        except (OSError, segz.SegzError) as e:
            raise EncodeError("%s cannot be read: %s" % (path, e))
        why = refusal(self.fmt)
        if why:
            raise EncodeError("%s: %s" % (path, why))
        try:
            self.stat = self._stat()
        except OSError as e:
            raise EncodeError("%s or its .csv cannot be read: %s" % (path, e))
        if type(self.w) is not int or type(self.h) is not int or self.w < 1 or self.h < 1:
            raise EncodeError("%s: frames of %r x %r cannot be encoded" % (path, self.w, self.h))
        if not self.packed:
            self.fb = frame_bytes(self.w, self.h, self.fmt)
        if self.fb is None or self.fb != frame_bytes(self.w, self.h, self.fmt):
            raise EncodeError("%s: frames of %r x %r %s in %r bytes cannot be encoded" % (path, self.w, self.h, self.fmt, self.fb))
        if not self.packed:
            n, extra = divmod(self.stat[0], self.fb)
            if extra:
                raise EncodeError("%s: %d bytes is not a number of frames of %d bytes (cut short?)" % (path, self.stat[0], self.fb))
        if not 1 <= n <= FRAMES_MAX:
            raise EncodeError("%s holds %d frames: it is not encoded" % (path, n))
        try:
            events._rows(segz.csv_path(path), n, True)   # as a driver writes it, one row per frame
        except events.EventError as e:
            raise EncodeError(str(e))
        self.frames, self.sha256 = n, None
        if not self.unchanged():
            raise EncodeError("%s changed while it was looked at (still being written?)" % path)

    def _stat(self):
        """What says that neither the frames nor their rows changed: the size comes first (the sheet gives it).
        (Not the number of the file: on exFAT it changes when the system forgets the file.)"""
        st, cs = os.stat(self.path), os.stat(segz.csv_path(self.path))
        return st.st_size, st.st_mtime_ns, cs.st_size, cs.st_mtime_ns

    def unchanged(self):
        try:
            return self._stat() == self.stat
        except OSError:
            return False

    def pixels(self):
        """As _pixels(), read by a thread a few frames ahead: the disk and the decompression do not wait for ffmpeg, nor
        ffmpeg for them (measured on a Raspberry Pi 5: without it a segment took longer to compare than to record)."""
        return _ahead(self._pixels())

    def _pixels(self):
        """The 8 high bits of each frame, in order. A .binz: every frame is checked against its CRC-32. A .bin, which
        has none: sha256 is the one of the bytes that were read, once all of them were (who removes the file asks
        whether they were the ones it knows)."""
        n = self.w * self.h
        try:
            if self.packed:
                # (split Mono12p: the 8 high bits are in the file as they are; view() checks the CRC-32 of the frame as read()
                # does, without making the frame when the C module is there)
                split = self.fmt == "Mono12p" and self.reader.transform == segz.T_SPLIT12P
                for k in range(self.frames):
                    data = self.reader.view(k) if split else self.reader.read(k)
                    if len(data) != self.fb:
                        raise EncodeError("%s: frame %d has %d bytes" % (self.path, k, len(data)))
                    yield bytes(memoryview(data.planes)[:n]) if split and data.planes is not None else high8(data, self.w, self.h, self.fmt)
            else:
                h = hashlib.sha256()
                with open(self.path, "rb") as f:
                    for k in range(self.frames):
                        data = f.read(self.fb)
                        if len(data) != self.fb:
                            raise EncodeError("%s: frame %d is cut short" % (self.path, k))
                        h.update(data)
                        yield high8(data, self.w, self.h, self.fmt)
                if self.sha256 not in (None, h.hexdigest()):
                    raise EncodeError("%s does not read twice the same" % self.path)
                self.sha256 = h.hexdigest()
        except (OSError, segz.SegzError) as e:
            raise EncodeError("%s cannot be read: %s" % (self.path, e))


# ------------------------------------------------------------------------------------------------------------------ #
# ffmpeg
# ------------------------------------------------------------------------------------------------------------------ #

def _arg(path):
    return path if os.path.isabs(path) else os.path.join(".", path)


def command(ff, w, h, fps, quality, speed, threads, out):
    """The command that encodes 8-bit gray frames given on its standard input into the file out."""
    # "+gray": ffmpeg ends with an error rather than choosing another pixel format, and converts nothing by itself;
    # full range said on both sides: no value is scaled; passthrough: no frame is repeated nor dropped to hold a rate
    # mbtree=0: veryfast and fast give fewer bits to what does not last, a meteor for one (on the
    # demo videos a pixel was 64 gray levels away from its source with fast, 8 without it); ultrafast and superfast never do
    return [ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-xerror", "-y",
            "-f", "rawvideo", "-pix_fmt", "gray", "-color_range", "pc", "-s", "%dx%d" % (w, h), "-r", "%g" % fps, "-i", "pipe:0", "-an",
            "-c:v", "libx264", "-preset", speed, "-crf", str(QUALITIES[quality]), "-g", str(KEYINT), "-keyint_min", str(KEYINT),
            "-x264-params", "mbtree=0", "-pix_fmt", "+gray", "-color_range", "pc", "-fps_mode", "passthrough", "-threads", str(threads), "-f", "matroska", _arg(out)]


class _Run:
    """One ffmpeg, stopped when it takes too long; what it says is kept in a file (never a pipe it could fill)."""

    def __init__(self, cmd, limit, **pipes):
        self.err = tempfile.TemporaryFile()
        try:
            self.proc = subprocess.Popen(cmd, stderr=self.err, **pipes)
        except BaseException as e:
            self.err.close()
            if isinstance(e, OSError):
                raise EncodeError("%s could not be started: %s" % (os.path.basename(cmd[0]), e))
            raise
        self.late = False
        self.timer = threading.Timer(limit, self._kill)
        self.timer.daemon = True
        try:
            self.timer.start()
        except BaseException:
            self.end(kill=True)
            raise

    def _kill(self):
        self.late = True
        self.proc.kill()

    def end(self, kill=False):
        """Its exit code, once it ended (kill: ended now), and its last words. However this goes, ffmpeg is not
        left running."""
        try:
            if kill:
                self.proc.kill()
            for f in (self.proc.stdin, self.proc.stdout):
                if f:
                    try:
                        f.close()
                    except OSError:
                        pass
            rc = self.proc.wait()
        except BaseException:   # (interrupted while it waited)
            self.proc.kill()
            self.proc.wait()
            self.err.close()
            raise
        finally:
            self.timer.cancel()
        with self.err:
            self.err.seek(max(0, self.err.seek(0, 2) - 65536))
            said = self.err.read().decode("utf-8", "replace").strip()
        return rc, ("took too long, stopped" if self.late else " ".join(said.split())[-300:])


def _limit(frames):
    return TIMEOUT_S + TIMEOUT_FRAME_S * frames


def _go_on(stop, folder, k, what):
    """Asked for each frame: Stopped when the caller wants it to end; and, every 25 frames, EncodeError when the
    folder of the video was marked read only meanwhile (ffmpeg is then stopped: it writes nothing more there).
    Between two frames only: while ffmpeg takes or gives none, nothing is asked until its time limit stops it."""
    if stop and stop():
        raise Stopped("stopped while %s" % what)
    if k % 25 == 0:
        closed = host.refusal(folder)
        if closed:
            raise EncodeError(closed)


def _feed(cmd, src, folder, stop, say):
    """Gives the frames of the source to ffmpeg. Returns the SHA-256 of what it was given."""
    run = _Run(cmd, _limit(src.frames), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
    h, broken, pixels = hashlib.sha256(), False, src.pixels()
    try:
        for k, px in enumerate(pixels):
            _go_on(stop, folder, k, "%s was encoded" % src.path)
            h.update(px)
            try:
                run.proc.stdin.write(px)
            except (BrokenPipeError, OSError):   # ffmpeg ended before its last frame: it says why below
                broken = True
                break
            if say and k % 25 == 0:
                say("encode", k, src.frames)
        if not broken:
            try:
                run.proc.stdin.close()
            except (BrokenPipeError, OSError):
                broken = True
    except BaseException:
        run.end(kill=True)
        raise
    finally:
        pixels.close()   # (nothing reads the source any more)
    rc, said = run.end()
    if rc != 0 or broken:
        raise EncodeError("ffmpeg ended with %d while %s was encoded: %s" % (rc, src.path, said or "it said nothing"))
    return h.hexdigest()


def _state(path):
    st = os.stat(path)
    return st.st_size, st.st_mtime_ns   # (not its number: no proof on exFAT)


def _on_disk(path):
    """(size, SHA-256, what os.stat says of it) of the file as the disk gives it, synced first; what is read of it
    afterwards comes from the disk too (where the system can)."""
    h, n = hashlib.sha256(), 0
    with open(path, "rb", buffering=0) as f:
        os.fsync(f.fileno())
        events._uncache(f)
        while True:
            got = f.read(CHUNK)
            if not got:
                break
            h.update(got)
            n += len(got)
        events._uncache(f)
    return n, h.hexdigest(), _state(path)


def _probe(fp, path, src):
    """ffprobe: H.264 frames of the size of the source, as many as it holds (the packets, not decoded). (The pixel
    format is not asked: a decoder gives these gray frames as gray or as 4:2:0 with an even chroma, as it likes.)"""
    cmd = [fp, "-v", "error", "-f", "matroska", "-select_streams", "v:0", "-count_packets", "-show_entries",
           "stream=codec_name,width,height,nb_read_packets", "-of", "default=noprint_wrappers=1", _arg(path)]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=_limit(src.frames), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise EncodeError("ffprobe could not read %s: %s" % (path, type(e).__name__))
    got = dict(line.split("=", 1) for line in out.stdout.decode("utf-8", "replace").split("\n") if "=" in line)
    want = {"codec_name": "h264", "width": str(src.w), "height": str(src.h), "nb_read_packets": str(src.frames)}
    wrong = ["%s is %s, not %s" % (k, got.get(k, "missing"), v) for k, v in want.items() if got.get(k) != v]
    if out.returncode != 0 or wrong:
        said = " ".join(out.stderr.decode("utf-8", "replace").split())[-200:]
        raise EncodeError("%s is not the video expected: %s" % (path, "; ".join(wrong) or "ffprobe ended with %d: %s" % (out.returncode, said)))


def _decode(ff, path, src, threads, fed, quality, compare, folder, stop, say):
    """Decodes the whole file. compare: its frames are compared with the source (see the top of the module).
    Returns (largest difference, mean difference) when compared, else (None, None)."""
    cmd = [ff, "-v", "error", "-nostdin", "-xerror", "-err_detect", "explode", "-threads", str(threads), "-f", "matroska", "-i", _arg(path),
           "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"]   # (passthrough: a frame lost is not filled)
    run = _Run(cmd, _limit(src.frames), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    fb, n, h, top, total = src.w * src.h, 0, hashlib.sha256(), 0, 0
    again = src.pixels() if compare and quality != "lossless" else None
    try:
        while True:
            _go_on(stop, folder, n, "%s was checked" % path)
            px = run.proc.stdout.read(fb)
            if not px:
                break
            if len(px) != fb:
                raise EncodeError("%s: frame %d decodes cut short" % (path, n))
            if n >= src.frames:
                raise EncodeError("%s decodes more frames than the %d of its source" % (path, src.frames))
            if again is not None:
                big, add = _differ(px, next(again))
                if big > MAX_DIFF or add > MEAN_DIFF * fb:
                    raise EncodeError("%s: frame %d is too far from its source (a pixel %d gray levels away, %.2f on average)" % (
                        path, n, big, add / fb))
                top, total = max(top, big), total + add
            elif compare:
                h.update(px)
            n += 1
            if say and n % 25 == 0:
                say("check", n, src.frames)
        if again is not None and n == src.frames:
            next(again, None)   # (to its end: that is where it says that the source did not read twice the same)
    except BaseException:
        run.end(kill=True)
        raise
    finally:
        if again is not None:
            again.close()
    rc, said = run.end()
    if rc != 0:
        raise EncodeError("ffmpeg ended with %d while %s was decoded: %s" % (rc, path, said or "it said nothing"))
    if n != src.frames:
        raise EncodeError("%s decodes %d frames, its source holds %d" % (path, n, src.frames))
    if not compare:
        return None, None
    if again is None:
        if h.hexdigest() != fed:
            raise EncodeError("%s does not decode to the 8 high bits of its source" % path)
        return 0, 0.0
    return top, round(total / (fb * n), 4)


# ------------------------------------------------------------------------------------------------------------------ #
# One video
# ------------------------------------------------------------------------------------------------------------------ #

def _refuse_read_only(folder):
    host.announce(folder)   # (said first, asked second: who marks the folder read only meanwhile sees it and waits)
    closed = host.refusal(folder)
    if closed:
        raise EncodeError(closed)


def _drop(folder, part):
    """Removes a file this call made, unless the folder became read only meanwhile (it is then left)."""
    with host.writing(folder):
        try:
            if host.read_only(folder):
                return
        except Exception:   # noqa: BLE001 (a host that cannot say: as read only, and the error that brought here is the one told)
            return
        try:
            os.remove(part)
        except OSError:
            pass


def _name(part, dst, named):
    """Gives its name to the video without ever replacing a file: a hard link fails when the name is taken (a
    rename would replace it). Where the file system has no hard links (exFAT) the name is looked at, then given.
    named: a list that gets the name as soon as this call gave it (what an interruption then has to remove)."""
    try:
        os.link(part, dst)
        named.append(dst)
    except FileExistsError:
        raise EncodeError("%s exists: nothing is replaced" % dst)
    except OSError:
        if os.path.lexists(dst):
            raise EncodeError("%s exists: nothing is replaced" % dst)
        os.rename(part, dst)
        named.append(dst)
        return
    try:
        os.unlink(part)
    except OSError:   # (the video has its name: its other name is what a stop leaves, removed by the next call here)
        pass


def video_path(src):
    """Where the video of a file of raw frames goes: next to it, the same name."""
    return os.path.splitext(src)[0] + EXT


def encode_file(src, quality, speed="superfast", check="read", geometry=None, fps=25.0, threads=THREADS, dst=None, stop=None, say=None, check_threads=None):
    """Encodes the file of raw frames src (its .csv next to it) into dst (default: the same name in .mkv next to
    it), checked at the level asked. geometry: (width, height, pixel format) of a .bin. stop(): true when the caller
    wants it to end (Stopped is raised, nothing is left). say(step, done, total): how far it went. check_threads: those that
    decode the video when it is checked (as many as encode it when not given).

    Returns the sheet of the video (see docs/video-format.md). EncodeError when it cannot be made or does not pass
    its check: nothing is left then (but in a folder marked read only meanwhile, where nothing is removed either),
    and the raw file is as it was in every case."""
    if quality not in QUALITIES or speed not in SPEEDS or check not in CHECKS:
        raise EncodeError("quality %r, speed %r, check %r: not offered" % (quality, speed, check))
    check_threads = threads if check_threads is None else check_threads
    if any(type(t) is not int or not 1 <= t <= 64 for t in (threads, check_threads)) or not isinstance(fps, (int, float)) or not 1 <= fps <= 1000:
        raise EncodeError("threads %r and %r, frames per second %r: not possible" % (threads, check_threads, fps))
    src = os.path.abspath(src)
    dst = os.path.abspath(dst) if dst else video_path(src)
    if not dst.endswith(EXT):
        raise EncodeError("%s: a video is named %s" % (dst, EXT))
    folder, part = os.path.dirname(dst), dst + PART
    ff, fp = tools()
    source = Source(src, geometry)
    if os.path.lexists(dst):
        raise EncodeError("%s exists: nothing is replaced" % dst)
    _at("part")
    with host.writing(folder):
        _refuse_read_only(folder)
        try:
            if os.path.lexists(part):   # what a stop left (one program at a time encodes here)
                os.remove(part)
            open(part, "xb").close()
        except OSError as e:
            raise EncodeError("%s cannot be written: %s" % (part, e))
    named = []
    try:
        t0 = time.monotonic()
        _at("encode")
        fed = _feed(command(ff, source.w, source.h, fps, quality, speed, threads, part), source, folder, stop, say)
        t1 = time.monotonic()
        _at("sync")
        _go_on(stop, folder, 0, "%s was encoded" % src)
        size, digest, state = _on_disk(part)
        _at("check")
        _probe(fp, part, source)
        top = mean = None
        if check != "count":
            top, mean = _decode(ff, part, source, check_threads, fed, quality, check == "compare", folder, stop, say)
        t2 = time.monotonic()
        if not source.unchanged():
            raise EncodeError("%s or its .csv changed while it was encoded (still being written?)" % src)
        _at("name")
        with host.writing(folder):
            _refuse_read_only(folder)
            if _state(part) != state:
                raise EncodeError("%s changed after it was checked" % part)
            _name(part, dst, named)
        _at("named")
        try:
            events._sync_dir(folder)
        except events.EventError as e:
            raise EncodeError(str(e))
    except BaseException as e:
        # nothing is left: the temporary file, and the video when its name is not known to be on the disk (the
        # caller has no sheet of it, and the next call would be refused its name)
        for p in [part] + named:
            if os.path.lexists(p):
                _drop(folder, p)
        if isinstance(e, OSError):
            raise EncodeError("%s could not be encoded: %s" % (src, e))
        raise
    sheet = {"version": VERSION, "file": os.path.basename(dst), "bytes": size, "sha256": digest,
             "container": "matroska", "codec": "h264", "quality": quality, "crf": QUALITIES[quality], "speed": speed,
             "keyint": KEYINT, "frames": source.frames, "width": source.w, "height": source.h, "fps": float(fps), "bits": 8,
             "pixels_sha256": fed,
             "source": {"file": os.path.basename(src), "bytes": source.stat[0], "pixel_format": source.fmt,
                        "bits": BITS[source.fmt], "shift": BITS[source.fmt] - 8, "frame_bytes": source.fb},
             "check": {"level": check}, "seconds": {"encode": round(t1 - t0, 3), "check": round(t2 - t1, 3)},
             "encoder": ffmpeg_version(ff)}
    if source.sha256:
        sheet["source"]["sha256"] = source.sha256
    if top is not None:
        sheet["check"].update(max_diff=top, mean_diff=mean)
    return sheet


def main(argv=None):
    """python3 -m meteorlink.recording.encode FILE QUALITY SPEED...: a video of FILE (a closed .binz) at each speed, compared with it, then
    removed: how long each one took, a line of JSON for each. What Start measures the encoder with (campaign/codec.py)."""
    import argparse
    import json
    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("file")
    ap.add_argument("quality", choices=list(QUALITIES))
    ap.add_argument("speeds", nargs="+", choices=SPEEDS)
    ap.add_argument("--fps", type=float, default=25.0)
    ap.add_argument("--with-parent", type=int, metavar="PID", help="end once this program is no more the child of that process")
    a = ap.parse_args(argv)
    dst = os.path.splitext(os.path.abspath(a.file))[0] + "_measure" + EXT
    for speed in a.speeds:
        print(json.dumps({"start": speed}), flush=True)
        try:
            s = encode_file(a.file, a.quality, speed, check="compare", fps=a.fps, dst=dst,
                            stop=lambda: a.with_parent is not None and os.getppid() != a.with_parent)
        except EncodeError as e:
            print(e, file=sys.stderr)
            return 1
        os.remove(dst)
        print(json.dumps({"speed": speed, "frames": s["frames"], "bytes": s["bytes"], "seconds": sum(s["seconds"].values()), "check": s["check"]}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
