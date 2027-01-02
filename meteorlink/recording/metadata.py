"""What goes with a passage of a night that is taken away, its frames (extract.py) or a video of it (video.py): metadata.json.

One JSON object, for a program as for a person (docs/metadata-format.md says each key). Every frame number is given in the
passage, from 0, as its frames are in the file beside it; "night_first" is where the passage starts in the night. Every
position is in pixels of the whole image of the camera, from its top left corner, whatever a video shows of it.

Nothing of the machine is in it, nor who labelled. The place of the camera is put in only when it is asked (position()).
"""

import datetime as dt
import json
import os
import re
import statistics

from meteorlink.recording import encode
from meteorlink.recording import extract
from meteorlink.recording import replay

FORMAT, VERSION = "meteorlink-passage", 1
GPS_RE = re.compile(r"gps_(\d{8}_\d{6})\.json")
GPS_BYTES = 4 * 2 ** 20     # read of the log of a receiver (tens of MB a night): several minutes of it
GPS_FIXES = 600
CAMERA = {"model": "camera_model", "width": "width", "height": "height", "pixel_format": "pixel_format", "fps_asked": "frame_rate",
          "exposure_us": "exposure_us", "gain": "gain", "gamma": "gamma"}


def num(v, digits=6):
    """A finite number, else None (a label written by hand may hold anything)."""
    if isinstance(v, str):   # ("30.0 Hz")
        try:
            v = float(v.split()[0])
        except (ValueError, IndexError):
            return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not -1e15 < v < 1e15:   # (false for NaN too)
        return None
    return int(v) if float(v).is_integer() else round(float(v), digits)


def text(v):
    """A string that can be written, None for what is not one (a label written by hand may hold anything)."""
    return v.encode("utf-8", "replace").decode("utf-8") if isinstance(v, str) else None


def iso(t):
    """"2026-12-13T21:30:15.412630Z"."""
    return (dt.datetime(1970, 1, 1) + dt.timedelta(microseconds=round(t * 1e6))).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def position(night, utc):
    """{"lat", "lon", "alt_m", "source", "fixes"}: where the camera was by the GPS of the night, the middle of the positions its
    log holds at the start of the launch; None when the night has none. Private: for who asks it."""
    folder = getattr(getattr(night, "paths", None), "time", None) or ""
    try:
        logs = sorted(n for n in os.listdir(folder) if GPS_RE.fullmatch(n))
    except OSError:
        return None
    when = lambda n: dt.datetime.strptime(GPS_RE.fullmatch(n).group(1), "%Y%m%d_%H%M%S").replace(tzinfo=dt.timezone.utc).timestamp()
    try:
        logs.sort(key=lambda n: (when(n) > utc + 5, abs(when(n) - utc)))   # the one of the launch first, then the nearest
    except ValueError:
        return None
    for name in logs:
        got = []
        try:
            with open(os.path.join(folder, name), "rb") as f:
                data = f.read(GPS_BYTES)
        except OSError:
            continue
        for line in data.split(b"\n"):
            if b'"TPV"' not in line:
                continue
            try:
                j = json.loads(line)
                lat, lon, mode = float(j["lat"]), float(j["lon"]), int(j.get("mode") or 0)
            except (ValueError, KeyError, TypeError, RecursionError):
                continue
            if mode >= 2 and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0.0, 0.0):
                got.append((lat, lon, num(j.get("altMSL", j.get("alt"))) if mode >= 3 else None))
                if len(got) >= GPS_FIXES:
                    break
        if got:
            alt = [x[2] for x in got if x[2] is not None]
            return {"lat": round(statistics.median(x[0] for x in got), 7), "lon": round(statistics.median(x[1] for x in got), 7),
                    "alt_m": round(statistics.median(alt), 1) if alt else None, "source": "the GPS of the night", "fixes": len(got)}
    return None


def _settings(night, s, less):
    """What the night wrote down of the camera for a segment (the session file of its start)."""
    path = extract.session_for(night.folder, s.utc0) if type(night) is replay.Night else None
    desc = (replay.read_json(path) if path else None) or {}
    out = {}
    for k, v in CAMERA.items():
        if k not in less and desc.get(v) not in (None, ""):
            out[k] = text(str(desc[v]))[:80] if k in ("model", "pixel_format") else num(desc[v])
    return out


def _kept(night, s, k, n):
    """[(first, number of frames, Form)] of the frames k.. of a segment: one, unless events hold them in place of the segment."""
    if not s.gone:
        return [(k, n, extract._form(night, s, k)[1])]
    out, last = [], None
    for j in range(k, k + n):
        hit = night._in_event(s, j)
        if last is None or hit is None or hit[1] != last:   # (an event is one file)
            f = extract._form(night, s, j)[1]
            last = hit and hit[1]
        if out and out[-1][2] == f:
            out[-1][1] += 1
        else:
            out.append([j, 1, f])
    return out


def _segments(night, pieces, camera, less):
    """What each run of frames of the passage was kept in. camera: the settings of the first one; one recorded with others says them."""
    out, at, seen = [], 0, {}
    for s, k, n in pieces:
        ours = type(night) is replay.Night
        name = re.sub(r"\.\w+$", "", os.path.basename(s.path))
        if s.utc0 not in seen:
            seen[s.utc0] = {x: v for x, v in _settings(night, s, less).items() if camera.get(x) != v}
        for _, m, f in _kept(night, s, k, n) if ours else [(k, n, None)]:
            x = {"first": at, "last": at + m - 1, "name": name, "pixel_format": f.fmt if f else s.fmt, "video": None}
            if f and f.codec:
                was = encode.BITS.get(f.cam)
                x["video"] = {"codec": f.codec, "bits": f.bits, "camera_bits": was, "multiply_by": 1 << max(0, was - f.bits) if was else None,
                              "quality": None if not f.quality else "lossless" if encode.QUALITIES[f.quality].lossless else "high"}
            if seen[s.utc0]:
                x["camera"] = seen[s.utc0]
            out.append(x)
            at += m
    return out


def _object(m, a):
    p = lambda x, y: {"x": num(m.get(x), 2), "y": num(m.get(y), 2)} if num(m.get(x)) is not None and num(m.get(y)) is not None else None
    last = None if m.get("end_absent") else m["gend"]   # (its last frame is not in the night)
    return {"first": m["gbeg"] - a, "last": None if last is None else last - a, "night_first": m["gbeg"], "night_last": last,
            "start": p("xbeg", "ybeg"), "end": p("xend", "yend")}


def _track_id(t):
    return "%s:%s:%s" % (t.get("launch"), t.get("run"), t.get("tid")) if t.get("launch") else "%s" % t.get("tid")   # (no launch: RMS)


def _keys(m, k):
    """The tracks a label names in its "links" or "unlinks", as _track_id() writes them (the page: undefined, for a track
    without a launch)."""
    v = m.get(k)
    return [x[2:].replace("undefined:undefined:", "") for x in v if isinstance(x, str) and x.startswith("n:")] if isinstance(v, list) else []


def _objects(items, a, b):
    """Those that are in the passage, even in part, in the order they begin: their rank here is their "index" in the file."""
    return sorted((m for m in items or () if type(m.get("gbeg")) is int and type(m.get("gend")) is int and m["gend"] >= a and m["gbeg"] <= b),
                  key=lambda m: (m["gbeg"], m["num"] if type(m.get("num")) is int else 0, m["gend"]))   # (labels: the order of their G numbers)


def build(night, a, b, pieces, labels, tracks, source, file, place=None, video=None, less=()):
    """The object of metadata.json. pieces: extract.plan(). labels, tracks: markers of the timeline (the ground truth, what was
    detected). source: what names the night ({"night"} or {"dataset", "session", "url", "license", "citation"}). file: what it
    goes with. place: position(), when it was asked ({} or None in it: the night does not know). video: how a video shows the frames (shown()).
    less: what of the camera is left out."""
    s0 = pieces[0][0]
    camera = dict({"width": s0.w, "height": s0.h}, **dict(_settings(night, s0, less), fps=num(s0.fps or 25.0)))
    idx = night.look()
    T = _objects(tracks, a, b)
    here = {_track_id(t) for t in T}
    L = []
    for i, m in enumerate(_objects(labels, a, b)):
        o = m.get("origin") if isinstance(m.get("origin"), dict) else {}
        ids = [_track_id(o)] if o.get("kind") == "fmdt" else []
        ids += _keys(m, "links")
        away = _keys(m, "unlinks")
        L.append(dict({"index": i, "name": "G%s" % m.get("num"), "id": text(m.get("id")), "class": text(m.get("class")), "note": text(m.get("note")) or None}, **_object(m, a),
                      tracks=[x for x in dict.fromkeys(ids) if x in here and x not in away]))
    out = {"format": FORMAT, "version": VERSION, "made_utc": iso(dt.datetime.now(dt.timezone.utc).timestamp())[:19] + "Z", "file": file, "source": source,
           "frames": {"count": b - a + 1, "night_first": a, "night_last": b, "night_total": idx.total},
           "utc": Times(night, a, b, idx),
           "holes": [{"before": g - a, "seconds": round(sec, 3), "recording_started_again": bool(new)} for g, sec, new in night.holes(idx) if a < g <= b],
           "camera": camera, "segments": _segments(night, pieces, camera, less),
           "labels": L, "detections": [dict({"index": i, "name": "T%s" % t.get("tid"), "id": _track_id(t), "type": text(t.get("type")), "approximate": bool(t.get("approx"))}, **_object(t, a)) for i, t in enumerate(T)]}
    if video is not None:
        out["video"] = video
    if place is not None:
        out["position"] = place or None
    return out


def labels_of(night, a, b, labels, source, file):
    """The labels alone, of a passage or of a whole night: the same names and numbers as build(), each with the UTC time of its ends. The
    time of an end that is not in the night is null."""
    idx = night.look()
    utc = lambda g: iso(night.frame_utc(*night.locate(g, idx)[1:])) if 0 <= g < idx.total else None
    return {"format": "meteorlink-labels", "version": VERSION, "made_utc": iso(dt.datetime.now(dt.timezone.utc).timestamp())[:19] + "Z", "file": file, "source": source,
            "frames": {"count": b - a + 1, "night_first": a, "night_last": b, "night_total": idx.total},
            "labels": [dict({"index": i, "name": "G%s" % m.get("num"), "id": text(m.get("id")), "class": text(m.get("class")), "note": text(m.get("note")) or None, "first_utc": utc(m["gbeg"]),
                             "last_utc": None if m.get("end_absent") else utc(m["gend"])}, **_object(m, a)) for i, m in enumerate(_objects(labels, a, b))]}


def shown(s, crop, size, fps, drawn):
    """How a video shows the frames (video.settings(), video.plan()): a point (x, y) of the image of the camera is at
    ((x - crop.x) / scale, (y - crop.y) / scale) in it; its frame k is frame k of the passage."""
    levels = {"auto": True} if s["auto"] else {"black": s["black"], "white": s["white"]}
    return {"width": size[0], "height": size[1], "fps": round(fps * s["speed"], 3), "speed": s["speed"], "scale": s["scale"],
            "crop": dict(zip(("x", "y", "width", "height"), crop)), "display": dict({"gain": 1 << s["gain"], "curve": s["stretch"]}, **levels), "drawn": sorted(drawn)}


class Times:
    """The UTC time of each frame of a passage, one after the other: a whole night has millions, never held all at once."""

    def __init__(self, night, a, b, idx):
        self.night, self.a, self.b, self.idx = night, a, b, idx

    def __iter__(self):
        return (iso(self.night.frame_utc(*self.night.locate(g, self.idx)[1:])) for g in range(self.a, self.b + 1))


def dump(meta):
    """Its bytes: a line per object, so that it reads well and stays small."""
    one = lambda v: json.dumps(v, ensure_ascii=False, allow_nan=False).encode("utf-8")
    out = bytearray(b"{")
    for n, (k, v) in enumerate(meta.items()):
        out += (b"," if n else b"") + b"\n " + one(k) + b": "
        if isinstance(v, Times) or (isinstance(v, list) and v):
            for i, x in enumerate(v):
                out += (b",\n  " if i else b"[\n  ") + one(x)
            out += b"\n ]"
        else:
            out += one(v)
    out += b"\n}\n"
    return bytes(out)
