"""Frames: unpacking of the pixel formats, display image, PNG, latest frame of a folder, pixels at 0.

display_image() is what the pages show of a frame (Replay): with numpy, when it is installed, it gives the same PNG,
byte for byte, several times faster than the pure Python functions it stands for (frame_to_hi_lo, to_display,
downscale, png_gray8), which stay the way without numpy; or, asked, a compact form of the image (planes_of)."""

import math
import os
import struct
import zlib

try:
    from compression import zstd   # Python 3.14 and later: the zstd transfer of a frame (PACKS)
except ImportError:
    zstd = None

from meteorlink.review import layout
from meteorlink.review import segz

from meteorlink.core import iso, read_json

try:
    import numpy as np
except ImportError:   # the pure Python functions below do the same, slower
    np = None

_MASKS = {}


def _mask(n, byte):
    k = (n, byte)
    if k not in _MASKS:
        if len(_MASKS) > 8:
            _MASKS.clear()
        _MASKS[k] = int.from_bytes(bytes([byte]) * n, "big")
    return _MASKS[k]


def frame_to_hi_lo(data, w, h, fmt):
    """Return (hi, lo): top 8 bits and next 4 bits of every pixel (lo may be None). Pure Python, big-int tricks."""
    n = w * h
    if fmt == "Mono8":
        return data[:n], None
    if fmt == "Mono12p":  # PFNC: p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4
        b0, b1, b2 = data[0:3 * n // 2:3], data[1:3 * n // 2:3], data[2:3 * n // 2:3]
        m = len(b0)
        F = _mask(m, 0x0F)
        x0, x1 = int.from_bytes(b0, "big"), int.from_bytes(b1, "big")
        p0h = (((x0 >> 4) & F) | ((x1 & F) << 4)).to_bytes(m, "big")
        p0l = (x0 & F).to_bytes(m, "big")
        p1l = ((x1 >> 4) & F).to_bytes(m, "big")
        hi, lo = bytearray(n), bytearray(n)
        hi[0::2], hi[1::2] = p0h, b2
        lo[0::2], lo[1::2] = p0l, p1l
        return bytes(hi), bytes(lo)
    if fmt in ("Mono12", "Mono16"):  # little endian 16-bit container
        l8, h8 = data[0:2 * n:2], data[1:2 * n:2]
        if fmt == "Mono16":
            m = len(l8)
            return h8, ((int.from_bytes(l8, "big") >> 4) & _mask(m, 0x0F)).to_bytes(m, "big")
        m = len(l8)
        F = _mask(m, 0x0F)
        x, y = int.from_bytes(l8, "big"), int.from_bytes(h8, "big")
        return (((x >> 4) & F) | ((y & F) << 4)).to_bytes(m, "big"), (x & F).to_bytes(m, "big")
    raise ValueError("pixel format %s not supported by the live view" % fmt)


def to_display(hi, lo, gain_pow, black, white, auto, stretch):
    """8-bit display image: digital gain 2^k (k=0..4, uses the low bits), then black/white levels."""
    n = len(hi)
    g = 1 << gain_pow
    if gain_pow:
        img = hi.translate(_gain_lut(g))
        if lo is not None:
            low = (int.from_bytes(lo, "big") >> (4 - gain_pow)) & _mask(n, 0x0F >> (4 - gain_pow))
            img = (int.from_bytes(img, "big") | low).to_bytes(n, "big")
    else:
        img = hi
    stats, lut = _levels(sorted(img[::_sample_step(n)]), black, white, auto, stretch)
    return img.translate(lut), stats


def _gain_lut(g):
    """The digital gain g = 2^k on the 8 high bits (saturated at 255), as to_display applies it."""
    return bytes(min(255, v * g) if v * g + g - 1 <= 255 else 255 for v in range(256))


def _sample_step(n):
    return max(1, n // 20000)   # about 20000 pixels give the statistics and the automatic levels


def _levels(sample, black, white, auto, stretch):
    """(stats, LUT of 256 bytes) from the sorted sample of the display image: its percentiles, the levels (automatic
    or given) and the curve."""
    p = lambda q: int(sample[min(len(sample) - 1, int(q * len(sample)))])
    sat = sample.count(255) if isinstance(sample, list) else int((sample == 255).sum())
    stats = {"p01": p(0.01), "p50": p(0.5), "p99": p(0.99), "p999": p(0.999), "max": int(sample[-1]),
             "saturated_pct": round(100.0 * sat / len(sample), 3)}
    if auto:
        black, white = p(0.005), max(p(0.998), p(0.005) + 8)
    black, white = max(0, min(254, int(black))), max(1, min(255, int(white)))
    if white <= black:
        white = black + 1
    lut = []
    for v in range(256):
        x = min(1.0, max(0.0, (v - black) / (white - black)))
        if stretch == "sqrt":
            x = x ** 0.5
        elif stretch == "log":
            x = math.log10(1 + 99 * x) / 2
        lut.append(int(round(255 * x)))
    stats.update(black=black, white=white)
    return stats, bytes(lut)


def _png(w, h, raw):
    """A PNG of w x h 8-bit grey pixels from its rows, each one already preceded by its filter byte (0: none)."""
    def chunk(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


def png_gray8(w, h, data):
    return _png(w, h, b"".join(b"\x00" + data[y * w:(y + 1) * w] for y in range(h)))


def display_image(data, w, h, fmt, gain_pow, black, white, auto, stretch, f, pack=None):
    """(body, stats, width, height, kind) of a raw frame as the pages show it: to_display, then downscale by f.
    kind "png": a PNG, the same bytes with numpy (each step done the same way, the statistics on the same pixels) as
    without it. pack "deflate" or "zstd" (numpy only, else a PNG): the compact form a page decodes itself (planes_of),
    smaller than the PNG on the Wi-Fi of a field machine; kind is then "planes"."""
    n = w * h
    need = {"Mono8": n, "Mono12p": 3 * n // 2, "Mono12": 2 * n, "Mono16": 2 * n}.get(fmt)
    if np is None or need is None or n % 2 or len(data) < need:   # anything unusual: the reference way
        hi, lo = frame_to_hi_lo(data, w, h, fmt)
        img, stats = to_display(hi, lo, gain_pow, black, white, auto, stretch)
        img, w2, h2 = downscale(img, w, h, f)
        return png_gray8(w2, h2, img), stats, w2, h2, "png"
    u8 = np.uint8
    if fmt == "Mono8":
        hi, lo = np.frombuffer(data, u8, n), None
    elif fmt == "Mono12p":   # as frame_to_hi_lo: p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4
        t = np.frombuffer(data, u8, need).reshape(-1, 3)
        b0, b1 = t[:, 0], t[:, 1]
        hi = np.empty(n, u8)
        hi[0::2], hi[1::2] = (b0 >> 4) | ((b1 & 0x0F) << 4), t[:, 2]
        lo = None
        if gain_pow:
            lo = np.empty(n, u8)
            lo[0::2], lo[1::2] = b0 & 0x0F, b1 >> 4
    else:                    # little endian 16-bit container
        t = np.frombuffer(data, u8, need).reshape(-1, 2)
        l8, h8 = t[:, 0], t[:, 1]
        if fmt == "Mono16":
            hi, lo = h8, (l8 >> 4) & 0x0F
        else:
            hi, lo = (l8 >> 4) | ((h8 & 0x0F) << 4), l8 & 0x0F
    if gain_pow:
        img = np.frombuffer(_gain_lut(1 << gain_pow), u8)[hi]
        if lo is not None:
            img |= (lo >> (4 - gain_pow)) & (0x0F >> (4 - gain_pow))
    else:
        img = hi
    stats, lut = _levels(np.sort(img[::_sample_step(n)]), black, white, auto, stretch)
    small = img.reshape(h, w)[::f, ::f] if f > 1 else img.reshape(h, w)
    h2, w2 = small.shape
    if pack in PACKS:
        return planes_of(small, lut, pack), stats, w2, h2, "planes"
    raw = np.zeros((h2, w2 + 1), u8)                 # the filter byte of each row, then its pixels
    raw[:, 1:] = np.frombuffer(lut, u8)[small]
    return _png(w2, h2, raw.tobytes()), stats, w2, h2, "png"


# the compact forms of a frame display_image makes (numpy needed): deflate, zstd when this Python has it (level 1:
# 10 to 25 % smaller than deflate on the frames of the Geminids 2026, and 4 to 10 times faster to make)
PACKS = ("deflate",) + (("zstd",) if zstd else ())


def planes_of(img, lut, pack="deflate"):
    """The compact form of a display image: zlib (deflate), or zstd (pack "zstd"), of its LUT (256 bytes: value -> grey shown), one byte
    saying which of the 8 bit planes of the values follow (bit 7: the plane of the top bit), then those planes, each
    packed 8 pixels a byte, rows after rows, the first pixel in the top bit. The values are those before the levels:
    a dark sky uses few of them and few planes, which deflate makes small. app/replay/overlays.js reads it."""
    flat = np.ascontiguousarray(img).ravel()
    used = int(np.bitwise_or.reduce(flat)) if flat.size else 0
    parts = [lut, bytes([used])] + [np.packbits((flat & (0x80 >> b)) != 0).tobytes() for b in range(8) if used & (0x80 >> b)]
    raw = b"".join(parts)
    return zstd.compress(raw, 1) if pack == "zstd" else zlib.compress(raw, 1)


def downscale(img, w, h, f):
    if f <= 1:
        return img, w, h
    rows = [img[y * w:(y + 1) * w:f] for y in range(0, h, f)]
    nw = len(rows[0])
    return b"".join(rows), nw, len(rows)


def session_info(out):
    """Latest session_*.json of the night folder (frame size, pixel format)."""
    files = layout.Paths(out).sessions()
    return read_json(max(files, key=os.path.getmtime), {}) if files else {}


def latest_frame(folder):
    """Read the latest complete frame of the newest seg_*.bin / .binz in folder. Returns (data, meta) or raises."""
    sess = session_info(folder)
    if not sess:
        raise ValueError("no session_*.json in %s yet" % folder)
    w, h = int(sess["width"]), int(sess["height"])
    fb = int(sess["frame_bytes"])
    fmt = sess.get("pixel_format", "Mono8")
    segs = segz.list_segments(layout.Paths(folder).recording)
    for seg in reversed(segs[-3:]):
        if segz.is_compressed(seg):   # the newest record that is entirely written and whose CRC is right
            try:
                k, data = segz.latest_frame(seg)
            except (OSError, ValueError):
                continue
            return data, {"w": w, "h": h, "fmt": fmt, "segment": os.path.basename(seg), "frame_in_segment": k,
                          "mtime": iso(os.path.getmtime(seg))}
        try:
            size = os.path.getsize(seg)
        except OSError:
            continue
        k = size // fb
        if k == 0:
            continue
        with open(seg, "rb") as f:
            f.seek((k - 1) * fb)
            data = f.read(fb)
        if len(data) == fb:
            return data, {"w": w, "h": h, "fmt": fmt, "segment": os.path.basename(seg), "frame_in_segment": k - 1,
                          "mtime": iso(os.path.getmtime(seg))}
    raise ValueError("no complete frame yet in %s" % folder)


def frame_zero_pct(data, w, h, fmt):
    """zero_pct of a raw frame. Mono16 is counted on its 16 bits: (hi, lo) keep the top 12 only, where a pixel of 1 to
    15 would read as 0."""
    if fmt == "Mono16":
        n = w * h
        lo8, hi8 = int.from_bytes(data[0:2 * n:2], "big"), int.from_bytes(data[1:2 * n:2], "big")
        return 100.0 * (lo8 | hi8).to_bytes(n, "big").count(0) / n
    return zero_pct(*frame_to_hi_lo(data, w, h, fmt))


def zero_pct(hi, lo):
    """Share (%) of the pixels that are exactly 0. A sensor whose black level sits above zero has none: a sky at 0
    means the camera clips the dark half of the noise (BlackLevel too low), which loses the sky background."""
    n = len(hi)
    if lo is not None:
        hi = (int.from_bytes(hi, "big") | int.from_bytes(lo, "big")).to_bytes(n, "big")
    return 100.0 * hi.count(0) / n


def recent_ratio(folder, fb):
    """Compression ratio of the two newest compressed segments of a night being written (frames x frame size over the
    bytes on the disk), None when it cannot be told yet."""
    raw = size = 0
    for p in [s for s in segz.list_segments(layout.Paths(folder).recording) if segz.is_compressed(s)][-2:]:
        try:
            n = segz.frame_count(p)
            if n:
                raw += n * fb
                size += os.path.getsize(p)
        except (OSError, ValueError):
            pass
    return raw / size if raw and size else None
