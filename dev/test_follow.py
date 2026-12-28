#!/usr/bin/env python3
"""The detections of a night followed by a page: the machine sends only what changed since the answer the page
holds (review.Followed, /api/replay/info?since=), and the page merges it (static/app/replay/merge.js):
python3 dev/test_follow.py

Made-up lists of tracks that change as those of a running night do; the page side is run by node on the answers the
machine side gave. Nothing of a real night is read."""
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import review  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:300]) if not ok and detail else ""))


def track(tid, typ, gbeg, n=4, run=1, **more):
    return dict({"tid": tid, "type": typ, "gbeg": gbeg, "gend": gbeg + n, "launch": "L", "run": run,
                 "pts": [[gbeg + i, 1.5 * i, 2.0] for i in range(n)]}, **more)


def computed(tracks):
    """As replay.detections gives them at each request: new objects, sorted by first frame."""
    return sorted((dict(t, pts=[list(p) for p in t["pts"]]) for t in tracks), key=lambda t: t["gbeg"])


def meteors(tracks):
    return [t for t in tracks if t["type"] == "meteor"]


def the_list():
    print("the list kept by the machine")
    fol = review.Followed()
    cur = [track(1, "meteor", 50), track(2, "star", 10), track(3, "noise", 50)]
    kept = fol.update(computed(cur))
    a = fol.answer("", True)
    check("a page that holds nothing gets every track, a stamp and a number for each track",
          "delta" not in a and a["detected"] == kept and a["uids"] == [1, 2, 3] and a["stamp"] == "%s.1.1" % fol.gen, a)
    m = fol.answer("", False)
    check("the meteors only: their own stamp", m["detected"] == meteors(kept) and m["uids"] == [2] and m["stamp"].endswith(".1.0"), m)
    again = fol.update(computed(cur))
    d = fol.answer(a["stamp"], True)
    check("nothing changed: the same objects are kept, the same stamp, nothing sent",
          again is kept and d == {"stamp": a["stamp"], "detected": [], "uids": [], "delta": True, "gone": []}, d)
    cur[1]["pts"].append([14, 9.0, 2.0])              # the star is still followed: one more point
    cur.append(track(4, "meteor", 5))                 # a new meteor, before the others on the timeline
    kept2 = fol.update(computed(cur))
    d = fol.answer(a["stamp"], True)
    check("one track changed, one came: those two are sent", d["delta"] and d["uids"] == [4, 1] and d["gone"] == []
          and [t["tid"] for t in d["detected"]] == [4, 2] and d["stamp"] == "%s.2.1" % fol.gen, d)
    check("the tracks that did not change keep their number and their revision", kept2[2] == kept[1] and kept2[3] == kept[2] and kept2[1] != kept[0]
          and fol.now[2] == [4, 1, 2, 3] and fol.now[3] == [2, 2, 1, 1], fol.now[2:4])
    dm = fol.answer(m["stamp"], False)
    check("who follows the meteors is not sent the star", dm["uids"] == [4] and dm["delta"], dm)
    cur[0]["type"] = "noise"                          # FMDT changes its mind: the meteor 1 is noise
    del cur[2]                                        # and the noise 3 left
    fol.update(computed(cur))
    d2 = fol.answer(d["stamp"], True)
    check("a track that changed type: the one of before left, another one came", sorted(d2["gone"]) == [2, 3] and d2["uids"] == [5]
          and d2["detected"][0]["type"] == "noise", d2)
    check("from the first answer: everything since", sorted(fol.answer(a["stamp"], True)["uids"]) == [1, 4, 5])
    for bad in ("zz.1.1", fol.gen + ".9.1", fol.gen + ".x.1", fol.gen, fol.gen + ".1.0", "." * 5, fol.gen + ".-1.1", "0", "",
                fol.gen + ".\u00b2.1", fol.gen + "." + "1" * 5000 + ".1"):
        w = fol.answer(bad, True)
        check("a stamp that is not of this list (%s): everything" % bad[:24], "delta" not in w and len(w["detected"]) == 3, w)
    # two tracks of the same name (it should not happen): told apart by their order, none lost
    two = review.Followed()
    two.update(computed([track(7, "meteor", 1), track(7, "meteor", 2)]))
    w = two.answer("", True)
    two.update(computed([track(7, "meteor", 1), track(7, "meteor", 2, n=6)]))
    d = two.answer(w["stamp"], True)
    check("two tracks of the same name: the one that changed is sent", w["uids"] == [1, 2] and d["uids"] == [2] and len(d["detected"][0]["pts"]) == 6, d)
    # the tracks that left are not remembered for ever: a page too old gets everything
    with mock.patch.object(review, "GONE_MAX", 3):
        old = review.Followed()
        old.update(computed([track(i, "noise", i) for i in range(10)]))
        s0 = old.answer("", True)["stamp"]
        old.update(computed([track(i, "noise", i) for i in range(8)]))        # 2 left: remembered
        s1 = old.answer(s0, True)
        old.update(computed([track(i, "noise", i) for i in range(4)]))        # 4 more: only 3 are remembered
        check("the tracks that left are told to a page that follows", sorted(s1["gone"]) == [9, 10] and len(old.gone) == 3, (s1, old.gone))
        for stamp in (s0, s1["stamp"]):
            w = old.answer(stamp, True)
            check("a page older than what is remembered (%s) gets everything" % stamp.split(".")[1], "delta" not in w and len(w["detected"]) == 4, w)
        s3 = old.answer("", True)["stamp"]
        old.update(computed([track(i, "noise", i) for i in range(3)]))
        d = old.answer(s3, True)
        check("a page that is not: the changes", d.get("delta") and d["gone"] == [4] and d["detected"] == [], d)


def scenario(seed, steps=60):
    """A list that lives as the one of a running night, and pages that follow it: for each page, the answers it was
    given and the list it must show after each of them."""
    rnd = random.Random(seed)
    fol, cur, tid = review.Followed(), [], 0
    pages = [{"every": True, "each": 1, "from": 0}, {"every": False, "each": 3, "from": 0}, {"every": True, "each": 7, "from": 20},
             {"every": False, "each": 1, "from": 35}, {"every": True, "each": 2, "from": 0, "flip": 11}]
    for p in pages:
        p.update(since="", answers=[], want=[], sizes=[])
    for step in range(steps):
        if step == 40:
            fol = review.Followed()                   # the dashboard was started again: another list
        for _ in range(rnd.choice([0, 0, 1, 1, 2, 5])):
            tid += 1
            cur.append(track(tid, rnd.choice(["meteor", "star", "noise", "noise"]), rnd.randrange(0, 30) * 10, run=rnd.choice([1, 2])))
        for t in rnd.sample(cur, min(len(cur), rnd.choice([0, 0, 1, 3]))):
            what = rnd.choice(["grow", "grow", "type", "gone", "clip", "earlier"])
            if what == "grow":
                t["pts"].append([t["gend"], 0.5, 0.5])
                t["gend"] += 1
            elif what == "type":
                t["type"] = rnd.choice(["meteor", "star", "noise"])
            elif what == "clip":
                t["clip"] = "clip_%d.mp4" % rnd.randrange(99)
            elif what == "earlier":
                t["gbeg"] = max(0, t["gbeg"] - 10)
            else:
                cur.remove(t)
        kept = fol.update(computed(cur))
        for p in pages:
            if step < p["from"] or (step - p["from"]) % p["each"]:
                continue
            if p.get("flip") and step % p["flip"] == 0:
                p["every"] = not p["every"]           # "other objects" ticked or not: the other list is asked
            a = fol.answer(p["since"], p["every"])
            p["since"] = a["stamp"]
            p["answers"].append(a)
            p["want"].append(kept if p["every"] else meteors(kept))
            p["sizes"].append((len(a["detected"]), len(p["want"][-1]), bool(a.get("delta"))))
    return pages


NODE = """
import {rHeld, rMerge} from '%s';
const pages = JSON.parse(await new Promise(r => { let s = ''; process.stdin.on('data', d => s += d); process.stdin.on('end', () => r(s)); }));
const bad = [];
pages.forEach((p, k) => {
  let held = null;
  p.answers.forEach((I, i) => {
    const before = held;
    if (I.delta) {
      if (rMerge(held, I, {...held}) !== null || rMerge(null, I, null) !== null) bad.push(`page ${k}, answer ${i}: changes merged into another list than the one they were made from`);
      Object.assign(I, rMerge(held, I, held));
    }
    held = I;
    if (rHeld(held, false) !== held || rHeld(held, true) !== null) bad.push(`page ${k}, answer ${i}: the list held is not the one named`);
    if (JSON.stringify(held.detected) !== JSON.stringify(p.want[i])) bad.push(`page ${k}, answer ${i}: not the list of the machine`);
    if (held.detected.length !== held.uids.length) bad.push(`page ${k}, answer ${i}: uids and tracks differ in number`);
    if (p.same[i] && (held.detected !== before.detected || held.uids !== before.uids)) bad.push(`page ${k}, answer ${i}: nothing changed, yet other arrays`);
    if (before && I.delta) {   // a track that did not change is the object the page already had
      const had = new Map(before.uids.map((u, j) => [u, before.detected[j]]));
      const kept = held.uids.filter((u, j) => had.get(u) === held.detected[j]).length;
      if (kept !== p.kept[i]) bad.push(`page ${k}, answer ${i}: ${kept} tracks kept as they were, ${p.kept[i]} expected`);
    }
  });
});
if (rHeld(null, false) || rHeld({detected: []}, false) || rHeld({detected: [], uids: []}, false)) bad.push('a list with no stamp (Catalog, a camera) is named');
console.log(JSON.stringify(bad));
"""


def the_page():
    print("the page merges what the machine sends (node runs static/app/replay/merge.js)")
    node = shutil.which("node")
    check("node is there to run the code of the page", bool(node))
    if not node:
        return
    total = sent = deltas = 0
    for seed in range(8):
        pages = scenario(seed)
        for p in pages:
            p["same"], p["kept"], held = [], [], None
            for a in p["answers"]:
                d = bool(a.get("delta"))
                p["same"].append(d and not a["detected"] and not a["gone"])
                p["kept"].append(len(set(held) - set(a["uids"]) - set(a["gone"])) if d else 0)
                held = (set(held) - set(a["gone"]) | set(a["uids"])) if d else set(a["uids"])
            deltas += sum(1 for s in p["sizes"] if s[2])
            sent += sum(s[0] for s in p["sizes"])
            total += sum(s[1] for s in p["sizes"])
        with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False) as f:
            f.write(NODE % os.path.join(ROOT, "static", "app", "replay", "merge.js"))
        try:
            r = subprocess.run([node, f.name], input=json.dumps([{k: p[k] for k in ("answers", "want", "same", "kept")} for p in pages]),
                               capture_output=True, text=True, timeout=60)
        finally:
            os.remove(f.name)
        bad = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else [r.stderr[-300:] or "node failed"]
        check("lists that change for 60 steps, 5 pages (seed %d): each page shows the list of the machine" % seed, not bad, bad[:3])
    check("most answers are changes only (%d of them), %d tracks sent instead of %d" % (deltas, sent, total), deltas > 300 and sent < total / 5, (deltas, sent, total))


def the_request():
    print("/api/replay/info?since= (review.replay_info)")
    folder = tempfile.mkdtemp(prefix="ml-follow-")
    try:
        class Night:
            segs, total, tracks = [], 500, []
            idx = review.replay.Index([], [], 500, 1)   # its segments and their numbers, as one state

            def refresh(self, max_age=1.0):
                pass

            def look(self, max_age=1.0):
                return self.idx

            def bands(self, idx=None):
                return []

            def holes(self, idx=None):
                return []

        class Clock:
            now = 1000.0

            def time(self):
                return self.now

        night, clock, calls = Night(), Clock(), []
        host = mock.Mock()
        host.host.return_value.running_night.return_value = {"running": True, "out": folder}

        def detections(n, margin, shared=False, paths=None, idx=None):
            calls.append(shared)
            return computed(n.tracks)

        review.DET_CACHE.clear()
        with mock.patch.object(review, "get_night", lambda f: night), mock.patch.object(review, "host", host), \
                mock.patch.object(review, "ext_margin", lambda f: 15), mock.patch.object(review, "simulated", lambda f, n=None: False), \
                mock.patch.object(review.replay, "detections", detections), mock.patch.object(review, "time", clock):
            ask = lambda **q: review.replay_info(dict({"folder": [folder]}, **{k: [v] for k, v in q.items()}))
            night.tracks = [track(1, "meteor", 50), track(2, "star", 10)]
            plain = ask(all="1")
            check("asked without since (Catalog, a script): the whole list, no stamp, no number, the tracks untouched",
                  plain["live"] and [t["tid"] for t in plain["detected"]] == [2, 1] and not {"stamp", "uids", "delta", "gone"} & set(plain)
                  and all("uid" not in t for t in plain["detected"]), plain)
            first = ask(all="1", since="0")
            check("a page that opens the night: everything, with a stamp", "delta" not in first and first["uids"] == [1, 2] and first["stamp"]
                  and first["detected"] == plain["detected"] and first["total"] == 500 and len(calls) == 1, first)
            night.tracks.append(track(3, "meteor", 80))
            same = ask(all="1", since=first["stamp"])
            check("within 5 s: the list is not computed again", same["delta"] and same["detected"] == [] and same["stamp"] == first["stamp"] and len(calls) == 1, same)
            clock.now += 5
            new = ask(all="1", since=first["stamp"])
            check("5 s later: the new meteor only, and what the timeline needs", new["delta"] and [t["tid"] for t in new["detected"]] == [3]
                  and new["uids"] == [3] and new["gone"] == [] and new["live"] and new["total"] == 500 and new["kind"] == "night" and len(calls) == 2, new)
            met = ask(since=new["stamp"])
            check("the meteors asked with the stamp of every track: the whole list of the meteors", "delta" not in met
                  and [t["tid"] for t in met["detected"]] == [1, 3], met)
            review.DET_CACHE.clear()                  # as after the dashboard was started again
            clock.now += 5
            again = ask(all="1", since=new["stamp"])
            check("a stamp of a list the machine no longer has: everything", "delta" not in again and len(again["detected"]) == 3
                  and again["stamp"] != new["stamp"], again)
            # a night of another kind (RMS, videos) is read once and never follows: always whole, with no stamp
            class Pieces(review.rmsnight.PiecesNight):
                segs, total, detector = [], 10, "RMS"
                idx = review.replay.Index([], [], 10, 1)

                def __init__(self):
                    pass

                def refresh(self, max_age=1.0):
                    pass

                def bands(self, idx=None):
                    return []

                def tracks(self):
                    return [track(1, "meteor", 5)]

            night = Pieces()
            review.DET_CACHE.clear()
            rms = ask(all="1", since="0")
            check("a night of RMS: the whole list, no stamp", len(rms["detected"]) == 1 and "stamp" not in rms and rms["detector"] == "RMS", rms)
    finally:
        review.DET_CACHE.clear()
        shutil.rmtree(folder)


def main():
    the_list()
    the_request()
    the_page()
    print("%d checks, %d failed" % tuple(CHECKS))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
