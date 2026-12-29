#!/usr/bin/env python3
"""The keeper under the night runner (campaign/nightrun.py, campaign/keepkey.py): started only for the night a trial
key names, never in the way of the night.

    python3 dev/test_keeper_night.py [--restart]

A night of the stand-in driver of dev/test_nightrun.py, with the real tools/keeper.py. The key: which night it
names, what it refuses. The runner: no key, no keeper; a keeper that is killed leaves the driver recording, the
night ends as always, without waiting for the keeper, whose last turn is handed to a process of its own. --restart: also waits the 30 s after
which a keeper that was killed is started again.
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
        put(camera="East", folder=nights, mode="meteors")
        check('a key that says "meteors": a keeper that removes is asked for', keepkey.for_plan(plan)[0]["mode"] == "meteors", keepkey.for_plan(plan))
        for bad in ({"camera": "East", "folder": nights, "mode": "auto"}, {"camera": "East", "folder": nights}, {"camera": "East", "folder": "trials", "mode": "witness"},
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


def night(tmp, name, key=True, keep=True, mode="witness", key_mode=None):
    """A night of the stand-in driver in tmp/<name>; key: the trial key names it; keep: its plan asks for a keeper.
    mode: what the plan asks; key_mode: what the key says when the runner reads it again (the same by default)."""
    base = os.path.join(tmp, name)
    state, out, p = tr.setup(base, camera_name="East", camera_key="fake:cam0")
    p["driver"]["features"] = ["fmdt_run", "segment_lines"]
    if keep:
        p["keep"] = {"mode": mode, "margin_s": 2.0, "hole_s": 30.0, "buffer_s": 360.0}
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
    """The key says "meteors": the launch is recorded as one, its keeper is started in the mode that removes; a key
    and a plan that do not say the same: a witness."""
    for name, mode, key_mode, want in (("met", "meteors", None, "meteors"), ("met-end", "meteors", None, "meteors"),
                                       ("met-key", "witness", "meteors", "witness"), ("met-plan", "meteors", "witness", "witness")):
        state, out = night(tmp, name, mode=mode, key_mode=key_mode)
        want0 = want
        pr = tr.start(state, {"FAKE_DRIVER_SEGMENTS": "1"})
        r = tr.wait_for(lambda: (tr.run_of(state).get("keeper") or {}).get("pid") and tr.run_of(state).get("status") == "running"
                        and tr.run_of(state), what="keeper started")
        tr.wait_for(lambda: journal(out), what="the journal of the keeper")
        with open(os.path.join(out, "acquisition", "launch_1.json")) as f:
            rec = json.load(f)
        args = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(r["keeper"]["pid"])], capture_output=True, text=True).stdout
        check("... its command: %s" % ("--mode meteors --with-parent (the runner gone, it removes nothing more)" if want == "meteors" else "no --mode"),
              ("--mode meteors --with-parent %d" % pr.pid in args) == (want == "meteors") and ("--mode" in args) == (want == "meteors") and "--drain" not in args, args)
        if name == "met-end":   # the night is stopped while the keeper that removes runs: stopped with the driver
            want = "both"
        elif want == "meteors":   # the key is changed while the keeper that removes runs: it is stopped, a witness follows
            kp = os.path.join(state, "no_config", "meteorlink", keepkey.NAME)
            with open(kp + ".tmp", "w") as f:
                json.dump({"camera": "East", "folder": os.path.dirname(out), "mode": "witness"}, f)
            os.replace(kp + ".tmp", kp)
            first = r["keeper"]["pid"]
            w = tr.wait_for(lambda: (tr.run_of(state).get("keeper") or {}).get("pid") not in (None, first) and tr.run_of(state),
                            timeout=40, what="a witness after the keeper that removes")
            starts = tr.wait_for(lambda: len([x for x in journal(out) if x.get("keeper") == "started"]) > 1
                                 and [x for x in journal(out) if x.get("keeper") == "started"], what="the journal of the witness")
            check("the key says witness while the keeper that removes runs: that keeper is stopped within seconds, the log says it, "
                  "and a witness is started in its place, which is not counted as a failure",
                  w["keeper"]["mode"] == "witness" and gone_pid(first) and [x.get("mode") for x in starts] == ["meteors", "witness"]
                  and "the keeper that removes is stopped" in log_of(out) and w["keeper"]["starts"] == 1 and w["keeper"]["off"] is None,
                  (w.get("keeper"), [x.get("mode") for x in starts], log_of(out)[-300:]))
            want = "both"
        tr.ask_stop(state, pr)
        rc = pr.wait(60)
        if name == "met-end":
            tr.wait_for(lambda: len([x for x in journal(out) if x.get("keeper") == "started"]) > 1, what="the last turn")
        log = log_of(out)
        check("plan %s, key %s: the launch is recorded as %s and its keeper is %s, which the log says in capitals when it removes"
              % (mode, key_mode or mode, "meteors" if mode == "meteors" else "full", want0),
              rc == 0 and rec["mode"] == ("meteors" if mode == "meteors" else "full") and r["keeper"]["mode"] == want0 and journal(out)[0].get("mode") == want0
              and ("MODE METEORS" in log) == (want == "both") and ("witness mode" in log) == (name != "met-end")
              and [x.get("mode") for x in journal(out) if x.get("keeper") == "started"][-1] == "witness",   # (the last turn: always a witness)
              (rc, rec["mode"], r["keeper"], journal(out)[:1]))
        if name == "met-end":
            check("the night ends while the keeper that removes runs: it is stopped with the driver, the log says it, and the last turn is a witness",
                  "the keeper that removes is stopped with the driver" in log and gone_pid(r["keeper"]["pid"])
                  and [x.get("mode") for x in journal(out) if x.get("keeper") == "started"] == ["meteors", "witness"]
                  and (tr.run_of(state).get("keeper") or {}).get("mode") == "witness", (tr.run_of(state).get("keeper"), log[-400:]))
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
          "keeper" in status.BLOCK_KEYS and "'camera_usb', 'keeper']" in js)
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
    files = sorted(os.listdir(os.path.join(out, "recording")))
    check("... and nothing of recording/ was touched by it", len(files) >= 1 and all(n.endswith(".bin") for n in files), files)


def main():
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="ml-kn-"))
    try:
        test_key(tmp)
        test_no_key(tmp)
        test_keeper_killed(tmp, "--restart" in sys.argv)
        test_meteors(tmp)
        test_end(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
