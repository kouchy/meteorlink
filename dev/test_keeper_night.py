#!/usr/bin/env python3
"""The keeper under the night runner (campaign/nightrun.py): one that removes when Start asked for the meteors only
(campaign/keepmode.py), a witness for the night a trial key names (campaign/keepkey.py), never in the way of the
night.

    python3 dev/test_keeper_night.py [--restart]

A night of the stand-in driver of dev/test_nightrun.py, with the real tools/keeper.py. The key: which night it
names, what it refuses. The runner: no key, no keeper; a keeper that is killed leaves the driver recording, the
night ends as always, without waiting for the keeper, whose last turn is handed to a process of its own. --restart: also waits the 30 s after
which a keeper that was killed is started again.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.campaign import disks, keepkey, nightrun, status  # noqa: E402
from meteorlink.recording import host  # noqa: E402
import test_nightrun as tr  # noqa: E402

FAILS = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:600]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


class Closed(host.Host):
    def __init__(self, folder):
        self.folder = folder

    def read_only(self, path, tree=False):
        return "marked so by the test" if (os.path.abspath(path) + os.sep).startswith(self.folder + os.sep) else None


def test_key(tmp):
    conf = os.path.join(tmp, "conf", "campaign.toml")
    os.makedirs(os.path.dirname(conf))
    old = dict(disks.CFG)
    disks.CFG.update(config=conf, base=None)
    nights = os.path.join(tmp, "trials")
    os.makedirs(nights)
    plan = {"out": os.path.join(nights, "2026-12-20", "East"), "camera_name": "East", "camera_key": "basler:1", "fmdt": {"enabled": True},
            "driver": {"features": ["fmdt_run", "segment_lines"]}}
    put = lambda **k: open(keepkey.path(), "w").write(json.dumps(k))
    try:
        check("no key: no keeper anywhere, and nothing is said", keepkey.for_plan(plan) == (None, None))
        put(camera="East", folder=nights, mode="witness")
        check("a key that names the camera and a folder above the night: a keeper in witness mode, with the usual values",
              keepkey.for_plan(plan) == ({"mode": "witness", "margin_s": 2.0, "hole_s": 30.0, "buffer_s": 360.0}, None), keepkey.for_plan(plan))
        put(camera="basler:1", folder=nights, mode="witness", margin_s=3, buffer_s=600)
        check("the camera by its key, and values of its own", keepkey.for_plan(plan)[0] == {"mode": "witness", "margin_s": 3.0, "hole_s": 30.0, "buffer_s": 600.0})
        check("another camera, a night elsewhere, the folder of the key itself: not this night, nothing is said",
              keepkey.for_plan(dict(plan, camera_name="West", camera_key="x")) == (None, None)
              and keepkey.for_plan(dict(plan, out=os.path.join(tmp, "nights", "2026-12-20", "East"))) == (None, None)
              and keepkey.for_plan(dict(plan, out=nights)) == (None, None)
              and keepkey.for_plan(dict(plan, out=nights + "2/East")) == (None, None))
        k, why = keepkey.for_plan(dict(plan, fmdt={"enabled": False}))
        check("a night without detection: no keeper, and why", k is None and "no detection" in (why or ""), why)
        k, why = keepkey.for_plan(dict(plan, driver={"features": ["fmdt_run"]}))
        check("a driver that does not say it announces its segments: no keeper, and why", k is None and "segment_lines" in (why or ""), why)
        was = host.HOST[0]
        host.set_host(Closed(nights))
        try:
            k, why = keepkey.for_plan(plan)
        finally:
            host.set_host(was)
        check("a folder that is read only: refused, and why", k is None and "nothing is written" in (why or ""), why)
        for bad in ({"camera": "East", "folder": nights, "mode": "auto"}, {"camera": "East", "folder": nights, "mode": "meteors"},   # (the key never asks for the keeper that removes)
                    {"camera": "East", "folder": nights}, {"camera": "East", "folder": "trials", "mode": "witness"},
                    {"camera": "", "folder": nights, "mode": "witness"}, {"camera": "East", "folder": nights, "mode": "witness", "margin_s": -1},
                    {"camera": "East", "folder": nights, "mode": "witness", "buffer_s": True}, ["x"]):
            open(keepkey.path(), "w").write(json.dumps(bad))
            k, why = keepkey.for_plan(plan)
            check("a file that is not a key (%s): no keeper, and why" % json.dumps(bad)[:60], k is None and "not a trial key" in (why or ""), why)
        open(keepkey.path(), "w").write("{half")
        check("a file cut short: no keeper, and why", keepkey.for_plan(plan)[0] is None and keepkey.for_plan(plan)[1])
    finally:
        disks.CFG.clear()
        disks.CFG.update(old)


def night(tmp, name, key=True, keep=True, mode="witness", key_mode=None, more=None, fmdt=None, until=None):
    """A night of the stand-in driver in tmp/<name>; key: the trial key names it; keep: its plan asks for a keeper.
    mode: what the plan asks; key_mode: what the key says when the runner reads it again (the same by default);
    more: added to the "keep" of the plan ("by": "start": asked in Start); fmdt: its "fmdt"; until: it ends in so
    many seconds."""
    base = os.path.join(tmp, name)
    state, out, p = tr.setup(base, camera_name="East", camera_key="fake:cam0", **(dict(fmdt=fmdt) if fmdt else {}),
                             **(dict(until=tr.until_in(until)) if until else {}))
    p["driver"]["features"] = ["fmdt_run", "segment_lines"]
    if keep:
        p["keep"] = dict({"mode": mode, "margin_s": 2.0, "hole_s": 30.0, "buffer_s": 360.0}, **(more or {}))
    nightrun.write_json(nightrun.files(state)["plan"], p)
    conf = os.path.join(state, "no_config", "meteorlink")   # (where tr.start() tells the runner its configuration is)
    os.makedirs(conf, exist_ok=True)
    if key:
        with open(os.path.join(conf, keepkey.NAME), "w") as f:
            json.dump({"camera": "East", "folder": os.path.dirname(out), "mode": key_mode or mode}, f)
    return state, out


def gone_pid(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        pass
    return False


def test_meteors(tmp):
    """Start asked for the meteors only: the launch is recorded as one and its keeper is started in the mode that
    removes; the last turn empties the buffer only when the night reached its end. A plan whose conditions do not
    hold, or that Start did not ask: a launch recorded in full, a witness."""
    trk = {"preset": dict(tr.setup(os.path.join(tmp, "x"))[2]["fmdt"]["preset"], options="--mtn-no-reg --trk-all")}
    for name, keep, fmdt, until, want in (
            ("met", {"by": "start"}, trk, None, "meteors"),                 # stopped by hand: the buffer stays
            ("met-end", {"by": "start"}, trk, 25, "meteors"),              # (25 s: a keeper started late on a busy machine) reaches its end: the last turn drains
            ("met-trk", {"by": "start"}, None, None, "witness"),           # a preset without --trk-all
            ("met-buf", {"by": "start", "buffer_s": 5.0}, trk, None, "witness"),   # a buffer of less than 3 segments
            ("met-key", {}, trk, None, "witness")):                        # "meteors" that Start did not ask (a plan of before)
        state, out = night(tmp, name, mode="meteors", key_mode="witness", more=keep, fmdt=fmdt, until=until)
        pr = tr.start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
        r = tr.wait_for(lambda: (tr.run_of(state).get("keeper") or {}).get("pid") and tr.run_of(state).get("status") == "running"
                        and tr.run_of(state), what="keeper started")
        tr.wait_for(lambda: journal(out), what="the journal of the keeper")
        with open(os.path.join(out, "acquisition", "launch_1.json")) as f:
            rec = json.load(f)
        args = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(r["keeper"]["pid"])], capture_output=True, text=True).stdout
        check("%s: its command: %s" % (name, "--mode meteors --with-parent (the runner gone, it removes nothing more)" if want == "meteors" else "no --mode"),
              ("--mode meteors --with-parent %d" % pr.pid in args) == (want == "meteors") and ("--mode" in args) == (want == "meteors") and "--drain" not in args, args)
        check("%s: ... and it is asked to give the long holes to a second look of FMDT (--catchup)" % name, "--catchup" in args.split(), args)
        if not until:
            tr.ask_stop(state, pr)
        rc = pr.wait(60)
        starts = lambda: [x.get("mode") for x in journal(out) if x.get("keeper") == "started"]
        tr.wait_for(lambda: len(starts()) > 1, what="the last turn")
        log = log_of(out)
        check("%s: the launch is recorded as %s and its keeper is %s, which the log says in capitals when it removes"
              % (name, "meteors" if want == "meteors" else "full", want),
              rc == 0 and rec["mode"] == ("meteors" if want == "meteors" else "full") and r["keeper"]["mode"] == want and journal(out)[0].get("mode") == want
              and ("METEORS ONLY" in log) == (want == "meteors") and ("witness mode" in log) == (want != "meteors"),
              (rc, rec["mode"], r["keeper"], journal(out)[:1], log[-300:]))
        if want == "meteors":
            check("%s: the keeper that removes is stopped with the driver, and the last turn %s" % (
                      name, "removes what is left of the buffer: the night reached its end" if until else "is a witness: the night was stopped, its buffer stays, and the log says how to remove it"),
                  "the keeper that removes is stopped with the driver" in log and gone_pid(r["keeper"]["pid"])
                  and starts() == ["meteors", "meteors" if until else "witness"]
                  and ("its last turn also removes what is left of the buffer" in log) == bool(until)
                  and ("--mode meteors --drain" in log) == (not until), (starts(), log[-500:]))
        elif keep.get("by"):
            check("%s: Start asked for the meteors only and the conditions do not hold: the log says that nothing is removed, and why" % name,
                  "NOTHING IS REMOVED during this launch" in log and ("--trk-all" in log if name == "met-trk" else "3 segments" in log)
                  and starts()[-1] == "witness" and "--drain" not in log, log[-500:])
        else:
            check("%s: a witness to the end" % name, starts() == ["witness", "witness"] and "--drain" not in log, starts())
        left = sorted(n for n in os.listdir(os.path.join(out, "recording")) if not n.endswith(".csv"))
        check("... (the stand-in driver says no rate: its keeper decides nothing) nothing of recording/ went", bool(left) and not os.path.exists(os.path.join(out, "events", "removed.jsonl")), left)


def log_of(out):
    try:
        with open(os.path.join(out, "acquisition", "night_runner.log")) as f:
            return f.read()
    except OSError:
        return ""


def journal(out):
    try:
        with open(os.path.join(out, "events", "keeper.jsonl")) as f:
            return [json.loads(x) for x in f if x.endswith("\n")]   # (a line being written is not read)
    except OSError:
        return []


def test_no_key(tmp):
    for name, key, keep in (("nokey", False, False), ("gone", False, True)):
        state, out = night(tmp, name, key=key, keep=keep)
        pr = tr.start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
        tr.wait_for(lambda: tr.run_of(state).get("status") == "running", what="running")
        time.sleep(2.5)
        r = tr.run_of(state)
        tr.ask_stop(state, pr)
        rc = pr.wait(60)
        if not keep:
            check("no key, a plan that asks for nothing: no keeper, no events folder, nothing about it in the log, the night ends as always",
                  rc == 0 and "keeper" not in r and not os.path.exists(os.path.join(out, "events")) and "keeper" not in log_of(out), (rc, r.get("keeper"), log_of(out)[-400:]))
        else:
            check("a plan that asks for a keeper while the key is gone: no keeper is started, the log says why, the night ends as always",
                  rc == 0 and (r.get("keeper") or {}).get("pid") is None and not os.path.exists(os.path.join(out, "events"))
                  and "(WW) keeper: the trial key does not name this night any more" in log_of(out), (rc, r.get("keeper"), log_of(out)[-300:]))


def test_keeper_killed(tmp, restart):
    state, out = night(tmp, "kill")
    pr = tr.start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
    r = tr.wait_for(lambda: (tr.run_of(state).get("keeper") or {}).get("pid") and tr.run_of(state).get("status") == "running"
                    and tr.run_of(state), what="keeper started")
    pid, drv = r["keeper"]["pid"], r["pids"]["driver"]
    tr.wait_for(lambda: journal(out), what="the journal of the keeper")
    j = journal(out)
    check("the key names the night: a keeper is started for the launch, in witness mode, and the log says it removes nothing",
          j[0].get("keeper") == "started" and j[0].get("mode") == "witness" and j[0].get("launch") == 1
          and "keeper started (witness mode" in log_of(out) and "removes nothing" in log_of(out), (j[:1], log_of(out)[-300:]))
    cmd = nightrun.command_of(pid)
    check("... the program of tools/, for this folder and this launch, with the boot of the machine",
          "tools/keeper.py" in cmd and out in cmd and "--launch 1" in cmd and "--boot " + nightrun.boot_id() in cmd, cmd)
    os.kill(pid, signal.SIGKILL)
    tr.wait_for(lambda: "keeper: it ended" in log_of(out), what="the runner sees the keeper gone")
    time.sleep(1.5)
    r = tr.run_of(state)
    check("the keeper is killed: the driver records on, the night is running, the log says when it is started again",
          nightrun.alive(drv) and r["status"] == "running" and r["pids"]["driver"] == drv and r["keeper"]["pid"] is None
          and "started again in 30 s; the night records all the same" in log_of(out), (r["status"], r.get("keeper")))
    if restart:
        r = tr.wait_for(lambda: (tr.run_of(state).get("keeper") or {}).get("pid") and tr.run_of(state), timeout=45, what="keeper started again")
        check("... and it is started again after 30 s, while the same driver records", r["keeper"]["starts"] == 2 and nightrun.alive(drv)
              and r["pids"]["driver"] == drv, r.get("keeper"))
    tr.ask_stop(state, pr)
    rc = pr.wait(120)
    check("the night ends as always", rc == 0 and tr.run_of(state)["status"] == "finished", (rc, tr.run_of(state).get("status")))
    tr.wait_for(lambda: journal(out)[-1].get("keeper") == "ended", timeout=60, what="the last turn of the keeper")


def test_end(tmp):
    state, out = night(tmp, "end")
    pr = tr.start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
    r = tr.wait_for(lambda: (tr.run_of(state).get("keeper") or {}).get("pid") and tr.run_of(state), what="keeper started")
    pid = r["keeper"]["pid"]
    tr.wait_for(lambda: journal(out), what="the journal of the keeper")
    tr.wait_for(lambda: os.path.exists(os.path.join(out, "events", "keeper_state.json")), what="the state file of the keeper")
    old = dict(disks.CFG)
    disks.CFG.update(config=os.path.join(state, "no_config", "meteorlink", "campaign.toml"), base=None)
    try:
        info = status.keeper_info(out, nightrun.read_json(nightrun.files(state)["plan"], {}), tr.run_of(state), time.time())
        none = status.keeper_info(out, {}, {}, time.time())
        disks.CFG.update(config=os.path.join(tmp, "elsewhere", "campaign.toml"))
        nothing = status.keeper_info(out, {}, {}, time.time())
    finally:
        disks.CFG.clear()
        disks.CFG.update(old)
    st = (info or {}).get("state") or {}
    check("Monitor is given the keeper: the key, the mode, the process the runner started, what its last turn found, the events",
          info and info.get("key") == {"camera": "East", "folder": os.path.dirname(out), "mode": "witness"} and info.get("mode") == "witness"
          and (info.get("runner") or {}).get("pid") == pid and st.get("launch") == 1 and st.get("pid") == pid and st.get("mode") == "witness"
          and 0 <= st.get("age_s", -1) < 60 and info.get("events") == [] and info.get("n_events") == 0, info)
    js = open(os.path.join(ROOT, "static", "app", "monitor", "status.js")).read()
    check("... and the block of the camera carries it to the page (the two lists of what a block holds)",
          {"keeper", "encoder"} < set(status.BLOCK_KEYS) and sorted(re.findall(r"'(\w+)'", js.split("const BLOCK = [", 1)[1].split("]", 1)[0])) == sorted(status.BLOCK_KEYS))
    check("... a night without keeper is still given the key as long as its file is there; no key, no keeper: nothing",
          none and none.get("key") and none.get("runner") is None and nothing is None, (none, nothing))
    t0 = time.time()
    tr.ask_stop(state, pr)
    rc = pr.wait(60)
    took = time.time() - t0
    check("at the end of the night the runner does not wait for the keeper: it stops it and hands its last turn to a process of its own",
          rc == 0 and tr.run_of(state)["status"] == "finished" and not nightrun.alive(pid) and took < 15
          and "keeper: its last turn is done by a process of its own" in log_of(out), (rc, took, log_of(out)[-400:]))
    tr.wait_for(lambda: journal(out)[-1].get("keeper") == "ended" and journal(out)[-1].get("over"), timeout=60, what="the last turn of the keeper")
    j = [x for x in journal(out) if "keeper" in x]
    check("... which ends by itself: the keeper of the night says it was stopped, the one of the last turn that the launch is over",
          [x.get("keeper") for x in j] == ["started", "ended", "started", "ended"] and j[1].get("why") == "stopped"
          and j[3].get("over") and j[3].get("why") != "stopped", j)
    st = nightrun.read_json(os.path.join(out, "events", "keeper_state.json"), {})
    check("... and its state file tells the end (the launch is over)", st.get("over") is True and st.get("launch") == 1, st)
    open(os.path.join(out, "events", "evt_20261220_000000_L1_F5.bin"), "wb").close()
    info = status.keeper_info(out, {"keep": {"mode": "witness"}}, {}, time.time())
    check("Monitor is given the events of the folder", info.get("events") == ["evt_20261220_000000_L1_F5"] and info.get("n_events") == 1, info)
    check("... each with what is known of it: here a file without its sheet, raw and empty", info.get("events_info") == [{"name": "evt_20261220_000000_L1_F5", "bytes": 0, "video": False}], info.get("events_info"))
    with open(os.path.join(out, "events", "evt_20261220_000000_L1_F5.json"), "w") as f:
        json.dump({"version": 1, "event": "evt_20261220_000000_L1_F5", "frames": 50, "first_ut": "20261220_000000.000000", "last_ut": "20261220_000001.960000"}, f)
    os.utime(os.path.join(out, "events"), None)
    status.KEEP_NAMES.clear()
    status.KEEP_SHEETS.clear()
    line = status.keeper_info(out, {"keep": {"mode": "witness"}}, {}, time.time())["events_info"][0]
    check("... and with its sheet: when, how long, how many frames", (line.get("frames"), line.get("seconds"), line.get("video")) == (50, 1.96, False)
          and abs(line.get("utc", 0) - 1797724800.0) < 1, line)
    os.remove(os.path.join(out, "events", "evt_20261220_000000_L1_F5.json"))
    files = sorted(os.listdir(os.path.join(out, "recording")))
    check("... and nothing of recording/ was touched by it", len(files) >= 1 and all(n.endswith(".bin") for n in files), files)


def test_next_start(tmp):
    """A night that keeps the meteors only is noted as soon as it records (a power cut writes nothing at the end);
    stopped by hand it keeps its buffer, and the next start of the same camera, in another folder and whatever its
    mode, has a keeper remove what is left."""
    from meteorlink.campaign import keepleft
    trk = {"preset": dict(tr.setup(os.path.join(tmp, "y"))[2]["fmdt"]["preset"], options="--mtn-no-reg --trk-all")}
    state, out = night(tmp, "left-a", mode="meteors", key_mode="witness", more={"by": "start"}, fmdt=trk)
    pr = tr.start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
    tr.wait_for(lambda: (tr.run_of(state).get("keeper") or {}).get("pid") and tr.run_of(state).get("status") == "running", what="keeper started")
    try:
        tr.wait_for(lambda: keepleft.noted(state), timeout=20, what="the night noted")
        check("a night that keeps the meteors only is noted while it records, before any end", keepleft.noted(state) == [os.path.abspath(out)], keepleft.noted(state))
        tr.wait_for(lambda: journal(out), what="the journal of the keeper")
    finally:
        tr.ask_stop(state, pr)
        pr.wait(60)
    tr.wait_for(lambda: [x.get("keeper") for x in journal(out) if "keeper" in x] == ["started", "ended", "started", "ended"], timeout=60, what="its last turn")
    check("... stopped by hand, it keeps its buffer", (keepleft.left(out) or {}).get("segments", 0) >= 1 and keepleft.camera_of(out) == "fake:cam0",
          (keepleft.left(out), keepleft.camera_of(out)))
    state2, out2 = night(tmp, "left-b", fmdt=trk)
    keepleft.note(out, state2, prune=False)   # (each stand-in night has a state folder of its own)
    pr2 = tr.start(state2, {"FAKE_DRIVER_SEGMENTS": "1"})
    try:
        tr.wait_for(lambda: "this camera is launched again" in log_of(out2), timeout=40, what="the next start empties the buffer left")
        tr.wait_for(lambda: "asked by a later launch of the same camera" in log_of(out), timeout=20, what="the keeper asked for the night of before")
        check("the next start of the camera, a night recorded in full in another folder, has a keeper remove what the night of before left",
              out in log_of(out2) and "asked by a later launch of the same camera" in log_of(out), (log_of(out2)[-300:], log_of(out)[-300:]))
        check("... and a night recorded in full is not noted itself", keepleft.noted(state2) == [os.path.abspath(out)], keepleft.noted(state2))
        tr.wait_for(lambda: len([x for x in journal(out) if x.get("keeper") == "ended"]) == 3, timeout=60, what="the keeper asked for has ended")
    finally:
        tr.ask_stop(state2, pr2)
        pr2.wait(60)


def test_encoder(tmp):
    """A plan that asks for videos: the record of the launch says so and an encoder is started, given to a process of its
    own at the end; for the events of a night that keeps its meteors only, for the segments of a full recording. Never for
    a codec that is none, nor for a night with a keeper that only looks."""
    r, why = nightrun.Runner.__new__(nightrun.Runner), []   # (only what tells how it ended)
    r.say, r.encoder_busy, r.encoder_tries, r.encoder_off, r.encoder_wait, r.encoder_next, r.launch_rec, r.driver = lambda m: None, 0, 0, None, None, None, None, None
    for rc in (4, 3, 1, -9, 4):
        r.encoder, r.encoder_tries = types.SimpleNamespace(poll=lambda rc=rc: rc), r.encoder_tries + 1
        r._tend_encoder("x")
        why.append(r.encoder_wait)
    check("why the encoder is asked again: the reason of its last end, never the one of before", [bool(x) for x in why] == [True, True, False, False, True] and "another" in why[0] and "written" in why[1], why)
    trk = {"preset": dict(tr.setup(os.path.join(tmp, "z"))[2]["fmdt"]["preset"], options="--mtn-no-reg --trk-all")}
    good = {"quality": "high", "speed": "superfast"}

    def lines(out):
        try:
            with open(os.path.join(out, "events", "encoder.jsonl")) as f:
                return [json.loads(x) for x in f if x.endswith("\n")]
        except OSError:
            return []
    for name, codec, keep, want in (("enc", good, {"by": "start"}, True), ("enc-bad", {"quality": "best", "speed": "fast"}, {"by": "start"}, False),
                                    ("enc-full", good, None, True), ("enc-mute", good, None, False), ("enc-why", None, None, False), ("enc-witness", good, {"by": "key", "mode": "witness"}, False), ("enc-none", None, {"by": "start"}, False)):
        state, out = night(tmp, name, key=name == "enc-witness", key_mode="witness", keep=keep is not None, mode="meteors", more=keep, fmdt=trk)
        p = nightrun.read_json(nightrun.files(state)["plan"], {})
        if name == "enc-why":   # (what Campaign writes for a scheduled evening whose codec cannot be made)
            nightrun.write_json(nightrun.files(state)["plan"], dict(p, codec_why="video: no ffmpeg"))
        rule = {"quality": "high", "speed": "superfast", "days": 30.0, "free_gb": None}   # (ageing: for the events of a night that has no video)
        if name == "enc-none":
            nightrun.write_json(nightrun.files(state)["plan"], dict(p, ageing=rule))
        if codec:
            nightrun.write_json(nightrun.files(state)["plan"], dict(p, ageing=rule, codec=codec, **({"driver": dict(p["driver"], features=["fmdt_run"])} if name == "enc-mute" else {})))
        pr = tr.start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
        tr.wait_for(lambda: tr.run_of(state).get("status") == "running", what="running")
        tr.wait_for((lambda: lines(out)) if want else (lambda: "keeper started" in log_of(out) or keep is None), what="the encoder, or the keeper")
        if not want:
            time.sleep(1.5)
        with open(os.path.join(out, "acquisition", "launch_1.json")) as f:
            rec = json.load(f)
        check("%s: the rule of the ageing is in the record of the launch%s" % (name, "" if name == "enc-none" else " of no other night"), (rec.get("ageing") is None if name != "enc-none" else {k: rec["ageing"][k] for k in rule} == rule and isinstance(rec["ageing"]["clock"], bool) and "place" in rec["ageing"]), rec)
        pid = next((int(x.rsplit("pid ", 1)[1]) for x in log_of(out).splitlines() if "encoder started" in x), None)
        cmd = nightrun.command_of(pid) if pid else ""
        nice = min(19, os.getpriority(os.PRIO_PROCESS, pid)) if pid else None
        said = tr.run_of(state).get("encoder")
        t0 = time.time()
        tr.ask_stop(state, pr)
        rc, took, log = pr.wait(60), time.time() - t0, log_of(out)
        if want:
            check("a plan that asks for the events in a video: the record of the launch says so, an encoder is started for it, and the log says what it replaces",
                  rec.get("codec") == good and rec["mode"] == ("meteors" if keep else "full") and ("--threads 2 --check-threads 1" in cmd) == (keep is None) and "tools/encoder.py" in cmd and "--launch 1" in cmd
                  and "--with-parent %d" % pr.pid in cmd and ("each event is" if keep else "each segment is") + " REPLACED by a checked video" in log, (rec, cmd, log[-400:]))
            check("... after the driver and FMDT for the processor", nice == min(19, os.getpriority(os.PRIO_PROCESS, 0) + (19 if keep else 10)), nice)
            check("... and run.json, for Monitor: its pid, its codec, the launch; then that the launch is over", said and (said["pid"], said["codec"], said["n"], said["mode"], said["off"], said["why"])
                  == (pid, good, 1, rec["mode"], None, None) and tr.run_of(state)["encoder"]["pid"] is None and tr.run_of(state)["encoder"]["off"] == "the launch is over", (said, tr.run_of(state).get("encoder")))
            check("... the night ends as always, without waiting for it: what is left is done by a process of its own", rc == 0 and took < 20
                  and tr.run_of(state)["status"] == "finished" and gone_pid(pid) and "encoder: what is left is done by a process of its own" in log, (rc, took, log[-400:]))
            tr.wait_for(lambda: [x.get("encoder") for x in lines(out)].count("started") == 2, timeout=60, what="the last encoder")
            # (its journal, not the pid of its state file: that is the one of the encoder before until this one writes its own)
            tr.wait_for(lambda: lines(out)[-1].get("encoder") == "ended", timeout=150, what="the last encoder ends by itself")
            check("... which ends by itself once the keeper is done", lines(out)[-1].get("encoder") == "ended" and lines(out)[-1].get("why") is None, lines(out))
        else:
            check("%s: no encoder, no codec in the record of the launch%s" % (name, ", and the log says why" if codec else ""), rc == 0 and "codec" not in rec
                  and (said is None if not codec and name != "enc-why" else said["why"] and said["pid"] is None) and pid is None and not lines(out) and ("what it records stays raw" in log) == bool(codec)
                  and ("video: no ffmpeg: this night stays raw" in log) == (name == "enc-why") and ("does not announce its segments" in log) == (name == "enc-mute"), (rec, log[-300:]))


def main():
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="ml-kn-"))
    try:
        test_key(tmp)
        test_no_key(tmp)
        test_keeper_killed(tmp, "--restart" in sys.argv)
        test_meteors(tmp)
        test_end(tmp)
        test_next_start(tmp)
        test_encoder(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
