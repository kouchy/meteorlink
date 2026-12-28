#!/usr/bin/env python3
"""A stand-in for fmdt-detect, for the tests and the demonstrations of the runner of MeteorLink Catalog
(meteorlink/catalog/runner.py) on a machine without FMDT. NOT a detector: it reads the input as FMDT does (RAW-STREAM:
"FMDTRAW1", width and height as uint32 little-endian, then one byte per pixel), follows the brightest pixel of each
frame (with numpy: of what changed since the frame before, so that the stars stay out) while it is at or above
--ccl-hyst-hi and moves less than --knn-d pixels from one frame to the next, and writes
the tracks as FMDT writes them on its output (the table that replay.parse_tracks reads): a track of 3 frames or more
that moved is a meteor, anything else noise.

    fake_fmdt.py --vid-in-dec RAW-STREAM --vid-in-path PIPE --ccl-hyst-lo 55 --ccl-hyst-hi 80 --knn-d 10 --trk-ddev 4 [other options, ignored]

FAKE_FMDT_EXIT=<n> in the environment: read 2 frames, then end with that exit code (a failing FMDT).
FAKE_FMDT_SLEEP=<s>: read the header, then wait that long without reading (an FMDT that hangs).
FAKE_FMDT_CLIP=<bytes>: with --vid-ext-path, write one clip as FMDT does: that many bytes piped to `ffmpeg` (the one of
the PATH, through a shell), named with {mid} and {tid} set to 1; "(II) clip written in S s" on stderr.
FAKE_FMDT_SLOW=<s>: wait that long after each frame (to watch the live view of a run in the demonstration).
--version, --help: as fmdt-detect writes them (a version line; the options, those that take a value ending with
their default in brackets), for the runner that reads them.
Each frame, on stderr: "(II) Frame n°N -- Tracks = ['meteor': M, ...]" ending with \r, as FMDT writes it.
--log-path FOLDER: one log per frame (00000.txt, ...), laid out as FMDT writes it: the objects of the frame before
and of the frame (features_RoIs_write: each one with the track it belongs to and the type of that track, "-" for the
first two frames of an object, before it is a track), the associations between the two, the motion; then the tracks
table (tracking_tracks_write_full: id | state || begin || end || type || reason): what the runner reads while it
runs. The objects of each frame are what the keeper of a night decides from (meteorlink/recording/keep.py).
Standard library; numpy when it is there.
"""

import math
import os
import struct
import sys


def opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else default


VERSION = "fmdt-detect-fake (system: any, compiler: python) v1.0.0-0-g00000000 (00000000)"
HELP = """  --vid-in-path    Path to the video or the images [NULL]
  --vid-in-dec     Decoder [FFMPEG-IO]
  --ccl-hyst-lo    Minimum light intensity [55]
  --ccl-hyst-hi    Maximum light intensity [80]
  --knn-d          Maximum distance between two RoIs [10]
  --knn-k          Neighbours of a RoI [3]
  --knn-s          Minimum surface ratio [0.125]
  --trk-ddev       Deviation of the difference [4]
  --trk-angle      Largest angle [20]
  --trk-ext-d      Search radius of an extrapolated track [5]
  --trk-meteor-min Frames of a meteor at least [3]
  --mrp-s-min      Smallest region [3]
  --mrp-s-max      Largest region [1000]
  --trk-all        Track every object
  --mtn-no-reg     No motion registration
  --log-path       Folder of the logs [NULL]
  --log-trk-end    Tracks table in the last log only
  --vid-out-path   Video out [NULL]
  --help           This help
  --version        The version
"""


def main(args):
    if "--version" in args:
        print(VERSION)
        return 0
    if "--help" in args:
        print(HELP, end="")
        return 0
    path = opt(args, "--vid-in-path")
    if opt(args, "--vid-in-dec") != "RAW-STREAM" or not path:
        print("(EE) fake FMDT: --vid-in-dec RAW-STREAM --vid-in-path <path> are required", file=sys.stderr)
        return 2
    hi, knn = float(opt(args, "--ccl-hyst-hi", "80")), float(opt(args, "--knn-d", "10"))
    if os.environ.get("FAKE_FMDT_CLIP") and opt(args, "--vid-ext-path"):
        import shlex
        import time
        clip, t0 = opt(args, "--vid-ext-path").replace("{mid}", "1").replace("{tid}", "0001"), time.monotonic()
        with os.popen("ffmpeg -f rawvideo -i - %s" % shlex.quote(clip), "w") as pipe:
            pipe.write("x" * int(os.environ["FAKE_FMDT_CLIP"]))
        print("(II) clip written in %.2f s" % (time.monotonic() - t0), file=sys.stderr)
    logs, slow = opt(args, "--log-path"), float(os.environ.get("FAKE_FMDT_SLOW") or 0)
    if logs:
        os.makedirs(logs, exist_ok=True)
    fail = os.environ.get("FAKE_FMDT_EXIT")
    try:
        import numpy as np
    except ImportError:
        np = None
    tracks, cur, n, prev = [], None, 0, None
    with open(path, "rb") as f:
        head = f.read(16)
        if len(head) != 16 or head[:8] != b"FMDTRAW1":
            print("(EE) fake FMDT: not a RAW-STREAM", file=sys.stderr)
            return 2
        w, h = struct.unpack("<II", head[8:])
        if os.environ.get("FAKE_FMDT_SLEEP"):
            import time
            time.sleep(float(os.environ["FAKE_FMDT_SLEEP"]))
            return 0
        print("(II) fake FMDT: %dx%d, hyst-hi %g, knn-d %g" % (w, h, hi, knn), file=sys.stderr)
        while True:
            fr = f.read(w * h)
            if len(fr) < w * h:
                break
            if fail and n == 2:
                return int(fail)
            at = None
            if np is not None:
                v = np.frombuffer(fr, np.uint8).astype(np.int16)
                d = v - prev if prev is not None else np.zeros_like(v)
                prev = v
                i = int(np.argmax(d))
                if v[i] >= hi and d[i] > 0:
                    at = (float(i % w), float(i // w))
            else:
                m = max(fr)
                if m >= hi:
                    i = fr.index(m)
                    at = (float(i % w), float(i // w))
            before, tid0 = dict(cur) if cur else None, len(tracks) + 1   # (the object of the frame before, and its track)
            if at and cur and math.hypot(at[0] - cur["xend"], at[1] - cur["yend"]) <= knn:
                cur.update(fend=n, xend=at[0], yend=at[1])
            else:
                if cur:
                    tracks.append(cur)
                cur = {"fbeg": n, "xbeg": at[0], "ybeg": at[1], "fend": n, "xend": at[0], "yend": at[1]} if at else None
            if logs:
                with open(os.path.join(logs, "%05d.txt" % n), "w") as lf:
                    lf.write(log_rois(n, before, tid0, cur, len(tracks) + 1))
                    lf.write(log_table(tracks + ([cur] if cur else []), n))
            if slow:
                import time
                time.sleep(slow)
            met = sum(kind_of(t) == "meteor" for t in tracks + ([cur] if cur else []))
            sys.stderr.write("(II) Frame n°%4d -- Tracks = ['meteor': %3d, 'star': %3d, 'noise': %3d, 'total': %3d]\r"
                             % (n, met, 0, len(tracks) - met + (1 if cur and kind_of(cur) != "meteor" else 0), len(tracks) + (1 if cur else 0)))
            sys.stderr.flush()
            n += 1
    if cur:
        tracks.append(cur)
    print("# -------||---------------------------||---------------------------||---------")
    print("#  Track ||           Begin           ||            End            ||  Object ")
    print("# -------||---------------------------||---------------------------||---------")
    print("# -------||---------|--------|--------||---------|--------|--------||---------")
    print("#     Id || Frame # |      x |      y || Frame # |      x |      y ||    Type ")
    print("# -------||---------|--------|--------||---------|--------|--------||---------")
    for tid, t in enumerate(tracks, 1):
        kind = kind_of(t)
        print("   %5d || %7d | %6.1f | %6.1f || %7d | %6.1f | %6.1f || %7s" % (tid, t["fbeg"], t["xbeg"], t["ybeg"], t["fend"], t["xend"], t["yend"], kind))
    met = sum(kind_of(t) == "meteor" for t in tracks)   # the closing lines of FMDT: what tells that the run has ended
    print("# Tracks statistics:\n# -> Processed frames = %d\n# -> Detected tracks = ['meteor': %3d, 'star': %3d, 'noise': %3d, 'total': %3d]"
          % (n, met, 0, len(tracks) - met, len(tracks)))
    print("# End of the program, exiting.")
    print("(II) fake FMDT: %d frames, %d tracks" % (n, len(tracks)), file=sys.stderr)
    return 0


def kind_of(t):
    moved = math.hypot(t["xend"] - t["xbeg"], t["yend"] - t["ybeg"])
    return "meteor" if t["fend"] - t["fbeg"] >= 2 and moved >= 2 else "noise"


ROI = "%7d || %4s | %7s || %4d | %4d | %4d | %4d || %5d | %8d | %8d | %12d | %12d | %12d || %10.3f | %10.3f || %9s || %10s || %s"


def log_rois(n, before, tid0, cur, tid):
    """The first part of the log of frame n, as FMDT's features_RoIs_write and its writers of the associations and
    of the motion lay it out: the one object of frame n-1 (before), the one of frame n (cur), and that the second
    follows the first. An object is named with its track and the type of it from its third frame on."""
    def rows(t, frame, tid):
        if not t or t["fend"] != frame:
            return []
        named = frame - t["fbeg"] >= 2
        x, y = t["xend"], t["yend"]
        return [ROI % (1, "%4d" % tid if named else "-", kind_of(t) if named else "-", int(x), int(x), int(y), int(y), 1,
                       int(x), int(y), 0, 0, 0, x, y, "-", "-", "         - |          - |          - ")]
    old, new = rows(before, n - 1, tid0), rows(cur, n, tid)
    out = ["# Frame n°%05d (t-1) -- Regions of interest (RoI) [%d]: " % (n - 1, len(old)), "#   RoI ||      Track     ||"] + old + ["#"] if n else []
    out += ["# Frame n°%05d (t) -- Regions of interest (RoI) [%d]: " % (n, len(new)), "#   RoI ||      Track     ||"] + new
    if not n:   # (the first frame has no frame before it: FMDT writes neither associations nor motion)
        return "\n".join(out + ["#"]) + "\n"
    follows = bool(old and new and before["fbeg"] == cur["fbeg"])
    out += ["#", "# Associations [%d]:" % follows] + (["%6d | %4d ||    0.5 |    1 ||   0.1 |   0.1 |   0.5 ||       yes " % (1, 1)] if follows else [])
    out += ["#", "# Motion:", "      0.00000 |    0.00000 ", "#"]
    return "\n".join(out) + "\n"


def log_table(tracks, n):
    """The tracks table of the log of frame n, in the layout of FMDT's tracking_tracks_write_full."""
    out = ["# Tracks [%d]:" % len(tracks), "# ------------------||---", "#       Track       ||   Begin   ||   End   ||  Object || Reason",
           "# -------|----------||---------|------------|------------||---------|------------|------------||---------||-------",
           "#     Id |    State || Frame # |          x |          y || Frame # |          x |          y ||    Type ||    object only)"]
    for tid, t in enumerate(tracks, 1):
        out.append("   %5d | %s || %7u | %10.3f | %10.3f || %7u | %10.3f | %10.3f || %s ||               -- "
                   % (tid, "  updated" if t["fend"] == n else " finished", t["fbeg"], t["xbeg"], t["ybeg"], t["fend"], t["xend"], t["yend"], "%7s" % kind_of(t)))
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
