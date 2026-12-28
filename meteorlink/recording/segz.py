#!/usr/bin/env python3
"""Lossless compressed raw segments (seg_<UTC>.binz): reference reader / writer and command line tool.

The format is specified in docs/segment-format.md (that document, not this file, is the reference). In short:
a 64-byte header (geometry, codec, transform), then one record per frame (16-byte record header + payload, every
frame compressed on its own so that any frame is read in O(1)), then an index (offset of every record) and a
32-byte footer written when the file is closed. A file without footer (acquisition running, or crashed) is read by
scanning its records.

    python3 tools/segz.py info FILE.binz
    python3 tools/segz.py compress NIGHT_FOLDER --codec zstd --jobs 8
    python3 tools/segz.py verify NIGHT_FOLDER --against NIGHT_FOLDER
    python3 tools/segz.py decompress FILE.binz --out DIR
    python3 tools/segz.py recover FILE.binz --out DIR     (a segment left without index and footer by a crash)
    python3 tools/segz.py bench                           (speed of this implementation on synthetic frames)

Nothing is ever deleted or overwritten by this tool: an existing destination is refused, the result is written under
a temporary name and renamed at the end. Standard library only (zstd: compression.zstd of Python >= 3.14, else the
zstandard package; lz4: the lz4 package to compress, a slow built-in decoder to read when it is missing). numpy, when
it is installed, only makes the inverse of split12p faster (the same bytes): what the Viewer reads of every frame.
"""

import argparse
import array
import collections
import json
import os
import re
import struct
import sys
import threading
import time
import zlib

from meteorlink.recording import host, layout, native

try:
    import numpy as np
except ImportError:   # unsplit12p in pure Python
    np = None

EXT = ".binz"
MAGIC = b"MLSEGZ\x1a\n"       # start of file
REC_MAGIC = b"MLFR"           # start of every frame record
IDX_MAGIC = b"MLSEGIDX"       # start of the index block
END_MAGIC = b"MLSEGEND"       # last 8 bytes of a closed file
VERSION = 1
HEADER = struct.Struct("<8sHHBBbBIIII24sII")   # 64 bytes, see docs/segment-format.md
RECORD = struct.Struct("<4sIII")               # magic, payload size, CRC-32 of the original frame, frame number
FOOTER = struct.Struct("<QQII8s")              # index offset, frame count, CRC-32 of the index entries, reserved, magic
assert HEADER.size == 64 and RECORD.size == 16 and FOOTER.size == 32

CODEC_NONE, CODEC_ZSTD, CODEC_LZ4 = 0, 1, 2
CODECS = {"none": CODEC_NONE, "zstd": CODEC_ZSTD, "lz4": CODEC_LZ4}
CODEC_NAMES = {v: k for k, v in CODECS.items()}
T_IDENTITY, T_SPLIT12P, T_BITSHUFFLE, T_SPLIT12P_BITSHUFFLE = 0, 1, 2, 3
TRANSFORM_NAMES = {0: "identity", 1: "split12p", 2: "bitshuffle", 3: "split12p+bitshuffle"}
TRANSFORMS = {v: k for k, v in TRANSFORM_NAMES.items()}

SEG_NAME_RE = re.compile(r"seg_(\d{8})_(\d{6})\.(\d+)$")


class SegzError(ValueError):
    """Anything wrong with a compressed segment (bad magic, unknown codec, CRC mismatch, missing codec library)."""


# ------------------------------------------------------------------------------------------------------------------ #
# Transforms. Pure Python but no per-pixel loop: a whole plane is one big integer, a mask is the same byte (or the
# same 64-bit word) repeated, so that every operation below is a single pass in C over the frame.
# ------------------------------------------------------------------------------------------------------------------ #

_MASKS = {}


def _mask(n, pattern):
    """The bytes `pattern` repeated n times, as an integer (kept: building it costs as much as using it)."""
    k = (n, pattern)
    m = _MASKS.get(k)
    if m is None:
        if len(_MASKS) > 24:
            _MASKS.clear()
        m = _MASKS[k] = int.from_bytes(pattern * n, "little")
    return m


def split12p(data):
    """Transform 1. Every 3 bytes b0 b1 b2 of Mono12p hold 2 pixels (p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4).
    Output: the 8 high bits of every pixel (2 bytes per triple), then the 4 low bits (1 byte per triple, p0 in the low
    nibble). The high plane of a dark sky is almost constant, the noise stays in the low plane."""
    t = len(data) // 3
    if t * 3 != len(data):
        raise SegzError("split12p needs a multiple of 3 bytes, got %d" % len(data))
    f = _mask(t, b"\x0f")
    x0, x1 = int.from_bytes(data[0::3], "little"), int.from_bytes(data[1::3], "little")
    out = bytearray(3 * t)
    out[0:2 * t:2] = (((x0 >> 4) & f) | ((x1 & f) << 4)).to_bytes(t, "little")   # p0 >> 4
    out[1:2 * t:2] = data[2::3]                                                    # p1 >> 4 is b2 itself
    out[2 * t:] = (x1 ^ ((x0 ^ x1) & f)).to_bytes(t, "little")                     # (b0 & 0x0F) | (b1 & 0xF0)
    return bytes(out)


def unsplit12p(data):
    t = len(data) // 3
    if t * 3 != len(data):
        raise SegzError("split12p needs a multiple of 3 bytes, got %d" % len(data))
    if native.unsplit12p and isinstance(data, bytes):   # the same bytes, in C
        return bytes(native.unsplit12p(data))
    if np is not None and t:   # the same bytes, several times faster than below; by blocks that stay in the cache
        a, out, block = np.frombuffer(data, np.uint8), np.empty(3 * t, np.uint8), 65536
        for i in range(0, t, block):
            n = min(block, t - i)
            h, low, o = a[2 * i:2 * (i + n)], a[2 * t + i:2 * t + i + n], out[3 * i:3 * (i + n)]
            hp0 = h[0::2]
            o[0::3] = (hp0 << 4) | (low & 0x0F)
            o[1::3] = (low & 0xF0) | (hp0 >> 4)
            o[2::3] = h[1::2]
        return out.tobytes()
    f = _mask(t, b"\x0f")
    h, l = int.from_bytes(data[0:2 * t:2], "little"), int.from_bytes(data[2 * t:], "little")
    out = bytearray(3 * t)
    out[0::3] = (((h & f) << 4) | (l & f)).to_bytes(t, "little")
    out[1::3] = ((l ^ (l & f)) | ((h >> 4) & f)).to_bytes(t, "little")
    out[2::3] = data[1:2 * t:2]
    return bytes(out)


def _transpose8(x, words):
    """8x8 bit matrix transpose of every 64-bit word of x (bit 8k+b <-> bit 8b+k): three masked swaps (Hacker's
    Delight 7-3). The masks keep every shift inside its word, which is why it works on one huge integer."""
    for shift, pattern in ((7, b"\xaa\x00\xaa\x00\xaa\x00\xaa\x00"), (14, b"\xcc\xcc\x00\x00\xcc\xcc\x00\x00"),
                           (28, b"\xf0\xf0\xf0\xf0\x00\x00\x00\x00")):
        t = (x ^ (x >> shift)) & _mask(words, pattern)
        x ^= t ^ (t << shift)
    return x


def bitshuffle(data):
    """Transform 2. Bit planes of the bytes: output = plane 0, plane 1, ... plane 7, then the len % 8 last bytes
    unchanged. Bit k of byte q of plane b is bit b of input byte 8q + k. The bits that never change (the top bits of
    a dark sky) become long runs of zero bytes, which is all LZ4 needs."""
    q = len(data) // 8
    y = _transpose8(int.from_bytes(data[:8 * q], "little"), q).to_bytes(8 * q, "little")
    return b"".join([y[b::8] for b in range(8)] + [data[8 * q:]])


def unbitshuffle(data):
    q = len(data) // 8
    y = bytearray(8 * q)
    for b in range(8):
        y[b::8] = data[b * q:(b + 1) * q]
    return _transpose8(int.from_bytes(y, "little"), q).to_bytes(8 * q, "little") + data[8 * q:]


def forward(transform, data):
    if transform & 1:
        data = split12p(data)
    if transform & 2:
        data = bitshuffle(data)
    return data


def inverse(transform, data):
    if transform & 2:
        data = unbitshuffle(data)
    if transform & 1:
        data = unsplit12p(data)
    return data


def default_transform(codec, pixel_format, frame_bytes):
    """What a writer picks when nothing is asked: the split of Mono12p for zstd (identity for the other formats),
    the bit planes on top for lz4, which has no entropy coder and gains nothing from the split alone."""
    t = T_SPLIT12P if pixel_format == "Mono12p" and frame_bytes % 3 == 0 else T_IDENTITY
    return t | T_BITSHUFFLE if codec == CODEC_LZ4 else (t if codec == CODEC_ZSTD else T_IDENTITY)


def pack_mono12p(pixels):
    """Pixel values (0..4095, even count) -> Mono12p bytes. For the tests and the benchmark."""
    raw = array.array("H", pixels)
    if sys.byteorder == "big":
        raw.byteswap()
    raw = raw.tobytes()
    t = len(raw) // 4
    f = _mask(t, b"\x0f")
    h0, l1, h1 = (int.from_bytes(raw[i::4], "little") for i in (1, 2, 3))
    out = bytearray(3 * t)
    out[0::3] = raw[0::4]
    out[1::3] = ((h0 & f) | ((l1 & f) << 4)).to_bytes(t, "little")
    out[2::3] = (((l1 >> 4) & f) | ((h1 & f) << 4)).to_bytes(t, "little")
    return bytes(out)


# ------------------------------------------------------------------------------------------------------------------ #
# Codecs, looked up at the first use: a missing library is an error with the remedy, never a failure at import
# ------------------------------------------------------------------------------------------------------------------ #

_LIBS = {}


def _zstd():
    if "zstd" not in _LIBS:
        try:
            from compression import zstd
            _LIBS["zstd"] = (lambda d, level: zstd.compress(d, level), lambda d, size: zstd.decompress(d), "compression.zstd")
        except ImportError:
            try:
                import zstandard
                _LIBS["zstd"] = (lambda d, level: zstandard.ZstdCompressor(level=level).compress(d),
                                 lambda d, size: zstandard.ZstdDecompressor().decompress(d, max_output_size=size), "zstandard")
            except ImportError:
                _LIBS["zstd"] = None
    if not _LIBS["zstd"]:
        raise SegzError("zstd is not available: use Python >= 3.14 (module compression.zstd) or install the 'zstandard' "
                        "package (apt install python3-zstandard, or pip install zstandard)")
    return _LIBS["zstd"]


def _lz4():
    if "lz4" not in _LIBS:
        try:
            import lz4.block
            _LIBS["lz4"] = lz4.block
        except ImportError:
            _LIBS["lz4"] = None
    return _LIBS["lz4"]


def lz4_block_decode(src, size):
    """LZ4 block decoder of last resort (the dashboard must show a 'fast (lz4)' night on a machine without the lz4
    package). One Python iteration per LZ4 sequence: fine for one frame, far too slow to convert a night."""
    out, i, n = bytearray(), 0, len(src)
    try:
        while i < n:
            tok = src[i]
            i += 1
            ll = tok >> 4
            if ll == 15:
                while src[i] == 255:
                    ll += 255
                    i += 1
                ll += src[i]
                i += 1
            if i + ll > n:
                raise SegzError("lz4: literals run past the end of the block")
            out += src[i:i + ll]
            i += ll
            if i >= n:
                break   # the last sequence has no match
            off = src[i] | src[i + 1] << 8
            i += 2
            ml = tok & 15
            if ml == 15:
                while src[i] == 255:
                    ml += 255
                    i += 1
                ml += src[i]
                i += 1
            ml += 4
            start = len(out) - off
            if off == 0 or start < 0:
                raise SegzError("lz4: match offset outside of the block")
            if off >= ml:
                out += out[start:start + ml]
            else:       # the match overlaps what it writes: a repeated pattern
                out += (out[start:] * (ml // off + 1))[:ml]
            if len(out) > size:
                break
    except IndexError:
        raise SegzError("lz4: block cut short")
    if len(out) != size:
        raise SegzError("lz4: %d bytes decoded, %d expected" % (len(out), size))
    return bytes(out)


def codec_available(codec):
    """(can compress, can decompress, library used)."""
    codec = CODECS.get(codec, codec)
    if codec == CODEC_NONE:
        return True, True, "none"
    if codec == CODEC_ZSTD:
        try:
            return True, True, _zstd()[2]
        except SegzError:
            return False, False, None
    if codec == CODEC_LZ4:
        return (True, True, "lz4") if _lz4() else (False, True, "built-in decoder (slow)")
    return False, False, None


def default_level(codec):
    return 1 if codec in (CODEC_ZSTD, CODEC_LZ4) else 0


def compress(codec, data, level=None):
    if codec == CODEC_NONE:
        return data
    level = default_level(codec) if level is None else level
    if codec == CODEC_ZSTD:
        return _zstd()[0](data, level)
    if codec == CODEC_LZ4:
        lib = _lz4()
        if not lib:
            raise SegzError("lz4 is not available to compress: install the 'lz4' package (apt install python3-lz4, or "
                            "pip install lz4)")
        return lib.compress(data, mode="fast", acceleration=max(1, level), store_size=False)   # level = LZ4 acceleration
    raise SegzError("unknown codec id %r" % (codec,))


def decompress(codec, payload, size):
    if codec == CODEC_NONE:
        data = payload
    elif codec == CODEC_ZSTD:
        try:
            data = _zstd()[1](payload, size)
        except SegzError:
            raise
        except Exception as e:
            raise SegzError("zstd: %s" % e)
    elif codec == CODEC_LZ4:
        lib = _lz4()
        if lib:
            try:
                data = lib.decompress(payload, uncompressed_size=size)
            except Exception as e:
                raise SegzError("lz4: %s" % e)
        else:
            data = lz4_block_decode(payload, size)
    else:
        raise SegzError("unknown codec id %r" % (codec,))
    if len(data) != size:
        raise SegzError("%d bytes after decompression, %d expected" % (len(data), size))
    return data


# ------------------------------------------------------------------------------------------------------------------ #
# Writer
# ------------------------------------------------------------------------------------------------------------------ #

def _offsets_bytes(offsets):
    a = array.array("Q", offsets)
    if sys.byteorder == "big":
        a.byteswap()
    return a.tobytes()


def pack_header(width, height, pixel_format, frame_bytes, codec, transform, level):
    name = pixel_format.encode("ascii", "replace")[:23]
    head = HEADER.pack(MAGIC, VERSION, HEADER.size, codec, transform, max(-128, min(127, level)), 0, width, height,
                       frame_bytes, 0, name, 0, 0)
    return head[:60] + struct.pack("<I", zlib.crc32(head[:60]))


def pack_tail(offsets, index_offset):
    """Index block + footer, the last thing written to a file."""
    table = _offsets_bytes(offsets)
    return IDX_MAGIC + table + FOOTER.pack(index_offset, len(offsets), zlib.crc32(table), 0, END_MAGIC)


class Writer:
    """Append frames to a new compressed segment. The file is created exclusively (an existing one is never touched);
    close() writes the index and the footer. Without close() the file stays valid: readers scan it."""

    def __init__(self, path, width, height, pixel_format, frame_bytes, codec="zstd", level=None, transform=None):
        self.codec = CODECS.get(codec, codec)
        if self.codec not in CODEC_NAMES:
            raise SegzError("unknown codec %r (known: %s)" % (codec, ", ".join(CODECS)))
        self.fb = int(frame_bytes)
        if not 0 < self.fb < 1 << 32:
            raise SegzError("frame_bytes must be between 1 and 2^32 - 1, got %r" % (frame_bytes,))
        self.transform = default_transform(self.codec, pixel_format, self.fb) if transform is None else TRANSFORMS.get(transform, transform)
        if self.transform not in TRANSFORM_NAMES:
            raise SegzError("unknown transform %r (known: %s)" % (transform, ", ".join(TRANSFORMS)))
        if self.transform & 1 and self.fb % 3:
            raise SegzError("the split12p transform needs frame_bytes multiple of 3, got %d" % self.fb)
        self.level = default_level(self.codec) if level is None else int(level)
        compress(self.codec, b"\0" * 16, self.level)   # a missing library is reported before the file is created
        self.path, self.offsets, self.payload_bytes = path, [], 0
        self.f = open(path, "xb")
        self.f.write(pack_header(int(width), int(height), pixel_format, self.fb, self.codec, self.transform, self.level))
        self.f.flush()   # a reader that finds the file finds its header
        self.pos = HEADER.size

    def write(self, frame):
        if len(frame) != self.fb:
            raise SegzError("frame of %d bytes, %d expected" % (len(frame), self.fb))
        payload = compress(self.codec, forward(self.transform, frame), self.level)
        # header and payload in one write: a reader never sees a record header without knowing where the record ends
        self.f.write(RECORD.pack(REC_MAGIC, len(payload), zlib.crc32(frame), len(self.offsets)) + payload)
        # every frame leaves for the file at once: the buffer of Python has the size of a block of the file system
        # (1 MB on an exFAT disk), and frames that compress well (35 kB) only reached the disk 30 at a time, so the
        # live image of a night followed it at one image per second
        self.f.flush()
        self.offsets.append(self.pos)
        self.pos += RECORD.size + len(payload)
        self.payload_bytes += len(payload)
        return len(payload)

    def flush(self):
        self.f.flush()

    def close(self, finish=True):
        if self.f:
            if finish:
                self.f.write(pack_tail(self.offsets, self.pos))
            self.f.close()
            self.f = None

    def __enter__(self):
        return self

    def __exit__(self, etype, *a):
        self.close(finish=etype is None)   # after an error: no footer, the file says by itself that it is not complete


# ------------------------------------------------------------------------------------------------------------------ #
# Reader
# ------------------------------------------------------------------------------------------------------------------ #

def parse_header(head, path="?"):
    if len(head) < HEADER.size or head[:8] != MAGIC:
        raise SegzError("%s: not a compressed segment (bad magic)" % path)
    (_, version, hsize, codec, transform, level, _, width, height, fb, _, fmt, _, crc) = HEADER.unpack(head[:HEADER.size])
    if version != VERSION:
        raise SegzError("%s: format version %d, this reader knows version %d: update the software" % (path, version, VERSION))
    if zlib.crc32(head[:60]) != crc:
        raise SegzError("%s: header CRC mismatch (file damaged)" % path)
    if codec not in CODEC_NAMES:
        raise SegzError("%s: unknown codec id %d (known: %s): update the software" % (path, codec, ", ".join(
            "%d=%s" % (v, k) for k, v in CODECS.items())))
    if transform not in TRANSFORM_NAMES:
        raise SegzError("%s: unknown transform id %d: update the software" % (path, transform))
    if hsize < HEADER.size or not fb or (transform & 1 and fb % 3):
        raise SegzError("%s: inconsistent header (header_size %d, frame_bytes %d, transform %d)" % (path, hsize, fb, transform))
    return {"version": version, "header_size": hsize, "codec": codec, "transform": transform, "level": level, "w": width,
            "h": height, "fb": fb, "fmt": fmt.split(b"\0")[0].decode("ascii", "replace")}


class Frame(bytes):
    """The original bytes of a frame read from a compressed segment, and what its reading leaves at hand:
    planes: the split12p form of a Mono12p frame (split12p below), whose first bytes are the 8 high bits of every pixel,
    the ones a page shows: frames.display_image takes them there. None: not stored that way.
    disk_ms: the part of the reading spent on the disk, the rest being the decoding."""
    planes = None
    disk_ms = None


class View:
    """A frame read for display only (Reader.view): its planes and disk_ms, as in Frame, without the original bytes, which
    were checked and not kept. Its length is that of the frame."""

    def __init__(self, planes, disk_ms):
        self.planes, self.disk_ms = planes, disk_ms

    def __len__(self):
        return len(self.planes)


if np is not None:
    class Pixels(np.ndarray):
        """A frame stored as it is, read for display only (Reader.view): its bytes, checked, in the numpy array the C
        module decompressed them into (no copy), and disk_ms as in Frame."""
        planes = None
        disk_ms = None


class Reader:
    """One compressed segment. Holds no open file. refresh() follows a file that grows: with a footer the frame count
    comes from it and the index is loaded at the first read; without, the records are scanned, from where the last
    scan stopped."""

    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        with open(path, "rb") as f:
            st = os.fstat(f.fileno())
            self.ident = (st.st_ino, st.st_dev)
            self.__dict__.update(parse_header(f.read(HEADER.size), path))
        self._reset()

    def _reset(self):
        self.size, self.n, self.complete = -1, 0, False
        self.offsets, self._index, self._scan_pos = None, None, self.header_size

    def refresh(self):
        """Frame count now (complete frames only)."""
        with self.lock:
            size = os.path.getsize(self.path)
            if size == self.size:
                return self.n
            if size < self.size:
                self._reset()   # not the file we knew
            with open(self.path, "rb", buffering=0) as f:
                if not self._footer(f, size):
                    self._scan(f, size)
            self.size = size
            return self.n

    def _footer(self, f, size):
        if size < self.header_size + len(IDX_MAGIC) + FOOTER.size:
            return False
        f.seek(size - FOOTER.size)
        try:
            ioff, count, crc, _, magic = FOOTER.unpack(f.read(FOOTER.size))
        except struct.error:
            return False
        if magic != END_MAGIC or ioff < self.header_size or ioff + len(IDX_MAGIC) + 8 * count + FOOTER.size != size:
            return False
        self.n, self.complete, self._index, self.offsets = count, True, (ioff, crc), None
        return True

    def _scan(self, f, size):
        """Walk the records: the recovery procedure of the specification. A record counts when it is entirely there."""
        if self.complete or self.offsets is None:
            self.complete, self._index, self.offsets, self._scan_pos = False, None, array.array("Q"), self.header_size
        pos = self._scan_pos
        while pos + RECORD.size <= size:
            f.seek(pos)
            head = f.read(RECORD.size)
            if len(head) < RECORD.size:
                break
            magic, csize, _, k = RECORD.unpack(head)
            if magic != REC_MAGIC or k != len(self.offsets) or pos + RECORD.size + csize > size:
                break
            self.offsets.append(pos)
            pos += RECORD.size + csize
        self._scan_pos, self.n = pos, len(self.offsets)

    def _offset(self, k):
        with self.lock:
            if self.offsets is None:   # closed file: the index, read once
                ioff, crc = self._index
                with open(self.path, "rb", buffering=0) as f:
                    f.seek(ioff)
                    raw = f.read(len(IDX_MAGIC) + 8 * self.n)
                    table = raw[len(IDX_MAGIC):]
                    if raw[:len(IDX_MAGIC)] == IDX_MAGIC and len(table) == 8 * self.n and zlib.crc32(table) == crc:
                        self.offsets = array.array("Q", table)
                        if sys.byteorder == "big":
                            self.offsets.byteswap()
                    else:              # damaged index: the records still say everything
                        self._scan(f, ioff)
                        self.complete = False
            if not 0 <= k < self.n:
                raise SegzError("%s: frame %d out of range (%d frames)" % (os.path.basename(self.path), k, self.n))
            return self.offsets[k]

    def read_record(self, k):
        """(payload, CRC-32 of the original frame) of frame k."""
        if self.size < 0 or k >= self.n:
            self.refresh()   # never looked at yet, or the file has grown since
        off = self._offset(k)
        with open(self.path, "rb") as f:
            f.seek(off)
            head = f.read(RECORD.size)
            magic, csize, crc, idx = RECORD.unpack(head) if len(head) == RECORD.size else (b"", 0, 0, -1)
            if magic != REC_MAGIC or idx != k:
                raise SegzError("%s: no record of frame %d at offset %d (file damaged)" % (os.path.basename(self.path), k, off))
            payload = f.read(csize)
        if len(payload) != csize:
            raise SegzError("%s: frame %d is cut short" % (os.path.basename(self.path), k))
        return payload, crc

    def read(self, k, check=True):
        """Original bytes of frame k (a Frame)."""
        t0 = time.perf_counter()
        payload, crc = self.read_record(k)
        disk_ms = 1000 * (time.perf_counter() - t0)
        data = self.decode(k, payload, crc, check)
        data.disk_ms = round(disk_ms, 2)
        return data

    def decode(self, k, payload, crc, check=True):
        """Original bytes of frame k (a Frame) from its record, as read_record gave it: for who needs to know that
        the very bytes it holds are a good frame."""
        try:
            planes = decompress(self.codec, payload, self.fb)
            if self.transform & T_BITSHUFFLE:
                planes = inverse(T_BITSHUFFLE, planes)
            data = Frame(inverse(self.transform & T_SPLIT12P, planes))
        except SegzError as e:
            raise SegzError("%s: frame %d: %s" % (os.path.basename(self.path), k, e))
        if check and zlib.crc32(data) != crc:
            raise SegzError("%s: frame %d: CRC mismatch (file damaged)" % (os.path.basename(self.path), k))
        if self.transform & T_SPLIT12P:
            data.planes = planes
        return data

    def view(self, k):
        """Frame k for display: a View (zstd, split12p) or a Pixels (zstd, stored as it is) when the C module can make
        one, checked as read() does, else what read() gives. A damaged frame goes through read(), which says what is
        wrong."""
        if native.frame and np is not None and self.codec == CODEC_ZSTD and not self.transform and self.fb:
            t0 = time.perf_counter()
            payload, crc = self.read_record(k)
            disk_ms = round(1000 * (time.perf_counter() - t0), 2)
            px = native.frame(payload, self.fb, crc)
            if px is not None:
                px = px.view(Pixels)
                px.disk_ms = disk_ms
                return px
        if native.planes and np is not None and self.codec == CODEC_ZSTD and self.transform == T_SPLIT12P:
            t0 = time.perf_counter()
            payload, crc = self.read_record(k)
            disk_ms = round(1000 * (time.perf_counter() - t0), 2)
            planes = native.planes(payload, self.fb, crc)
            if planes is not None:
                return View(planes, disk_ms)
        return self.read(k)

    def latest(self):
        """(k, data) of the newest frame that reads back right: the live view of a file being written."""
        n, err = self.refresh(), None
        for k in range(n - 1, max(-1, n - 4), -1):
            try:
                return k, self.read(k)
            except (SegzError, OSError) as e:
                err = err or e
        raise err or SegzError("%s: no complete frame yet" % os.path.basename(self.path))

    def all_offsets(self):
        self.refresh()
        if self.n:
            self._offset(0)
        return list(self.offsets or [])


# ------------------------------------------------------------------------------------------------------------------ #
# What the dashboard uses: a segment is a path, raw (.bin) or compressed (.binz)
# ------------------------------------------------------------------------------------------------------------------ #

_LOCK = threading.Lock()
_READERS = collections.OrderedDict()   # path -> Reader, the few segments being read (their index is in memory)
_COUNTS = {}                           # path -> ((size, mtime_ns), frames, frame_bytes)


def is_compressed(path):
    return path.endswith(EXT)


def stem(path):
    """Segment name without folder nor extension: the same for seg_X.bin, seg_X.binz and seg_X.csv."""
    return os.path.splitext(os.path.basename(path))[0]


def csv_path(path):
    return os.path.splitext(path)[0] + ".csv"


def list_segments(folder, both=False):
    """Segment files of a folder in time order, one per segment: when seg_X.bin and seg_X.binz both exist the raw one
    is used (nothing to decode, and its frames are not counted twice). both=True: every file, for the sizes on disk."""
    best, every = {}, []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    for name in names:
        if name.startswith("seg_") and name.endswith((".bin", EXT)):
            every.append(name)
            st = os.path.splitext(name)[0]
            if st not in best or name.endswith(".bin"):
                best[st] = name
    return [os.path.join(folder, n) for n in (sorted(every) if both else [best[s] for s in sorted(best)])]


def reader(path):
    with _LOCK:
        r = _READERS.get(path)
        if r is not None:
            try:
                st = os.stat(path)
                if (st.st_ino, st.st_dev) != r.ident or st.st_size < max(r.size, 0):
                    r = None   # another file under the same name (compressed again): its header is read again
            except OSError:
                r = None
        if r is None:
            r = _READERS[path] = Reader(path)
            while len(_READERS) > 16:
                _READERS.popitem(last=False)
        else:
            _READERS.move_to_end(path)
        return r


def _count(path):
    st = os.stat(path)
    key = (st.st_size, st.st_mtime_ns)
    c = _COUNTS.get(path)
    if c and c[0] == key:
        return c
    with _LOCK:
        r = _READERS.get(path)
    if r is None:
        r = Reader(path)
    n = r.refresh()
    if not r.complete:   # being written (or cut by a crash): keep it, the next scan starts where this one stopped
        with _LOCK:
            _READERS[path] = r
            _READERS.move_to_end(path)
            while len(_READERS) > 16:
                _READERS.popitem(last=False)
    if len(_COUNTS) > 50000:
        _COUNTS.clear()
    c = _COUNTS[path] = (key, n, r.fb)
    return c


def frame_count(path):
    """Complete frames of a compressed segment, 0 when it cannot be read (yet). One stat per call once known."""
    try:
        return _count(path)[1]
    except (OSError, SegzError):
        return 0


def raw_size(path):
    """Bytes the frames of a compressed segment take once decompressed (0 when unreadable)."""
    try:
        c = _count(path)
        return c[1] * c[2]
    except (OSError, SegzError):
        return 0


def read_frame(path, k):
    return reader(path).read(k)


def view_frame(path, k):
    return reader(path).view(k)


def latest_frame(path):
    return reader(path).latest()


# ------------------------------------------------------------------------------------------------------------------ #
# Command line
# ------------------------------------------------------------------------------------------------------------------ #

def session_for(path):
    """Geometry of a raw segment, from the session_*.json of its folder: the last acquisition start that is not later
    than the segment (same rule as replay.py)."""
    import datetime as dt
    import glob

    def when(day, hms, frac):
        return dt.datetime.strptime(day + hms, "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc).timestamp() + float("0." + frac)

    m = SEG_NAME_RE.search(stem(path))
    t_seg = when(*m.groups()) if m else None
    best = None
    for p in sorted(glob.glob(os.path.join(layout.acquisition_of(path), "session_*.json"))):
        ms = re.search(r"session_(\d{8})_(\d{6})\.(\d+)\.json$", p)
        try:
            with open(p) as f:
                j = json.load(f)
            info = {"w": int(j["width"]), "h": int(j["height"]), "fmt": j.get("pixel_format", "Mono8"), "fb": int(j["frame_bytes"])}
        except (OSError, ValueError, KeyError):
            continue
        if best is None or (ms and t_seg is not None and when(*ms.groups()) <= t_seg + 5):
            best = info
    return best


def _final_name(tmp, dst):
    """tmp -> dst without ever replacing a file: a hard link fails when dst exists (rename would overwrite it)."""
    try:
        os.link(tmp, dst)
        os.unlink(tmp)
    except FileExistsError:
        raise SegzError("%s exists: nothing written" % dst)
    except OSError:          # file system without hard links (exFAT)
        if os.path.exists(dst):
            raise SegzError("%s exists: nothing written" % dst)
        os.rename(tmp, dst)


def _dest(src, out, ext):
    d = out or os.path.dirname(os.path.abspath(src))
    dst = os.path.join(d, stem(src) + ext)
    host.announce(d)             # (said first, asked second: see _read_only_dest)
    closed = host.refusal(dst)   # (asked for each file: the mark may change while a folder is converted)
    if closed:
        raise SegzError(closed)
    if os.path.exists(dst):
        raise SegzError("%s exists: nothing written" % dst)
    return dst, dst + ".part"


def _read_only_dest(srcs, out, ext):
    """None, or why the first place a command would write in is read only. Asked by the command itself before its
    jobs: a worker of --jobs may not have the host of this process. Said first, asked second (host.announce): who
    marks a folder read only while the command runs sees it and waits, or the command sees the mark and writes
    nothing."""
    srcs = list(srcs)
    for d in sorted({os.path.dirname(_dest_quiet(p, out, ext)) for p, _ in srcs}):
        host.announce(d)
    for p, _ in srcs:
        closed = host.refusal(_dest_quiet(p, out, ext))
        if closed:
            return closed
    return None


def _drop(tmp):
    try:
        os.unlink(tmp)   # our own temporary file, created by this run (open 'x')
    except OSError:
        pass


def compress_file(job):
    """One raw segment -> one compressed segment. Returns a result dict (never raises: it runs in a worker)."""
    src, o = job
    res = {"src": src, "ok": False}
    tmp = None
    try:
        geo = dict(session_for(src) or {})
        for k in ("w", "h", "fmt", "fb"):
            if o.get(k):
                geo[k] = o[k]
        if not geo.get("fb"):
            raise SegzError("no session_*.json next to %s: give --width --height --pixel-format --frame-bytes" % src)
        fb, size = geo["fb"], os.path.getsize(src)
        n, extra = divmod(size, fb)
        if extra and not o.get("allow_partial"):
            raise SegzError("%s: %d bytes after the last complete frame (segment cut by a crash?). They cannot be "
                            "stored: --allow-partial-tail compresses the %d complete frames only" % (src, extra, n))
        dst, tmp = _dest(src, o.get("out"), EXT)
        if os.path.lexists(tmp):   # somebody else's (another run, or an interrupted one): never removed here
            raise FileExistsError(tmp)
        t0 = time.time()
        with open(src, "rb") as f, Writer(tmp, geo.get("w", 0), geo.get("h", 0), geo.get("fmt", ""), fb, o["codec"],
                                           o.get("level"), o.get("transform")) as w:
            for _ in range(n):
                w.write(f.read(fb))
        dt_c = time.time() - t0
        if os.path.getsize(src) != size:
            raise SegzError("%s changed while it was read (still being written?)" % src)
        if o.get("verify"):
            v = verify_file((tmp, src, False))
            if not v["ok"]:
                raise SegzError("verification failed: %s" % v["error"])
        zsize = os.path.getsize(tmp)
        _final_name(tmp, dst)
        tmp = None
        res.update(ok=True, dst=dst, frames=n, raw=n * fb, disk=zsize, seconds=dt_c, dropped=extra)
    except (OSError, SegzError) as e:
        res["error"] = "%s" % e
        if isinstance(e, FileExistsError):
            res["error"], tmp = "%s exists (left by an interrupted run? remove it by hand): nothing written" % tmp, None
    if tmp:
        _drop(tmp)
    return res


def decompress_file(job):
    src, o = job
    res = {"src": src, "ok": False}
    tmp = None
    try:
        r = Reader(src)
        n = r.refresh()
        dst, tmp = _dest(src, o.get("out"), ".bin")
        if os.path.lexists(tmp):   # somebody else's (another run, or an interrupted one): never removed here
            raise FileExistsError(tmp)
        t0 = time.time()
        with open(tmp, "xb") as f:
            for k in range(n):
                f.write(r.read(k))
        dt_d = time.time() - t0
        _final_name(tmp, dst)
        tmp = None
        res.update(ok=True, dst=dst, frames=n, raw=n * r.fb, disk=os.path.getsize(src), seconds=dt_d,
                   note="" if r.complete else "no footer (file cut short): %d frames recovered" % n)
    except (OSError, SegzError) as e:
        res["error"] = "%s" % e
        if isinstance(e, FileExistsError):
            res["error"], tmp = "%s exists (left by an interrupted run? remove it by hand): nothing written" % tmp, None
    if tmp:
        _drop(tmp)
    return res


def verify_file(job):
    """Every frame decoded and its CRC checked; the index against a scan of the records; with a raw file, every byte."""
    src, against, need_footer = job
    res = {"src": src, "ok": False}
    try:
        r = Reader(src)
        n = r.refresh()
        closed = r.complete
        offs = r.all_offsets()
        if not r.complete and need_footer:
            raise SegzError("%s (%d complete frames can be recovered)" % (
                "the index is damaged" if closed else "no footer: the file was not closed", r.n))
        if r.complete:
            s = Reader(src)
            with open(src, "rb", buffering=0) as f:
                s._scan(f, r._index[0])
            if list(s.offsets) != offs or s._scan_pos != r._index[0]:
                raise SegzError("the index does not match the records (%d in the index, %d found)" % (n, s.n))
        raw = None
        if against:
            rsize = os.path.getsize(against)
            if rsize != n * r.fb:
                raise SegzError("%s holds %d bytes, the compressed segment %d frames = %d bytes" % (against, rsize, n, n * r.fb))
            raw = open(against, "rb")
        t0 = time.time()
        try:
            for k in range(n):
                data = r.read(k)
                if raw and raw.read(r.fb) != data:
                    raise SegzError("frame %d differs from %s" % (k, against))
        finally:
            if raw:
                raw.close()
        res.update(ok=True, frames=n, raw=n * r.fb, disk=os.path.getsize(src), seconds=time.time() - t0, against=against)
    except (OSError, SegzError) as e:
        res["error"] = "%s" % e
    return res


def recover_file(job):
    """A file without footer -> a new, closed file with the same records. The damaged file is not modified."""
    src, o = job
    res = {"src": src, "ok": False}
    tmp = None
    try:
        r = Reader(src)
        r.refresh()
        r.all_offsets()   # a closed file whose index is damaged falls back on the scan of the records here
        n = r.n
        if r.complete:
            raise SegzError("the file is complete: nothing to recover")
        if not o.get("out") or os.path.abspath(o["out"]) == os.path.dirname(os.path.abspath(src)):
            raise SegzError("recover writes a new file of the same name: give another folder with --out")
        dst, tmp = _dest(src, o["out"], EXT)
        if os.path.lexists(tmp):   # somebody else's (another run, or an interrupted one): never removed here
            raise FileExistsError(tmp)
        with open(src, "rb") as f, open(tmp, "xb") as g:
            left = r._scan_pos
            while left:
                buf = f.read(min(left, 1 << 24))
                if not buf:
                    raise SegzError("%s got shorter while it was read" % src)
                g.write(buf)
                left -= len(buf)
            g.write(pack_tail(r.offsets, r._scan_pos))
        _final_name(tmp, dst)
        tmp = None
        res.update(ok=True, dst=dst, frames=n, raw=n * r.fb, disk=os.path.getsize(dst), seconds=0)
    except (OSError, SegzError) as e:
        res["error"] = "%s" % e
        if isinstance(e, FileExistsError):
            res["error"], tmp = "%s exists (left by an interrupted run? remove it by hand): nothing written" % tmp, None
    if tmp:
        _drop(tmp)
    return res


def _sources(srcs, ext):
    """(path, named by the user) for every SRC: a file, or a folder whose seg_* files of that extension are taken."""
    out = []
    for s in srcs:
        if os.path.isdir(s):
            for r in layout.recordings_of(s):   # a night of layout 3: the segments of each of its cameras
                out.extend((p, False) for p in list_segments(layout.Paths(r).recording, both=True) if p.endswith(ext))
        else:
            out.append((s, True))
    return out


def _run(fn, jobs, njobs, line):
    """Run the jobs (in processes when asked: the transforms hold the GIL), print one line per file as they finish."""
    results = []
    if njobs > 1 and len(jobs) > 1:
        import concurrent.futures
        with concurrent.futures.ProcessPoolExecutor(max_workers=min(njobs, len(jobs))) as ex:
            for r in ex.map(fn, jobs):
                results.append(r)
                print(line(r), flush=True)
    else:
        for j in jobs:
            results.append(fn(j))
            print(line(results[-1]), flush=True)
    return results


def _mbs(r):
    return r["raw"] / 1e6 / r["seconds"] if r.get("seconds") else 0.0


def _line(r):
    name = os.path.basename(r["src"])
    if not r["ok"]:
        return "%-40s ERROR: %s" % (name, r["error"])
    extra = "".join(", %s" % x for x in (r.get("note"), "identical to %s" % os.path.basename(r["against"]) if r.get("against") else "",
                                           "%d trailing bytes NOT stored" % r["dropped"] if r.get("dropped") else "") if x)
    return "%-40s %5d frames  %9.1f MB -> %9.1f MB  ratio %5.2f  %6.0f MB/s%s" % (
        name, r["frames"], r["raw"] / 1e6, r["disk"] / 1e6, r["raw"] / r["disk"] if r["disk"] else 0, _mbs(r), extra)


def _total(verb, results, t0):
    ok = [r for r in results if r["ok"]]
    bad = len(results) - len(ok)
    raw, disk, wall = sum(r["raw"] for r in ok), sum(r["disk"] for r in ok), time.time() - t0
    print("%s: %d file%s, %d frames, %.1f MB raw <-> %.1f MB compressed, ratio %.2f, %.0f MB/s of raw data overall (%.1f s)%s"
          % (verb, len(ok), "" if len(ok) == 1 else "s", sum(r["frames"] for r in ok), raw / 1e6, disk / 1e6,
             raw / disk if disk else 0, raw / 1e6 / wall if wall else 0, wall, ", %d FAILED" % bad if bad else ""))
    return 1 if bad or not results else 0


def cmd_info(a):
    rc = 0
    for p in a.files:
        try:
            r = Reader(p)
            n = r.refresh()
            size = os.path.getsize(p)
            lib = codec_available(r.codec)
            print("%s\n  format version %d, header %d bytes\n  image          %d x %d %s, %d bytes per frame\n"
                  "  codec          %d (%s), level %d%s\n  transform      %d (%s)\n  frames         %d\n"
                  "  state          %s\n  size           %d bytes on disk, %d bytes of frames, ratio %.2f"
                  % (p, r.version, r.header_size, r.w, r.h, r.fmt, r.fb, r.codec, CODEC_NAMES[r.codec], r.level,
                     "" if lib[1] and lib[2] in ("none", "lz4", "compression.zstd", "zstandard") else
                     " [%s]" % (lib[2] or "library missing: frames cannot be read here"),
                     r.transform, TRANSFORM_NAMES[r.transform], n,
                     "complete (index and footer present)" if r.complete else
                     "NOT CLOSED: no footer (being written, or cut by a crash); %d complete frames found by scanning, "
                     "%d bytes after the last one" % (n, size - r._scan_pos), size, n * r.fb, n * r.fb / size if size else 0))
        except (OSError, SegzError) as e:
            print("%s\n  ERROR: %s" % (p, e))
            rc = 1
    return rc


def cmd_compress(a):
    codec = CODECS[a.codec]
    try:
        compress(codec, b"\0" * 16, a.level)
    except SegzError as e:
        print("ERROR: %s" % e)
        return 1
    if a.out and not os.path.isdir(a.out):
        print("ERROR: --out %s is not a folder" % a.out)
        return 1
    o = {"codec": codec, "level": a.level, "transform": a.transform, "out": a.out, "verify": a.verify, "w": a.width,
         "h": a.height, "fmt": a.pixel_format, "fb": a.frame_bytes, "allow_partial": a.allow_partial_tail}
    closed = _read_only_dest(_sources(a.src, ".bin"), a.out, EXT)
    if closed:
        print("ERROR: " + closed)
        return 1
    jobs, skipped = [], 0
    for p, named in _sources(a.src, ".bin"):
        if not named and os.path.exists(_dest_quiet(p, a.out, EXT)):
            skipped += 1   # a folder is resumed: what is already there is left alone
            continue
        jobs.append((p, o))
    if skipped:
        print("%d segment%s already compressed: left alone" % (skipped, "" if skipped == 1 else "s"))
    if not jobs:
        print("nothing to compress")
        return 0 if skipped else 1
    t0 = time.time()
    rc = _total("compressed (%s)" % a.codec, _run(compress_file, jobs, a.jobs, _line), t0)
    print("The raw files are untouched. Check with: python3 tools/segz.py verify <.binz or folder> --against <.bin or folder>")
    return rc


def _dest_quiet(src, out, ext):
    return os.path.join(out or os.path.dirname(os.path.abspath(src)), stem(src) + ext)


def cmd_decompress(a):
    if a.out and not os.path.isdir(a.out):
        print("ERROR: --out %s is not a folder" % a.out)
        return 1
    closed = _read_only_dest(_sources(a.src, EXT), a.out, ".bin")
    if closed:
        print("ERROR: " + closed)
        return 1
    jobs = [(p, {"out": a.out}) for p, _ in _sources(a.src, EXT)]
    if not jobs:
        print("nothing to decompress")
        return 1
    t0 = time.time()
    return _total("decompressed", _run(decompress_file, jobs, a.jobs, _line), t0)


def cmd_verify(a):
    jobs = []
    for p, _ in _sources(a.src, EXT):
        ag = a.against
        if ag and os.path.isdir(ag):
            ag = os.path.join(ag, stem(p) + ".bin")
        jobs.append((p, ag, not a.allow_unclosed))
    if not jobs:
        print("nothing to verify")
        return 1
    if a.against and not os.path.isdir(a.against) and len(jobs) > 1:
        print("ERROR: --against FILE goes with one compressed segment; give a folder for several")
        return 1
    t0 = time.time()
    rc = _total("verified", _run(verify_file, jobs, a.jobs, _line), t0)
    print("every frame decoded and checked against its CRC%s" % (
        "; every byte compared with the raw file" if a.against else " (no raw file compared: --against)") if not rc
        else "VERIFICATION FAILED: do not remove the raw files")
    return rc


def cmd_recover(a):
    if not a.out or not os.path.isdir(a.out):
        print("ERROR: --out must be an existing folder")
        return 1
    closed = _read_only_dest(_sources(a.src, EXT), a.out, EXT)
    if closed:
        print("ERROR: " + closed)
        return 1
    t0 = time.time()
    return _total("recovered", _run(recover_file, [(p, {"out": a.out}) for p, _ in _sources(a.src, EXT)], 1, _line), t0)


def dark_frame(width, height, seed=0, level=64, sigma=6.0):
    """A synthetic Mono12p frame that looks like the sky: Gaussian noise around a black level, a few stars."""
    import random
    rnd = random.Random(seed)
    values = list(range(max(0, int(level - 5 * sigma)), int(level + 5 * sigma) + 1))
    weights = [2.718281828 ** (-0.5 * ((v - level) / sigma) ** 2) for v in values]
    px = rnd.choices(values, weights, k=width * height)
    for _ in range(width * height // 20000):
        px[rnd.randrange(len(px))] = rnd.randrange(300, 4096)
    return pack_mono12p(px)


def cmd_bench(a):
    w, h = a.width or 1920, a.height or 1200
    print("building %d synthetic %d x %d Mono12p frames (Gaussian noise, sigma %.1f around %d)..." % (a.frames, w, h, a.sigma, a.black))
    frames = [dark_frame(w, h, i, a.black, a.sigma) for i in range(a.frames)]
    mb = sum(len(f) for f in frames) / 1e6

    def best(fn, arg):
        t = []
        for _ in range(3):
            t0 = time.perf_counter()
            out = [fn(x) for x in arg]
            t.append(time.perf_counter() - t0)
        return out, mb / min(t)

    print("%-28s %8s %12s %12s" % ("", "ratio", "compress", "decompress"))
    for name, tr in (("transform split12p", 1), ("transform split12p+bitshuffle", 3)):
        fw, s1 = best(lambda x: forward(tr, x), frames)
        bk, s2 = best(lambda x: inverse(tr, x), fw)
        assert bk == frames
        print("%-28s %8s %7.0f MB/s %7.0f MB/s   (transform alone)" % (name, "", s1, s2))
    for codec in ("zstd", "lz4"):
        c = CODECS[codec]
        can = codec_available(c)
        if not can[0]:
            print("%-28s not measured: %s" % (codec, "the 'lz4' package is not installed" if codec == "lz4" else "no zstd library"))
            continue
        for tr in sorted({default_transform(c, "Mono12p", len(frames[0])), T_SPLIT12P}):
            enc, s1 = best(lambda x: compress(c, forward(tr, x)), frames)
            dec, s2 = best(lambda x: inverse(tr, decompress(c, x, len(frames[0]))), enc)
            assert dec == frames
            print("%-28s %8.2f %7.0f MB/s %7.0f MB/s   (%s, one process)" % (
                "%s level %d, %s" % (codec, default_level(c), TRANSFORM_NAMES[tr]), mb * 1e6 / sum(len(x) for x in enc), s1, s2, can[2]))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Compressed raw segments (.binz): convert, verify, inspect. Never deletes nor "
                                             "overwrites a file. Format: docs/segment-format.md")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info", help="header, frame count, state and ratio of compressed segments")
    p.add_argument("files", nargs="+", metavar="FILE")
    p.set_defaults(fn=cmd_info)
    p = sub.add_parser("compress", help="seg_*.bin -> seg_*.binz (next to the source, or in --out)")
    p.add_argument("src", nargs="+", metavar="SRC", help="raw segments, or night folders (segments already compressed are skipped)")
    p.add_argument("--codec", choices=("zstd", "lz4", "none"), default="zstd")
    p.add_argument("--level", type=int, help="zstd level (default 1) or lz4 acceleration (default 1)")
    p.add_argument("--transform", choices=sorted(TRANSFORMS), help="default: split12p for Mono12p with zstd, "
                   "bit planes added with lz4, identity for the other formats with zstd")
    p.add_argument("--out", metavar="DIR")
    p.add_argument("--jobs", type=int, default=1, help="processes, one segment each (default 1)")
    p.add_argument("--verify", action="store_true", help="read the result back and compare it with the source before naming it")
    p.add_argument("--allow-partial-tail", action="store_true", help="accept a raw file that ends in the middle of a frame")
    for opt, typ in (("--width", int), ("--height", int), ("--pixel-format", str), ("--frame-bytes", int)):
        p.add_argument(opt, type=typ, help="instead of the session_*.json of the folder")
    p.set_defaults(fn=cmd_compress)
    p = sub.add_parser("decompress", help="seg_*.binz -> seg_*.bin, byte for byte the original")
    p.add_argument("src", nargs="+", metavar="SRC")
    p.add_argument("--out", metavar="DIR")
    p.add_argument("--jobs", type=int, default=1)
    p.set_defaults(fn=cmd_decompress)
    p = sub.add_parser("verify", help="decode every frame and check its CRC; --against: compare with the raw segment")
    p.add_argument("src", nargs="+", metavar="SRC")
    p.add_argument("--against", metavar="BIN", help="the raw segment, or the folder that holds the raw segments of the same names")
    p.add_argument("--allow-unclosed", action="store_true", help="a file without footer is checked up to its last complete frame")
    p.add_argument("--jobs", type=int, default=1)
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("recover", help="copy a segment that was not closed (crash) to --out, with its index and footer")
    p.add_argument("src", nargs="+", metavar="SRC")
    p.add_argument("--out", metavar="DIR", required=True)
    p.set_defaults(fn=cmd_recover)
    p = sub.add_parser("bench", help="speed of this Python implementation on synthetic dark frames")
    p.add_argument("--frames", type=int, default=4)
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--black", type=int, default=64)
    p.add_argument("--sigma", type=float, default=6.0)
    p.set_defaults(fn=cmd_bench)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
