#!/usr/bin/env python3
"""Snapshot of what the dashboard answers to every read-only request, to compare before and after a change of the code.

    python3 dev/snapshot_api.py take http://10.42.0.1:8765 before.json
    ... change the code, restart the dashboard ...
    python3 dev/snapshot_api.py take http://10.42.0.1:8765 after.json
    python3 dev/snapshot_api.py compare before.json after.json

Only GET requests are sent: nothing is started, stopped or written by the dashboard. The list of requests is built
from the answers themselves (the nights come from /api/replay/sources), so nothing here names a disk or a night.

Many values move on their own (clock, temperatures, free space). Each request is therefore sent several times in one
snapshot: what differs between two passes is known to move, and for those values only the kind of value is compared
(same keys, same types). Everything else must be identical. Images are compared by their checksum.

Standard library only: it runs on the observing machine as well.
"""

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

FIXED = [
    "/", "/app/main.js", "/api/status", "/api/defaults", "/api/preflight", "/api/preflight?pixfmt=Mono8&hours=3",
    "/api/machine", "/api/machine/checks", "/api/machine/net", "/api/machine/timesource", "/api/sounds", "/api/clock",
    "/api/black/measure", "/api/compress/estimate", "/api/fmdt/presets", "/api/demo/info",
    "/api/log?which=acq&n=50", "/api/log?which=console&n=50", "/api/log?which=preview&n=50", "/api/log?which=fmdt&n=50",
    "/api/replay/sources", "/api/replay/info", "/api/replay/progress", "/api/gt", "/api/gt?src=demo",
    "/api/gt/export?src=demo", "/api/demo/frame.png?g=0", "/api/demo/frame.png?g=0&gain=2&auto=0&black=10&white=200&scale=4",
    "/api/frame.png", "/api/clip", "/api/sounds/nope.wav", "/api/nope", "/ui/nope.js", "/ui/tokens.css",
]
DISPLAY = "&gain=2&auto=0&black=10&white=200&scale=4&stretch=linear"


class Client:
    """One visitor: the cookie given by the dashboard is sent back, so the snapshot counts as one person connected."""

    def __init__(self, base, timeout):
        self.base, self.timeout, self.cookie = base.rstrip("/"), timeout, None

    def get(self, path):
        req = urllib.request.Request(self.base + path)
        if self.cookie:
            req.add_header("Cookie", self.cookie)
        t0 = time.time()
        try:
            r = urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            r = e
        except (urllib.error.URLError, OSError) as e:
            return {"error": "%s: %s" % (type(e).__name__, e)}
        body = r.read()
        c = r.headers.get("Set-Cookie")
        if c and not self.cookie:
            self.cookie = c.split(";")[0]
        ctype = (r.headers.get("Content-Type") or "").split(";")[0]
        res = {"status": r.status if hasattr(r, "status") else r.code, "type": ctype, "s": round(time.time() - t0, 2)}
        for h in ("X-Frame-Meta", "Content-Disposition", "Cache-Control"):
            if r.headers.get(h):
                v = r.headers[h]
                res[h] = json.loads(v) if h == "X-Frame-Meta" else v
        if ctype == "application/json":
            try:
                res["json"] = json.loads(body)
                return res
            except ValueError:
                pass
        if ctype.startswith("text/") and len(body) < 200000 and path.startswith("/api/"):
            res["text"] = body.decode("utf-8", "replace")
        res.update(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        return res


def night_requests(src, nights):
    """Requests about the recorded nights listed by /api/replay/sources: the first `nights` of each kind."""
    out, seen = [], {}
    for n in ((src.get("json") or {}).get("nights") or []):
        folder, kind = n.get("folder") or n.get("path"), n.get("kind")
        if not folder or seen.get(kind, 0) >= nights:
            continue
        seen[kind] = seen.get(kind, 0) + 1
        f = urllib.parse.quote(folder, safe="")
        out += ["/api/replay/info?folder=%s&all=1" % f, "/api/replay/info?folder=%s" % f, "/api/replay/progress?folder=%s" % f,
                "/api/gt?folder=%s" % f, "/api/gt/export?folder=%s" % f,
                "/api/replay/frame.png?folder=%s&g=0" % f, "/api/replay/frame.png?folder=%s&g=0%s" % (f, DISPLAY)]
        total = n.get("frames") or n.get("total") or 0
        if total > 2:
            out.append("/api/replay/frame.png?folder=%s&g=%d" % (f, total // 2))
    return out


def take(a):
    c = Client(a.base, a.timeout)
    first = c.get("/api/replay/sources")
    if "error" in first:
        print("the dashboard does not answer at %s: %s" % (a.base, first["error"]))
        return 2
    paths = FIXED + night_requests(first, a.nights)
    snap = {"base": a.base, "taken": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "passes": a.passes, "requests": {}}
    for i in range(a.passes):
        if i:
            time.sleep(a.wait)
        for p in paths:
            r = c.get(p)
            snap["requests"].setdefault(p, []).append(r)
            if i == 0:
                print("%-4s %6.2fs  %s" % (r.get("status", "ERR"), r.get("s", 0), urllib.parse.unquote(p)[:150]), flush=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=1, sort_keys=True)
    print("%d requests x %d passes written to %s" % (len(paths), a.passes, a.out))
    return 0


# ---- comparison -------------------------------------------------------------------------------------------------- #

def flat(v, path="", out=None):
    """{concrete path: leaf value}; an empty dict or list is a leaf, so that it is not lost."""
    out = {} if out is None else out
    if isinstance(v, dict) and v:
        for k in v:
            flat(v[k], "%s.%s" % (path, k), out)
    elif isinstance(v, list) and v:
        for i, x in enumerate(v):
            flat(x, "%s[%d]" % (path, i), out)
    else:
        out[path] = v
    return out


def shape(path):
    """The path without its list positions: 'nights[3].name' -> 'nights[].name'."""
    out, i = [], 0
    while i < len(path):
        if path[i] == "[":
            j = path.index("]", i)
            out.append("[]")
            i = j + 1
        else:
            out.append(path[i])
            i += 1
    return "".join(out)


def kind(v):
    return "number" if isinstance(v, (int, float)) and not isinstance(v, bool) else type(v).__name__


def strip(r):
    return {k: v for k, v in r.items() if k != "s"}   # the duration of the request is not part of the answer


def moving(passes):
    """Shapes of the paths whose value differs between two passes of one snapshot."""
    flats = [flat(strip(r)) for r in passes]
    out = set()
    for f in flats[1:]:
        for p in set(f) | set(flats[0]):
            if f.get(p, KeyError) != flats[0].get(p, KeyError):
                out.add(shape(p))
    return out


def compare(a):
    with open(a.a, encoding="utf-8") as f:
        A = json.load(f)
    with open(a.b, encoding="utf-8") as f:
        B = json.load(f)
    bad = same = loose = 0
    for p in sorted(set(A["requests"]) | set(B["requests"])):
        name = urllib.parse.unquote(p)
        if p not in A["requests"] or p not in B["requests"]:
            print("%s\n    only in %s" % (name, a.a if p in A["requests"] else a.b))
            bad += 1
            continue
        pa, pb = A["requests"][p], B["requests"][p]
        mov = moving(pa) | moving(pb)
        fa, fb = flat(strip(pa[0])), flat(strip(pb[0]))
        diffs = []
        for q in sorted(set(fa) | set(fb)):
            if shape(q) in mov or any(q.startswith(i) for i in a.ignore):
                continue
            if fa.get(q, KeyError) != fb.get(q, KeyError):
                va = "(absent)" if q not in fa else json.dumps(fa[q])[:90]
                vb = "(absent)" if q not in fb else json.dumps(fb[q])[:90]
                diffs.append("    %s: %s -> %s" % (q or "(answer)", va, vb))
        # what moves: the same paths must exist on both sides, with the same kinds of values
        ka, kb = {}, {}
        for passes, kinds in ((pa, ka), (pb, kb)):
            for r in passes:
                for q, v in flat(strip(r)).items():
                    if shape(q) in mov and not any(q.startswith(i) for i in a.ignore):
                        kinds.setdefault(shape(q), set()).add(kind(v))
        for s in sorted(set(ka) | set(kb)):
            x, y = ka.get(s, set()) - {"NoneType"}, kb.get(s, set()) - {"NoneType"}
            if (s not in ka or s not in kb) or (x and y and not (x & y)):
                diffs.append("    %s (moving): %s -> %s" % (s, "/".join(sorted(ka.get(s, ["absent"]))),
                                                            "/".join(sorted(kb.get(s, ["absent"])))))
        loose += len(mov)
        if diffs:
            bad += 1
            print(name)
            print("\n".join(diffs[:a.max]))
            if len(diffs) > a.max:
                print("    ... and %d more" % (len(diffs) - a.max))
        else:
            same += 1
            if a.verbose:
                print("same  %s%s" % (name, "  (%d moving value(s), kinds compared)" % len(mov) if mov else ""))
    print("%d request(s) identical, %d different (%d kinds of values move on their own and were compared by kind)"
          % (same, bad, loose))
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("take", help="send every read-only request and write the answers")
    t.add_argument("base", help="address of the dashboard, e.g. http://10.42.0.1:8765")
    t.add_argument("out")
    t.add_argument("--passes", type=int, default=3, help="times each request is sent (default 3)")
    t.add_argument("--wait", type=float, default=12.0, help="seconds between two passes (default 12: past the caches)")
    t.add_argument("--nights", type=int, default=2, help="recorded nights opened, per kind of night (default 2)")
    t.add_argument("--timeout", type=float, default=900.0, help="seconds allowed to one request (a night can be long to open)")
    c = sub.add_parser("compare", help="compare two snapshots")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--max", type=int, default=12, help="differences shown per request")
    c.add_argument("--ignore", action="append", default=[".json.presence", ".json.keep_awake"], metavar="PATH",
                   help="values not compared (default: .json.presence, each snapshot is one more visitor, and "
                        ".json.keep_awake, a counter that moves every few minutes)")
    c.add_argument("-v", "--verbose", action="store_true", help="also list the identical requests")
    a = ap.parse_args()
    return take(a) if a.cmd == "take" else compare(a)


if __name__ == "__main__":
    sys.exit(main())
