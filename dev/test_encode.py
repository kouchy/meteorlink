#!/usr/bin/env python3
"""A file of raw frames encoded in a checked 8-bit H.264 video (meteorlink/recording/encode.py).

    python3 dev/test_encode.py

Files of frames made up in a temporary folder (compressed and raw, every pixel format), no disk, no camera. What is
asked: the video holds the 8 high bits of every pixel, one frame per row of the .csv; lossless gives them back bit
for bit; each level of check finds what it is for; and whatever goes wrong (a file cut short, no ffmpeg, ffmpeg
killed, the disk full, a stop at any step, a folder read only) the raw file is as it was and no video is left that
was not checked. Without ffmpeg (with libx264) only the checks that need none run.
"""

import contextlib
import hashlib
import os
import random
import shutil
import stat
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import encode, host, segz, vidseg  # noqa: E402

FAILS = []
N = [0]
HEAD = b"Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n"
W, H = 64, 48


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:400]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


def values(k, w=W, h=H, bits=12):
    """Pixel values of frame k: a dark noisy sky, a gradient, a bright spot that moves, and the two ends of the scale."""
    rnd = random.Random(1000 + k)
    top = (1 << bits) - 1
    px = [min(top, (top // 16) + rnd.randrange(top // 32 + 1) + (x * top) // (8 * w)) for y in range(h) for x in range(w)]
    for dy in range(3):
        for dx in range(3):
            px[(10 + dy) * w + (5 + 2 * k + dx) % w] = top - dx
    px[0], px[1] = 0, top
    return px


def pack(px, fmt):
    if fmt == "Mono8":
        return bytes(px)
    if fmt == "Mono12p":
        out = bytearray()
        for a, b in zip(px[0::2], px[1::2]):
            out += bytes((a & 0xFF, (a >> 8) | ((b & 0x0F) << 4), b >> 4))
        return bytes(out)
    return b"".join(v.to_bytes(2, "little") for v in px)


def row(fi):
    return b"20261218_13%02d%02d.%06d,%d,0,%d,%d\n" % (20 + fi // 1500, fi // 25 % 60, fi % 25 * 40000, 1000 + fi, fi, 77 * fi)


def make(folder, name, n, fmt="Mono12p", packed=True, w=W, h=H, finish=True, rows=None, transform=None, codec="none"):
    """A file of n frames and its .csv. Returns (its path, the 8 high bits expected of each frame)."""
    os.makedirs(folder, exist_ok=True)
    bits = encode.BITS[fmt]
    frames = [values(k, w, h, bits) for k in range(n)]
    p = os.path.join(folder, name + (segz.EXT if packed else ".bin"))
    if packed:
        wr = segz.Writer(p, w, h, fmt, len(pack(frames[0], fmt)), codec=codec, transform=transform)
        for px in frames:
            wr.write(pack(px, fmt))
        wr.close(finish=finish)
    else:
        with open(p, "wb") as f:
            for px in frames:
                f.write(pack(px, fmt))
    with open(segz.csv_path(p), "wb") as f:
        f.write(HEAD + b"".join(row(k) for k in range(n)) if rows is None else rows)
    return p, [bytes(v >> (bits - 8) for v in px) for px in frames]


def tree(folder):
    out = {}
    for d, _, files in os.walk(folder):
        for n in files:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, folder)] = hashlib.sha256(f.read()).hexdigest()
    return out


def refused(what, call, word="", kind=encode.EncodeError):
    try:
        call()
    except kind as e:
        check(what, word in str(e), e)
        return str(e)
    except Exception as e:   # noqa: BLE001
        check(what, False, "%s: %s" % (type(e).__name__, e))
        return ""
    check(what, False, "no error")
    return ""


def decoded(path, w=W, h=H):
    """The frames of a video, decoded by ffmpeg apart from the module."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, timeout=120).stdout
    return [out[i:i + w * h] for i in range(0, len(out), w * h)]


@contextlib.contextmanager
def patched(obj, name, value):
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, old)


class ReadOnly(host.Host):
    def __init__(self, folders):
        self.folders = folders

    def read_only(self, path, tree=False):
        return "marked by the test" if any(path == f or path.startswith(f + os.sep) for f in self.folders) else None


@contextlib.contextmanager
def hosted(h):
    old = host.host()
    host.set_host(h)
    try:
        yield
    finally:
        host.set_host(old)


# ------------------------------------------------------------------------------------------------------------------ #

def test_high8(tmp):
    print("the 8 high bits")
    for fmt in sorted(encode.BITS):
        px = values(3, bits=encode.BITS[fmt])
        want = bytes(v >> (encode.BITS[fmt] - 8) for v in px)
        raw = pack(px, fmt)
        check("%s: %d bytes a frame" % (fmt, len(raw)), encode.frame_bytes(W, H, fmt) == len(raw))
        check("%s: the 8 high bits" % fmt, encode.high8(raw, W, H, fmt) == want)
        with patched(encode, "np", None):
            check("%s: the same without numpy" % fmt, encode.high8(raw, W, H, fmt) == want)
    a, b = bytes(range(200)), bytes(reversed(range(200)))
    with patched(encode, "np", None):
        plain = encode._differ(a, b), encode._differ(a, a)
    check("differences of two frames, with and without numpy", plain == (encode._differ(a, b), (0, 0)) and plain[0] == (199, sum(abs(2 * i - 199) for i in range(200))), plain)
    check("a pixel format that is not gray is refused, with the reason", "BayerRG8" in (encode.refusal("BayerRG8") or "") and encode.refusal("Mono12p") is None)
    check("Mono12p of an odd number of pixels, a format unknown: no frame size", encode.frame_bytes(3, 3, "Mono12p") is None and encode.frame_bytes(4, 4, "RGB8") is None)


def test_ahead():
    """What reads the source ahead of ffmpeg."""
    fds = threading.active_count()

    def gen(n, bad=None):
        try:
            for i in range(n):
                if i == bad:
                    raise encode.EncodeError("bad %d" % i)
                yield i
        finally:
            ended.append(n)
    ended, got = [], []
    check("the source read ahead: everything, in order", list(encode._ahead(gen(100))) == list(range(100)))
    try:
        for x in encode._ahead(gen(50, bad=20)):
            got.append(x)
        err = None
    except encode.EncodeError as e:
        err = str(e)
    check("... its error comes at its place", got == list(range(20)) and err == "bad 20", (got, err))
    a = encode._ahead(gen(10 ** 6))
    next(a)
    a.close()
    check("... who stops early leaves no thread, and the source is closed", threading.active_count() == fds and ended == [100, 50, 10 ** 6], (threading.active_count(), ended))


def test_sources(tmp):
    print("what is not encoded")
    d = os.path.join(tmp, "src")
    ok, _ = make(d, "seg_ok", 4)
    before = tree(d)
    with patched(encode, "tools", lambda: ("/nowhere/ffmpeg", "/nowhere/ffprobe")):
        p, _ = make(d, "seg_open", 4, finish=False)
        refused("a .binz that was not closed", lambda: encode.encode_file(p, "lossless"), "not closed")
        p, _ = make(d, "seg_cut", 4, packed=False)
        with open(p, "ab") as f:
            f.write(b"\0" * 7)
        refused("a .bin that ends in the middle of a frame", lambda: encode.encode_file(p, "lossless", geometry=(W, H, "Mono12p")), "cut short")
        p, _ = make(d, "seg_geo", 4, packed=False)
        refused("a .bin without the size of its frames", lambda: encode.encode_file(p, "lossless"), "must be given")
        for bad in ((None, H, "Mono8"), (W, H), "Mono8", (W, 0, "Mono8"), (W, 2.5, "Mono8")):
            refused("a .bin with %r for the size of its frames" % (bad,), lambda: encode.encode_file(p, "lossless", geometry=bad))
        refused("a .bin with a size that is not its own", lambda: encode.encode_file(p, "lossless", geometry=(W + 2, H, "Mono12p")), "not a number of frames")
        p, _ = make(d, "seg_rows", 4, rows=HEAD + row(0) + row(1) + row(2))
        refused("a row less than frames", lambda: encode.encode_file(p, "lossless"), "3 rows for 4 frames")
        p, _ = make(d, "seg_nocsv", 4)
        os.remove(segz.csv_path(p))
        refused("no .csv", lambda: encode.encode_file(p, "lossless"), "cannot be read")
        p, _ = make(d, "seg_twice", 3, rows=HEAD + row(0) + row(2) + row(1))
        refused("rows that are not in order", lambda: encode.encode_file(p, "lossless"), "Frame_Index")
        p = os.path.join(d, "seg_colour.bin")
        with open(p, "wb") as f:
            f.write(b"\0" * 48)
        refused("a pixel format that is not gray", lambda: encode.encode_file(p, "lossless", geometry=(4, 4, "RGB8")), "cannot be encoded in gray")
        refused("a file that is not raw frames", lambda: encode.encode_file(segz.csv_path(ok), "lossless"), "not a file of raw frames")
        refused("a quality that is not offered", lambda: encode.encode_file(ok, "h265"), "not offered")
        refused("a speed that is not offered", lambda: encode.encode_file(ok, "high", speed="placebo"), "not offered")
        refused("a check that is not offered", lambda: encode.encode_file(ok, "high", check="none"), "not offered")
        refused("a frame rate that is not one", lambda: encode.encode_file(ok, "high", fps=100000), "not possible")
        refused("a video that is not named .mkv", lambda: encode.encode_file(ok, "high", dst=os.path.join(d, "x.mp4")), "is named")
        refused("ffmpeg that cannot be started", lambda: encode.encode_file(ok, "lossless"), "could not be started")
    with patched(encode.videofiles, "tools", lambda: (None, None)):
        refused("no ffmpeg", lambda: encode.encode_file(ok, "lossless"), "ffmpeg is not installed")
        check("... and said to who asks", "ffmpeg is not installed" in (encode.available() or ""))
    with patched(encode.videofiles, "tools", lambda: ("/bin/echo", None)):
        refused("no ffprobe", lambda: encode.encode_file(ok, "lossless"), "ffprobe is not installed")
    with patched(encode.videofiles, "tools", lambda: ("/bin/echo", "/bin/echo")), patched(encode.video, "_ENC", {}):
        refused("an ffmpeg without libx264", lambda: encode.encode_file(ok, "lossless"), "no libx264")
    left = sorted(n for n in os.listdir(d) if n.endswith((encode.EXT, encode.PART)))
    check("nothing was written, the raw file is as it was", not left and tree(d)["seg_ok.binz"] == before["seg_ok.binz"], left)


def script(folder, name, body):
    p = os.path.join(folder, name)
    with open(p, "w") as f:
        f.write("#!%s\nimport os, signal, sys, time\n%s\n" % (sys.executable, body))
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
    return p


def test_fakes(tmp):
    print("ffmpeg fails (programs made up in its place)")
    d = os.path.join(tmp, "fake")
    src, _ = make(d, "seg_a", 6)
    before = tree(d)
    out = "sys.argv[-1]"
    cases = (
        ("the disk is full", "open(%s, 'wb').write(b'x' * 100); sys.stdin.buffer.read(1000); sys.stderr.write('No space left on device\\n'); sys.exit(1)" % out, "No space left on device"),
        ("ffmpeg is killed", "open(%s, 'wb').write(b'x' * 100); sys.stdin.buffer.read(1000); os.kill(os.getpid(), signal.SIGKILL)" % out, "ended with -9"),
        ("ffmpeg ends well and wrote nothing right", "sys.stdin.buffer.read(); open(%s, 'wb').write(b'not a video')" % out, "not the video expected"),
        ("ffmpeg does not end", "sys.stdin.buffer.read(); time.sleep(60)", "took too long"),
    )
    for what, body, word in cases:
        ff = script(d, "ff.py", body)
        probe = shutil.which("ffprobe") or script(d, "fp.py", "sys.exit(1)")
        with patched(encode, "tools", lambda: (ff, probe)), patched(encode, "TIMEOUT_S", 2 if "sleep" in body else 120), patched(encode, "TIMEOUT_FRAME_S", {"h264": 0}):
            refused(what, lambda: encode.encode_file(src, "lossless"), word)
        for made in ("ff.py", "fp.py"):
            if os.path.exists(os.path.join(d, made)):
                os.remove(os.path.join(d, made))
        check("... nothing is left, the raw file is as it was", tree(d) == before, sorted(tree(d)))


def test_real(tmp):
    print("videos (ffmpeg)")
    d = os.path.join(tmp, "real")
    for fmt, packed, transform in (("Mono12p", True, "split12p"), ("Mono12p", True, None), ("Mono12p", False, None), ("Mono8", False, None),
                                   ("Mono10", True, None), ("Mono12", False, None), ("Mono16", True, None)):
        name = "seg_%s_%d_%s" % (fmt, packed, transform or "plain")
        src, want = make(d, name, 30, fmt, packed, transform=transform)
        before = tree(d)
        s = encode.encode_file(src, "lossless", check="compare", geometry=None if packed else (W, H, fmt))
        mkv = os.path.join(d, name + ".mkv")
        what = "%s, %s%s" % (fmt, "compressed" if packed else "raw", ", stored split" if transform else "")
        check("%s: lossless gives the 8 high bits of every frame" % what, decoded(mkv) == want)
        after = tree(d)
        check("%s: one file more, the raw file and its .csv as they were" % what, {k: v for k, v in after.items() if k != name + ".mkv"} == before)
        with open(mkv, "rb") as f:
            data = f.read()
        check("%s: the sheet says what the file is" % what,
              s["file"] == name + ".mkv" and s["bytes"] == len(data) and s["sha256"] == hashlib.sha256(data).hexdigest() and s["frames"] == 30
              and (s["width"], s["height"], s["bits"]) == (W, H, 8) and s["pixels_sha256"] == hashlib.sha256(b"".join(want)).hexdigest()
              and s["source"] == {**({} if packed else {"sha256": hashlib.sha256(open(src, "rb").read()).hexdigest()}), "file": os.path.basename(src), "bytes": os.path.getsize(src), "pixel_format": fmt, "bits": encode.BITS[fmt],
                                  "shift": encode.BITS[fmt] - 8, "frame_bytes": encode.frame_bytes(W, H, fmt)}
              and s["check"] == {"level": "compare", "max_diff": 0, "mean_diff": 0.0} and (s["quality"], s["crf"], s["speed"], s["keyint"]) == ("lossless", 0, "superfast", 25), s)
    src, want = make(d, "seg_threads", 8)
    run, asked = encode._Run, []

    class Seen(run):
        def __init__(self, cmd, *a, **k):
            asked.append(cmd[cmd.index("-threads") + 1])
            super().__init__(cmd, *a, **k)
    with patched(encode, "_Run", Seen):
        for n, more in enumerate(({}, {"check_threads": 1})):
            encode.encode_file(src, "high", check="compare", threads=2, dst=os.path.join(d, "th_%d.mkv" % n), **more)
    check("the threads that check a video are those that made it, unless others are asked", asked == ["2", "2", "2", "1"], asked)
    refused("no thread to check with: refused", lambda: encode.encode_file(src, "high", check_threads=0, dst=os.path.join(d, "th_no.mkv")), "threads")
    # points that come and go from one frame to the next, on a black sky: as near their source at every speed
    path = os.path.join(d, "seg_brief.bin")
    rnd, w, h, px = random.Random(3), 320, 240, []
    points = [rnd.randrange(w * h) for _ in range(60)]
    for _ in range(75):
        one = bytearray(w * h)
        for p in points:
            if rnd.random() < 0.5:
                one[p] = 64 + rnd.randrange(-20, 21)
        px.append(bytes(one))
    with open(path, "wb") as f:
        f.write(b"".join(px))
    with open(segz.csv_path(path), "wb") as f:
        f.write(HEAD + b"".join(row(k) for k in range(len(px))))
    far = {}
    for speed in encode.SPEEDS:
        try:
            far[speed] = encode.encode_file(path, "high", speed, check="compare", geometry=(w, h, "Mono8"), dst=os.path.join(d, "brief_%s.mkv" % speed))["check"]["max_diff"]
        except encode.EncodeError as e:
            far[speed] = str(e)
    check("what does not last is as near its source at every speed (no mbtree)", all(isinstance(x, int) and x <= 4 for x in far.values()), far)
    src, want = make(d, "seg_levels", 60)
    for level in encode.CHECKS:
        for quality in ("lossless", "high"):
            for speed in ("ultrafast", "fast") if level == "compare" else ("superfast",):
                dst = os.path.join(d, "lv_%s_%s_%s.mkv" % (level, quality, speed))
                s = encode.encode_file(src, quality, speed=speed, check=level, dst=dst)
                got = decoded(dst)
                far = max(encode._differ(a, b)[0] for a, b in zip(got, want)) if len(got) == len(want) else 999
                check("check %s, %s, %s: %d frames, %s" % (level, quality, speed, len(got), "bit for bit" if quality == "lossless" else "%d gray levels away at most" % far),
                      len(got) == 60 and (far == 0 if quality == "lossless" else far <= encode.MAX_DIFF) and s["check"]["level"] == level
                      and (("max_diff" in s["check"]) == (level == "compare")) and (level != "compare" or s["check"]["max_diff"] == far), s["check"])
    keys = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=flags", "-of", "csv=p=0", os.path.join(d, "lv_read_high_superfast.mkv")],
                          capture_output=True, text=True, timeout=60).stdout.split()
    at = [k for k, fl in enumerate(keys) if fl.startswith("K")]
    check("a key frame every %d frames at least" % encode.KEYINT, len(keys) == 60 and at[0] == 0 and all(b - a <= encode.KEYINT for a, b in zip(at, at[1:] + [60])), at)
    with patched(encode, "np", None):
        s = encode.encode_file(src, "high", check="compare", dst=os.path.join(d, "plain.mkv"))
    check("the same without numpy", decoded(os.path.join(d, "plain.mkv")) == decoded(os.path.join(d, "lv_read_high_superfast.mkv")) and 0 < s["check"]["max_diff"] <= encode.MAX_DIFF, s["check"])
    for codec, transform in (("zstd", "split12p"), ("zstd", "split12p+bitshuffle"), ("lz4", "split12p+bitshuffle"), ("none", "bitshuffle")):
        if not segz.codec_available(codec):
            print("  (no %s here)" % codec)
            continue
        src2, want2 = make(d, "seg_%s_%s" % (codec, transform.replace("+", "_")), 8, codec=codec, transform=transform)
        encode.encode_file(src2, "lossless", check="compare")
        check("a segment stored with %s, %s" % (codec, transform), decoded(src2[:-5] + ".mkv") == want2)
    src, want = make(d, "seg_odd", 5, "Mono8", False, w=33, h=17)
    encode.encode_file(src, "lossless", check="compare", geometry=(33, 17, "Mono8"))
    check("frames of an odd size", decoded(os.path.join(d, "seg_odd.mkv"), 33, 17) == want)
    src, want = make(d, "evt_20261218_132000.000000_L2_F0", 1)
    encode.encode_file(src, "high", check="compare")
    check("a file of one frame", len(decoded(os.path.join(d, "evt_20261218_132000.000000_L2_F0.mkv"))) == 1)


def test_formats(tmp):
    """Every codec, on 8, 10 and 12 bits: made, checked, and read as the Viewer reads them, in any order."""
    print("every codec and number of bits")
    d, n, made = os.path.join(tmp, "formats"), 60, 0
    check("the speeds: those of x264 and x265; ffv1 has one", encode.speeds("h265_8_lossless") == encode.SPEEDS and encode.speeds("h265_8_high") == ("superfast",) and encode.speeds("ffv1_10") == encode.ONE_SPEED and encode.speeds("h264_10_high") == ("ultrafast",))
    check("how far a pixel may be: nothing without loss, 4 times more levels on 10 bits", encode.limits("ffv1_12") == (0, 0.0)
          and encode.limits("high") == (encode.MAX_DIFF, encode.MEAN_DIFF) and encode.limits("h264_10_high") == (4 * encode.MAX_DIFF, 4 * encode.MEAN_DIFF))
    check("more bits than the camera gives: refused, with the reason", "8 bits, not 10" in encode.refusal("Mono8", "ffv1_10") and "not 12" in encode.refusal("Mono10", "ffv1_12")
          and encode.refusal("Mono8", "high") is None and encode.refusal("Mono16", "ffv1_12") is None)
    src, _ = make(d, "seg_plain8", 3, "Mono8", False)
    refused("... by who encodes too", lambda: encode.encode_file(src, "ffv1_10", "standard", geometry=(W, H, "Mono8")), "not 10")
    with patched(encode, "_takes", lambda ff, e: ()):
        refused("an encoder this ffmpeg has not: refused", lambda: encode.encode_file(src, "ffv1_8", "standard", geometry=(W, H, "Mono8")), "has no ffv1")
    with patched(encode, "_takes", lambda ff, e: ("gray",)):
        check("... one that takes 8 bits only", "does not take 10 bits" in encode.lacks("h264_10_high") and encode.lacks("high") is None)
    with patched(encode, "np", None):
        check("without numpy: 8 bits only", "numpy" in encode.lacks("ffv1_10") and "numpy" not in (encode.lacks("ffv1_8") or ""))
    if encode.np is None:
        print("  (no numpy here: 8 bits only)")
    for fmt in ("Mono12p", "Mono10", "Mono12", "Mono16"):
        px = values(3, bits=encode.BITS[fmt])
        if encode.np is not None:
            for bits in (10, 12)[:1 if fmt == "Mono10" else 2]:
                check("%s: its %d high bits" % (fmt, bits), encode.high_bits(pack(px, fmt), W, H, fmt, bits) == b"".join(
                    (v >> (encode.BITS[fmt] - bits)).to_bytes(2, "little") for v in px))
    for q, f in encode.QUALITIES.items():
        why = encode.lacks(q)
        if why:
            print("  (%s: %s)" % (q, why))
            continue
        src, _ = make(d, "seg_%s" % q, n)
        want = list(encode.Source(src).pixels(f.bits))
        s = encode.encode_file(src, q, encode.speeds(q)[0], check="compare")
        mkv = os.path.splitext(src)[0] + ".mkv"
        vidseg.forget()
        head = vidseg.kind(mkv)
        got = list(vidseg.frames(mkv, W, H))
        far = max(encode._differ(a, b, f.bits)[0] for a, b in zip(got, want))
        check("%s: %d frames, %s" % (encode.title(q), len(got), "bit for bit" if f.lossless else "%d levels of %d away at most" % (far, (1 << f.bits) - 1)),
              len(got) == n and far <= encode.limits(q)[0] and s["check"]["max_diff"] == far and (s["codec"], s["bits"], s["source"]["shift"]) == (f.codec, f.bits, 12 - f.bits), s)
        vidseg.forget()
        order = list(range(n))
        random.Random(5).shuffle(order)
        check("... read in any order, each frame its own; its codec and its bits are said", all(vidseg.read_frame(mkv, k, W, H) == got[k] for k in order)
              and head == vidseg.kind(mkv) == (f.codec, f.bits) and vidseg.pixel_format(mkv) == "Mono%d" % f.bits, head)
        made += 1
    check("every format this ffmpeg makes was tried", made >= 2)


def test_checks(tmp):
    print("a video that is not its source is found")
    d = os.path.join(tmp, "wrong")
    src, _ = make(d, "seg_a", 30)
    before = tree(d)
    real = encode.command

    def short(*a):
        c = real(*a)
        return c[:-3] + ["-frames:v", "29"] + c[-3:]

    def other(*a):
        c = real(*a)
        return c[:-3] + ["-vf", "negate"] + c[-3:]

    def shifted(*a):
        c = real(*a)
        return c[:-3] + ["-vf", "lut=c0=val+40"] + c[-3:]

    def hole(*a):   # frame 10 is not encoded, and the times of the others are kept: a hole in the middle
        c = real(*a)
        return c[:-3] + ["-vf", "select=not(eq(n\\,10))"] + c[-3:]

    with patched(encode, "command", short):
        for level in encode.CHECKS:
            refused("a frame less, check %s" % level, lambda: encode.encode_file(src, "lossless", check=level), "nb_read_packets is 29, not 30")
    with patched(encode, "command", other):
        refused("other pixels, lossless, check compare", lambda: encode.encode_file(src, "lossless", check="compare"), "does not decode to the 8 high bits")
        refused("other pixels, high, check compare", lambda: encode.encode_file(src, "high", check="compare"), "too far from its source")
    with patched(encode, "command", shifted):
        refused("every pixel 40 gray levels away, high, check compare", lambda: encode.encode_file(src, "high", check="compare"), "too far from its source")
    with patched(encode, "_probe", lambda *a: None), patched(encode, "command", short):
        refused("a frame less that ffprobe did not see, check read", lambda: encode.encode_file(src, "lossless", check="read"), "decodes 29 frames")
    with patched(encode, "_probe", lambda *a: None), patched(encode, "command", hole):
        refused("a frame missing in the middle that ffprobe did not see, check read (no frame is made up to fill it)",
                lambda: encode.encode_file(src, "lossless", check="read"), "decodes 29 frames")
    with patched(encode, "MAX_DIFF", 0), patched(encode, "MEAN_DIFF", 255):
        refused("high: one pixel further than allowed", lambda: encode.encode_file(src, "high", check="compare"), "too far from its source")
    with patched(encode, "MAX_DIFF", 255), patched(encode, "MEAN_DIFF", 0):
        refused("high: the mean of a frame further than allowed", lambda: encode.encode_file(src, "high", check="compare"), "too far from its source")
    check("nothing is left, the raw file is as it was", tree(d) == before, sorted(tree(d)))

    def cut(step):   # the file is cut after it was synced: what is decoded is not what was encoded
        if step == "check":
            p = os.path.join(d, "seg_a.mkv.part")
            with open(p, "r+b") as f:
                f.truncate(os.path.getsize(p) * 2 // 3)

    with patched(encode, "_at", cut), patched(encode, "_probe", lambda *a: None):
        refused("a video cut short, check read", lambda: encode.encode_file(src, "lossless", check="read"), "decode")
    with patched(encode, "_at", cut), patched(encode, "_decode", lambda *a: (None, None)), patched(encode, "_probe", lambda *a: None):
        refused("a video that changed after it was read back", lambda: encode.encode_file(src, "lossless", check="read"), "changed after it was checked")
    check("... nothing is left", tree(d) == before, sorted(tree(d)))


def test_steps(tmp):
    print("a stop at each step, a name that is taken, a folder read only")
    d = os.path.join(tmp, "steps")
    src, want = make(d, "seg_a", 30)
    before = tree(d)

    class Halt(Exception):
        pass

    for step in ("part", "encode", "sync", "check", "name", "named"):
        def at(s, step=step):
            if s == step:
                raise Halt(s)
        with patched(encode, "_at", at):
            try:
                encode.encode_file(src, "lossless")
                check("stopped before %s" % step, False, "no stop")
            except Halt:
                pass
        now = tree(d)
        check("stopped before %s: nothing is left" % step, now == before, sorted(now))

    def unsynced(folder):
        raise encode.events.EventError("%s cannot be synced: made up" % folder)
    with patched(encode.events, "_sync_dir", unsynced):
        refused("a folder that cannot be synced", lambda: encode.encode_file(src, "lossless"), "cannot be synced")
    check("... nothing is left: the name is not known to be on the disk", tree(d) == before, sorted(tree(d)))

    def killed(s):   # the program ends at once, as when it is killed, its video written and not named: the .part stays
        if s == "sync":
            os._exit(7)
    pid = os.fork()
    if pid == 0:
        try:
            with patched(encode, "_at", killed):
                encode.encode_file(src, "lossless")
        finally:
            os._exit(1)
    check("the program killed where asked", os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 7)
    check("... a .part is left, no video", os.path.exists(src[:-5] + ".mkv.part") and not os.path.exists(src[:-5] + ".mkv"))
    encode.encode_file(src, "lossless", check="compare")
    check("... the next call removes it and makes the video", decoded(src[:-5] + ".mkv") == want and not os.path.exists(src[:-5] + ".mkv.part"))
    made = tree(d)
    refused("a video that exists is never replaced", lambda: encode.encode_file(src, "high"), "nothing is replaced")
    check("... and is as it was", tree(d) == made)
    os.remove(src[:-5] + ".mkv")

    def taken(s):
        if s == "name":
            with open(src[:-5] + ".mkv", "wb") as f:
                f.write(b"another")
    with patched(encode, "_at", taken):
        refused("the name taken meanwhile", lambda: encode.encode_file(src, "lossless"), "nothing is replaced")
    with open(src[:-5] + ".mkv", "rb") as f:
        check("... what took it is as it was, no .part", f.read() == b"another" and not os.path.exists(src[:-5] + ".mkv.part"))
    os.remove(src[:-5] + ".mkv")

    calls = []

    def stop():
        calls.append(1)
        return len(calls) > 10
    refused("the caller asks to stop while it is encoded", lambda: encode.encode_file(src, "lossless", stop=stop), "stopped while", encode.Stopped)
    calls.clear()
    refused("... and while it is checked", lambda: encode.encode_file(src, "lossless", check="compare", stop=lambda: (calls.append(1), len(calls) > 40)[1]), "was checked", encode.Stopped)
    check("... nothing is left", tree(d) == before, sorted(tree(d)))

    def touched(s):
        if s == "check":
            os.utime(src, ns=(1, 1))
    with patched(encode, "_at", touched):
        refused("the raw file changes while it is encoded", lambda: encode.encode_file(src, "lossless"), "changed while")
    os.utime(src)
    check("... nothing is left", tree(d) == before, sorted(tree(d)))

    def rows_touched(s):
        if s == "check":
            os.utime(segz.csv_path(src), ns=(1, 1))
    with patched(encode, "_at", rows_touched):
        refused("its .csv changes while it is encoded", lambda: encode.encode_file(src, "lossless"), "changed while")
    os.utime(segz.csv_path(src))
    check("... nothing is left", tree(d) == before, sorted(tree(d)))

    real_stat = os.stat

    class Renumbered:   # exFAT: the number of a file changes when the system forgets it, and proves nothing
        def __init__(self, st, add):
            self.st, self.st_ino = st, st.st_ino + add

        def __getattr__(self, k):
            return getattr(self.st, k)
    seen = [0]

    def stat(p, *a, **k):
        seen[0] += 1
        return Renumbered(real_stat(p, *a, **k), seen[0])
    with patched(encode.os, "stat", stat):
        encode.encode_file(src, "lossless", check="compare", dst=os.path.join(d, "exfat.mkv"))
    check("files whose number changes each time it is asked (exFAT) are encoded all the same", decoded(os.path.join(d, "exfat.mkv")) == want)
    os.remove(os.path.join(d, "exfat.mkv"))

    def no_link(a, b):
        raise OSError(1, "Operation not permitted")
    with patched(encode.os, "link", no_link):
        encode.encode_file(src, "lossless", dst=os.path.join(d, "nolink.mkv"))
        check("a file system without hard links: the video is named", decoded(os.path.join(d, "nolink.mkv")) == want and not os.path.exists(os.path.join(d, "nolink.mkv.part")))
        os.remove(os.path.join(d, "nolink.mkv"))
        with patched(encode, "_at", taken):
            refused("... and never in the place of a file", lambda: encode.encode_file(src, "lossless"), "nothing is replaced")
        with open(src[:-5] + ".mkv", "rb") as f:
            check("... which is as it was", f.read() == b"another")
        os.remove(src[:-5] + ".mkv")
    check("... nothing is left", tree(d) == before, sorted(tree(d)))

    said = []
    encode.encode_file(src, "lossless", check="compare", say=lambda *a: said.append(a), dst=os.path.join(d, "said.mkv"))
    check("how far it went is said", ("encode", 0, 30) in said and ("check", 25, 30) in said, said)
    os.remove(os.path.join(d, "said.mkv"))

    with hosted(ReadOnly([d])):
        refused("a folder read only", lambda: encode.encode_file(src, "lossless"), "is read only")
        check("... nothing is written there", tree(d) == before, sorted(tree(d)))
        other = os.path.join(tmp, "elsewhere")
        os.makedirs(other)
        encode.encode_file(src, "lossless", dst=os.path.join(other, "seg_a.mkv"))
        check("... its files are still encoded elsewhere", decoded(os.path.join(other, "seg_a.mkv")) == want and tree(d) == before)
        with open(src[:-5] + ".mkv.part", "wb") as f:
            f.write(b"left by a stop")
        refused("a folder read only that holds a .part", lambda: encode.encode_file(src, "lossless"), "is read only")
        with open(src[:-5] + ".mkv.part", "rb") as f:
            check("... the .part is left as it is", f.read() == b"left by a stop")
    os.remove(src[:-5] + ".mkv.part")

    class Later(host.Host):   # marked read only after it was asked a few times: while ffmpeg encodes
        asked = 0

        def read_only(self, path, tree=False):
            Later.asked += 1
            return "marked by the test" if Later.asked > 3 else None
    src3, _ = make(os.path.join(tmp, "later"), "seg_b", 120)
    with hosted(Later()):
        refused("a folder marked read only while ffmpeg encodes", lambda: encode.encode_file(src3, "lossless"), "is read only")
    left = sorted(os.listdir(os.path.dirname(src3)))
    check("... ffmpeg is stopped, no video is named, nothing is removed there", left == ["seg_b.binz", "seg_b.csv", "seg_b.mkv.part"], left)

    marks = []
    h = ReadOnly(marks)

    def marked(s):
        if s == "name":
            marks.append(d)
    with hosted(h), patched(encode, "_at", marked):
        refused("a folder marked read only while its video is made", lambda: encode.encode_file(src, "lossless"), "is read only")
    now = tree(d)
    check("... the video is not named, and what is there is left as it is", "seg_a.mkv" not in now and {k: v for k, v in now.items() if not k.endswith(encode.PART)} == before, sorted(now))


def main():
    tmp = tempfile.mkdtemp(prefix="ml-encode-")
    try:
        test_high8(tmp)
        test_ahead()
        test_sources(tmp)
        test_fakes(tmp)
        why = encode.available()
        if why:
            print("SKIPPED: the videos (%s)" % why)
        else:
            test_real(tmp)
            test_formats(tmp)
            test_checks(tmp)
            test_steps(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d checks, %d failed" % (N[0], len(FAILS)))
    for f in FAILS:
        print("  FAILED: " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
