"""Frames: unpacking of the pixel formats, display image, PNG, latest frame of a folder, pixels at 0.

display_image() is what the pages show of a frame (the Viewer): with numpy, when it is installed, it gives the same PNG,
byte for byte, several times faster than the pure Python functions it stands for (frame_to_hi_lo, to_display,
downscale, png_gray8), which stay the way without numpy; or, asked, a compact form of the image (planes_of)."""

import math
import os
import struct
import time
import zlib

try:
    from compression import zstd   # Python 3.14 and later: the zstd transfer of a frame (PACKS)
except ImportError:
    zstd = None

from meteorlink.recording import layout
from meteorlink.recording import native
from meteorlink.recording import segz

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
    if fmt == "Mono10":   # the same, 10 bits: its two low bits are the high ones of lo
        l8, h8 = data[0:2 * n:2], data[1:2 * n:2]
        m = len(l8)
        x, y = int.from_bytes(l8, "big"), int.from_bytes(h8, "big")
        return (((x >> 2) & _mask(m, 0x3F)) | ((y & _mask(m, 0x03)) << 6)).to_bytes(m, "big"), ((x & _mask(m, 0x03)) << 2).to_bytes(m, "big")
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


def ms_since(t0):
    """Milliseconds since time.perf_counter() gave t0, to 0.01 (the time of a step, said with the image)."""
    return round(1000 * (time.perf_counter() - t0), 2)


def display_image(data, w, h, fmt, gain_pow, black, white, auto, stretch, f, pack=None, times=None):
    """(body, stats, width, height, kind) of a raw frame as the pages show it: to_display, then downscale by f.
    kind "png": a PNG, the same bytes with numpy (each step done the same way, the statistics on the same pixels) as
    without it. pack "deflate" or "zstd" (numpy only, else a PNG): the compact form a page decodes itself (planes_of),
    smaller than the PNG on the Wi-Fi of a field machine; kind is then "planes". times (a dict): receives the ms of
    its two steps, "image" (the pixels, the levels, the scale) and "pack" (the PNG or the compact form; "compress":
    the part of it that deflate or zstd took, for a compact form)."""
    n = w * h
    t0 = time.perf_counter()
    need = {"Mono8": n, "Mono12p": 3 * n // 2, "Mono10": 2 * n, "Mono12": 2 * n, "Mono16": 2 * n}.get(fmt)
    if np is None or need is None or n % 2 or len(data) < need:   # anything unusual: the reference way
        if np is not None and isinstance(data, np.ndarray):
            data = data.tobytes()   # (segz.Pixels)
        hi, lo = frame_to_hi_lo(data, w, h, fmt)
        img, stats = to_display(hi, lo, gain_pow, black, white, auto, stretch)
        img, w2, h2 = downscale(img, w, h, f)
        t1 = time.perf_counter()
        body = png_gray8(w2, h2, img)
        if times is not None:
            times.update(image=round(1000 * (t1 - t0), 2), pack=ms_since(t1))
        return body, stats, w2, h2, "png"
    u8 = np.uint8
    planes = getattr(data, "planes", None) if fmt == "Mono12p" else None
    if fmt == "Mono8":
        hi, lo = np.frombuffer(data, u8, n), None
    elif planes is not None and len(planes) == need:   # segz.Frame: hi as it is stored, then the low bits, p0 in the low nibble
        hi, lo = np.frombuffer(planes, u8, n), None
        if gain_pow:
            b, lo = np.frombuffer(planes, u8, n // 2, n), np.empty(n, u8)
            lo[0::2], lo[1::2] = b & 0x0F, b >> 4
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
        elif fmt == "Mono10":
            hi, lo = (l8 >> 2) | ((h8 & 0x03) << 6), (l8 & 0x03) << 2
        else:
            hi, lo = (l8 >> 4) | ((h8 & 0x0F) << 4), l8 & 0x0F
    glut = np.frombuffer(_gain_lut(1 << gain_pow), u8) if gain_pow else None

    def gained(a, b):
        # The gain on a part of the image only (the sample of the statistics, the pixels kept by the scale): it is
        # done pixel by pixel, so the result is the same as on the whole image, which a small machine cannot afford
        # at each refresh (25 ms for 3 million pixels on a Raspberry Pi 5).
        if glut is None:
            return a
        out = glut[a]
        if b is not None:
            out |= (b >> (4 - gain_pow)) & (0x0F >> (4 - gain_pow))
        return out

    step = _sample_step(n)
    stats, lut = _levels(np.sort(gained(hi[::step], None if lo is None else lo[::step])), black, white, auto, stretch)
    hi2, lo2 = hi.reshape(h, w), None if lo is None else lo.reshape(h, w)
    if f > 1:
        hi2, lo2 = hi2[::f, ::f], None if lo2 is None else lo2[::f, ::f]
    small = gained(hi2, lo2)
    h2, w2 = small.shape
    t1 = time.perf_counter()
    if pack in PACKS:
        body, kind = planes_of(small, lut, pack, times), "planes"
    else:
        raw = np.zeros((h2, w2 + 1), u8)                 # the filter byte of each row, then its pixels
        raw[:, 1:] = np.frombuffer(lut, u8)[small]
        body, kind = _png(w2, h2, raw.tobytes()), "png"
    if times is not None:
        times.update(image=round(1000 * (t1 - t0), 2), pack=ms_since(t1))
    return body, stats, w2, h2, kind


# the compact forms of a frame display_image makes (numpy needed): deflate, zstd when this Python has it (level 1:
# 10 to 25 % smaller than deflate on the frames of the Geminids 2026, and 4 to 10 times faster to make)
PACKS = ("deflate",) + (("zstd",) if zstd else ())


def bit_planes(flat, used):
    """The bit planes of a contiguous array of 8-bit pixels: for each bit set in used, from the top one down, that
    bit of every pixel, 8 pixels a byte, the first pixel in the top bit (as numpy.packbits). What native.bitplanes
    does in C. 8 pixels are read as one 64-bit word, and a multiplication gathers the same bit of each into one byte:
    several times faster than a mask and packbits over the bytes."""
    m = flat.size // 8
    x = np.frombuffer(flat, "<u8", m) if m else None
    out = []
    for k in range(7, -1, -1):
        if used & (1 << k):
            if m:
                out.append((((x >> np.uint64(k)) & np.uint64(0x0101010101010101)) * np.uint64(0x8040201008040201)
                            >> np.uint64(56)).astype(np.uint8).tobytes())
            if flat.size % 8:
                out.append(np.packbits((flat[8 * m:] >> k) & 1).tobytes())
    return b"".join(out)


def planes_of(img, lut, pack="deflate", times=None):
    """The compact form of a display image: zlib (deflate), or zstd (pack "zstd"), of its LUT (256 bytes: value -> grey shown), one byte
    saying which of the 8 bit planes of the values follow (bit 7: the plane of the top bit), then those planes, each
    packed 8 pixels a byte, rows after rows, the first pixel in the top bit. The values are those before the levels:
    a dark sky uses few of them and few planes, which deflate makes small. app/replay/overlays.js reads it."""
    flat = np.ascontiguousarray(img).ravel()
    if native.bitplanes:   # in C, written once
        raw = native.bitplanes(flat, lut)
    else:
        used = int(np.bitwise_or.reduce(flat)) if flat.size else 0
        raw = b"".join((lut, bytes([used]), bit_planes(flat, used)))
    t0 = time.perf_counter()
    out = zstd.compress(raw, 1) if pack == "zstd" else zlib.compress(raw, 1)
    if times is not None:
        times["compress"] = ms_since(t0)   # the compression alone (the rest of "pack": the bit planes)
    return out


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


def session_fps(sess):
    """Frames per second of an acquisition, from its session_*.json as read (a number, or a text that starts with
    one); None when it does not say."""
    try:
        fps = float(str(sess.get("resulting_frame_rate") or sess.get("frame_rate") or "").split()[0])
    except (ValueError, IndexError, AttributeError, OverflowError):
        return None
    return fps if 0 < fps < 100000 else None   # (not nan, not inf)


def latest_frame(folder):
    """Read the latest complete frame of the newest seg_*.bin / .binz in folder. Returns (data, meta) or raises.
    meta "fps": the frame rate of the acquisition, when its session file says it."""
    sess = session_info(folder)
    if not sess:
        raise ValueError("no session_*.json in %s yet" % folder)
    w, h = int(sess["width"]), int(sess["height"])
    fb = int(sess["frame_bytes"])
    fmt = sess.get("pixel_format", "Mono8")
    fps = session_fps(sess)
    rate = {"fps": fps} if fps else {}
    segs = segz.list_segments(layout.Paths(folder).recording)
    for seg in reversed(segs[-3:]):
        if segz.is_compressed(seg):   # the newest record that is entirely written and whose CRC is right
            try:
                k, data = segz.latest_frame(seg)
            except (OSError, ValueError):
                continue
            return data, dict({"w": w, "h": h, "fmt": fmt, "segment": os.path.basename(seg), "frame_in_segment": k,
                               "mtime": iso(os.path.getmtime(seg))}, **rate)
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
            return data, dict({"w": w, "h": h, "fmt": fmt, "segment": os.path.basename(seg), "frame_in_segment": k - 1,
                               "mtime": iso(os.path.getmtime(seg))}, **rate)
    raise ValueError("no complete frame yet in %s" % folder)


def frame_zero_pct(data, w, h, fmt):
    """zero_pct of a raw frame. Mono16 is counted on its 16 bits: (hi, lo) keep the top 12 only, where a pixel of 1 to
    15 would read as 0."""
    n = w * h
    if np is not None and n and not n % 2:   # the same count on the raw bytes, a few ms instead of 20 (asked with every live image)
        if fmt == "Mono12p" and len(data) >= 3 * n // 2:   # p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4
            t = np.frombuffer(data, np.uint8, 3 * n // 2).reshape(-1, 3)
            b1 = t[:, 1]
            return 100.0 * int(np.count_nonzero((t[:, 0] | (b1 & 0x0F)) == 0) + np.count_nonzero(((b1 >> 4) | t[:, 2]) == 0)) / n
        if fmt in ("Mono12", "Mono16") and len(data) >= 2 * n:   # Mono12: its 12 bits, as (hi, lo) keep them
            v = np.frombuffer(data, "<u2", n)
            return 100.0 * int(np.count_nonzero((v if fmt == "Mono16" else v & 0x0FFF) == 0)) / n
    if fmt == "Mono16":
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
