#!/usr/bin/env python3
"""Runs the checks and the test suites of dev/ (docs/dev/testing.md), the short set or all of them.

    python3 dev/run_tests.py                 the short set: the static checks and every suite but the long ones
    python3 dev/run_tests.py --full          everything: the short set, then the long suites (LONG, below)
    python3 dev/run_tests.py --long          the long suites alone
    python3 dev/run_tests.py --python ~/v311/bin/python --python ~/v314/bin/python
                                             under several Pythons at once (each runs its suites one after the other)
    python3 dev/run_tests.py --list          what each set holds, and nothing run

Every suite runs, whatever the ones before did. The end of what a failed one printed is shown, and the exit status
is 1. What each suite printed is kept in a folder named at the end (--keep: also when everything passed).
Ctrl-C stops the run: the suites being run are stopped by it, no other one is started.
"""
import argparse
import concurrent.futures
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# The long suites: more than half a minute each, most of it spent waiting (a night that runs, timeouts, a clock).
# They are run with --full, before a push, and when what they check is changed: the night runner, the drivers,
# the schedule, the installer. Everything else is the short set, run at each change.
LONG = ("test_nightrun.py", "test_keeper_night.py", "test_drivers.py", "test_schedule.py", "test_twilight.py", "test_soak.py", "test_install.sh")

PYFLAKES = ("campaign.py", "catalog.py", "nightrun.py", "tools", "meteorlink", "drivers", "dev")
say_lock = threading.Lock()
stop = threading.Event()   # Ctrl-C: nothing more is started


def say(line):
    with say_lock:
        print(line, flush=True)


def suites():
    """(short, long): the names of the suites of dev/, sorted. A name of LONG that is no file is an error."""
    names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(HERE, "test_*.py")))
    extra = [n for n in ("test_install.sh", "test_layer.mjs", "test_logfmt.mjs", "test_passage.mjs") if os.path.exists(os.path.join(HERE, n))]
    gone = [n for n in LONG if n not in names + extra]
    if gone:
        sys.exit("dev/run_tests.py: LONG names what is not in dev/: %s" % ", ".join(gone))
    return [n for n in names + extra if n not in LONG], [n for n in LONG]


def command(name, python):
    """The command of a suite, or None with the reason when this machine cannot run it."""
    path = os.path.join("dev", name)
    if name.endswith(".py"):
        return [python, "-u", "-B", path], None
    tool = "bash" if name.endswith(".sh") else "node"
    if not shutil.which(tool):
        return None, "%s is not installed" % tool
    return [tool, path], None


def static(python, first):
    """The static checks, as (title, command or None, reason). check_page.py reads the JavaScript of the page with
    Node.js: once, under the first Python."""
    out = [("check_names.py", [python, "-B", "dev/check_names.py"], None)]
    if first:
        node = shutil.which("node") and shutil.which("npx")
        out.append(("check_page.py", [python, "-B", "dev/check_page.py"] if node else None, "node or npx is not installed"))
    has = subprocess.run([python, "-c", "import pyflakes"], capture_output=True).returncode == 0
    out.append(("pyflakes", [python, "-m", "pyflakes", *PYFLAKES] if has else None, "pyflakes is not installed for %s" % python))
    return out


def run(tag, title, cmd, logs):
    """Runs one command. Returns (title with its tag, passed, seconds)."""
    log = os.path.join(logs, "%s_%s.log" % (tag, title))
    t0 = time.monotonic()
    with open(log, "wb") as f:   # (a file, not a pipe: a program a suite left behind holds nothing)
        rc = subprocess.run(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT).returncode
    dt = time.monotonic() - t0
    with open(log, "rb") as f:
        lines = f.read().decode("utf-8", "replace").splitlines()
    last = lines[-1].strip() if lines else ""
    if rc in (-2, 130):   # stopped by Ctrl-C
        stop.set()
        say("stop  %-6s %-28s %6.1f s" % (tag, title, dt))
    elif rc == 0:
        say("ok    %-6s %-28s %6.1f s  %s" % (tag, title, dt, last[:80]))
    else:
        say("FAIL  %-6s %-28s %6.1f s  exit status %d\n%s" % (tag, title, dt, rc, "\n".join("      | " + ln[:200] for ln in lines[-15:])))
    return "%s (%s)" % (title, tag), rc == 0, dt


def version(python):
    try:
        r = subprocess.run([python, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        sys.exit("dev/run_tests.py: %s does not run: %s" % (python, e))
    if r.returncode != 0:
        sys.exit("dev/run_tests.py: %s does not run: %s" % (python, r.stderr.strip()[-200:]))
    return r.stdout.strip()


def main():
    ap = argparse.ArgumentParser(description="The checks and the test suites of dev/: the short set (default), or all of them.")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--full", action="store_true", help="the short set, then the long suites")
    g.add_argument("--long", action="store_true", help="the long suites alone")
    ap.add_argument("--python", action="append", metavar="PATH", help="a Python to run the suites with (may be given several times; default: this one)")
    ap.add_argument("--list", action="store_true", help="say what each set holds, and run nothing")
    ap.add_argument("--keep", action="store_true", help="keep what the suites printed, also when everything passed")
    a = ap.parse_args()
    short, long_ = suites()
    if a.list:
        print("short set (%d): check_names.py check_page.py pyflakes %s" % (len(short) + 3, " ".join(short)))
        print("long suites (%d): %s" % (len(long_), " ".join(long_)))
        return 0
    # (a path is made absolute: the suites run from the root of the repository, not from the folder of the caller)
    pythons = [os.path.abspath(p) if os.sep in p else p for p in (os.path.expanduser(p) for p in (a.python or [sys.executable]))]
    tags = [version(p) for p in pythons]
    if len(set(tags)) < len(tags):   # (two Pythons of the same version: told apart by their rank)
        tags = ["%s#%d" % (t, i + 1) for i, t in enumerate(tags)]
    names = long_ if a.long else short + long_ if a.full else short
    logs = tempfile.mkdtemp(prefix="meteorlink-tests-")
    t0 = time.monotonic()
    skipped = []

    def queue(i):
        """What the Python of rank i runs, in order: its suites; the first one also runs what needs no Python."""
        python, tag, res = pythons[i], tags[i], []
        if not a.long:
            for title, cmd, why in static(python, i == 0):
                if stop.is_set():
                    return res
                if cmd:
                    res.append(run(tag, title, cmd, logs))
                else:
                    skipped.append("%s: %s" % (title, why))
        for n in names:
            if stop.is_set():
                return res
            if not n.endswith(".py") and i:
                continue   # (bash, node: once)
            cmd, why = command(n, python)
            if cmd:
                res.append(run(tag if n.endswith(".py") else "-", n, cmd, logs))
            else:
                skipped.append("%s: %s" % (n, why))
        return res

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(pythons)) as ex:
        futures = [ex.submit(queue, i) for i in range(len(pythons))]
        try:
            concurrent.futures.wait(futures)
        except KeyboardInterrupt:
            stop.set()   # (the suites being run got the Ctrl-C themselves; the queues end after them)
    if stop.is_set():
        print("\nstopped (Ctrl-C). What each one printed: " + logs)
        return 130
    done = [r for f in futures for r in f.result()]
    failed = [t for t, ok, _ in done if not ok]
    total = time.monotonic() - t0
    print()
    for s in skipped:
        print("NOT RUN  " + s)
    what = "the long suites" if a.long else "everything" if a.full else "the short set (--full: the long suites too)"
    print("%s, Python %s: %d run, %d failed, %d not run, in %d min %02d s" % (what, " and ".join(tags), len(done), len(failed), len(skipped), total // 60, total % 60))
    if failed:
        print("FAILED: " + ", ".join(failed))
    if failed or a.keep:
        print("what each one printed: " + logs)
    else:
        shutil.rmtree(logs, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
