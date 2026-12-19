"""Replay of a night and ground truth: sources, frames, detections, labels made by hand, clips."""

import datetime as dt
import glob
import hashlib
import os
import re
import threading
import time

from meteorlink.review import groundtruth
from meteorlink.review import host
from meteorlink.review import layout
from meteorlink.review import overlay
from meteorlink.review import proposal
from meteorlink.review import replay
from meteorlink.review import rmsnight
from meteorlink.review import video

from meteorlink.core import DEMO, STATE_DIR, read_json, run
from meteorlink.review.frames import downscale, frame_to_hi_lo, png_gray8, to_display

NIGHTS = {}  # folder -> replay.Night
NIGHTS_LOCK = threading.Lock()
DET_CACHE = {}  # folder -> (time, detections)
DET_CACHE_MAX = 8
DET_LOCK = threading.Lock()  # one detections() pass at a time: concurrent requests wait for it, then use its result


def night_allowed(folder):
    rp = os.path.realpath(folder)
    roots = [os.path.realpath(r) for r, _ in host.host().night_roots()]
    if any(rp.startswith(r + os.sep) for r in roots):
        return os.path.isdir(rp)
    cur = host.host().running_night().get("out")  # a night started with a custom output folder: viewable too
    return bool(cur) and os.path.realpath(cur) == rp and os.path.isdir(rp)


def get_night(folder):
    if not night_allowed(folder):
        raise ValueError("folder not allowed: %s" % folder)
    with NIGHTS_LOCK:
        if folder not in NIGHTS:
            if len(NIGHTS) > 6:
                NIGHTS.clear()
            NIGHTS[folder] = rmsnight.night_of(folder)   # RMS: its FF files; videos: through ffmpeg; else ours
        return NIGHTS[folder]


def replay_sources(q):
    night = host.host().running_night()
    rec = []
    for root, kind in host.host().night_roots():
        for d in sorted(glob.glob(os.path.join(root, "*"))):
            if os.path.isdir(d):
                sm = replay.night_summary(d)
                if sm:
                    sm.update(labels=gt_count(gt_file(d)) if kind == "night" else 0)
                    sm.update(disk=os.path.basename(host.host().disk_of(d) or "") or None)
                    sm.update(kind=kind, name=os.path.basename(d), running=bool(night["running"]) and
                              os.path.realpath(d) == os.path.realpath(night.get("out") or ""))
                    rec.append(sm)
    rec.sort(key=lambda x: x.get("start") or 0, reverse=True)
    lib = DEMO.get("lib")   # the demo videos: only an application that has them
    return {"running": night.get("out") if night["running"] else None,
            "running_demo": bool(night.get("demo")), "nights": rec,
            "demo_videos": {"folder": lib.folder, "labels": gt_count(GT_DEMO_FILE), "videos": len(lib.summary()), "frames": lib.total} if lib else None}


def replay_info(q):
    folder = q.get("folder", [""])[0]
    n = get_night(folder)
    n.refresh(max_age=0)
    night = host.host().running_night()
    live = bool(night["running"]) and os.path.realpath(folder) == os.path.realpath(night.get("out") or "")
    # recomputed as soon as a tracks.txt (end of an FMDT run) or a clip appears
    paths = layout.Paths(folder)
    sig = (tuple(sorted((p, os.path.getsize(p)) for p in glob.glob(os.path.join(paths.runs, "*", "tracks.txt")))),
           # ... or trajectories have been read again from the frame logs (surfaces of the tracks)
           (len(paths.clip_files()), replay.UPGRADE["done"]),
           int(time.time() / 5) if live else 0,  # running night: tracks finish in the per-frame logs at any time
           getattr(n, "sig", None))   # a night of RMS: its FF and FTPdetectinfo files (rmsnight.py)
    c = DET_CACHE.get(folder)
    if not c or c[0] != sig:
        with DET_LOCK:
            c = DET_CACHE.get(folder)
            if not c or c[0][:2] != sig[:2] or c[0][2] < sig[2]:   # not already done by a request we waited for
                c = (sig, n.tracks() if isinstance(n, rmsnight.PiecesNight) else replay.detections(n, host.host().ext_margin()))
                DET_CACHE.pop(folder, None)
                while len(DET_CACHE) >= DET_CACHE_MAX:   # the oldest one goes (a whole night of tracks each)
                    DET_CACHE.pop(next(iter(DET_CACHE)))
                DET_CACHE[folder] = c
    det = c[1] if q.get("all", ["0"])[0] == "1" else [t for t in c[1] if t["type"] == "meteor"]
    exp, exp_note = [], None
    if host.host().is_demo_folder(folder):
        dm = [t for t in host.host().demo_tracks() if t["type"] == "meteor"]
        if not dm:
            exp_note = "no expected meteors: analyze the demo videos with the demo preset first"
        else:
            try:
                exp = replay.expected_demo(n, DEMO["fp"], dm, DEMO["lib"].total)
            except Exception as e:  # never break the replay for the blue markers
                exp_note = "expected meteors unavailable: %s: %s" % (type(e).__name__, e)
    seg0 = n.segs[0] if n.segs else None
    return {"kind": "night", "folder": folder, "name": os.path.basename(folder), "total": n.total,
            "fps": seg0.fps if seg0 else 25.0, "w": seg0.w if seg0 else 0, "h": seg0.h if seg0 else 0,
            "fmt": seg0.fmt if seg0 else None, "bands": n.bands(), "live": live, "detected": det, "expected": exp,
            "expected_note": exp_note, "demo": bool(exp) or host.host().is_demo_folder(folder),
            "detector": n.detector if isinstance(n, rmsnight.PiecesNight) else "FMDT"}   # what found the tracks (the page names it)


def display_png(hi, lo, meta, q):
    gain = max(0, min(4, int(q.get("gain", ["0"])[0])))
    img, stats = to_display(hi, lo, gain, float(q.get("black", ["0"])[0]), float(q.get("white", ["255"])[0]),
                            q.get("auto", ["1"])[0] == "1", q.get("stretch", ["linear"])[0])
    f = max(1, min(8, int(q.get("scale", ["2"])[0])))
    img, w, h = downscale(img, meta["w"], meta["h"], f)
    meta.update(stats, scale=f)
    return png_gray8(w, h, img), meta


def replay_frame(q):
    n = get_night(q.get("folder", [""])[0])
    g = int(q.get("g", ["0"])[0])
    if g < 0:  # newest frame (live follow)
        n.refresh(max_age=0.3)
        g = n.total - 1
    data, meta = n.frame(g)
    meta["total"] = n.total
    hi, lo = frame_to_hi_lo(data, meta["w"], meta["h"], meta["fmt"])
    return display_png(hi, lo, meta, q)


def replay_video(q, out=None):
    """A video (MP4) of frames a..b of a recorded night as the page shows them (video.py). out None: what it would be
    ({first, last, frames, width, height, codec}), without making it. ValueError: what cannot be made, said."""
    folder = q.get("folder", [""])[0]
    codec = video.available()
    if not codec:
        raise video.VideoError("no video on this machine: ffmpeg is not installed")
    try:
        a, b = int(q.get("a", [""])[0]), int(q.get("b", [""])[0])
    except ValueError:
        raise video.VideoError("bad parameter")
    n = get_night(folder)
    n.refresh(max_age=5)
    s = video.settings(q)
    ov = overlay.parse((q.get("ov") or [""])[0])
    if ov and not overlay.available():
        raise video.VideoError("no overlay on this machine: numpy is not installed")
    a0, b0, vw, vh, _ = video.plan(n, a, b, s)
    if out is None:
        return {"first": a0, "last": b0, "frames": b0 - a0 + 1, "width": vw, "height": vh, "codec": codec, "max_frames": video.MAX_FRAMES}
    u0 = n.frame(a0)[1].get("utc")
    name = os.path.basename(os.path.normpath(folder))
    about = {"title": "Night %s: frames %d to %d" % (name, a0 + 1, b0 + 1),
             "comment": "First frame %s UTC. Shown as the dashboard showed it (8 bits, display settings), not the data."
                        % video.utc_text(u0)}
    objs = []
    if ov & {"gt", "fmdt"}:   # the labels of the night and its tracks, as the page draws them
        labels = GtContext({"folder": folder}).markers() if "gt" in ov else []
        tracks = replay_info({"folder": [folder], "all": ["1"]})["detected"] if "fmdt" in ov else []
        objs = overlay.objects(labels, tracks, ov)
    info = video.make(n, a0, b0, s, out, about, objs=objs, show_time="time" in ov)
    info["name"] = "night_%s_%d-%d.mp4" % (re.sub(r"[^\w.-]", "_", name, flags=re.ASCII), a0 + 1, b0 + 1)   # ASCII: a header
    return info


def demo_frame(q):
    g = int(q.get("g", ["0"])[0])
    data, meta = DEMO["lib"].frame(g)
    gain = max(0, min(4, int(q.get("gain", ["0"])[0])))
    img, stats = to_display(data, None, gain, float(q.get("black", ["0"])[0]), float(q.get("white", ["255"])[0]),
                            q.get("auto", ["1"])[0] == "1", q.get("stretch", ["linear"])[0])
    f = max(1, min(8, int(q.get("scale", ["2"])[0])))
    img, w, h = downscale(img, meta["w"], meta["h"], f)
    meta.update(stats, scale=f)
    return png_gray8(w, h, img), meta


GT_DIR = os.path.join(STATE_DIR, "ground_truth")
GT_DEMO_FILE = os.path.join(GT_DIR, "demo_videos.json")
GT_PASSES = {}  # demo night folder -> (signature, emulator loop positions)


def gt_count(path):
    j = read_json(path, {})
    return len(j.get("entries", [])) if isinstance(j, dict) else 0


def gt_file(folder):
    """Ground truth file used for a night folder (a demo night uses the ground truth of the demo videos)."""
    return GT_DEMO_FILE if host.host().is_demo_folder(folder) else layout.Paths(folder).gt_file


class GtContext:
    """Ground truth of one replay source, seen in the frames of its timeline (global frame g).
    kind 'night': a real night, its own file. 'videos': the demo videos. 'demo night': the ground truth of the demo
    videos, shown at every pass of the emulator loop."""

    def __init__(self, a):
        get = lambda k: (a.get(k)[0] if isinstance(a.get(k), list) else a.get(k)) or ""
        self.folder = get("folder")
        if get("src") == "demo":
            self.kind, self.night = "videos", None
        else:
            self.night = get_night(self.folder)
            self.night.refresh(max_age=0)
            self.kind = "demo night" if host.host().is_demo_folder(self.folder) else "night"
        if self.kind == "night":
            name = os.path.basename(os.path.normpath(self.folder))
            self.store = groundtruth.store(layout.Paths(self.folder).gt_file,
                                           os.path.join(GT_DIR, "night_%s.json" % name),
                                           {"scope": "night", "night": name, "folder": self.folder})
            self.total = self.night.total
        else:
            self.store = groundtruth.store(GT_DEMO_FILE, None, {"scope": "videos", "folder": DEMO["lib"].folder})
            self.lib = DEMO["lib"]
            self.lib.refresh()
            self.total = self.lib.total if self.kind == "videos" else self.night.total
        if self.kind == "demo night":
            sig = (self.night.total, len(self.night.launches()))
            c = GT_PASSES.get(self.folder)
            if not c or c[0] != sig:
                c = GT_PASSES[self.folder] = (sig, replay.demo_passes(self.night, DEMO["fp"]))
            self.passes = c[1]

    def size(self):
        if self.kind == "videos":
            v = self.lib.videos[0] if self.lib.videos else None
            return (v["w"], v["h"]) if v else (0, 0)
        s = self.night.segs[0] if self.night.segs else None
        return (s.w, s.h) if s else (0, 0)

    # --- stored entry -> markers of the timeline ------------------------------------------------------------------ #
    def _night_g(self, seg, k, utc):
        return self.night.label_g(seg, k, utc)

    def markers(self):
        """Labels as timeline markers. The number shown to the user (G1, G2, ...) follows the time: it is the rank of
        the label by its first frame (position in the demo videos for the shared demo labels, so that an object keeps
        its number from one demo night to the next); the order of creation separates objects that start together.
        The stored id never changes: it is what the history, the undo and the links rely on."""
        out, when = [], {}
        self.absent = 0   # labels whose frames are not in the folder: kept in the file, not shown
        for e in self.store.load():
            base = {k: e.get(k) for k in ("id", "num", "class", "note", "origin", "fmdt", "links", "unlinks", "xbeg", "ybeg", "xend", "yend",
                                           "modified_utc", "author", "created_by")}
            if self.kind == "night":
                gb = self._night_g(e.get("seg_beg"), e.get("k_beg", -1), e.get("utc_beg"))
                ge = self._night_g(e.get("seg_end"), e.get("k_end", -1), e.get("utc_end"))
                if gb is None:
                    self.absent += 1
                    continue
                when[e["id"]] = (gb, e.get("num") or 0)
                out.append(dict(base, gbeg=gb, gend=max(gb, ge if ge is not None else gb), utc=e.get("utc_beg")))
                continue
            v = next((v for v in self.lib.videos if v["name"] == e.get("video")), None)
            if not v:
                continue  # label of a video that is not in the demo folder any more: kept in the file
            d, dur = v["start"] + e["fbeg"], max(0, e["fend"] - e["fbeg"])
            utc = v["utc"] + e["fbeg"] / host.host().demo_fps if v["utc"] else None
            when[e["id"]] = (d, e.get("num") or 0)
            if self.kind == "videos":
                out.append(dict(base, gbeg=d, gend=d + dur, video=v["name"], utc=utc))
            else:
                for g in replay.demo_frame_to_g(self.night, self.passes, d, self.lib.total):
                    out.append(dict(base, gbeg=g, gend=min(self.total - 1, g + dur), video=v["name"]))
        rank = {i: n + 1 for n, i in enumerate(sorted(when, key=when.get))}
        for m in out:
            m["num"] = rank[m["id"]]
        return sorted(out, key=lambda m: m["gbeg"])

    # --- frames of the timeline -> what is stored ----------------------------------------------------------------- #
    def native(self, gbeg, gend):
        if self.kind == "night":
            out = {}
            for tag, g in (("beg", gbeg), ("end", gend)):
                _, s, k = self.night.locate(g)
                utc = self.night.frame_utc(s, k)
                out.update({"seg_" + tag: os.path.basename(s.path), "k_" + tag: k, "utc_" + tag: round(utc, 6),
                            "time_" + tag: dt.datetime.fromtimestamp(utc, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                            "frame_" + tag: g})
            return out
        d = gbeg
        if self.kind == "demo night":
            d = replay.demo_frame_of(self.night, self.passes, gbeg, self.lib.total)
            if d is None:
                raise ValueError("this frame does not come from the demo videos")
        v, k = self.lib.locate(d)
        return {"video": v["name"], "fbeg": k, "fend": min(v["frames"] - 1, k + (gend - gbeg))}


def gt_list(a):
    c = GtContext(a)
    w, h = c.size()
    entries = c.markers()
    return {"kind": c.kind, "entries": entries, "absent": getattr(c, "absent", 0), "file": c.store.path, "backup": c.store.backup,
            "history": c.store.history, "classes": groundtruth.CLASSES, "can_undo": c.store.can_undo(),
            "can_redo": c.store.can_redo(),
            "shared": c.kind != "night", "w": w, "h": h}


GT_LINK_RE = re.compile(r"^[nv]:[A-Za-z0-9_.:\- ]{1,200}$")


def gt_save(p):
    c = GtContext(p)
    e = p.get("entry") or {}
    if e.get("class") not in groundtruth.CLASSES:
        return 400, {"error": "class must be one of: %s" % ", ".join(groundtruth.CLASSES)}
    try:
        gb, ge = int(e["gbeg"]), int(e["gend"])
    except (KeyError, TypeError, ValueError):
        return 400, {"error": "gbeg and gend (frames of the timeline) are required"}
    if not 0 <= gb <= ge < c.total:
        return 400, {"error": "frames out of the timeline: %d-%d (0-%d)" % (gb, ge, c.total - 1)}
    w, h = c.size()
    rec = {"class": e["class"], "note": str(e.get("note") or "")[:500]}
    for k, lim in (("xbeg", w), ("ybeg", h), ("xend", w), ("yend", h)):
        v = e.get(k)
        if v is not None:
            try:
                v = round(max(0.0, min(float(lim), float(v))), 1)
            except (TypeError, ValueError):
                return 400, {"error": "bad %s" % k}
        rec[k] = v
    try:
        rec.update(c.native(gb, ge))
    except ValueError as ex:
        return 400, {"error": str(ex)}
    for k in ("links", "unlinks"):  # FMDT tracks tied to (or kept away from) this object by hand: "n:launch:run:tid", "v:video:tid"
        v = e.get(k)
        if v is None:
            continue
        if not (isinstance(v, list) and len(v) <= 500 and all(isinstance(x, str) and GT_LINK_RE.match(x) for x in v)):
            return 400, {"error": "bad %s" % k}
        rec[k] = sorted(set(v))
    old = c.store.get(e["id"]) if e.get("id") else None
    if e.get("id") and not old:
        return 404, {"error": "this ground truth entry does not exist any more"}
    if old:  # where it comes from never changes
        rec.update(id=old["id"], origin=old.get("origin"), fmdt=old.get("fmdt"))
        for k in ("links", "unlinks"):
            rec.setdefault(k, old.get(k) or [])
    else:
        o = e.get("origin") if isinstance(e.get("origin"), dict) else {}
        rec["origin"] = {k: o[k] for k in ("kind", "launch", "run", "tid", "night") if o.get(k) is not None} or {"kind": "manual"}
        f = e.get("fmdt") if isinstance(e.get("fmdt"), dict) else None
        if f:  # what FMDT said, kept as it was when the label was made
            rec["fmdt"] = {k: f.get(k) for k in ("type", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend")}
    saved = c.store.put(rec, p.get("author"))   # author: set by the HTTP handler (the operator's name), never taken as sent
    return 200, {"ok": True, "id": saved["id"], "seq": c.store.last_seq, "gt": gt_list(p)}


def gt_delete(p):
    c = GtContext(p)
    try:
        c.store.delete(str(p.get("id") or ""), p.get("author"))
    except KeyError as ex:
        return 404, {"error": str(ex.args[0])}
    return 200, {"ok": True, "seq": c.store.last_seq, "gt": gt_list(p)}


def _gt_step(p, redo):
    """Undo / redo one change. seq (optional): the change the page means, refused if it is not the next one."""
    c = GtContext(p)
    seq = p.get("seq")
    try:
        r = (c.store.redo if redo else c.store.undo)(int(seq) if seq is not None else None, p.get("author"))
    except (TypeError, ValueError):
        return 400, {"error": "bad seq"}
    except KeyError as ex:
        return 400, {"error": str(ex.args[0])}
    e = (r.get("after") if redo else r.get("before")) or {}   # the entry as it is now (none: it is gone)
    return 200, {"ok": True, "redone" if redo else "undone": r.get("action"), "seq": r.get("seq"), "id": e.get("id"),
                 "gt": gt_list(p)}


def gt_undo(p):
    return _gt_step(p, False)


def gt_redo(p):
    return _gt_step(p, True)


def gt_proposal(p):
    """The differences between a file of labels sent by the page (p["file"]: the labels of a visitor of MeteorLink
    Catalog, or a ground truth of another machine) and the ground truth of this night. Writes nothing: the operator
    accepts what they choose through /api/gt/save, one object at a time."""
    c = GtContext(p)
    if c.kind != "night":
        return 400, {"error": "a proposal is compared with the ground truth of a recorded night, not of the demo videos"}
    try:
        return 200, proposal.proposal(p.get("file"), c.night, c.markers(), c.size())
    except proposal.ProposalError as ex:
        return 400, {"error": str(ex)}


def gt_export(q):
    """Ground truth as an fmdt-check / fmdt-visu --gt-path file. A night: frames of the night timeline (0 = first
    stored frame). The demo videos: one video (frames of that video)."""
    c = GtContext(q)
    video = q.get("video", [""])[0]
    if c.kind == "videos":
        if not video:
            raise ValueError("video=<file name> is required for the demo videos")
        objs = [dict(e, fbeg=e["fbeg"], fend=e["fend"]) for e in c.store.load() if e.get("video") == video]
        name = os.path.splitext(video)[0] + "_gt.txt"
    else:
        objs = [dict(m, fbeg=m["gbeg"], fend=m["gend"]) for m in c.markers()]
        name = "%s_gt.txt" % os.path.basename(os.path.normpath(c.folder))
    return groundtruth.fmdt_lines(objs), name


CLIP_LOCK = threading.Lock()


def web_clip(path):
    """Browser-playable copy of a meteor clip. FMDT writes H.264 4:4:4 (yuv444p), which browsers do not decode:
    re-encode once to H.264 4:2:0, cached in STATE_DIR/clip_cache (the original is left untouched)."""
    st = os.stat(path)
    if time.time() - st.st_mtime < 2:
        raise RuntimeError("clip still being written, try again in a few seconds")
    cache = os.path.join(STATE_DIR, "clip_cache")
    os.makedirs(cache, exist_ok=True)
    key = hashlib.sha1(("%s|%d|%d" % (path, st.st_size, int(st.st_mtime))).encode()).hexdigest()[:20]
    out = os.path.join(cache, key + ".mp4")
    with CLIP_LOCK:
        if os.path.exists(out):
            return out
        files = sorted(glob.glob(os.path.join(cache, "*.mp4")), key=os.path.getmtime)
        for old in files[:-400]:  # keep the cache small
            try:
                os.remove(old)
            except OSError:
                pass
        tmp = out[:-4] + ".tmp.mp4"
        rc, msg = run(["ffmpeg", "-v", "error", "-y", "-i", path, "-an", "-c:v", "libx264", "-preset", "veryfast",
                       "-crf", "16", "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
                       "-movflags", "+faststart", "-threads", "2", tmp], timeout=60)
        if rc != 0:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise RuntimeError("ffmpeg failed: " + msg.strip()[-300:])
        os.replace(tmp, out)
    return out


def clip_allowed(path):
    rp = os.path.realpath(path)
    roots = [os.path.realpath(r) for r, _ in host.host().night_roots()]
    night = host.host().running_night()
    if night.get("out"):
        roots.append(os.path.realpath(night["out"]))
    return rp.endswith(".mp4") and any(rp.startswith(r + os.sep) for r in roots) and os.path.isfile(rp)
