"""Videos: a folder of video files (H.264, H.265, MPEG-1/4, MJPEG, FFV1, AVI Y800, ...), read through ffmpeg. Many
recorded meteor datasets are in such files.

One file is one piece of the session (a segment of the timeline of the viewer); its frames follow those of the file
before. What is known of each file comes from ffprobe (size, frame rate, number of frames, pixel format, the time
written in it; kept per file, read again when the file changes); its frames are decoded by ffmpeg, as 8-bit gray
(Mono8), a block of frames at a time (BLOCK_BYTES at most), the last blocks kept in memory (KEPT_BYTES at most).

Finding frame k: in a container with an index (MP4, MKV, MOV, AVI, MPG, WebM...) ffmpeg seeks before decoding (fast,
exact to the frame). A transport stream (.ts, .mts, .m2ts) or a bare stream (.h264, .h265, .mjpeg) has no index and
ffmpeg's seek there lands on the wrong frame: such a file is decoded from its start, the frames before k dropped
inside ffmpeg, and the process is kept to read on (the viewer goes forward); going back starts again from the start.
Exact, slower on long files.

The time of the first frame of a file: the creation_time written in it; else a date and time in its name
(20251213_213015, 2025-12-13T21-30-15...); else the date of the file, said approximate (`time_from`).

ffmpeg and ffprobe are programs apart, found on the PATH (without them a folder of videos is not read). They get
their arguments as a list, never through a shell; a file name starting with "-" is given with its folder.
"""

import calendar
import json
import os
import re
import shutil
import subprocess
import threading
import time

OURS_RE = re.compile(r"^(seg|evt)_.+\.mkv$")


def _video(folder, n):
    """True when the file n of a folder is a video of a recording: one of the extensions read, and not a segment or
    an event of ours that was encoded (seg_….mkv or evt_….mkv with its .csv: recording/vidseg.py reads those, as
    part of their night)."""
    return bool(EXT_RE.match(n)) and not (OURS_RE.match(n) and os.path.exists(os.path.join(folder, os.path.splitext(n)[0] + ".csv")))


EXT_RE = re.compile(r"^[^.].*\.(mp4|m4v|mov|mkv|avi|mpg|mpeg|mts|m2ts|ts|webm|h264|264|h265|265|hevc|mjpeg|mjpg|wmv|flv)$", re.IGNORECASE)
BLOCK = 32                     # frames decoded at once, at most
BLOCK_BYTES = 64 * 2 ** 20     # ... and at most this many bytes (a 4K frame is 8 MB: 8 frames)
KEPT_BYTES = 256 * 2 ** 20     # blocks kept in memory per session, in bytes
NO_INDEX_RE = re.compile(r".*\.(ts|mts|m2ts|h264|264|h265|265|hevc|mjpeg|mjpg)$", re.IGNORECASE)   # no seek: read from the start
FORWARD_MAX = 5000             # a kept reader goes forward this many frames at most (else: from the start again)
_PROBED = {}                   # (path, size, mtime) -> what ffprobe said: a folder read again probes only what changed
_PROBED_MAX = 4096
_PROBE_LOCK = threading.Lock()
PROBE_TIMEOUT = 60
DECODE_TIMEOUT = 60
# a date and time in a file name: 20251213_213015, 2025-12-13_21-30-15, 2025-12-13T21:30:15, with or without separators
NAME_TIME_RE = re.compile(r"(?<!\d)(\d{4})[-_.]?(\d{2})[-_.]?(\d{2})[T_\- .]?(\d{2})[-_:.h]?(\d{2})[-_:.m]?(\d{2})(?:[._](\d{1,6}))?(?!\d)")


def tools():
    """(ffmpeg, ffprobe) paths, None for one that is not installed."""
    return shutil.which("ffmpeg"), shutil.which("ffprobe")


def _arg(path):
    return path if os.path.isabs(path) else os.path.join(".", path)   # never read as an option


def _rate(v):
    try:
        a, b = (v or "0/0").split("/")
        return float(a) / float(b) if float(b) else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


def _iso(v):
    """Seconds UTC of an ISO time of ffprobe ("2025-12-13T21:30:15.000000Z"), None when it is not one."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?", v or "")
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups()[:6])
    if y < 1990:   # 1970, 1904: a camera that did not know the date
        return None
    return calendar.timegm((y, mo, d, h, mi, s)) + (float("0." + m.group(7)) if m.group(7) else 0.0)


def name_time(name):
    m = NAME_TIME_RE.search(name)
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups()[:6])
    if not (1990 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31 and h < 24 and mi < 60 and s < 61):
        return None
    return calendar.timegm((y, mo, d, h, mi, s)) + (float("0." + m.group(7)) if m.group(7) else 0.0)


def probe_file(path):
    """What ffprobe says of one video file: {w, h, fps, frames, pix_fmt, codec, utc, time_from}. ValueError when it is
    not a video ffprobe reads. Kept while the file does not change."""
    st = os.stat(path)
    key = (path, st.st_size, st.st_mtime_ns)
    with _PROBE_LOCK:
        hit = _PROBED.get(key)
    if hit is not None:
        if isinstance(hit, str):
            raise ValueError(hit)
        return dict(hit)
    try:
        got = _probe_file(path)
    except ValueError as e:
        got = str(e)
    with _PROBE_LOCK:
        if len(_PROBED) >= _PROBED_MAX:
            _PROBED.clear()
        _PROBED[key] = got
    if isinstance(got, str):
        raise ValueError(got)
    return dict(got)


def _probe_file(path):
    _, fp = tools()
    if not fp:
        raise ValueError("ffprobe is not installed: no video can be read")
    cmd = [fp, "-v", "error", "-select_streams", "v:0", "-show_entries",
           "stream=width,height,avg_frame_rate,r_frame_rate,nb_frames,pix_fmt,codec_name,duration:stream_tags=creation_time:"
           "format=duration:format_tags=creation_time", "-of", "json", _arg(path)]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=PROBE_TIMEOUT, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError("ffprobe could not read it: %s" % type(e).__name__)
    try:
        j = json.loads(out.stdout or b"{}")
    except ValueError:
        j = {}
    st = (j.get("streams") or [{}])[0]
    fmt = j.get("format") or {}
    w, h = int(st.get("width") or 0), int(st.get("height") or 0)
    if not (w and h):
        raise ValueError("not a video ffprobe reads")
    fps = _rate(st.get("avg_frame_rate")) or _rate(st.get("r_frame_rate")) or 25.0
    try:
        n = int(st.get("nb_frames") or 0)
    except ValueError:
        n = 0
    if not n:   # not written in the file: counted (the packets, not decoded)
        try:
            c = subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets",
                                "-of", "csv=p=0", _arg(path)], capture_output=True, timeout=PROBE_TIMEOUT * 5, stdin=subprocess.DEVNULL)
            n = int((c.stdout or b"0").split(b",")[0].strip() or 0)
        except (OSError, subprocess.SubprocessError, ValueError):
            n = 0
    if not n:
        dur = float(st.get("duration") or fmt.get("duration") or 0)
        n = int(round(dur * fps))
    if n <= 0:
        raise ValueError("no frame in it")
    tags = dict(fmt.get("tags") or {}, **(st.get("tags") or {}))
    utc, src = _iso(tags.get("creation_time")), "creation_time"
    if utc is None:
        utc, src = name_time(os.path.basename(path)), "name"
    if utc is None:
        utc, src = os.path.getmtime(path) - n / fps, "file date (approximate)"   # the date of a file is when it ended
    return {"w": w, "h": h, "fps": fps, "frames": n, "pix_fmt": st.get("pix_fmt") or "", "codec": st.get("codec_name") or "",
            "utc": utc, "time_from": src}


class File:
    def __init__(self, path):
        self.path, self.name = path, os.path.basename(path)
        m = probe_file(path)
        self.w, self.h, self.fps, self.frames = m["w"], m["h"], m["fps"], m["frames"]
        self.pix_fmt, self.codec, self.start, self.time_from = m["pix_fmt"], m["codec"], m["utc"], m["time_from"]

        self.seekable = not NO_INDEX_RE.match(self.name)
        self.reader, self.reader_k, self.reader_lock = None, 0, threading.Lock()   # a file without index: the process kept

    def _start(self, k0, count=None):
        """ffmpeg giving the frames of the file from k0 on (8-bit gray), count of them (None: to its end)."""
        ff, _ = tools()
        if not ff:
            raise ValueError("ffmpeg is not installed: no video can be read")
        cmd = [ff, "-v", "error", "-nostdin"]
        if k0 and self.seekable:
            cmd += ["-ss", "%.6f" % (k0 / self.fps)]   # before -i: a fast seek, exact to the frame where there is an index
        cmd += ["-i", _arg(self.path), "-map", "0:v:0"]
        if k0 and not self.seekable:   # no index: decoded from the start, the frames before k0 dropped in ffmpeg
            cmd += ["-vf", "select=gte(n\\,%d),setpts=N/FRAME_RATE/TB" % k0]   # times from 0 again: no frame repeated to fill
        if count is not None:
            cmd += ["-frames:v", str(count)]
        cmd += ["-f", "rawvideo", "-pix_fmt", "gray", "-"]
        try:
            return subprocess.Popen(cmd, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,   # a kept reader never blocks on its messages
                                    stderr=subprocess.PIPE if count is not None else subprocess.DEVNULL)
        except OSError as e:
            raise ValueError("ffmpeg could not decode %s: %s" % (self.name, type(e).__name__))

    def _read(self, proc, n, deadline):
        fb, out = self.w * self.h, []
        late = "ffmpeg took too long to decode %s" % self.name
        # the deadline also ends a read that waits on an ffmpeg that gives nothing more: it is killed, the read returns
        guard = threading.Timer(max(0.0, deadline - time.monotonic()), proc.kill)
        guard.daemon = True
        guard.start()
        try:
            while len(out) < n:
                if time.monotonic() > deadline:
                    raise ValueError(late)
                data = proc.stdout.read(fb)
                if len(data) < fb:
                    if time.monotonic() > deadline:
                        raise ValueError(late)
                    break
                out.append(data)
        finally:
            guard.cancel()
        return out

    def decode(self, k0, n):
        """Frames k0..k0+n-1 of the file, 8-bit gray, as a list of bytes (fewer at its end only). ValueError when
        ffmpeg fails before the end of the file: a frame is never another one."""
        deadline = time.monotonic() + DECODE_TIMEOUT
        if not self.seekable:
            return self._decode_forward(k0, n, deadline)
        proc = self._start(k0, n)
        try:
            got = self._read(proc, n, deadline)
        finally:
            proc.kill()
            _, err = proc.communicate()
        if len(got) < n and k0 + len(got) < self.frames and proc.returncode not in (0, -9):
            raise ValueError("ffmpeg could not decode %s at frame %d: %s" % (self.name, k0 + len(got), (err or b"").decode("utf-8", "replace")[-200:]))
        return got

    def _decode_forward(self, k0, n, deadline):
        with self.reader_lock:
            p = self.reader
            if p is None or p.poll() is not None or not (self.reader_k <= k0 <= self.reader_k + FORWARD_MAX):
                self.close()
                p, self.reader_k = self._start(k0), k0
                self.reader = p
            try:
                if k0 > self.reader_k:   # forward: the frames between read and dropped
                    skip = self._read(p, k0 - self.reader_k, deadline)
                    self.reader_k += len(skip)
                    if self.reader_k < k0:
                        return []
                got = self._read(p, n, deadline)
                self.reader_k += len(got)
            except BaseException:
                self.close()
                raise
            if len(got) < n and k0 + len(got) < self.frames - 1:   # stopped before its end
                self.close()
                if not got:
                    raise ValueError("ffmpeg could not decode %s at frame %d" % (self.name, k0))
            return got

    def __del__(self):   # a session read again (a file changed) or let go: its kept ffmpeg ends with it
        try:
            self.close()
        except Exception:   # noqa: BLE001 (at the end of the interpreter, anything may be gone)
            pass

    def close(self):
        p, self.reader = getattr(self, "reader", None), None
        if p is not None:
            p.kill()
            p.wait()
            for f in (p.stdout, p.stderr):
                if f:
                    f.close()

    def stream(self):
        """Every frame of the file, in order, 8-bit gray (one process: for the fingerprint)."""
        ff, _ = tools()
        if not ff:
            raise ValueError("ffmpeg is not installed: no video can be read")
        proc = subprocess.Popen([ff, "-v", "error", "-nostdin", "-i", _arg(self.path), "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        fb = self.w * self.h
        try:
            while True:
                data = proc.stdout.read(fb)
                if len(data) < fb:
                    break
                yield data
        finally:
            proc.kill()
            proc.wait()


class Session:
    kind = "frames"
    pixel_format = "Mono8"
    bit_depth = 8

    def __init__(self, path):
        self.path = path
        names = sorted(n for n in os.listdir(path) if _video(path, n) and os.path.isfile(os.path.join(path, n)))
        if not names:
            raise ValueError("no video file in %s" % path)
        files, self.skipped = [], []
        for n in names:
            try:
                files.append(File(os.path.join(path, n)))
            except (OSError, ValueError) as e:
                self.skipped.append((n, str(e)))
        if not files:
            raise ValueError("no readable video file in %s%s" % (path, ": " + self.skipped[0][1] if self.skipped else ""))
        sizes = {}
        for x in files:
            sizes[(x.w, x.h)] = sizes.get((x.w, x.h), 0) + 1
        size = max(sizes, key=lambda k: sizes[k])
        self.skipped += [(x.name, "%dx%d, not %dx%d as the others" % ((x.w, x.h) + size)) for x in files if (x.w, x.h) != size]
        self.skipped.sort()
        self.vids = sorted((x for x in files if (x.w, x.h) == size), key=lambda x: (x.start, x.name))
        self.width, self.height = size
        self.fps = self.vids[0].fps
        self.starts, n = [], 0
        for x in self.vids:
            self.starts.append(n)
            n += x.frames
        self.frames = n
        self.start_utc = self.vids[0].start
        self.end_utc = self.time_of(self.frames - 1)
        self.time_from = sorted({x.time_from for x in self.vids})
        self.lock, self.blocks, self.kept = threading.Lock(), {}, 0   # (file index, block) -> [frames], newest last; their bytes
        self.block = max(1, min(BLOCK, BLOCK_BYTES // (self.width * self.height)))   # frames a block

    def locate(self, i):
        self._check(i)
        import bisect
        b = bisect.bisect_right(self.starts, i) - 1
        return b, self.vids[b], i - self.starts[b]

    @property
    def pieces(self):   # the files of the session, in order (recording/rmsnight.py)
        return self.vids

    def piece_of(self, i):
        _, x, k = self.locate(i)
        return x, k

    def frame(self, i):
        """Frame i, 8-bit gray (width * height bytes)."""
        b, x, k = self.locate(i)
        B = self.block
        key = (b, k // B)
        with self.lock:
            got = self.blocks.pop(key, None)
            if got is not None:
                self.blocks[key] = got
        if got is None:
            got = x.decode(key[1] * B, B)
            with self.lock:
                old = self.blocks.pop(key, None)
                self.kept -= sum(map(len, old)) if old else 0
                self.blocks[key] = got
                self.kept += sum(map(len, got))
                while self.kept > KEPT_BYTES and len(self.blocks) > 1:
                    self.kept -= sum(map(len, self.blocks.pop(next(iter(self.blocks)))))
        j = k % B
        if j >= len(got):   # fewer frames decoded than counted (a count from the duration): the last one
            if not got:
                raise IndexError("frame %d of %s cannot be decoded" % (k, x.name))
            j = len(got) - 1
        return got[j]

    def pixels(self, i):
        data = self.frame(i)
        try:
            import numpy as np
            return np.frombuffer(data, np.uint8).astype(np.uint16).reshape(self.height, self.width)
        except ImportError:
            import array
            return array.array("H", list(data))

    def time_of(self, i):
        _, x, k = self.locate(i)
        return x.start + k / x.fps

    def index_at(self, utc):
        best = 0
        for b, x in enumerate(self.vids):
            if utc + 0.5 / x.fps >= x.start:
                best = b
        x = self.vids[best]
        return self.starts[best] + max(0, min(x.frames - 1, round((utc - x.start) * x.fps)))

    def tracks(self):
        return []

    def ground_truth(self):
        return []

    def summary_image(self):
        """(width, height, bytes): the middle frame of the session."""
        return self.width, self.height, self.frame(self.frames // 2)

    def chunks(self):
        """One piece per video file: [(name, first frame, frames, [path])]."""
        return [(x.name, self.starts[b], x.frames, [x.path]) for b, x in enumerate(self.vids)]

    def chunk_frames(self, name):
        x = next(x for x in self.vids if x.name == name)
        for k, data in enumerate(x.stream()):
            yield x.start + k / x.fps, data

    def files(self):
        """[(name, bytes)]: the video files of the folder (those set aside too), plain files only."""
        out = []
        for n in sorted(os.listdir(self.path)):
            p = os.path.join(self.path, n)
            if EXT_RE.match(n) and os.path.isfile(p) and not os.path.islink(p):
                out.append((n, os.path.getsize(p)))
        return out

    def _check(self, i):
        if not (isinstance(i, int) and 0 <= i < self.frames):
            raise IndexError("frame %r out of 0..%d" % (i, self.frames - 1))


class Reader:
    name = "video"
    description = "Video files (H.264, H.265, MPEG, MJPEG, FFV1, AVI...), read through ffmpeg as 8-bit gray frames"

    @staticmethod
    def probe(path):
        try:
            return os.path.isdir(path) and any(_video(path, n) for n in os.listdir(path))
        except OSError:
            return False

    @staticmethod
    def open(path):
        return Session(path)

