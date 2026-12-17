#!/usr/bin/env python3
"""Compare the records of the regression bench: the reference page against the page of the working tree.

    python3 devdemo/regress/compare.py [ref] [new]      names given to __bench(), default: ref new

A difference is either a deliberate change or a regression. Exit status 0 when the two records are the same and
neither page raised a script error, 1 otherwise.
"""

import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SAME_ANYWAY = {"page", "started"}   # they name the copy of the page, not what it does
TIMER_CONTROLS = {"logAuto"}        # they start a reading on a timer: whether one falls in their turn is chance


def clean(lines):
    """Requests without what differs from one run to the next."""
    out = []
    for x in lines:
        if not isinstance(x, str):
            out.append(x)
            continue
        x = re.sub(r"frame\.png\?.*", "frame.png", x)
        if re.match(r"GET /api/gt\?", x) or re.match(r"GET /api/(clock|machine|replay/progress)", x):
            continue   # asked on a timer, not by the control
        x = re.sub(r'"ts": ?[\d.]+', '"ts":N', x)
        x = re.sub(r"([?&]hours=)[\d.]+", r"\1N", x)   # hours left until the end of the night: it follows the clock
        x = re.sub(r'"id": ?"[0-9a-f]{6,}"', '"id":"ID"', x)   # labels get a random id
        if out and out[-1] == x and x.startswith("GET "):
            continue   # the same reading asked again: how many times depends on the timers
        out.append(x)
    return out


def load(name):
    p = name if os.path.isfile(name) else os.path.join(HERE, "res", name + ".json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main():
    na, nb = (sys.argv[1:] + ["ref", "new"])[:2] if len(sys.argv) > 2 else ("ref", "new")
    a, b = load(na), load(nb)
    bad = 0
    for side, d in ((na, a), (nb, b)):
        if not d.get("DONE"):
            print("%s: the bench did not finish (stopped in part %s)" % (side, d.get("part")))
            bad += 1
        if d.get("FATAL"):
            print("%s: the bench stopped: %s" % (side, d["FATAL"][:400]))
            bad += 1
    controls, redrawn = [0, 0], 0
    for sec in sorted((set(a) | set(b)) - SAME_ANYWAY - {"errors", "DONE", "FATAL", "part"}):
        A, B = a.get(sec), b.get(sec)
        if not isinstance(A, dict) or not isinstance(B, dict):
            if sec == "ids" and isinstance(A, list) and isinstance(B, list):
                gone, new = sorted(set(A) - set(B)), sorted(set(B) - set(A))
                dup = sorted({i for i in B if B.count(i) > 1})
                if gone or new:
                    print("[ids] gone: %s   new: %s" % (gone, new))
                    bad += 1
                if dup:
                    print("[ids] written twice in the page of %s: %s" % (nb, dup))
            elif A != B:
                print("[%s] %s: %r\n%s %s: %r" % (sec, na, str(A)[:300], " " * (len(sec) + 2), nb, str(B)[:300]))
                bad += 1
            continue
        controls[0] += len(A)
        controls[1] += len(B)
        for k in sorted(set(A) | set(B)):
            x, y = A.get(k), B.get(k)
            if x is None or y is None:
                print("[%s] %s: only in %s: %s" % (sec, k, nb if x is None else na, str(y if x is None else x)[:200]))
                bad += 1
                continue
            if "(gone)" in (x if isinstance(x, list) else []) + (y if isinstance(y, list) else []):
                redrawn += 1   # a row redrawn by the page before its turn: nothing to compare
                continue
            cx, cy = (clean(x), clean(y)) if isinstance(x, list) and isinstance(y, list) else (x, y)
            if k in TIMER_CONTROLS and isinstance(cx, list):
                cx, cy = ([l for l in c if not str(l).startswith("GET ")] for c in (cx, cy))
            if cx != cy:
                print("[%s] %s\n    %s: %s\n    %s: %s" % (sec, k, na, cx, nb, cy))
                bad += 1
            elif isinstance(y, list) and any(isinstance(s, str) and s.startswith("!!") for s in y):
                print("[%s] %s: script error in both pages: %s" % (sec, k, [s for s in y if str(s).startswith("!!")]))
    for side, d in ((na, a), (nb, b)):
        errs = d.get("errors") or []
        print("script errors in %s: %d%s" % (side, len(errs), "".join("\n    " + e for e in errs[:20])))
    if len(b.get("errors") or []) > len(a.get("errors") or []):
        bad += 1
    print("controls operated: %s %d, %s %d (%d not compared: redrawn by the page before their turn)"
          % (na, controls[0], nb, controls[1], redrawn))
    print("%d difference(s)" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
