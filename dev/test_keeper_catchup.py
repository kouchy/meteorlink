#!/usr/bin/env python3
"""The keeper and the second looks of FMDT (meteorlink/recording/keeper.py with --catchup, recording/catchup.py).

    python3 dev/test_keeper_catchup.py

A launch made up in a temporary folder (the one of dev/test_keeper.py), where FMDT was away for a while with a meteor
in the frames it did not look at; the stand-in for FMDT of dev/fake_fmdt.py does the second looks. What is asked:
the keeper gives a long hole to a second look once the hole is whole, one passage at a time and by parts when it is
long; what the passage finds is kept as what a run of the launch finds, and only then may the segments of the hole
go; a passage that fails counts for nothing and is asked again a few times only; a keeper that starts again reads
the passages that are there; a passage stops with its keeper, and by itself when the keeper is killed; without what
a second look needs, none is asked and nothing is waited for.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.recording import events, keep, keeper, launches, logz  # noqa: E402
import test_keeper as tkp  # noqa: E402  (the launch of the tests of the keeper)
import test_numbers as tn  # noqa: E402

FAILS = []
N = [0]
FAKE = [sys.executable, os.path.join(ROOT, "dev", "fake_fmdt.py")]
OPTS = ["--ccl-hyst-lo", "55", "--ccl-hyst-hi", "80", "--knn-d", "10", "--trk-ddev", "4", "--trk-all", "--trk-ext-o", "3",
        "--trk-meteor-max", "100"]
METEOR = (430, 440)   # the Frame_Index of a meteor FMDT did not look at (it was away from 200 to 499)
TOOL = [sys.executable, "-B", keeper.CATCHUP_TOOL]


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:500]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


def frame_of(fi):
    """A dark frame of 8 x 4 in Mono12p; during the meteor, one bright pixel that moves."""
    pix = [20 * 16] * 32
    if METEOR[0] <= fi <= METEOR[1]:
        pix[8 + 1 + (fi - METEOR[0]) % 6] = 200 * 16
    out = bytearray()
    for a, b in zip(pix[0::2], pix[1::2]):
        out += bytes([a & 0xFF, (a >> 8) | ((b & 0x0F) << 4), b >> 4])
    return bytes(out)


tkp.frame_of = frame_of
keeper.CATCHUP_LAP_S = 0.4   # (as the margin of these keepers: 10 frames)


def night(base, name, mode="full", args=True, shift=4, stop=False):
    """Frames 0..999 in ten segments (the last one open). Run 1 read 0..199 and was killed (its last 2 s are not
    examined: 150..199); nobody read 200..499; run 2 reads from 500 on. The hole: 150..499."""
    L = tkp.Launch(os.path.join(base, name), mode=mode)
    path = os.path.join(L.p.acquisition, "session_%s.json" % tn.stamp(tn.T0))
    with open(path) as f:
        j = json.load(f)
    with open(path, "w") as f:
        json.dump(dict(j, fmdt_shift=shift, fmdt_black=0, fmdt_black_offset=0, fmdt_black_sigma=2.0, fmdt_black_noise_free=8.0), f)
    L.record(250)
    d1 = L.run(1)
    L.fmdt(1, range(0, 200))
    L.end_run(1, "killed", clean=False)
    if stop:   # FMDT is stopped there: the camera goes on (resume(L) is the rest)
        with open(os.path.join(d1, launches.FMDT_ARGS), "w") as f:
            json.dump({"version": 1, "fmdt": FAKE + OPTS}, f)
        L.record(480)
        return L
    d2 = L.run(2)
    L.record(1000)
    L.fmdt(2, range(500, 900))
    for d in (d1, d2) if args else ():
        with open(os.path.join(d, launches.FMDT_ARGS), "w") as f:
            json.dump({"version": 1, "fmdt": FAKE + OPTS}, f)
    return L


def resume(L):
    d2 = L.run(2)
    with open(os.path.join(d2, launches.FMDT_ARGS), "w") as f:
        json.dump({"version": 1, "fmdt": FAKE + OPTS}, f)
    L.record(1000)
    L.fmdt(2, range(500, 900))


def keeper_of(L, **kw):
    k = tkp.keeper_of(L, **kw)
    k.catchup = list(TOOL)
    return k


def until(k, cond, s=60):
    """Turns of the keeper until cond(what the turn found); the last turn."""
    t0 = time.monotonic()
    while True:
        got = k.step()
        if cond(got) or time.monotonic() - t0 > s:
            return got
        time.sleep(0.1)


def passes(L):
    try:
        return sorted(os.listdir(L.p.catchup), key=lambda n: int(n.rsplit("_c", 1)[1]))
    except FileNotFoundError:
        return []


def state_of(L, name):
    try:
        with open(os.path.join(L.p.catchup, name, "state.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def lines(L, **want):
    return [x for x in L.journal() if all(x.get(a) == b for a, b in want.items())]


def finish(L):
    L.record(1000)
    L.close()
    L.fmdt(2, range(900, 1000))   # (run 2 read the launch to its end: no hole is left there)
    L.end_run(2, "ended", clean=True)
    L.over()


def test_second_look(base):
    L = night(base, "one")
    k = keeper_of(L)
    got = k.step()
    check("a long hole that is whole: a second look is asked for it, and the keeper waits for nothing",
          got["ok"] and got.get("catching") and passes(L) == ["L1_c1"] and k.child is not None, (got, passes(L)))
    job = json.load(open(os.path.join(L.p.catchup, "L1_c1", "job.json")))
    check("... its job: the hole with the margin around it, the frames as the driver gave them, FMDT as the last run",
          job["about"]["hole"] == [150, 499] and sum(s[2] for s in job["sources"]) == 370 and job["shift"] == 4 and job["black"] == 0
          and job["pixel_format"] == "Mono12p" and (job["width"], job["height"]) == (8, 4) and job["fmdt"] == FAKE + OPTS
          and job["logs"] == os.path.join(base, "one", "logs", "L1_c1"), job)
    check("... while it runs, the segments of the hole do not go", not any(tkp.would(L).get(s) for s in sorted(tkp.would(L))[1:5]), tkp.would(L))
    again = k.step()
    check("... and no other one is asked meanwhile (one at a time)", len(passes(L)) == 1, passes(L))
    got = until(k, lambda g: g.get("caught") == 1)
    check("the second look went to its end and is read: no long hole is left", got.get("caught") == 1 and got["holes_long"] == 0
          and not got.get("catching") and state_of(L, "L1_c1").get("state") == "ended", (again, got, state_of(L, "L1_c1")))
    kept = L.kept()
    check("... the meteor it found is an event, with its margin", keep.both(kept, [[420, 450]]) == [[420, 450]], kept)
    check("... and nothing else of the hole is kept", keep.count(keep.both(kept, [[150, 499]])) == 31, kept)
    j = lines(L, catchup=1)
    check("... the journal says it started and what it gave", [x["state"] for x in j] == ["started", "read"] and j[1]["hole"] == [150, 499]
          and j[1]["frames"] == 370 and j[1]["kept"] >= 1, j)
    k.step()
    d = os.path.join(L.p.catchup, "L1_c1")
    logs = open(os.path.join(d, "log_path.txt")).read().strip()
    check("... its logs are packed beside it, and the frame files are gone", logz.Reader(os.path.join(d, logz.NAME)).frames == 370
          and not os.path.exists(logs), os.listdir(d))
    finish(L)
    got = until(k, lambda g: g.get("over") and g["ok"])
    got = k.step()
    w = tkp.would(L)
    names = sorted(w)
    check("at the end of the launch: the segments of the hole that hold nothing would go, the one of the meteor too (it is in an event)",
          got["ok"] and not got.get("catching") and all(w[s] for s in names[2:5]) and got["missing"] == 0, (got, w))
    k2 = keeper_of(L)
    got2 = k2.step()
    got2 = k2.step()
    check("a keeper that starts again reads the second look that is there (its logs packed), and asks for no other",
          got2["ok"] and got2.get("caught") == 1 and got2["holes_long"] == 0 and passes(L) == ["L1_c1"] and L.kept() == kept
          and got2["would_remove"] == got["would_remove"], (got2, passes(L)))


def test_parts(base):
    old = keeper.CATCHUP_MAX_S
    keeper.CATCHUP_MAX_S = 8.0   # (200 frames)
    try:
        L = night(base, "parts")
        k = keeper_of(L)
        got = until(k, lambda g: g.get("caught") == 2)
        holes = [json.load(open(os.path.join(L.p.catchup, n, "job.json")))["about"]["hole"] for n in passes(L)]
        check("a hole longer than one passage reads: given by parts, one after the other", got.get("caught") == 2 and holes == [[150, 349], [360, 499]]
              and got["holes_long"] == 0, (got, holes))
        check("... and the meteor of the second part is kept", keep.both(L.kept(), [[420, 450]]) == [[420, 450]], L.kept())
    finally:
        keeper.CATCHUP_MAX_S = old


def test_fails(base):
    L = night(base, "fails")
    os.environ["FAKE_FMDT_EXIT"] = "3"
    again, keeper.CATCHUP_AGAIN_S = keeper.CATCHUP_AGAIN_S, 1.0
    try:
        k = keeper_of(L)
        t0 = time.monotonic()
        got = until(k, lambda g: len(passes(L)) == 2 and k.child is None and not g.get("catching"))
        more = k.step()
        took = time.monotonic() - t0
    finally:
        del os.environ["FAKE_FMDT_EXIT"]
        keeper.CATCHUP_AGAIN_S = again
    check("a second look that failed is not asked again at once", took >= 1.0, took)
    check("an FMDT that fails: the second look counts for nothing, and is asked %d times, no more" % keeper.CATCHUP_TRIES,
          len(passes(L)) == 2 and got["holes_long"] == 1 and not got.get("caught") and not more.get("catching") and len(passes(L)) == 2, (got, passes(L)))
    check("... the keeper says so", any("counts for nothing" in x for x in k.said) and any("did not read it" in x for x in k.said), k.said)
    j = lines(L, state="failed")
    check("... and so does the journal", len(j) == 2 and all("FMDT" in x.get("why", "") for x in j), j)
    finish(L)
    got = until(k, lambda g: g.get("over") and g["ok"])
    got = k.step()
    w = tkp.would(L)
    check("... the segments of the hole stay, as without a second look", got["ok"] and not any(w[s] for s in sorted(w)[1:5]), w)
    k2 = keeper_of(L)
    got2 = k2.step()
    got2 = k2.step()
    check("... and a keeper that starts again does not ask a third time", len(passes(L)) == 2 and not got2.get("catching"), (got2, passes(L)))


def test_index(base):
    """What a second look says it gave is not believed: its index must name the frames asked."""
    for name in ("short", "none"):
        L = night(base, "index-" + name)
        k = keeper_of(L)
        k.step()
        k.child[0].wait(60)
        p = os.path.join(L.p.catchup, "L1_c1", "index.csv")
        if name == "short":   # (its last frame is not in it)
            rows = open(p).readlines()
            with open(p, "w") as f:
                f.writelines(rows[:-1])
        else:
            os.remove(p)
        got = k.step()
        got = k.step()
        j = lines(L, catchup=1, state="failed")
        check("a second look that ended, its index %s: it counts for nothing, the hole stays" % ("one frame short" if name == "short" else "gone"),
              state_of(L, "L1_c1").get("state") == "ended" and not got.get("caught") and got["holes_long"] == 1 and len(j) == 1
              and "index" in j[0].get("why", ""), (got, j))
        check("... the rest of the launch is not held back, and the segments of the hole do not go",
              got["ok"] and not got.get("unread") and not got.get("why") and not any(tkp.would(L).get(s) for s in sorted(tkp.would(L))[1:5]), (got, tkp.would(L)))
        k.stop_pass()


def test_lap(base):
    """Without a margin, a second look still reads a little before and after its frames."""
    L = night(base, "lap")
    k = keeper_of(L, margin_s=0.0)
    got = k.step()
    job = json.load(open(os.path.join(L.p.catchup, "L1_c1", "job.json")))
    check("a keeper without a margin: the second look is asked with frames before and after the hole all the same",
          got.get("catching") and sum(s[2] for s in job["sources"]) == 370 and job["about"]["hole"] == [150, 499], (got, job["sources"]))
    k.stop_pass()


def test_cannot(base):
    L = night(base, "noargs", args=False)
    k = keeper_of(L)
    got = k.step()
    got = k.step()
    check("no run of FMDT says what it was started with, the launch goes on: no second look, said once (a run may still be started)",
          got["ok"] and passes(L) == [] and sum(1 for x in k.said if "no second look" in x) == 1 and not k.no_pass, (got, k.said))
    finish(L)
    got = until(k, lambda g: g.get("over") and g["ok"])
    again, keeper.CATCHUP_AGAIN_S = keeper.CATCHUP_AGAIN_S, 0.0
    try:
        got = k.step()
        got = k.step()
    finally:
        keeper.CATCHUP_AGAIN_S = again
    check("... once the launch is over none ever can: nothing is waited for", got["ok"] and got.get("catching") == 0 and passes(L) == [] and k.no_pass, (got, k.said))
    L = night(base, "noshift", shift=-1)
    k = keeper_of(L)
    got = k.step()
    check("the driver did not say its shift to 8 bits: no second look (nothing is guessed)",
          got.get("catching") == 0 and passes(L) == [] and any("shift to 8 bits" in x for x in k.said), (got, k.said))
    L = night(base, "off")
    k = tkp.keeper_of(L)
    got = k.step()
    check("a keeper that was not asked for second looks asks for none", "catching" not in got and passes(L) == [] and got["holes_long"] == 1, got)
    L = night(base, "closed")
    k = keeper_of(L)
    from meteorlink.recording import host
    old = host.HOST[0]
    host.set_host(tkp.Closed(os.path.join(base, "closed")))
    try:
        before = tkp.tree(os.path.join(base, "closed"))
        got = k.step()
        check("a folder that is read only: no second look, and nothing is written", passes(L) == [] and tkp.tree(os.path.join(base, "closed")) == before, got)
    finally:
        host.set_host(old)


def test_stop(base):
    L = night(base, "stop")
    os.environ["FAKE_FMDT_SLOW"] = "0.05"
    try:
        k = keeper_of(L)
        k.step()
        until(k, lambda g: state_of(L, "L1_c1").get("state") == "running", 20)
        k.stop_pass()
        t0 = time.monotonic()
        while state_of(L, "L1_c1").get("state") == "running" and time.monotonic() - t0 < 20:
            time.sleep(0.1)
        st = state_of(L, "L1_c1")
        check("a second look is stopped with its keeper: it says it was stopped", st.get("state") == "failed" and st.get("why", "").startswith("stopped"), st)
    finally:
        del os.environ["FAKE_FMDT_SLOW"]
    k2 = keeper_of(L)
    got = until(k2, lambda g: g.get("caught") == 1)
    check("... the keeper that comes next asks again (a passage that was stopped is no try), and reads the new one",
          got.get("caught") == 1 and passes(L) == ["L1_c1", "L1_c2"] and got["holes_long"] == 0, (got, passes(L)))


def test_read_by_another(base):
    """A second look that ends after the keeper that asked for it: the next keeper reads it, and says so once."""
    L = night(base, "other")
    k = keeper_of(L)
    k.step()
    t0 = time.monotonic()
    while state_of(L, "L1_c1").get("state") != "ended" and time.monotonic() - t0 < 60:   # (its keeper takes no turn meanwhile)
        time.sleep(0.1)
    k.flush()
    k2 = keeper_of(L)
    got = until(k2, lambda g: g.get("caught") == 1)
    k2.flush()
    j = lines(L, catchup=1)
    check("a second look its keeper did not see end is read by the next one, and the journal says it",
          got.get("caught") == 1 and [x["state"] for x in j] == ["started", "read"] and j[1]["hole"] == j[0]["hole"] and j[1].get("kept", 0) >= 1, (got, j))
    k3 = keeper_of(L)
    until(k3, lambda g: g.get("caught") == 1)
    k3.step()
    k3.flush()
    check("... once: a third keeper reads it again without a line more", [x["state"] for x in lines(L, catchup=1)] == ["started", "read"], lines(L, catchup=1))


def test_program(base):
    L = night(base, "prog")
    finish(L)
    cmd = [sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), L.folder, "--launch", "1", "--margin", "0.4", "--hole", "1", "--buffer", "8",
           "--boot", "boot-1", "--every", "0.2", "--catchup"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    check("the program, on a launch that is over: it waits for the second look, then ends well",
          r.returncode == 0 and out.get("ok") and out.get("caught") == 1 and not out.get("catching") and out.get("holes_long") == 0
          and keep.both(L.kept(), [[420, 450]]) == [[420, 450]], (r.returncode, r.stdout[-300:], r.stderr[-400:]))
    j = L.journal()
    check("... its journal ends without a why", j[-1].get("keeper") == "ended" and j[-1].get("ok") and not j[-1].get("why"), j[-1:])
    L = night(base, "once")
    finish(L)
    r = subprocess.run([x if x != os.path.join(base, "prog", "night", "East") else L.folder for x in cmd] + ["--once"], cwd=ROOT, capture_output=True, text=True, timeout=120)
    out = json.loads(r.stdout) if r.stdout.strip() else {}
    j = L.journal()
    check("one turn only (--once): the second look it asked is stopped, and the launch is not told as done",
          r.returncode == 2 and out.get("why") == keeper.NOT_FINISHED and j[-1].get("why") == keeper.NOT_FINISHED, (r.returncode, r.stdout[-300:], r.stderr[-300:]))
    done = keeper.journal_facts(L.p.events)[0]
    check("... (what reads the journal does not take it for finished)", done.get(1) is False, done)
    # the keeper killed dead while a second look runs: the passage ends by itself
    L = night(base, "killed")
    env = dict(os.environ, FAKE_FMDT_SLOW="0.05")
    p = subprocess.Popen([x if x != os.path.join(base, "prog", "night", "East") else L.folder for x in cmd], cwd=ROOT, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        t0 = time.monotonic()
        while state_of(L, "L1_c1").get("state") != "running" and time.monotonic() - t0 < 30:
            time.sleep(0.1)
        pid = state_of(L, "L1_c1").get("pid")
        p.send_signal(signal.SIGKILL)
        p.wait(10)
        t0 = time.monotonic()
        while state_of(L, "L1_c1").get("state") == "running" and time.monotonic() - t0 < 30:
            time.sleep(0.1)
        st = state_of(L, "L1_c1")
        gone = False
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except (OSError, TypeError):
                gone = True
                break
            time.sleep(0.1)
        check("the keeper killed dead: its second look stops by itself, and its program ends", st.get("state") == "failed"
              and st.get("why", "").startswith("stopped") and gone, (st, gone))
    finally:
        if p.poll() is None:
            p.kill()


def test_removes(base):
    L = night(base, "rm", mode="meteors")
    finish(L)
    os.makedirs(L.p.events)   # (as the program does before its first turn, for its lock)
    k = keeper_of(L, remove=True, drain=True)
    got = k.step()
    left = sorted(n for n in os.listdir(L.p.recording) if not n.endswith(".csv"))
    check("mode meteors, the launch over: while the second look runs, the segments of the hole are still there",
          got["ok"] and got.get("catching") and len(left) >= 5 and all(s in " ".join(left) for s in sorted(tkp.would(L))[1:5]), (got, left))
    got = until(k, lambda g: g.get("caught") == 1 and not g.get("catching"))
    got = k.step()
    left = sorted(n for n in os.listdir(L.p.recording) if not n.endswith(".csv"))
    kept = L.kept()
    check("... once it is read, they go, and the meteor it found is in an event that reads back",
          got["ok"] and left == [] and keep.both(kept, [[420, 450]]) == [[420, 450]] and got["missing"] == 0 and got["refused"] == 0, (got, left, kept))
    for name in events.names(L.p.events):
        events.verify(L.p.events, name, deep=True)
    check("... every event of the camera reads back", True)


def left_of(L):
    return sorted(n for n in os.listdir(L.p.recording) if not n.endswith(".csv"))


def test_unlooked(base):
    """What leaves the buffer without FMDT having looked at it goes, and the journal says so."""
    # a hole that is older than the buffer holds (8 s: 200 frames; the hole is 150..499 of 1000)
    L = night(base, "old", mode="meteors")
    os.makedirs(L.p.events)
    k = keeper_of(L, remove=True)
    got = k.step()
    got = k.step()
    j = [x["unanalysed"] for x in L.journal() if "unanalysed" in x]
    segs = sorted(tkp.would(L))
    check("a long hole that left the buffer: no second look is asked for it, its frames are given up and the journal says which",
          got["ok"] and passes(L) == [] and j == [[150, 499]] and got.get("unanalysed") == 350 and not got.get("catching"), (got, j, passes(L)))
    check("... its segments go", not any(x in " ".join(left_of(L)) for x in segs[1:5]), left_of(L))
    check("... and the keeper says it", any("without having been looked at" in x for x in k.said), k.said)
    k2 = keeper_of(L, remove=True)
    got2 = k2.step()
    check("... a keeper that starts again knows it from the journal, and writes it once", got2.get("unanalysed") == 350
          and len([x for x in L.journal() if "unanalysed" in x]) == 1, got2)

    # still in the buffer, and no second look reads it: it stays while the launch goes on, and goes once it is over
    L = night(base, "tried", mode="meteors")
    os.makedirs(L.p.events)
    os.environ["FAKE_FMDT_EXIT"] = "3"
    again, keeper.CATCHUP_AGAIN_S = keeper.CATCHUP_AGAIN_S, 0.5
    try:
        k = keeper_of(L, remove=True, drain=True, buffer_s=60.0)
        got = until(k, lambda g: len(passes(L)) == 2 and k.child is None and not g.get("catching"))
        got = k.step()
    finally:
        del os.environ["FAKE_FMDT_EXIT"]
        keeper.CATCHUP_AGAIN_S = again
    dead, now = k._dead(), k.fmdt_now
    k.fmdt_now = list(now or []) + ["--other"]
    fresh = k._dead()
    k.fmdt_now = now
    check("frames two second looks failed on get no other; with another FMDT (started again with other options) they do",
          dead == [[150, 499]] and now and fresh == [], (dead, now, fresh))
    check("a long hole no second look reads, still in the buffer: nothing is given up", got["ok"] and not got.get("unanalysed")
          and all(x in " ".join(left_of(L)) for x in sorted(tkp.would(L))[1:5]), (got, left_of(L)))
    finish(L)
    got = until(k, lambda g: g.get("over") and g["ok"])
    got = k.step()
    check("... once the launch is over it is given up, and the buffer is emptied", got.get("unanalysed") == 350 and left_of(L) == []
          and len(passes(L)) == 2, (got, left_of(L), passes(L)))

    # FMDT stopped on purpose: nothing is given up meanwhile, and what was recorded then waits for its second look
    L = night(base, "paused", mode="meteors", stop=True)
    os.makedirs(L.p.events)
    L.note(detection={"state": "paused"})
    k = keeper_of(L, remove=True, buffer_s=2.0)
    got = k.step()
    got = k.step()
    check("FMDT stopped on purpose: nothing is given up, however old", got["ok"] and got.get("paused") and not got.get("unanalysed")
          and all(x in " ".join(left_of(L)) for x in sorted(tkp.would(L))[1:4]), (got, left_of(L)))
    check("... the frames that wait are written at once: from the first one FMDT did not get, and the last ones of the run that was stopped",
          k.spared and k.spared[0][0] == 150 and k.spared[0][1] >= 399 and any("spared" in x for x in L.journal()), k.spared)
    resume(L)
    L.note(detection={"state": "on"})
    got = k.step()
    check("... FMDT runs again: the stop ends at its first row, and its whole hole waits (the frames of the segment that was open too)",
          k.stop_from is None and keep.both(k.spared, [[150, 499]]) == [[150, 499]] and not got.get("unanalysed"), (k.spared, got))
    got = until(k, lambda g: g.get("caught") == 1 and not g.get("catching"))
    got = k.step()
    sp = [x["spared"] for x in L.journal() if "spared" in x]
    check("... once it runs again, the frames of the stop get their second look and are not given up",
          got["ok"] and not got.get("paused") and not got.get("unanalysed") and got.get("caught") == 1 and passes(L) == ["L1_c1"], (got, passes(L)))
    check("... and the journal says which frames waited", sp and keep.both(keep.merge(sp[-1]), [[150, 499]]) == [[150, 499]], sp)
    lost, spared = keeper.journal_frames(L.p.events, L.n)
    check("... a keeper that starts again reads them back", lost == [] and keep.both(spared, [[150, 499]]) == [[150, 499]], (lost, spared))


def main():
    base = tempfile.mkdtemp(prefix="keeper-catchup-")
    try:
        for t in (test_second_look, test_parts, test_fails, test_index, test_lap, test_cannot, test_stop, test_read_by_another, test_program, test_removes, test_unlooked):
            print(t.__name__)
            t(base)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\n%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
