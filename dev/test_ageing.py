#!/usr/bin/env python3
"""The ageing of the nights, as a witness (recording/ageing.py, campaign/ageing.py): which events would be encoded, which nights are
never touched, what a wrong clock changes, and that nothing at all is written. Needs no ffmpeg.

    python3 dev/test_ageing.py
"""

import fcntl
import json
import os
import shutil
import sys
import tempfile
import time
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_vidseg as tv  # noqa: E402
from test_vidseg import T0, check  # noqa: E402
from meteorlink.campaign import ageing as asks, launch, nightctl  # noqa: E402
from meteorlink.recording import ageing, encoder, events, host, keeper, launches  # noqa: E402

RULE = {"quality": "high", "speed": "superfast", "days": 30, "free_gb": None}
PLACE = lambda folder: {"disk": "ABCD-1234", "path": os.path.realpath(folder)}   # (ageing.place() of a machine that names its disks)
NOW = T0 + 40 * 86400


class Nights(tv.Nights):
    closed = ()

    def read_only(self, path, tree=False):
        return "marked by the test" if any(path.startswith(c) for c in self.closed) else None


def night(base, name, t=T0, count=3, rule=RULE, mode="meteors", closed=True, here=None, **more):
    """The folder of a camera with `count` raw events and the record of its launch."""
    cam = tv.Cam(os.path.join(base, name))
    path = cam.seg(t, count * 15, 0)
    for i in range(count):
        events.write(cam.p.events, 1, [(path, i * 15, 12)], about={"why": ["meteor"]}, frame_bytes=tv.FB)
    rec = {"version": 1, "n": 1, "launch": "L1", "mode": mode, "boot_id": "boot-1", "t": keeper.iso(t - 1), "mono": 0.0, "log_size": 0,
           "index_size": 0, "fmdt": [], "features": []}
    if rule is not None:
        rec["ageing"] = dict(rule, **dict({"clock": True, "place": PLACE(cam.folder)}, **(here or {})))
    if closed:
        rec["closed"] = {"t": keeper.iso(t + 500), "why": "test"}
    launches.write(cam.p.acquisition, dict(rec, **more))
    return cam


def tree(root):
    return sorted((p, st.st_size, st.st_mtime_ns, st.st_ino) for d, D, F in os.walk(root) for p in [os.path.join(d, x) for x in D + F] for st in [os.lstat(p)])


def names(s):
    return [a.event.name for a in s["todo"]]


def test_rule():
    ok = [RULE, dict(RULE, days=None, free_gb=500), dict(RULE, free_gb=100.5), dict(RULE, quality="h264_10_high", speed="ultrafast")]
    check("a rule that can be followed", [ageing.checked(r) == r for r in ok] == [True] * 4, [ageing.checked(r) for r in ok])
    bad = [None, [], {}, "high", dict(RULE, days=None), dict(RULE, days=0), dict(RULE, days=-3), dict(RULE, days=float("nan")), dict(RULE, days=float("inf")), dict(RULE, days=True),
           dict(RULE, days="30"), dict(RULE, free_gb=0), dict(RULE, quality="best"), dict(RULE, quality=["high"]), dict(RULE, speed="placebo"), dict(RULE, quality="ffv1_12", speed="standard"),
           dict(RULE, quality="h265_12_lossless", speed="ultrafast")]
    check("anything else is no rule at all", [ageing.checked(r) for r in bad] == [None] * len(bad), [ageing.checked(r) for r in bad])
    rec = {"mode": "meteors", "ageing": RULE}
    no = [dict(rec, mode="full"), dict(rec, mode="witness"), dict(rec, unreadable="x"), dict(rec, codec={"quality": "high", "speed": "fast"}), {"mode": "meteors"}, None]
    check("a launch asks for it by its mode and its rule, both, and has no codec of its own", ageing.asked(rec) == RULE and [ageing.asked(r) for r in no] == [None] * len(no))


def test_who(base):
    """Which nights are looked at."""
    root = os.path.join(base, "who")
    cams = {k: night(root, k, **v) for k, v in {
        "ok": {}, "before": {"rule": None}, "full": {"mode": "full"}, "video": {"codec": {"quality": "high", "speed": "fast"}},
        "open": {"closed": False, "boot_id": "boot-now", "driver": {"sid": os.getsid(0)}}, "unknown": {"closed": False, "boot_id": None}, "badrule": {"rule": dict(RULE, days=0)}}.items()}
    broken = night(root, "broken")
    with open(os.path.join(broken.p.acquisition, "launch_2.json"), "w") as f:
        f.write("{cut")
    linked = night(root, "linked")
    os.rename(linked.p.events, linked.p.events + "_")
    os.symlink(linked.p.events + "_", linked.p.events)
    closed = night(root, "closed")
    host.HOST[0].closed = (closed.folder,)
    try:
        before = tree(root)
        got = {k: ageing.look(c.folder, "boot-now") for k, c in dict(cams, broken=broken, linked=linked, closed=closed).items()}
        check("the night that asked for it: its raw events, the oldest first", len(got["ok"][0]) == 3 and got["ok"][1] is None and got["ok"][0] == sorted(got["ok"][0], key=lambda e: e.utc)
              and abs(got["ok"][0][0].utc - T0) < 1, got["ok"])
        check("never: a night of before, one in full, one already in videos, one whose rule is not one", [got[k] for k in ("before", "full", "video", "badrule")] == [([], None)] * 4,
              [got[k] for k in ("before", "full", "video", "badrule")])
        check("left alone, with why: it records, or may; a record that cannot be read; its events elsewhere; read only",
              all(not got[k][0] and got[k][1] for k in ("open", "unknown", "broken", "linked", "closed")) and "read only" in got["closed"][1], {k: got[k][1] for k in got})
        for lock in (keeper.LOCK, encoder.LOCK):
            p = os.path.join(cams["ok"].p.events, lock)
            with open(p, "w") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                check("left alone while its %s works" % lock.split(".")[0], ageing.look(cams["ok"].folder, "boot-now")[0] == [] and "works" in ageing.look(cams["ok"].folder, "boot-now")[1])
            check("... and not after", len(ageing.look(cams["ok"].folder, "boot-now")[0]) == 3)
            os.remove(p)
        os.utime(cams["ok"].p.events, ns=(0, next(x[2] for x in before if x[0] == cams["ok"].p.events)))
        check("nothing was written, renamed nor removed", tree(root) == before)
    finally:
        host.HOST[0].closed = ()
    copy = os.path.join(root, "copy", "East")
    shutil.copytree(cams["ok"].folder, copy)
    check("a copy of a night, or a folder that was renamed, is left alone", ageing.look(copy, "boot-now")[0] == [] and "copy" in ageing.look(copy, "boot-now")[1])
    with mock.patch.object(ageing, "place", lambda d: None):
        check("... and so is a night whose disk nothing names", ageing.look(cams["ok"].folder, "boot-now")[0] == [])
    shutil.rmtree(os.path.dirname(copy))
    lost = night(root, "lost", here={"place": None})
    check("... or whose launch could not tell where it was", "could not tell" in ageing.look(lost.folder, "boot-now")[1])
    doubt = night(root, "doubt", here={"clock": False})
    check("the clock of the night was not trusted: its events are not dated", [e.dated for e in ageing.look(doubt.folder, "boot-now")[0]] == [False] * 3 and ageing.look(cams["ok"].folder, "boot-now")[0][0].dated)
    ev = cams["ok"].p.events
    n = sorted(f[:-5] for f in os.listdir(ev) if f.endswith(".json"))
    os.remove(os.path.join(ev, n[0] + ".csv"))
    os.rename(os.path.join(ev, n[1] + ".bin"), os.path.join(ev, n[1] + ".mkv"))
    check("an event without its .csv, or that is a video already, is not one", [e.name for e in ageing.look(cams["ok"].folder, "boot-now")[0]] == n[2:])


def test_when(base):
    E = lambda days, k=0, rule=RULE, held=10 ** 9, folder="/a", dated=True: ageing.Event(folder, "evt_%03d_%d" % (days, k), NOW - days * 86400, held, held, rule, dated)
    D = lambda evs, free=10 ** 12, clock=None, now=NOW: [(a.event.name[4:7], a.why) for a in ageing.decide(evs, {"/a": (1, free), "/b": (1, free)}, now, clock)]
    evs = [E(5), E(29), E(31), E(90), E(30)]
    check("by age: those that are old enough, the oldest first", D(evs) == [("090", "age"), ("031", "age"), ("030", "age")], D(evs))
    check("the clock cannot be trusted: nothing is old", D(evs, clock="not synchronized") == [])
    check("the clock leaps a year ahead and is trusted by nobody: nothing; an event of the future is not old", D(evs, clock="leap", now=NOW + 365 * 86400) == [] and D([E(-400)]) == [])
    room = dict(RULE, days=None, free_gb=100)
    evs = [E(d, rule=room, held=4 * 10 ** 9) for d in (1, 2, 3, 4, 5)]
    check("by room: nothing while there is enough", D(evs, free=101 * 10 ** 9) == [])
    check("... the oldest ones, as many as it takes (4 GB give 3)", D(evs, free=95 * 10 ** 9) == [("005", "room"), ("004", "room")], D(evs, free=95 * 10 ** 9))
    check("... all of them when it is not enough, and a clock that is wrong does not matter", len(D(evs, free=10 ** 9, clock="leap")) == 5)
    check("... counted once for the cameras of one disk", D([E(5, rule=room, held=8 * 10 ** 9), E(4, rule=room, folder="/b"), E(3, rule=room, folder="/b")], free=95 * 10 ** 9) == [("005", "room")])
    check("an event named by a clock nobody trusted is never old; by room, it goes last", D([E(900, dated=False)]) == [] and D([E(900, rule=room, dated=False), E(2, rule=room)], free=10 ** 9) == [("002", "room"), ("900", "room")])
    both = dict(RULE, free_gb=100)
    check("both: what the old ones give is counted before", D([E(40, rule=both, held=8 * 10 ** 9), E(3, rule=both)], free=95 * 10 ** 9) == [("040", "age")])
    check("a disk that does not answer: no room is asked of it", [a.why for a in ageing.decide([E(3, rule=room)], {}, NOW)] == [])


def test_clock():
    c = ageing.Clock()
    check("a clock just synchronized has to go on for an hour", c.good(True, 1000.0, 0.0) and c.good(True, 1000.0 + 3000, 3000.0) and c.good(True, 1000.0 + 3700, 3700.0) is None)
    check("... a slow drift is no leap, a leap is, either way, and the hour begins again", c.good(True, 1000.0 + 7230, 7200.0) is None and c.good(True, 9e8, 7300.0) and c.good(True, 9e8 + 3500, 10800.0)
          and c.good(True, 9e8 + 3700, 11000.0) is None and c.good(True, 1000.0, 11100.0))
    check("not synchronized, or nobody knows: never", "not synchronized" in ageing.Clock().good(False, 1.0, 1.0) and ageing.Clock().good(None, 1.0, 1.0))
    c.good(True, 1000.0 + 5000, 16100.0)
    c.good(False, 1000.0 + 5100, 16200.0)
    check("... and once lost, the hour begins again", c.good(True, 1000.0 + 5200, 16300.0) is not None)


def test_turn(base):
    """What Campaign keeps of it, and the program."""
    root = os.path.join(base, "turn")
    a, b = night(root, "a"), night(root, "b", t=T0 + 35 * 86400)
    before = tree(root)
    clock = ageing.Clock()
    clock.since = (time.monotonic() - 4000, time.time() - 4000)
    shown = lambda running=lambda: False, clock=clock: (asks.turn(clock, lambda: True, running), asks.state())[1]
    with mock.patch.object(asks.disks, "night_bases", lambda: [os.path.join(root, x) for x in ("a", "b", "nowhere")]), mock.patch.object(ageing.time, "time", lambda: NOW):
        clock.since = (time.monotonic() - 4000, NOW - 4000)
        s = shown()
        check("the look of Campaign: what would be done, and that it is not", s["witness"] is True and s["waiting"] is None and s["raw"] == 6 and s["todo"]["events"] == 3
              and {x["folder"] for x in s["first"]} == {a.folder} and s["first"][0]["days"] == 40.0 and json.dumps(s, allow_nan=False), s)
        busy = shown(lambda: True)
        check("no look while a camera records: the last answer stays, and why", busy["waiting"] and busy["todo"] == s["todo"])
        calls = []
        check("... nor once one started meanwhile", shown(lambda: calls.append(1) or len(calls) > 2)["waiting"] == "a camera records")
        check("a clock that is not steady yet is said, and nothing is old", shown(clock=ageing.Clock())["clock"] and asks.state()["todo"]["events"] == 0)
        out = []
        with mock.patch("builtins.print", lambda *x: out.append(" ".join(map(str, x)))):
            ageing.main([os.path.dirname(a.folder), os.path.dirname(b.folder), "--in-days", "30"])
        check("the program says it too, and as if it were later", "6 would be encoded" in out[-1] and "Nothing was done" in out[-1] and len(out) == 7, out)
    check("nothing was written", tree(root) == before)


def test_start():
    A = lambda keep={"mode": "meteors"}, codec=None, free=None, fmt="Mono12p", out=None, **p: asks.asked(p, keep, codec, free, fmt, out)
    check("a start that asks nothing", A() == (None, None) and A(age_days="", age_free_gb=None) == (None, None))
    check("a start that asks: its rule", A(age_days=30) == ({"quality": "h264_10_high", "speed": "ultrafast", "days": 30.0, "free_gb": None}, None)
          and A(age_free_gb="500", age_codec="high", age_speed="fast") == ({"quality": "high", "speed": "fast", "days": None, "free_gb": 500.0}, None), (A(age_days=30), A(age_free_gb="500", age_codec="high", age_speed="fast")))
    bad = [A(None, age_days=30), A({"mode": "full"}, age_days=30), A(codec={"quality": "high"}, age_days=30), A(age_days=0), A(age_days="x"), A(age_days="nan"), A(age_days=3, age_codec="best"),
           A(age_days=3, age_codec="ffv1_12"), A(age_days=3, age_codec="high", age_speed="placebo"), A(age_free_gb=20), A(age_free_gb=22), A(age_free_gb=60, free=100), A(age_days=3, fmt="Mono8"), A(age_free_gb=99999, out="/tmp/x/y")]
    check("refused, with why", all(r is None and why.startswith(("ageing", "codec of the ageing")) for r, why in bad), bad)
    with mock.patch.object(ageing, "place", lambda d: None):
        check("... and on a disk that nothing names", A(age_days=3, out="/tmp/x/y")[0] is None and A(age_days=3)[0])
    check("the record says whether the clock was trusted, and where the night is", ageing.rule_here(RULE, "/tmp", None) == dict(RULE, clock=False, place=PLACE("/tmp"))
          and ageing.rule_here(RULE, "/tmp", True)["clock"] is True)
    seen = []
    with mock.patch.object(launch, "_start_night", lambda q: seen.append(q) or (200, {"out": "x"})), mock.patch.object(launch, "last_choices", lambda k: {}), mock.patch.object(launch.drivers, "cameras", lambda *a: []):
        launch.start_several({"camera": "a:1", "age_days": 3, "cameras": [{"camera": "a:1", "age_days": 3}, "b:2"]})
    check("several cameras: one given by its key alone does not take the rule of the form", ["age_days" in q for q in seen] == [True, False], seen)
    check("what a plan asks reaches the record of the launch only for the meteors only", ageing.asked({"mode": "meteors", "ageing": A(age_days=30)[0]}) and not ageing.asked({"mode": "full", "ageing": A(age_days=30)[0]}))
    assert launch.ageing is asks and nightctl


def main():
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="ml-ageing-"))
    kept = host.host()
    try:
        host.set_host(Nights(tmp))
        real = ageing.place
        check("a place names a disk, or nothing does", real("/nowhere/at/all") is None and (real(tmp) is None or set(real(tmp)) == {"disk", "path"}))
        ageing.place = PLACE
        test_rule()
        test_who(tmp)
        test_when(tmp)
        test_clock()
        test_turn(tmp)
        test_start()
    finally:
        host.set_host(kept)
        ageing.place = real
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d checks, %d failed" % (tv.N[0], len(tv.FAILS)))
    return 1 if tv.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
