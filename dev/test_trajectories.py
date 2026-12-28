#!/usr/bin/env python3
"""The trajectories of a finished run of FMDT are built again from its packed logs (frame_logs.logz) when
trajectories.json and the frame files are not there: python3 dev/test_trajectories.py

A made-up run (frame logs as FMDT writes them: RoIs, associations, tracks that get their id a few frames after
their start), in a temporary folder. Nothing of a real night is read."""
import os
import random
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import logz, replay  # noqa: E402

CHECKS = [0, 0]
RUN = "20261213_174951_run_1"
ENDED = "# Tracks statistics:\n# -> Processed frames = 400\n# End of the program, exiting.\n"


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:300]) if not ok and detail else ""))


def roi_table(frame, tag, rois):
    out = "# Frame n°%05d (%s) -- Regions of interest (RoI) [%d]:\n" % (frame, tag, len(rois))
    out += "#   ID ||  Track      ||     Bounding Box     || Surface ||    Center     || Magnitude\n"
    for i, (tid, typ, x, y, surf, mag) in enumerate(rois):
        out += "%6d || %4s | %6s || %4d | %4d | %4d | %4d || %5d | - || %9.3f | %9.3f || %s\n" % (
            i + 1, tid or "-", typ if tid else "-", x - 2, x + 2, y - 2, y + 2, surf, x, y, mag)
    return out


def make_logs(folder, frames=400, seed=3, skip=()):
    """Frame logs of a run: objects that cross the image; a track id comes 3 frames after the start of an object."""
    rnd = random.Random(seed)
    objs = []
    for k in range(60):
        typ = ("meteor", "star", "noise")[k % 3]
        f0 = rnd.randrange(0, frames - 5)
        objs.append({"tid": k + 1, "type": typ, "f0": f0, "f1": min(frames - 1, f0 + rnd.randrange(4, 30 if typ == "meteor" else 260)),
                     "x": rnd.uniform(50, 1800), "y": rnd.uniform(50, 1100), "vx": rnd.uniform(-6, 6), "vy": rnd.uniform(-6, 6)})
    os.makedirs(folder)
    prev = []
    for n in range(frames):
        cur = []
        for o in objs:
            if o["f0"] <= n <= o["f1"]:
                d = n - o["f0"]
                mag = "-" if o["type"] == "noise" else "%.4f" % (9 - (d % 7) * 0.3)
                cur.append((o["tid"], (o["tid"] if d >= 3 else 0, o["type"], o["x"] + o["vx"] * d, o["y"] + o["vy"] * d, 5 + (d * o["tid"]) % 40, mag)))
        rnd.shuffle(cur)   # the RoI ids of a frame have nothing to do with the tracks
        text = roi_table(n, "t-1", [r for _, r in prev]) + "#\n" + roi_table(n, "t", [r for _, r in cur])
        text += "#\n# Associations [%d]:\n# RoI (t-1) | RoI (t) || Distance\n" % len(cur)
        where = {key: i + 1 for i, (key, _) in enumerate(prev)}
        for i, (key, _) in enumerate(cur):
            if key in where:
                text += "%6d | %6d || %7.3f\n" % (where[key], i + 1, 1.5)
        text += "#\n# Motion:\n# theta | tx | ty\n  0.001 | 0.2 | 0.1\n#\n# Tracks [%d]:\n" % len(cur)
        if n not in skip:
            with open(os.path.join(folder, logz.file_name(n)), "w") as f:
                f.write(text)
        prev = cur


def make_run(base, name, ended=True, **kw):
    """A run folder and its log folder, as a night has them. Returns (run folder, log folder)."""
    run, logs = os.path.join(base, name, "night", "fmdt", "live", RUN), os.path.join(base, name, "internal", RUN, "log")
    os.makedirs(run)
    make_logs(logs, **kw)
    with open(os.path.join(run, "log_path.txt"), "w") as f:
        f.write(logs + "\n")
    with open(os.path.join(run, "tracks.txt"), "w") as f:
        f.write("# Tracks [0]:\n" + (ENDED if ended else ""))
    return run, logs


def read_all(run, budget=20000, limit=100000):
    """A new reader of the run, stepped until it is complete or reads nothing more."""
    r = replay.FrameLogReader(run)
    for _ in range(limit):
        if r.complete or not r.step(budget):
            break
    return r


def traj(run):
    try:
        with open(os.path.join(run, replay.TRAJ_FILE), "rb") as f:
            return f.read()
    except OSError:
        return None


def reference(run):
    """trajectories.json made from the frame files, then put aside as trajectories.json.bak. Returns its bytes."""
    r = read_all(run)
    assert r.complete and not r.from_packed, "the reference is read from the frame files"
    replay._save_trajectories(run, r)
    ref = traj(run)
    os.rename(os.path.join(run, replay.TRAJ_FILE), os.path.join(run, replay.TRAJ_FILE + ".bak"))
    return ref, r


def rebuilt(run, budget=20000):
    r = read_all(run, budget)
    if r.complete:
        replay._save_trajectories(run, r)
    return r


def placed_once():
    """The page asks the detections of a running night every 5 s: a track that has ended is placed on the timeline
    once, not at each request (replay._detections). A night made of what that function asks, nothing on a disk."""
    print("a run still going on: a track that has ended is placed on the timeline once")
    from unittest import mock

    class Paths:
        def looked(self):
            return self

        def run_dirs(self, launch=None):
            return ["/none/L_run_1"]

        def clip_files(self, pattern=None):
            return []

    class Index:
        def blocks_of(self, utcs):
            return list(range(len(utcs)))

        def fi(self, block, session, frame):
            return 1000 + frame          # the frame of FMDT -> the Frame_Index of the acquisition

    class Night:
        folder, segs, paths, fidx = "/none", [], Paths(), Index()
        idx = replay.Index([], [], 0, 1)

        def __init__(self):
            self.calls, self.stored = 0, 1200    # Frame_Index below `stored` are in the segments

        def refresh(self, max_age=1.0):
            pass

        def look(self, max_age=1.0):
            return self.idx

        def _paths(self):
            return self.paths

        def launches(self, paths=None):
            return [("L", 0.0)]

        def g_from_fi(self, lutc, nxt, fi, idx=None):
            self.calls += 1
            return fi - 1000 if fi < self.stored else None

        def fi_range(self, lutc, nxt, idx=None):
            return (1000, self.stored - 1)

    class Reader:
        tracks = []

        def changed(self, since, also, clip_tids, min_len=None, no_clips=False):   # every track at each request
            return {t["tid"]: dict(t, pts=list(t["pts"])) for t in self.tracks}, 0

    line = lambda f0, f1: [(f, 10.0 + f, 20.0) for f in range(f0, f1 + 1)]
    tr = lambda tid, typ, f0, f1, **k: dict({"tid": tid, "type": typ, "f0": f0, "f1": f1, "pts": line(f0, f1), "mag": 3.0}, **k)
    night, rd = Night(), Reader()
    made = lambda: night._listing.runs["/none/L_run_1"].made   # the tracks kept as they were placed (replay.Listing)
    rd.tracks = [tr(1, "meteor", 10, 40), tr(2, "noise", 20, 150), tr(3, "star", 5, 190, ongoing=True)]
    with mock.patch.object(replay, "_exact_run", lambda *a: None), mock.patch.object(replay, "frame_log_reader", lambda d: rd), \
            mock.patch.object(replay.layout, "run_writes_clips", lambda d: False):
        first, n1 = replay.detections(night), night.calls
        again, n2 = replay.detections(night), night.calls - n1
        check("the same detections at the second request", again == first and [t["tid"] for t in first] == [3, 1, 2], [t["tid"] for t in first])
        check("only the track still followed is placed again (%d lookups, then %d)" % (n1, n2), 0 < n2 < n1 / 2 and set(made()) == {1, 2},
              (n1, n2, list(made())))
        check("a noise track is sent with %d points at most, a meteor with all of them" % replay.PTS_SENT,
              len(first[2]["pts"]) == replay.PTS_SENT and len(first[1]["pts"]) == 31 and first[1]["pts"][0] == [10, 20.0, 20.0])
        kept = dict(made())
        del night._listing
        check("placed again from nothing: the same", replay.detections(night) == first and made() == kept)
        again[1]["clip"] = "changed by the caller"
        check("what a caller changes in its copy is not kept", "clip" not in replay.detections(night)[1])
        # a track whose last frames are not stored yet is not kept: it is placed again once they are
        rd.tracks.append(tr(4, "meteor", 180, 230))
        part = next(t for t in replay.detections(night) if t["tid"] == 4)
        check("a track whose end is not stored yet: its points so far, not kept", part["gend"] == 199 and len(part["pts"]) == 20 and 4 not in made(),
              (part["gend"], len(part["pts"])))
        night.stored = 2000
        whole = next(t for t in replay.detections(night) if t["tid"] == 4)
        check("... placed again once it is, whole, and kept", whole["gend"] == 230 and len(whole["pts"]) == 51 and 4 in made())
        # the same track read further by the logs (a longer one under the same id): placed again
        rd.tracks[1] = tr(2, "noise", 20, 170)
        check("a track the logs give longer is placed again", next(t for t in replay.detections(night) if t["tid"] == 2)["gend"] == 170)
        rd.tracks[2] = tr(3, "star", 5, 260)   # no longer followed: kept from now on
        n0 = night.calls
        end = replay.detections(night)
        n1 = night.calls - n0
        replay.detections(night)
        check("once every track has ended, nothing is placed again (%d lookups, then %d)" % (n1, night.calls - n0 - n1), n1 > 0 and night.calls - n0 - n1 == 0
              and "ongoing" not in next(t for t in end if t["tid"] == 3))


def main():
    base = tempfile.mkdtemp(prefix="mltraj_")
    replay.set_traj_dir(replay.TRAJ_IN_RUN)
    replay.set_follow(True)
    try:
        print("the reference, from the frame files")
        run, logs = make_run(base, "a")
        ref, r0 = reference(run)
        types = sorted(set(t["type"] for t in r0.tracks.values()))
        check("60 tracks of the 3 types, 400 frames read", len(r0.tracks) == 60 and types == ["meteor", "noise", "star"] and r0.next == 400,
              (len(r0.tracks), types, r0.next))
        check("a track starts before the frame where it got its id", all(t["pts"] if "pts" in t else True for t in r0.tracks.values())
              and sum(1 for k, t in r0.tracks.items() if t["f0"] < t["f1"]) == 60)
        check("trajectories.json written, %d bytes" % len(ref or b""), bool(ref) and len(ref) > 2000)

        print("frame files there and packed logs there: the frame files are read")
        logz.pack(logs, os.path.join(run, logz.NAME), block_frames=50)
        r = rebuilt(run)
        check("read from the frame files", r.complete and r.next == 400 and r.from_packed == 0, (r.next, r.from_packed))
        check("same trajectories.json", traj(run) == ref)
        os.remove(os.path.join(run, replay.TRAJ_FILE))

        print("no log_path.txt (the night was migrated): the packed logs are read")
        os.remove(os.path.join(run, "log_path.txt"))
        r = rebuilt(run)
        check("read from frame_logs.logz, complete", r.complete and r.from_packed == 400 and r.next == 400, (r.complete, r.next, r.bad))
        check("trajectories.json is the same, byte for byte", traj(run) == ref)
        with open(os.path.join(run, replay.TRAJ_FILE + ".bak"), "rb") as f:
            check("trajectories.json.bak not touched", f.read() == ref)
        for budget in (1, 7, 50, 51, 399, 400, 401):
            os.remove(os.path.join(run, replay.TRAJ_FILE))
            r = rebuilt(run, budget)
            check("in steps of %d frames: the same" % budget, r.complete and r.next == 400 and traj(run) == ref, (r.complete, r.next))
        os.remove(os.path.join(run, replay.TRAJ_FILE))

        print("log_path.txt names a folder that is not there (another machine)")
        with open(os.path.join(run, "log_path.txt"), "w") as f:
            f.write(os.path.join(base, "nowhere") + "\n")
        r = rebuilt(run)
        check("read from frame_logs.logz: the same", r.complete and r.from_packed == 400 and traj(run) == ref, r.from_packed)
        os.remove(os.path.join(run, replay.TRAJ_FILE))

        print("the log folder is there, some of its files are gone")
        part = os.path.join(base, "part")
        shutil.copytree(logs, part)
        for n in range(120, 400):
            os.remove(os.path.join(part, logz.file_name(n)))
        with open(os.path.join(run, "log_path.txt"), "w") as f:
            f.write(part + "\n")
        r = rebuilt(run)
        check("120 frames from the files, the others from frame_logs.logz: the same", r.complete and r.next == 400 and r.from_packed == 280 and traj(run) == ref,
              (r.complete, r.next, r.from_packed))
        os.remove(os.path.join(run, replay.TRAJ_FILE))
        shutil.rmtree(part)
        os.mkdir(part)
        r = rebuilt(run)
        check("empty log folder: not taken for a run without frames, read from frame_logs.logz", r.complete and r.next == 400 and traj(run) == ref,
              (r.complete, r.next))
        os.remove(os.path.join(run, replay.TRAJ_FILE))
        os.remove(os.path.join(run, "log_path.txt"))

        print("the application: run_trajectories builds the file again in the background")
        replay.READERS.clear()
        first = replay.run_trajectories(run)
        t0 = time.time()
        got = first
        while got is None and time.time() - t0 < 30:
            time.sleep(0.05)
            got = replay.run_trajectories(run)
        check("nothing known at the first call, then the trajectories", first is None and got is not None and got.complete, (first, got))
        t0 = time.time()
        while traj(run) != ref and time.time() - t0 < 10:
            time.sleep(0.05)
        check("trajectories.json written again, the same", traj(run) == ref)
        check("what is in memory are the saved trajectories", isinstance(replay.READERS.get(run), replay.SavedTracks))
        done, last = got.finished({1})
        check("60 tracks given to the page", len(done) == 60, len(done))

        print("a run that writes no clip: a meteor is given once FMDT has not seen it for a while")
        live = replay.FrameLogReader.__new__(replay.FrameLogReader)   # the tracks as the reader holds them, no thread
        live.lock, live.last_seen, live.next = threading.Lock(), 0, 101
        mk = lambda typ, f0, f1: {"type": typ, "f0": f0, "f1": f1, "pts": [(f0, 1.0, 1.0), (f1, 2.0, 2.0)]}
        live.tracks = {1: mk("meteor", 10, 20), 2: mk("meteor", 80, 95), 3: mk("meteor", 60, 85), 4: mk("noise", 5, 9)}
        tids = lambda **k: sorted(t["tid"] for t in live.finished(set(), **k)[0])
        check("with clips, as before: no meteor without its clip", tids() == [4], tids())
        check("without clips: the meteors FMDT left 15 frames ago or more, not the one still going on", tids(no_clips=True) == [1, 3, 4], tids(no_clips=True))
        check("a meteor with its clip is given in both cases", sorted(t["tid"] for t in live.finished({2})[0]) == [2, 4])
        os.remove(os.path.join(run, replay.TRAJ_FILE))

        print("an application that computes nothing (the catalog): nothing read, nothing written")
        replay.READERS.clear()
        replay.set_follow(False)
        replay.set_traj_dir(None)
        got = replay.run_trajectories(run)
        time.sleep(0.3)
        check("no trajectories, no file", got is None and traj(run) is None and not replay.READERS.get(run))
        replay.set_follow(True)
        replay.set_traj_dir(replay.TRAJ_IN_RUN)

        print("packed logs that cannot be trusted: nothing is saved")
        good = os.path.join(run, logz.NAME)
        with open(good, "rb") as f:
            data = f.read()
        os.rename(good, good + ".good")
        with open(good, "wb") as f:   # cut: no footer
            f.write(data[:len(data) * 2 // 3])
        r = rebuilt(run)
        check("cut file (no footer): not read", not r.complete and r.next == 0 and traj(run) is None, (r.complete, r.next))
        with open(good, "wb") as f:   # whole, one byte of a block changed
            f.write(data[:len(data) // 2] + bytes([data[len(data) // 2] ^ 0x55]) + data[len(data) // 2 + 1:])
        r = rebuilt(run)
        check("damaged block: reading stopped, not complete, no file", not r.complete and bool(r.bad) and traj(run) is None, (r.complete, r.bad))
        check("... and not tried again", r.step() == 0 and not r.complete)
        with open(good, "wb") as f:
            f.write(b"not a logz file at all, but long enough to hold a header of 32 bytes")
        r = rebuilt(run)
        check("not a .logz file: not read", not r.complete and bool(r.bad) and traj(run) is None, r.bad)
        os.remove(good)
        os.rename(good + ".good", good)
        r = rebuilt(run)
        check("the good file back: the same trajectories.json", r.complete and traj(run) == ref)
        os.remove(os.path.join(run, replay.TRAJ_FILE))

        print("a run that has not ended")
        with open(os.path.join(run, "tracks.txt"), "w") as f:
            f.write("# Tracks [0]:\n")
        r = rebuilt(run)   # (a run that was killed writes no closing line: its closed packed logs tell that it ended)
        check("no closing line of FMDT, but its packed logs are closed: it has ended, they are read", r.complete and r.from_packed > 0 and traj(run) == ref)
        os.remove(os.path.join(run, replay.TRAJ_FILE))
        with open(good, "rb") as f:
            whole = f.read()
        with open(good, "wb") as f:
            f.write(whole[:-8])   # being written, or cut: no footer
        r = rebuilt(run)
        check("packed logs that are not closed are not read", not r.complete and r.from_packed == 0 and r.next == 0 and traj(run) is None)
        with open(good, "wb") as f:
            f.write(whole)

        print("frames missing in the middle (FMDT never does it): both readings stop at the same frame")
        run, logs = make_run(base, "gap", skip=range(200, 230))
        ref2, r0 = reference(run)
        check("the frame files are read up to frame 199", r0.next == 200, r0.next)
        logz.pack(logs, os.path.join(run, logz.NAME), block_frames=64)
        os.remove(os.path.join(run, "log_path.txt"))
        r = rebuilt(run)
        check("the packed logs too, same trajectories.json", r.complete and r.next == 200 and traj(run) == ref2 and ref2 != ref, (r.complete, r.next))

        print("the default block size (250 frames), 1000 frames")
        run, logs = make_run(base, "big", frames=1000, seed=11)
        ref3, r0 = reference(run)
        logz.pack(logs, os.path.join(run, logz.NAME))
        shutil.rmtree(logs)
        r = rebuilt(run, 500)
        check("log folder removed: read from frame_logs.logz, the same", r.complete and r.from_packed == 1000 and traj(run) == ref3, (r.complete, r.next))
        placed_once()
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\n%d checks, %d failed" % (CHECKS[0], CHECKS[1]))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
