"""The frames being acquired (night or camera preview): latest image, pixels at 0, black level, compression estimate."""

import os
import threading
import time

from meteorlink.recording import layout, segz

from meteorlink.campaign.camera import night_source_label, preview_kind
from meteorlink.campaign import nightctl
from meteorlink.campaign.night import current_night
from meteorlink.recording.frames import (
    PACKS, display_image, frame_to_hi_lo, frame_zero_pct, latest_frame, ms_since, session_info,
)


def live_source(night, procs, night_first=False, camera=None):
    """(folder, source, label) of the frames being acquired (preview first, then the night; night_first: the night
    of a camera asked by Monitor, the preview of another camera may run; camera: the preview of this camera key
    only), None when nothing runs."""
    if camera is not None:
        pr = next((x for x in procs["preview"] if (x.get("preview") or {}).get("camera") == camera), None)
        if not pr:
            return None
        source, label = preview_kind(pr)
        return pr["preview"]["folder"], "preview-" + source, label
    if night_first and night["running"] and night.get("out"):
        return night["out"], "simulated-night" if night.get("simulated") else "night", night_source_label(night)
    if procs["preview"]:
        source, label = preview_kind(procs["preview"][0])
        return procs["preview"][0]["preview"]["folder"], "preview-" + source, label
    if night["running"] and night.get("out"):
        return night["out"], "simulated-night" if night.get("simulated") else "night", night_source_label(night)
    return None


def camera_source(camera):
    """(folder, source, label) of the frames of this camera key now: its preview, else its night that records (read
    from its segments, the camera is not disturbed), else None."""
    from meteorlink.campaign.night import current_nights
    night, procs, _ = current_night()
    src = live_source(night, procs, camera=camera)   # the procs of any runner hold every preview
    if src:
        return src
    for night, _, _ in current_nights():
        if night["running"] and night.get("out") and night.get("camera_key") == camera:
            return night["out"], "simulated-night" if night.get("simulated") else "night", night_source_label(night)
    return None


def is_real(source):
    """The frames come from a real camera (not a simulated one: the demo videos, the pylon emulator)."""
    return source in ("preview-camera", "night")


BLACK_CLIP_PCT = 1.0   # above this share of pixels at 0 the black level is reported as clipped
BLACK_PERIOD_S = 20    # one frame is measured at most this often
BLACK = {"lock": threading.Lock(), "by": {}}   # folder -> (time, value): one per camera that records


def black_clip(night, procs):
    """Pixels at 0 in the latest frame of the running acquisition (night or preview), None when nothing runs or no
    frame is written yet. 'real' is False for a simulated camera (demo videos, pylon emulator): their black says nothing of a camera."""
    src = live_source(night, procs, night_first=True)   # the night of this camera, not the preview of another one
    if not src:
        return None
    folder, source, _ = src
    with BLACK["lock"]:
        t0, v0 = BLACK["by"].get(folder, (0.0, None))
        if time.time() - t0 < BLACK_PERIOD_S:
            return v0
        try:
            data, meta = latest_frame(folder)
            z = frame_zero_pct(data, meta["w"], meta["h"], meta["fmt"])
            v = {"zero_pct": round(z, 2), "clipped": z >= BLACK_CLIP_PCT, "limit_pct": BLACK_CLIP_PCT, "source": source,
                 "real": is_real(source),
                 "segment": meta["segment"], "frame_in_segment": meta["frame_in_segment"], "time": meta["mtime"]}
        except (OSError, ValueError, KeyError):
            v = None
        if len(BLACK["by"]) > 16:
            BLACK["by"].clear()
        BLACK["by"][folder] = (time.time() if v else 0.0, v)   # no frame yet: asked again at the next status
        return v


def black_measure(camera=None):
    """Where the dark pixels of the frames being acquired sit, in 12-bit grey levels of the sensor: what the page needs
    to calibrate the black level of the camera (Start; camera: the preview of this camera key). Read-only, one pixel
    in 17 of the latest frame."""
    night, procs, _ = current_night()
    src = live_source(night, procs, camera=camera)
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
    return 200, {"source": source, "real": is_real(source),
                 "folder": folder, "segment": meta["segment"], "frame": meta["frame_in_segment"], "pixel_format": fmt,
                 "zero_pct": round(frame_zero_pct(data, w, h, fmt), 4), "low": v[n // 2000], "median": v[n // 2],
                 "high": v[n - 1 - n // 2000], "step": 16 if lo is None else 1, "samples": n}


def _last_of(seg, fb, n):
    """The last frames of a segment, at most n, as whole as they are now; [] when it cannot be read."""
    try:
        if segz.is_compressed(seg):
            k = segz.frame_count(seg)
            frames = [segz.read_frame(seg, i) for i in range(max(0, k - n), k)]
        else:
            k = os.path.getsize(seg) // fb
            with open(seg, "rb") as f:
                f.seek(max(0, k - n) * fb)
                frames = [f.read(fb) for _ in range(min(n, k))]
    except (OSError, ValueError):
        return []
    return [d for d in frames if len(d) == fb]


def newest_frames(camera, n, most_bytes):
    """The last frames of the preview of a camera, at most n and most_bytes: {"frames", "w", "h", "fmt", "fps", "real"}.
    LookupError: it has no preview now; ValueError: no frame yet."""
    night, procs, _ = current_night()
    src = live_source(night, procs, camera=camera)
    if not src:
        raise LookupError("this camera is not previewed")
    folder, source, _ = src
    sess = session_info(folder)
    try:
        w, h, fb, fmt = int(sess["width"]), int(sess["height"]), int(sess["frame_bytes"]), sess.get("pixel_format", "Mono8")
        fps = float(str(sess.get("resulting_frame_rate") or sess.get("frame_rate") or 25).split()[0])
    except (KeyError, TypeError, ValueError, IndexError):
        raise ValueError("no session file yet in %s" % folder)
    n, frames = min(n, int(most_bytes // max(1, fb))), []
    for seg in reversed(segz.list_segments(layout.Paths(folder).recording)):
        if len(frames) >= n:
            break
        frames = _last_of(seg, fb, n - len(frames)) + frames
    if not frames:
        raise ValueError("no complete frame yet")
    return {"frames": frames, "w": w, "h": h, "fmt": fmt, "fps": fps if 1 <= fps <= 1000 else 25.0, "real": is_real(source)}


def compress_estimate(camera=None):
    """What the lossless codecs of tools/segz.py do on the frames being acquired (preview or night): ratio and speeds, measured
    on the latest complete frame and its neighbours. Read-only. The speeds are those of this Python on one core, lower
    than a native writer's: they bound from below what the machine can do."""
    if camera is None:
        night, procs, _ = current_night()
        src = live_source(night, procs)
    else:
        src = camera_source(camera)   # its preview, else its night
    if not src:
        return 409, {"error": "no acquisition running: start a camera preview, the estimate is measured on its frames"
                     if camera is None else "this camera neither records nor is previewed", "idle": camera is not None}
    folder, source, label = src
    sess = session_info(folder)
    try:
        fb, fmt = int(sess["frame_bytes"]), sess.get("pixel_format", "Mono8")
        fps = float(str(sess.get("resulting_frame_rate") or sess.get("frame_rate") or 25).split()[0])
    except (KeyError, ValueError):
        return 409, {"error": "no session file yet in %s" % folder}
    frames = []
    for seg in reversed(segz.list_segments(layout.Paths(folder).recording)[-3:]):
        frames = _last_of(seg, fb, 4)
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
    return 200, {"source": source, "source_label": label, "real": is_real(source),
                 "pixel_format": fmt, "frame_bytes": fb, "fps": fps, "frames": len(frames), "need_mbps": round(fb * fps / 1e6, 1),
                 "zero_pct": round(z, 2), "codecs": out}


def live_frame(q):
    """The latest frame: of the night of the runner q["runner"] (Monitor, a camera chosen), else of the preview, else
    of the night that records. (body, meta): a PNG, or with pack=deflate or pack=zstd the compact form of
    frames.planes_of (meta "pack", the size of the image in "dw" x "dh"), as review.display_png. meta "srv": the ms of
    each step (read the frame, count its pixels at 0, make the image, pack it)."""
    rid = (q.get("runner") or [None])[0]
    cam = (q.get("camera") or [None])[0]
    if rid and rid not in nightctl.runner_ids():
        raise ValueError("no night of the runner %s" % rid)
    if cam:   # the preview of this camera
        night, procs, _ = current_night()
        src = live_source(night, procs, camera=cam)
        if not src:
            raise ValueError("no preview of this camera running")
    elif rid:
        night, procs, _ = current_night(rid or None)
        src = live_source(night, procs, night_first=True)
    else:
        night, procs, _ = current_night()
        src = live_source(night, procs)
    if not src:
        raise ValueError("no acquisition running: start a night or a preview")
    folder, source, label = src
    t0 = time.perf_counter()
    data, meta = latest_frame(folder)
    t1 = time.perf_counter()
    meta["zero_pct"] = round(frame_zero_pct(data, meta["w"], meta["h"], meta["fmt"]), 2)
    srv = {"read": round(1000 * (t1 - t0), 2), "zero": ms_since(t1)}   # the ms of each step, said with the image
    if getattr(data, "disk_ms", None) is not None:
        srv["disk"] = data.disk_ms   # the part of "read" spent on the disk, for a compressed segment
    gain = max(0, min(4, int(q.get("gain", ["0"])[0])))
    f = max(1, min(8, int(q.get("scale", ["2"])[0])))
    pack = q.get("pack", [""])[0]
    body, stats, w2, h2, kind = display_image(data, meta["w"], meta["h"], meta["fmt"], gain,
                                              float(q.get("black", ["0"])[0]), float(q.get("white", ["255"])[0]),
                                              q.get("auto", ["1"])[0] == "1", q.get("stretch", ["linear"])[0], f,
                                              pack if pack in PACKS else None, times=srv)
    meta.update(stats, source=source, source_label=label, scale=f, srv=srv)
    if kind == "planes":
        meta.update(pack=pack, dw=w2, dh=h2)
    return body, meta
