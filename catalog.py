#!/usr/bin/env python3
"""MeteorLink Catalog: browse and replay recorded datasets, read-only.

    catalog.py check  CATALOG          read the description files and say what is wrong (nothing is written)
    catalog.py index  CATALOG          open every session, write the index in the cache folder of the catalogue
    catalog.py serve  CATALOG          serve the site (run `index` first, and again when data are added)

CATALOG is the folder holding catalog.toml, datasets/, events/ and campaigns/ (docs/catalog.md). The data
themselves are never written: the index, the cache and the descriptions live elsewhere.
"""

import argparse
import sys
from http.server import ThreadingHTTPServer

from meteorlink.catalog import index
from meteorlink.catalog import model
from meteorlink.catalog import web


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "index", "serve"):
        p = sub.add_parser(name)
        p.add_argument("catalog")
        if name == "serve":
            p.add_argument("--port", type=int, default=8780)
            p.add_argument("--bind", default="127.0.0.1", help="address to listen on (default: this machine only; "
                           "the site is meant to sit behind a front server that carries HTTPS)")
            p.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    try:
        if a.cmd == "check":
            m = model.load(a.catalog)
            print("%d dataset(s), %d event(s), %d campaign(s): the descriptions are valid"
                  % (len(m["datasets"]), len(m["events"]), len(m["campaigns"])))
            return 0
        if a.cmd == "index":
            idx = index.build(a.catalog, say=print)
            bad = sum(1 for d in idx["datasets"].values() for s in d["sessions"] if s.get("error"))
            print("index written: %s" % index.write(idx))
            if bad:
                print("%d session(s) could not be read: they are not shown on the site" % bad)
            return 1 if bad else 0
        c = web.prepare(a.catalog)
    except model.DescriptionError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    srv = ThreadingHTTPServer((a.bind, a.port), web.Handler)
    srv.daemon_threads = True
    srv.verbose = a.verbose
    print("MeteorLink Catalog: %d public dataset(s) on http://%s:%d/" % (len(c.datasets), a.bind, a.port))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
