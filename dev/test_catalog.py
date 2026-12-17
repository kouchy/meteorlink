#!/usr/bin/env python3
"""Tests of MeteorLink Catalog (standard library only): python3 dev/test_catalog.py

A small catalogue is made in a temporary folder (two public datasets, one that is not public, an event, a campaign),
indexed and served on this machine. The tests check the descriptions, what the site shows, what it refuses, and the
rule the whole design rests on: NOTHING IS WRITTEN IN THE DATA. The data folder is fingerprinted (names, sizes, dates,
contents) before and after a walk through every address of the site, and it is made read-only for the walk.
"""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "dev"))
import test_segz                              # noqa: E402  (its small test night)
from meteorlink.catalog import index, model   # noqa: E402

OK = [0, 0]


def check(what, cond, detail=""):
    OK[0 if cond else 1] += 1
    print("  %s  %s%s" % ("ok  " if cond else "FAIL", what, "" if cond else "   " + str(detail)[:300]))


def fingerprint(root):
    h = hashlib.sha256()
    for d, dirs, files in sorted(os.walk(root)):
        dirs.sort()
        st = os.stat(d)
        h.update(("D %s %d\n" % (os.path.relpath(d, root), st.st_mtime_ns)).encode())
        for n in sorted(files):
            p = os.path.join(d, n)
            st = os.stat(p)
            with open(p, "rb") as f:
                h.update(("F %s %d %d %s\n" % (os.path.relpath(p, root), st.st_size, st.st_mtime_ns,
                                                hashlib.sha256(f.read()).hexdigest())).encode())
    return h.hexdigest()


def chmod_tree(root, writable):
    for d, dirs, files in os.walk(root):
        for p in [d] + [os.path.join(d, n) for n in files]:
            m = os.stat(p).st_mode
            os.chmod(p, m | stat.S_IWUSR if writable else m & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def make(tmp):
    data, cat = os.path.join(tmp, "data"), os.path.join(tmp, "catalog")
    night = test_segz.test_night_scan(os.path.join(tmp, "src"))[0]
    for rel in ("2026_gem/ground/cam_a/12", "2026_gem/ground/cam_a/13", "2026_gem/ground/cam_b/12", "isolated/cam_c/n1"):
        shutil.copytree(night, os.path.join(data, rel))
    gt = {"format": "meteorlink-ground-truth", "version": 1, "next_num": 2, "entries": [
        {"id": "e1", "num": 1, "class": "meteor", "note": "bright", "author": "Jane Doe", "created_by": "Jane Doe",
         "seg_beg": "seg_20261213_200000.250000.bin", "k_beg": 1, "seg_end": "seg_20261213_200000.250000.bin", "k_end": 3,
         "utc_beg": 1797192000.29, "utc_end": 1797192000.37, "xbeg": 3.0, "ybeg": 4.0, "xend": 30.0, "yend": 20.0}]}
    with open(os.path.join(data, "2026_gem/ground/cam_a/12/ground_truth.json"), "w") as f:
        json.dump(gt, f)
    with open(os.path.join(data, "secret.txt"), "w") as f:
        f.write("not for visitors")
    for d in ("datasets", "events", "campaigns"):
        os.makedirs(os.path.join(cat, d))
    w = lambda rel, text: open(os.path.join(cat, rel), "w").write(text)
    w("catalog.toml", 'title = "Test catalogue"\ndata_root = "../data"\nsummary = "For the tests."\n')
    w("events/geminids-2026.toml", 'title = "Geminids 2026"\nkind = "shower"\nstart = 2026-12-12\n')
    w("campaigns/ground-2026.toml", 'title = "Ground campaign 2026"\nplace = "Somewhere dark"\nteam = ["A", "B"]\n')
    w("datasets/cam-a.toml", 'title = "Camera A"\nformat = "meteorlink-segments"\npath = "2026_gem/ground/cam_a"\n'
      'event = "geminids-2026"\ncampaign = "ground-2026"\nplatform = "ground"\nlicense = "CC-BY-4.0"\ndoi = "10.0000/test.a"\n'
      '[sensor]\nmodel = "Test sensor"\n[[sessions]]\nid = "12"\npath = "12"\n[[sessions]]\nid = "13"\npath = "13"\ntitle = "Second night"\n')
    w("datasets/cam-c.toml", 'title = "Isolated meteors"\nformat = "meteorlink-segments"\npath = "isolated/cam_c"\n'
      '[[sessions]]\nid = "n1"\npath = "n1"\n')
    w("datasets/cam-b.toml", 'title = "Camera B, under embargo"\nformat = "meteorlink-segments"\npath = "2026_gem/ground/cam_b"\n'
      'event = "geminids-2026"\nvisibility = ["team"]\n[[sessions]]\nid = "12"\npath = "12"\n')
    return data, cat


def test_descriptions(tmp, data, cat):
    print("descriptions")
    m = model.load(cat)
    check("three datasets, one event, one campaign are read", (len(m["datasets"]), len(m["events"]), len(m["campaigns"])) == (3, 1, 1))
    check("a dataset without event nor campaign is valid", "event" not in m["datasets"]["cam-c"])
    check("visibility is public unless said", m["datasets"]["cam-c"]["visibility"] == "public" and m["datasets"]["cam-b"]["visibility"] == ["team"])
    base = open(os.path.join(cat, "datasets/cam-c.toml")).read()

    def refused(what, text, name="datasets/zz.toml", word=""):
        p = os.path.join(cat, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        try:
            model.load(cat)
            check(what, False, "accepted")
        except model.DescriptionError as e:
            check(what, word in str(e), e)
        os.remove(p)

    refused("unknown key", base.replace('title = ', 'licence = "x"\ntitle = '), word="unknown key 'licence'")
    refused("missing title", base.replace('title = "Isolated meteors"\n', ""), word="'title' is required")
    refused("path leaving the data with ..", base.replace('path = "isolated/cam_c"', 'path = "../catalog"'), word="leaves")
    refused("absolute path", base.replace('path = "isolated/cam_c"', 'path = "/etc"'), word="must be relative")
    refused("session path leaving its dataset", base.replace('path = "n1"', 'path = "../../2026_gem"'), word="leaves")
    refused("unknown event", base.replace('format', 'event = "nope"\nformat'), word="event 'nope'")
    refused("session id used twice", base + '[[sessions]]\nid = "n1"\npath = "n1"\n', word="used twice")
    refused("bad session id", base.replace('id = "n1"', 'id = "N 1"'), word="session id")
    refused("bad file name", base, name="datasets/Bad_Name.toml", word="name of the file")
    refused("bad visibility", base.replace('format', 'visibility = "secret"\nformat'), word="visibility")
    refused("wrong type", base.replace('title = "Isolated meteors"', 'title = 3'), word="must be a str")
    refused("not TOML", "title = \n", word="not valid TOML")
    refused("a session id ending with a line break", base.replace('id = "n1"', 'id = "n1\\n"'), word="session id")
    refused("nan in a free table", base.replace('[[sessions]]', '[settings]\nexposure = nan\n[[sessions]]'), word="nan and inf")
    refused("two datasets on the same folder (one could publish what the other keeps)", base, word="share a folder")
    refused("a dataset inside the session of another", base.replace('path = "isolated/cam_c"', 'path = "isolated/cam_c/n1"').replace('path = "n1"', 'path = "fmdt"'),
            word="share a folder") if os.path.isdir(os.path.join(data, "isolated/cam_c/n1/fmdt")) else None
    os.symlink("/etc", os.path.join(data, "isolated/cam_c/link"))
    refused("a link pointing out of the data", base.replace('path = "n1"', 'path = "link"'), word="leaves")
    os.remove(os.path.join(data, "isolated/cam_c/link"))
    with open(os.path.join(cat, "catalog.toml"), "a") as f:
        f.write('cache = "../data/cache"\n')
    try:
        model.load(cat)
        check("a cache inside the data is refused", False)
    except model.DescriptionError as e:
        check("a cache inside the data is refused", "inside the data" in str(e), e)
    with open(os.path.join(cat, "catalog.toml"), "w") as f:
        f.write('title = "Test catalogue"\ndata_root = "../data"\nsummary = "For the tests."\n')


def get(base, path, method="GET", data=None):
    req = urllib.request.Request(base + path, method=method, data=data)
    try:
        r = urllib.request.urlopen(req, timeout=20)
    except urllib.error.HTTPError as e:
        r = e
    body = r.read()
    return r.code if hasattr(r, "code") else r.status, dict(r.headers), body


def test_site(tmp, data, cat):
    print("index")
    r = subprocess.run([sys.executable, "-c", "from meteorlink.review import replay as r; print(r.TRAJ_DIR[0], r.FOLLOW[0])"],
                       capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=ROOT, PYTHONDONTWRITEBYTECODE="1"))
    check("the readers write nothing and follow no log unless an application asks", r.stdout.split() == ["None", "False"], r.stdout + r.stderr)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "catalog.py"), "check", cat], capture_output=True, text=True)
    check("catalog.py check says the descriptions are valid", r.returncode == 0 and "3 dataset(s)" in r.stdout, r.stdout + r.stderr)
    before = fingerprint(data)
    chmod_tree(data, False)
    try:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "catalog.py"), "index", cat], capture_output=True, text=True)
        check("catalog.py index runs on read-only data", r.returncode == 0, r.stdout + r.stderr)
        idx, _ = index.read(cat)
        s = idx["datasets"]["cam-a"]["sessions"][0]
        check("the index holds what the reader found", s["frames"] == 19 and s["width"] == 64 and s["labels"] == 1 and s["bytes"] > 0, s)

        from meteorlink.catalog import web
        c = web.prepare(cat)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        J = lambda path: json.loads(get(base, path)[2])

        print("what the site shows")
        code, hdr, body = get(base, "/")
        check("the page is served with its protections", code == 200 and b"<title>" in body and "default-src 'self'" in hdr.get("Content-Security-Policy", "")
              and hdr.get("X-Content-Type-Options") == "nosniff", (code, hdr))
        cl = J("/api/catalog")
        ids = [d["id"] for d in cl["datasets"]]
        check("the list holds the public datasets only", ids == ["cam-a", "cam-c"], ids)
        check("the event and the campaign of a public dataset are listed", list(cl["events"]) == ["geminids-2026"] and list(cl["campaigns"]) == ["ground-2026"])
        check("a dataset is summed up (sessions, frames, licence, DOI)", cl["datasets"][0]["sessions"] == 2 and cl["datasets"][0]["frames"] == 38
              and cl["datasets"][0]["doi"] == "10.0000/test.a", cl["datasets"][0])
        d = J("/api/dataset?id=cam-a")
        check("a dataset page has its sessions, its reader and how to read the files", [s["id"] for s in d["sessions"]] == ["12", "13"]
              and d["reader"]["name"] == "meteorlink-segments" and "open_session" in d["reader"]["example"] and d["event_info"]["title"] == "Geminids 2026", d)
        s = J("/api/session?d=cam-a&s=12")
        check("a session has its frames, its time bands and its ground truth", s["total"] == 19 and len(s["bands"]) == 4 and len(s["ground_truth"]) == 1
              and s["ground_truth"][0]["gbeg"] == 1 and s["ground_truth"][0]["class"] == "meteor", s)
        check("the names of the annotators are not published by default", "author" not in s["ground_truth"][0] and "created_by" not in s["ground_truth"][0])
        code, hdr, body = get(base, "/api/frame.png?d=cam-a&s=12&g=3&scale=1")
        meta = json.loads(hdr.get("X-Frame-Meta", "{}"))
        check("a frame is a PNG with its time", code == 200 and body[:4] == b"\x89PNG" and meta.get("g") == 3 and meta.get("utc"), (code, meta))
        code, hdr, body = get(base, "/api/frame.png?d=cam-a&s=12&g=999999")
        check("a frame past the end is the last one, not an error", code == 200 and json.loads(hdr["X-Frame-Meta"])["g"] == 18)
        code, hdr, body = get(base, "/api/catalog", method="HEAD")
        check("HEAD answers without a body", code == 200 and body == b"")

        print("what the site refuses")
        text = json.dumps([cl, d, s]) + str(get(base, "/api/session?d=cam-a&s=12")[1])
        check("no answer holds a path of this machine", tmp not in text and '"folder"' not in text and "2026_gem" not in text)
        check("a dataset that is not public does not exist: page", get(base, "/api/dataset?id=cam-b")[0] == 404)
        check("a dataset that is not public does not exist: session", get(base, "/api/session?d=cam-b&s=12")[0] == 404)
        check("a dataset that is not public does not exist: frame", get(base, "/api/frame.png?d=cam-b&s=12&g=0")[0] == 404)
        check("its name appears nowhere", "embargo" not in text and "cam-b" not in text)
        for what, path in [("unknown dataset", "/api/dataset?id=nope"), ("unknown session", "/api/session?d=cam-a&s=99"),
                           ("a path as dataset id", "/api/dataset?id=../../etc"), ("a path as session id", "/api/session?d=cam-a&s=../13"),
                           ("a folder parameter is ignored", "/api/session?folder=" + data + "/2026_gem/ground/cam_b/12"),
                           ("a frame by folder", "/api/frame.png?folder=" + data + "/2026_gem/ground/cam_b/12&g=0"),
                           ("a file of the data", "/secret.txt"), ("a file of the data through static", "/catalog/../../data/secret.txt"),
                           ("encoded ..", "/ui/%2e%2e/%2e%2e/catalog.py"), ("the source of the server", "/app/../../catalog.py"),
                           ("the campaign page", "/index.html"), ("a route of the campaign application", "/api/status"),
                           ("another route of the campaign application", "/api/replay/sources")]:
            code, _, body = get(base, path)
            check("404: " + what, code == 404 and b"not for visitors" not in body and tmp.encode() not in body, (code, body[:120]))
        for what, path in [("frame number that is not a number", "/api/frame.png?d=cam-a&s=12&g=abc"), ("negative frame", "/api/frame.png?d=cam-a&s=12&g=-1"),
                           ("huge number", "/api/frame.png?d=cam-a&s=12&g=" + "9" * 40), ("bad stretch", "/api/frame.png?d=cam-a&s=12&g=0&stretch=x"),
                           ("bad level", "/api/frame.png?d=cam-a&s=12&g=0&black=1e9")]:
            check("400: " + what, get(base, path)[0] == 400)
        for m in ("POST", "PUT", "DELETE", "PATCH"):
            code, hdr, _ = get(base, "/api/catalog", method=m, data=b"{}")
            check("%s is refused (405)" % m, code == 405 and hdr.get("Allow") == "GET, HEAD")
        check("an address too long is refused", get(base, "/api/catalog?" + "a" * 3000)[0] == 414)
        check("too many parameters: 400", get(base, "/api/catalog?" + "&".join("a%d=1" % i for i in range(30)))[0] == 400)
        check("a NUL in an address: 404", get(base, "/catalog/main.js%00")[0] == 404)
        for path in ("/app/main.js", "/ui/settings.js", "/ui/icons.js", "/catalog/", "/catalog/main.js/"):
            check("404: %s (the script of the campaign application is not served)" % path, get(base, path)[0] == 404)
        check("the files of the page are served", all(get(base, p)[0] == 200 for p in ("/catalog/main.js", "/catalog/catalog.css", "/ui/tokens.css", "/ui/base.css")))
        a, b = get(base, "/api/session?d=cam-a&s=12"), get(base, "/api/session?d=cam-a&s=12")
        check("a session is answered the same twice (made once, kept)", a[2] == b[2] and a[0] == 200)
        from meteorlink.review import replay as rp
        check("the site computes nothing into the nights and follows no log", rp.TRAJ_DIR[0] is None and rp.FOLLOW[0] is False)
        check("an image is kept by the browser only", "private" in get(base, "/api/frame.png?d=cam-a&s=12&g=0")[1].get("Cache-Control", ""))
        check("the origin night of a label is not sent", "origin" not in s["ground_truth"][0])

        print("nothing is written in the data")
        for dd in cl["datasets"]:
            for ss in J("/api/dataset?id=" + dd["id"])["sessions"]:
                J("/api/session?d=%s&s=%s" % (dd["id"], ss["id"]))
                for g in range(0, ss["frames"], 5):
                    get(base, "/api/frame.png?d=%s&s=%s&g=%d" % (dd["id"], ss["id"], g))
        chmod_tree(data, True)
        check("the data folder is identical after the index and the walk (names, sizes, dates, contents)", before == fingerprint(data))
        # a session folder replaced by a link after the index was built is not served any more
        real, moved = os.path.join(data, "isolated/cam_c/n1"), os.path.join(data, "isolated/cam_c/n1_real")
        os.rename(real, moved)
        os.symlink(os.path.join(data, "2026_gem/ground/cam_b/12"), real)
        check("a session replaced by a link to another folder: 404", get(base, "/api/session?d=cam-c&s=n1")[0] == 404
              and get(base, "/api/frame.png?d=cam-c&s=n1&g=0")[0] == 404)
        os.remove(real)
        os.rename(moved, real)
        # a file of a session that is a link leading out of it: the session is refused by the index
        seg = os.path.join(real, "seg_20261213_200000.250000.bin")
        os.rename(seg, seg + ".aside")
        os.symlink(os.path.join(data, "secret.txt"), seg)
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "catalog.py"), "index", cat], capture_output=True, text=True)
        check("a session holding a link that leads out of it is refused by the index", r.returncode == 1 and "link(s) leading out" in r.stdout, r.stdout + r.stderr)
        os.remove(seg)
        os.rename(seg + ".aside", seg)
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "catalog.py"), "index", cat], capture_output=True, text=True)
        check("the index is good again once the link is gone", r.returncode == 0, r.stdout + r.stderr)
        srv.shutdown()
        check("the walk used the cache folder of the catalogue, outside the data", os.path.isfile(os.path.join(cat, "cache", "index.json")))
    finally:
        chmod_tree(data, True)
    state = os.path.join(tmp, "home")
    check("nothing was written in the home of the user either", not os.path.exists(state) or not os.listdir(state), os.listdir(state) if os.path.exists(state) else "")


def main():
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="catalog_test_"))
    os.makedirs(os.path.join(tmp, "home"))
    os.makedirs(os.path.join(tmp, "src"))
    os.environ["HOME"] = os.path.join(tmp, "home")
    try:
        data, cat = make(tmp)
        test_descriptions(tmp, data, cat)
        test_site(tmp, data, cat)
    finally:
        chmod_tree(tmp, True)
        shutil.rmtree(tmp, ignore_errors=True)
    print("%d checks, %d failed" % (OK[0] + OK[1], OK[1]))
    return 1 if OK[1] else 0


if __name__ == "__main__":
    sys.exit(main())
