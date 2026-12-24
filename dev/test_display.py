#!/usr/bin/env python3
"""The display image of a frame (meteorlink/recording/frames.py display_image, segz.unsplit12p): with numpy it must give
the same bytes as the pure Python way, which is the reference; its compact form (pack=deflate, frames.planes_of), read
as app/replay/overlays.js reads it, must give the same pixels as the PNG. Every pixel format, gain, level, curve and
scale, on random frames of a few sizes (odd ones included) and on a dark sky with a few saturated pixels.

    python3 dev/test_display.py          (needs numpy: without it there is nothing to compare)
"""

import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from meteorlink.recording import frames, native, segz  # noqa: E402

FAIL = 0


def check(what, ok):
    global FAIL
    print(("ok   " if ok else "FAIL ") + what)
    FAIL += not ok


if frames.np is None or segz.np is None:
    print("numpy is not installed: nothing to compare (the pure Python way is the only one)")
    sys.exit(0)

NP = frames.np
rnd = random.Random(20261220)


def frame(fmt, w, h, sky):
    """Raw bytes of a frame: random, or a dark sky (12-bit values around 200) with a few saturated pixels."""
    n = w * h
    vals = [min(4095, max(0, int(rnd.gauss(200, 12)))) if sky else rnd.randrange(4096) for _ in range(n)]
    for _ in range(max(1, n // 500) if sky else 0):
        vals[rnd.randrange(n)] = 4095
    if fmt == "Mono8":
        return bytes(v >> 4 for v in vals)
    if fmt == "Mono12p":
        out = bytearray()
        for i in range(0, n - 1, 2):
            p0, p1 = vals[i], vals[i + 1]
            out += bytes([p0 & 0xFF, (p0 >> 8) | ((p1 & 0x0F) << 4), p1 >> 4])
        return bytes(out)
    if fmt == "Mono12":
        return b"".join(v.to_bytes(2, "little") for v in vals)
    return b"".join((v << 4 | rnd.randrange(16)).to_bytes(2, "little") for v in vals)   # Mono16


def png_pixels(png):
    """The grey pixels of a PNG made by frames._png (filter 0 on every row)."""
    w, h = struct.unpack(">II", png[16:24])
    raw = zlib.decompress(png[41:-12])
    return bytes(b"".join(raw[y * (w + 1) + 1:(y + 1) * (w + 1)] for y in range(h))), w, h


def planes_pixels(body, w, h):
    """The grey pixels of the compact form, read as the page reads it: LUT, mask of the planes, the planes."""
    d = zlib.decompress(body)
    lut, used, k, vals = d[:256], d[256], 257, [0] * (w * h)
    size = (w * h + 7) // 8
    for b in range(8):
        if used & (0x80 >> b):
            plane = d[k:k + size]
            k += size
            for i in range(w * h):
                if plane[i >> 3] & (0x80 >> (i & 7)):
                    vals[i] |= 0x80 >> b
    return bytes(lut[v] for v in vals) if k == len(d) else None


def both(data, w, h, fmt, *args):
    fast = frames.display_image(data, w, h, fmt, *args)
    frames.np = None
    try:
        ref = frames.display_image(data, w, h, fmt, *args)
    finally:
        frames.np = NP
    return fast, ref


for fmt in ("Mono8", "Mono12p", "Mono12", "Mono16"):
    for (w, h) in ((64, 48), (50, 31), (1920 // 8, 1200 // 8)):
        if fmt == "Mono12p" and (w * h) % 2:
            continue
        for sky in (False, True):
            data = frame(fmt, w, h, sky)
            bad = []
            for gain in (0, 1, 2, 4):
                for auto, black, white in ((True, 0, 255), (False, 10, 200), (False, 200, 10)):
                    for stretch in ("linear", "sqrt", "log"):
                        for f in (1, 2, 3, 4, 8):
                            fast, ref = both(data, w, h, fmt, gain, black, white, auto, stretch, f)
                            if fast != ref:
                                bad.append((gain, auto, black, white, stretch, f))
                            if stretch == "linear" and f in (1, 3):   # the compact form: the same image
                                body, st, w2, h2, kind = frames.display_image(data, w, h, fmt, gain, black, white, auto, stretch, f, "deflate")
                                if kind != "planes" or st != ref[1] or planes_pixels(body, w2, h2) != png_pixels(ref[0])[0]:
                                    bad.append(("compact", gain, auto, black, white, f))
                                if frames.zstd and gain == 1:   # zstd: the same planes as deflate
                                    z = frames.display_image(data, w, h, fmt, gain, black, white, auto, stretch, f, "zstd")[0]
                                    if frames.zstd.decompress(z) != zlib.decompress(body):
                                        bad.append(("zstd", gain, auto, black, white, f))
            check("%s %dx%d %s: the PNG and the statistics are the same with numpy, the compact form gives its pixels (%s)"
                  % (fmt, w, h, "dark sky" if sky else "random", "every setting" if not bad else "differ: %s" % bad[:3]),
                  not bad)

# the pixels at 0 of a raw frame: counted on the raw bytes with numpy, the same count as the reference way
for fmt in ("Mono8", "Mono12p", "Mono12", "Mono16"):
    for (w, h) in ((64, 48), (50, 31), (1920 // 8, 1200 // 8)):
        if (w * h) % 2 and fmt == "Mono12p":
            continue
        n = w * h
        size = {"Mono8": n, "Mono12p": 3 * n // 2}.get(fmt, 2 * n)
        for kind in ("dark", "noise", "zero", "low bits"):
            if kind == "zero":
                data = bytes(size)
            elif kind == "noise":
                data = bytes(rnd.getrandbits(8) for _ in range(size))
            elif kind == "low bits":   # values of 1 to 15: not 0, whatever the bits a display keeps
                data = bytes(rnd.choice((0, 0, 1, 16)) for _ in range(size))
            else:
                data = bytes(rnd.choice((0, 0, 0, 3)) if i % 3 else 0 for i in range(size))
            if fmt == "Mono12":   # 12 bits in 16: the top 4 are 0
                data = bytes(b & 0x0F if i % 2 else b for i, b in enumerate(data))
            fast = frames.frame_zero_pct(data, w, h, fmt)
            frames.np = None
            try:
                ref = frames.frame_zero_pct(data, w, h, fmt)
            finally:
                frames.np = NP
            check("pixels at 0, %s %dx%d %s: numpy counts as the reference (%.3f %%)" % (fmt, w, h, kind, ref), fast == ref)
check("the frame rate of a session: a number, a text, none",
      (frames.session_fps({"resulting_frame_rate": 25}), frames.session_fps({"resulting_frame_rate": "30.0 Hz"}),
       frames.session_fps({"frame_rate": "12.5"}), frames.session_fps({}), frames.session_fps({"frame_rate": "auto"}),
       frames.session_fps({"resulting_frame_rate": "nan"}), frames.session_fps({"resulting_frame_rate": 0, "frame_rate": 0})) ==
      (25.0, 30.0, 12.5, None, None, None, None))

# the reference way is still what it was: display_image without numpy = the functions it stands for
w, h, data = 64, 48, frame("Mono12p", 64, 48, True)
frames.np = None
hi, lo = frames.frame_to_hi_lo(data, w, h, "Mono12p")
img, st = frames.to_display(hi, lo, 2, 0, 255, True, "sqrt")
img, w2, h2 = frames.downscale(img, w, h, 2)
ref = (frames.png_gray8(w2, h2, img), st, w2, h2, "png")
check("without numpy, display_image is frame_to_hi_lo + to_display + downscale + png_gray8",
      frames.display_image(data, w, h, "Mono12p", 2, 0, 255, True, "sqrt", 2) == ref)
frames.np = NP
try:
    frames.display_image(data[:-3], w, h, "Mono12p", 0, 0, 255, True, "linear", 1)
    check("a frame too short takes the reference way, which refuses it", False)
except ValueError:
    check("a frame too short takes the reference way, which refuses it", True)
try:
    frames.display_image(data, w, h, "RGB8", 0, 0, 255, True, "linear", 1)
    check("an unknown pixel format is refused", False)
except ValueError:
    check("an unknown pixel format is refused", True)

frames.np = None
check("without numpy, the compact form is not made: a PNG",
      frames.display_image(data, w, h, "Mono12p", 0, 0, 255, True, "linear", 1, "deflate")[4] == "png")
frames.np = NP
# a sky like those of December 2026: the black level of the camera near 0, the 8 high bits mostly 0 and 1
vals = [max(0, int(rnd.gauss(8, 10))) for _ in range(240 * 150)]
dark = b"".join(bytes([p0 & 0xFF, (p0 >> 8) | ((p1 & 0x0F) << 4), p1 >> 4]) for p0, p1 in zip(vals[0::2], vals[1::2]))
for gain in (0, 1):
    png = frames.display_image(dark, 240, 150, "Mono12p", gain, 0, 255, True, "linear", 1)[0]
    cmp_ = frames.display_image(dark, 240, 150, "Mono12p", gain, 0, 255, True, "linear", 1, "deflate")[0]
    check("gain x%d on a dark sky: the compact form is smaller than the PNG (%d < %d bytes)" % (1 << gain, len(cmp_), len(png)),
          len(cmp_) < len(png))

# segz: the inverse of split12p in pure Python, with numpy (by blocks) and with the C module, built here when there is a compiler
native.unsplit12p = native.planes = native.frame = native.bitplanes = None
tmp, C, V, B, F, HOME = tempfile.mkdtemp(), None, None, None, None, os.path.dirname(native.LIBRARY)
try:
    if shutil.which("cc"):
        so = os.path.join(tmp, "fastpix.so")
        cc = ["cc", "-O3", "-shared", "-fPIC", "-o"]
        subprocess.run(cc + [so, os.path.join(HOME, "fastpix.c")], check=True)
        C, none = native.load(so)
        check("the C module is built and accepted, without zstd: only the order of the bytes", C is not None and none is None)
        B = native.load_bitplanes(so)
        check("the C module gives the bit planes too", B is not None)
        native.ABI += 1
        check("the C module of another version is refused", native.load(so) == (None, None) and native.load_bitplanes(so) is None)
        native.ABI -= 1
        so = os.path.join(tmp, "fastpix_zstd.so")
        r = subprocess.run(cc + [so, "-DFASTPIX_ZSTD", os.path.join(HOME, "fastpix.c"), "-lzstd", "-lz"], capture_output=True, text=True)
        if r.returncode == 0:
            C, V = native.load(so)
            F = native.load_frame(so)
            check("the C module with zstd is built and accepted", C is not None and V is not None and F is not None)
        else:
            print("no zstd library to build with: the decoding in one pass is not compared")
    else:
        print("no C compiler: the C module is not compared")
    check("no C module: nothing is loaded, no error", native.load(os.path.join(tmp, "none.so")) == (None, None)
          and native.load_bitplanes(os.path.join(tmp, "none.so")) is None)
finally:
    shutil.rmtree(tmp)

# the bit planes a page reads: a mask and packbits for each plane (the reference), 64-bit words with numpy, and in C
if NP is not None:
    ref_planes = lambda px, used: b"".join(NP.packbits((px & (0x80 >> b)) != 0).tobytes() for b in range(8) if used & (0x80 >> b))
    for size in (0, 1, 7, 8, 9, 16, 19, 1000, 1001, 240 * 150, 240 * 150 + 5):
        for top in (255, 15, 2, 0):
            px = NP.frombuffer(bytes(rnd.randrange(top + 1) for _ in range(size)), NP.uint8)
            u = int(NP.bitwise_or.reduce(px)) if size else 0
            check("bit planes of %d pixels up to %d: the same bytes with 64-bit words, every choice of planes" % (size, top),
                  all(frames.bit_planes(px, used) == ref_planes(px, used) for used in (u, 0xFF, 0x81, 0x10, 0)))
            if B:
                check("bit planes of %d pixels up to %d: the same bytes in C, after the head and the byte of the planes" % (size, top),
                      bytes(B(px, b"head")) == b"head" + bytes([u]) + ref_planes(px, u))
    if B:
        native.bitplanes = B
        with_c = [frames.display_image(dark, 240, 150, "Mono12p", g, 0, 255, True, "linear", f, p) for g in (0, 2, 4) for f in (1, 2, 3) for p in frames.PACKS]
        native.bitplanes = None
        check("the compact form of an image: the same bytes with the C module as without it, every gain, scale and form",
              with_c == [frames.display_image(dark, 240, 150, "Mono12p", g, 0, 255, True, "linear", f, p) for g in (0, 2, 4) for f in (1, 2, 3) for p in frames.PACKS])
for size in (0, 3, 3 * 7, 3 * 1000, 3 * 65536, 3 * 65537, 3 * 200001):
    d = rnd.randbytes(size)
    s = segz.split12p(d)
    fast = segz.unsplit12p(s)
    segz.np = None
    try:
        ref = segz.unsplit12p(s)
    finally:
        segz.np = NP
    check("segz.unsplit12p of %d bytes: same bytes with numpy, and the frame comes back" % size, fast == ref == d)
    if C:
        native.unsplit12p = C
        got = segz.unsplit12p(s)
        native.unsplit12p = None
        check("segz.unsplit12p of %d bytes: same bytes with the C module" % size, got == d and type(got) is bytes)

# a Frame of segz brings its planes: display_image takes the high bits there, and gives the same image
w, h = 64, 50
for name, d in (("random", rnd.randbytes(w * h * 3 // 2)), ("dark", dark[:w * h * 3 // 2])):
    fr = segz.Frame(d)
    fr.planes = segz.split12p(d)
    check("display of a %s frame from its planes: the same as from its bytes, every gain, scale and form" % name,
          all(frames.display_image(fr, w, h, "Mono12p", g, 0, 255, a, "linear", f, p) == frames.display_image(d, w, h, "Mono12p", g, 0, 255, a, "linear", f, p)
              for g in range(5) for f in (1, 2, 3) for a in (True, False) for p in (None, "deflate")))

# a compressed segment read for display (Reader.view): the images of read(), the damage refused, what is not zstd left to read()
if V and segz.codec_available(segz.CODEC_ZSTD)[0]:
    tmp = tempfile.mkdtemp()
    try:
        w, h = 240, 150
        fb = w * h * 3 // 2
        raw = [rnd.randbytes(fb), dark, bytes(fb)]
        paths = {}
        for codec, tr in (("zstd", None), ("zstd", "identity"), ("none", "split12p")):
            p = paths[codec, tr] = os.path.join(tmp, "%s_%s.binz" % (codec, tr))
            wr = segz.Writer(p, w, h, "Mono12p", fb, codec, transform=tr)
            for d in raw:
                wr.write(d)
            wr.close()
        native.planes = V
        for (codec, tr), p in paths.items():
            r = segz.Reader(p)
            one = (codec, tr) == ("zstd", None)
            check("view of a segment %s, %s: %s, the same images as its bytes" % (codec, tr or "split12p", "in one pass" if one else "as read()"),
                  all(isinstance(r.view(k), segz.View if one else segz.Frame) and
                      frames.display_image(r.view(k), w, h, "Mono12p", g, 0, 255, True, "linear", f, "deflate") ==
                      frames.display_image(d, w, h, "Mono12p", g, 0, 255, True, "linear", f, "deflate")
                      for k, d in enumerate(raw) for g in (0, 1, 4) for f in (1, 2)))
        p = paths["zstd", None]
        at = segz.Reader(p).all_offsets()[1]
        with open(p, "r+b") as f:   # the CRC of the record of frame 1: 8 bytes after its start
            f.seek(at + 8)
            b = f.read(1)
            f.seek(at + 8)
            f.write(bytes([b[0] ^ 1]))
        r, said = segz.Reader(p), ""
        try:
            r.view(1)
        except segz.SegzError as e:
            said = str(e)
        check("view of a damaged frame: refused, and why is said; the others are shown", "CRC mismatch" in said and isinstance(r.view(2), segz.View))
        native.planes = None
        check("without the C module, view() is read()", isinstance(r.view(0), segz.Frame) and r.view(0) == raw[0])
        # a frame stored as it is (Mono8, Mono16, Mono12p without its transform): decompressed once, in C, into the array shown
        for fmt, bpp2, tr in (("Mono8", 2, None), ("Mono16", 4, None), ("Mono12p", 3, "identity")):
            fb = w * h * bpp2 // 2
            raw = [rnd.randbytes(fb), bytes(rnd.randrange(40) for _ in range(fb)), bytes(fb)]
            p = os.path.join(tmp, "asis_%s.binz" % fmt)
            wr = segz.Writer(p, w, h, fmt, fb, "zstd", transform=tr)
            for d in raw:
                wr.write(d)
            wr.close()
            r = segz.Reader(p)
            images = lambda: [frames.display_image(r.view(k), w, h, fmt, g, 0, 255, True, "linear", f, pack)
                              for k in range(3) for g in (0, 1, 4) for f in (1, 2) for pack in (None, "deflate")]
            ref = images()
            native.frame = F
            check("view of a segment zstd of %s frames stored as they are: in one pass, the same bytes and images" % fmt,
                  all(isinstance(r.view(k), segz.Pixels) and r.view(k).tobytes() == d and r.view(k).disk_ms is not None
                      for k, d in enumerate(raw)) and images() == ref)
            at = segz.Reader(p).all_offsets()[1]
            with open(p, "r+b") as f:
                f.seek(at + 8)
                b = f.read(1)
                f.seek(at + 8)
                f.write(bytes([b[0] ^ 1]))
            r, said = segz.Reader(p), ""
            try:
                r.view(1)
            except segz.SegzError as e:
                said = str(e)
            check("... a damaged frame is refused, and why is said; the others are shown", "CRC mismatch" in said and isinstance(r.view(2), segz.Pixels))
            native.frame = None
            check("... without the C module, view() is read()", isinstance(r.view(0), segz.Frame) and r.view(0) == raw[0])
        native.frame = F
        fb = 15 * 15   # an odd number of pixels: the reference way of display_image takes the array as bytes
        p = os.path.join(tmp, "odd.binz")
        wr = segz.Writer(p, 15, 15, "Mono8", fb, "zstd")
        d = rnd.randbytes(fb)
        wr.write(d)
        wr.close()
        check("an image with an odd number of pixels is shown as from its bytes", isinstance(segz.Reader(p).view(0), segz.Pixels) and
              frames.display_image(segz.Reader(p).view(0), 15, 15, "Mono8", 0, 0, 255, True, "linear", 1) == frames.display_image(d, 15, 15, "Mono8", 0, 0, 255, True, "linear", 1))
        native.frame = None
    finally:
        shutil.rmtree(tmp)

print("%d failure(s)" % FAIL)
sys.exit(1 if FAIL else 0)
