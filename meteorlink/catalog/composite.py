"""Composite images of a session: what a stretch of frames shows at once (a meteor and its whole trail), for the
thumbnail of a dataset. Reads only. Needs numpy (see requirements.txt): without it, available() is False.

    compose(night, first, last, crop=None, mode="trail")  ->  (PNG bytes, info)

  night   a replay.Night (frame(g) -> (bytes, {"w", "h", "fmt"}), total)
  crop    (x, y, width, height) in pixels of the camera, None: the whole frame
  mode    "max"    every pixel at its brightest over the frames (the classic stack: trail and stars)
          "trail"  the sky (median of frames around) with what got brighter on top: the trail stands out, the sky
                   is not veiled by the noise of the stack
          "time"   as "trail", the colour of the trail telling when each pixel was at its brightest (blue: first
                   frame, red: last): the direction and the speed of the meteor

The finish is the same for all: isolated hot pixels removed, the image reduced by averaging (the trail by its
maximum, so that a thin one is not lost), a black level and a soft asinh stretch from the image itself (faint stars
visible, the head of a bright meteor not burnt), at most OUT_W pixels wide."""

import math
import struct
import zlib

try:
    import numpy as np
except ImportError:   # the Catalog still works: plain frames as thumbnails
    np = None

MODES = ("max", "trail", "time")
MAX_FRAMES = 1500      # frames read for one image at most (one minute at 25 fps)
OUT_W = 640            # width of the image made, at most
BG_SAMPLES = 9         # frames whose median is the sky (taken around the stretch: a meteor is in few of them)
MIN_CROP = 16


def available():
    return np is not None


ROW_BYTES = {"Mono8": lambda w: w, "Mono12p": lambda w: w * 3 // 2, "Mono10": lambda w: 2 * w, "Mono12": lambda w: 2 * w,
             "Mono16": lambda w: 2 * w}


def pixels(data, w, h, fmt, y0=0, rows=None):
    """The values of a frame as a (rows, w) uint16 array: 0..255 (Mono8), 0..4095 (Mono12, Mono12p), 0..65535 (Mono16).
    Only rows y0 .. y0+rows-1 are unpacked (a crop: the rest of the frame costs nothing)."""
    if rows is not None and (fmt != "Mono12p" or w % 2 == 0) and fmt in ROW_BYTES:
        rb = ROW_BYTES[fmt](w)
        data, h = memoryview(data)[y0 * rb:(y0 + rows) * rb], rows
    n = w * h
    if fmt == "Mono8":
        a = np.frombuffer(data, np.uint8, n).astype(np.uint16)
    elif fmt == "Mono12p":   # PFNC: p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4
        b = np.frombuffer(data, np.uint8, n * 3 // 2).reshape(-1, 3).astype(np.uint16)
        a = np.empty(n, np.uint16)
        a[0::2] = b[:, 0] | ((b[:, 1] & 0x0F) << 8)
        a[1::2] = (b[:, 1] >> 4) | (b[:, 2] << 4)
    elif fmt in ("Mono10", "Mono12", "Mono16"):   # little endian 16-bit container
        a = np.frombuffer(data, "<u2", n)
    else:
        raise ValueError("pixel format %s: no composite" % fmt)
    return a.reshape(h, w)


def fit_crop(crop, w, h):
    """The crop inside the frame, at least MIN_CROP pixels each way; None or a crop of the whole frame: the frame."""
    if not crop:
        return 0, 0, w, h
    x, y, cw, ch = (int(v) for v in crop)
    cw, ch = max(MIN_CROP, min(cw, w)), max(MIN_CROP, min(ch, h))
    x, y = max(0, min(x, w - cw)), max(0, min(y, h - ch))
    return x, y, cw, ch


def around(box, w, h, margin=1.8, aspect=4 / 3, least=200):
    """A crop of ratio `aspect` around a box (x0, y0, x1, y1) and a margin, inside a frame w x h."""
    x0, x1 = sorted((box[0], box[2]))
    y0, y1 = sorted((box[1], box[3]))
    cw = max(least, (x1 - x0) * margin, (y1 - y0) * margin * aspect)
    cw = min(cw, w, h * aspect)
    ch = cw / aspect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return fit_crop((round(cx - cw / 2), round(cy - ch / 2), round(cw), round(ch)), w, h)


def _shifts(a, edge=True):
    """The 8 neighbours of every pixel (edge: the edges repeated; else nothing beyond them)."""
    p = np.pad(a, 1, mode="edge") if edge else np.pad(a, 1, constant_values=-np.inf)
    h, w = a.shape
    return [p[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]


def _hot(sky, noise):
    """Hot pixels: far above all their neighbours in the sky (a star spreads on its neighbours). Found in the median
    of the frames, where they are and a meteor is not: a fast meteor leaves isolated points too, in the stack only."""
    return sky > np.max(_shifts(sky, edge=False), axis=0) + 6 * noise + 2


def _fill(a, hot):
    """The hot pixels replaced by the median of their neighbours."""
    if not hot.any():
        return a
    a = a.copy()
    a[hot] = np.median(_shifts(a), axis=0)[hot]
    return a


def _blocks(a, f):
    h, w = a.shape
    return a.reshape(h // f, f, w // f, f)


def _mad(a):
    m = np.median(a)
    return float(np.median(np.abs(a - m))) * 1.4826 or 1.0


def _stretch(v, black, white, soft=12.0):
    x = np.clip((v - black) / max(white - black, 1e-6), 0, None)
    return np.clip(np.arcsinh(x * soft) / math.asinh(soft), 0, 1)


def _ramp(t):
    """Colour of a time 0..1: blue, cyan, white-yellow, orange, red."""
    stops = np.array([[.25, .5, 1.], [.2, .9, 1.], [1., .95, .55], [1., .55, .15], [1., .2, .15]], np.float32)
    x = np.clip(t, 0, 1) * (len(stops) - 1)
    i = np.minimum(x.astype(int), len(stops) - 2)
    k = (x - i)[..., None]
    return stops[i] * (1 - k) + stops[i + 1] * k


def png_rgb(rgb):
    """PNG of a (h, w, 3) uint8 array."""
    h, w, _ = rgb.shape
    raw = np.concatenate([np.zeros((h, 1), np.uint8), rgb.reshape(h, w * 3)], axis=1).tobytes()

    def chunk(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def compose(night, first, last, crop=None, mode="trail", out_w=OUT_W):
    if np is None:
        raise RuntimeError("composite images need numpy (requirements.txt)")
    if mode not in MODES:
        raise ValueError("mode: one of %s" % ", ".join(MODES))
    if hasattr(night, "refresh"):
        night.refresh()   # a Night knows its frames once it has listed its segments
    total = night.total
    if not total:
        raise ValueError("no frame in this session")
    first, last = sorted((max(0, min(int(first), total - 1)), max(0, min(int(last), total - 1))))
    n = last - first + 1
    if n > MAX_FRAMES:
        raise ValueError("%d frames: %d at most" % (n, MAX_FRAMES))
    _, meta = night.frame(first)
    w, h, fmt = meta["w"], meta["h"], meta["fmt"]
    x, y, cw, ch = fit_crop(crop, w, h)
    f = max(1, math.ceil(cw / out_w))
    cw, ch = cw // f * f, ch // f * f   # whole blocks

    def read(g):
        data, m = night.frame(g)
        if (m["w"], m["h"], m["fmt"]) != (w, h, fmt):
            raise ValueError("the frames change of size inside the stretch")
        a = pixels(data, w, h, fmt, y, ch)
        return (a if a.shape[0] == ch else a[y:y + ch])[:, x:x + cw]

    # the sky: median of frames spread around the stretch, where a meteor is in few of them
    lo, hi = max(0, first - n), min(total - 1, last + n)
    picks = sorted({round(lo + (hi - lo) * i / max(1, BG_SAMPLES - 1)) for i in range(BG_SAMPLES)})
    sky = np.median(np.stack([read(g) for g in picks]), axis=0).astype(np.float32)
    top, when = None, None
    for g in range(first, last + 1):
        a = read(g)
        if top is None:
            top, when = a.copy(), np.zeros(a.shape, np.uint16)
        else:
            up = a > top
            top[up] = a[up]
            when[up] = g - first
    top = top.astype(np.float32)
    noise = _mad(sky - np.median(sky))
    hot = _hot(sky, noise)
    sky, top = _fill(sky, hot), _fill(top, hot)
    diff = np.clip(top - sky, 0, None)
    floor = float(np.median(diff)) + 3 * _mad(diff)   # the noise of a max stack: what is not above it is not a trail
    trail = np.clip(diff - floor, 0, None)
    b_sky = _blocks(sky, f).mean(axis=(1, 3))
    tb = _blocks(trail, f)
    b_trail = tb.max(axis=(1, 3))
    if mode == "max":
        v = _blocks(top, f).mean(axis=(1, 3)) + (b_trail - tb.mean(axis=(1, 3)))   # a thin trail kept bright
        black, white = np.percentile(v, 20), max(np.percentile(v, 99.97), np.percentile(v, 20) + 8 * noise)
        g8 = (_stretch(v, black, white) * 255 + .5).astype(np.uint8)
        rgb = np.repeat(g8[..., None], 3, axis=2)
    else:
        black = np.percentile(b_sky, 20)
        white = max(np.percentile(b_sky + b_trail, 99.97), black + 8 * noise)
        base = _stretch(b_sky, black, white)
        lit = np.clip(_stretch(b_sky + b_trail, black, white) - base, 0, 1)
        if mode == "trail":
            rgb = np.repeat((base + lit)[..., None], 3, axis=2)
        else:
            hh, ww = b_trail.shape
            flat = tb.transpose(0, 2, 1, 3).reshape(hh, ww, f * f)   # the time of the brightest pixel of every block
            pick = flat.argmax(axis=2)
            wt = _blocks(when, f).transpose(0, 2, 1, 3).reshape(hh, ww, f * f)
            t = np.take_along_axis(wt, pick[..., None], axis=2)[..., 0] / max(1, n - 1)
            rgb = base[..., None] + lit[..., None] * _ramp(t) * 1.6
        rgb = (np.clip(rgb, 0, 1) * 255 + .5).astype(np.uint8)
    info = {"first": first, "last": last, "frames": n, "crop": [x, y, cw, ch], "mode": mode, "scale": f,
            "width": rgb.shape[1], "height": rgb.shape[0]}
    return png_rgb(np.ascontiguousarray(rgb)), info
