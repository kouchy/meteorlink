#!/usr/bin/env python3
"""Tests of the compressed segments (tools/segz.py) and of their reading by the dashboard. Plain python3, no pytest:

    python3 dev/test_segz.py

Everything happens in a temporary folder. A codec whose library is missing is reported as skipped, not as passed.
"""

import contextlib
import importlib
import io
import json
import os
import random
import struct
import subprocess
import sys
import tempfile
import time
import types
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from meteorlink.recording import segz      # noqa: E402
from meteorlink.recording import replay    # noqa: E402

W, H = 64, 48
FB12, FB8 = W * H * 3 // 2, W * H


def frames12(seed=1):
    """Mono12p frames: random, all zero, all 4095, dark sky noise (what a night is made of), a second noise frame."""
    rnd = random.Random(seed)
    return [segz.pack_mono12p([rnd.randrange(4096) for _ in range(W * H)]), bytes(FB12), segz.pack_mono12p([4095] * (W * H)),
            segz.dark_frame(W, H, seed), segz.dark_frame(W, H, seed + 1)]


def frames8(seed=1):
    rnd = random.Random(seed)
    return [rnd.randbytes(FB8), bytes(FB8), b"\xff" * FB8, bytes(min(255, max(0, int(rnd.gauss(12, 3)))) for _ in range(FB8)),
            bytes(min(255, max(0, int(rnd.gauss(12, 3)))) for _ in range(FB8))]


def lz4_encode(src, **kw):
    """A small, valid LZ4 block encoder (greedy, 4-byte hash): only to exercise codec 2 where the lz4 package is not
    installed. It respects the end-of-block rules (last match starts 12 bytes before the end, last 5 bytes literal)."""
    n, out, anchor, i, table = len(src), bytearray(), 0, 0, {}

    def length(v):
        b = bytearray()
        while v >= 255:
            b.append(255)
            v -= 255
        b.append(v)
        return b

    def emit(lit, ml, off):
        out.append(min(len(lit), 15) << 4 | (min(ml - 4, 15) if ml else 0))
        if len(lit) >= 15:
            out.extend(length(len(lit) - 15))
        out.extend(lit)
        if ml:
            out.extend(off.to_bytes(2, "little"))
            if ml - 4 >= 15:
                out.extend(length(ml - 19))

    while i < n - 12:
        j = table.get(src[i:i + 4])
        table[src[i:i + 4]] = i
        if j is not None and i - j <= 65535:
            ml = 4
            while i + ml < n - 5 and src[j + ml] == src[i + ml]:
                ml += 1
            emit(src[anchor:i], ml, i - j)
            i += ml
            anchor = i
        else:
            i += 1
    emit(src[anchor:], 0, 0)
    return bytes(out)


FAKE_LZ4 = types.SimpleNamespace(compress=lz4_encode, decompress=lambda d, uncompressed_size: segz.lz4_block_decode(d, uncompressed_size))
REAL_LZ4 = segz._lz4()


@contextlib.contextmanager
def lz4_lib(lib):
    old = segz._LIBS.get("lz4")
    segz._LIBS["lz4"] = lib
    try:
        yield
    finally:
        segz._LIBS["lz4"] = old


def write(path, frames, fb, fmt, codec, close=True, **kw):
    w = segz.Writer(path, W, H, fmt, fb, codec, **kw)
    for f in frames:
        w.write(f)
    w.close(finish=close)
    return path


def raises(fn, *needles):
    try:
        fn()
    except segz.SegzError as e:
        for n in needles:
            assert n in str(e), "error %r does not say %r" % (str(e), n)
        return str(e)
    raise AssertionError("no SegzError raised")


def cli(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = segz.main(list(args))
    return rc, buf.getvalue()


# ------------------------------------------------------------------------------------------------------------------ #

def test_transform_reference(tmp):
    """The worked example of docs/segment-format.md, then both transforms against a per-pixel implementation."""
    px = [0x123, 0xABC, 0x000, 0xFFF]
    raw = segz.pack_mono12p(px)
    assert raw.hex() == "23c1ab00f0ff", raw.hex()
    assert segz.split12p(raw).hex() == "12ab00ffc3f0", segz.split12p(raw).hex()
    eight = bytes([0x01, 0x03, 0x00, 0x00, 0x80, 0x00, 0x00, 0xFF])
    assert segz.bitshuffle(eight).hex() == "8382808080808090", segz.bitshuffle(eight).hex()

    def naive_split(d):
        hi, lo = bytearray(), bytearray()
        for i in range(0, len(d), 3):
            p0, p1 = d[i] | (d[i + 1] & 15) << 8, d[i + 1] >> 4 | d[i + 2] << 4
            hi += bytes([p0 >> 4, p1 >> 4])
            lo.append((p0 & 15) | (p1 & 15) << 4)
        return bytes(hi + lo)

    def naive_shuffle(d):
        q, out = len(d) // 8, bytearray()
        for b in range(8):
            for i in range(q):
                out.append(sum(((d[8 * i + k] >> b) & 1) << k for k in range(8)))
        return bytes(out) + d[8 * q:]

    rnd = random.Random(5)
    for n in (0, 3, 24, 27, 300, 3003):
        d = rnd.randbytes(n)
        assert segz.split12p(d) == naive_split(d) and segz.unsplit12p(segz.split12p(d)) == d
    for n in (0, 1, 7, 8, 9, 64, 1003):
        d = rnd.randbytes(n)
        assert segz.bitshuffle(d) == naive_shuffle(d) and segz.unbitshuffle(segz.bitshuffle(d)) == d
    for t in segz.TRANSFORM_NAMES:
        for f in frames12():
            assert len(segz.forward(t, f)) == len(f) and segz.inverse(t, segz.forward(t, f)) == f
    for t in (0, 2):
        for f in frames8():
            assert segz.inverse(t, segz.forward(t, f)) == f
    assert segz.default_transform(segz.CODEC_ZSTD, "Mono8", FB8) == 0 and segz.default_transform(segz.CODEC_ZSTD, "Mono12p", FB12) == 1
    assert segz.default_transform(segz.CODEC_ZSTD, "Mono16", 2 * FB8) == 0 and segz.default_transform(segz.CODEC_LZ4, "Mono12p", FB12) == 3


def roundtrip(tmp, codec, tag):
    for fmt, fb, frames in (("Mono12p", FB12, frames12()), ("Mono8", FB8, frames8())):
        for tr in (None, "identity", "bitshuffle") + (("split12p", "split12p+bitshuffle") if fmt == "Mono12p" else ()):
            p = write(os.path.join(tmp, "rt_%s_%s_%s.binz" % (tag, fmt, tr)), frames, fb, fmt, codec, transform=tr)
            r = segz.Reader(p)
            assert r.refresh() == len(frames) and r.complete and (r.w, r.h, r.fmt, r.fb) == (W, H, fmt, fb)
            for k in (3, 0, 4, 1, 2, 4, 0):   # random access, in any order
                assert r.read(k) == frames[k], (codec, fmt, tr, k)
            planes = segz.split12p(frames[1]) if r.transform & segz.T_SPLIT12P else None
            assert r.read(1).planes == planes and r.read(1).disk_ms >= 0, (codec, fmt, tr)
            assert segz.frame_count(p) == len(frames) and segz.raw_size(p) == len(frames) * fb
            assert segz.read_frame(p, 2) == frames[2] and segz.latest_frame(p) == (4, frames[4])
            raises(lambda: r.read(5), "out of range")


def test_roundtrip_none(tmp):
    roundtrip(tmp, "none", "none")


def test_roundtrip_zstd(tmp):
    if not segz.codec_available("zstd")[0]:
        return "SKIPPED: no zstd library (%s)" % raises(lambda: segz.compress(segz.CODEC_ZSTD, b"x"), "zstandard")
    roundtrip(tmp, "zstd", "zstd")
    p = write(os.path.join(tmp, "dark.binz"), [segz.dark_frame(W, H, i) for i in range(8)], FB12, "Mono12p", "zstd")
    assert os.path.getsize(p) < 8 * FB12 / 1.5, "a dark sky must compress"
    return "library: %s" % segz.codec_available("zstd")[2]


def test_roundtrip_lz4_real(tmp):
    if not REAL_LZ4:
        raises(lambda: segz.compress(segz.CODEC_LZ4, b"x"), "install", "lz4")
        return "SKIPPED: the lz4 package is not installed (compressing says so; codec 2 is tested below with a stand-in encoder)"
    roundtrip(tmp, "lz4", "lz4real")
    for f in frames12():   # the built-in decoder against the real library
        t = segz.forward(3, f)
        assert segz.lz4_block_decode(REAL_LZ4.compress(t, store_size=False), len(t)) == t


def test_lz4_builtin_decoder(tmp):
    """Codec 2 end to end with the encoder of this file, read back with the decoder of tools/segz.py (no lz4 package)."""
    rnd = random.Random(3)
    for d in (b"", b"a", b"abc" * 5, bytes(1000), rnd.randbytes(300), b"0123456789abcdef" * 400, bytes(70000) + b"x" * 13,
              segz.forward(3, segz.dark_frame(W, H, 1))):
        assert segz.lz4_block_decode(lz4_encode(d), len(d)) == d
        if REAL_LZ4:
            assert REAL_LZ4.decompress(lz4_encode(d), uncompressed_size=len(d)) == d
    raises(lambda: segz.lz4_block_decode(lz4_encode(bytes(1000))[:-3], 1000), "lz4")
    raises(lambda: segz.lz4_block_decode(b"\x10a\x09\x00", 100), "lz4")   # offset before the start of the block
    with lz4_lib(FAKE_LZ4):
        roundtrip(tmp, "lz4", "lz4fake")
        p = write(os.path.join(tmp, "dark_lz4.binz"), [segz.dark_frame(W, H, i) for i in range(4)], FB12, "Mono12p", "lz4")
    assert segz.Reader(p).transform == 3 and os.path.getsize(p) < 4 * FB12 / 1.5, "bit planes of a dark sky must compress"
    with lz4_lib(None):    # reading without the package: the built-in decoder; writing: a clear error
        assert segz.Reader(p).read(3) == segz.dark_frame(W, H, 3)
        raises(lambda: segz.Writer(os.path.join(tmp, "never.binz"), W, H, "Mono12p", FB12, "lz4"), "install", "lz4")
        assert not os.path.exists(os.path.join(tmp, "never.binz"))


def test_truncated(tmp):
    frames = frames12()
    full = write(os.path.join(tmp, "full.binz"), frames, FB12, "Mono12p", "none")
    data = open(full, "rb").read()
    offs = segz.Reader(full).all_offsets()
    index_at = offs[-1] + 16 + FB12
    assert data[index_at:index_at + 8] == segz.IDX_MAGIC and len(data) == index_at + 8 + 8 * 5 + 32
    cases = {"inside the payload of frame 3": (offs[3] + 16 + 100, 3), "inside the header of frame 2": (offs[2] + 7, 2),
             "just before the index": (index_at, 5), "inside the index": (index_at + 20, 5), "inside the footer": (len(data) - 5, 5),
             "header only": (64, 0)}
    for what, (cut, n) in cases.items():
        p = os.path.join(tmp, "cut_%d.binz" % cut)
        with open(p, "wb") as f:
            f.write(data[:cut])
        r = segz.Reader(p)
        assert r.refresh() == n and not r.complete, what
        assert [r.read(k) for k in range(n)] == frames[:n], what
        assert segz.frame_count(p) == n
        if n:
            assert r.latest() == (n - 1, frames[n - 1])
        else:
            raises(r.latest, "no complete frame")
    raises(lambda: segz.Reader(write(os.path.join(tmp, "short.binz"), [], FB12, "Mono12p", "none")).read(0), "out of range")
    with open(os.path.join(tmp, "tiny.binz"), "wb") as f:
        f.write(data[:30])
    raises(lambda: segz.Reader(os.path.join(tmp, "tiny.binz")), "bad magic")
    assert segz.frame_count(os.path.join(tmp, "tiny.binz")) == 0
    # recover: a new closed file, the damaged one untouched
    cut = os.path.join(tmp, "cut_%d.binz" % (offs[3] + 16 + 100))
    before = open(cut, "rb").read()
    os.mkdir(os.path.join(tmp, "recovered"))
    rc, out = cli("recover", cut, "--out", os.path.join(tmp, "recovered"))
    assert rc == 0, out
    r = segz.Reader(os.path.join(tmp, "recovered", os.path.basename(cut)))
    assert r.refresh() == 3 and r.complete and [r.read(k) for k in range(3)] == frames[:3] and open(cut, "rb").read() == before
    assert cli("verify", r.path)[0] == 0 and cli("verify", cut)[0] == 1 and cli("verify", cut, "--allow-unclosed")[0] == 0


def test_growing_file(tmp):
    """A segment being written: no footer, the reader follows it and never returns a frame that is not complete."""
    frames = frames12()
    p = os.path.join(tmp, "live.binz")
    codec = "zstd" if segz.codec_available("zstd")[0] else "none"
    w = segz.Writer(p, W, H, "Mono12p", FB12, codec)
    r = segz.reader(p)
    w.flush()
    assert r.refresh() == 0 and segz.frame_count(p) == 0
    for k, f in enumerate(frames):
        w.write(f)   # (no flush asked: a frame written is a frame a reader finds, whatever the buffer of the file)
        assert os.path.getsize(p) == w.pos, "a frame written must be in the file at once"
        assert segz.frame_count(p) == k + 1 and segz.latest_frame(p) == (k, f) and not r.complete
        with open(p, "ab") as g:      # the next record half written by the acquisition
            g.write(struct.pack("<4sIII", segz.REC_MAGIC, 5000, 0, k + 1) + b"\x55" * 100)
        assert segz.latest_frame(p) == (k, f), "a partial record must not count"
        os.truncate(p, w.pos)
    w.close()
    assert r.refresh() == len(frames) and r.complete and r.read(1) == frames[1] and segz.latest_frame(p) == (4, frames[4])


def test_bad_files(tmp):
    frames = frames12()
    good = open(write(os.path.join(tmp, "good.binz"), frames, FB12, "Mono12p", "none"), "rb").read()

    def variant(name, change, fix_crc=True):
        b = bytearray(good)
        change(b)
        if fix_crc:
            b[60:64] = struct.pack("<I", zlib.crc32(bytes(b[:60])))
        p = os.path.join(tmp, name)
        with open(p, "wb") as f:
            f.write(b)
        return p

    raises(lambda: segz.Reader(variant("magic.binz", lambda b: b.__setitem__(slice(0, 4), b"RIFF"))), "bad magic")
    raises(lambda: segz.Reader(variant("codec.binz", lambda b: b.__setitem__(12, 9))), "unknown codec id 9", "update")
    raises(lambda: segz.Reader(variant("transform.binz", lambda b: b.__setitem__(13, 7))), "unknown transform id 7")
    raises(lambda: segz.Reader(variant("version.binz", lambda b: b.__setitem__(8, 2))), "version 2")
    raises(lambda: segz.Reader(variant("hcrc.binz", lambda b: b.__setitem__(16, 65), fix_crc=False)), "header CRC")
    raises(lambda: segz.Writer(os.path.join(tmp, "x.binz"), W, H, "Mono12p", FB12, "brotli"), "unknown codec")
    raises(lambda: segz.Writer(os.path.join(tmp, "x.binz"), W, H, "Mono12p", FB12 + 1, "none", transform="split12p"), "multiple of 3")
    assert not os.path.exists(os.path.join(tmp, "x.binz"))
    # one bit flipped in the payload of frame 2: that frame is refused, the others are read
    offs = segz.Reader(os.path.join(tmp, "good.binz")).all_offsets()
    p = variant("flip.binz", lambda b: b.__setitem__(offs[2] + 16 + 1000, b[offs[2] + 16 + 1000] ^ 4), fix_crc=False)
    r = segz.Reader(p)
    assert r.refresh() == 5 and r.read(1) == frames[1] and r.read(3) == frames[3]
    raises(lambda: r.read(2), "frame 2", "CRC mismatch")
    assert cli("verify", p)[0] == 1 and "CRC mismatch" in cli("verify", p)[1]
    if segz.codec_available("zstd")[0]:
        z = write(os.path.join(tmp, "zflip.binz"), frames, FB12, "Mono12p", "zstd")
        b = bytearray(open(z, "rb").read())
        o = segz.Reader(z).all_offsets()[3] + 16 + 40
        b[o] ^= 0x10
        with open(z, "wb") as f:
            f.write(b)
        raises(lambda: segz.Reader(z).read(3), "frame 3")
    # a newest frame that is damaged: the live view falls back on the one before
    p = variant("lastbad.binz", lambda b: b.__setitem__(offs[4] + 16 + 7, b[offs[4] + 16 + 7] ^ 1), fix_crc=False)
    assert segz.Reader(p).latest() == (3, frames[3])
    # damaged index of a closed file: the records are scanned instead
    idx = offs[4] + 16 + FB12
    p = variant("badindex.binz", lambda b: b.__setitem__(idx + 8 + 3, 0x77), fix_crc=False)
    r = segz.Reader(p)
    assert r.refresh() == 5 and [r.read(k) for k in range(5)] == frames
    assert cli("verify", p)[0] == 1
    # a frame of the wrong size is refused by the writer
    w = segz.Writer(os.path.join(tmp, "size.binz"), W, H, "Mono12p", FB12, "none")
    raises(lambda: w.write(b"123"), "frame of 3 bytes")
    w.close()


def session_json(folder, name, fmt, fb, w=W, h=H):
    with open(os.path.join(folder, name), "w") as f:
        json.dump({"width": str(w), "height": str(h), "pixel_format": fmt, "frame_bytes": fb, "exposure_us": "40000.0",
                   "resulting_frame_rate": "25.0"}, f)


def seg_csv(folder, name, utc0, n, fi0):
    with open(os.path.join(folder, name + ".csv"), "w") as f:
        f.write("Local_UT,Camera_Timestamp,BlockID,Frame_Index,Status\n")
        for k in range(n):
            t = utc0 + k / 25.0
            f.write("20261213_%02d%02d%02d.%06d,%d,%d,%d,ok\n" % (t // 3600, t % 3600 // 60, int(t % 60), round(t % 1 * 1e6) % 1000000,
                                                                 k * 40000, fi0 + k, fi0 + k))


def test_cli(tmp):
    night = os.path.join(tmp, "night_cli")
    os.mkdir(night)
    session_json(night, "session_20261213_200000.000000.json", "Mono12p", FB12)
    codec = "zstd" if segz.codec_available("zstd")[0] else "none"
    raws = {}
    for i in range(3):
        name = "seg_20261213_2%05d.%06d" % (i * 200, 123456)
        raws[name] = b"".join(segz.dark_frame(W, H, 10 * i + k) for k in range(4 + i))
        with open(os.path.join(night, name + ".bin"), "wb") as f:
            f.write(raws[name])
    listing = sorted(os.listdir(night))
    rc, out = cli("compress", night, "--codec", codec, "--jobs", "2", "--verify")
    assert rc == 0 and "ratio" in out and "MB/s" in out, out
    assert sorted(os.listdir(night)) == sorted(listing + [n + ".binz" for n in raws]), "only the .binz files are new"
    for name, raw in raws.items():
        assert open(os.path.join(night, name + ".bin"), "rb").read() == raw, "the raw file is untouched"
    rc, out = cli("verify", night, "--against", night, "--jobs", "2")
    assert rc == 0 and out.count("identical") == 3, out
    one = os.path.join(night, sorted(raws)[0])
    assert cli("verify", one + ".binz", "--against", one + ".bin")[0] == 0 and cli("info", one + ".binz")[0] == 0
    assert "complete" in cli("info", one + ".binz")[1] and "Mono12p" in cli("info", one + ".binz")[1]
    other = os.path.join(night, sorted(raws)[1])
    rc, out = cli("verify", one + ".binz", "--against", other + ".bin")
    assert rc == 1 and "FAILED" in out, out
    # nothing is overwritten: a second run skips the folder, refuses a named file, and decompress refuses next to the raw file
    before = {n: os.stat(os.path.join(night, n)).st_mtime_ns for n in os.listdir(night)}
    rc, out = cli("compress", night, "--codec", codec)
    assert rc == 0 and "already compressed" in out, out
    rc, out = cli("compress", one + ".bin", "--codec", codec)
    assert rc == 1 and "exists" in out, out
    rc, out = cli("decompress", one + ".binz")
    assert rc == 1 and "exists" in out, out
    assert before == {n: os.stat(os.path.join(night, n)).st_mtime_ns for n in os.listdir(night)}, "nothing touched, no temporary file left"
    back = os.path.join(tmp, "back")
    os.mkdir(back)
    rc, out = cli("decompress", night, "--out", back, "--jobs", "2")
    assert rc == 0, out
    for name, raw in raws.items():
        assert open(os.path.join(back, name + ".bin"), "rb").read() == raw, "decompress gives the original byte for byte"
    # a raw file that ends inside a frame cannot be stored silently
    part = os.path.join(tmp, "part")
    os.mkdir(part)
    session_json(part, "session_20261213_200000.000000.json", "Mono12p", FB12)
    with open(os.path.join(part, "seg_20261213_200000.000001.bin"), "wb") as f:
        f.write(raws[sorted(raws)[0]][:2 * FB12 + 500])
    rc, out = cli("compress", part, "--codec", codec)
    assert rc == 1 and "after the last complete frame" in out and len(os.listdir(part)) == 2, out
    rc, out = cli("compress", part, "--codec", codec, "--allow-partial-tail")
    assert rc == 0 and "500 trailing bytes NOT stored" in out, out
    assert cli("verify", part, "--against", part)[0] == 1, "the raw file is longer: verify must say so"
    # a leftover temporary file of an interrupted run is not replaced either
    left = os.path.join(tmp, "left")
    os.mkdir(left)
    session_json(left, "session_20261213_200000.000000.json", "Mono8", FB8)
    with open(os.path.join(left, "seg_20261213_200000.000001.bin"), "wb") as f:
        f.write(b"".join(frames8()))
    with open(os.path.join(left, "seg_20261213_200000.000001.binz.part"), "wb") as f:
        f.write(b"precious")
    rc, out = cli("compress", left, "--codec", codec)
    assert rc == 1 and open(os.path.join(left, "seg_20261213_200000.000001.binz.part"), "rb").read() == b"precious", out
    os.rename(os.path.join(left, "seg_20261213_200000.000001.binz.part"), os.path.join(left, "kept"))
    assert cli("compress", left, "--codec", codec)[0] == 0 and cli("verify", left, "--against", left)[0] == 0   # Mono8


def test_night_scan(tmp):
    """replay.Night and night_summary on a folder that mixes raw and compressed segments. Segment C exists in both
    kinds, and its .binz holds other frames (and one more) to prove that the raw one is used and nothing counted twice."""
    night = os.path.join(tmp, "13")
    os.mkdir(night)
    codec = "zstd" if segz.codec_available("zstd")[0] else "none"
    session_json(night, "session_20261213_200000.000000.json", "Mono12p", FB12)
    fa, fb_, fc, fd = ([segz.dark_frame(W, H, 100 * s + k) for k in range(n)] for s, n in ((1, 4), (2, 5), (3, 3), (4, 6)))
    names = ["seg_20261213_20%02d00.250000" % m for m in (0, 2, 4, 6)]
    with open(os.path.join(night, names[0] + ".bin"), "wb") as f:                      # A: raw only
        f.write(b"".join(fa))
    write(os.path.join(night, names[1] + ".binz"), fb_, FB12, "Mono12p", codec)         # B: compressed only
    with open(os.path.join(night, names[2] + ".bin"), "wb") as f:                      # C: both
        f.write(b"".join(fc))
    write(os.path.join(night, names[2] + ".binz"), fd[:4], FB12, "Mono12p", codec)
    write(os.path.join(night, names[3] + ".binz"), fd, FB12, "Mono12p", codec, close=False)   # D: being written, no footer
    for i, (name, n) in enumerate(zip(names, (4, 5, 3, 6))):
        seg_csv(night, name, 20 * 3600 + 120 * i + 0.25, n, 1000 * i)
    open(os.path.join(night, "seg_20261213_200800.250000.binz.part"), "wb").close()    # a conversion in progress: ignored
    assert [os.path.basename(p) for p in segz.list_segments(night)] == [names[0] + ".bin", names[1] + ".binz", names[2] + ".bin", names[3] + ".binz"]
    n = replay.Night(night)
    n.refresh(max_age=0)
    assert n.total == 4 + 5 + 3 + 6 and [s.n for s in n.segs] == [4, 5, 3, 6], [s.n for s in n.segs]
    expect = fa + fb_ + fc + fd
    for g in (0, 3, 4, 8, 9, 11, 12, 17, 5):
        data, meta = n.frame(g)
        assert data == expect[g] and meta["g"] == g and (meta["w"], meta["h"], meta["fmt"]) == (W, H, "Mono12p"), g
    assert n.frame(4)[1]["segment"] == names[1] + ".binz" and n.frame(9)[1]["segment"] == names[2] + ".bin"
    assert abs(n.frame(5)[1]["utc"] - (replay.ts("20261213", "200200", "25") + 1 / 25.0)) < 1e-3, "the csv of a .binz is found"
    assert n.first_fi(n.segs[1]) == 1000 and n.first_fi(n.segs[3]) == 3000
    sm = replay.night_summary(night)
    disk = sum(os.path.getsize(os.path.join(night, f)) for f in os.listdir(night) if f.endswith((".bin", ".binz")))
    assert sm["segments"] == 4 and sm["frames"] == 18 and sm["compressed"] == 2 and sm["gb"] == round(disk / 1e9, 1), sm
    zdisk = sum(os.path.getsize(os.path.join(night, x + ".binz")) for x in (names[1], names[3]))
    assert sm["ratio"] == round(11 * FB12 / zdisk, 2) and (sm["w"], sm["h"], sm["fmt"]) == (W, H, "Mono12p"), sm
    # the acquisition appends to D: the night follows, without being looked at whole (the date of the folder did not
    # move): the frames of a compressed segment are counted in its records, not from its size
    os.utime(night, (time.time() - 60, time.time() - 60))
    n.refresh(max_age=0)
    whole = n.whole_t
    with open(os.path.join(night, names[3] + ".binz"), "ab") as f:
        payload = segz.compress(segz.CODECS[codec], segz.forward(segz.default_transform(segz.CODECS[codec], "Mono12p", FB12), fa[0]))
        f.write(struct.pack("<4sIII", segz.REC_MAGIC, len(payload), zlib.crc32(fa[0]), 6) + payload)
    n.t -= 1
    n.refresh(max_age=0.5)
    assert n.total == 19 and n.frame(18)[0] == fa[0] and n.whole_t == whole and n.known is not None, (n.total, n.known)
    n.refresh(max_age=0)
    assert n.total == 19 and n.frame(18)[0] == fa[0]
    # a plain raw night gives what it gave before compressed segments existed
    plain = os.path.join(tmp, "plain")
    os.mkdir(plain)
    session_json(plain, "session_20261213_200000.000000.json", "Mono8", FB8)
    f8 = frames8()
    with open(os.path.join(plain, names[0] + ".bin"), "wb") as f:
        f.write(b"".join(f8) + b"partial frame")
    seg_csv(plain, names[0], 20 * 3600 + 0.25, 5, 0)
    n = replay.Night(plain)
    n.refresh(max_age=0)
    sm = replay.night_summary(plain)
    assert n.total == 5 and n.frame(4)[0] == f8[4] and sm["frames"] == 5 and sm["compressed"] == 0 and "ratio" not in sm, sm
    return night, names, fd + [fa[0]], fc


def test_server(tmp):
    """Server side: live view (latest complete frame), newest segment, ground truth label kept across .bin -> .binz."""
    night, names, fd, fc = test_night_scan(tmp)
    if "numpy" not in sys.modules:
        try:
            importlib.import_module("meteorlink.machine.sounds")
        except ImportError:   # sounds.py needs numpy; nothing here uses it
            sys.modules["meteorlink.machine.sounds"] = types.ModuleType("meteorlink.machine.sounds")
    from meteorlink.campaign.status import newest_segment
    from meteorlink.recording.frames import frame_to_hi_lo, latest_frame
    from meteorlink.recording.review import GtContext
    data, meta = latest_frame(night)
    assert data == fd[-1] and meta["segment"] == names[3] + ".binz" and meta["frame_in_segment"] == 6, meta
    hi, lo = frame_to_hi_lo(data, W, H, "Mono12p")
    assert len(hi) == W * H and len(lo) == W * H
    assert os.path.basename(newest_segment(night)[0]) == names[3] + ".binz"
    with open(os.path.join(night, names[3] + ".binz"), "ab") as f:   # a record being written: the frame before is shown
        f.write(struct.pack("<4sIII", segz.REC_MAGIC, 4000, 0, 7) + b"\x00" * 50)
    assert latest_frame(night)[1]["frame_in_segment"] == 6
    os.rename(os.path.join(night, names[3] + ".binz"), os.path.join(night, "aside"))
    data, meta = latest_frame(night)      # now the newest segment is C, which has both kinds: the raw one
    assert data == fc[-1] and meta["segment"] == names[2] + ".bin" and meta["frame_in_segment"] == 2, meta
    n = replay.Night(night)
    n.refresh(max_age=0)
    ctx = types.SimpleNamespace(night=n, idx=n.idx)
    assert GtContext._night_g(ctx, names[1] + ".bin", 2, None) == 4 + 2, "a label made on seg.bin is found in seg.binz"
    assert GtContext._night_g(ctx, names[1] + ".binz", 2, None) == 6 and GtContext._night_g(ctx, names[2] + ".bin", 1, None) == 10


def test_review_alone(tmp):
    """recording/ works without the rest: it loads no module of the campaign, sees no night without a host, and reads
    the nights a host gives."""
    night = test_night_scan(tmp)[0]
    code = r"""
import os, sys
from meteorlink.recording import host, review
loaded = sorted(m for m in sys.modules if m.startswith(("meteorlink.campaign", "meteorlink.machine", "meteorlink.web")))
assert not loaded, loaded
night = sys.argv[1]
assert review.replay_sources({}) == {"running": None, "running_all": [], "nights": []}
assert not review.night_allowed(night)
class H(host.Host):
    def night_roots(self): return [(os.path.dirname(night), "night")]
host.set_host(H())
s = review.replay_sources({})
assert os.path.basename(night) in [n["name"] for n in s["nights"]] and all(n["kind"] == "night" and not n["running"] for n in s["nights"]), s
i = review.replay_info({"folder": [night]})
assert i["total"] > 0 and i["live"] is False and i["simulated"] is False, i
png, meta = review.replay_frame({"folder": [night], "g": ["0"]})
assert png[:4] == b"\x89PNG" and meta["total"] == i["total"]
# the live view asks whether the folder may be read for each image: a yes is kept 2 s, a no is never kept
asked = []
class H1(H):
    def night_roots(self):
        asked.append(1)
        return H.night_roots(self)
host.set_host(H1())
review.ALLOWED.clear()
assert all(review.night_allowed(night) for _ in range(50)) and len(asked) == 1, len(asked)
assert not review.night_allowed("/not/a/night") and not review.night_allowed("/not/a/night") and len(asked) == 3, len(asked)
review.ALLOWED[night] -= review.ALLOWED_S + 0.1
assert review.night_allowed(night) and len(asked) == 4, len(asked)
host.set_host(host.Host())   # the folder is no longer one of the nights: seen within ALLOWED_S
review.ALLOWED[night] -= review.ALLOWED_S + 0.1
assert not review.night_allowed(night) and not review.night_allowed(night)
review.ALLOWED.clear()
# a page that keeps asking does not wait for the check: it is made again in the background before the yes ends
import time
slow = []
class H3(H):
    def night_roots(self):
        slow.append(time.monotonic())
        time.sleep(0.3)
        return H.night_roots(self)
def checked():   # the check in the background has ended
    for _ in range(300):
        if not review.CHECKING:
            return True
        time.sleep(0.01)
def aged(part):
    review.ALLOWED[night] -= review.ALLOWED_S * part + 0.1
host.set_host(H3())
assert review.night_allowed(night) and len(slow) == 1 and not review.CHECKING   # the first time: waited for
assert all(review.night_allowed(night) for _ in range(30)) and len(slow) == 1 and not review.CHECKING   # a fresh yes: nothing asked
aged(0.5)   # in the second half of its time
t = time.monotonic()
assert all(review.night_allowed(night) for _ in range(30)) and time.monotonic() - t < 0.2, time.monotonic() - t   # nobody waits
assert review.CHECKING == {night} and checked() and len(slow) == 2, len(slow)   # one check for these 30 requests
assert slow[1] - 0.2 < review.ALLOWED[night] <= slow[1], "the yes dates from the start of its check, not from its end"
assert review.night_allowed(night) and len(slow) == 2 and not review.CHECKING   # fresh again
host.set_host(host.Host())   # the folder is no longer one of the nights: the check in the background takes the yes away
aged(0.5)
assert review.night_allowed(night) and checked()   # (that yes was still good: less than ALLOWED_S after its check)
assert night not in review.ALLOWED and not review.night_allowed(night)
class H4(H):   # a check that fails in the background says nothing: the yes ends at its time, and the request then says it
    def night_roots(self): raise OSError("the disk")
host.set_host(H())
assert review.night_allowed(night)
host.set_host(H4())
aged(0.5)
import threading
said = []
threading.excepthook = said.append   # (what a thread that ends on an error would print)
assert review.night_allowed(night) and checked() and night in review.ALLOWED and not said, said
aged(0.5)
try:
    review.night_allowed(night)
    raise AssertionError("a check that fails")
except OSError:
    pass
# the answer of the check that started last is the one kept
host.set_host(H())
now = time.monotonic()
review.REFUSED.clear()
review.ALLOWED[night] = now
assert review._checked(night, now - 1) and review.ALLOWED[night] == now   # (an older yes does not make this one older)
assert review._checked(night, now + 1) and review.ALLOWED[night] == now + 1
host.set_host(host.Host())
assert not review._checked(night, now) and review.ALLOWED[night] == now + 1   # (a no of before a yes does not take it away)
assert not review._checked(night, now + 2) and night not in review.ALLOWED
assert not review._checked(night, now + 3) and night not in review.ALLOWED
assert not review._checked(night, now + 1) and review.REFUSED[night] == now + 3   # (an older no does not make that one older)
host.set_host(H())   # a slow check that ends on a yes after a later one said no: that yes is not kept
assert review._checked(night, now + 2.5) and night not in review.ALLOWED
assert review._checked(night, now + 4) and review.ALLOWED[night] == now + 4
# no thread to be had: the request is answered all the same, and the next one starts the check again
host.set_host(H3())   # (a check that lasts: it is still going on when it is looked at)
review.ALLOWED[night] = time.monotonic() - review.ALLOWED_S / 2 - 0.1
real_start = threading.Thread.start
def no_start(self): raise RuntimeError("can't start new thread")
threading.Thread.start = no_start
try:
    assert review.night_allowed(night) and not review.CHECKING
finally:
    threading.Thread.start = real_start
assert review.night_allowed(night) and review.CHECKING == {night} and checked() and not said, said
review.ALLOWED.clear()
review.REFUSED.clear()
class H2(host.Host):   # a night recorded now into a folder of its own, outside the folders of the nights
    def night_roots(self): return []
    def running_night(self): return {"running": True, "out": night}
host.set_host(H2())
s = review.replay_sources({})
assert s["running"] == night and [(n["folder"], n["kind"], n["running"]) for n in s["nights"]] == [(night, "custom", True)], s
print("ok")
"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # (run there: python -c looks in its folder first)
    r = subprocess.run([sys.executable, "-c", code, night], capture_output=True, text=True, cwd=root,
                       env=dict(os.environ, PYTHONPATH=root, HOME=tmp))
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr


def test_sources_kept(tmp):
    """The list of the nights does not list the segments of every night for every request: the summary of a night that
    is not being recorded is kept while the dates of its folders stay the same."""
    from meteorlink.recording import host, review
    root = os.path.join(tmp, "nights")   # one night alone in its folder of nights
    os.mkdir(root)
    night = os.path.join(root, "13")
    os.rename(test_night_scan(tmp)[0], night)
    os.utime(night)   # (a file has just come in it)
    old = time.time() - 60

    def settle():   # the folders of the night as they are a minute after its last file
        for d in (night, os.path.join(night, "ground_truth")):
            if os.path.isdir(d):
                os.utime(d, (old, old))

    class Nights(host.Host):
        live = False
        def night_roots(self): return [(root, "night")]
        def running_night(self): return {"running": True, "out": night} if self.live else {"running": False}
    made = []
    real = replay.night_summary
    before = host.host()
    replay.night_summary = lambda d: made.append(d) or real(d)
    try:
        host.set_host(Nights())
        review.SUMMARY.clear()
        first = review.replay_sources({})
        assert len(made) == 1 and not review.SUMMARY, "a folder that has just changed: its summary is not kept"
        settle()
        a, b = review.replay_sources({}), review.replay_sources({})
        assert len(made) == 2 and a == b == first and list(review.SUMMARY) == [night], (len(made), list(review.SUMMARY))
        a["nights"][0]["segments"] = -1   # (what a request is given is its own)
        assert review.replay_sources({}) == first
        # a segment comes: the date of the folder changes, the summary is made again
        seg = os.path.join(night, "seg_20261213_201000.250000.bin")
        with open(seg, "wb") as f:
            f.write(segz.dark_frame(W, H, 7))
        c = review.replay_sources({})
        assert len(made) == 3 and c["nights"][0]["segments"] == first["nights"][0]["segments"] + 1
        os.remove(seg)
        settle()
        assert review.replay_sources({}) == first and len(made) == 3   # (the folder as it was: the summary kept is the one)
        # a label comes: counted at once
        gt = review.gt_file(night)
        os.makedirs(os.path.dirname(gt), exist_ok=True)
        with open(gt, "w") as f:
            json.dump({"entries": [{}, {}]}, f)
        settle()
        os.utime(gt, (old, old))
        assert review.replay_sources({})["nights"][0]["labels"] == 2 and len(made) == 4
        # the night being recorded is never kept
        Nights.live = True
        for _ in range(3):
            assert review.replay_sources({})["nights"][0]["running"] is True
        assert len(made) == 7
        Nights.live = False
        # kept SUMMARY_S at most
        assert review.replay_sources({}) and len(made) == 7
        sig, t, sm = review.SUMMARY[night]
        review.SUMMARY[night] = (sig, t - review.SUMMARY_S - 1, sm)
        assert review.replay_sources({}) and len(made) == 8
        # a night that is no longer listed is forgotten
        os.rename(night, os.path.join(tmp, "elsewhere"))
        os.mkdir(root + "_empty")
        Nights.night_roots = lambda self: [(root + "_empty", "night")]
        assert review.replay_sources({})["nights"] == [] and not review.SUMMARY
    finally:
        replay.night_summary = real
        host.set_host(before)
        review.SUMMARY.clear()


def main():
    tests = [test_sources_kept, test_transform_reference, test_roundtrip_none, test_roundtrip_zstd, test_roundtrip_lz4_real, test_lz4_builtin_decoder,
             test_truncated, test_growing_file, test_bad_files, test_cli, test_night_scan, test_server, test_review_alone]
    print("python %s, zstd: %s, lz4: %s" % (sys.version.split()[0], segz.codec_available("zstd")[2] or "missing",
                                             "lz4 package" if REAL_LZ4 else "package missing (built-in decoder only)"))
    failed = 0
    for t in tests:
        with tempfile.TemporaryDirectory(prefix="segz_test_") as tmp:
            try:
                note = t(tmp)
                note = note if isinstance(note, str) else ""
                print("%-5s %-28s %s" % ("skip" if note.startswith("SKIPPED") else "ok", t.__name__, note))
            except Exception:
                import traceback
                failed += 1
                print("FAIL  %s" % t.__name__)
                traceback.print_exc()
    print("%d tests, %d failed" % (len(tests), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
