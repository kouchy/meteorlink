#!/usr/bin/env python3
"""Tests of the cores kept for the cameras (meteorlink/machine/cores.py): the choice on simulated processors (Raspberry Pi,
AMD, Intel with two kinds of cores), the claims, the limit on the work of the page; on Linux, a real night whose driver
takes its core.   python3 dev/test_cores.py"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
from meteorlink.campaign import nightrun  # noqa: E402
from meteorlink.machine import cores  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:300]) if not ok and detail else ""))


def machine(cpus):
    """A folder standing for /: [(siblings, capacity or None, max frequency or None)] by processor."""
    root = tempfile.mkdtemp()

    def put(path, v):
        p = os.path.join(root, cores.CPUS, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write("%s\n" % v)
    put("online", "0-%d" % (len(cpus) - 1))
    for i, (sib, cap, freq) in enumerate(cpus):
        put("cpu%d/topology/thread_siblings_list" % i, sib)
        if cap:
            put("cpu%d/cpu_capacity" % i, cap)
        if freq:
            put("cpu%d/cpufreq/cpuinfo_max_freq" % i, freq)
    return root


AUTO, OFF = {"mode": "automatic", "cores": []}, {"mode": "off", "cores": []}
PI = machine([(str(i), 1024, 2400000) for i in range(4)])
AMD = machine([("%d,%d" % (i % 4, i % 4 + 4), None, 5100000 + 50000 * (i % 4)) for i in range(8)])
HYBRID = machine([("%d-%d" % (i // 2 * 2, i // 2 * 2 + 1), None, 4800000) for i in range(4)] + [(str(i), None, 3500000) for i in range(4, 8)])
DUAL = machine([("0", None, None), ("1", None, None)])


def ids(root, conf=AUTO):
    return [c["cpus"] for c in cores.candidates(cores.topology(root), conf)]


def test_choice():
    check("lists of Linux", cores.cpu_list("0-2,5,7-8") == {0, 1, 2, 5, 7, 8} and cores.cpu_list("") == set())
    check("Raspberry Pi: two cores at most, never the first", ids(PI) == [[3], [2]], ids(PI))
    check("AMD: a core is given with its two processors", ids(AMD) == [[3, 7], [2, 6]], ids(AMD))
    check("Intel hybrid: a fast core first, then slow ones", ids(HYBRID)[0] == [2, 3] and len(ids(HYBRID)) == 4, ids(HYBRID))
    check("two cores: none to give", ids(DUAL) == [])
    check("off: none", ids(PI, OFF) == [])
    check("chosen by hand: in that order, those that exist", ids(PI, {"mode": "manual", "cores": [1, 9, 0]}) == [[1], [0]])


def test_setting(tmp):
    with mock.patch.dict(os.environ, XDG_CONFIG_HOME=tmp), mock.patch.object(cores, "can", lambda: True):
        check("off until it is chosen", cores.config() == OFF and cores.state(tmp, PI)["next"] == [])
        code, st = cores.change({"mode": "automatic"}, tmp, PI)
        check("automatic kept", code == 200 and cores.config() == AUTO and st["next"] == [3, 2], st)
        code, st = cores.change({"mode": "manual", "cores": [1]}, tmp, PI)
        check("chosen kept", code == 200 and st["chosen"] == [1] and st["next"] == [1], st)
        for bad in ({"mode": "x"}, {"mode": "manual", "cores": []}, {"mode": "manual", "cores": [1, 2, 3]}, {"mode": "manual", "cores": [7]},
                    {"mode": "manual", "cores": [1, 1]}, {"mode": "manual", "cores": "1"}, {"mode": "manual", "cores": [True]}):
            check("refused: %s" % json.dumps(bad), cores.change(bad, tmp, PI)[0] == 400 and cores.config()["cores"] == [1])
        check("refused with two cores", cores.change({"mode": "automatic"}, tmp, DUAL)[0] == 409)
        with open(cores.conf_path(), "w") as f:
            f.write("{broken")
        check("a broken file: off", cores.config() == OFF)


def test_claims(tmp):
    with mock.patch.object(cores, "can", lambda: True), mock.patch.object(cores, "_born", lambda pid: "77" if pid else ""):
        check("nothing claimed: every processor", cores.others(tmp, PI) == {0, 1, 2, 3})
        check("first camera", cores.claim(tmp, "a", AUTO, "cam1", PI) == [3])
        check("second camera, another core", cores.claim(tmp, "b", AUTO, "cam2", PI) == [2])
        check("third one: none left", cores.claim(tmp, "c", AUTO, "cam3", PI) is None)
        check("two cores stay for the rest", cores.others(tmp, PI) == {0, 1})
        check("the same runner again keeps one", cores.claim(tmp, "a", AUTO, "cam1", PI) == [3])
        cores.release(tmp, "a")
        check("given back", cores.others(tmp, PI) == {0, 1, 3})
        check("another choice meanwhile still leaves two cores", cores.claim(tmp, "d", {"mode": "manual", "cores": [0, 1]}, "", PI) == [0]
              and cores.claim(tmp, "e", {"mode": "manual", "cores": [1, 3]}, "", PI) is None)
        check("the page names the camera", {"id": 2, "cpus": [2], "camera": "cam2"} in cores.state(tmp, PI)["used"])
    with mock.patch.object(cores, "_born", lambda pid: "78"):
        check("a runner that died (its number used again) holds nothing", cores.others(tmp, PI) == {0, 1, 2, 3})


def test_children():
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        got = cores.children(os.getpid())
        check("the processes a process started (none can be told without /proc)", (p.pid in got) if os.path.isdir("/proc/self/task") else got == [], got)
    finally:
        p.kill()
        p.wait()


def test_gate():
    night, now, top, lowered = [True], [0], [0], []

    def piece():
        now[0] += 1
        top[0] = max(top[0], now[0])
        time.sleep(0.05)
        now[0] -= 1
        return threading.get_ident()

    def crowd(gate, n=6):
        top[0], who = 0, []
        th = [threading.Thread(target=lambda: who.append(gate.run(piece))) for _ in range(n)]
        [t.start() for t in th]
        [t.join() for t in th]
        return top[0], set(who), {t.ident for t in th}
    with mock.patch.object(cores, "lower_thread", lambda: lowered.append(threading.get_ident())):
        g = cores.Gate(lambda: night[0], 1)
        most, who, asked = crowd(g)
        check("a night: one at a time, by one thread of a low priority, never the thread that asks",
              most == 1 and len(who) == 1 and not who & asked and lowered == list(who), (most, who, lowered))
        check("that thread stays for the next image", crowd(g)[1] == who and len(lowered) == 1 and g.threads == 1, (lowered, g.threads))
        g2 = cores.Gate(lambda: True, 3)
        most, who, _ = crowd(g2, 9)
        check("three at a time when the machine allows three", most == 3 and len(who) == 3 and g2.threads == 3, (most, who))
        lowered.clear()
        most, who, asked = crowd(cores.Gate(lambda: False, 1))
        check("no night: as they come, by the thread that asks", most > 1 and who == asked and not lowered, (most, lowered))
        g = cores.Gate(lambda: True, 1)
        g.WAIT_S = 0.1
        hold, held = threading.Event(), threading.Event()
        first = threading.Thread(target=lambda: g.run(lambda: (held.set(), hold.wait(10))))
        first.start()
        held.wait(5)
        try:
            g.run(lambda: None)
            check("busy: said", False)
        except cores.Busy:
            check("busy: said, and the work that waited is forgotten", not g.jobs)
        lowered.clear()
        name, ident = g.run(lambda: (threading.current_thread().name, threading.get_ident()), slot=False)
        check("a video does not wait: a low thread of its own", name == "gate-alone" and lowered == [ident], (name, lowered))
        hold.set()
        first.join(5)
        g.WAIT_S = 30              # (from here nothing is meant to be refused, however slow this machine)
        check("free again", g.run(lambda: 7) == 7)
        try:
            g.run(lambda: 1 / 0)
            check("an error comes back to who asked", False)
        except ZeroDivisionError:
            check("an error comes back to who asked, and the low thread goes on", g.run(lambda: 8) == 8 and g.threads == 1)
        g.IDLE_S = 0.05
        g.run(lambda: None)        # (the thread reads how long it may stay idle when it starts to wait)
        for _ in range(100):
            if g.threads == 0:
                break
            time.sleep(0.05)
        ended, g.IDLE_S = g.threads == 0, 60
        check("a low thread with nothing to do ends, another one comes when needed", ended and g.run(lambda: 9) == 9 and g.threads == 1, g.threads)
        # a thread that cannot be started (the machine has no more): said, nothing left behind, and the next request works
        g3 = cores.Gate(lambda: True, 1)
        with mock.patch.object(threading.Thread, "start", mock.Mock(side_effect=RuntimeError("can't start new thread"))):
            try:
                g3.run(lambda: 1)
                check("a low thread that cannot be started: the error is said", False)
            except RuntimeError:
                check("a low thread that cannot be started: the error is said, nothing is left waiting", not g3.jobs and g3.threads == 0, (g3.jobs, g3.threads))
        check("and the next request is served", g3.run(lambda: 2) == 2 and g3.threads == 1)


DRIVER = '''#!/usr/bin/env python3
import os, signal, subprocess, sys, threading, time
stop = []
signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
first, mine = os.sched_getaffinity(0), os.environ.get("METEORLINK_DEDICATED_CPUS")
def other():
    os.sched_setaffinity(0, first)
    while not stop: time.sleep(0.1)
if mine and OBEY: os.sched_setaffinity(0, {int(c) for c in mine.split(",")})
threading.Thread(target=other).start()
while not stop: time.sleep(0.1)
'''


def night(tmp, name, obey=True, knows=True):
    state, drv = os.path.join(tmp, "state"), os.path.join(tmp, name + "-driver")
    with open(drv, "w") as f:
        f.write(DRIVER.replace("OBEY", str(obey)))
    os.chmod(drv, 0o755)
    nightrun.write_json(nightrun.files(state, name)["plan"], {
        "plan_id": name, "created": time.time(), "out": os.path.join(tmp, "nights", name), "until": None, "duration_min": None,
        "driver": {"name": "fake", "binary": drv, "dedicated_core": knows}, "camera": "c", "camera_name": name, "settings": {},
        "cores": AUTO, "time_log": False, "simulated": True, "fmdt": {"enabled": False, "why_off": "test"},
        # (never the files of chrony of this machine, nor its note of the clock set by hand)
        "chrony_etc": os.path.join(tmp, "no_chrony_etc"), "clock_note": os.path.join(tmp, "no_clock_note.json")})
    p = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "nightrun.py"), "run", "--state-dir", state, "--runner", name],
                         env=dict(os.environ, PYTHONPATH=ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return state, p


def log_of(tmp, name):
    try:
        with open(os.path.join(tmp, "nights", name, "acquisition", "night_runner.log")) as f:
            return f.read()
    except OSError:
        return ""


def until(cond, s=25):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        if cond():
            return True
        time.sleep(0.2)
    return False


def threads(pid):
    return [os.sched_getaffinity(t) for p in cores.session(pid) for t in cores.tasks(p)]


def test_nights(tmp):
    """Real processes: the driver takes its core, the rest stays off it, a second night takes another one."""
    every = os.sched_getaffinity(0)
    state, a = night(tmp, "a")
    run = lambda n: nightrun.read_json(nightrun.files(state, n)["run"], {}) or {}   # noqa: E731
    try:
        ok = until(lambda: cores.claims(state).get("a"))
        check("a core claimed", ok, log_of(tmp, "a"))
        mine = set(cores.claims(state)["a"]["cpus"])
        until(lambda: "camera driver:" in log_of(tmp, "a"))
        drv = lambda pid: [p for p in map(int, filter(str.isdigit, os.listdir("/proc"))) if cores._read("/proc/%d/stat" % p).rsplit(")", 1)[-1].split()[1:2] == [str(pid)]]   # noqa: E731
        d = drv(a.pid)[0]
        check("one thread of the driver on its core, the other one off it", until(lambda: sorted(map(sorted, threads(d))) == sorted([sorted(mine), sorted(every - mine)])), threads(d))
        check("the runner is off it", until(lambda: os.sched_getaffinity(a.pid) == every - mine))
        f = cores.Follower(state)
        f.tick()
        check("Campaign is off it", all(os.sched_getaffinity(t) == every - mine for t in cores.tasks(os.getpid())))
        check("still there once the night runs", until(lambda: run("a").get("status") == "running") and not time.sleep(6) and mine in threads(d))
        if len(ids("/")) > 1:
            _, b = night(tmp, "b")
            try:
                until(lambda: cores.claims(state).get("b"))
                hers = set(cores.claims(state)["b"]["cpus"])
                check("a second night has another core", not hers & mine)
                check("the first one leaves it", until(lambda: sorted(map(sorted, threads(d))) == sorted([sorted(mine), sorted(every - mine - hers)])), threads(d))
            finally:
                b.terminate()
                b.wait(40)
        a.terminate()
        a.wait(40)
        f.tick()
        check("given back at the end", cores.claims(state) == {} and os.sched_getaffinity(0) == every)
        for name, kw, said in (("old", {"obey": False}, "did not take its core"), ("none", {"knows": False}, "does not use one")):
            _, p = night(tmp, name, **kw)
            try:
                check("a driver that %s: said, nothing kept, the night goes on" % said, until(lambda: said in log_of(tmp, name))
                      and until(lambda: cores.claims(state) == {}) and p.poll() is None, log_of(tmp, name))
            finally:
                p.terminate()
                p.wait(40)
    finally:
        if a.poll() is None:
            a.terminate()
            a.wait(40)
    done = []
    t = threading.Thread(target=lambda: (cores.lower_thread(), done.append((os.getpriority(os.PRIO_PROCESS, threading.get_native_id()), os.getpriority(os.PRIO_PROCESS, os.getpid())))))
    t.start()
    t.join()
    check("a low priority is the one of its thread only", done and done[0][0] >= 10 and done[0][1] < done[0][0], done)


def test_routes(tmp):
    """The real server: the state read, an image refused while too many wait."""
    import http.client
    from http.server import ThreadingHTTPServer
    from meteorlink import web
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(path):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=20)
        c.request("GET", path)
        r = c.getresponse()
        return r.status, json.loads(r.read())
    full = cores.Gate(lambda: True, 1)
    full.WAIT_S = 0.05
    with mock.patch.object(web, "STATE_DIR", tmp), mock.patch.dict(os.environ, XDG_CONFIG_HOME=tmp), mock.patch.object(web, "GATE", full):
        code, st = get("/api/machine/cores")
        check("GET /api/machine/cores", code == 200 and st["mode"] == "off" and st["cores"], st)
        hold, held = threading.Event(), threading.Event()
        with mock.patch.object(cores, "lower_thread", lambda: None):
            busy = threading.Thread(target=lambda: full.run(lambda: (held.set(), hold.wait(20))))
            busy.start()
            held.wait(5)
            code, st = get("/api/replay/frame.png?folder=/x&g=1")
            check("an image while too many wait: 503, said", code == 503 and "try again" in st["error"], (code, st))
            hold.set()
            busy.join(5)
    srv.shutdown()
    srv.server_close()


test_choice()
with tempfile.TemporaryDirectory() as d:
    test_routes(d)
for fn in (test_setting, test_claims):
    with tempfile.TemporaryDirectory() as d:
        if fn is test_claims and cores.fcntl is None:
            continue
        fn(d)
test_children()
test_gate()
if cores.can() and ids("/"):
    with tempfile.TemporaryDirectory() as d:
        test_nights(d)
else:
    print("  (real nights: only on Linux, with three cores or more)")
print("%d checks, %d failed" % tuple(CHECKS))
sys.exit(1 if CHECKS[1] else 0)
