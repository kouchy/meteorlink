"""Frames: unpacking of the pixel formats, display image, PNG, latest frame of a folder, pixels at 0."""

import math
import os
import struct
import zlib

from meteorlink.review import layout
from meteorlink.review import segz

from meteorlink.core import iso, read_json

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
        lut = bytes(min(255, v * g) if v * g + g - 1 <= 255 else 255 for v in range(256))
        img = hi.translate(lut)
        if lo is not None:
            low = (int.from_bytes(lo, "big") >> (4 - gain_pow)) & _mask(n, 0x0F >> (4 - gain_pow))
            img = (int.from_bytes(img, "big") | low).to_bytes(n, "big")
    else:
        img = hi
    sample = sorted(img[::max(1, n // 20000)])
    p = lambda q: sample[min(len(sample) - 1, int(q * len(sample)))]
    stats = {"p01": p(0.01), "p50": p(0.5), "p99": p(0.99), "p999": p(0.999), "max": sample[-1],
             "saturated_pct": round(100.0 * sample.count(255) / len(sample), 3)}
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
    return img.translate(bytes(lut)), stats


def png_gray8(w, h, data):
    raw = b"".join(b"\x00" + data[y * w:(y + 1) * w] for y in range(h))

    def chunk(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b""))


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
