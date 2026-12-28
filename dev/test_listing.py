#!/usr/bin/env python3
"""During a night the list of the detections is made again every 5 s from what changed, not from nothing
(replay.Listing, FrameLogReader.changed, review.Followed): python3 dev/test_listing.py

A made-up run that goes on (frame logs written a few frames at a time, clips that come late, frames that are not
stored yet or never), in a temporary folder. At every step the list kept is compared with the one a night opened
at that moment makes from nothing. Then the folders of a made-up night: a request of the page lists each of them
once (layout.Paths.looked), with what the listings of before gave. Nothing of a real night is read."""
import copy
import datetime as dt
import glob
import json
import os
import random
import shutil
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import host, layout, logz, replay, review, rmsnight  # noqa: E402

CHECKS = [0, 0]
L = "20261213_174951"


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:400]) if not ok and detail else ""))


def roi_table(frame, tag, rois):
    out = "# Frame n°%05d (%s) -- Regions of interest (RoI) [%d]:\n" % (frame, tag, len(rois))
    out += "#   ID ||  Track      ||     Bounding Box     || Surface ||    Center     || Magnitude\n"
    for i, (tid, typ, x, y, surf, mag) in enumerate(rois):
        out += "%6d || %4s | %6s || %4d | %4d | %4d | %4d || %5d | - || %9.3f | %9.3f || %s\n" % (
            i + 1, tid or "-", typ if tid else "-", x - 2, x + 2, y - 2, y + 2, surf, x, y, mag)
    return out


class Run:
    """A run of FMDT that goes on: objects that cross the image (a track id comes 3 frames after the start of an
    object), some change type, some are lost for a while and seen again under the same id; clips come late."""

    def __init__(self, base, name, frames, seed, clips=True):
        self.rnd = rnd = random.Random(seed)
        self.dir, self.logs = os.path.join(base, name, "runs", L + "_run_1"), os.path.join(base, name, "logs")
        self.clips_dir, self.with_clips, self.frames = os.path.join(base, name, "clips"), clips, frames
        for d in (self.dir, self.logs, self.clips_dir):
            os.makedirs(d)
        with open(os.path.join(self.dir, "log_path.txt"), "w") as f:
            f.write(self.logs + "\n")
        with open(os.path.join(self.dir, "command.txt"), "w") as f:
            f.write("fmdt-detect" + (" --vid-ext-path x" if clips else "") + "\n")
        self.objs, self.written, self.prev, self.clips = [], 0, [], []   # clips: (frame it comes at, file name)
        for k in range(frames // 9):
            tid, typ = k + 1, ("meteor", "star", "noise")[k % 3]
            f0 = rnd.randrange(0, frames - 5)
            o = {"tid": tid, "type": typ, "f0": f0, "f1": f0 + rnd.randrange(4, 30 if typ == "meteor" else 400),
                 "x": rnd.uniform(50, 1800), "y": rnd.uniform(50, 1100), "vx": rnd.uniform(-6, 6), "vy": rnd.uniform(-6, 6)}
            if k % 7 == 3:   # FMDT changes its mind in the middle
                o["then"] = ((o["f0"] + o["f1"]) // 2, ("noise", "meteor", "star")[k % 3])
            if k % 11 == 5 and o["f1"] - o["f0"] > 20:   # lost, then seen again under the same id
                o["lost"] = (o["f0"] + 8, o["f0"] + 8 + rnd.choice((10, 80, 200)))
                o["f1"] = max(o["f1"], o["lost"][1] + 10)
            last = o["then"][1] if "then" in o else typ
            if clips and (last == "meteor" and k % 13 != 1 or k % 29 == 7):   # some meteors never get one, a few others do
                self.clips.append((o["f1"] + rnd.choice((1, 3, 20, 140, 400)), "%s_run1_meteor_%d_track_%d.mp4" % (L, len(self.clips) + 1, tid)))
            self.objs.append(o)

    def write(self, upto):
        """The frame files up to `upto` (not included), and the clips that have come by then."""
        for n in range(self.written, min(upto, self.frames)):
            cur = []
            for o in self.objs:
                if o["f0"] <= n <= o["f1"] and not ("lost" in o and o["lost"][0] <= n < o["lost"][1]):
                    d = n - o["f0"]
                    typ = o["then"][1] if "then" in o and n >= o["then"][0] else o["type"]
                    mag = "-" if typ == "noise" else "%.4f" % (9 - (d % 7) * 0.3)
                    cur.append((o["tid"], (o["tid"] if d >= 3 else 0, typ, o["x"] + o["vx"] * d, o["y"] + o["vy"] * d, 5 + (d * o["tid"]) % 40, mag)))
            self.rnd.shuffle(cur)
            text = roi_table(n, "t-1", [r for _, r in self.prev]) + "#\n" + roi_table(n, "t", [r for _, r in cur])
            text += "#\n# Associations [%d]:\n# RoI (t-1) | RoI (t) || Distance\n" % len(cur)
            where = {key: i + 1 for i, (key, _) in enumerate(self.prev)}
            for i, (key, _) in enumerate(cur):
                if key in where:
                    text += "%6d | %6d || %7.3f\n" % (where[key], i + 1, 1.5)
            with open(os.path.join(self.logs, logz.file_name(n)), "w") as f:
                f.write(text + "#\n# Motion:\n# theta | tx | ty\n  0.001 | 0.2 | 0.1\n#\n# Tracks [%d]:\n" % len(cur))
            self.prev = cur
        self.written = max(self.written, min(upto, self.frames))
        for at, name in self.clips:
            p = os.path.join(self.clips_dir, name)
            if at < self.written and not os.path.exists(p):
                open(p, "w").close()
                os.utime(p, (1000 + at / 25.0, 1000 + at / 25.0))


class Paths:
    def __init__(self, run):
        self.run = run

    def looked(self):
        return self

    def run_dirs(self, launch="*"):
        return [self.run.dir]

    def clip_files(self, pattern="*.mp4"):
        return sorted(os.path.join(self.run.clips_dir, n) for n in os.listdir(self.run.clips_dir))


class Index:
    def blocks_of(self, utcs):
        return list(range(len(utcs)))

    def fi(self, block, session, frame):
        return 1000 + frame   # the frame of FMDT -> the Frame_Index of the acquisition


class Night:
    """A night made of what replay._detections asks. `world`: what is stored now, the same for every night of a test."""
    segs, fidx = [], Index()
    idx = replay.Index([], [], 0, 1)   # its segments and their numbers, as one state: the same for the whole test

    def __init__(self, run, world):
        self.folder, self.paths, self.world = os.path.dirname(run.dir), Paths(run), world

    def refresh(self, max_age=1.0):
        pass

    def look(self, max_age=1.0):
        return self.idx

    def _paths(self):
        return self.paths

    def launches(self, paths=None):
        return [(L, 0.0)]

    def g_from_fi(self, lutc, nxt, fi, idx=None):
        g = fi - 1000
        return g if g < self.world["stored"] and g % 53 != 17 else None   # some frames are never stored

    def g_from_utc(self, utc, idx=None):
        return int((utc - 1000) * 25)

    def fi_range(self, lutc, nxt, idx=None):
        return (1000, 999 + self.world["stored"]) if self.world["stored"] > 0 else None


def canon(tracks):
    """A list of tracks whatever the order of those that start at the same frame."""
    return sorted(json.dumps(t, sort_keys=True) for t in tracks)


def the_reader(base):
    print("the frame logs of a run going on: only the tracks seen in the last frames are looked at")
    run = Run(base, "reader", 3000, seed=5)
    rd, kept, since, looked, clips = replay.FrameLogReader(run.dir), {}, None, [], set()
    same, n = True, 0
    for upto in list(range(40, 3000, 37)) + [3000, 3400]:
        run.write(upto)
        rd.step()
        now = {int(replay.CLIP_RE.search(n_).group(4)) for n_ in os.listdir(run.clips_dir)}
        got, since = rd.changed(since, now ^ clips, now)
        clips = now
        looked.append(len(got))
        for tid, t in got.items():
            if t is None:
                kept.pop(tid, None)
            else:
                kept[tid] = t
        whole, last = rd.finished(now)
        n = len(whole)
        if last != since or canon(kept.values()) != canon(whole):
            same = False
            check("at frame %d: what was kept and what changed is what finished() gives" % upto, False,
                  (sorted(set(kept) ^ {t["tid"] for t in whole}), last, since))
            break
    check("at each of the %d steps, what was kept and what changed is what finished() gives (%d tracks at the end)" % (len(looked), n), same and n > 150, n)
    check("a step looks at %d tracks at most, not at the %d of the run" % (max(looked[5:]), len(rd.tracks)), max(looked[5:]) < len(rd.tracks) / 4, looked)
    seen = [rd.tracks[tid]["f1"] for tid in rd.touched]
    check("the reader keeps its tracks in the order they were last seen", seen == sorted(seen) and set(rd.touched) == set(rd.tracks) and len(seen) == len(rd.tracks))
    saved = replay.SavedTracks({tid: {"type": t["type"], "f0": t["f0"], "f1": t["f1"], "pts": list(t["pts"])} for tid, t in rd.tracks.items()})
    all_, last = saved.changed(None, (), {3})
    few, last2 = saved.changed(last, {3, 4, 99999}, {3, 4})
    check("saved trajectories never change: every track once, then only those whose clip came",
          canon(all_.values()) == canon(saved.finished({3})[0]) and sorted(few) == [3, 4] and few[4]["type"] == "meteor" and last == last2, sorted(few))
    check("no frame logs followed: nothing", replay.NoTracks().changed(None, (), set()) == ({}, -1))


def one_night(base, name, clips, seed):
    run = Run(base, name, 3000, seed=seed, clips=clips)
    world = {"stored": 0}
    rd = [replay.FrameLogReader(run.dir)]
    night = Night(run, world)
    fast, slow, clock = review.Followed(), review.Followed(), [0.0]
    slow.gen, slow.now = fast.gen, slow.now[:-1] + (fast.gen,)
    given, placed, sizes, wholes, bad, stamps = {}, [], [], [0], None, [""]
    real_place, real_whole = replay._place, review.Followed._whole

    def place(*a):
        placed[-1] += 1
        return real_place(*a)

    def whole(self, tracks):
        wholes[0] += self is fast
        return real_whole(self, tracks)

    with mock.patch.object(replay, "frame_log_reader", lambda d: rd[0]), mock.patch.object(replay, "_place", place), \
            mock.patch.object(review.Followed, "_whole", whole), mock.patch("time.monotonic", lambda: clock[0]):
        steps = list(range(40, 3000, 41)) + [3000, 3200, 3600]
        for k, upto in enumerate(steps):
            clock[0] += 5
            run.write(upto)
            rd[0].step()
            if not 20 <= k < 30:   # the segments are behind the logs, more or less; for 400 frames nothing is stored at all
                world["stored"] = max(world["stored"], rd[0].next - (0, 3, 30, 120)[k % 4])
            if k == len(steps) // 2:   # the dashboard reads the logs again with another reader, which is 300 frames in: fewer tracks
                rd[0] = replay.FrameLogReader(run.dir)
                rd[0].step(300)
            placed.append(0)
            kept = replay.detections(night, shared=True)
            n = placed[-1]
            again = replay.detections(night, shared=True)
            fresh = replay.detections(Night(run, world))   # a night opened now: from nothing
            sizes.append(len(kept))
            for t in kept:
                given.setdefault(id(t), (t, copy.deepcopy(t)))
            fast.update(kept)
            slow.update(json.loads(json.dumps(kept)))   # other objects that say the same: every track is compared
            stamps.append("%s.%d.1" % (fast.gen, fast.now[0]))
            asked = [stamps[i] for i in (-1, -2, -9, 0) if abs(i) <= len(stamps)]
            if bad is None and not (canon(kept) == canon(fresh) and again is kept and [t["gbeg"] for t in kept] == sorted(t["gbeg"] for t in kept)):
                bad = "at frame %d the list kept is not the one made from nothing: %s" % (upto, sorted(set(canon(kept)) ^ set(canon(fresh)))[:2])
            if bad is None and not (fast.now[:4] == slow.now[:4] and fast.now[5:] == slow.now[5:] and fast.now[1] == fast.tracks
                                    and all(fast.answer(s, e) == slow.answer(s, e) == fast.answer(s, e, scan=True) for s in asked for e in (True, False))):
                bad = "at frame %d the list followed is not the one compared track by track: uids %s / %s" % (upto, fast.now[2][:8], slow.now[2][:8])
            placed[-1] = n
        world["stored"] = 10 ** 9   # the night is over: everything that will be stored is
        placed.append(0)
        for _ in range(3):
            clock[0] += 10
            last = replay.detections(night, shared=True)
        st = night._listing.runs[run.dir]
        if bad is None and canon(last) != canon(replay.detections(Night(run, world))):
            bad = "once everything is stored the list kept is not the one made from nothing"
    placed.pop()
    return {"bad": bad, "again": len(st.again), "short": sum(1 for tid in st.short if not st.listed.get(tid, {}).get("ongoing")), "holes": sum(1 for t in rd[0].tracks.values() if t["f1"] % 53 == 17), "sizes": sizes, "placed": placed, "wholes": wholes[0], "fast": fast, "steps": len(steps),
            "changed": [json.dumps(t, sort_keys=True) != json.dumps(c, sort_keys=True) for t, c in given.values()],
            "types": {t["type"] for t, _ in given.values()}, "approx": sum(1 for t, _ in given.values() if t.get("approx")),
            "ongoing": sum(1 for t, _ in given.values() if t.get("ongoing")), "clip": sum(1 for t, _ in given.values() if t.get("clip"))}


def the_night(base):
    for name, clips in (("a run that writes clips", True), ("a run that writes no clip", False)):
        print("the list of a night going on, %s: kept from one request to the next" % name)
        r = one_night(base, name.replace(" ", "_"), clips, seed=11 if clips else 12)
        check("at each of the %d steps the list kept is the one a night opened then makes from nothing (%d tracks at the end)" % (r["steps"], r["sizes"][-1]),
              r["bad"] is None and r["sizes"][-1] > 150, r["bad"] or r["sizes"][-1])
        check("the three types, tracks still followed (%d)%s" % (r["ongoing"], ", meteors with their clip (%d) and clips with no track yet (%d)" % (r["clip"], r["approx"]) if clips else ""),
              r["types"] == {"meteor", "star", "noise"} and r["ongoing"] > 10 and (not clips or (r["clip"] > 10 and r["approx"] > 0)), (r["types"], r["ongoing"], r["clip"], r["approx"]))
        late = r["placed"][len(r["placed"]) * 2 // 3:]
        check("a request places %d tracks at most on the timeline at the end, the list holds %d" % (max(late), r["sizes"][-1]),
              max(late) < r["sizes"][-1] / 4, r["placed"])
        check("once everything is stored no track is placed again, not even the %d whose last frame was never stored" % r["holes"],
              r["again"] == 0 and r["short"] == 0 and r["holes"] > 0, (r["again"], r["short"], r["holes"]))
        check("a track given is never changed afterwards (%d objects given)" % len(r["changed"]), not any(r["changed"]) and len(r["changed"]) > r["sizes"][-1])
        check("the list followed: every track compared %d times (the first request, a list made again), not at each of the %d" % (r["wholes"], r["steps"]),
              r["wholes"] <= 4 and r["fast"].names is not None, r["wholes"])


def the_runs(base):
    print("ended runs, and what leaves")
    run = Run(base, "ended", 60, seed=2)
    night = Night(run, {"stored": 10 ** 9})
    tr = lambda tid, typ, g, **k: dict({"tid": tid, "type": typ, "gbeg": g, "gend": g + 9, "launch": L, "run": 1, "approx": False}, **k)
    ex = [tr(1, "meteor", 10), tr(2, "noise", 20, pts=[[g, 1.0, 2.0] for g in range(20, 400)]), tr(3, "meteor", 30, clip="known.mp4"), tr(4, "star", 40)]
    before = copy.deepcopy(ex)
    with mock.patch.object(replay, "_exact_run", lambda *a: ex):
        a = replay.detections(night, shared=True)
        check("the tracks of an ended run are the objects read once, a long star or noise trajectory thinned in another object",
              a[0] is ex[0] and a[2] is ex[2] and a[3] is ex[3] and len(a[1]["pts"]) == replay.PTS_SENT and ex == before, [len(t.get("pts", [])) for t in a])
        check("asked again: the same list", replay.detections(night, shared=True) is a)
        copies = replay.detections(night)
        copies[0]["clip"] = "changed by the caller"
        check("not shared: copies, what a caller changes is not kept", copies is not a and copies[1:] == a[1:] and "clip" not in replay.detections(night)[0] and ex == before)
        name = "%s_run1_meteor_7_track_1.mp4" % L
        open(os.path.join(run.clips_dir, name), "w").close()
        b = replay.detections(night, shared=True)
        check("a clip that comes after the run was read: its meteor is another object, the others are the same ones",
              b is not a and b[0] == dict(ex[0], clip=name) and b[0] is not ex[0] and b[1] is a[1] and b[2] is a[2] and b[3] is a[3] and ex == before, b[0])
        fol = review.Followed()
        fol.update(a)
        s = fol.answer("", True)["stamp"]
        fol.update(b)
        d = fol.answer(s, True)
        check("... and the only one sent to a page that follows", d["delta"] and d["uids"] == [1] and d["detected"] == [b[0]] and d["gone"] == [], d)
        ex = [dict(t) for t in before]   # the run read again (its trajectories were saved): other objects that say the same
        c = replay.detections(night, shared=True)
        fol.update(c)
        check("the run read again and the same: nothing sent, the new objects are the ones kept",
              c is not b and c == b and fol.answer(d["stamp"], True)["detected"] == [] and fol.now[0] == 2 and fol.tracks[3] is c[3] and set(fol.names) == {id(t) for t in c})
        os.remove(os.path.join(run.clips_dir, name))
        e = replay.detections(night, shared=True)
        check("a clip that goes away: everything is made again, without it", "clip" not in e[0] and e[2]["clip"] == "known.mp4" and len(e) == 4, e[0])
        ex = ex[:3]
        g = replay.detections(night, shared=True)
        fol.update(e)
        s = fol.answer("", True)["stamp"]
        fol.update(g)
        d = fol.answer(s, True)
        check("a track that left: told to the page", len(g) == 3 and d["gone"] == [4] and d["detected"] == [], d)
    with mock.patch.object(Paths, "run_dirs", lambda self, launch="*": []):
        replay.detections(night, shared=True)
        check("a run that is not in the night any more: nothing kept of it", night._listing.runs == {} and replay.detections(night) == [], list(night._listing.runs))
    print("60 runs that ended")
    many = Run(base, "many", 20, seed=2)
    dirs = [os.path.join(os.path.dirname(many.dir), "%s_run_%d" % (L, r)) for r in range(2, 62)]
    for d in dirs:
        os.makedirs(d)
        with open(os.path.join(d, "tracks.txt"), "w") as f:
            f.write("1 || 10 | 1.0 | 2.0 || 20 | 3.0 | 4.0 || meteor\n# End of the program\n")

    class Read:   # fmdt_index.csv, as _exact_run asks it
        data = {}

        def update(self):
            pass

        def blocks_of(self, utcs):
            return list(range(len(utcs)))

        def fi(self, block, session, frame):
            return 1000 + frame

    night, parsed, real = Night(many, {"stored": 10 ** 9}), [], replay.parse_tracks
    night.fidx = Read()
    with mock.patch.object(Paths, "run_dirs", lambda self, launch="*": dirs), mock.patch.object(replay, "parse_tracks", lambda p_: parsed.append(p_) or real(p_)):
        first = replay.detections(night, shared=True)
        n1 = len(parsed)
        again = replay.detections(night, shared=True)
        check("their tracks.txt are read once (%d), not at each request: the same list" % n1, n1 == 60 and len(parsed) == 60 and again is first and len(first) == 60, (n1, len(parsed)))
    print("a run whose command line could not be read at first")
    flip = Run(base, "flip", 400, seed=2, clips=False)
    flip.write(400)
    rd, world = replay.FrameLogReader(flip.dir), {"stored": 10 ** 9}
    rd.step()
    night, says = Night(flip, world), [True]
    with mock.patch.object(replay, "frame_log_reader", lambda d: rd), mock.patch.object(replay.layout, "run_writes_clips", lambda d: says[0]):
        before = replay.detections(night)
        says[0] = False
        after = replay.detections(night)
        check("it writes no clip after all: its meteors are given (%d tracks, then %d), as a night opened then gives them" % (len(before), len(after)),
              len(after) > len(before) and canon(after) == canon(replay.detections(Night(flip, world))), (len(before), len(after)))
    print("a second clip for the same track")
    two = Run(base, "two", 400, seed=2)
    two.write(400)
    rd, world = replay.FrameLogReader(two.dir), {"stored": 10 ** 9}
    rd.step()
    night = Night(two, world)
    with mock.patch.object(replay, "frame_log_reader", lambda d: rd):
        before = replay.detections(night)
        had = next(t for t in before if t.get("clip") and not t.get("approx"))
        name = "%s_run1_meteor_999_track_%d.mp4" % (L, had["tid"])
        open(os.path.join(two.clips_dir, name), "w").close()
        after = replay.detections(night)
        now = next(t for t in after if t["tid"] == had["tid"])
        check("the track that was placed and kept is given with the clip that is last by name, as a night opened then gives it",
              now["clip"] == name and now["mid"] == 999 and had["clip"] != name and canon(after) == canon(replay.detections(Night(two, world))), (had["clip"], now["clip"]))
    print("a request that fails in the middle")
    run = Run(base, "fails", 400, seed=4)
    run.write(400)
    rd, world = replay.FrameLogReader(run.dir), {"stored": 10 ** 9}
    rd.step()
    night, real, calls = Night(run, world), replay._place, [0]

    def place(*a):
        calls[0] += 1
        if calls[0] == 5:
            raise OSError("the disk of the night does not answer")
        return real(*a)

    with mock.patch.object(replay, "frame_log_reader", lambda d: rd):
        with mock.patch.object(replay, "_place", place):
            try:
                replay.detections(night, shared=True)
                failed = False
            except OSError:
                failed = True
        after = replay.detections(night, shared=True)
        check("nothing half made is kept: the next request gives the list a night opened then makes",
              failed and len(after) > 20 and canon(after) == canon(replay.detections(Night(run, world))), (failed, len(after)))
    print("a name or an object given twice (it should not be): every track is compared")
    a, b, c = tr(1, "meteor", 10), tr(2, "noise", 20), tr(3, "star", 30)
    for what, lists in (("a second track of a name that is in the list", [[a, b, c], [a, b, c, dict(b, gend=77)], [a, b, c]]),
                        ("the same object twice in the list", [[a, b, c], [a, b, b, c], [a, c]]),
                        ("two new tracks of the same name", [[a, b], [a, b, tr(5, "noise", 50), tr(5, "noise", 60)], [a, b, c]])):
        one, ref = review.Followed(), review.Followed()
        ref.gen, ref.now = one.gen, ref.now[:-1] + (one.gen,)
        ok, stamps = True, [""]
        for cur in lists:
            one.update(list(cur))
            ref.update(json.loads(json.dumps(cur)))   # other objects: compared track by track
            stamps.append(one.answer("", True)["stamp"])
            ok = ok and one.now[:4] == ref.now[:4] and all(one.answer(s_, True) == ref.answer(s_, True) for s_ in stamps)
        check("%s: as when every track is compared, none lost" % what, ok and len(one.now[1]) == len(lists[-1]), one.now[2])
    print("a track changed after it was given (it never should)")
    fol = review.Followed()
    t1, t2, t3 = tr(1, "meteor", 10), tr(2, "noise", 20), tr(3, "star", 30)
    fol.update([t1, t2, t3])
    s, gen = fol.answer("", True)["stamp"], fol.gen
    t2["gbeg"] = 99   # its place in the list kept is lost
    fol.update([t1, t3])
    w = fol.answer(s, True)
    check("the list is started again: every page is sent everything", fol.gen != gen and "delta" not in w and [t["tid"] for t in w["detected"]] == [1, 3], w)
    print("a page far behind")
    with mock.patch.object(review, "LOG_MAX", 6):
        fol, cur = review.Followed(), [tr(i, "noise", i * 10) for i in range(1, 11)]
        fol.update(list(cur))
        stamps = [fol.answer("", True)["stamp"]]
        for k in range(20):
            cur[k % 10] = dict(cur[k % 10], gend=1000 + k)
            fol.update(list(cur))
            stamps.append(fol.answer("", True)["stamp"])
        ok = all(fol.answer(s, True) == fol.answer(s, True, scan=True) for s in stamps)
        check("what changed is remembered %d changes back; a page further behind gets the same answer, found by looking at every track" % review.LOG_MAX,
              ok and fol.log_from > 0 and len(fol.log) == 6 and fol.answer(stamps[0], True)["uids"] == list(range(1, 11))
              and fol.answer(stamps[10], True)["uids"] == list(range(1, 11)) and fol.answer(stamps[-4], True)["uids"] == [8, 9, 10]
              and fol.answer(stamps[-1], True)["uids"] == [], (fol.log_from, fol.log))


def the_segments(base):
    print("the csv of a segment is looked at once a second: its last frames can be missing for a moment")

    class Clock:
        t, strptime = 2e9, None

        def time(self):
            return self.t

        monotonic = time

        def sleep(self, s):
            pass

    stamp = lambda t_: dt.datetime.fromtimestamp(t_, dt.timezone.utc).strftime("%Y%m%d_%H%M%S.%f")
    for lost_first in (False, True):
        clock, t0 = Clock(), 1.7976e9
        folder = os.path.join(base, "real%d" % lost_first)
        launch = dt.datetime.fromtimestamp(t0, dt.timezone.utc).strftime("%Y%m%d_%H%M%S")
        run, logs = os.path.join(folder, "fmdt", launch + "_run_1"), os.path.join(base, "reallogs%d" % lost_first)
        for d in (run, logs, os.path.join(folder, "meteors")):
            os.makedirs(d)
        for name, text in (("log_path.txt", logs), ("command.txt", "fmdt-detect\n")):
            with open(os.path.join(run, name), "w") as f:
                f.write(text)
        with open(os.path.join(folder, "session_%s.json" % stamp(t0)), "w") as f:
            json.dump({"width": 1, "height": 1, "frame_bytes": 1, "resulting_frame_rate": 25}, f)
        with open(os.path.join(folder, "fmdt_index.csv"), "w") as f:
            f.write("FMDT_Session,FMDT_Frame,Frame_Index,x\n" + "".join("1,%d,%d,1\n" % (k, k) for k in range(400)))

        def segment(first, a, b):
            """Frames a..b-1 added to the segment that starts at frame `first`."""
            path = os.path.join(folder, "seg_" + stamp(t0 + first / 25))
            if a == first:
                with open(path + ".csv", "w") as f:
                    f.write("Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n")
            with open(path + ".bin", "a") as f:
                f.write("x" * (b - a))
            with open(path + ".csv", "a") as f:
                f.write("".join("%s,1,OK,%d,1\n" % (stamp(t0 + g / 25), g) for g in range(a, b)))

        with mock.patch.object(replay, "time", clock):
            night = replay.Night(folder)
            segment(0, 0, 100)
            night.refresh(0)
            night.frame_utc(night.segs[0], 99)   # the live view asks the newest frame: the csv is read now
            clock.t += 0.95
            segment(0, 100, 106)                 # the first segment gets its last frames, the second one starts
            segment(106, 106, 130)
            f0 = 101 if lost_first else 97
            rd = replay.FrameLogReader(run)
            rd.tracks = {1: {"type": "meteor", "f0": f0, "f1": 109, "pts": [(f, 1.0, 2.0) for f in range(f0, 110)], "smin": 1, "smax": 2, "mag": 3.0}}
            rd.touched[1], rd.next, rd.start = None, 126, lambda: None
            short = lambda ts: [(t["gbeg"], t["gend"], len(t["pts"])) for t in ts]
            with mock.patch.dict(replay.READERS, {run: rd}):
                night.refresh(0)
                first = short(replay.detections(night, shared=True))
                clock.t += 2
                rd.next = 200
                later = short(replay.detections(night, shared=True))
                clock.t += 600
                rd.next = 9000
                last = short(replay.detections(night, shared=True))
                fresh = short(replay.detections(replay.Night(folder)))
        want = [(f0, 109, 110 - f0)]
        check("a meteor on frames %d-109, the first segment read before its frames 100-105 came: %s at first, whole 2 s later and from then on"
              % (f0, "not given" if lost_first else "%d points of 13" % first[0][2]),
              first == ([] if lost_first else [(97, 109, 7)]) and later == want and last == want and fresh == want, (first, later, last, fresh))


class Listings:
    """Counts the listings of folders (os.scandir, os.listdir) under a folder while it is open."""

    def __init__(self, under):
        self.under, self.seen = under, []

    def __enter__(self):
        self.real = os.scandir, os.listdir
        os.scandir = lambda p=".": self.note(p) or self.real[0](p)
        os.listdir = lambda p=".": self.note(p) or self.real[1](p)
        return self

    def __exit__(self, *a):
        os.scandir, os.listdir = self.real

    def note(self, p):
        p = os.fspath(p)
        if isinstance(p, str) and p.startswith(self.under):
            self.seen.append(os.path.relpath(p, self.under))


def the_folders(base):
    print("the folders of a night are listed once for a request")
    stamp = lambda t_: dt.datetime.fromtimestamp(t_, dt.timezone.utc).strftime("%Y%m%d_%H%M%S.%f")
    t0 = 1.7976e9
    ids = [dt.datetime.fromtimestamp(t0 + 600 * k, dt.timezone.utc).strftime("%Y%m%d_%H%M%S") for k in range(3)]
    root = os.path.realpath(os.path.join(base, "nights [1]"))   # (a name glob reads as a pattern)
    cam = os.path.join(root, "2026-12-25", "East")
    p = layout.Paths(cam, layout=2)
    for d in (p.recording, p.acquisition, p.config, p.runs, p.clips, os.path.join(base, "framelogs")):
        os.makedirs(d)

    def put(path, text=""):
        with open(path, "w") as f:
            f.write(text)
        return path

    put(os.path.join(root, "2026-12-25", "night.json"), "{}")
    session = lambda t_, **more: put(os.path.join(p.acquisition, "session_%s.json" % stamp(t_)), json.dumps(dict(
        {"width": 1, "height": 1, "frame_bytes": 1, "resulting_frame_rate": 25}, **more)))
    session(t0)
    seg = os.path.join(p.recording, "seg_" + stamp(t0))
    put(seg + ".bin", "x" * 3000)
    put(seg + ".csv", "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n" + "".join(
        "%s,1,OK,%d,1\n" % (stamp(t0 + g / 25), g) for g in range(3000)))
    put(p.fmdt_index, "FMDT_Session,FMDT_Frame,Frame_Index,x\n" + "".join("1,%d,%d,1\n" % (k, k) for k in range(3000)))
    runs = [os.path.join(p.runs, "%s_run_%d" % (i, r)) for i in ids for r in (1, 2)]
    for d in runs:
        os.makedirs(d)
        put(os.path.join(d, "log_path.txt"), os.path.join(base, "framelogs"))
        put(os.path.join(d, "command.txt"), "fmdt-detect --vid-ext-path x\n")
    put(os.path.join(runs[0], "tracks.txt"), "nothing that is a track\n")
    put(os.path.join(runs[1], "tracks.txt"))                                         # empty: the run has not ended
    os.symlink(os.path.join(p.runs, "nowhere"), os.path.join(runs[2], "tracks.txt"))  # a link to nothing
    # what is not a run, in the folder of the runs
    put(os.path.join(p.runs, ids[0] + "_run_7"))                                      # a file named as a run
    os.makedirs(os.path.join(p.runs, "." + ids[0] + "_run_8"))                        # a hidden folder
    os.symlink(runs[0], os.path.join(p.runs, ids[0] + "_run_9"))                      # a link to a run
    os.symlink(os.path.join(p.runs, "nowhere"), os.path.join(p.runs, ids[0] + "_run_10"))
    os.makedirs(os.path.join(p.runs, "other"))
    put(os.path.join(p.runs, "other", "tracks.txt"), "abc")
    put(os.path.join(p.runs, ".hidden"), "x")
    clip = lambda i, run, mid, tid, pre="": put(os.path.join(p.clips, "%s%s_run%d_meteor_%d_track_%d.mp4" % (pre, i, run, mid, tid)))
    for k in range(12):
        clip(ids[2], 2, k, k + 1)
    clip(ids[0], 1, 1, 1, pre="._")           # what macOS leaves on a disk that is not its own: hidden
    put(os.path.join(p.clips, "a.mp4.part"))
    put(os.path.join(p.clips, "b.MP4"))
    os.makedirs(os.path.join(p.clips, "folder.mp4"))

    # what the functions gave before, with glob (the folder of the night escaped, which they did not do)
    esc = glob.escape
    old_runs = lambda launch="*": sorted(x for x in glob.glob(os.path.join(esc(p.runs), launch + "_run_*")) if os.path.isdir(x))
    old_clips = lambda pattern="*.mp4": sorted(glob.glob(os.path.join(esc(p.clips), pattern)))

    def old_tracks():
        out = []
        for x in glob.glob(os.path.join(esc(p.runs), "*", "tracks.txt")):
            try:
                out.append((x, os.path.getsize(x)))
            except OSError:   # (the link to nothing: an error before)
                pass
        return sorted(out)

    for q in (layout.Paths(cam), layout.Paths(cam).looked()):
        kind = "looked at once" if q._seen is not None else "as they are"
        got = [q.run_dirs()] + [q.run_dirs(i) for i in ids] + [q.run_dirs("nothing")]
        want = [old_runs()] + [old_runs(i) for i in ids] + [[]]
        check("the folders of the runs, %s: the same as glob gave (%d, a link to a run among them; not a file, a hidden folder, a link to nothing)"
              % (kind, len(got[0])), got == want and len(got[0]) == 7, (got, want))
        pats = ("*.mp4", "*", "*_run2_*", ".*", "*.MP4", "nothing*")
        got, want = [q.clip_files(x) for x in pats], [old_clips(x) for x in pats]
        check("the clips, %s: the same as glob gave (%d; not the hidden files, unless asked)" % (kind, len(got[0])),
              got == want and len(got[0]) == 13 and len(got[3]) == 1, (got, want))
        got, want = q.tracks_files(), old_tracks()
        check("the tracks.txt of the runs, %s: the same as glob gave (%d, the empty one and the one of another folder too)" % (kind, len(got)),
              got == want and len(got) == 4 and dict(got)[os.path.join(runs[1], "tracks.txt")] == 0, (got, want))
    os.makedirs(os.path.join(base, "videos"))
    check("a night that is not of our files (videos): no detection from FMDT, no error", replay.detections(rmsnight.VideoNight(os.path.join(base, "videos"))) == [])
    gone = layout.Paths(os.path.join(base, "no such night"))
    check("a folder that is not there: nothing, no error", (gone.run_dirs(), gone.clip_files(), gone.tracks_files(), gone.looked().run_dirs()) == ([], [], [], []))

    clock = [100.0]
    with mock.patch("time.monotonic", lambda: clock[0]):
        q = layout.Paths(cam).looked()
        with Listings(cam) as ls:
            before = (q.run_dirs(), q.run_dirs(ids[1]), q.tracks_files(), q.clip_files(), q.clip_files())
            new_clip, new_run = clip(ids[2], 2, 50, 51), os.path.join(p.runs, ids[2] + "_run_3")
            os.makedirs(new_run)
            same = (q.run_dirs(), q.run_dirs(ids[1]), q.tracks_files(), q.clip_files(), q.clip_files())
        check("asked ten times for the runs and the clips: two listings, and what came meanwhile is not seen",
              sorted(ls.seen) == ["fmdt/live", "fmdt/meteor_clips"] and same == before and new_clip not in same[3], ls.seen)
        check("... the same folders asked without looked(): seen", new_clip in layout.Paths(cam).clip_files() and new_run in layout.Paths(cam).run_dirs())
        clock[0] += layout.LOOKED_S / 2
        half = q.clip_files()
        clock[0] += layout.LOOKED_S
        with Listings(cam) as ls:
            late = (q.clip_files(), q.clip_files(), q.run_dirs())
        check("a listing older than %g s is made again (a request that waited for another one)" % layout.LOOKED_S,
              half == before[3] and new_clip in late[0] and new_run in late[2] and sorted(ls.seen) == ["fmdt/live", "fmdt/meteor_clips"], ls.seen)
    os.remove(new_clip)
    os.rmdir(new_run)

    # a whole request of the page that follows the night
    class Host(host.Host):
        def night_roots(self):
            return [(root, "night")]

        def running_night(self):
            return {"running": True, "out": cam}

    readers = {}
    for d in runs:
        rd = readers[d] = replay.FrameLogReader(d)
        rd.start, rd.next = (lambda: None), 2000
    rd.tracks = {k + 1: {"type": "meteor", "f0": 100 * k, "f1": 100 * k + 9, "pts": [(100 * k + f, 1.0, 2.0) for f in range(10)],
                         "smin": 1, "smax": 2, "mag": 3.0} for k in range(15)}
    rd.touched.update(dict.fromkeys(rd.tracks))
    clock, q = [2e9], {"folder": [cam], "all": ["1"]}
    was = host.host()
    host.set_host(Host())
    try:
        with mock.patch.dict(replay.READERS, readers), mock.patch.object(review.time, "time", lambda: clock[0]):
            review.DET_CACHE.pop(cam, None)
            first = review.replay_info(dict(q, since=[""]))

            def request():
                clock[0] += 5
                with Listings(cam) as ls:
                    a = review.replay_info(dict(q, since=[first["stamp"]]))
                return a, sorted(ls.seen)

            a, seen = request()
            two, four = ["fmdt/live", "fmdt/meteor_clips"], ["acquisition", "fmdt/live", "fmdt/meteor_clips", "recording"]
            check("a request of a night of 3 launches and 6 runs lists two folders of the night, each once: the runs and the clips "
                  "(11 listings before: 8, and one for each launch); the sessions and the segments are not listed while none came",
                  seen == two and len(first["detected"]) == 12 and a["detected"] == [], (seen, len(first["detected"])))
            check("the tracks are those a night opened now gives", canon(review.DET_CACHE[cam][1]) == canon(replay.detections(replay.Night(cam)))
                  and sum(1 for t in first["detected"] if t.get("clip")) == 12, len(first["detected"]))
            c17 = clip(ids[2], 2, 60, 14)
            put(os.path.join(runs[4], "tracks.txt"), "no track\n")
            a, seen = request()
            check("a clip that came and a run that ended are seen by the next request, which lists the same two folders",
                  seen == two and [t["clip"] for t in a["detected"]] == [os.path.basename(c17)] and a["delta"], (seen, a["detected"]))
            check("the night does not say it is simulated: its session file does not", first["simulated"] is False and a["simulated"] is False)
            session(t0 + 700, simulated=True)
            a, seen = request()
            check("a session file that says so came: the night is simulated (seen at once: the sessions and the segments are listed again)",
                  a["simulated"] is True and seen == four, seen)
            a, seen = request()
            check("... and no more at the request after", a["simulated"] is True and seen == two, seen)
            check("... as asked without the night (the session files listed and read again)", review.simulated(cam) is True
                  and review.simulated(os.path.join(base, "no such night")) is False)

            # a request that waits for another one, which makes the list meanwhile with a clip this one has not listed
            calls, real_det = [], replay.detections

            class Waited:
                def __enter__(self):
                    self.clip = clip(ids[2], 2, 61, 15)
                    kept = review.DET_CACHE[cam]
                    other = layout.Paths(cam)
                    sig = (tuple(other.tracks_files()), (len(other.clip_files()), replay.UPGRADE["done"], review.get_night(cam).idx.epoch),
                           int(clock[0] / 5), None)
                    review.DET_CACHE[cam] = (sig, kept[2].update(real_det(review.get_night(cam), 15, shared=True)), kept[2])

                def __exit__(self, *a):
                    pass

            def detections(n, margin, shared=False, paths=None, idx=None):
                calls.append(paths.clip_files())
                return real_det(n, margin, shared=shared, paths=paths, idx=idx)

            clock[0] += 5
            with mock.patch.object(review, "DET_LOCK", Waited()), mock.patch.object(replay, "detections", detections):
                b = review.replay_info(dict(q, since=[a["stamp"]]))
            check("a request that waited for another one gives the list that one made: it does not make it again from the files it listed before",
                  calls == [] and [t["clip"] for t in b["detected"]] == ["%s_run2_meteor_61_track_15.mp4" % ids[2]], (calls, b["detected"]))
            check("... and the list is still the one a night opened now gives", canon(review.DET_CACHE[cam][1]) == canon(real_det(replay.Night(cam))))

            # ... or the other request made the list just after this one listed the clips, before it looked at the list kept
            real_clips, once = layout.Paths.clip_files, [True]

            def clip_files(self, pattern="*.mp4"):
                out = real_clips(self, pattern)
                if once and self._seen is not None:
                    once.clear()
                    clip(ids[2], 2, 62, 13)
                    review.replay_info(dict(q, since=[b["stamp"]]))
                return out

            clock[0] += 5
            with mock.patch.object(layout.Paths, "clip_files", clip_files), mock.patch.object(replay, "detections", detections):
                d = review.replay_info(dict(q, since=[b["stamp"]]))
            check("... the same: the list is made once, by the other one, and this request gives it with the clip it had not listed",
                  len(calls) == 1 and [t["clip"] for t in d["detected"]] == ["%s_run2_meteor_62_track_13.mp4" % ids[2]] and d["gone"] == [], (len(calls), d))
    finally:
        host.set_host(was)
        review.DET_CACHE.pop(cam, None)
        review.NIGHTS.pop(cam, None)


def the_blocks(base):
    """fmdt_index.csv: the block of each launch, found by the time of its first row. A launch whose camera never opened
    wrote no block, a driver started while FMDT was stopped wrote one and has no run folder. By rank when the times
    cannot tell."""
    head = "FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black\n"
    row = lambda s, f, fi, t: "%d,%d,%d,%d,%s,0,3\n" % (s, f, fi, fi, t)
    p = os.path.join(base, "fmdt_index.csv")
    with open(p, "w") as f:
        f.write(head + row(1, 0, 10, "20261220_200010.500000") + row(1, 1, 11, "20261220_200010.600000")
                + row(2, 0, 40, "20261220_203000.000000"))
    t = lambda hms: replay.ts("20261220", hms)
    idx = replay.FmdtIndex(p)
    check("one launch, one block", idx.blocks_of([t("200000")]) == [0] and idx.fi(0, 1, 1) == 11 and idx.fi(0, 2, 0) == 40)
    check("the time of the first row of a block is read", abs(idx.t0[0] - (t("200010") + 0.5)) < 1e-6, idx.t0)
    # a second launch whose camera never opened (run folders, no block), then a third one
    with open(p, "a") as f:
        f.write(head + row(1, 0, 900, "20261220_220005.000000"))
    idx.checked = 0.0
    three = [t("200000"), t("210000"), t("220000")]
    check("a launch without block: the launches after it keep their own block", idx.blocks_of(three) == [0, None, 1], idx.blocks_of(three))
    check("... and the frames of the third launch are those of its block", idx.fi(idx.blocks_of(three)[2], 1, 0) == 900)
    check("a launch named up to a second after the first row of its block (two clocks read): still this launch",
          idx.blocks_of([t("200011"), t("210000"), t("220006")]) == [0, None, 1])
    with open(p, "a") as f:   # the camera opened while FMDT was stopped: a header, no row, no run folder
        f.write(head)
    idx.checked = 0.0
    check("a block without row and without launch: as many blocks as launches, and still by the times",
          idx.blocks_of(three) == [0, None, 1], idx.blocks_of(three))
    check("a launch that wrote no row yet has no block", idx.blocks_of(three + [t("230000")]) == [0, None, 1, None])
    check("blocks from before every launch (another clock): by rank", idx.blocks_of([t("230000"), t("235000")]) == [0, 1])
    check("two blocks for one launch (the times cannot tell): by rank", idx.blocks_of([t("200000"), t("230000")]) == [0, 1])
    bad = os.path.join(base, "fmdt_index_bad.csv")
    with open(bad, "w") as f:
        f.write(head + row(1, 0, 10, "not a time") + head + row(1, 0, 20, "20261220_220005.000000"))
    check("a time that cannot be read: by rank, as before", replay.FmdtIndex(bad).blocks_of(three) == [0, 1, 2])
    check("no index: by rank", replay.FmdtIndex(os.path.join(base, "none.csv")).blocks_of(three) == [0, 1, 2])
    cut = os.path.join(base, "fmdt_index_cut.csv")   # the power was cut in the middle of a row: the next header follows it
    with open(cut, "w") as f:
        f.write(head + row(1, 0, 10, "20261220_200010.500000") + "1,1,11,11,2026" + head + row(1, 0, 900, "20261220_220005.000000"))
    idx = replay.FmdtIndex(cut)
    check("a header after half a row is seen: the rows after it are another block",
          idx.blocks_of(three) == [0, None, 1] and idx.fi(1, 1, 0) == 900 and idx.fi(0, 1, 1) is None, (idx.blocks_of(three), idx.data))


def main():
    base = tempfile.mkdtemp(prefix="mllist_")
    replay.set_follow(True)
    try:
        the_reader(base)
        the_night(base)
        the_runs(base)
        the_segments(base)
        the_folders(base)
        the_blocks(base)
    finally:
        replay.set_follow(False)
        shutil.rmtree(base, ignore_errors=True)
    print("\n%d checks, %d failed" % (CHECKS[0], CHECKS[1]))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
