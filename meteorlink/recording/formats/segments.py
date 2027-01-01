"""Reader of the MeteorLink segments: a folder of seg_*.bin (raw frames, one after the other) or seg_*.binz
(the same, compressed without loss: docs/segment-format.md) or seg_*.mkv (their high bits in a video, once a
segment was encoded: docs/video-format.md), with the session_*.json written by the acquisition
(image size, pixel format, frame rate) and, next to each segment, a .csv giving the UTC time of every frame.
"""

import array
import bisect
import json
import math
import os

from meteorlink.recording import layout
from meteorlink.recording import replay
from meteorlink.recording import segz
from meteorlink.recording import vidseg
from meteorlink.recording.frames import frame_to_hi_lo

# The pixel formats this reader knows (frames.frame_to_hi_lo reads no other: a Mono10p session is not read).
# Mono16 is 16 bits as recorded, but pixels() gives its top 12 bits only.
BIT_DEPTH = {"Mono8": 8, "Mono10": 10, "Mono12p": 12, "Mono12": 12, "Mono16": 16}


class Session:
    kind = "frames"

    def __init__(self, path):
        self.path = path
        self.night = replay.Night(path)
        self.night.refresh(max_age=0)
        if not self.night.segs:
            raise ValueError("no segment with a session_*.json in %s" % path)
        s0, s1 = self.night.segs[0], self.night.segs[-1]
        self.frames = self.night.total
        self.width, self.height, self.pixel_format, self.fps = s0.w, s0.h, s0.fmt, s0.fps or 25.0
        self.bit_depth = BIT_DEPTH.get(s0.fmt, 8)
        self.start_utc = self.time_of(0)
        self.end_utc = self.night.frame_utc(s1, s1.n - 1)

    def frame(self, i):
        """The bytes of frame i (0 .. frames-1) as the camera gave them, in pixel_format; a frame of a segment that
        was encoded: its high bits (frame_format says how)."""
        self._check(i)
        return self.night.frame(i)[0]

    def frame_format(self, i):
        """The pixel format of the bytes frame(i) gives: pixel_format, or for a frame that was encoded "Mono8", "Mono10" or
        "Mono12" (its high bits)."""
        self._check(i)
        _, s, k = self.night.locate(i)
        return self.night.frame(i)[1]["fmt"] if not s.video and self.night.video_frames(s, k) else s.fmt   # (an event encoded: its video says)

    def pixels(self, i):
        """Frame i as one value per pixel, row after row: a numpy uint16 array of shape (height, width) when numpy is
        installed, else an array.array('H') of width * height values. The values are on 8 bits (Mono8) or 12 bits
        (Mono12, Mono12p, and Mono16, of which only the top 12 bits are kept: frame_to_hi_lo), on 10 bits for Mono10; for a
        frame that was encoded, its high bits are all that is left (frame_format)."""
        self._check(i)
        data, meta = self.night.frame(i)
        hi, lo = frame_to_hi_lo(data, self.width, self.height, meta["fmt"])
        try:
            import numpy as np
        except ImportError:
            np = None
        if lo is None:   # 8 bits
            return np.frombuffer(hi, np.uint8).astype(np.uint16).reshape(self.height, self.width) if np else array.array("H", list(hi))   # list: bytes would be read as 16-bit words
        low = 2 if meta["fmt"] == "Mono10" else 0   # (frame_to_hi_lo gives 12 bits)
        if np:
            v = (np.frombuffer(hi, np.uint8).astype(np.uint16) << 4) | np.frombuffer(lo, np.uint8)
            return (v >> low).reshape(self.height, self.width)
        return array.array("H", (((a << 4) | b) >> low for a, b in zip(hi, lo)))

    def time_of(self, i):
        """UTC time of frame i, in seconds since 1970 (from the .csv of its segment, else from the frame rate)."""
        self._check(i)
        _, s, k = self.night.locate(i)
        return self.night.frame_utc(s, k)

    def index_at(self, utc):
        """The frame nearest to this UTC time, within the segment that was being written then."""
        idx = self.night.idx   # (by the times of the segments: they are not always in that order in the night)
        times = idx.by_time()
        i = times[max(0, bisect.bisect_right(times, (utc + 0.5 / self.fps, len(idx.segs))) - 1)][1]
        x = idx.segs[i]
        k = max(0, min(x.n - 1, round((utc - x.utc0) * (x.fps or 25.0))))
        # the .csv gives the real times: step to the neighbour when it is nearer
        while k + 1 < x.n and abs(self.night.frame_utc(x, k + 1) - utc) < abs(self.night.frame_utc(x, k) - utc):
            k += 1
        while k > 0 and abs(self.night.frame_utc(x, k - 1) - utc) < abs(self.night.frame_utc(x, k) - utc):
            k -= 1
        return idx.starts[i] + k

    def segments(self):
        """[(first frame, frames, UTC of the first frame, file name)]: recording stops between two segments show here."""
        return [(self.night.starts[i], s.n, s.utc0, os.path.basename(s.path)) for i, s in enumerate(self.night.segs)]

    def tracks(self, ext_margin=15):
        """What FMDT detected during the recording, when its results are in the folder (fmdt/live/, fmdt/meteor_clips/)."""
        return replay.detections(self.night, ext_margin)

    def ground_truth(self):
        """The objects labelled by hand (ground_truth.json of the folder), [] when there is none."""
        try:
            with open(self.night.paths.gt_file) as f:
                j = json.load(f)
        except (OSError, ValueError):
            return []
        entries = j.get("entries") if isinstance(j, dict) else None
        return [e for e in entries if isinstance(e, dict) and e.get("id")] if isinstance(entries, list) else []

    def objects(self):
        """The labelled objects, placed and numbered as the viewer shows them (replay.Night.label_g; G1, G2... by
        their first frame), for the search of the catalog: [{num, class, g (first frame), frames, utc, s (duration,
        seconds, from the start of the first frame to the end of the last), note}]. Who labelled them is not in it.
        A label whose frames are not in the folder any more is left out (the viewer does not show it either)."""
        fin = lambda x: x if isinstance(x, (int, float)) and math.isfinite(x) and x > 0 else None   # 0: not written
        placed = []
        for e in self.ground_truth():
            gb = self.night.label_g(e.get("seg_beg"), e.get("k_beg", -1), fin(e.get("utc_beg")))
            if gb is None:
                continue
            ge = self.night.label_g(e.get("seg_end"), e.get("k_end", -1), fin(e.get("utc_end")))
            ge = max(gb, ge if ge is not None else gb)
            num = e.get("num") if isinstance(e.get("num"), int) else 0
            placed.append((gb, num, ge, e))
        placed.sort(key=lambda x: (x[0], x[1]))
        out = []
        for rank, (gb, _, ge, e) in enumerate(placed, 1):
            ub, ue = fin(e.get("utc_beg")), fin(e.get("utc_end"))
            frame = 1 / self.fps
            dur = ue - ub + frame if ub and ue and ue >= ub else self.time_of(ge) - self.time_of(gb) + frame
            if not (math.isfinite(dur) and dur > 0):   # times not known (a recording without its .csv): from the frame rate
                dur = (ge - gb + 1) * frame
            out.append({"num": rank, "class": str(e.get("class") or ""), "g": gb, "frames": ge - gb + 1,
                        "utc": round(ub or self.time_of(gb), 3), "s": round(dur, 3), "note": str(e.get("note") or "")[:200]})
        return out

    def chunks(self):
        """The recording cut in independent pieces, for work that goes through every frame (the fingerprint of the
        catalog): [(name, first frame, frames, [files it is read from])], one per segment, in order."""
        out = []
        for i, x in enumerate(self.night.segs):
            files = [x.path] + ([segz.csv_path(x.path)] if os.path.exists(segz.csv_path(x.path)) else [])
            out.append((os.path.basename(x.path), self.night.starts[i], x.n, files))
        return out

    def chunk_frames(self, name):
        """(UTC time, bytes as the camera gave them) of every frame of one piece of chunks(), in order. A compressed
        segment is checked frame by frame against its CRC. A segment that was encoded gives its high bits."""
        x = next(x for x in self.night.segs if os.path.basename(x.path) == name)
        if x.video:
            for k, data in enumerate(vidseg.frames(x.path, x.w, x.h)):
                yield self.night.frame_utc(x, k), data
        elif segz.is_compressed(x.path):
            r = segz.Reader(x.path)
            r.refresh()
            for k in range(x.n):
                yield self.night.frame_utc(x, k), r.read(k, check=True)
        else:
            with open(x.path, "rb") as f:
                for k in range(x.n):
                    data = f.read(x.fb)
                    if len(data) != x.fb:
                        raise ValueError("%s: frame %d is cut short" % (name, k))
                    yield self.night.frame_utc(x, k), data

    def files(self):
        """[(path relative to the folder, bytes)] of the recording itself: segments, their .csv, the session files
        (recording/ and acquisition/ of a night of layout 2; the root of a flat folder)."""
        out = []
        for p in vidseg.list_segments(self.night.paths.recording, both=True):
            out.append(p)
            if os.path.exists(segz.csv_path(p)) and segz.csv_path(p) not in out:
                out.append(segz.csv_path(p))
        out += self.night.paths.sessions()
        return [(os.path.relpath(p, self.path).replace(os.sep, "/"), os.path.getsize(p)) for p in sorted(set(out))]

    def _check(self, i):
        if not 0 <= i < self.frames:
            raise IndexError("frame %r out of 0..%d" % (i, self.frames - 1))


class Reader:
    name = "meteorlink-segments"
    description = "MeteorLink segments: raw frames (.bin), the same compressed without loss (.binz), or encoded in a video (.mkv)"

    @staticmethod
    def probe(path):
        if not os.path.isdir(path):
            return False
        p = layout.Paths(path)
        return bool(vidseg.list_segments(p.recording)) and bool(p.sessions())

    @staticmethod
    def open(path):
        return Session(path)
