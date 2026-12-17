"""Demo mode of the meteor dashboard: replay recorded meteor videos (uncompressed AVI, gray8).

- index the videos (frame offsets read from the AVI structure, UTC start time from the file name)
- read any frame directly (no ffmpeg): the dashboard player seeks frame by frame
- run FMDT offline on every video to get the meteor tracks (markers of the timeline), cached per video
- prepare a PNG frame folder + a Pylon camera emulator .pfs, so that a whole demo night can run through the real
  chain (emulator -> basler_meteor_night -> raw segments + FMDT -> clips)

Standard library only.
"""

import datetime as dt
import glob
import hashlib
import json
import os
import re
import shlex
import struct
import subprocess
import threading
import time

FPS = 25.0
NAME_RE = re.compile(r"(\d{8})_(\d{6})_(\d{3})")
TRACK_RE = re.compile(r"^\s*(\d+)\s*\|\|\s*(\d+)\s*\|\s*([-\d.]+)\s*\|\s*([-\d.]+)\s*\|\|\s*(\d+)\s*\|\s*([-\d.]+)\s*\|"
                      r"\s*([-\d.]+)\s*\|\|\s*(\w+)")


# ------------------------------------------------------------------------------------------------------------------ #
# AVI index
# ------------------------------------------------------------------------------------------------------------------ #

def parse_avi(path):
    """Return width, height, flip (bottom-up rows) and the byte offsets of every video frame."""
    with open(path, "rb") as f:
        head = f.read(65536)
        if head[:4] != b"RIFF" or head[8:12] != b"AVI ":
            raise ValueError("not an AVI file")
        i = head.find(b"strf")
        if i < 0:
            raise ValueError("no strf header")
        _, w, h, _, bpp, comp = struct.unpack("<IiiHHI", head[i + 8:i + 28])
        fourcc = struct.pack("<I", comp)
        if bpp != 8:
            raise ValueError("only 8-bit gray AVI supported (bpp=%d)" % bpp)
        # Y800/GREY are top-down; a plain DIB (compression 0) with a positive height is bottom-up
        flip = comp == 0 and h > 0
        f.seek(0, os.SEEK_END)
        size = f.tell()
        offsets = []
        pos = 12
        while pos + 8 <= size:
            f.seek(pos)
            cid, csz = struct.unpack("<4sI", f.read(8))
            if cid == b"LIST":
                ltype = f.read(4)
                if ltype == b"movi":
                    p, end = pos + 12, pos + 8 + csz
                    while p + 8 <= end:
                        f.seek(p)
                        sid, ssz = struct.unpack("<4sI", f.read(8))
                        if sid == b"LIST":  # 'rec ' lists: step inside
                            p += 12
                            continue
                        if sid[2:] in (b"db", b"dc") and ssz >= w * abs(h):
                            offsets.append(p + 8)
                        p += 8 + ssz + (ssz & 1)
                    break
            pos += 8 + csz + (csz & 1)
    return {"w": w, "h": abs(h), "flip": flip, "fourcc": fourcc.decode(errors="replace"), "offsets": offsets}


def utc_from_name(name):
    m = NAME_RE.search(name)
    if not m:
        return None
    t = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc)
    return t.timestamp() + int(m.group(3)) / 1000.0


class Library:
    """The demo videos, put end to end: global frame g <-> (video, local frame)."""

    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()
        self.videos, self.total, self.error, self.mtime = [], 0, None, None

    def refresh(self):
        with self.lock:
            try:
                m = os.path.getmtime(self.folder)
            except OSError as e:
                self.videos, self.total, self.error = [], 0, "video folder not found: %s" % self.folder
                return
            if m == self.mtime and self.videos:
                return
            vids, g, err = [], 0, None
            for p in sorted(glob.glob(os.path.join(self.folder, "*.avi"))):
                if os.path.basename(p).startswith("._"):  # macOS metadata files
                    continue
                try:
                    info = parse_avi(p)
                except (OSError, ValueError, struct.error) as e:
                    err = "%s: %s" % (os.path.basename(p), e)
                    continue
                n = len(info["offsets"])
                if not n:
                    continue
                info.update(path=p, name=os.path.basename(p), frames=n, start=g, utc=utc_from_name(p),
                            stem=os.path.splitext(os.path.basename(p))[0])
                vids.append(info)
                g += n
            self.videos, self.total, self.error, self.mtime = vids, g, err, m

    def locate(self, g):
        self.refresh()
        g = max(0, min(self.total - 1, int(g)))
        for v in self.videos:
            if v["start"] <= g < v["start"] + v["frames"]:
                return v, g - v["start"]
        raise ValueError("no video")

    def frame(self, g):
        v, k = self.locate(g)
        w, h = v["w"], v["h"]
        with open(v["path"], "rb") as f:
            f.seek(v["offsets"][k])
            data = f.read(w * h)
        if v["flip"]:
            data = b"".join(data[y * w:(y + 1) * w] for y in range(h - 1, -1, -1))
        meta = {"g": g, "video": v["name"], "frame": k, "frames": v["frames"], "w": w, "h": h,
                "utc": v["utc"] + k / FPS if v["utc"] else None}
        return data, meta

    def summary(self):
        self.refresh()
        return [{"name": v["name"], "stem": v["stem"], "start": v["start"], "frames": v["frames"], "utc": v["utc"],
                 "w": v["w"], "h": v["h"]} for v in self.videos]


# ------------------------------------------------------------------------------------------------------------------ #
# Offline FMDT analysis (timeline markers)
# ------------------------------------------------------------------------------------------------------------------ #

def parse_tracks(path):
    tracks = []
    try:
        with open(path, errors="replace") as f:
            for line in f:
                m = TRACK_RE.match(line)
                if m:
                    tracks.append({"tid": int(m.group(1)), "fbeg": int(m.group(2)), "xbeg": float(m.group(3)),
                                   "ybeg": float(m.group(4)), "fend": int(m.group(5)), "xend": float(m.group(6)),
                                   "yend": float(m.group(7)), "type": m.group(8)})
    except OSError:
        pass
    return tracks


class Analyzer:
    """Runs FMDT on every demo video in a background thread; results cached in cache_dir/<stem>.tracks.txt."""

    def __init__(self, library, cache_dir):
        self.lib, self.cache = library, cache_dir
        self.lock = threading.Lock()
        self.state = {"state": "idle", "done": 0, "total": 0, "current": None, "error": None, "cmd": None}

    @staticmethod
    def signature(cmd):
        return hashlib.sha1(" ".join(cmd).encode()).hexdigest()[:12]

    def path(self, v, sig, ext):
        """Cache files are per video AND per FMDT command: several settings can be compared without re-running."""
        return os.path.join(self.cache, "%s.%s.%s" % (v["stem"], sig, ext))

    def cached(self, v, sig):
        p = self.path(v, sig, "tracks.txt")
        return p if os.path.exists(p) else None

    def tracks(self, cmd_base):
        """All tracks found so far (global frame numbers), for the current FMDT command."""
        sig = self.signature(cmd_base)
        out = []
        for v in self.lib.summary():
            p = self.cached(v, sig)
            if not p:
                continue
            for t in parse_tracks(p):
                t.update(video=v["name"], gbeg=v["start"] + t["fbeg"], gend=v["start"] + t["fend"],
                         utc=v["utc"] + t["fbeg"] / FPS if v["utc"] else None)
                out.append(t)
        return out

    def analyzed(self, cmd_base):
        sig = self.signature(cmd_base)
        vids = self.lib.summary()
        return sum(1 for v in vids if self.cached(v, sig)), len(vids)

    def start(self, cmd_base, force=False):
        with self.lock:
            if self.state["state"] == "running":
                return False
            self.state = {"state": "running", "done": 0, "total": 0, "current": None, "error": None,
                          "cmd": " ".join(shlex.quote(c) for c in cmd_base)}
        threading.Thread(target=self._run, args=(cmd_base, force), daemon=True).start()
        return True

    def _run(self, cmd_base, force):
        os.makedirs(self.cache, exist_ok=True)
        sig = self.signature(cmd_base)
        vids = self.lib.summary()
        self.state["total"] = len(vids)
        try:
            for v in vids:
                self.state["current"] = v["name"]
                if force or not self.cached(v, sig):
                    p = self.path(v, sig, "tracks.txt")
                    with open(p + ".tmp", "w") as out, open(self.path(v, sig, "stderr.log"), "w") as err:
                        rc = subprocess.call(cmd_base + ["--vid-in-path", os.path.join(self.lib.folder, v["name"])],
                                             stdout=out, stderr=err, cwd=self.cache)
                    if rc != 0:
                        raise RuntimeError("FMDT failed on %s (exit %d), see %s" % (v["name"], rc,
                                                                                self.path(v, sig, "stderr.log")))
                    os.replace(p + ".tmp", p)
                    with open(self.path(v, sig, "json"), "w") as f:
                        json.dump({"sig": sig, "cmd": cmd_base, "time": time.time()}, f)
                self.state["done"] += 1
            self.state.update(state="done", current=None)
        except Exception as e:  # reported in the page
            self.state.update(state="error", error=str(e), current=None)


# ------------------------------------------------------------------------------------------------------------------ #
# Demo night: frames for the Pylon camera emulator
# ------------------------------------------------------------------------------------------------------------------ #

PFS_TEMPLATE = """# {05D8C294-F295-4dfb-9D01-096BD04049F4}
# GenApi persistence file (version 3.0.0)
# Device = Basler::CamEmuDeviceParams
Width\t%(w)d
Height\t%(h)d
PixelFormat\tMono8
TestImageSelector\tOff
ImageFileMode\tOn
ImageFilename\t%(dir)s
"""


class FramePrep:
    """Extract every demo video to PNG files (ffmpeg), in playing order, + an emulator .pfs that plays them."""

    def __init__(self, library, frames_dir, pfs_path):
        self.lib, self.dir, self.pfs = library, frames_dir, pfs_path
        self.state = {"state": "idle", "done": 0, "total": 0, "error": None}
        self.lock = threading.Lock()

    def ready(self):
        vids = self.lib.summary()
        if not vids or not os.path.exists(self.pfs):
            return False
        try:
            with open(self.pfs + ".done.json") as f:
                return json.load(f).get("videos") == [v["name"] for v in vids]
        except (OSError, ValueError):
            return False

    def start(self):
        with self.lock:
            if self.state["state"] == "running":
                return False
            self.state = {"state": "running", "done": 0, "total": 0, "error": None}
        threading.Thread(target=self._run, daemon=True).start()
        return True

    def _run(self):
        try:
            vids = self.lib.summary()
            self.state["total"] = len(vids)
            os.makedirs(self.dir, exist_ok=True)
            for p in glob.glob(os.path.join(self.dir, "v*_*.png")):  # only our own frame files
                os.remove(p)
            for i, v in enumerate(vids, 1):
                rc = subprocess.call(["ffmpeg", "-v", "error", "-y", "-i", os.path.join(self.lib.folder, v["name"]),
                                      "-pix_fmt", "gray", "-start_number", "1",
                                      os.path.join(self.dir, "v%03d_%%05d.png" % i)])
                if rc != 0:
                    raise RuntimeError("ffmpeg failed on %s" % v["name"])
                self.state["done"] = i
            w, h = vids[0]["w"], vids[0]["h"]
            with open(self.pfs, "w") as f:
                f.write(PFS_TEMPLATE % {"w": w, "h": h, "dir": self.dir})
            with open(self.pfs + ".done.json", "w") as f:  # not in the frame folder: the emulator reads it all
                json.dump({"videos": [v["name"] for v in vids], "time": time.time()}, f)
            self.state["state"] = "done"
        except Exception as e:
            self.state.update(state="error", error=str(e))
