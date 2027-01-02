#!/usr/bin/env python3
"""The ageing of the nights (recording/ageing.py, campaign/ageing.py): which events are to be encoded, which nights are never touched,
what a wrong clock changes, and that deciding writes nothing; then the encoding itself, stopped and killed at any moment, and what
Campaign does of it. The second part needs ffmpeg (else skipped).

    python3 dev/test_ageing.py
"""

import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_encoder as te  # noqa: E402
import test_vidseg as tv  # noqa: E402
from test_vidseg import T0, check  # noqa: E402
from meteorlink.campaign import ageing as asks, launch, nightctl  # noqa: E402
from meteorlink.recording import ageing, encode, encoder, events, host, keeper, launches  # noqa: E402

RULE = {"quality": "high", "speed": "superfast", "days": 30, "free_gb": None}
PLACE = lambda folder: {"disk": "ABCD-1234", "path": os.path.realpath(folder)}   # (ageing.place() of a machine that names its disks)
NOW = T0 + 40 * 86400


class Nights(tv.Nights):
    closed = ()

    def read_only(self, path, tree=False):
        return "marked by the test" if any(path.startswith(c) for c in self.closed) else None


def night(base, name, t=T0, count=3, rule=RULE, mode="meteors", closed=True, here=None, frames=12, **more):
    """The folder of a camera with `count` raw events and the record of its launch."""
    cam = tv.Cam(os.path.join(base, name))
    path = cam.seg(t, count * (frames + 3), 0)
    for i in range(count):
        events.write(cam.p.events, 1, [(path, i * (frames + 3), frames)], about={"why": ["meteor"]}, frame_bytes=tv.FB)
    if t != T0:   # (what the driver said of its frames, just after its launch)
        os.rename(os.path.join(cam.p.acquisition, "session_%s.json" % tv.stamp(T0 - 60)), os.path.join(cam.p.acquisition, "session_%s.json" % tv.stamp(t - 60)))
    rec = {"version": 1, "n": 1, "launch": "L1", "mode": mode, "boot_id": "boot-1", "t": keeper.iso(t - 61), "mono": 0.0, "log_size": 0,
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


def test_trial_day():
    t = lambda v: ageing.trial_day({} if v is None else {ageing.TRIAL_DAY: v})
    check("a trial may shorten the days of the rules, from a minute to less than a day", (t("1800"), t("60"), t("86399.5")) == (1800.0, 60.0, 86399.5))
    check("... anything else leaves them as they are", [t(v) for v in (None, "", "x", "59", "0", "-5", "86400", "1e9", "nan")] == [None] * 9,
          [t(v) for v in (None, "", "x", "59", "0", "-5", "86400", "1e9", "nan")])
    check("the tests count real days, and Monitor is told nothing of a trial", ageing.DAY == 86400.0 and "trial_day_s" not in asks.state())
    ageing.DAY = 1800.0
    try:
        check("a trial is said to Monitor even before any night asked for the ageing", asks.state().get("trial_day_s") == 1800.0
              and (asks.shown() or {}).get("trial_day_s") == 1800.0)
    finally:
        ageing.DAY = 86400.0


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
    began = []
    shown = lambda running=lambda: False, clock=clock: (asks.turn(clock, lambda: True, running), asks.state())[1]
    with mock.patch.object(asks.disks, "MAKING", ["/x"]):
        check("a file made for a download takes room for a while: nothing is begun", "download" in shown()["waiting"])
    asks_work, asks.work = asks.work, lambda cmd, held: began.append(cmd)
    with mock.patch.object(asks.disks, "night_bases", lambda: [os.path.join(root, x) for x in ("a", "b", "nowhere")]), mock.patch.object(ageing.time, "time", lambda: NOW):
        clock.since = (time.monotonic() - 4000, NOW - 4000)
        s = shown()
        check("the look of Campaign: what is to be done; the program is started for it, and told that the clock is right", len(began) == 1 and began[0][-1] == "--clock-good" and "--do" in began[0] and s["waiting"] is None and s["raw"] == 6 and s["todo"]["events"] == 3
              and {x["folder"] for x in s["first"]} == {a.folder} and s["first"][0]["days"] == 40.0 and json.dumps(s, allow_nan=False), s)
        busy = shown(lambda: True)
        check("... looked at again once it has worked: what is left", s["t"] and s["work"] is None)
        check("no look while a camera records: the last answer stays, and why", busy["waiting"] and busy["todo"] == s["todo"])
        check("... and no program", len(began) == 1)
        calls = []
        check("... nor once one started meanwhile", shown(lambda: calls.append(1) or len(calls) > 2)["waiting"] == "a camera records")
        check("a clock that is not steady yet is said, and nothing is old", shown(clock=ageing.Clock())["clock"] and asks.state()["todo"]["events"] == 0 and len(began) == 1)
        check("paused: kept in a file, nothing is started; then again", asks.change({"paused": True})[1]["paused"] is True and shown()["paused"] is True and len(began) == 1
              and asks.change({"paused": False})[1]["paused"] is False and shown() and len(began) == 2 and asks.change({"paused": "no"})[0] == 400)
        got = asks.shown()
        check("what Monitor shows: the next events, a few, and the nights that asked; nothing at all when no night asked for it", got["raw"] == 6 and len(got["first"]) <= asks.NEXT
              and [n["raw"] for n in got["nights"]] and got["ruled"] == len(got["nights"]) and json.dumps(got, allow_nan=False), got)
        asks._set(waiting=None, folders=0, work=None)
        check("...", asks.shown() is None and asks.change({"paused": True})[0] == 200 and asks.shown()["paused"] is True and asks.change({"paused": False})[0] == 200)
        asks._WAKE.clear()
        asks.change({"paused": False})
        check("let go on: the next look does not wait", asks._WAKE.is_set())
        shown()
        with open(asks._file(), "w") as f:
            f.write("{cut")
        check("a choice that cannot be read: paused", shown()["paused"] is True and len(began) == 3)
        os.remove(asks._file())
        out = []
        with mock.patch("builtins.print", lambda *x: out.append(" ".join(map(str, x)))):
            ageing.main([os.path.dirname(a.folder), os.path.dirname(b.folder), "--in-days", "30"])
        check("the program says it too, and as if it were later", "6 would be encoded" in out[-1] and "Nothing was done" in out[-1] and len(out) == 7, out)
    asks.work = asks_work
    check("nothing was written", tree(root) == before)


# ---- the encoding ------------------------------------------------------------------------------------------------------- #

def firsts(cam):
    return {n: events.read(cam.p.events, n)["first"] for n in events.names(cam.p.events)}


def right(cam, first, frames=12):
    """Every event reads back, and its frames are the ones recorded: the same, or as close as the quality "high" allows."""
    try:
        for n, f in first.items():
            got = te.content(cam, n)
            if len(got) != frames or max(max(abs(x - y) for x, y in zip(px, tv.high8(f + k))) for k, px in enumerate(got)) > encode.limits("high")[0]:
                return False
        return True
    except (events.EventError, encode.EncodeError) as e:
        print("        %s" % e)
        return False


def ended(cam, names):
    return te.files(cam) == sorted(n + e for n in names for e in te.DONE)


def test_work(base):
    root = os.path.join(base, "work")
    a, b, young, full = night(root, "a"), night(root, "b", t=T0 + 5000), night(root, "young", t=NOW - 86400), night(root, "full", mode="full")
    F = {c: firsts(c) for c in (a, b)}
    sheets = {n: [open(os.path.join(a.p.events, n + e), "rb").read() for e in (".csv", ".json")] for n in F[a]}
    others = tree(young.folder), tree(full.folder)
    todo = lambda clock=None, **k: ageing.survey([c.folder for c in (a, b, young, full)], "boot-now", NOW, clock)["todo"]
    told = []
    N = lambda: {n["folder"]: n for n in ageing.summary(ageing.survey([c.folder for c in (a, b, young, full)], "boot-now", NOW, None))["nights"]}
    by = N()
    check("the nights that asked for it are named with their rule, what is to do now and when the next one is old enough; the others are not",
          len(N()) == 3 and all(n["rules"] == [{k: RULE.get(k) for k in ("days", "free_gb", "quality")}] and (n["videos"], n["raw"], n["may"], n["undated"]) == (0, 3, 3, 0) for n in by.values())
          and (by[a.folder].get("now"), by[b.folder].get("now"), by[young.folder].get("now")) == (3, 3, None) and "next_t" not in by[a.folder]
          and NOW < by[young.folder]["next_t"] <= NOW + RULE["days"] * 86400 and ageing.summary(ageing.survey([c.folder for c in (a, b, young, full)], "boot-now", NOW, None))["ruled"] == 3, N())
    check("... a clock that cannot be trusted gives no date", all("next_t" not in n for n in ageing.summary(ageing.survey([young.folder], "boot-now", NOW, "leap"))["nights"]))
    w = ageing.Worker("boot-now", tell=told.append)
    why = w.run(todo())
    check("the old events of the nights that asked for it are videos, which read back as their frames", why is None and (w.done, w.failed) == (6, 0) and ended(a, F[a]) and ended(b, F[b])
          and right(a, F[a]) and right(b, F[b]), (why, w.done, te.files(a)))
    check("... their .csv and their sheets are as they were, and no other night was touched", {n: [open(os.path.join(a.p.events, n + e), "rb").read() for e in (".csv", ".json")] for n in F[a]} == sheets
          and (tree(young.folder), tree(full.folder)) == others)
    check("... said one by one, the oldest first, and written in the journal of their night", [x["done"] for x in told if "done" in x] == sorted(F[a]) + sorted(F[b]) and w.raw_bytes > w.bytes > 0
          and [json.loads(x)["event"] for x in open(os.path.join(a.p.events, encoder.JOURNAL))] == sorted(F[a]), told)
    check("nothing is left to do", todo() == [])
    by = N()
    check("... and the nights say so: their events are videos", (by[a.folder]["videos"], by[a.folder]["raw"], by[a.folder]["may"], by[a.folder].get("now")) == (3, 0, 0, None) and ageing.ruled(full.folder) is None, by[a.folder])


def test_no_gain(base):
    """A video as large as its raw file makes no room: the raw file stays, as it was, and it is not tried again."""
    cam = night(os.path.join(base, "no_gain"), "a")
    F, before, told = firsts(cam), tree(cam.p.events), []
    todo = lambda: ageing.survey([cam.folder], "boot-now", NOW, None)["todo"]
    with mock.patch.object(ageing.encoder, "LEAST", 1e-6):
        w = ageing.Worker("boot-now", tell=told.append)
        why = w.run(todo())
        only = lambda L: [x for x in L if "encoder" not in str(x)]
        now = tree(cam.p.events)
        check("videos that make no room: every raw file is as it was, no video is left, and it is not a failure", why is None and (w.done, w.failed, w.kept) == (0, 0, 3)
              and only(now) == only(before) and sum("kept" in x for x in told) == 3, (why, w.done, w.failed, w.kept, now, before))
    check("... they are never tried again", todo() == [] and right(cam, F))
    n = ageing.survey([cam.folder], "boot-now", NOW, None)["nights"][0]
    check("... and the night says that they stay raw", (n["videos"], n["raw"], n["may"]) == (0, 3, 0), n)
    b = night(os.path.join(base, "no_gain"), "b", t=T0 + 5000)
    ev, name = b.p.events, sorted(firsts(b))[0]
    at = ageing.encoder._at

    def stop(step):
        if step == "raw":
            raise KeyboardInterrupt
        return at(step)
    with mock.patch.object(ageing.encoder, "_at", stop):
        try:
            ageing.encoder.convert(ev, name, "high", "superfast", (tv.W, tv.H, tv.FMT), smaller=True)
        except KeyboardInterrupt:
            pass
    left = [x for x in te.files(b) if x.startswith(name)]
    with mock.patch.object(ageing.encoder, "LEAST", 1e-6):
        try:
            ageing.encoder.convert(ev, name, "high", "superfast", (tv.W, tv.H, tv.FMT), smaller=True)
            got = None
        except ageing.encoder.NotSmaller as e:
            got = e.args
    check("... nor a whole video left by a stop: it goes, the raw file stays", got and len(left) > 3 and not [x for x in te.files(b) if x.startswith(name) and x.endswith((".mkv", events.VIDEO_SHEET))] and right(b, firsts(b)), (got, left, te.files(b)))


def test_changed(base):
    """What changed between the decision and the event: it is looked at again."""
    root = os.path.join(base, "changed")
    S = lambda cam, clock=None: ageing.survey([cam.folder], "boot-now", NOW, clock)["todo"]

    def same(what, change, undo=lambda: None):
        cam = night(root, what.replace(" ", ""))
        first, todo, was = firsts(cam), S(cam), te.files(cam)
        change(cam)
        try:
            w = ageing.Worker("boot-now")
            w.run(todo)
        finally:
            undo()
        check("%s meanwhile: nothing is encoded" % what, len(todo) == 3 and w.done == 0 and te.files(cam) == was and right(cam, first), (w.done, te.files(cam)))

    def again(cam, **more):
        rec = launches.read(cam.p.acquisition)[0]
        launches.write(cam.p.acquisition, dict(rec, **more))
    same("marked read only", lambda c: setattr(host.HOST[0], "closed", (c.folder,)), lambda: setattr(host.HOST[0], "closed", ()))
    same("its rule taken away", lambda c: again(c, ageing=None))
    same("its rule changed", lambda c: again(c, ageing=dict(launches.read(c.p.acquisition)[0]["ageing"], quality="lossless")))
    same("a launch that may record", lambda c: launches.write(c.p.acquisition, dict(launches.read(c.p.acquisition)[0], n=2, launch="L2", closed=None, boot_id="boot-now", driver={"sid": os.getsid(0)})))
    locks = []

    def lock(cam, name):
        f = open(os.path.join(cam.p.events, name), "w")
        fcntl.flock(f, fcntl.LOCK_EX)
        locks.append(f)
    for name in (keeper.LOCK, encoder.LOCK):
        same("its %s at work" % name.split(".")[0], lambda c: lock(c, name), lambda: locks.pop().close())
    cam = night(root, "leap")
    w = ageing.Worker("boot-now")
    w.t0 = (w.t0[0] - 1000, w.t0[1])
    check("the clock leapt since the decision: nothing more goes by its age", w.run(S(cam)) == "the clock leapt" and w.done == 0)
    room = dict(RULE, days=None, free_gb=100)
    cam = night(root, "room", rule=room)
    free = [99 * 10 ** 9]
    with mock.patch.object(ageing.shutil, "disk_usage", lambda p: mock.Mock(free=free[0])):
        todo = S(cam)
        w = ageing.Worker("boot-now", tell=lambda x: free.__setitem__(0, 101 * 10 ** 9) if "done" in x else None)
        w.run(todo)
    check("by room: no further than needed", len(todo) == 3 and w.done == 1 and right(cam, firsts(cam)), (len(todo), w.done))
    cam = night(root, "full disk")
    with mock.patch.object(ageing.shutil, "disk_usage", lambda p: mock.Mock(free=1000)):
        w = ageing.Worker("boot-now", say=lambda t: locks.append(t))
        why = w.run(S(cam))
    check("no room for a video: it waits, nothing is lost and no event is given up", why is None and w.done == w.failed == 0 and right(cam, firsts(cam)) and ageing.put_off(cam.p.events, NOW) == set() and "no room" in str(locks))
    with mock.patch.object(encode, "encode_file", side_effect=encode.EncodeError("no")):
        D = lambda day: ageing.survey([cam.folder], "boot-now", NOW + day * 86400)["todo"]
        n, now = [], keeper.iso
        for day in (0, 0, 1.1, 2.2, 3.3, 9):
            with mock.patch.object(keeper, "iso", lambda t=None, day=day: now(NOW + day * 86400 if t is None else t)):
                todo = D(day)
                n.append(len(todo))
                ageing.Worker("boot-now").run(todo)
    check("events that cannot be encoded: tried again the next day, %d days in all, then left as they are" % encoder.TRIES, n == [3, 0, 3, 3, 0, 0] and right(cam, firsts(cam)), n)
    cam = night(root, "row", count=5)
    with mock.patch.object(encode, "encode_file", side_effect=encode.EncodeError("no")):
        w = ageing.Worker("boot-now")
        why = w.run(S(cam))
    check("several in a row: the turn ends, the others are not tried in vain", "in a row" in why and w.failed == ageing.ROW, (why, w.failed))
    cam = night(root, "noffmpeg")
    with mock.patch.object(encode, "available", lambda: "ffmpeg is not installed"):
        w = ageing.Worker("boot-now")
        why = w.run(S(cam))
    other = night(root, "othercodec", t=T0 + 9000)
    with mock.patch.object(encode, "lacks", lambda q, ff=None: "no such codec" if q == "lossless" else None):
        w2 = ageing.Worker("boot-now")
        mixed = [a._replace(event=a.event._replace(rule=dict(a.event.rule, quality="lossless"))) for a in S(cam)] + S(other)
        w2.run(mixed)
    check("a codec this ffmpeg has not: its events wait, those of another go", w2.done == 3 and len(S(cam)) == 3 and S(other) == [])
    check("no ffmpeg for a while: nothing is tried, no event is put off", "ffmpeg" in why and w.failed == 0 and len(S(cam)) == 3, why)
    stop = []
    with mock.patch.object(encode, "encode_file", side_effect=lambda *a, **k: (stop.append(1), (_ for _ in ()).throw(encode.EncodeError("ffmpeg ended with 255")))[1]):
        w = ageing.Worker("boot-now", stop=lambda: bool(stop))
        w.run(S(cam))
    check("a stop that reaches ffmpeg first is no failure", w.failed == 0 and len(S(cam)) == 3 and not os.path.exists(os.path.join(cam.p.events, encoder.STATE)))


def program(root, *args):
    """The program itself, in a process: the machine names its disks, and time has passed."""
    code = ("import sys, os, time; sys.path.insert(0, %r); real = time.time; from meteorlink.recording import ageing; ageing.place = lambda d: {'disk': 'ABCD-1234', 'path': os.path.realpath(d)}; "
            "time.time = lambda: real() + %r; sys.exit(ageing.main(sys.argv[1:], roots=[%r]))" % (tv.ROOT, NOW - time.time(), root))
    return [sys.executable, "-B", "-c", code, "--do", "--json", *args]


def test_killed(base):
    root = os.path.join(base, "killed")
    cam = night(root, "a", count=6, frames=30)
    first = firsts(cam)
    bad, seen, delay, i, t0 = [], set(), 0.3, 0, time.monotonic()
    while any(f.endswith(".bin") for f in te.files(cam)) and i < 60:
        p = subprocess.Popen(program(root, "--clock-good"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(delay)
        p.send_signal(signal.SIGKILL if i % 3 else signal.SIGTERM)
        p.wait(60)
        now = te.files(cam)
        seen.add(tuple(f.split("_F")[1] for f in now))
        if events.names(cam.p.events) != sorted(first) or not right(cam, first, 30):
            bad.append((i, delay, now))
        delay, i = 0.3 + (delay + 0.041 - 0.3) % 0.7, i + 1
    r = subprocess.run(program(root, "--clock-good"), capture_output=True, text=True, timeout=120)
    check("killed %d times at any moment (%d different states left): every event is whole each time, and all are encoded in the end, nothing left over (%.0f s)" % (i, len(seen), time.monotonic() - t0),
          not bad and len(seen) >= 2 and ended(cam, first) and r.returncode == 0 and not r.stderr, (bad[:2], te.files(cam), r.stderr[-300:]))


def test_campaign(base):
    """The program as Campaign runs it."""
    root = os.path.join(base, "campaign")
    cam = night(root, "a", count=6, frames=30)
    first = firsts(cam)
    r = subprocess.run(program(root), capture_output=True, text=True, timeout=60)
    check("without --clock-good nothing goes by its age", r.returncode == 0 and r.stdout == "" and not ended(cam, first), (r.stdout, r.stderr[-300:]))
    held = lambda: "a camera records" if asks.state().get("work", {}).get("done") else None
    t0 = time.monotonic()
    asks.work(program(root, "--clock-good"), held)
    w, took = asks.state()["work"], time.monotonic() - t0
    check("a camera starts: the program is stopped soon, what it did is counted, every event is whole", w["ended"] == "a camera records" and 1 <= w["done"] < 6 and took < 20 and w["busy"] is None and right(cam, first, 30), (w, took))
    asks.work(program(root, "--clock-good"), lambda: None)
    w, k = asks.state()["work"], asks.state()["total"]
    check("... the next turn does the rest; the total is kept on the machine", w["ended"] is None and w["failed"] == 0 and ended(cam, first) and right(cam, first, 30) and k["done"] == 6 and k["raw_bytes"] > k["bytes"] > 0, (w, k))
    asks.work([sys.executable, "-c", "import sys; print('not json'); sys.exit('boom')"], lambda: None)
    asks.work([sys.executable, "-c", "raise SystemExit(7)"], lambda: None)
    check("a program that fails is said", "7" in asks.state()["work"]["ended"])
    procs, popen = [], subprocess.Popen
    with mock.patch.object(asks.subprocess, "Popen", lambda *a, **k: procs.append(popen(*a, **k)) or procs[-1]):
        try:
            asks.work([sys.executable, "-c", "import time; time.sleep(60)"], lambda: 1 / 0)
        except ZeroDivisionError:
            pass
    check("whatever goes wrong in Campaign, the program is not left alone", procs and procs[0].poll() is not None)
    with mock.patch.object(asks, "write_json", side_effect=OSError("read only")):
        code = asks.change({"paused": True})[0]
    check("a pause that cannot be kept holds all the same, and says it", code == 500 and asks.state()["paused"] is True and asks.change({"paused": False})[0] == 200 and asks.state()["paused"] is False
          and asks.state()["total"]["done"] == 6)
    asks.change({"paused": True})
    asks._count({"raw_bytes": 1, "bytes": 1})
    os.remove(asks._file())
    asks._count({"raw_bytes": 1, "bytes": 1})
    asks._HOLD.clear()   # (as after a restart of Campaign)
    check("what is counted while it is paused never lets it go on", asks.state()["paused"] is True)
    asks.change({"paused": False})
    with mock.patch.object(asks, "STOP_S", 1.0):
        t0 = time.monotonic()
        asks.work([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('{}', flush=True); time.sleep(60)"], lambda: "paused" if time.monotonic() - t0 > 1 else None)
    check("... and one that does not stop is killed", time.monotonic() - t0 < 15 and asks.state()["work"]["ended"] == "paused")
    cmd = asks.command(True)
    check("the command: the program, its parent, the lowest priority", str(os.getpid()) in cmd and asks.PROGRAM in cmd and os.path.isfile(asks.PROGRAM) and (shutil.which("nice") is None or cmd[:3] == ["nice", "-n", "19"]), cmd)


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
    got = asks.offers()
    check("what the form offers is what a start takes", all(A(age_days=d, age_codec=q)[0] for q in got["qualities"] for d in got["days"] if not encode.lacks(q)) and got["quality"] in got["qualities"]
          and "ffv1_12" not in got["qualities"], got)
    check("the record says whether the clock was trusted, and where the night is", ageing.rule_here(RULE, "/tmp", None) == dict(RULE, clock=False, place=PLACE("/tmp"))
          and ageing.rule_here(RULE, "/tmp", True)["clock"] is True)
    seen = []
    with mock.patch.object(launch, "_start_night", lambda q: seen.append(q) or (200, {"out": "x"})), mock.patch.object(launch, "last_choices", lambda k: {}), mock.patch.object(launch.drivers, "cameras", lambda *a: []):
        launch.start_several({"camera": "a:1", "age_days": 3, "cameras": [{"camera": "a:1", "age_days": 3}, "b:2"]})
    check("several cameras: one given by its key alone does not take the rule of the form", ["age_days" in q for q in seen] == [True, False], seen)
    check("what a plan asks reaches the record of the launch only for the meteors only", ageing.asked({"mode": "meteors", "ageing": A(age_days=30)[0]}) and not ageing.asked({"mode": "full", "ageing": A(age_days=30)[0]}))
    assert launch.ageing is asks and nightctl
    # a program that cannot be started: said, and nothing is going on
    asks.work(["/nowhere/at/all"], lambda: None)
    w = asks.state()["work"]
    check("a program that cannot be started: it says so, and is over", w["until"] and "could not be started" in w["ended"], w)
    asks._set(waiting=None, folders=0, work={"kept": 3, "failed": 0})
    check("every event left raw, as its video makes no room: Monitor says it", asks.shown()["work"]["kept"] == 3)
    asks._set(waiting=None, folders=0, left_count=2, left=[{"folder": "/x", "why": "a copy"}] * 9)
    check("nights all left alone: Monitor says why, 5 of them at most", len(asks.shown()["left"]) == 5)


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
        test_trial_day()
        test_clock()
        asks.STATE_DIR = os.path.join(tmp, "state")   # (nothing of this machine is written)
        os.makedirs(asks.STATE_DIR)
        test_turn(tmp)
        test_start()
        why = encode.available()
        if why:
            print("SKIPPED: the encoding (%s)" % why)
        else:
            test_work(tmp)
            test_no_gain(tmp)
            test_changed(tmp)
            test_killed(tmp)
            test_campaign(tmp)
    finally:
        host.set_host(kept)
        ageing.place = real
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d checks, %d failed" % (tv.N[0], len(tv.FAILS)))
    return 1 if tv.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
