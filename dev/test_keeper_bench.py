#!/usr/bin/env python3
"""The bench of the keeper, in witness mode and in the mode that removes: many launches made up at random, each played with a keeper that is
killed and started again at random moments, with runs of FMDT that are killed, holes, frames that were not stored,
logs without their table, labels, and ends that are not clean (a driver killed, an index and logs that do not lose
the same end).

    python3 dev/test_keeper_bench.py [--nights 40] [--seed 1] [-v]

For each launch: the keeper never fails; every event reads back as its sheet says and no frame is in two events;
what the keeper wrote turn after turn is what a keeper that comes after the launch writes in one turn; every
meteor of the scenario that FMDT was given and examined is in an event with its margin; at no turn a segment
"would go" while a frame of it that is kept in the end was in no event, nor does one that holds a frame of a
meteor or of a label that is in no event; nothing of recording/ changed. The scenario is known (a seed): a night
that fails is played again with --seed and --nights.

Each launch is then played once more, the same to the last move, with a keeper that removes (mode "meteors", asked
to drain the launch or not): the same is asked, and "would go" is then "went or would go", so no segment ever goes
while it holds a frame kept in the end that is in no event; what is left of recording/ did not change; each segment
that went has its .csv and its line in the register; the reader of the night gives every frame its number as before;
and the frames in its events are exactly the ones the witness kept (a frame that went without an event would be missing).
"""

import argparse
import json
import os
import random
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.recording import events, keep, keeper, removed, replay  # noqa: E402
import test_keeper as tkp  # noqa: E402

FAILS = []
N = [0]
TOTALS = {}      # seed -> the frames of the night played with a witness
STATS = [0, 0]   # the segments that went, of how many, in the nights played with a keeper that removes
MARGIN, HOLE = 10, 25   # frames (0.4 s and 1 s at 25 frames per second)


def check(what, ok, detail=""):
    N[0] += 1
    if not ok or "-v" in sys.argv:
        print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:700]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


def scenario(rnd):
    """A launch: {"frames", "skip": frames that were not stored, "runs": [{"a", "b" (the frames it is given), "end":
    "ended"/"killed"/"running", "meteors": [(first, last)], "blind": frames whose log has no table, "pack"}],
    "labels": [(first, last)], "packed", "end": how the launch ends}."""
    frames = rnd.randrange(3, 9) * tkp.SEG + rnd.choice((0, 0, 37, 99))
    sc = {"frames": frames, "packed": rnd.random() < 0.7, "runs": [], "labels": [],
          # (never the first frame of a segment: a driver names and announces a segment after the first frame it writes there)
          "skip": set(fi for fi in rnd.sample(range(1, frames), rnd.choice((0, 0, 0, 1, 3))) if fi % tkp.SEG),
          "end": rnd.choice(("closed", "closed", "driver gone", "cut"))}
    a = rnd.choice((0, 3, 12, 60))
    while a < frames - 20 and len(sc["runs"]) < 6:
        b = min(frames, a + rnd.randrange(20, 400))
        last = b >= frames - 20
        run = {"a": a, "b": b, "end": "running" if last and rnd.random() < 0.3 else rnd.choice(("ended", "ended", "killed")),
               "meteors": [], "blind": set(), "pack": rnd.random() < 0.4}
        x = a + rnd.randrange(0, 40)
        while x < b - 3:
            y = min(b - 1, x + rnd.randrange(3, 40))
            run["meteors"].append((x, y))
            x = y + rnd.randrange(8, 200)
        if rnd.random() < 0.3:
            z = rnd.randrange(a, b)
            run["blind"] = set(range(z, min(b, z + rnd.randrange(1, 6))))
        sc["runs"].append(run)
        a = b + rnd.choice((0, 0, 4, 20, 40, 150))
    if rnd.random() < 0.3:
        x = rnd.randrange(0, frames - 5)
        sc["labels"].append((x, min(frames - 1, x + rnd.randrange(1, 130))))
    return sc


def given(sc, run):
    """The Frame_Index run `run` is given: its range less what the driver did not store... the driver gives FMDT
    what it stores (a frame it could not store is not given either)."""
    return [fi for fi in range(run["a"], run["b"]) if fi not in sc["skip"]]


def play(rnd, sc, L, steps):
    """Plays the scenario on launch L, calling steps() at random moments. Returns the snapshots."""
    def record(upto):
        if upto > L.frames:
            L.record(min(sc["frames"], upto), skip=sc["skip"])

    for i, run in enumerate(sc["runs"], 1):
        if run["a"] > L.frames:
            record(run["a"])
            steps()
        L.seen = {}
        L.run(i)
        seen = {}
        for k, (x, y) in enumerate(run["meteors"]):
            for fi in range(x, y + 1):
                seen.setdefault(fi, []).append((10 + k, "meteor"))
        for fi in range(run["a"], run["b"]):
            seen.setdefault(fi, []).append((2, "star"))
        fis = given(sc, run)
        j = 0
        while j < len(fis):
            n = rnd.randrange(1, 120)
            part = fis[j:j + n]
            j += n
            record(part[-1] + 1 + rnd.choice((0, 0, 30)))
            plain = [fi for fi in part if fi not in run["blind"]]
            if len(plain) == len(part):
                L.fmdt(i, part, seen)
            else:
                for fi in part:
                    L.fmdt(i, [fi], seen, table=fi not in run["blind"])
            if rnd.random() < 0.6:
                steps()
        if run["end"] != "running":
            L.end_run(i, run["end"], clean=run["end"] == "ended", pack=run["pack"])
            steps()
    record(sc["frames"])
    steps()
    if rnd.random() < 0.5:
        L.note(detection={"state": "given_up"})
        steps()


def finish(rnd, sc, L):
    """The end of the launch. Returns what the end took away: {"rows": rows of the index lost, "logs": logs lost}."""
    lost = {"rows": 0, "logs": 0}
    if sc["end"] == "closed":
        for i, run in enumerate(sc["runs"], 1):
            if run["end"] == "running":
                L.end_run(i, "ended", clean=True, pack=run["pack"])
        L.over()
        return lost
    # a driver that is killed: its last segment keeps no footer, the record of the launch is not closed
    L.close()   # (its files are whole all the same: a torn segment is another test)
    L.note(driver={"sid": 0x7ffffff0})
    if sc["end"] == "cut" and sc["runs"]:   # the index and the logs do not lose the same end
        i = len(sc["runs"])
        d = os.path.join(L.p.runs, "%s_run_%d" % (L.name, i))
        with open(os.path.join(d, "log_path.txt")) as f:
            logs = f.read().strip()
        if rnd.random() < 0.5 and os.path.isdir(logs):
            names = sorted(n for n in os.listdir(logs) if n.endswith(".txt"))
            k = min(len(names), rnd.randrange(1, 8))
            for n in names[len(names) - k:]:
                os.remove(os.path.join(logs, n))
            lost["logs"] = k
        else:
            with open(L.p.fmdt_index, "rb") as f:
                lines = f.read().split(b"\n")
            k = min(max(0, len(lines) - 3), rnd.randrange(1, 8))
            with open(L.p.fmdt_index, "wb") as f:
                f.write(b"\n".join(lines[:len(lines) - 1 - k]) + b"\n")
            lost["rows"] = k
    return lost


def one(base, seed, remove=False, witness=None):
    """Plays night `seed`; returns the Frame_Index in its events. witness: what the same night played with a keeper
    that removes nothing left in its events."""
    rnd = random.Random(seed)
    sc = scenario(rnd)
    L = tkp.Launch(os.path.join(base, "n%d" % seed), packed=sc["packed"], mode="meteors" if remove else "full")
    drain = seed % 3 != 0
    if sc["labels"]:
        os.makedirs(L.p.ground_truth)
        with open(L.p.gt_file, "w") as f:
            json.dump({"entries": [{"id": "l%d" % i, "class": "meteor", "seg_beg": "seg_" + tkp.ut(a - a % tkp.SEG), "k_beg": a % tkp.SEG,
                                    "seg_end": "seg_" + tkp.ut(b - b % tkp.SEG), "k_end": b % tkp.SEG} for i, (a, b) in enumerate(sc["labels"])]}, f)
    said, snaps, state = [], [], {"k": None, "kills": 0}
    buf = rnd.choice((0.0, 0.0, 4.0))

    def fresh():
        state["k"] = keeper.Keeper(L.folder, L.n, margin_s=MARGIN / tkp.FPS, hole_s=HOLE / tkp.FPS, buffer_s=buf, say=said.append,
                                   boot="boot-1", grace_s=0.0, remove=remove, drain=drain)

    def went():   # the segments that would go, and the ones that went
        return {s for s, w in tkp.would(L).items() if w} | set(tkp.gone(L))

    def steps():
        if state["k"] is None or rnd.random() < 0.15:   # the keeper is killed and another one starts
            state["kills"] += state["k"] is not None
            if state["k"] is not None and rnd.random() < 0.3 and os.path.isdir(L.p.events):   # (while it wrote an event)
                with open(os.path.join(L.p.events, "evt_%s_L1_F%d.binz.part" % (tkp.ut(7), 7)), "w") as f:
                    f.write("half")
            fresh()
        if rnd.random() < 0.8:
            t = state["k"].step()
            snaps.append((went(), list(state["k"].have or []), t))

    before = None
    try:
        play(rnd, sc, L, steps)
        lost = finish(rnd, sc, L)
        before = L.images()
        if state["k"] is None or lost["rows"] or lost["logs"]:   # (a power cut: no keeper lives through it)
            fresh()
        total = replay.Night(L.folder)
        total.look(0)
        went_before = tkp.gone(L)
        for _ in range(3):
            t = state["k"].step()
            snaps.append((went(), list(state["k"].have or []), t))
    except Exception:   # noqa: BLE001 (the bench says which night)
        import traceback
        check("night %d: the keeper never fails" % seed, False, traceback.format_exc()[-600:])
        return
    tag = "night %d%s (%d frames, %d runs, end: %s, %d keepers killed)" % (seed, (", removing%s" % ("" if drain else ", not drained")) if remove else "",
                                                                          sc["frames"], len(sc["runs"]), sc["end"], state["kills"])
    check(tag + ": the last turn is done, the launch is over, nothing is missing",
          t["ok"] and t["over"] and not t["missing"] and not t["unread"], (t, said[-3:]))
    try:
        names = events.names(L.p.events) if os.path.isdir(L.p.events) else []
        sheets = [events.verify(L.p.events, n, deep=True) for n in names]
        kept = L.kept() if names else []
        ok = sum(s["frames"] for s in sheets) == keep.count(kept) or bool(sc["skip"])
        frames = sorted(x[1] for n, s in zip(names, sheets) for x in events._rows(os.path.join(L.p.events, n + ".csv"), s["frames"], True)[1])
        check(tag + ": every event reads back as its sheet says, no frame is in two events, no leftover",
              ok and len(frames) == len(set(frames)) and events.leftovers(L.p.events) == [] if names else True, len(frames) - len(set(frames)))
    except events.EventError as err:
        check(tag + ": every event reads back as its sheet says", False, err)
        return
    have = keep.ranges(frames)
    late = os.path.join(base, "late%d" % seed)
    if remove:
        # what went: its .csv is there, its line of the register says what it held; what is left did not change;
        # the reader of the night gives every frame the number it had
        reg, out = removed.read(L.p.removed) if os.path.exists(L.p.removed) else {}, tkp.gone(L)
        rows = {}
        for s in out:
            with open(os.path.join(L.p.recording, s + ".csv")) as f:
                rows[s] = [int(x.split(",")[3]) for x in f.read().splitlines()[1:]]
        after = L.images()
        night = replay.Night(L.folder)
        night.look(0)
        check(tag + ": each segment that went has its .csv and its line in the register, what is left of recording/ did not change, "
              "and the reader of the night gives every frame its number as before",
              all(s in reg and reg[s]["launch"] == 1 and reg[s]["frames"] == len(rows[s]) and (reg[s]["first"], reg[s]["last"]) == (rows[s][0], rows[s][-1]) for s in out)
              and all(h == after[n] for n, h in before.items() if n in after)
              and set(after) == set(before) - {n for n in before if n.rsplit(".", 1)[0] in out and not n.endswith(".csv")}
              and night.total == total.total == TOTALS.get(seed), (out, sorted(reg), night.total, total.total, TOTALS.get(seed)))
        check(tag + ": once the launch is over, nothing more goes unless it is asked", drain or out == went_before, (out, went_before))
        # (the one proof that nothing went too early that does not come from the events themselves: a frame that
        # went without an event would be in the events of the witness, and not in these)
        check(tag + ": the frames in events are exactly the ones the witness of the same night kept", have == witness,
              (keep.minus(witness or [], have), keep.minus(have, witness or [])))
        check(tag + ": a segment went (or none could)", bool(out) or not went() or not drain, went()) if seed % 5 == 1 else None
    else:
        # a keeper that comes after the launch, on a copy without the events: the same frames
        shutil.copytree(os.path.join(base, "n%d" % seed), late, ignore=shutil.ignore_patterns("events"))
        said2 = []
        k2 = keeper.Keeper(os.path.join(late, "night", "East"), 1, margin_s=MARGIN / tkp.FPS, hole_s=HOLE / tkp.FPS, buffer_s=buf, say=said2.append,
                           boot="boot-1", grace_s=0.0)
        t2 = k2.step()
        check(tag + ": turn after turn, the keeper wrote the frames a keeper that comes after the launch writes in one turn",
              # (after a power cut the index or the logs lost their end: what was written before from them is kept, and more than a keeper finds now)
              t2["ok"] and (k2.have == have or (bool(lost["rows"] or lost["logs"]) and not keep.minus(k2.have, have))),
              (keep.minus(have, k2.have or []), keep.minus(k2.have or [], have), said2[-2:]))
    # the meteors of the scenario that were examined are kept with their margin; nothing that would go holds a
    # frame of a meteor or of a label that is in no event
    stored = [fi for fi in range(sc["frames"]) if fi not in sc["skip"]]
    examined = set()
    for i, run in enumerate(sc["runs"], 1):
        fis = given(sc, run)
        cut = (lost["rows"] or lost["logs"]) if i == len(sc["runs"]) else 0
        tail = 0 if run["end"] == "ended" else 2 * tkp.FPS
        if run["end"] == "running":
            tail = 0 if sc["end"] == "closed" else 2 * tkp.FPS
        fis = fis[:max(0, len(fis) - cut)]
        examined.update(fi for fi in fis[:max(0, len(fis) - tail)] if fi not in run["blind"])
    missing = []
    for run in sc["runs"]:
        for x, y in run["meteors"]:
            seen_at = [fi for fi in range(x, y + 1) if fi not in sc["skip"]]   # (a frame that was not stored was not given)
            if not seen_at:
                continue
            x, y = seen_at[0], seen_at[-1]
            if all(fi in examined for fi in range(x - 1, y + 2) if fi in set(stored) and run["a"] <= fi < run["b"]) and x - 1 >= run["a"]:
                want = [fi for fi in range(x - MARGIN, y + MARGIN + 1) if 0 <= fi < sc["frames"] and fi not in sc["skip"]]
                gone = keep.minus(keep.ranges(want), have)
                if gone:
                    missing.append(((x, y), gone))
    check(tag + ": every meteor FMDT examined is in an event with its margin", not missing, missing[:3])
    needed = set()
    for run in sc["runs"]:
        for x, y in run["meteors"]:
            needed.update(range(x, y + 1))
    for a, b in sc["labels"]:
        needed.update(range(a, b + 1))
    needed -= sc["skip"]
    inside = set(fi for a, b in have for fi in range(a, b + 1))
    early = []
    for gone, had, _ in snaps:
        had = set(fi for a, b in had for fi in range(a, b + 1))
        for stem in gone:
            fi0 = int(round(tkp.seg_t(stem) * tkp.FPS))
            mine = set(range(fi0, fi0 + tkp.SEG))
            if (inside & mine) - had or (needed & mine) - had:
                early.append((stem, sorted((inside & mine) - had)[:5], sorted((needed & mine) - had)[:5]))
    check(tag + ": at no turn a segment would go while it held a frame kept in the end, of a meteor or of a label, that was in no event",
          not early, early[:3])
    if not remove:
        TOTALS[seed] = total.total
        check(tag + ": nothing of recording/ changed", L.images() == before)
    else:
        STATS[0] += len(tkp.gone(L))
        STATS[1] += len([n for n in L.images() if n.endswith(".csv")])
    shutil.rmtree(os.path.join(base, "n%d" % seed), ignore_errors=True)
    shutil.rmtree(late, ignore_errors=True)
    shutil.rmtree(os.path.join(base, "n%d" % seed, "..", "logs"), ignore_errors=True)
    return have


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nights", type=int, default=40)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    base = tempfile.mkdtemp(prefix="ml-keeper-bench-")
    try:
        for seed in range(a.seed, a.seed + a.nights):
            one(base, seed, remove=True, witness=one(base, seed))
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("%d nights, each with a witness and with a keeper that removes (%d segments of %d went), %d checks, %d failed" % (
        a.nights, STATS[0], STATS[1], N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
