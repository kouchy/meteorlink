#!/usr/bin/env python3
"""What is left of the buffer of a night that kept the meteors only (campaign/keepleft.py): which nights still hold
it, the list Monitor shows, and the request that has the keeper remove it. On the launch made up by test_keeper.py.

    python3 dev/test_keepleft.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "dev"))
from meteorlink.campaign import disks, keepleft, night, nightrun  # noqa: E402
from meteorlink.recording import launches  # noqa: E402
import test_keeper as tkp  # noqa: E402

FAILED = []


def check(what, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + what + ("" if ok else "   " + str(detail)[:600]))
    if not ok:
        FAILED.append(what)


def witness(L, margin="0.4"):
    """The keeper of its time, as the night runner starts it when the night does not reach its end: a witness."""
    return subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), L.folder, "--boot", "boot-1", "--every", "0.2",
                           "--hole", "1", "--buffer", "8", "--launch", "1", "--margin", margin], cwd=ROOT, capture_output=True, text=True, timeout=120)


def main():
    base = tempfile.mkdtemp(prefix="ml-keepleft-")
    state = os.path.join(base, "state")
    os.makedirs(state)
    os.environ.pop("INVOCATION_ID", None)   # (no systemd unit is started by a test)
    try:
        L = tkp.Launch(os.path.join(base, "left"), mode="meteors")
        tkp.play(L)
        check("a night no keeper followed: nothing is offered (what it asked is not known)", keepleft.left(L.folder) is None, keepleft.left(L.folder))
        r = witness(L)
        got = keepleft.left(L.folder)
        check("a night that kept the meteors only and ended with a witness: its buffer is left, with the margin, the hole and the buffer of its keeper",
              got and got["launch"] == 1 and got["margin_s"] == 0.4 and got["hole_s"] == 1 and got["buffer_s"] == 8 and got["segments"] > 1,
              (got, r.stderr[-300:]))
        F = tkp.Launch(os.path.join(base, "full"), mode="full")
        tkp.play(F)
        witness(F)
        check("a night recorded in full: nothing is offered", keepleft.left(F.folder) is None, keepleft.left(F.folder))
        # a night tried again whose driver failed at once: launch 2 wrote no segment, with or without a keeper
        for name, kept in (("again", True), ("again-bare", False)):
            A = tkp.Launch(os.path.join(base, name), mode="meteors")
            tkp.play(A)
            witness(A)
            launches.write(A.p.acquisition, dict(A.rec, n=2, launch="L2", fmdt=[], mode="meteors", log_size=os.path.getsize(A.log),
                                                 index_size=os.path.getsize(A.p.fmdt_index), closed={"t": "2026-12-18T15:00:00Z", "by": 2}), new=True)
            A.say("(II) night runner: " + launches.start_line(2, "L2", "meteors") + "driver acquire")
            if kept:
                subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", "keeper.py"), A.folder, "--boot", "boot-1", "--every", "0.2", "--hole", "1",
                                "--buffer", "8", "--launch", "2", "--margin", "0.4", "--give-up", "3"], cwd=ROOT, capture_output=True, text=True, timeout=120)
            g = keepleft.left(A.folder)
            check("a night tried again whose last launch wrote no segment (%s): the buffer of the launch before is still offered, for that launch"
                  % ("a keeper followed it" if kept else "no keeper followed it"), g and g["launch"] == 1 and g["margin_s"] == 0.4, g)
        gone = os.path.join(base, "unplugged")
        check("a folder that is not there now: nothing is told of it, and nothing is kept in memory", keepleft._ask(gone) == (False, None) and gone not in keepleft._SEEN)
        keepleft.note(gone, state)
        keepleft.note(L.folder, state)
        check("a night noted whose disk is not there now is not forgotten", keepleft.noted(state) == [L.folder, gone], keepleft.noted(state))
        os.remove(keepleft._file(state))

        keepleft.note(L.folder, state)
        keepleft.note(F.folder, state)
        keepleft.note(L.folder, state)
        check("the nights noted: the last first, each once, and one that has nothing left is forgotten at the next note",
              keepleft.noted(state) == [L.folder], keepleft.noted(state))
        for i in range(keepleft.MAX + 5):
            keepleft.note(os.path.join(base, "n%d" % i), state)
        check("the file of the nights noted never grows past MAX", len(keepleft.noted(state)) <= keepleft.MAX and len(json.load(open(keepleft._file(state)))) <= keepleft.MAX)
        keepleft.note(L.folder, state)
        closed = []
        real = disks.read_only
        disks.read_only = lambda path, tree=False: "closed for the test" if path in closed else None
        ls = keepleft.listing([F.folder], [], state)
        os.remove(keepleft._file(state))
        check("a night shown that has something left is noted (after a power cut the runner noted nothing)",
              [x["out"] for x in keepleft.listing([L.folder], [], state)] == [L.folder] and keepleft.noted(state) == [L.folder], keepleft.noted(state))
        check("the list for Monitor: the nights noted and shown that still have something left", [x["out"] for x in ls] == [L.folder]
              and ls[0]["segments"] == got["segments"] and ls[0]["busy"] is False and ls[0]["read_only"] is None and ls[0]["why"] is None, ls)
        check("... a night that records now is left out", keepleft.listing([L.folder], [L.folder], state) == [])

        # the request of Monitor
        keepleft.STATE_DIR = state
        night.current_nights = lambda: [({"out": F.folder}, {}, {})]
        rec = []
        night.recording_outs = lambda: list(rec)
        nightrun.KEEPER_LAST_S = 60
        check("a path that is not a night listed is refused", keepleft.drain({"out": base})[0] == 409 and keepleft.drain({})[0] == 409
              and keepleft.drain({"out": F.folder})[0] == 409)
        rec.append(L.folder)
        check("a night that records now is refused", keepleft.drain({"out": L.folder})[0] == 409)
        rec.clear()
        closed.append(L.folder)
        code, r = keepleft.drain({"out": L.folder})
        check("a night in a folder that is read only is refused, and nothing of it goes", code == 409 and "closed for the test" in r["error"]
              and keepleft.left(L.folder) == got, (code, r))
        closed.clear()
        # a later launch of the same camera empties it (and only of that camera, and never its own folder)
        said = []
        check("a night that does not say its camera is left to the button", keepleft.camera_of(L.folder) is None
              and keepleft.empty_for("demo:cam1", None, state, said.append) == ([], False) and said == [], said)
        os.makedirs(L.p.config, exist_ok=True)
        with open(os.path.join(L.p.config, "camera.json"), "w") as f:
            json.dump({"camera_key": "demo:cam1"}, f)
        real_drain, asked = keepleft.drain, []
        keepleft.drain = lambda p, state_dir=None, who="": (asked.append((p, state_dir, who)), (200, {"ok": True}))[1]
        try:
            check("the launch of another camera leaves it", keepleft.empty_for("demo:cam2", None, state, said.append) == ([], False) and asked == [], asked)
            check("the night that starts in this very folder leaves it to its own keeper", keepleft.empty_for("demo:cam1", L.folder, state, said.append) == ([], False)
                  and asked == [], asked)
            check("no camera told: nothing", keepleft.empty_for(None, None, state) == ([], False) and keepleft.empty_for("", None, state) == ([], False) and asked == [])
            got1 = keepleft.empty_for("demo:cam1", os.path.join(base, "tonight"), state, said.append)
            check("a later launch of the same camera asks for it to be emptied, and says so", got1 == ([L.folder], False) and len(asked) == 1
                  and asked[0][0] == {"out": L.folder} and asked[0][1] == state and "later launch" in asked[0][2] and len(said) == 1 and "a keeper removes" in said[0], (got1, asked, said))
            asked.clear()
            check("... not a night a keeper was started for at an earlier try", keepleft.empty_for("demo:cam1", None, state, said.append, skip=(L.folder,)) == ([], False)
                  and asked == [], asked)
            gone = os.path.join(base, "unplugged", "night")
            keepleft.note(gone, state, prune=False)
            check("... a night whose disk is not there may be asked again later", keepleft.empty_for("demo:cam9", None, state, said.append) == ([], True) and asked == [], asked)
            keepleft.note(L.folder, state, prune=False)
            with open(keepleft._file(state), "w") as f:
                json.dump([L.folder], f)
            keepleft.drain = lambda p, state_dir=None, who="": (409, {"error": "closed for the test"})
            said.clear()
            check("... a refusal is said, nothing is told as done, and it may be asked again", keepleft.empty_for("demo:cam1", None, state, said.append) == ([], True)
                  and len(said) == 1 and "stays (closed for the test)" in said[0], said)
            said.clear()
            check("... not said when it will be asked again", keepleft.empty_for("demo:cam1", None, state, said.append, last=False) == ([], True) and said == [], said)

            def boom(p, state_dir=None, who=""):
                raise RuntimeError("boom")
            keepleft.drain = boom
            said.clear()
            check("... a failure never reaches the night", keepleft.empty_for("demo:cam1", None, state, said.append) == ([], True) and len(said) == 1 and "boom" in said[0], said)
        finally:
            keepleft.drain = real_drain
        before = set(L.images())
        code, r = keepleft.drain({"out": L.folder})
        t0 = time.time()
        j = []
        while time.time() - t0 < 90 and not (len(j) > 1 and j[-2].get("drain") and j[-1].get("keeper") == "ended"):
            time.sleep(0.3)
            j = [x for x in L.journal() if x.get("keeper")]
        check("the request starts the keeper for the last launch, with --mode meteors --drain and the margin of the night: what holds nothing to keep goes, "
              "what was to be kept is all there", code == 200 and j[-2].get("mode") == "meteors" and j[-2].get("drain") is True and j[-2].get("margin_s") == 0.4
              and j[-1].get("ok") and j[-1].get("over") and j[-1].get("removed") and set(L.images()) < before
              and all(any(a <= x and y <= b for a, b in L.kept()) for x, y in tkp.KEPT), (code, r, j[-2:], L.kept()))
        check("... and the night is no more listed", keepleft.left(L.folder) is None and keepleft.listing([], [], state) == [], keepleft.left(L.folder))
        check("... nor can it be asked again", keepleft.drain({"out": L.folder})[0] == 409)
        log = open(os.path.join(L.p.acquisition, "night_runner.log"), encoding="utf-8", errors="replace").read()
        check("the log of the night says who asked", "asked from Monitor" in log, log[-300:])
        disks.read_only = real

        # a keeper asked to remove what was left that was refused a segment (the labels changed during its turn):
        # the images of that segment are still there, so the buffer is not told as removed
        from meteorlink.recording import keeper
        ev = os.path.join(base, "journal")
        os.makedirs(ev)
        started = {"keeper": "started", "launch": 1, "mode": "meteors", "drain": True, "margin_s": 2, "hole_s": 30, "buffer_s": 60}
        ended = {"keeper": "ended", "launch": 1, "ok": True, "over": True, "removed": 3, "kept_back": 2}

        def facts(**more):
            with open(os.path.join(ev, keeper.JOURNAL), "w") as f:
                f.write(json.dumps(started) + "\n" + json.dumps(dict(ended, **more)) + "\n")
            return keeper.journal_facts(ev)[:2], keepleft._tried(ev, 1)
        check("a last turn that removed everything it could: the buffer is removed", facts() == (({1: True}, {1: True}), None), facts())
        got = facts(refused=1)
        check("a segment refused to it: its events are written, the buffer is NOT removed", got[0] == ({1: True}, {1: False}), got)
        check("... and Monitor says why", got[1] == "1 segment(s) still hold their images: see the journal of the keeper", got)
        got = facts(refused=2, refused_why="the labels of the night changed during the turn")
        check("... with what the keeper said of it", got[1] == "2 segment(s) still hold their images: the labels of the night changed during the turn", got)
        got = facts(would_remove=4)
        check("a last turn stopped before it removed: NOT removed", got == (({1: True}, {1: False}), "it was stopped before it removed everything"), got)
        check("refused 0 counts as none", facts(refused=0) == (({1: True}, {1: True}), None), facts(refused=0))
        check("a why wins over the segments refused", facts(refused=2, why="the disk is full")[1] == "the disk is full")
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\n%d failed" % len(FAILED) if FAILED else "\nall passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
