"""Segments and events encoded in a video (seg_<UTC>.mkv, evt_….mkv: docs/video-format.md), read frame by frame.

A segment is then three possible files under one name: seg_X.bin (raw), seg_X.binz (the same, compressed without
loss) and seg_X.mkv (its 8, 10 or 12 high bits in a video, written by encode.py, which never leaves a video that was
not checked under that name). The raw one is read when it is there; the video is the segment once the raw one was
removed. Frame k of the video is row k of the .csv next to it: nothing here reads a time in the video.

A frame is given in gray, as pixel_format() says: 8 bits ("Mono8", width x height bytes), or the 10 or 12 high bits in little
endian 16-bit words ("Mono10", "Mono12"); H.264, H.265 and FFV1 are read the same way. ffmpeg decodes a block of frames at
a time, from a key frame to a later one (BLOCK frames at most; where the key frames are is read in the file), and the
last blocks are kept in memory (KEPT_BYTES at most, for the whole process). A block takes most of a second on a small
machine: several requests for the same one share its decoding, and a playback has the next ones decoded ahead
(read_ahead), RUN at a time by one ffmpeg: starting it costs a good part of a block. A page that stands on a
frame has the blocks it would play made ready too, and is told how far they are (prepare).

Exactness comes first: a frame is never another one. Before anything is decoded ffprobe lists the frames of the
file with the time written for each (one pass, nothing decoded, kept while the file does not change): there must
be as many as the .csv has rows, each at its own time, the first at 0 and all as far apart from each other (as
encode.py writes them: a time that changed in the file is seen by that). ffmpeg is then sent between the time of the frame before
and the one of the first frame wanted, or inside the group of frames that starts there when it is a key frame (_jump),
by times read in the file (no frame rate is trusted), gives the frames as
they are (none repeated nor dropped), stops at the first thing that does not decode, and must end by itself
without a word after exactly the frames asked; it writes aside the time of each frame it gave, and those must
be the times of the frames asked. Anything else is a VideoError, whose text names the file without its folder.
What this cannot see: pixels whose bytes changed and still decode without an error (the SHA-256 of the file is
in the record of who encoded it).

How many frames a segment holds: the rows of its .csv, which costs a small file to read; what ffprobe counts
when there is no .csv.

ffmpeg and ffprobe are programs apart, found on the PATH; they get their arguments as a list, never through a shell.
"""

import array
import bisect
import collections
import json
import math
import mmap
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from meteorlink.recording import segz

EXT = ".mkv"
BLOCK = 25                     # frames decoded at once, at most: from a key frame to a later one
BLOCK_BYTES = 80 * 2 ** 20     # ... and at most this many bytes (25 frames of 2048 x 1536; a larger image: fewer at once)
KEPT_BYTES = 5 * BLOCK_BYTES   # blocks kept in memory, in bytes: five large ones (a playback needs its own and three ahead)
RUN = 2                        # blocks decoded ahead by one ffmpeg, when they follow each other
USE_S = 2.0                    # s: a block stays in use this long after a frame of it was given
AHEAD_S = 1.0                  # s: ... and one made ahead this long after a playback came nearer (longer, a page that jumps would wait)
PROBE_TIMEOUT = 60
PROBE_BYTES_S = 20e6           # ... and the time a slow disk takes to give the whole file
DECODE_TIMEOUT = 60
_LOCK = threading.Lock()
_BLOCKS = {}                   # (path, size, mtime_ns, w, h, first frame, frames, frames of the file, bytes of a frame) -> ([frames], in use until)
_KEPT = [0]
_RUNNING = {}                  # the same key -> _Decoding: the blocks being decoded now
_WANTED = collections.OrderedDict()   # the same key -> whether a playback asks: the blocks to decode ahead, the oldest
# wish first; or (path, size, mtime_ns) -> whether a playback asks: a file whose layout is to be read before its blocks are known
WANTED_KEPT = 4
_NOT_AHEAD = collections.OrderedDict()   # the same key -> when: blocks that could not be decoded ahead, not tried again before FAILED_S
_AHEAD = [False]               # whether the thread that decodes ahead runs
_LAYOUTS = collections.OrderedDict()  # path -> ((size, mtime_ns), (w, h, the times of its frames, its key frames, its blocks, codec, bits)), the newest last
LAYOUTS_KEPT = 64              # (a few tens of kB each)
REGULAR_S = 0.0015             # s: how much the time between two frames may vary in a video (written in whole ms)
END_TIMEOUT = 10               # s: ffmpeg has given its frames and is to end
_ASTRAY = [False]              # whether the ffmpeg of this machine went elsewhere than _jump sent it: not tried again
CODECS = {"h264": "H.264", "hevc": "H.265", "ffv1": "FFV1"}   # the ones encode.py makes, as ffprobe names them, and their names
WORDS = (10, 12)               # the bits that take a 16-bit word per pixel
_KINDS = {}                    # path -> ((size, mtime_ns), (codec, bits)): videos whose header alone was read
_COUNTS = {}                   # path -> ((size, mtime_ns, size of the .csv, its mtime_ns), frames)
_MAX = 65536                   # entries of it (a night has a few hundred segments, a list of nights counts them all)
_FAILED = {}                   # path -> ((sizes and dates), when): a video without .csv that ffprobe could not count
FAILED_S = 60                  # ... is not counted again before this long


class VideoError(ValueError):
    """A video that cannot be read as the frames of its segment."""


def is_video(path):
    return path.endswith(EXT)


def tools():
    """(ffmpeg, ffprobe) paths, None for one that is not installed."""
    return shutil.which("ffmpeg"), shutil.which("ffprobe")


def _arg(path):
    return path if os.path.isabs(path) else os.path.join(".", path)   # never read as an option


def list_segments(folder, both=False):
    """As segz.list_segments, with the segments that are videos: one file per segment in time order, the raw one
    when it is there, else the .binz, else the .mkv. both=True: every file, for the sizes on disk."""
    best, every = {}, []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    rank = {".bin": 0, segz.EXT: 1, EXT: 2}
    for name in names:
        st, ext = os.path.splitext(name)
        if name.startswith("seg_") and ext in rank:
            every.append(name)
            if st not in best or rank[ext] < rank[os.path.splitext(best[st])[1]]:
                best[st] = name
    return [os.path.join(folder, n) for n in (sorted(every) if both else [best[s] for s in sorted(best)])]


def _sig(path):
    st = os.stat(path)
    return st.st_size, st.st_mtime_ns


def _layout(path):
    """(width, height, the time written in the video for each of its frames, in the order they are shown, the ranks of
    its key frames, 0 first, where its blocks start, its codec, its bits) from ONE pass of ffprobe over the file (its packets are listed, nothing is decoded). VideoError when ffprobe is not
    installed, says anything, or lists frames without a time or two at the same time: such a file is not read."""
    sig = _sig(path)
    with _LOCK:
        hit = _LAYOUTS.get(path)
        if hit and hit[0] == sig:
            _LAYOUTS.move_to_end(path)
            return hit[1]
    fp = tools()[1]
    if not fp:
        raise VideoError("ffprobe is not installed: no encoded segment can be read")
    cmd = [fp, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,codec_name,pix_fmt:packet=pts_time,flags",
           "-of", "json", "-f", "matroska", _arg(path)]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=PROBE_TIMEOUT + sig[0] / PROBE_BYTES_S, stdin=subprocess.DEVNULL)
        j = json.loads(out.stdout or b"{}")
        st = (j.get("streams") or [{}])[0]
        w, h = int(st.get("width") or 0), int(st.get("height") or 0)
        packets = sorted((float(p["pts_time"]), str(p.get("flags", "")).startswith("K")) for p in j.get("packets") or [])
        pts = array.array("d", (t for t, _ in packets))
        keys = array.array("l", [0] + [i for i, (_, key) in enumerate(packets) if key and i])
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as e:
        raise VideoError("%s: ffprobe could not read it (%s)" % (os.path.basename(path), type(e).__name__))
    said = _plain(out.stderr, path)
    if out.returncode or said:
        raise VideoError("%s: ffprobe: %s" % (os.path.basename(path), said[-200:] or "exit status %d" % out.returncode))
    if not (w and h and len(pts)) or any(b <= a for a, b in zip(pts, pts[1:])) or not all(map(math.isfinite, pts)):
        raise VideoError("%s is not a video whose frames can be told apart" % os.path.basename(path))
    gaps = [b - a for a, b in zip(pts, pts[1:])]
    if gaps and min(gaps) < 2 * REGULAR_S:   # (more than 300 frames per second: the check below would see nothing)
        raise VideoError("%s: its frames are %.4f s apart: too close to be told apart surely" % (os.path.basename(path), min(gaps)))
    if gaps and max(gaps) - min(gaps) > REGULAR_S:
        # (encode.py writes its frames at a constant rate. A time that changed in the file would put a frame at the
        # rank of another one in this list, and the frames after it would each be taken for their neighbour.)
        raise VideoError("%s: the times of its frames are not regular (%.4f to %.4f s apart): not a video of a segment"
                         % (os.path.basename(path), min(gaps), max(gaps)))
    if pts[0] != 0:   # (as encode.py writes them; ffmpeg counts a place asked from the start of the file)
        raise VideoError("%s: its first frame is at %.3f s, not at 0: not a video of a segment" % (os.path.basename(path), pts[0]))
    got = (w, h, pts, keys, {}) + _kind(st)
    with _LOCK:
        _LAYOUTS[path] = (sig, got)
        while len(_LAYOUTS) > LAYOUTS_KEPT:
            _LAYOUTS.popitem(last=False)
    return got


def _kind(stream):
    """(codec, bits) of what ffprobe says of a stream: gray10le, yuv420p10le..."""
    m = re.search(r"(\d\d)[lb]e$", str(stream.get("pix_fmt") or ""))
    return str(stream.get("codec_name") or ""), int(m.group(1)) if m and int(m.group(1)) in WORDS else 8


def kind(path):
    """(codec as ffprobe names it, bits) of a video: what was read of it, else its header only (kept, by size and date).
    VideoError when it cannot be told."""
    sig = _sig(path)
    with _LOCK:
        hit = _LAYOUTS.get(path)
        if hit and hit[0] == sig:
            return hit[1][5:7]
        hit = _KINDS.get(path)
        if hit and hit[0] == sig:
            return hit[1]
    fp = tools()[1]
    if not fp:
        raise VideoError("ffprobe is not installed: no encoded segment can be read")
    try:
        out = subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,pix_fmt", "-of", "json", "-f", "matroska", _arg(path)],
                             capture_output=True, timeout=PROBE_TIMEOUT, stdin=subprocess.DEVNULL)
        got = _kind(json.loads(out.stdout or b"{}")["streams"][0])
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError) as e:
        raise VideoError("%s: ffprobe could not read it (%s)" % (os.path.basename(path), type(e).__name__))
    with _LOCK:
        if len(_KINDS) >= _MAX:
            _KINDS.clear()
        _KINDS[path] = (sig, got)
    return got


def pixel_format(path):
    """How the frames of a video are given: "Mono8", "Mono10" or "Mono12". VideoError when it cannot be told."""
    return "Mono%d" % kind(path)[1]


def frame_size(w, h, bits):
    """Bytes of a frame given."""
    return w * h * (1 if bits == 8 else 2)


def _plain(text, path, *more):
    """What ffmpeg or ffprobe said, without the folder of the video nor the other paths given: an error may be shown
    to a visitor."""
    text = text.decode("utf-8", "replace").strip()
    for p in (os.path.dirname(os.path.abspath(path)), os.path.dirname(_arg(path))) + more:
        if p and p not in (".", os.sep):
            text = text.replace(p, "…")
    return text


def probe(path):
    """{w, h, frames} of a video, as the file itself says (ffprobe). VideoError when it cannot be read."""
    w, h, pts = _layout(path)[:3]
    return {"w": w, "h": h, "frames": len(pts)}


def _csv_rows(path):
    """How many rows the .csv of a segment holds (its first line names the columns), None when it has no .csv."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    lines = data.split(b"\n")
    if lines and not lines[-1]:
        lines.pop()
    return max(0, len(lines) - 1)


def frame_count(path):
    """How many frames a video segment holds: the rows of its .csv (whoever asks for a frame is told when the video
    does not hold as many), else what ffprobe counts in the file. 0 when neither can tell (asked again next time)."""
    csv = segz.csv_path(path)
    try:
        sig = _sig(path)
    except OSError:
        return 0
    try:
        sig += _sig(csv)
    except OSError:
        sig += (-1, 0)
    with _LOCK:
        hit = _COUNTS.get(path)
    if hit and hit[0] == sig:
        return hit[1]
    n = _csv_rows(csv) if sig[2] >= 0 else None
    if n is None:
        with _LOCK:
            bad = _FAILED.get(path)
        if bad and bad[0] == sig and 0 <= time.monotonic() - bad[1] < FAILED_S:
            return 0
        try:
            n = len(_layout(path)[2])
        except (VideoError, OSError):
            with _LOCK:   # (not asked again at every look of its night: ffprobe reads the whole file)
                _FAILED[path] = (sig, time.monotonic())
                while len(_FAILED) > 256:
                    _FAILED.pop(next(iter(_FAILED)))
            return 0
    with _LOCK:
        if len(_COUNTS) >= _MAX:
            _COUNTS.clear()
        _COUNTS[path] = (sig, n)
    return n


def _seek(pts, k0):
    """Where ffmpeg is sent for frame k0: between the time of the frame before and its own."""
    return (pts[k0 - 1] + pts[k0]) / 2


SEEK_BACK = 0.1304   # s: where a video has B-frames ffmpeg goes this much before the place asked (3 frames of a 23 fps film)


def _jump(pts, keys, k0):
    """Where ffmpeg is sent to start AT frame k0, a key frame, without decoding the group before it (a third of the
    time of a block): inside its group, with or without the step back of ffmpeg. None when k0 is no key frame, or
    starts a group too short to be sure."""
    i = bisect.bisect_left(keys, k0)
    if not k0 or i == len(keys) or keys[i] != k0:
        return None
    lasts = pts[keys[i + 1] if i + 1 < len(keys) else len(pts) - 1] - pts[k0]
    return pts[k0] + (SEEK_BACK + lasts) / 2 if lasts > 1.5 * SEEK_BACK else None


class _Run:
    """One ffmpeg that decodes `count` frames of a video from frame k0, and the verdict on what it gave.

    The frames come out as they are in the file (none made up nor dropped), from a place read in the file;
    whatever does not decode ends ffmpeg with an error. ffmpeg writes them twice: their bytes on its output, and
    the time of each in a small file of the system's temporary folder (never next to the video). end() compares
    those times with the ones of the frames asked: frames that are right in number but come from another place
    (an index that sent ffmpeg too far) are an error like any other."""

    def __init__(self, path, w, h, k0, count, at=None):
        """at: the place of _jump, the frames from the key frame before it on; None: the frames from the time of k0 on."""
        self.path, self.name, self.count = path, os.path.basename(path), count
        self.proc = self.said = self.marks = None
        ff = tools()[0]
        if not ff:
            raise VideoError("ffmpeg is not installed: no encoded segment can be read")
        vw, vh, pts, _, _, _, self.bits = _layout(path)
        self.fb = frame_size(w, h, self.bits)
        if (vw, vh) != (w, h):
            raise VideoError("%s: an image of %d x %d, its night says %d x %d" % (self.name, vw, vh, w, h))
        total = frame_count(path)
        if len(pts) != total:   # which frame goes with which row cannot be told
            raise VideoError("%s: %d frames in the video, %d rows in its .csv" % (self.name, len(pts), total))
        if not (0 <= k0 and count >= 1 and k0 + count <= total):
            raise VideoError("%s: frames %d to %d out of its %d" % (self.name, k0, k0 + count - 1, total))
        self.expect = pts[k0:k0 + count]
        self.gap = min([b - a for a, b in zip(pts, pts[1:])] or [1.0])
        try:
            fd, self.marks = tempfile.mkstemp(prefix="meteorlink-vidseg-", suffix=".txt")
            os.close(fd)
            self.said = tempfile.TemporaryFile()   # (a file, not a pipe: nobody reads it while the frames come)
            out = ["-map", "0:v:0", "-fps_mode", "passthrough", "-enc_time_base", "1:1000000", "-frames:v", str(count), "-pix_fmt", "gray" if self.bits == 8 else "gray%dle" % self.bits]
            cmd = [ff, "-v", "error", "-nostdin", "-y", "-xerror", "-err_detect", "explode"]
            if k0:   # (before -i: ffmpeg goes to the key frame before and gives the frames from this time on)
                cmd += ["-ss", "%.6f" % _seek(pts, k0)] if at is None else ["-noaccurate_seek", "-ss", "%.6f" % at]
            # -copyts: the times of the file are those written with the frames; enc_time_base: fine enough for them
            cmd += ["-copyts", "-f", "matroska", "-i", _arg(path)] + out + ["-f", "rawvideo", "-"] + out + ["-f", "framecrc", self.marks]
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, stderr=self.said)
        except OSError as e:
            self.close()
            raise VideoError("%s: ffmpeg could not be started (%s)" % (self.name, type(e).__name__))
        except BaseException:
            self.close()
            raise

    def close(self):
        """Ends ffmpeg and removes what this run made (its two temporary files, none of them in a night)."""
        if self.proc is not None:
            self.proc.kill()
            self.proc.wait()
            self.proc.stdout.close()
        if self.said is not None:
            self.said.close()
        if self.marks is not None:
            try:
                os.unlink(self.marks)
            except OSError:
                pass
            self.marks = None

    def guard(self, seconds):
        """A timer that ends ffmpeg after this long, started; VideoError when the system gives no thread for it."""
        t = threading.Timer(seconds, self.proc.kill)
        t.daemon = True
        try:
            t.start()
        except RuntimeError as e:
            self.close()
            raise VideoError("%s: not decoded (%s)" % (self.name, e))
        return t

    def _times(self):
        """The times ffmpeg wrote for the frames it gave, in seconds."""
        tb, out = None, []
        with open(self.marks, "rb") as f:
            for line in f.read(4 * 2 ** 20).decode("ascii", "replace").splitlines():
                if line.startswith("#tb 0:"):
                    a, b = line.split(":", 1)[1].strip().split("/")
                    tb = int(a) / int(b)
                elif line and not line.startswith("#"):
                    out.append(int(line.split(",")[2]) * tb)   # (stream, dts, pts, duration, size, checksum)
        return out

    def end(self, got):
        """The verdict once `got` frames were taken: VideoError unless ffmpeg gave all the frames asked and nothing
        more, ended by itself without an error, said nothing, and wrote for each the time of the frame asked."""
        guard = self.guard(END_TIMEOUT)   # (an ffmpeg that neither ends nor closes its output)
        try:
            more = self.proc.stdout.read(1) if got == self.count else b""
            try:
                rc = self.proc.wait(timeout=END_TIMEOUT)
            except subprocess.TimeoutExpired:
                rc = None
            self.said.seek(0)
            text = _plain(self.said.read(65536), self.path, os.path.dirname(self.marks or "") or tempfile.gettempdir())
            try:
                times = self._times() if rc == 0 else []
            except (OSError, ValueError, TypeError, IndexError, ZeroDivisionError):
                times = []
        finally:
            guard.cancel()
            self.close()
        if got != self.count or more or rc != 0 or text:
            why = text[-200:] or ("%d frames given for %d asked" % (got + len(more), self.count) if got != self.count or more else
                                  "ffmpeg did not end" if rc is None else "ffmpeg ended with status %s" % rc)
            raise VideoError("%s: frame %s cannot be decoded: %s" % (self.name, got if got != self.count else "?", why))
        if len(times) != self.count or any(abs(t - e) > min(0.0004, self.gap / 4) for t, e in zip(times, self.expect)):
            raise VideoError("%s: cannot be decoded: ffmpeg gave frames of other times than the ones asked" % self.name)


def _decode(path, w, h, k0, count, made=None):
    """Frames k0 .. k0+count-1 of the video, each a buffer of frame_size() bytes. made: a list whose first item says how many came so far."""
    _, _, pts, keys = _layout(path)[:4]
    at = _jump(pts, keys, k0) if k0 < len(pts) and not _ASTRAY[0] else None
    if at is not None:
        try:
            return _take(_Run(path, w, h, k0, count, at), count, made)
        except VideoError:   # (an ffmpeg that goes elsewhere: its frames were refused. The sure way then, whose error is said)
            pass
    got = _take(_Run(path, w, h, k0, count), count, made)
    if at is not None:
        _ASTRAY[0] = True
    return got


def _take(run, count, made):
    guard = run.guard(DECODE_TIMEOUT)   # an ffmpeg that gives nothing more is ended, the read returns
    fb, out = run.fb, []
    try:
        while len(out) < count:
            frame = memoryview(mmap.mmap(-1, fb))   # (given back to the system as soon as its block leaves the memory:
            got = 0                                 # freed as usual, blocks of this size stayed in the process, twice KEPT_BYTES)
            while got < fb:
                n = run.proc.stdout.readinto(frame[got:])
                if not n:
                    break
                got += n
            if got < fb:
                break
            out.append(frame)
            if made is not None:
                made[0] = len(out)
    except BaseException:
        run.close()
        raise
    finally:
        guard.cancel()
    run.end(len(out))
    return out


class _Decoding:
    """A block being decoded: who asks for it meanwhile waits for it instead of decoding it too. made: how many frames
    the ffmpeg at work gave so far, `before` of them for the blocks before this one."""
    __slots__ = ("done", "got", "error", "made", "before")

    def __init__(self, made=None, before=0):
        self.done, self.got, self.error = threading.Event(), None, None
        self.made, self.before = made or [0], before


def _known(path):
    """The layout of a video when it was read already and the file did not change, else None: no program is run."""
    with _LOCK:
        hit = _LAYOUTS.get(path)
    return hit[1] if hit and hit[0] == _sig(path) else None


def _cuts(keys, total, size):
    """Where each block starts: on a key frame, with the whole groups of frames that fit in `size` (a noisy video may
    have key frames close to each other); elsewhere only inside a group longer than that."""
    cuts, at = array.array("l"), 0
    while at < total:
        cuts.append(at)
        end = at + size
        if end < total:
            key = keys[bisect.bisect_right(keys, end) - 1]
            end = key if key > at else end
        at = end
    return cuts


def _place(path, k, w, h, ask=True):
    """(key, first frame, frames) of the block that holds frame k. VideoError when there is no such frame. ask False:
    None when the layout of the file is not known yet (nothing is run to know it)."""
    total = frame_count(path)
    if not 0 <= k < total:
        raise VideoError("%s: frame %d out of its %d" % (os.path.basename(path), k, total))
    if ask and not tools()[0]:
        raise VideoError("ffmpeg is not installed: no encoded segment can be read")
    layout = _layout(path) if ask else _known(path)
    if layout is None:
        return None
    fb = frame_size(w, h, layout[6])
    size = max(1, min(BLOCK, BLOCK_BYTES // max(1, fb)))
    cuts = layout[4].get((total, size))
    if cuts is None:
        cuts = layout[4][total, size] = _cuts(layout[3], total, size)
    i = bisect.bisect_right(cuts, k) - 1
    k0, n = cuts[i], (cuts[i + 1] if i + 1 < len(cuts) else total) - cuts[i]
    return (path,) + _sig(path) + (w, h, k0, n, total, fb), k0, n


def _keep(key, got, until):
    """A block decoded takes its place in memory, in use until then; the ones out of use for the longest time leave
    (_LOCK held)."""
    _KEPT[0] += sum(map(len, got)) - sum(map(len, _BLOCKS.pop(key, ((), 0))[0]))
    _BLOCKS[key] = (got, until)
    while _KEPT[0] > KEPT_BYTES and len(_BLOCKS) > 1:
        old = min((k for k in _BLOCKS if k != key), key=lambda k: _BLOCKS[k][1])
        _KEPT[0] -= sum(map(len, _BLOCKS.pop(old)[0]))


def _block(key, path, w, h, k0, n):
    """The frames of a block: those in memory, else decoded now, by one thread however many ask (the Viewer asks for
    several frames of a block at once). VideoError, for all of them, when it cannot be decoded."""
    while True:
        with _LOCK:
            hit = _BLOCKS.get(key)
            if hit is not None:
                _BLOCKS[key] = (hit[0], time.monotonic() + USE_S)
                return hit[0]
            job = _RUNNING.get(key)
            mine = job is None
            if mine:
                job = _RUNNING[key] = _Decoding()
        if mine:
            try:
                got = _decode(path, w, h, k0, n, job.made)
                with _LOCK:
                    job.got = got
                    _keep(key, got, time.monotonic() + USE_S)
                return got
            except VideoError as e:
                job.error = str(e)
                raise
            finally:
                with _LOCK:
                    _RUNNING.pop(key, None)
                job.done.set()
        job.done.wait()   # (it ends: _decode has its own time limits)
        if job.got is not None:
            return job.got
        if job.error is not None:
            raise VideoError(job.error)
        # (that thread was stopped by something else than this block: this one tries)


def read_frame(path, k, w, h):
    """Frame k of a video segment, as pixel_format() says. VideoError when it cannot be decoded: never another
    frame in its place."""
    key, k0, n = _place(path, k, w, h)
    return bytes(_block(key, path, w, h, k0, n)[k - k0])


def span(path, k, w, h):
    """(first frame, frames) of the block that holds frame k, None when it is not known yet: the layout of the file
    was not read, or cannot be (read_ahead has it read)."""
    try:
        at = _place(path, k, w, h, ask=False)
    except (VideoError, OSError):
        return None
    return at and at[1:]


def _room(need):
    """Whether a block of `need` bytes made ahead takes the place of none in use (_LOCK held). Two playbacks at once
    would else push out each other's blocks, each decoded again and again."""
    need += sum(key[8] * key[6] for d in (_WANTED, _RUNNING) for key in d if len(key) > 3)
    if _KEPT[0] + need <= KEPT_BYTES:
        return True
    now = time.monotonic()
    return need + sum(sum(map(len, got)) for got, until in _BLOCKS.values() if until > now) <= KEPT_BYTES


def played(path, k, w, h):
    """A playback has gone past the block of frame k: its place may be taken at once."""
    try:
        at = _place(path, k, w, h, ask=False)
    except (VideoError, OSError):
        return
    with _LOCK:
        if at and at[0] in _BLOCKS:
            _BLOCKS[at[0]] = (_BLOCKS[at[0]][0], 0.0)


def _wish(path, k, w, h):
    """The key of what frame k needs next: its block, or the layout of its file while that is not known. None when
    there is no such frame."""
    try:
        at = _place(path, k, w, h, ask=False)
        return at[0] if at else (path,) + _sig(path)
    except (VideoError, OSError):
        return None


def _given_up(key):
    return time.monotonic() - _NOT_AHEAD.get(key, -FAILED_S) < FAILED_S


def held(path, k, w, h):
    """Whether nothing is to be asked for the block of frame k: in memory (it then stays in use, a playback comes to
    it), being decoded or wanted already, or impossible to decode ahead."""
    key = _wish(path, k, w, h)
    with _LOCK:
        hit = _BLOCKS.get(key)
        if hit is not None:
            _BLOCKS[key] = (hit[0], max(hit[1], time.monotonic() + AHEAD_S))
        return key is None or hit is not None or key in _RUNNING or key in _WANTED or _given_up(key)


def _want(keys, play):
    """These blocks are wanted ahead, in this order; a thread is started when none works."""
    with _LOCK:
        for key in keys:
            if key is None or key in _BLOCKS or key in _RUNNING or _given_up(key):
                continue
            if key in _WANTED:
                _WANTED[key] = _WANTED[key] or play
                continue
            if len(key) > 3 and not _room(key[8] * key[6]):
                continue
            _WANTED[key] = play
            while len(_WANTED) > WANTED_KEPT:   # the page went elsewhere: the oldest wish is dropped, a playback's last
                del _WANTED[next((x for x, p in _WANTED.items() if not p), next(iter(_WANTED)))]
        if _AHEAD[0] or not _WANTED:
            return
        _AHEAD[0] = True
    try:
        threading.Thread(target=_read_wanted, daemon=True, name="vidseg-ahead").start()
    except RuntimeError:   # (no thread left on the machine: the frames are decoded when they are asked)
        with _LOCK:
            _AHEAD[0] = False
            _WANTED.clear()


def read_ahead(places):
    """The blocks of these places [(path, k, w, h)] will be asked soon, in this order (a playback): decoded meanwhile by
    one thread for the whole process, as long as they push out none in use. No decoding is awaited and no error is
    said: who asks for a frame is told. While the layout of a file is not known, it is what is read: its blocks are
    to be asked again.
    That thread is started by who asks, whose priority it takes (Linux), and ends when nothing is wanted any more."""
    _want([_wish(*p) for p in places], True)


def prepare(places):
    """A page stands on a frame and may play from it: the blocks of these places [(path, k, w, h)] are made ready as
    read_ahead does, and what another place wanted so is dropped (not what a playback waits for). To be asked again until all is ready: returns
    how far it is, 0 to 1. A block that cannot be decoded counts as ready (who asks for its frames is told why)."""
    keys = list(dict.fromkeys(_wish(*p) for p in places))
    with _LOCK:
        for old in [key for key, play in _WANTED.items() if not play and key not in keys]:
            del _WANTED[old]
    _want(keys, False)
    made = of = 0
    with _LOCK:
        for key in keys:
            n = key[6] if key is not None and len(key) > 3 else BLOCK
            of += n
            job = _RUNNING.get(key)
            if key is None or key in _BLOCKS or _given_up(key):
                made += n
            elif job is not None:   # (the last frame counts once the block is checked)
                made += max(0, min(n - 1, job.made[0] - job.before))
    return made / of if of else 1.0


def _claim():
    """The next blocks to decode ahead, RUN at most and each after the other, marked as being decoded: (keys, their
    _Decoding, for a playback); None when nothing is wanted any more (_LOCK held)."""
    while _WANTED:
        key, play = _WANTED.popitem(last=False)
        if key in _BLOCKS or key in _RUNNING:   # (asked by a request meanwhile)
            continue
        keys = [key]
        while len(key) > 3 and len(keys) < RUN:
            nxt = next((x for x in _WANTED if x[:5] == key[:5] and len(x) > 3 and x[5] == keys[-1][5] + keys[-1][6]), None)
            if nxt is None or nxt in _BLOCKS or nxt in _RUNNING:
                break
            play = _WANTED.pop(nxt) or play
            keys.append(nxt)
        made, jobs = [0], []
        for x in keys:
            jobs.append(_Decoding(made, x[5] - key[5] if len(x) > 3 else 0))
            if len(x) > 3:
                _RUNNING[x] = jobs[-1]
        return keys, jobs, play
    return None


def _read_wanted():
    while True:
        with _LOCK:
            todo = _claim()
            if todo is None:
                _AHEAD[0] = False
                return
        keys, jobs, play = todo
        first = keys[0]
        try:
            if len(first) == 3:
                _layout(first[0])
                continue
            got = _decode(first[0], first[3], first[4], first[5], sum(x[6] for x in keys), jobs[0].made)
            with _LOCK:
                now = time.monotonic()
                for x, job in zip(keys, jobs):
                    job.got = got[job.before:job.before + x[6]]
                    # asked in a moment by a playback: in use. Made ready for who may play: kept as long as there is room
                    _keep(x, job.got, now + AHEAD_S if play else now)
        except Exception as e:   # not tried ahead again at once: a playback would ask at each of its frames
            if len(keys) == 1 and isinstance(e, VideoError):
                jobs[0].error = str(e)   # (of several blocks, which one is wrong is not known: who waits decodes its own)
            with _LOCK:
                for x in keys:
                    _NOT_AHEAD[x] = time.monotonic()
                    _NOT_AHEAD.move_to_end(x)
                while len(_NOT_AHEAD) > 256:
                    _NOT_AHEAD.popitem(last=False)
        finally:
            with _LOCK:
                for x in keys:
                    _RUNNING.pop(x, None)
            for job in jobs:
                job.done.set()


def frames(path, w, h, limit=None):
    """Every frame of a video segment, in order, as pixel_format() says (one ffmpeg: for work that goes through all of them).
    VideoError at the end when the video did not decode whole and without an error: what was given before is
    then not to be kept. limit: seconds after which ffmpeg is ended (none by default: it waits for who takes them)."""
    total = frame_count(path)
    if not total:
        raise VideoError("%s: how many frames it holds cannot be told" % os.path.basename(path))
    run = _Run(path, w, h, 0, total)
    guard = run.guard(limit) if limit else None
    fb, n = run.fb, 0
    try:
        while n < total:
            data = run.proc.stdout.read(fb)
            if len(data) < fb:
                break
            n += 1
            yield data
    except BaseException:   # (who took the frames went away, or failed: ffmpeg is ended, nothing more is said)
        run.close()
        raise
    finally:
        if guard:
            guard.cancel()
    run.end(n)


def forget():
    """Drops what is kept in memory (the tests; a program that is done with its videos)."""
    with _LOCK:
        _BLOCKS.clear()
        _KEPT[0] = 0
        _LAYOUTS.clear()
        _COUNTS.clear()
        _KINDS.clear()
        _FAILED.clear()
        _WANTED.clear()
        _NOT_AHEAD.clear()
        _ASTRAY[0] = False
