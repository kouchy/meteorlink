#!/usr/bin/env python3
"""The alerts of a night that keeps the meteors only (campaign/status.py, keeper_alerts): FMDT stopped on purpose,
and what left the buffer without any look of FMDT.

    python3 dev/test_keep_alerts.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.campaign import status  # noqa: E402

FAILED = []


def check(what, ok, detail=""):
    print(("ok    " if ok else "FAIL  ") + what + ("" if ok else "   " + str(detail)[:600]))
    if not ok:
        FAILED.append(what)


def block(meteors=True, keeper=None, state=None, free=100.0, rate=50.0):
    plan = {"keep": {"mode": "meteors", "by": "start"}} if meteors else {}
    return {"_plan": plan, "_run": {"keeper": keeper} if keeper is not None else {}, "disk": {"rate_gb_h": rate, "free_gb": free},
            "_keep": 20.0, "keeper": {"state": state}}


def alerts(b, running=True, paused=False):
    out = []
    status.keeper_alerts(b, running, paused, lambda level, text, key=None: out.append((level, key, text)))
    return out


def main():
    live = {"pid": 4242, "mode": "meteors"}
    a = alerts(block(meteors=False), paused=True)
    check("a full recording, FMDT stopped: the usual warning", len(a) == 1 and a[0][:2] == ("warn", "fmdt-paused") and "NOTHING" not in a[0][2], a)
    a = alerts(block(keeper=live), paused=True)
    check("meteors only, FMDT stopped: the warning says that nothing is removed and how long the disk holds at the rate of the camera",
          len(a) == 1 and a[0][:2] == ("warn", "fmdt-paused") and "NOTHING recorded meanwhile is removed" in a[0][2] and "1 h 36 min" in a[0][2], a)
    a = alerts(block(keeper=live, free=None), paused=True)
    check("... a disk that does not tell its room: the warning without the time", len(a) == 1 and "left at this rate" not in a[0][2], a)
    a = alerts(block(keeper={"pid": 4242, "mode": "witness"}), paused=True)
    check("... a keeper that removes nothing (witness): the usual warning", len(a) == 1 and "NOTHING" not in a[0][2], a)
    check("nothing removed without analysis: no alert", alerts(block(keeper=live, state={"pid": 4242, "unanalysed": 0, "fps": 25.0})) == [])
    a = alerts(block(keeper=live, state={"pid": 4242, "unanalysed": 750, "fps": 25.0}))
    check("images removed without analysis: an error, in seconds", len(a) == 1 and a[0][:2] == ("error", "keep-unanalysed") and "30 s of images" in a[0][2], a)
    a = alerts(block(keeper=live, state={"pid": 4242, "unanalysed": 45000, "fps": 25.0}))
    check("... in minutes once there is a minute of them", len(a) == 1 and "30 min of images" in a[0][2], a)
    a = alerts(block(keeper=live, state={"pid": 4242, "unanalysed": 750}))
    check("... counted in images when the rate is not known", len(a) == 1 and "750 images" in a[0][2], a)
    check("the state of another keeper (of a launch before): no alert", alerts(block(keeper=live, state={"pid": 1, "unanalysed": 750, "fps": 25.0})) == [])
    check("a night that is over: no alert", alerts(block(keeper=live, state={"pid": 4242, "unanalysed": 750, "fps": 25.0}), running=False) == [])
    for odd in ("x", None, -3, 2.5, True, [1]):
        try:
            got = alerts(block(keeper=live, state={"pid": 4242, "unanalysed": odd, "fps": "?"}))
            ok = got == [] or (odd is True and len(got) == 1)
        except Exception as e:   # noqa: BLE001
            got, ok = repr(e), False
        check("a state file that says %r: no failure" % (odd,), ok, got)
    print("\n%d failed" % len(FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
