#!/usr/bin/env python3
"""MeteorLink Catalog: browse and replay recorded datasets; the data are only read.

    catalog.py check        CATALOG    read the descriptions and the sessions, say what is wrong and where each dataset
                                       stands against its declared versions (nothing is written)
    catalog.py fingerprint  CATALOG    compute the fingerprint of every recording (long: it reads every frame once;
                                       what is done is kept in the cache, an interrupted run goes on where it stopped)
    catalog.py index        CATALOG    open every session, write the index in the cache folder of the catalog
    catalog.py serve        CATALOG    serve the site (run `index` first, and again when data are added); with no
                                       catalog.toml yet: the page of the first installation, opened with a code
                                       printed here
    catalog.py run-requests CATALOG --fmdt FMDT-DETECT
                                       run the requests of computation an admin put in the queue, one at a time:
                                       FMDT again on a session (meteorlink/catalog/runner.py). A program apart from
                                       the site, under an account that reads the data and writes only in runs/ and
                                       requests/ of the catalog folder

CATALOG is the folder holding catalog.toml, datasets/, events/ and campaigns/ (docs/users/catalog/describe.md). The data
themselves are never written: the index, the cache and the descriptions live elsewhere.
"""

import argparse
import os
import sys
from http.server import ThreadingHTTPServer

from meteorlink.catalog import accounts
from meteorlink.catalog import fingerprint
from meteorlink.catalog import index
from meteorlink.catalog import model
from meteorlink.catalog import runner
from meteorlink.catalog import setup
from meteorlink.catalog import web


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "fingerprint", "index", "serve", "run-requests"):
        p = sub.add_parser(name)
        p.add_argument("catalog")
        if name == "fingerprint":
            p.add_argument("--jobs", type=int, default=None, help="processes that read at the same time (default: every core)")
        if name == "run-requests":
            p.add_argument("--fmdt", required=True, help="the FMDT program (fmdt-detect-opt-no-fail, the one the nights ran)")
            p.add_argument("--opts", default=None, help="the fixed options of FMDT, as the night runner gives them "
                           "(default: %s)" % runner.DEFAULT_OPTS)
            p.add_argument("--once", action="store_true", help="run the requests waiting now, then stop (default: wait for more)")
            p.add_argument("--max-hours", type=float, default=None, help="a run that takes longer is stopped and failed "
                           "(default: twice the duration of the session, and an hour)")
            p.add_argument("--data-root", action="append", default=None, help="the only folder whose sessions it reads, repeated for several "
                           "(default: data_roots of catalog.toml; on a public site, give it: the site can write in the catalog folder)")
            p.add_argument("--poll", type=float, default=30.0, help="seconds between two looks at the queue [30]")
        if name == "serve":
            p.add_argument("--port", type=int, default=8080)
            p.add_argument("--bind", default="127.0.0.1", help="address to listen on (default: this machine only; "
                           "the site is meant to sit behind a front server that carries HTTPS)")
            p.add_argument("-v", "--verbose", action="store_true")
            p.add_argument("--dev-roles", action="store_true", help="development only: the page chooses its role in its "
                           "header (visitor, annotator, validator or admin), so anyone may be admin. Never on a public site: the accounts are "
                           "the [accounts] of catalog.toml (the front server and the LDAP, docs/users/catalog/accounts.md)")
    a = ap.parse_args()
    if a.cmd == "serve":   # each line at once in the journal of the service, the code of the first installation too
        sys.stdout.reconfigure(line_buffering=True)
    try:
        if a.cmd == "check":
            m = index.build(a.catalog)   # reads only: the index is not written
            print("%d dataset(s), %d event(s), %d campaign(s): the descriptions are valid"
                  % (len(m["datasets"]), len(m["events"]), len(m["campaigns"])))
            acc = accounts.from_catalog(a.catalog)   # [accounts] is checked too: a bad table is said here, not at serve
            if acc is not None:
                print("accounts: %s" % ("; ".join(accounts.startup_notes(acc, "127.0.0.1"))))
            bad = 0
            for oid, d in sorted(m["datasets"].items()):
                for s in d["sessions"]:
                    if s.get("error"):
                        bad += 1
                        print("  %s/%s cannot be read: %s" % (oid, s["id"], s["error"]))
                print("  %s: %s" % (oid, index.status(d)))
                if d["fingerprint"] and not d["version_now"]:
                    print("\n" + "\n".join("      " + x for x in index.suggest(d).splitlines()) + "\n")
            return 1 if bad else 0
        if a.cmd == "fingerprint":
            m = model.load(a.catalog)
            todo = [("%s/%s" % (oid, s["id"]), s["folder"], d["format"]) for oid, d in sorted(m["datasets"].items())
                    for s in d["sessions"]]
            _, bad = fingerprint.compute(todo, m["catalog"]["cache"], jobs=a.jobs, say=print)
            if bad:
                print("%d session(s) without a fingerprint: %s" % (len(bad), ", ".join(bad)))
            print("done: `catalog.py check` says where each dataset stands, `catalog.py index` shows it on the site")
            return 1 if bad else 0
        if a.cmd == "index":
            idx = index.build(a.catalog, say=print)
            bad = sum(1 for d in idx["datasets"].values() for s in d["sessions"] if s.get("error"))
            print("index written: %s" % index.write(idx))
            if bad:
                print("%d session(s) could not be read: they are not shown on the site" % bad)
            return 1 if bad else 0
        if a.cmd == "run-requests":
            index.read(a.catalog)   # an index is there: the requests name sessions through it
            n = runner.serve(os.path.realpath(a.catalog), os.path.realpath(a.fmdt), a.opts, a.once, a.max_hours, a.poll,
                             data_roots=a.data_root)
            print("%d request(s) run" % n)
            return 0
        if not a.dev_roles and setup.needed(a.catalog):   # the first installation, from the web, with a code printed here
            if not setup.run(a.catalog, a.bind, a.port):
                return 0
        acc = accounts.from_catalog(a.catalog)
        c = web.prepare(a.catalog, dev_roles=a.dev_roles, accounts_=acc)
    except (model.DescriptionError, runner.RunError, accounts.AccountsError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    srv = ThreadingHTTPServer((a.bind, a.port), web.Handler)
    srv.daemon_threads = True
    srv.verbose = a.verbose
    print("MeteorLink Catalog: %d public dataset(s) on http://%s:%d/" % (len(c.datasets), a.bind, a.port))
    if a.dev_roles:
        print("WARNING: --dev-roles: anyone who opens the site may act as admin. For development only: its roles and settings "
              "go to roles.dev.toml and settings.dev.toml, never to those of a real site.")
    if acc is not None:
        for line in accounts.startup_notes(acc, a.bind):
            print(line)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:   # the counts of the day not written yet (quota.py writes at most every 30 s)
        if web.Handler.quota is not None:
            web.Handler.quota.save(now=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
