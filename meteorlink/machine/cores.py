"""Processor cores kept for the acquisitions, and the work of the page kept out of their way.

A camera cannot wait: a frame that nobody takes is lost. Two protections, the same on every Linux (ARM, Intel, AMD),
without any right:

- the page (always, during a night): what a request decodes or reads runs at a low priority, a few at a time
  (Gate): with many people looking, their images slow down, not the night;
- a dedicated core per camera (chosen in Machine, Processor; off by default): the part of the driver that takes the
  frames has a physical core of its own, and FMDT, the packing, Campaign and the other threads of the drivers stay on
  the others. Each night runner claims a core when it starts its driver (claim()), the driver goes there by itself (ENV;
  driver.toml says that it knows how: dedicated_core), and everything of MeteorLink stays off what is claimed now
  (others()). The other programs of the machine may still use these cores.

A disk shared by the recording and by somebody who reads a night is shared whatever the cores.
"""

import collections
import contextlib
import ctypes
import json
import os
import platform
import re
import sys
import threading
import time

try:
    import fcntl
except ImportError:
    fcntl = None

CPUS = "sys/devices/system/cpu"
MODES = ("off", "automatic", "manual")
KEEP = 2                                  # physical cores never given: FMDT, the page and the system need some
ENV = "METEORLINK_DEDICATED_CPUS"         # what a driver is told: where its thread that takes the frames goes ("2" or "2,6")
CLAIMS, LOCKFILE = "cores.json", "cores.lock"


def can():
    """Whether this system lets a program choose its cores (Linux)."""
    return hasattr(os, "sched_setaffinity") and fcntl is not None


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip("\0 \n")
    except (OSError, UnicodeDecodeError):
        return ""


def cpu_list(text):
    """{0, 1, 2, 5} of "0-2,5", the way Linux writes a set of processors."""
    res = set()
    for part in str(text).split(","):
        m = re.fullmatch(r"\s*(\d+)(?:-(\d+))?\s*", part)
        if m:
            res.update(range(int(m.group(1)), int(m.group(2) or m.group(1)) + 1))
    return res


# ------------------------------------------------------ the cores ------------------------------------------------- #

def topology(root="/"):
    """The physical cores: [{"id": first processor, "cpus": [...], "speed"}]. On Intel and AMD a core often shows as two
    processors, which share it: they are given together. speed: compares the kinds of cores of one machine."""
    base = os.path.join(root, CPUS)
    online = cpu_list(_read(base + "/online")) or set(range(os.cpu_count() or 1))
    res, seen = [], set()
    for c in sorted(online):
        if c in seen:
            continue
        d = "%s/cpu%d" % (base, c)
        same = (cpu_list(_read(d + "/topology/thread_siblings_list")) or {c}) & online | {c}
        seen |= same
        speed = _read(d + "/cpu_capacity") or _read(d + "/cpufreq/cpuinfo_max_freq")
        res.append({"id": c, "cpus": sorted(same), "speed": int(speed) if speed.isdigit() else 0})
    return res


def candidates(cores, conf):
    """The cores that may be dedicated, best first. automatic: never the one of processor 0, where Linux sends most of
    the interrupts of the devices; the fast ones first (a processor may have slow cores), then the last ones."""
    room = max(0, len(cores) - KEEP)
    if conf["mode"] == "manual":
        by = {c["id"]: c for c in cores}
        return [by[i] for i in conf["cores"] if i in by][:room]
    if conf["mode"] != "automatic":
        return []
    top = max((c["speed"] for c in cores), default=0)
    # the frequencies of the cores of one kind may differ by some percents (the best ones of a chip)
    return sorted((c for c in cores if 0 not in c["cpus"]), key=lambda c: (c["speed"] < 0.85 * top, -c["id"]))[:room]


# ----------------------------------------------------- the choice ------------------------------------------------- #

def conf_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "meteorlink", "cores.json")


def config():
    """{"mode": off | automatic | manual, "cores": [ids]}: kept for this user, used by the next nights."""
    try:
        d = json.loads(_read(conf_path()))
        if d["mode"] in MODES and all(type(c) is int for c in d["cores"]):
            return {"mode": d["mode"], "cores": d["cores"]}
    except (ValueError, KeyError, TypeError):
        pass
    return {"mode": "off", "cores": []}


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def state(state_dir, root="/"):
    """What the page shows: the cores, the choice, those the next nights would take, those in use now."""
    cores, conf = topology(root), config()
    why = "" if can() else "this system does not let a program choose its cores"
    if not why and len(cores) <= KEEP:
        why = "this processor has %d cores: none can be spared for a camera" % len(cores)
    return {"cores": [{"id": c["id"], "cpus": c["cpus"], "slow": c["speed"] < 0.85 * max(x["speed"] for x in cores)} for c in cores],
            "mode": conf["mode"], "chosen": conf["cores"], "most": max(0, len(cores) - KEEP), "why_not": why,
            "next": [c["id"] for c in candidates(cores, conf)],
            "automatic": [c["id"] for c in candidates(cores, {"mode": "automatic"})],
            "used": [{"id": min(c["cpus"]), "cpus": c["cpus"], "camera": c.get("camera") or ""} for c in claims(state_dir).values()]}


def change(p, state_dir, root="/"):
    """POST /api/machine/cores {mode, cores}: for the nights started from now on; one that runs keeps what it has."""
    st = state(state_dir, root)
    mode, ids = p.get("mode"), p.get("cores") or []
    if mode not in MODES:
        return 400, {"error": "mode: off, automatic or manual"}
    if mode != "off" and st["why_not"]:
        return 409, {"error": st["why_not"]}
    known = {c["id"] for c in st["cores"]}
    if not isinstance(ids, list) or any(type(i) is not int or i not in known for i in ids) or len(set(ids)) != len(ids):
        return 400, {"error": "cores: a list of the cores of this processor"}
    if mode == "manual" and not 1 <= len(ids) <= st["most"]:
        return 400, {"error": "choose 1 to %d cores: %d stay for the detection, the page and the system" % (st["most"], KEEP)}
    _write(conf_path(), {"mode": mode, "cores": ids if mode == "manual" else []})
    print("cores of the cameras: %s%s" % (mode, " %s" % ids if mode == "manual" else ""), flush=True)
    return 200, state(state_dir, root)


# ----------------------------------------------------- the claims ------------------------------------------------- #

def _born(pid):
    """When this process started, in ticks: a number used again by another process is not the same one."""
    s = _read("/proc/%d/stat" % pid)
    return s.rsplit(")", 1)[1].split()[19] if ")" in s else ""


def claims(state_dir):
    """{runner id: {"cpus", "pid", "born", "camera"}}: the cores in use now, by runners that are alive."""
    try:
        d = json.loads(_read(os.path.join(state_dir, CLAIMS)))
        return {k: v for k, v in d.items() if v["cpus"] and v["born"] and _born(v["pid"]) == v["born"]}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}


@contextlib.contextmanager
def _locked(state_dir):
    with open(os.path.join(state_dir, LOCKFILE), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def claim(state_dir, rid, conf, camera="", root="/"):
    """A core for the camera of the runner rid (this process): its processors, None when there is none left to give."""
    if not can() or conf.get("mode") not in ("automatic", "manual"):
        return None
    with _locked(state_dir):
        now = claims(state_dir)
        now.pop(rid or "", None)
        taken = {c for v in now.values() for c in v["cpus"]}
        cores = topology(root)
        free = [c for c in candidates(cores, {"mode": conf["mode"], "cores": conf.get("cores") or []}) if not taken & set(c["cpus"])]
        held = sum(1 for c in cores if taken & set(c["cpus"]))
        if not free or held >= len(cores) - KEEP:   # the choice may have changed since the other nights started
            return None
        now[rid or ""] = {"cpus": free[0]["cpus"], "pid": os.getpid(), "born": _born(os.getpid()), "camera": camera}
        _write(os.path.join(state_dir, CLAIMS), now)
        return free[0]["cpus"]


def release(state_dir, rid):
    """The core of this runner is given back."""
    if can() and os.path.exists(os.path.join(state_dir, CLAIMS)):
        with _locked(state_dir):
            now = claims(state_dir)
            now.pop(rid or "", None)
            _write(os.path.join(state_dir, CLAIMS), now)


def others(state_dir, root="/"):
    """The processors that no camera has now: all of them when no core is dedicated."""
    every = cpu_list(_read(os.path.join(root, CPUS, "online"))) or set(range(os.cpu_count() or 1))
    return every - {c for v in claims(state_dir).values() for c in v["cpus"]} or every


# ------------------------------------------------- moving the programs ------------------------------------------------ #

def tasks(pid):
    """The threads of a process."""
    try:
        return [int(t) for t in os.listdir("/proc/%d/task" % pid)]
    except (OSError, ValueError):
        return []


def session(sid):
    """The processes of a session (a camera driver and what it started)."""
    res = []
    for p in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if p.isdigit():
            f = _read("/proc/%s/stat" % p).rsplit(")", 1)[-1].split()
            if len(f) > 3 and f[3] == str(sid):
                res.append(int(p))
    return res


def on(pids, cpus):
    """Whether a thread of these processes runs on exactly these processors: the driver took its core."""
    for t in (t for p in pids for t in tasks(p)):
        with contextlib.suppress(OSError):
            if os.sched_getaffinity(t) == set(cpus):
                return True
    return False


def children(pid):
    """The processes a process started and that live (Linux; none where it cannot be told)."""
    out = []
    for t in tasks(pid):
        with contextlib.suppress(OSError, ValueError):
            with open("/proc/%d/task/%d/children" % (pid, t)) as f:
                out += [int(x) for x in f.read().split()]
    return out


def move(pids, cpus, but=None):
    """Put every thread of these processes on cpus, except those whose cores are exactly `but` (the urgent ones of a
    driver). What cannot be moved is left where it is."""
    for t in (t for p in pids for t in tasks(p)):
        with contextlib.suppress(OSError):   # it ended meanwhile
            now = os.sched_getaffinity(t)
            if now != set(cpus) and (but is None or now != set(but)):
                os.sched_setaffinity(t, cpus)


class Follower:
    """Campaign itself: its threads leave the cores of the cameras, and come back when they are free."""

    def __init__(self, state_dir):
        self.dir, self.now = state_dir, None

    def tick(self):
        if not can():
            return
        cpus = others(self.dir)
        if self.now is None and not claims(self.dir):
            self.now = cpus   # nothing dedicated: left as it was started
        if cpus != self.now:
            move([os.getpid()] + children(os.getpid()), cpus)   # (and what it runs: the ffmpeg of a long video)
            self.now = cpus


# ------------------------------------------------- the work of the page ----------------------------------------------- #

IOPRIO_SET = {"x86_64": 251, "aarch64": 30, "riscv64": 30, "armv7l": 314, "armv6l": 314}


_LOW = threading.local()


def lowered():
    """This thread was lowered (lower_thread): it must end with what it is doing."""
    return getattr(_LOW, "on", False)


def lower_thread():
    """This thread, for ever: after the others for the processor (nice 10) and for the disk (class idle, followed by some
    schedulers of Linux only). For a thread that only does heavy work (Gate): never the one of a request, which serves
    the next requests of its connection. Should one be lowered all the same, lowered() says so to the server, which
    closes its connection."""
    if not sys.platform.startswith("linux"):   # elsewhere a priority is the one of the whole process
        return
    _LOW.on = True
    with contextlib.suppress(OSError):
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
    n = IOPRIO_SET.get(platform.machine())
    if n and (sys.maxsize > 2 ** 32) == ("64" in platform.machine()):   # not a 32-bit Python on a 64-bit system
        with contextlib.suppress(OSError, AttributeError):
            ctypes.CDLL(None, use_errno=True).syscall(n, 1, 0, 3 << 13)   # this thread, class idle


class Busy(Exception):
    """Too many requests wait already."""


class Job:
    """A piece of work handed to another thread: its result or its error come back to who asked."""
    __slots__ = ("fn", "args", "taken", "done", "result", "error")

    def __init__(self, fn, args):
        self.fn, self.args, self.taken, self.done, self.result, self.error = fn, args, False, threading.Event(), None, None

    def do(self):
        try:
            self.result = self.fn(*self.args)
        except BaseException as e:   # given back to the thread that asked, which raises it
            self.error = e
        finally:
            self.done.set()


class Gate:
    """The heavy work of the page. Without a night the thread of the request does it, as it comes. During a night it
    is handed to threads of a low priority, `most` at a time (one for four processors), and the thread of the request
    waits for the result: that thread keeps its own priority, so its connection goes on serving the next requests
    (lowering it instead meant a new connection for each image: a priority cannot be raised back)."""
    WAIT_S = 15
    IDLE_S = 60   # a low thread with nothing to do for this long ends

    def __init__(self, night, most=None):
        self.night, self.most = night, most or max(1, (os.cpu_count() or 1) // 4)
        self.cond, self.jobs, self.threads, self.idle = threading.Condition(), collections.deque(), 0, 0
        self.asked, self.is_night = -1e9, False

    def _night(self):
        now = time.monotonic()
        if now - self.asked > 2:
            self.asked = now
            self.is_night = bool(self.night())
        return self.is_night

    def busy(self):
        """Whether a night runs (looked at every 2 s at most): no work that nobody waits for is added then."""
        return self._night()

    def run(self, fn, *args, slot=True):
        """fn(*args): its result, or the error it raised. Busy when, during a night, no low thread took it within
        WAIT_S. slot=False: a low thread of its own, for what already runs one at a time (it waits for nobody)."""
        if not self._night():
            return fn(*args)
        job = Job(fn, args)
        if not slot:
            threading.Thread(target=self._alone, args=(job,), daemon=True, name="gate-alone").start()
        else:
            with self.cond:
                if len(self.jobs) >= self.idle and self.threads < self.most:
                    # (a thread that cannot be started, the machine having no more of them, raises here: nothing
                    # is queued and nothing counted, so the next request tries again)
                    threading.Thread(target=self._low, daemon=True, name="gate-low").start()
                    self.threads += 1
                self.jobs.append(job)
                self.cond.notify_all()
                end = time.monotonic() + self.WAIT_S
                while not job.taken:
                    left = end - time.monotonic()
                    if left <= 0:
                        self.jobs.remove(job)
                        raise Busy("a night is being recorded and other people are reading images: try again in a moment")
                    self.cond.wait(left)
        job.done.wait()
        if job.error is not None:
            raise job.error
        return job.result

    @staticmethod
    def _alone(job):
        lower_thread()
        job.do()

    def _low(self):
        """A thread of a low priority: the work that waits, one piece after the other."""
        lower_thread()
        while True:
            with self.cond:
                end = time.monotonic() + self.IDLE_S
                while not self.jobs:
                    left = end - time.monotonic()
                    if left <= 0:
                        self.threads -= 1
                        return
                    self.idle += 1
                    self.cond.wait(left)
                    self.idle -= 1
                job = self.jobs.popleft()
                job.taken = True
                self.cond.notify_all()   # who waits for its work to be taken
            job.do()
            job = None   # an image, or an error and what it holds, is not kept while this thread waits for the next
