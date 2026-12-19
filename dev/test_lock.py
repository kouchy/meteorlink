#!/usr/bin/env python3
"""One MeteorLink Campaign per user: core.hold_lock, the lock campaign.py serve takes in its state folder.

    python3 dev/test_lock.py
"""

import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from meteorlink import core  # noqa: E402

FAIL = 0


def check(what, ok):
    global FAIL
    print(("ok   " if ok else "FAIL ") + what)
    FAIL += not ok


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOLD = ("import sys, time; sys.path.insert(0, %r); from meteorlink import core; core.hold_lock(sys.argv[1]); "
        "print('held', flush=True); time.sleep(30)" % ROOT)
TRY = "import sys; sys.path.insert(0, %r); from meteorlink import core; core.hold_lock(sys.argv[1]); print('held')" % ROOT

with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "campaign.lock")
    first = subprocess.Popen([sys.executable, "-c", HOLD, path], stdout=subprocess.PIPE, text=True)
    try:
        check("the first process takes the lock", first.stdout.readline().strip() == "held")
        check("the lock file names its pid", open(path).read().strip() == str(first.pid))
        second = subprocess.run([sys.executable, "-c", TRY, path], capture_output=True, text=True, timeout=20)
        check("a second process is refused", second.returncode != 0 and "held" not in second.stdout)
        check("the refusal names the pid of the first and what to do",
              ("pid %d" % first.pid) in second.stderr and "systemctl --user stop" in second.stderr)
    finally:
        first.kill()
        first.wait()
    third = subprocess.run([sys.executable, "-c", TRY, path], capture_output=True, text=True, timeout=20)
    check("killed, the first leaves no stale lock: the next one starts", third.returncode == 0 and "held" in third.stdout)
    fd = core.hold_lock(path)
    again = subprocess.run([sys.executable, "-c", TRY, path], capture_output=True, text=True, timeout=20)
    check("in this process too", again.returncode != 0)
    os.close(fd)

print("%d failure(s)" % FAIL)
sys.exit(1 if FAIL else 0)
