"""Videos: a folder of video files (H.264, H.265, MPEG-1/4, MJPEG, FFV1, AVI Y800, ...), read through ffmpeg. Most
of the datasets of the inventory of the laboratory are in such files (design, section 15.1).

One file is one piece of the session (a segment of the timeline of the viewer); its frames follow those of the file
before. What is known of each file comes from ffprobe (size, frame rate, number of frames, pixel format, the time
written in it); its frames are decoded by ffmpeg, as 8-bit gray (Mono8), a block of BLOCK frames at a time (one seek,
one process: the viewer asks the frames one after the other), the last blocks kept in memory.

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

EXT_RE = re.compile(r"^[^.].*\.(mp4|m4v|mov|mkv|avi|mpg|mpeg|mts|m2ts|ts|webm|h264|264|h265|265|hevc|mjpeg|mjpg|wmv|flv)$", re.IGNORECASE)
BLOCK = 32           # frames decoded at once
BLOCKS_KEPT = 6      # blocks kept in memory per session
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
    not a video ffprobe reads."""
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

    def decode(self, k0, n):
        """Frames k0..k0+n-1 of the file, 8-bit gray, as a list of bytes (fewer at its end)."""
        ff, _ = tools()
        if not ff:
            raise ValueError("ffmpeg is not installed: no video can be read")
        cmd = [ff, "-v", "error", "-nostdin"]
        if k0:
            cmd += ["-ss", "%.6f" % (k0 / self.fps)]   # before -i: a fast seek, exact to the frame (ffmpeg decodes from the key frame)
        cmd += ["-i", _arg(self.path), "-map", "0:v:0", "-frames:v", str(n), "-f", "rawvideo", "-pix_fmt", "gray", "-"]
        try:
            out = subprocess.run(cmd, capture_output=True, timeout=DECODE_TIMEOUT, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as e:
            raise ValueError("ffmpeg could not decode %s: %s" % (self.name, type(e).__name__))
        fb = self.w * self.h
        data = out.stdout or b""
        return [data[i:i + fb] for i in range(0, len(data) - fb + 1, fb)]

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
        names = sorted(n for n in os.listdir(path) if EXT_RE.match(n) and os.path.isfile(os.path.join(path, n)))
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
        self.lock, self.blocks = threading.Lock(), {}   # (file index, block) -> [frames], newest last

    def locate(self, i):
        self._check(i)
        import bisect
        b = bisect.bisect_right(self.starts, i) - 1
        return b, self.vids[b], i - self.starts[b]

    @property
    def pieces(self):   # the files of the session, in order (review/rmsnight.py)
        return self.vids

    def piece_of(self, i):
        _, x, k = self.locate(i)
        return x, k

    def frame(self, i):
        """Frame i, 8-bit gray (width * height bytes)."""
        b, x, k = self.locate(i)
        key = (b, k // BLOCK)
        with self.lock:
            got = self.blocks.pop(key, None)
            if got is not None:
                self.blocks[key] = got
        if got is None:
            got = x.decode(key[1] * BLOCK, BLOCK)
            with self.lock:
                self.blocks[key] = got
                while len(self.blocks) > BLOCKS_KEPT:
                    self.blocks.pop(next(iter(self.blocks)))
        j = k % BLOCK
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
            return os.path.isdir(path) and any(EXT_RE.match(n) for n in os.listdir(path))
        except OSError:
            return False

    @staticmethod
    def open(path):
        return Session(path)

