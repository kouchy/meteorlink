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
Standard library; numpy when it is there.
"""

import math
import os
import struct
import sys


def opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else default


def main(args):
    path = opt(args, "--vid-in-path")
    if opt(args, "--vid-in-dec") != "RAW-STREAM" or not path:
        print("(EE) fake FMDT: --vid-in-dec RAW-STREAM --vid-in-path <path> are required", file=sys.stderr)
        return 2
    hi, knn = float(opt(args, "--ccl-hyst-hi", "80")), float(opt(args, "--knn-d", "10"))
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
            if at and cur and math.hypot(at[0] - cur["xend"], at[1] - cur["yend"]) <= knn:
                cur.update(fend=n, xend=at[0], yend=at[1])
            else:
                if cur:
                    tracks.append(cur)
                cur = {"fbeg": n, "xbeg": at[0], "ybeg": at[1], "fend": n, "xend": at[0], "yend": at[1]} if at else None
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
        moved = math.hypot(t["xend"] - t["xbeg"], t["yend"] - t["ybeg"])
        kind = "meteor" if t["fend"] - t["fbeg"] >= 2 and moved >= 2 else "noise"
        print("   %5d || %7d | %6.1f | %6.1f || %7d | %6.1f | %6.1f || %7s" % (tid, t["fbeg"], t["xbeg"], t["ybeg"], t["fend"], t["xend"], t["yend"], kind))
    print("(II) fake FMDT: %d frames, %d tracks" % (n, len(tracks)), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
