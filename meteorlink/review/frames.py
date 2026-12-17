"""Frames: unpacking of the pixel formats, display image, PNG, live frame, black level and codec measurements."""

import math
import os
import struct
import threading
import time
import zlib

from meteorlink.review import segz

from meteorlink.campaign.camera import night_source_label, preview_folder, preview_kind
from meteorlink.core import iso
from meteorlink.campaign.night import current_night, session_info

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


def latest_frame(folder):
    """Read the latest complete frame of the newest seg_*.bin / .binz in folder. Returns (data, meta) or raises."""
    sess = session_info(folder)
    if not sess:
        raise ValueError("no session_*.json in %s yet" % folder)
    w, h = int(sess["width"]), int(sess["height"])
    fb = int(sess["frame_bytes"])
    fmt = sess.get("pixel_format", "Mono8")
    segs = segz.list_segments(folder)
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


def live_source(night, procs):
    """(folder, source, label) of the frames being acquired (preview first, then the night), None when nothing runs."""
    if procs["preview"]:
        source, label = preview_kind(procs["preview"][0])
        return preview_folder(procs), "preview-" + source, label
    if night["running"] and night.get("out"):
        return night["out"], "demo-night" if night.get("demo") else "night", night_source_label(night)
    return None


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


BLACK_CLIP_PCT = 1.0   # above this share of pixels at 0 the black level is reported as clipped
BLACK_PERIOD_S = 20    # one frame is measured at most this often
BLACK = {"lock": threading.Lock(), "t": 0.0, "folder": None, "v": None}


def black_clip(night, procs):
    """Pixels at 0 in the latest frame of the running acquisition (night or preview), None when nothing runs or no
    frame is written yet. 'real' is False for the emulator and the demo videos: their black says nothing of a camera."""
    src = live_source(night, procs)
    if not src:
        return None
    folder, source, _ = src
    with BLACK["lock"]:
        if folder == BLACK["folder"] and time.time() - BLACK["t"] < BLACK_PERIOD_S:
            return BLACK["v"]
        try:
            data, meta = latest_frame(folder)
            z = frame_zero_pct(data, meta["w"], meta["h"], meta["fmt"])
            v = {"zero_pct": round(z, 2), "clipped": z >= BLACK_CLIP_PCT, "limit_pct": BLACK_CLIP_PCT, "source": source,
                 "real": source == "preview-camera" or (source == "night" and not night.get("emulator")),
                 "segment": meta["segment"], "frame_in_segment": meta["frame_in_segment"], "time": meta["mtime"]}
        except (OSError, ValueError, KeyError):
            v = None
        BLACK.update(t=time.time() if v else 0.0, folder=folder, v=v)   # no frame yet: asked again at the next status
        return v


def black_measure():
    """Where the dark pixels of the frames being acquired sit, in 12-bit grey levels of the sensor: what the page needs
    to calibrate the black level of the camera (Start). Read-only, one pixel in 17 of the latest frame."""
    night, procs, _ = current_night()
    src = live_source(night, procs)
    if not src:
        return 409, {"error": "no acquisition running"}
    folder, source, _ = src
    try:
        data, meta = latest_frame(folder)
    except (OSError, ValueError, KeyError) as e:
        return 409, {"error": "no frame yet: %s" % e}
    w, h, fmt = meta["w"], meta["h"], meta["fmt"]
    hi, lo = frame_to_hi_lo(data, w, h, fmt)
    v = sorted((a << 4) | b for a, b in zip(hi[::17], lo[::17])) if lo is not None else sorted(a << 4 for a in hi[::17])
    n = len(v)
    return 200, {"source": source, "real": source == "preview-camera" or (source == "night" and not night.get("emulator")),
                 "folder": folder, "segment": meta["segment"], "frame": meta["frame_in_segment"], "pixel_format": fmt,
                 "zero_pct": round(frame_zero_pct(data, w, h, fmt), 4), "low": v[n // 2000], "median": v[n // 2],
                 "high": v[n - 1 - n // 2000], "step": 16 if lo is None else 1, "samples": n}


def compress_estimate():
    """What the lossless codecs of segz.py do on the frames being acquired (preview or night): ratio and speeds, measured
    on the latest complete frame and its neighbours. Read-only. The speeds are those of this Python on one core, lower
    than a native writer's: they bound from below what the machine can do."""
    night, procs, _ = current_night()
    src = live_source(night, procs)
    if not src:
        return 409, {"error": "no acquisition running: start a camera preview, the estimate is measured on its frames"}
    folder, source, label = src
    sess = session_info(folder)
    try:
        fb, fmt = int(sess["frame_bytes"]), sess.get("pixel_format", "Mono8")
        fps = float(str(sess.get("resulting_frame_rate") or sess.get("frame_rate") or 25).split()[0])
    except (KeyError, ValueError):
        return 409, {"error": "no session file yet in %s" % folder}
    frames = []
    for seg in reversed(segz.list_segments(folder)[-3:]):
        try:
            if segz.is_compressed(seg):
                k = segz.frame_count(seg)
                frames = [segz.read_frame(seg, i) for i in range(max(0, k - 4), k)]
            else:
                k = os.path.getsize(seg) // fb
                with open(seg, "rb") as f:
                    f.seek(max(0, k - 4) * fb)
                    frames = [f.read(fb) for _ in range(min(4, k))]
        except (OSError, ValueError):
            frames = []
        frames = [d for d in frames if len(d) == fb]
        if frames:
            break
    if not frames:
        return 409, {"error": "no complete frame yet in %s" % folder}
    raw = len(frames) * fb
    out = {}
    for codec, cid in (("zstd", segz.CODEC_ZSTD), ("lz4", segz.CODEC_LZ4)):
        can, _, lib = segz.codec_available(cid)
        if not can:
            out[codec] = {"available": False, "why": "not installed on this machine" + (" (python3-lz4)" if codec == "lz4" else "")}
            continue
        tr = segz.default_transform(cid, fmt, fb)
        try:
            t = time.perf_counter()
            packed = [segz.compress(cid, segz.forward(tr, d)) for d in frames]
            tc = time.perf_counter() - t
            t = time.perf_counter()
            back = [segz.inverse(tr, segz.decompress(cid, z, fb)) for z in packed]
            td = time.perf_counter() - t
        except segz.SegzError as e:
            out[codec] = {"available": False, "why": str(e)}
            continue
        size = sum(map(len, packed))
        out[codec] = {"available": True, "library": lib, "ratio": round(raw / size, 2), "exact": back == frames,
                      "comp_mbps": round(raw / 1e6 / tc), "dec_mbps": round(raw / 1e6 / td)}
    z = frame_zero_pct(frames[-1], int(sess["width"]), int(sess["height"]), fmt)
    return 200, {"source": source, "source_label": label, "real": source == "preview-camera" or (source == "night" and not night.get("emulator")),
                 "pixel_format": fmt, "frame_bytes": fb, "fps": fps, "frames": len(frames), "need_mbps": round(fb * fps / 1e6, 1),
                 "zero_pct": round(z, 2), "codecs": out}


def recent_ratio(folder, fb):
    """Compression ratio of the two newest compressed segments of a night being written (frames x frame size over the
    bytes on the disk), None when it cannot be told yet."""
    raw = size = 0
    for p in [s for s in segz.list_segments(folder) if segz.is_compressed(s)][-2:]:
        try:
            n = segz.frame_count(p)
            if n:
                raw += n * fb
                size += os.path.getsize(p)
        except (OSError, ValueError):
            pass
    return raw / size if raw and size else None


def live_frame(q):
    night, procs, _ = current_night()
    src = live_source(night, procs)
    if not src:
        raise ValueError("no acquisition running: start a night or a preview")
    folder, source, label = src
    data, meta = latest_frame(folder)
    hi, lo = frame_to_hi_lo(data, meta["w"], meta["h"], meta["fmt"])
    meta["zero_pct"] = round(frame_zero_pct(data, meta["w"], meta["h"], meta["fmt"]) if meta["fmt"] == "Mono16" else zero_pct(hi, lo), 2)
    gain = max(0, min(4, int(q.get("gain", ["0"])[0])))
    auto = q.get("auto", ["1"])[0] == "1"
    img, stats = to_display(hi, lo, gain, float(q.get("black", ["0"])[0]), float(q.get("white", ["255"])[0]), auto,
                            q.get("stretch", ["linear"])[0])
    f = max(1, min(8, int(q.get("scale", ["2"])[0])))
    img, w, h = downscale(img, meta["w"], meta["h"], f)
    meta.update(stats, source=source, source_label=label, scale=f)
    return png_gray8(w, h, img), meta
