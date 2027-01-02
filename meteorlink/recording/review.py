"""Replay of a night and ground truth: sources, frames, detections, labels made by hand, clips."""

import bisect
import contextlib
import datetime as dt
import glob
import hashlib
import os
import re
import threading
import time

from meteorlink.recording import clips
from meteorlink.recording import encode
from meteorlink.recording import extract
from meteorlink.recording import groundtruth
from meteorlink.recording import host
from meteorlink.recording import layout
from meteorlink.recording import metadata
from meteorlink.recording import overlay
from meteorlink.recording import proposal
from meteorlink.recording import replay
from meteorlink.recording import rmsnight
from meteorlink.recording import segz
from meteorlink.recording import video
from meteorlink.recording import vidseg

from meteorlink.core import STATE_DIR, read_json, run
from meteorlink.recording.frames import PACKS, display_image, ms_since

NIGHTS = {}  # folder -> replay.Night
NIGHTS_LOCK = threading.Lock()
DET_CACHE = {}  # folder -> (signature, detections, Followed or None)
DET_CACHE_MAX = 8
DET_LOCK = threading.Lock()  # one detections() pass at a time: concurrent requests wait for it, then use its result
GONE_MAX = 5000   # the tracks that left a list are remembered this far back
LOG_MAX = 5000    # ... and those that came or changed (a page further behind is answered by looking at every track)


class Followed:
    """The detections of a night as a page follows them: each track has a number (uid), kept as long as its name
    (launch, run, track, type) is in the list, and the revision of the list at which it came or last changed. A page
    that says which revision it has is sent what changed since, not the whole list: during a night the list is asked
    every 5 s by every screen, and it grows (870 kB after one hour on a Raspberry Pi 5, 13 kB more each minute).
    update() is called under DET_LOCK; what the requests read (`now`) is replaced as a whole, never changed.

    A track given again as the same object is taken as unchanged, and so is the list: who gives them never changes one
    it gave (replay.Listing). The objects that are new are then the only tracks looked at, a few at each request of a
    night; a list made of new objects only (a test, the simulator) is compared track by track, with the same result."""

    def __init__(self):
        self.gen = os.urandom(4).hex()   # of this list in this server: a page that holds another one gets everything
        self.rev, self.next, self.known, self.gone, self.gone_from = 0, 1, {}, [], 0
        self.given = None    # the list given the last time (the object)
        self.names = None    # id of each track kept -> its name; None: not usable (a name or an object given twice)
        self.keys, self.tracks, self.uids, self.revs = [], [], [], []   # the list, sorted by (first frame, uid)
        self.log, self.log_from = [], 0   # (revision, uid, first frame) of each track that came or changed, from this revision on
        # revision, tracks, uids, revisions, keys, gone, from, log, from, gen
        self.now = (0, [], [], [], [], (), 0, (), 0, self.gen)

    @staticmethod
    def base(t):
        return (t.get("launch"), t.get("run"), t.get("tid"), t.get("type"), t.get("video"))

    def update(self, tracks):
        """The list just computed (sorted by first frame). Gives the list to keep: the same tracks, sorted by first
        frame then by uid (what a page that merges can redo); the list given before when nothing changed."""
        if tracks is self.given:
            return self.now[1]
        ids = list(map(id, tracks))
        at = dict(zip(ids, range(len(ids))))   # id of a track -> its place in the list
        if self.names is None or len(at) != len(ids):
            return self._whole(tracks)
        came, left = at.keys() - self.names.keys(), self.names.keys() - at.keys()
        if len(came) > 32 and len(came) * 2 > len(ids):
            return self._whole(tracks)   # mostly new objects: nothing to gain
        named = {}   # name -> track, for the objects that are new, in the order of the list
        for i in sorted(came, key=at.__getitem__):
            name = self.base(tracks[at[i]]) + (1,)
            old = self.known.get(name)
            if name in named or (old and id(old[2]) not in left):
                return self._whole(tracks)   # a name given twice (it should not be)
            named[name] = tracks[at[i]]
        rev, changed = self.rev + 1, []
        try:
            gone = sorted((rev, self.known[self.names[i]][0]) for i in left if self.names[i] not in named)
            for i in left:
                name = self.names.pop(i)
                if name not in named:
                    self._take(self.known.pop(name))
            for name, t in named.items():
                old = self.known.get(name)
                if old and old[2] == t:   # another object that says the same: it is the one kept from now on
                    self.tracks[self._at(old)] = t
                    self.known[name] = (old[0], old[1], t)
                    self.names[id(t)] = name
                    continue
                if old:
                    self._take(old)
                row = self.known[name] = (old[0] if old else self.next, rev, t)
                self.next += not old
                self.names[id(t)] = name
                self._put(row)
                changed.append((rev, row[0], t["gbeg"]))
        except Exception:   # a track was changed after it was given (it never should): another list, sent whole to every page
            new = Followed()
            new._whole(tracks)
            self.__dict__.update(new.__dict__)   # (`now` says of which list it is: a request reads one or the other)
            return self.now[1]
        self.given = tracks
        if changed or gone:
            self._publish(rev, sorted(changed), gone)
        return self.now[1]

    def _at(self, row):
        i = bisect.bisect_left(self.keys, (row[2]["gbeg"], row[0]))
        if self.uids[i] != row[0]:
            raise LookupError(row[0])
        return i

    def _take(self, row):
        i = self._at(row)
        del self.keys[i], self.tracks[i], self.uids[i], self.revs[i]

    def _put(self, row):
        key = (row[2]["gbeg"], row[0])
        i = bisect.bisect_left(self.keys, key)
        self.keys.insert(i, key)
        self.tracks.insert(i, row[2])
        self.uids.insert(i, row[0])
        self.revs.insert(i, row[1])

    def _whole(self, tracks):
        """update(), every track compared with the one of the same name."""
        rev, seen, known, changed = self.rev + 1, {}, {}, []
        for t in tracks:
            base = self.base(t)
            seen[base] = k = seen.get(base, 0) + 1   # a name given twice (it should not be): told apart by their order
            name, old = base + (k,), self.known.get(base + (k,))
            if old and old[2] == t:
                known[name] = old if old[2] is t else (old[0], old[1], t)   # the object given is the one kept from now on
            else:
                known[name] = (old[0] if old else self.next, rev, t)
                self.next += not old
                changed.append((rev, known[name][0], t["gbeg"]))
        gone = sorted((rev, old[0]) for name, old in self.known.items() if name not in known)
        self.given, self.known = tracks, known
        rows = sorted(known.values(), key=lambda r: (r[2]["gbeg"], r[0]))
        self.keys, self.tracks = [(r[2]["gbeg"], r[0]) for r in rows], [r[2] for r in rows]
        self.uids, self.revs = [r[0] for r in rows], [r[1] for r in rows]
        once = max(seen.values(), default=1) == 1 and len(set(map(id, self.tracks))) == len(rows)
        self.names = {id(r[2]): name for name, r in known.items()} if once else None
        if changed or gone:
            self._publish(rev, sorted(changed), gone)
        return self.now[1]

    def _publish(self, rev, changed, gone):
        self.rev = rev
        self.gone.extend(gone)
        if len(self.gone) > GONE_MAX:
            self.gone_from = self.gone[-GONE_MAX - 1][0]   # a page older than that cannot be told all that left
            del self.gone[:-GONE_MAX]
        self.log.extend(changed)
        if len(self.log) > LOG_MAX:
            self.log_from = self.log[-LOG_MAX - 1][0]   # what changed before is found by looking at every track
            del self.log[:-LOG_MAX]
        self.now = (rev, list(self.tracks), list(self.uids), list(self.revs), list(self.keys), tuple(self.gone), self.gone_from,
                    tuple(self.log), self.log_from, self.gen)

    def answer(self, since, every, scan=False):
        """What to send to a page: {"stamp", "detected", "uids"}, with "delta" and "gone" when `since` (the stamp of
        the answer the page holds) allows to send only what changed. every: all the tracks, else the meteors only.
        scan: look at every track to find those that changed (what is done for a page that is far behind)."""
        rev, tracks, uids, revs, keys, gone, gone_from, log, log_from, mine = self.now
        out = {"stamp": "%s.%d.%d" % (mine, rev, 1 if every else 0)}
        gen, _, rest = (since or "").partition(".")
        had, _, kind = rest.partition(".")
        ours = gen == mine and kind == out["stamp"][-1] and had.isascii() and had.isdigit() and len(had) < 12
        base = int(had) if ours else -1
        if not gone_from <= base <= rev:
            base = -1   # nothing usable held by the page: everything
        if base < log_from or scan:
            rows = [i for i, r in enumerate(revs) if r > base]
        else:   # the last lines of the log: what changed since, the tracks that are still there found by their key
            rows = set()
            for k in range(len(log) - 1, bisect.bisect_right(log, (base, float("inf"))) - 1, -1):
                i = bisect.bisect_left(keys, (log[k][2], log[k][1]))
                if i < len(keys) and uids[i] == log[k][1]:
                    rows.add(i)
            rows = sorted(rows)
        if not every:
            rows = [i for i in rows if tracks[i]["type"] == "meteor"]
        out.update(detected=[tracks[i] for i in rows], uids=[uids[i] for i in rows])
        if base >= 0:
            out.update(delta=True, gone=[u for _, u in gone[bisect.bisect_right(gone, (base, float("inf"))):]])
        return out


# What a request that follows a night asks of its index: looked at again now (it is older than this), which
# Night.refresh does without reading the whole night again when nothing was added to its folders. max_age=0 would read
# every session file and ask the size of every segment at each request: 30 ms for a night of 350 segments.
LOOK_S = 0.2
ALLOWED_S = 2   # a folder found allowed is not checked again for this long
ALLOWED = {}    # folder -> when the check that found it allowed started (time.monotonic)
REFUSED = {}    # folder -> when the last check that refused it started: a yes of a check started before is not kept
ALLOWED_LOCK = threading.Lock()
CHECKING = set()   # the folders whose check is being made again in the background


def night_allowed(folder):
    """Whether the pages may read this folder: it is in a folder of the nights the host gives, or it is the folder of a
    night being recorded. The live view asks it for each image, up to 30 times a second, and the answer costs a walk
    through the folders of the nights and their disks (3 ms on a Raspberry Pi 5, and 30 ms of waiting when the disks
    are asked again: lsblk): a yes is kept ALLOWED_S seconds after the check that gave it started, never longer. A no
    is never kept. A page that keeps asking does not wait for the check: in the second half of that time the check
    is made again in the background, and its answer replaces the yes that was about to end (a no takes it away)."""
    now = time.monotonic()
    age = now - ALLOWED.get(folder, -1e9)
    if age < ALLOWED_S:
        if age > ALLOWED_S / 2:
            _check_again(folder)
        return True
    return _checked(folder, now)


def _checked(folder, started):
    """The check, and what is kept of it: the answer of the check that started last. A slow check that ends on a
    yes after a later one said no gives its yes to its own request only."""
    ok = _night_allowed(folder)
    with ALLOWED_LOCK:
        if ok:
            if len(ALLOWED) > 64:
                ALLOWED.clear()
            if max(ALLOWED.get(folder, -1e9), REFUSED.get(folder, -1e9)) < started:
                ALLOWED[folder] = started
        else:
            if len(REFUSED) > 64:
                REFUSED.clear()
            REFUSED[folder] = max(started, REFUSED.get(folder, started))
            if ALLOWED.get(folder, started) < started:   # the yes of a check made before this one
                del ALLOWED[folder]
    return ok


def _check_again(folder):
    with ALLOWED_LOCK:
        if folder in CHECKING:
            return
        CHECKING.add(folder)

    def again():
        try:
            _checked(folder, time.monotonic())
        except Exception:   # the yes ends at its time, and the request that comes then says what went wrong
            pass
        finally:
            with ALLOWED_LOCK:
                CHECKING.discard(folder)
    try:
        threading.Thread(target=again, daemon=True, name="night-allowed").start()
    except RuntimeError:   # no thread to be had now: the yes ends at its time, the next request checks
        with ALLOWED_LOCK:
            CHECKING.discard(folder)


def _night_allowed(folder):
    rp = os.path.realpath(folder)
    roots = [os.path.realpath(r) for r, _ in host.host().night_roots()]
    if any(rp.startswith(r + os.sep) for r in roots):
        return os.path.isdir(rp)
    cur = running_outs(host.host().running_night())   # a night started with a custom output folder: viewable too
    return any(os.path.realpath(c) == rp for c in cur) and os.path.isdir(rp)


def get_night(folder):
    if not night_allowed(folder):
        raise ValueError("folder not allowed: %s" % folder)
    with NIGHTS_LOCK:
        if folder not in NIGHTS:
            if len(NIGHTS) > 6:
                NIGHTS.clear()
            NIGHTS[folder] = rmsnight.night_of(folder)   # RMS: its FF files; videos: through ffmpeg; else ours
        return NIGHTS[folder]


SUMMARY = {}        # folder of a recording -> (signature, when made, its summary): the nights not being recorded
SUMMARY_LOCK = threading.Lock()
SUMMARY_S = 300     # a summary kept is made again after this long whatever its folders say (a segment copied in place)
SUMMARY_RACY_S = 3  # ... and is not kept while one of its folders changed less than this long ago


def _summary_sig(d):
    """What tells that the summary of a recording may have changed, without listing its segments: the dates of its
    folders of segments, of session files and of clips (a file that comes or goes changes them), and its ground truth
    file. (the signature, the newest of these dates in seconds)."""
    p = layout.Paths(d)
    sig, newest = [], 0
    for path in (p.recording, p.acquisition, p.clips, p.gt_file):
        try:
            st = os.stat(path)
            sig.append((st.st_mtime_ns, st.st_size if path == p.gt_file else 0))
            newest = max(newest, st.st_mtime_ns)
        except OSError:
            sig.append(None)
    return tuple(sig), newest / 1e9


def night_summary(d, running=False):
    """replay.night_summary(d) with its labels, or None for a folder without segment. Listing and measuring the
    segments of every night for every request would cost more with each night recorded: the summary of a night that
    is not being recorded is kept while the dates of its folders stay the same, and for SUMMARY_S at most."""
    def make():
        sm = replay.night_summary(d)
        if sm:
            sm.update(labels=gt_count(gt_file(d)))
        return sm
    if running:
        return make()
    sig, newest = _summary_sig(d)
    now, wall = time.monotonic(), time.time()
    with SUMMARY_LOCK:
        c = SUMMARY.get(d)
    if c and c[0] == sig and 0 <= now - c[1] < SUMMARY_S:
        return dict(c[2]) if c[2] else None
    sm = make()
    if abs(wall - newest) > SUMMARY_RACY_S and _summary_sig(d)[0] == sig:   # nothing came while it was made
        with SUMMARY_LOCK:
            SUMMARY[d] = (sig, now, dict(sm) if sm else None)
    return sm


REAL = {}   # folder of a recording -> (when asked, its real path, the name of its disk)


def _where(d):
    """(os.path.realpath(d), the name of the external disk that holds d or None), asked again after SUMMARY_S: each
    reads every part of the path, for every night listed."""
    now = time.monotonic()
    c = REAL.get(d)
    if c is None or not 0 <= now - c[0] < SUMMARY_S:
        c = REAL[d] = (now, os.path.realpath(d), os.path.basename(host.host().disk_of(d) or "") or None)
    return c[1:]


def _real(d):
    return _where(d)[0]


def replay_sources(q):
    night = host.host().running_night()
    rec = []
    running = {os.path.realpath(o) for o in running_outs(night)}
    listed = set()
    def add(d, top, kind, name):
        listed.add(d)
        live = bool(running) and _real(d) in running
        sm = night_summary(d, live)
        if sm:
            sm.update(disk=_where(d)[1])
            sm.update(kind=kind, name=name, night=os.path.basename(top),
                      camera_folder=os.path.basename(d) if d != top else None,
                      running=live)
            rec.append(sm)
        return sm

    for root, kind in host.host().night_roots():
        for top in sorted(glob.glob(os.path.join(glob.escape(root), "*"))):
            if not os.path.isdir(top):
                continue
            for d in layout.recordings_of(top):   # a night of layout 3: a source per camera
                add(d, top, kind, layout.label(d))
    outs = running_outs(night)
    seen = {_real(x["folder"]) for x in rec} if outs else set()
    for o in outs:   # a night started with a custom output folder, outside the folders of the nights: listed too
        if os.path.realpath(o) not in seen and os.path.isdir(o) and not add(o, o, "custom", o):
            rec.append({"folder": o, "kind": "custom", "name": o, "night": os.path.basename(o), "camera_folder": None,
                        "running": True, "segments": 0, "gb": 0, "clips": 0, "clips_dir": layout.Paths(o).clips, "labels": 0,
                        "start": time.time(), "end": time.time()})   # no segment yet
    with SUMMARY_LOCK:   # the summaries of the folders that are no longer listed are not kept
        for kept in (SUMMARY, REAL):
            for d in [d for d in list(kept) if d not in listed]:
                del kept[d]
    rec.sort(key=lambda x: (x.get("start") or 0, x["name"]), reverse=True)
    return {"running": outs[0] if outs else None, "running_all": outs, "nights": rec}


def running_outs(night):
    """The folders being recorded now: host.running_night() gives {running, out} for one night, or {running, outs}."""
    if not night.get("running"):
        return []
    return [o for o in (night.get("outs") or [night.get("out")]) if o]


def ext_margin(folder):
    """Frames kept around a meteor in its clip: the FMDT preset of the night (config/fmdt_preset.json), else what the
    application says."""
    m = (read_json(os.path.join(layout.Paths(folder).config, "fmdt_preset.json"), {}) or {}).get("ext_margin")
    return int(m) if isinstance(m, (int, float)) else host.host().ext_margin()


def simulated(folder, night=None):
    """The night was recorded with a simulated camera (the demo driver, the pylon emulator): its session files say so.
    night: the night of this folder, just refreshed: its session files were listed and read then, they are not again."""
    files = getattr(night, "session_files", None)
    if files is None:
        files = dict.fromkeys(layout.Paths(folder).sessions())
    said = lambda j: bool(j.get("simulated")) if isinstance(j, dict) else False
    return any(said(files[s] if files[s] is not None else read_json(s, {})) for s in sorted(files)[-3:])


def _gens(a):
    """The states of the night a page read its frame numbers in (replay.Index.gen), as it names them in "gen": one,
    or several (the one of the timeline, the one of the labels)."""
    v = a.get("gen")
    return [x for x in (v if isinstance(v, list) else [v]) if x not in (None, "")]


def replay_info(q):
    """The timeline of a night, its frames and what was detected in it, all of one state of the night: "gen" names
    that state (the numbers of its frames). A page that sends back the "gen" it holds is told with "moved" when
    frames changed their numbers since (segments came before others or went away): what it holds of before is then
    not of this timeline."""
    folder = q.get("folder", [""])[0]
    n = get_night(folder)
    idx = n.look(max_age=LOOK_S)
    night = host.host().running_night()   # every camera that records: each of its folders is live
    live = os.path.realpath(folder) in {os.path.realpath(o) for o in running_outs(night)}
    # The folder of the runs and the one of the clips are listed once for the whole request: what tells that the list
    # is to be made again and what makes it see the same files.
    paths = layout.Paths(folder).looked()
    # recomputed as soon as a tracks.txt (end of an FMDT run) or a clip appears
    signature = lambda: (tuple(paths.tracks_files()),
                         # ... or trajectories have been read again from the frame logs (surfaces of the tracks),
                         # or frames changed their numbers (the tracks are placed again)
                         (len(paths.clip_files()), replay.UPGRADE["done"], idx.epoch),
                         int(time.time() / 5) if live else 0,  # running night: tracks finish in the per-frame logs at any time
                         getattr(n, "sig", None))   # a night of RMS: its FF and FTPdetectinfo files (rmsnight.py)
    c = DET_CACHE.get(folder)   # (before the folders are listed: the list kept is then never newer than what this request saw)
    sig = signature()
    if not c or c[0] != sig:
        with DET_LOCK:
            had, c = c, DET_CACHE.get(folder)
            if c is not had or n.idx.epoch != idx.epoch:   # another request made the list meanwhile, maybe with files that came after this one listed
                paths = layout.Paths(folder).looked()
                idx = n.idx   # (the newest state: the one that request placed the tracks on, or a newer one)
                sig = signature()
            if not c or c[0][:2] != sig[:2] or c[0][2] < sig[2]:   # not already done by that request
                if isinstance(n, rmsnight.PiecesNight):   # read once, never running: always sent whole
                    c = (sig, n.tracks(), None)
                else:
                    fol = c[2] if c and c[2] else Followed()
                    c = (sig, fol.update(replay.detections(n, ext_margin(folder), shared=True, paths=paths, idx=idx)), fol)
                DET_CACHE.pop(folder, None)
                while len(DET_CACHE) >= DET_CACHE_MAX:   # the oldest one goes (a whole night of tracks each)
                    DET_CACHE.pop(next(iter(DET_CACHE)))
                DET_CACHE[folder] = c
    every = q.get("all", ["0"])[0] == "1"
    if c[2] and "since" in q:   # a page that follows the list (even with nothing yet): only what changed, when it can be
        det = c[2].answer(q["since"][0], every)
    else:
        det = {"detected": c[1] if every else [t for t in c[1] if t["type"] == "meteor"]}
    seg0 = idx.segs[0] if idx.segs else None
    # what the frames are, in the order they come: a night whose segments were encoded, or part of them, says so
    shown = list(dict.fromkeys("%s bits (%s)" % (s.fmt[4:], vidseg.CODECS.get(s.codec, "video")) if getattr(s, "video", False) else s.fmt for s in idx.segs if not s.gone))
    r = dict(det, kind="night", fmt_shown=" + ".join(str(x) for x in shown) if len(shown) > 1 or (shown and shown[0] != (seg0.fmt if seg0 else None)) else None, folder=folder, name=os.path.basename(folder), total=idx.total,
             fps=seg0.fps if seg0 else 25.0, w=seg0.w if seg0 else 0, h=seg0.h if seg0 else 0,
             fmt=seg0.fmt if seg0 else None, bands=n.bands(idx), kept=n.kept(idx) if hasattr(n, "kept") else [], holes=n.holes(idx), live=live, simulated=simulated(folder, n),
             detector=n.detector if isinstance(n, rmsnight.PiecesNight) else "FMDT",   # what found the tracks (the page names it)
             gen=idx.gen())
    if not all(idx.holds(g) for g in _gens(q)):
        r["moved"] = True
    return r


def display_png(data, meta, q):
    """The image of a raw frame with the display settings of the page (gain, levels, curve, scale): a PNG, or with
    pack=deflate or pack=zstd the compact form of frames.planes_of (meta "pack", and the size of the image in "dw" x "dh").
    meta "srv": the ms each step took on this machine ("image", "pack"; "read" when the caller measured it, and "disk", its part
    spent on the disk, for a compressed segment)."""
    gain = max(0, min(4, int(q.get("gain", ["0"])[0])))
    f = max(1, min(8, int(q.get("scale", ["2"])[0])))
    pack = q.get("pack", [""])[0]
    body, stats, w2, h2, kind = display_image(data, meta["w"], meta["h"], meta["fmt"], gain,
                                              float(q.get("black", ["0"])[0]), float(q.get("white", ["255"])[0]),
                                              q.get("auto", ["1"])[0] == "1", q.get("stretch", ["linear"])[0], f,
                                              pack if pack in PACKS else None, times=meta.setdefault("srv", {}))
    meta.update(stats, scale=f)
    if kind == "planes":
        meta.update(pack=pack, dw=w2, dh=h2)
    return body, meta


def replay_frame(q):
    t0 = time.perf_counter()
    n = get_night(q.get("folder", [""])[0])
    g = int(q.get("g", ["0"])[0])
    if g < 0:  # newest frame (live follow): asked up to the frame rate of the camera
        tail = getattr(n, "refresh_tail", None)   # (a night of our files; the other kinds are not written while read)
        tail() if tail else n.refresh(max_age=0.3)
        idx = n.idx
        g = idx.total - 1
    else:
        idx = n.look()
    data, meta = n.view(g)
    if q.get("play", ["0"])[0] == "1" and hasattr(n, "read_ahead"):
        n.read_ahead(meta["g"])   # (a playback: the next frames of a video are made ready)
    # "gen": the state of the night this frame has its number in. "moved": the numbers the page holds (the "gen" of
    # its request) are not of that state, or frames changed their numbers while this one was read: the page lets go
    # of the frame and reads the night again.
    meta.update(total=idx.total, gen=idx.gen(), srv={"read": ms_since(t0)})
    if n.idx.epoch != idx.epoch or not all(idx.holds(x) for x in _gens(q)):
        meta["moved"] = True
    if getattr(data, "disk_ms", None) is not None:
        meta["srv"]["disk"] = data.disk_ms   # the part of "read" spent on the disk; the rest: the decoding
    return display_png(data, meta, q)


def replay_ready(q):
    """{"ready": 0 to 1} for a page that stands on frame g and may play from there: how far the frames a playback
    needs first are. Those of a video are decoded meanwhile (vidseg.prepare); the others are ready as they are."""
    n = get_night(q.get("folder", [""])[0])
    return {"ready": round(n.ready(int(q.get("g", ["0"])[0])), 3)}


def _span(sec):
    """A time missing, in words: 2.5 s, 3 min 20 s, 2 h 05 min."""
    if sec < 60:
        return "%.1f s" % sec
    m, s = divmod(int(round(sec)), 60)
    if m < 60:
        return "%d min %02d s" % (m, s)
    return "%d h %02d min" % divmod(m, 60)


def replay_video(q, out=None, say=None, most=video.MAX_FRAMES):
    """A video (MP4) of frames a..b of a recorded night as the page shows them (video.py). out None: what it would be
    ({first, last, frames, width, height, codec}), without making it. say(done, total): how far it is; most: frames at most, None for no limit.
    ValueError: what cannot be made, said."""
    folder = q.get("folder", [""])[0]
    codec = video.available()
    if not codec:
        raise video.VideoError("no video on this machine: ffmpeg is not installed")
    try:
        a, b = int(q.get("a", [""])[0]), int(q.get("b", [""])[0])
    except ValueError:
        raise video.VideoError("bad parameter")
    n = get_night(folder)
    idx = n.look(max_age=5)
    if not all(idx.holds(x) for x in _gens(q)):   # (the page chose frames a..b on a timeline of before)
        raise video.VideoError(GT_MOVED.replace("nothing was saved", "no video was made"))
    s, h265 = video.settings(q), (q.get("codec") or ["h264"])[0]
    if h265 not in ("h264", "h265"):
        raise video.VideoError("codec: h264 or h265")
    h265 = h265 == "h265"
    if h265 and not video.hevc():
        raise video.VideoError("no H.265 on this machine: its ffmpeg has no libx265")
    ov = overlay.parse((q.get("ov") or [""])[0])
    if ov and not overlay.available():
        raise video.VideoError("no overlay on this machine: numpy is not installed")
    lack = n.absent(a, b, idx) if hasattr(n, "absent") else None   # (said before a frame is read: the first one asked may be one of them)
    if lack:
        raise video.VideoError("frames %d to %d were not kept: only the frames around the meteors of this night were"
                               % (lack[0] + 1, lack[1] + 1))
    a0, b0, vw, vh, _ = video.plan(n, a, b, s, most)
    for g, sec, _new in n.holes(idx):   # a video plays its frames at a steady rate: a hole would not be seen in it
        if a0 < g <= b0 and sec >= replay.HOLE_S:
            raise video.VideoError("nothing was recorded for %s between frames %d and %d: make a video of one side"
                                   % (_span(sec), g, g + 1))
    if out is None:
        return {"first": a0, "last": b0, "frames": b0 - a0 + 1, "width": vw, "height": vh, "codec": "H.265" if h265 else codec, "max_frames": most}
    u0 = n.frame(a0)[1].get("utc")
    name = layout.label(folder)
    about = {"title": "Night %s: frames %d to %d" % (name, a0 + 1, b0 + 1),
             "comment": "First frame %s UTC. Shown as the dashboard showed it (8 bits, display settings), not the data."
                        % video.utc_text(u0)}
    objs = []
    if ov & {"gt", "fmdt"}:   # the labels of the night and its tracks, as the page draws them
        labels = GtContext({"folder": folder}).markers() if "gt" in ov else []
        tracks = replay_info({"folder": [folder], "all": ["1"]})["detected"] if "fmdt" in ov else []
        objs = overlay.objects(labels, tracks, ov)
    info = video.make(n, a0, b0, s, out, about, say, most=most, objs=objs, show_time="time" in ov, h265=h265)
    if n.idx.epoch != idx.epoch:   # the frames changed their numbers while it was made: it may hold other frames
        raise video.VideoError(GT_MOVED.replace("nothing was saved", "no video was made"))
    info["name"] = video_name(folder, a0, b0)
    return info


def _passage(folder):
    """What metadata.build() needs of a night: its labels, its detections, what names it."""
    labels = GtContext({"folder": folder}).markers()
    tracks = replay_info({"folder": [folder], "all": ["1"]})["detected"]
    return labels, tracks, {"night": layout.label(folder)}


def _place(q, n, a):
    """Where the camera was, when the request asks for it (place=1): {"lat"...}, or {} when the night does not know."""
    if (q.get("place") or ["0"])[0] != "1":
        return None
    return metadata.position(n, n.frame_utc(*n.locate(a)[1:])) or {}


def replay_metadata(q, most=video.MAX_FRAMES):
    """(name, bytes) of the metadata.json of a video of a passage: the request is the one of the video, and is refused when it is."""
    info = replay_video(q, most=most)
    folder = q.get("folder", [""])[0]
    n, s = get_night(folder), video.settings(q)
    a, b, w, h, crop = video.plan(n, info["first"], info["last"], s, most)
    pieces = extract.plan(n, a, b)[2]
    idx = n.look()
    if not all(idx.holds(x) for x in _gens(q)):   # (they may have changed since replay_video looked)
        raise video.VideoError(GT_MOVED.replace("nothing was saved", "nothing was made"))
    name = video_name(folder, a, b)
    (labels, tracks, source), place = _passage(folder), _place(q, n, a)
    try:
        body = metadata.dump(metadata.build(n, a, b, pieces, labels, tracks, source, name, place,
                                            metadata.shown(s, crop, (w, h), video.fps_of(n), overlay.parse((q.get("ov") or [""])[0]))))
    except extract.DownloadError as e:
        raise video.VideoError(str(e))
    if n.idx.epoch != idx.epoch:
        raise video.VideoError(GT_MOVED.replace("nothing was saved", "nothing was made"))
    return name[:-4] + ".json", body


def _range(q, n, idx, most):
    """(first, last) frames of a passage asked, inside the night. VideoError: what is not one, or is too long for who asks."""
    if not all(idx.holds(x) for x in _gens(q)):
        raise video.VideoError(GT_MOVED.replace("nothing was saved", "nothing was made"))
    try:
        a, b = max(0, int(q.get("a", [""])[0])), min(idx.total - 1, int(q.get("b", [""])[0]))
    except ValueError:
        raise video.VideoError("bad parameter")
    if b < a:
        raise video.VideoError("no frame between these two")
    if most is not None and b - a + 1 > most:
        raise video.VideoError("%d frames: at most %d" % (b - a + 1, most))
    return a, b


def replay_passage(q, most=video.MAX_FRAMES):
    """(name, bytes) of the metadata.json of a passage by itself: as replay_metadata() when a video can be made of it (the request holds its
    settings), else without what a video shows: a passage may go through a stop of the recording."""
    if (q.get("check") or ["0"])[0] != "1":
        try:
            return replay_metadata(q, most)
        except video.VideoError:
            pass
    folder = q.get("folder", [""])[0]
    n = get_night(folder)
    idx = n.look()
    a, b = _range(q, n, idx, most)
    name = video_name(folder, a, b)[:-4] + ".json"
    if (q.get("check") or ["0"])[0] == "1":   # (whether it can be given: nothing is made)
        try:
            metadata._segments(n, extract.plan(n, a, b)[2], {}, ())
        except extract.DownloadError as e:
            raise video.VideoError(str(e))
        return name, None
    labels, tracks, source = _passage(folder)
    try:
        body = metadata.dump(metadata.build(n, a, b, extract.plan(n, a, b)[2], labels, tracks, source, name, _place(q, n, a)))
    except extract.DownloadError as e:
        raise video.VideoError(str(e))
    if n.idx.epoch != idx.epoch:
        raise video.VideoError(GT_MOVED.replace("nothing was saved", "nothing was made"))
    return name, body


def replay_labels(q):
    """(name, bytes) of the labels of a night, in JSON: those of the passage a..b, or all of them without a nor b."""
    folder = q.get("folder", [""])[0]
    n = get_night(folder)
    idx = n.look()
    if not idx.total:
        raise video.VideoError("no frame in this session")
    whole = not q.get("a") and not q.get("b")
    a, b = (0, idx.total - 1) if whole else _range(q, n, idx, None)
    name = video_name(folder, a, b)[:-4] + "_labels.json"
    if whole:
        name = re.sub(r"_\d+-\d+_labels", "_labels", name)
    body = metadata.dump(metadata.labels_of(n, a, b, GtContext({"folder": folder}).markers(), {"night": layout.label(folder)}, name))
    if n.idx.epoch != idx.epoch:
        raise video.VideoError(GT_MOVED.replace("nothing was saved", "nothing was made"))
    return name, body


def video_name(folder, a, b):
    return "night_%s_%d-%d.mp4" % (re.sub(r"[^\w.-]", "_", layout.label(folder), flags=re.ASCII), a + 1, b + 1)   # ASCII: a header


EXTRACT_MAX_BYTES = 2 * 10 ** 9   # frames of one extract (of a 1920 x 1200 camera at 25 frames/s: 23 s on 12 bits packed, 35 s on 8)


def _coded(q):
    """What the query asks of the videos of an extract: {quality, speed} of encode.py. DownloadError: not offered, or not here."""
    quality = (q.get("quality") or [""])[0]
    if quality not in encode.QUALITIES:
        raise extract.DownloadError("quality: %s" % ", ".join(encode.QUALITIES))
    offered = encode.speeds(quality)
    speed = (q.get("speed") or [""])[0] or ("superfast" if "superfast" in offered else offered[0])
    if speed not in offered:
        raise extract.DownloadError("speed: %s" % ", ".join(offered))
    why = encode.available() or encode.lacks(quality)
    if why:
        raise extract.DownloadError(why)
    return {"quality": quality, "speed": speed}


def replay_extract(q, out=None, tmpdir=None, say=None, most=EXTRACT_MAX_BYTES):
    """The frames a..b of a recorded night in a ZIP (extract.py). out None: what it would be ({first, last, frames, bytes,
    packed: about, once compressed, kept}), without making it. most: its bytes at most, None for no limit. extract.DownloadError: what cannot be made, said."""
    fmt = (q.get("fmt") or ["bin"])[0]
    try:
        a, b = int(q.get("a", [""])[0]), int(q.get("b", [""])[0])
    except ValueError:
        raise extract.DownloadError("bad parameter")
    if fmt not in ("bin", "binz", "fits", "mkv"):
        raise extract.DownloadError("bad parameter")
    coded = _coded(q) if fmt == "mkv" else None
    folder = q.get("folder", [""])[0]
    n = get_night(folder)
    if type(n) is not replay.Night:
        raise extract.DownloadError("no extract for a recording of another tool: its own files are the data")
    idx = n.look(max_age=5)
    moved = GT_MOVED.replace("nothing was saved", "no extract was made")
    if not all(idx.holds(x) for x in _gens(q)):   # (the page chose frames a..b on a timeline of before)
        raise extract.DownloadError(moved)
    a, b, pieces, size, _, f = extract.prepare(n, a, b, fmt, most)
    why = coded and encode.refusal(f.fmt, coded["quality"])
    if why:
        raise extract.DownloadError("not on %d bits: %s" % (encode.QUALITIES[coded["quality"]].bits, why))
    if out is None:
        r = {"first": a, "last": b, "frames": b - a + 1, "bytes": size, "max_bytes": most, "kept": extract.kept_as(f) if f.codec else None}
        if fmt == "binz" and segz.codec_available("zstd")[0]:
            r["packed"] = extract.packed_size(pieces)
        if coded:
            r.update(coded, width=f.w, height=f.h, piece=max(k for _, _, k in pieces) * f.fb)
        return r
    label = layout.label(folder)
    name = "night_%s_%d-%d" % (re.sub(r"[^\w.-]", "_", label, flags=re.ASCII), a + 1, b + 1)   # (the numbers the page shows)
    about = {"dataset": label, "name": name, "title": "Night %s: frames %d to %d of the Viewer" % (label, a + 1, b + 1), "origin": "MeteorLink Campaign"}
    (labels, tracks, source), place = _passage(folder), _place(q, n, a)
    meta = lambda a, b, pieces, name: metadata.dump(metadata.build(n, a, b, pieces, labels, tracks, source, name, place))
    done = [0]

    def one(k):
        done[0] += k
        say(int(done[0] + 1e-6), b - a + 1)
    got = extract.extract(n, a, b, fmt, meta, about, out, tmpdir=tmpdir, max_bytes=most, say=say and one, coded=coded)
    if n.idx.epoch != idx.epoch:   # the frames changed their numbers while it was made: it may hold other frames
        raise extract.DownloadError(moved)
    return {"name": got[0], "frames": got[1], "bytes": got[2]}


GT_DIR = os.path.join(STATE_DIR, "ground_truth")


def gt_count(path):
    j = read_json(path, {})
    return len(j.get("entries", [])) if isinstance(j, dict) else 0


def gt_file(folder):
    """The ground truth file of a night folder."""
    return layout.Paths(folder).gt_file


GT_READ_ONLY = "this night is read only, its labels are shown, not changed: %s"
GT_MOVED = ("the frames of this night changed their numbers since the page read them (segments came or went): "
            "nothing was saved, the night is read again")
GT_ABSENT = {"first": "the first frame of this label is not in the folder: it cannot be changed here",
             "last": "the last frame of this label is not in the folder: its frames stay as they are written, "
                     "its class, its note and its points can still be changed"}
GT_BACK = ("the last frame of this label is in the folder again: nothing was saved, the labels are read again")


class GtContext:
    """Ground truth of one night, seen in the frames of its timeline (global frame g)."""

    def __init__(self, a):
        get = lambda k: (a.get(k)[0] if isinstance(a.get(k), list) else a.get(k)) or ""
        self.folder = get("folder")
        self.night = get_night(self.folder)
        # (the page that follows a night asks its labels at each refresh.) One state of the night for the whole
        # request: every label is placed with the same numbers, the ones "gen" names
        self.idx = self.night.look(max_age=LOOK_S)
        self.kind = "night"
        name = layout.label(self.folder)   # <night>/<camera> in layout 3: the copy of each camera of each night apart
        # a night in a folder the host says is read only: its labels are read, and the store refuses every change by
        # itself (asked again at each change: the answer of the host may change at any time)
        may_write = lambda folder=self.folder: not host.read_only(folder)
        self.readonly = host.read_only(self.folder)   # None, or why
        self.store = groundtruth.store(layout.Paths(self.folder).gt_file,
                                       os.path.join(GT_DIR, "night_%s.json" % name.replace("/", "__")),
                                       {"scope": "night", "night": name, "folder": self.folder}, may_write)
        self.total = self.idx.total

    def size(self):
        s = self.idx.segs[0] if self.idx.segs else None
        return (s.w, s.h) if s else (0, 0)

    # --- stored entry -> markers of the timeline ------------------------------------------------------------------ #
    def _night_g(self, seg, k, utc):
        return self.night.label_g(seg, k, utc, self.idx)

    def placed(self, e):
        """(first frame, last frame as written, last frame as shown) of a stored label on the timeline. First frame
        None: its frames are not in the folder, it is not shown. Last frame as written None: its last frame is not
        in the folder; it is then shown on its first frame only (as one written before its first frame is), and
        what is written is kept."""
        gb = self._night_g(e.get("seg_beg"), e.get("k_beg", -1), e.get("utc_beg"))
        ge = self._night_g(e.get("seg_end"), e.get("k_end", -1), e.get("utc_end"))
        return gb, ge, None if gb is None else max(gb, ge if ge is not None else gb)

    def markers(self):
        """Labels as timeline markers. The number shown to the user (G1, G2, ...) follows the time: it is the rank of
        the label by its first frame; the order of creation separates objects that start together. The stored id never
        changes: it is what the history, the undo and the links rely on."""
        out, when = [], {}
        self.absent = 0   # labels whose frames are not in the folder: kept in the file, not shown
        for e in self.store.load():
            base = {k: e.get(k) for k in ("id", "num", "class", "note", "origin", "fmdt", "links", "unlinks", "xbeg", "ybeg", "xend", "yend",
                                           "modified_utc", "author", "created_by")}
            gb, ge, shown = self.placed(e)
            if gb is None:
                self.absent += 1
                continue
            when[e["id"]] = (gb, e.get("num") or 0)
            m = dict(base, gbeg=gb, gend=shown, utc=e.get("utc_beg"))
            if ge is None:
                m["end_absent"] = True   # its last frame is not in the folder: shown on its first frame
            out.append(m)
        rank = {i: n + 1 for n, i in enumerate(sorted(when, key=when.get))}
        for m in out:
            m["num"] = rank[m["id"]]
        return sorted(out, key=lambda m: m["gbeg"])

    # --- frames of the timeline -> what is stored ----------------------------------------------------------------- #
    def native(self, gbeg, gend, old=None, keep=()):
        """What is stored for a label on frames gbeg to gend. keep: the ends ("beg", "end") the page did not move:
        what the label `old` has written for them stays as it is (the segment, the frame and the time written name
        the frame for good; they are not made again from a number, which is only what they were at one moment)."""
        out = {}
        for tag, g in (("beg", gbeg), ("end", gend)):
            if old is not None and tag in keep:
                out.update({k + tag: old[k + tag] for k in ("seg_", "k_", "utc_", "time_") if k + tag in old})
                out["frame_" + tag] = g   # (the number of that frame today: said with the label, never read back)
                continue
            _, s, k = self.night.locate(g, self.idx)
            utc = self.night.frame_utc(s, k)
            out.update({"seg_" + tag: os.path.basename(s.path), "k_" + tag: k, "utc_" + tag: round(utc, 6),
                        "time_" + tag: dt.datetime.fromtimestamp(utc, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                        "frame_" + tag: g})
        return out


def gt_list(a):
    c = GtContext(a)
    w, h = c.size()
    entries = c.markers()
    r = {"kind": c.kind, "entries": entries, "absent": getattr(c, "absent", 0), "file": c.store.path, "backup": c.store.backup,
         "history": c.store.history, "classes": groundtruth.CLASSES, "can_undo": not c.readonly and c.store.can_undo(),
         "can_redo": not c.readonly and c.store.can_redo(),
         "shared": False, "w": w, "h": h, "gen": c.idx.gen()}   # gen: the state of the night the labels are placed on
    if not all(c.idx.holds(g) for g in _gens(a)):   # the page holds numbers of before (replay_info): these are not for them
        r["moved"] = True
    if c.readonly:   # the page shows the labels and offers nothing that changes them
        r.update(readonly=True, note=GT_READ_ONLY % c.readonly)
    return r


GT_LINK_RE = re.compile(r"^[nv]:[A-Za-z0-9_.:\- ]{1,200}$")


def _gt_change(fn):
    """A route that changes the labels of a night: refused (403) before anything is looked at when the night is in a
    folder that is not to be written, and when the store itself refuses (the folder was closed meanwhile)."""
    def route(p):
        c = GtContext(p)
        with host.writing(c.folder):   # (the folder is not marked read only between this look and the write)
            closed = host.read_only(c.folder)
            if closed:
                return 403, {"error": GT_READ_ONLY % closed, "readonly": True}
            try:
                return fn(p, c)
            except groundtruth.ReadOnly:
                return 403, {"error": GT_READ_ONLY % (host.read_only(c.folder) or "its folder was read only a moment ago"),
                             "readonly": True}
    route.__name__, route.__doc__ = fn.__name__, fn.__doc__
    return route


@_gt_change
def gt_save(p, c):
    e = p.get("entry") or {}
    if e.get("class") not in groundtruth.CLASSES:
        return 400, {"error": "class must be one of: %s" % ", ".join(groundtruth.CLASSES)}
    try:
        gb, ge = int(e["gbeg"]), int(e["gend"])
    except (KeyError, TypeError, ValueError):
        return 400, {"error": "gbeg and gend (frames of the timeline) are required"}
    # The frames are numbers of the timeline as the page read it. The page names the states it read them in, and
    # nothing is written when one of them does not stand any more: the same numbers would name other frames.
    gens = _gens(p)
    if not gens or not all(isinstance(g, str) for g in gens):
        return 400, {"error": "gen is required: the state of the night the frames were read in, as /api/replay/info and /api/gt give it"}
    if not all(c.idx.holds(g) for g in gens):
        return 409, {"error": GT_MOVED, "moved": True}
    if ge >= max(int(g.rsplit(".", 1)[1]) for g in gens):   # a frame numbered after every state named: nothing says it is still that one
        return 409, {"error": GT_MOVED, "moved": True}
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
    old = c.store.get(e["id"]) if e.get("id") else None
    if e.get("id") and not old:
        return 404, {"error": "this ground truth entry does not exist any more"}
    keep = ()
    if old:   # the ends the page did not move keep what is written for them
        was_beg, was_end, shown = c.placed(old)
        keep = tuple(t for t, same in (("beg", gb == was_beg), ("end", ge == shown)) if same)
        if was_beg is None or (was_end is None and len(keep) < 2):
            return 409, {"error": GT_ABSENT["first" if was_beg is None else "last"]}
        if e.get("end_absent") and was_end is not None:
            # The page showed this label on its first frame only, its last one not being in the folder; it is there
            # now. The last frame the page sends is that first one: never written over the real one.
            if (gb, ge) != (was_beg, was_beg):
                return 409, {"error": GT_BACK}
            keep, ge = ("beg", "end"), shown   # (the last frame as it is placed now, not the first one the page sent)
    try:
        rec.update(c.native(gb, ge, old, keep))
    except ValueError as ex:
        return 400, {"error": str(ex)}
    if old and "end" in keep and was_end != shown:   # a last frame that is not shown where it is: nothing of it is written again
        rec["frame_end"] = old.get("frame_end")
    for k in ("links", "unlinks"):  # FMDT tracks tied to (or kept away from) this object by hand: "n:launch:run:tid", "v:video:tid"
        v = e.get(k)
        if v is None:
            continue
        if not (isinstance(v, list) and len(v) <= 500 and all(isinstance(x, str) and GT_LINK_RE.match(x) for x in v)):
            return 400, {"error": "bad %s" % k}
        rec[k] = sorted(set(v))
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


@_gt_change
def gt_delete(p, c):
    try:
        c.store.delete(str(p.get("id") or ""), p.get("author"))
    except KeyError as ex:
        return 404, {"error": str(ex.args[0])}
    return 200, {"ok": True, "seq": c.store.last_seq, "gt": gt_list(p)}


def _gt_step(p, c, redo):
    """Undo / redo one change. seq (optional): the change the page means, refused if it is not the next one."""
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


@_gt_change
def gt_undo(p, c):
    return _gt_step(p, c, False)


@_gt_change
def gt_redo(p, c):
    return _gt_step(p, c, True)


def gt_proposal(p):
    """The differences between a file of labels sent by the page (p["file"]: the labels of a visitor of MeteorLink
    Catalog, or a ground truth of another machine) and the ground truth of this night. Writes nothing: the operator
    accepts what they choose through /api/gt/save, one object at a time."""
    c = GtContext(p)
    try:
        r = proposal.proposal(p.get("file"), c.night, c.markers(), c.size(), c.idx)
        r["gen"] = c.idx.gen()   # (the numbers of its rows are of that state: given back with what is accepted)
        return 200, r
    except proposal.ProposalError as ex:
        return 400, {"error": str(ex)}


def gt_export(q):
    """Ground truth as an fmdt-check / fmdt-visu --gt-path file: frames of the night timeline (0 = first stored frame)."""
    c = GtContext(q)
    objs = [dict(m, fbeg=m["gbeg"], fend=m["gend"]) for m in c.markers()]
    name = "%s_gt.txt" % re.sub(r"[^\w.-]", "_", layout.label(c.folder), flags=re.ASCII)
    return groundtruth.fmdt_lines(objs), name


CLIP_CACHE = lambda: os.path.join(STATE_DIR, "clip_cache")


def clip_plan(q):
    """(path, name, what makes it) of the clip of an object of a night: folder, g0, g1 (its first and last frames), gen; part = whole
    or object (with box = x0,y0,x1,y1, and margin), ov = what is drawn. The path may be there already. VideoError: what cannot be shown."""
    folder = q.get("folder", [""])[0]
    if not video.available():
        raise video.VideoError("no clip on this machine: ffmpeg is not installed")
    try:
        g0, g1 = int(q.get("g0", [""])[0]), int(q.get("g1", [""])[0])
    except ValueError:
        raise video.VideoError("bad parameter")
    n = get_night(folder)
    idx = n.look(max_age=5)
    if not all(idx.holds(x) for x in _gens(q)):
        raise video.VideoError("the frames of this night were numbered again: open the clip from the list again")
    a, b = clips.span(n, idx, g0, g1)
    if b - a + 1 > video.MAX_FRAMES:
        raise video.VideoError("this object is followed for %s: too long for a clip, see it in the Viewer" % _span((g1 - g0 + 1) / video.fps_of(n)))
    seg = n.locate(a, idx)[1]
    s, ov = clips.settings(q, seg.w, seg.h)
    objs = []
    if ov & {"gt", "fmdt"}:
        labels, tracks, _ = _passage(folder)
        objs = [o for o in overlay.objects(labels, tracks, ov) if o["gend"] >= a and o["gbeg"] <= b]
    times = [round(n.frame_utc(*n.locate(g, idx)[1:]), 6) for g in (a, b)]
    path = clips.path_of(CLIP_CACHE(), folder, times, s, [dict(o, gbeg=o["gbeg"] - a, gend=o["gend"] - a) for o in objs], "time" in ov)

    def make():
        clips.make(n, a, b, s, objs, "time" in ov, path)
        if n.idx.epoch != idx.epoch:   # (the frames changed their numbers while it was made: it may show others)
            with contextlib.suppress(OSError):
                os.remove(path)
            raise video.VideoError("the frames of this night were numbered again: open the clip from the list again")
    return path, video_name(folder, a, b).replace("night_", "clip_", 1), make


LATEST_MAX = 50


def replay_latest(q):
    """The last meteors FMDT found in a night, the newest first, for a page that does not open the night: their time, their frames, where they
    went; "gen" names the state of the night their frames are numbered in, "moved" says whether the one of the request stands no more."""
    folder = q.get("folder", [""])[0]
    most = max(1, min(LATEST_MAX, int(q.get("n", ["12"])[0])))
    info = replay_info({"folder": [folder]})
    n = get_night(folder)
    idx = n.idx
    out = []
    if idx.holds(info["gen"]):   # (the night may have grown since; else numbered again meanwhile: the next answer gives them)
        for t in sorted(info["detected"], key=lambda t: t["gend"], reverse=True)[:most]:
            if 0 <= t["gbeg"] < idx.total:
                x = {k: t.get(k) for k in ("launch", "run", "tid", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend", "approx", "clip")}
                out.append(dict(x, utc=n.frame_utc(*n.locate(t["gbeg"], idx)[1:])))
    return {"folder": folder, "gen": info["gen"], "fps": info["fps"], "clips_dir": layout.Paths(folder).clips, "meteors": out,
            "moved": not all(idx.holds(x) for x in _gens(q))}


CLIP_LOCK = threading.Lock()


def web_clip(path):
    """Browser-playable copy of a meteor clip. FMDT writes H.264 4:4:4 (yuv444p), which browsers do not decode:
    re-encode once to H.264 4:2:0, cached in STATE_DIR/clip_cache (the original is left untouched)."""
    st = os.stat(path)
    if time.time() - st.st_mtime < 2:
        raise RuntimeError("clip still being written, try again in a few seconds")
    cache = CLIP_CACHE()
    os.makedirs(cache, exist_ok=True)
    key = hashlib.sha1(("%s|%d|%d" % (path, st.st_size, int(st.st_mtime))).encode()).hexdigest()[:20]
    out = os.path.join(cache, key + ".mp4")
    with CLIP_LOCK:
        if os.path.exists(out):
            return out
        clips.trim(cache)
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
    roots += [os.path.realpath(o) for o in running_outs(host.host().running_night())]   # every camera that records
    return rp.endswith(".mp4") and any(rp.startswith(r + os.sep) for r in roots) and os.path.isfile(rp)
