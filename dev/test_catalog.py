#!/usr/bin/env python3
"""Tests of MeteorLink Catalog (standard library only): python3 dev/test_catalog.py

A small catalog is made in a temporary folder (two public datasets, one that is not public, an event, a campaign),
indexed and served on this machine. The tests check the descriptions, what the site shows, what it refuses, and the
rule the whole design rests on: NOTHING IS WRITTEN IN THE DATA. The data folder is fingerprinted (names, sizes, dates,
contents) before and after a walk through every address of the site, and it is made read-only for the walk.
"""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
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
    w("catalog.toml", 'title = "Test catalog"\ndata_roots = ["../data"]\nsummary = "For the tests."\n')
    w("events/geminids-2026.toml", 'title = "Geminids 2026"\nkind = "shower"\nstart = 2026-12-12\n')
    w("campaigns/ground-2026.toml", 'title = "Ground campaign 2026"\nplace = "Somewhere dark"\nteam = ["A", "B"]\nstart = 2026-12-12\nend = 2026-12-14\n')
    w("campaigns/secret-2026.toml", 'title = "A campaign under embargo"\n')   # its only dataset is not public
    w("datasets/cam-a.toml", 'title = "Camera A"\nformat = "meteorlink-segments"\npath = "2026_gem/ground/cam_a"\n'
      'event = "geminids-2026"\ncampaign = "ground-2026"\nplatform = "ground"\nlicense = "CC-BY-4.0"\ndoi = "10.0000/test.a"\n'
      '[sensor]\nmodel = "Test sensor"\n[[sessions]]\nid = "12"\npath = "12"\n[[sessions]]\nid = "13"\npath = "13"\ntitle = "Second night"\n')
    w("datasets/cam-c.toml", 'title = "Isolated meteors"\nformat = "meteorlink-segments"\npath = "isolated/cam_c"\n'
      '[[sessions]]\nid = "n1"\npath = "n1"\n')
    w("datasets/cam-b.toml", 'title = "Camera B, under embargo"\nformat = "meteorlink-segments"\npath = "2026_gem/ground/cam_b"\n'
      'event = "geminids-2026"\ncampaign = "secret-2026"\nvisibility = ["team"]\n[[sessions]]\nid = "12"\npath = "12"\n')
    # cam_b (not public) holds other recordings: one byte of one frame differs, so that its fingerprint is its own
    seg = os.path.join(data, "2026_gem/ground/cam_b/12/seg_20261213_200000.250000.bin")
    with open(seg, "r+b") as f:
        f.seek(7)
        b = f.read(1)
        f.seek(7)
        f.write(bytes([b[0] ^ 1]))
    old = time.time() - 3600   # recordings finished an hour ago: settled
    for root, dirs, files in os.walk(data):
        for n in files:
            os.utime(os.path.join(root, n), (old, old))
    return data, cat


def test_descriptions(tmp, data, cat):
    print("descriptions")
    m = model.load(cat)
    check("three datasets, one event, two campaigns are read", (len(m["datasets"]), len(m["events"]), len(m["campaigns"])) == (3, 1, 2))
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

    from meteorlink.catalog import model as cmodel
    two = os.path.join(tmp, "two_roots")
    for sub in ("a/x", "a/both", "b/y", "b/both", "out"):
        os.makedirs(os.path.join(two, sub))
    ra, rb = (os.path.realpath(os.path.join(two, k)) for k in "ab")
    os.symlink(os.path.join(two, "out"), os.path.join(two, "a", "link"))
    says = _says
    check("two data roots: a relative path is found in the one that has it", cmodel.in_roots([ra, rb], "x", "t") == os.path.join(ra, "x")
          and cmodel.in_roots([ra, rb], "y", "t") == os.path.join(rb, "y"))
    check("... a whole path inside one of them too", cmodel.in_roots([ra, rb], os.path.join(rb, "both"), "t") == os.path.join(rb, "both"))
    check("... in both: refused, the whole path asked", says(lambda: cmodel.in_roots([ra, rb], "both", "t"), "several"))
    check("... never outside: a whole path elsewhere, .., a link that leads out", says(lambda: cmodel.in_roots([ra, rb], os.path.join(two, "out"), "t"), "none of")
          and says(lambda: cmodel.in_roots([ra, rb], "../out", "t"), "leaves") and says(lambda: cmodel.in_roots([ra, rb], "link", "t"), "leaves"))
    for what, v, w in (("a text", "a", "must be a list"), ("an empty list", [], "one at least"), ("the whole machine", ["/"], "whole machine"),
                       ("one inside another", [ra, os.path.join(ra, "x")], "inside another"), ("the same twice", [ra, ra], "twice"),
                       ("a folder that is not there", [ra, two + "/none"], "not a folder")):
        def f(v=v):
            cat_ = {"title": "t", "data_roots": v}
            cmodel._check(cat_, cmodel.CATALOG_KEYS, "catalog.toml")
            cmodel.data_roots(two, cat_, "catalog.toml")
        check("data_roots refused: " + what, says(f, w))
    check("data_root, the key of before: said", says(lambda: cmodel._check({"title": "t", "data_root": "x"}, cmodel.CATALOG_KEYS, "catalog.toml"), "data_roots = ["))
    refused("owner, the key of before", base.replace('title = ', 'owner = "x"\ntitle = '), word="owners = [")
    refused("owners that are not names", base.replace('title = ', 'owners = [1]\ntitle = '), word="list of names")
    refused("unknown key", base.replace('title = ', 'licence = "x"\ntitle = '), word="unknown key 'licence'")
    refused("a campaign date in free text", 'title = "C"\nstart = "Dec 2026"\n', name="campaigns/zz.toml", word="start: a date")
    refused("an event ending before it starts", 'title = "E"\nstart = 2026-12-14\nend = 2026-12-12\n', name="events/zz.toml", word="end comes before start")
    refused("missing title", base.replace('title = "Isolated meteors"\n', ""), word="'title' is required")
    refused("path leaving the data with ..", base.replace('path = "isolated/cam_c"', 'path = "../catalog"'), word="leaves")
    refused("absolute path", base.replace('path = "isolated/cam_c"', 'path = "/etc"'), word="none of data_roots")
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
    fp = '"sha256:' + "a" * 64 + '"'
    v1 = '\n[[versions]]\nversion = 1\ndate = 2026-12-19\nsessions = { "n1" = %s }\n' % fp
    refused("a former id that another dataset has", base.replace('format', 'former_ids = ["cam-a"]\nformat'), word="used by datasets/cam-a.toml")
    refused("a former id equal to its own id", base.replace('format', 'former_ids = ["zz"]\nformat'), word="its own")
    refused("a former id that is not an id", base.replace('format', 'former_ids = ["Old Name"]\nformat'), word="former_ids")
    refused("a session called like a version (v1)", base.replace('id = "n1"', 'id = "v1"'), word="not v1, v2")
    refused("versions not numbered from 1", base + v1.replace("version = 1", "version = 2"), word="numbered 1, 2, 3")
    refused("a version without the fingerprints of its sessions", base + v1.replace(fp, '"abc"'), word="sha256:<64 hex>")
    refused("a version dated before the one before", base + v1 + v1.replace("version = 1", "version = 2").replace("2026-12-19", "2026-12-01"),
            word="not before the date")
    refused("an unknown key in a version", base + v1.replace("version = 1", "version = 1\ndoi = \"x\""), word="unknown key 'doi'")
    refused("a campaign with a latitude but no longitude", 'title = "C"\nlatitude = 43.2\n', name="campaigns/zz.toml", word="go together")
    refused("a campaign beyond the poles", 'title = "C"\nlatitude = 95\nlongitude = 3\n', name="campaigns/zz.toml", word="go together")
    refused("a campaign whose longitude is a text", 'title = "C"\nlatitude = 4\nlongitude = "3E"\n', name="campaigns/zz.toml", word="must be a float")
    check("the coordinates of a position table: both, in range, else none", model.coordinates({"latitude": 43, "longitude": -0.5}, "") == (43.0, -0.5)
          and model.coordinates({"altitude": 3}, "") is None)
    tiles = {"tiles": "https://tile.example.org/{z}/{x}/{y}.png", "attribution": "© the contributors"}
    check("[map]: the origin of its tiles", model.check_map(dict(tiles), "c") == "https://tile.example.org")
    for what, m in [("not https", dict(tiles, tiles="http://tile.example.org/{z}/{x}/{y}.png")), ("without {y}", dict(tiles, tiles="https://t.example.org/{z}/{x}.png")),
                    ("another {...}", dict(tiles, tiles="https://t.example.org/{s}/{z}/{x}/{y}.png")), ("a quote", dict(tiles, tiles='https://t.example.org/{z}/{x}/{y}.png"x')),
                    ("an attribution over two lines", dict(tiles, attribution="a\nb")), ("no attribution", {"tiles": tiles["tiles"]}), ("max_zoom 30", dict(tiles, max_zoom=30))]:
        try:
            model.check_map(m, "c")
            check("[map] refused: " + what, False, "accepted")
        except model.DescriptionError:
            check("[map] refused: " + what, True)
    from meteorlink.catalog import web
    web.CSP_TILES["origin"] = "https://tile.example.org"
    check("the tiles of the map are the only other source of images", "img-src 'self' data: https://tile.example.org;" in web.csp(), web.csp())
    web.CSP_TILES["origin"] = ""
    check("without a map: images of the site only", "img-src 'self' data:;" in web.csp(), web.csp())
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
    with open(os.path.join(cat, "catalog.toml"), "w") as f:   # data_roots above the catalog folder: the site would write in the data
        f.write('title = "Test catalog"\ndata_roots = [".."]\n')
    try:
        model.load(cat)
        check("a catalog folder inside the data is refused", False)
    except model.DescriptionError as e:
        check("a catalog folder inside the data is refused", "inside data_roots" in str(e), e)
    with open(os.path.join(cat, "catalog.toml"), "w") as f:
        f.write('title = "Test catalog"\ndata_roots = ["../data"]\nsummary = "For the tests."\n')


def test_fingerprint(tmp, data):
    print("fingerprint of the recordings")
    from meteorlink.catalog import fingerprint as fpm
    from meteorlink.recording import formats, segz
    fmt, src = "meteorlink-segments", os.path.join(data, "2026_gem/ground/cam_a/12")
    before = fingerprint(data)
    comp = os.path.join(tmp, "compressed_12")   # the same night with every raw segment compressed without loss
    shutil.copytree(src, comp)
    s = formats.open_session(comp, fmt)
    codec = "zstd" if segz.codec_available("zstd")[0] else "none"
    for x in list(s.night.segs):
        if x.path.endswith(".bin"):
            frames = [d for _, d in s.chunk_frames(os.path.basename(x.path))]
            if os.path.exists(x.path + "z"):
                os.remove(x.path + "z")
            w = segz.Writer(x.path + "z", x.w, x.h, x.fmt, x.fb, codec)
            for f in frames:
                w.write(f)
            w.close()
            os.remove(x.path)
    check("the copy has compressed segments only", not [n for n in os.listdir(comp) if n.endswith(".bin")])
    cache, said = os.path.join(tmp, "fp_cache"), []
    _, bad = fpm.compute([("raw", src, fmt), ("compressed", comp, fmt)], cache, jobs=2, say=said.append)
    check("files written less than 5 min ago are not fingerprinted (they may still be written)", bad == ["compressed"], (bad, said))
    said.clear()
    r, bad = fpm.compute([("raw", src, fmt), ("compressed", comp, fmt)], cache, jobs=2, say=said.append, settled=0)
    check("a fingerprint is sha256:<64 hex>", all(fpm.FP_RE.fullmatch(x or "") for x in r.values()), r)
    check("raw and compressed without loss: the same fingerprint", r[src] == r[comp], r)
    said.clear()
    r2, _ = fpm.compute([("raw", src, fmt), ("compressed", comp, fmt)], cache, jobs=2, say=said.append, settled=0)
    check("a second run reads nothing: everything comes from the cache", r2 == r and all("already known" in x for x in said), said)
    seg = sorted(n for n in os.listdir(comp) if n.endswith(".binz"))[0]
    shutil.copy(os.path.join(src, seg.replace(".binz", ".bin")) if os.path.exists(os.path.join(src, seg.replace(".binz", ".bin"))) else os.path.join(src, seg),
                os.path.join(tmp, "spare"))
    s = formats.open_session(comp, fmt)
    x = next(x for x in s.night.segs if os.path.basename(x.path) == seg)
    frames = [bytearray(d) for _, d in s.chunk_frames(seg)]
    frames[1][5] ^= 1   # one bit of one frame
    os.remove(x.path)
    w = segz.Writer(x.path, x.w, x.h, x.fmt, x.fb, codec)
    for f in frames:
        w.write(bytes(f))
    w.close()
    r3, _ = fpm.compute([("compressed", comp, fmt)], cache, jobs=1, settled=0)
    check("one bit of one frame changed: another fingerprint", r3[comp] != r[comp] and fpm.FP_RE.fullmatch(r3[comp] or ""), r3)
    csv = os.path.join(comp, seg.replace(".binz", ".csv"))
    lines = open(csv).read().splitlines(True)
    k = next(i for i, l in enumerate(lines) if l[:1].isdigit())
    f0 = lines[k].split(",")
    f0[0] = f0[0][:-6] + "%06d" % ((int(f0[0][-6:]) + 1000) % 1000000)   # Local_UT one millisecond later
    lines[k] = ",".join(f0)
    with open(csv, "w") as f:
        f.writelines(lines)
    r4, _ = fpm.compute([("compressed", comp, fmt)], cache, jobs=1, settled=0)
    check("the time of one frame changed (its .csv rewritten): the cache is not used, another fingerprint", r4[comp] not in (r3[comp], None), (r4, lines[k]))
    check("the set of a dataset does not depend on the order of its sessions",
          fpm.combine([r[src], r3[comp]]) == fpm.combine([r3[comp], r[src]]) != fpm.combine([r[src]]))
    check("computing the fingerprints wrote nothing in the data", before == fingerprint(data))


def get(base, path, method="GET", data=None, headers=None):
    req = urllib.request.Request(base + path, method=method, data=data, headers=headers or {})
    try:
        r = urllib.request.urlopen(req, timeout=20)
    except urllib.error.HTTPError as e:
        r = e
    body = r.read()
    return r.code if hasattr(r, "code") else r.status, dict(r.headers), body


def test_site(tmp, data, cat):
    print("index")
    r = subprocess.run([sys.executable, "-c", "from meteorlink.recording import replay as r; print(r.TRAJ_DIR[0], r.FOLLOW[0])"],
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
        web.prepare(cat)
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
        check("the event and the campaign of a public dataset are listed (not the campaign of a dataset under embargo)",
              list(cl["events"]) == ["geminids-2026"] and list(cl["campaigns"]) == ["ground-2026"])
        code, _, body = get(base, "/c/ground-2026")
        check("the page of a campaign is served at /c/<id>", code == 200 and b"<title>" in body)
        for what, path in [("unknown campaign", "/c/nope"), ("campaign of a dataset under embargo", "/c/secret-2026"), ("a path", "/c/../d/cam-a"),
                           ("a campaign address that goes on", "/c/ground-2026/more")]:
            check("campaign page 404: " + what, get(base, path)[0] == 404)
        camp = J("/api/campaign?id=ground-2026")
        check("a campaign: its description and its public datasets with their nights",
              camp["title"] == "Ground campaign 2026" and [d["id"] for d in camp["datasets"]] == ["cam-a"] and len(camp["datasets"][0]["nights"]) == 2
              and camp["datasets"][0]["nights"][0]["start_utc"] > 0 and list(camp["events"]) == ["geminids-2026"], camp)
        check("a campaign tells no path", tmp not in json.dumps(camp) and '"folder"' not in json.dumps(camp))
        for what, q in [("unknown", "nope"), ("under embargo", "secret-2026"), ("missing", "")]:
            check("api/campaign 404: " + what, get(base, "/api/campaign?id=" + q)[0] == 404)
        check("the page of an event is served at /e/<id>", get(base, "/e/geminids-2026")[0] == 200)
        for what, path in [("unknown event", "/e/nope"), ("a path", "/e/../d/cam-a"), ("an event address that goes on", "/e/geminids-2026/more")]:
            check("event page 404: " + what, get(base, path)[0] == 404)
        ev = J("/api/event?id=geminids-2026")
        check("an event: its public datasets with their nights, their campaigns (not the one under embargo)",
              ev["title"] == "Geminids 2026" and [d["id"] for d in ev["datasets"]] == ["cam-a"] and len(ev["datasets"][0]["nights"]) == 2
              and list(ev["campaigns"]) == ["ground-2026"] and list(ev["events"]) == ["geminids-2026"], ev)
        check("an event tells no path, nor the dataset under embargo", tmp not in json.dumps(ev) and "cam-b" not in json.dumps(ev) and "secret" not in json.dumps(ev))
        check("api/event 404: unknown", get(base, "/api/event?id=nope")[0] == 404 and get(base, "/api/event")[0] == 404)
        ob = J("/api/objects")
        o = ob["objects"][0] if ob["objects"] else {}
        check("search: the labelled objects of the public datasets, placed on their session (frame, duration, time), no annotator",
              ob["total"] == 1 and o.get("dataset") == "cam-a" and o.get("session") == "12" and o.get("g") == 1 and o.get("frames") == 3
              and abs(o.get("s", 0) - 0.12) < 1e-6 and o.get("class") == "meteor" and "Jane" not in json.dumps(ob) and ob["classes"] == ["meteor"], ob)
        for what, q, n in [("by class", "class=meteor", 1), ("another class", "class=plane", 0), ("longer than", "min=0.05", 1), ("longer than (none)", "min=0.5", 0),
                           ("shorter than", "max=0.05", 0), ("words of the note", "text=bright", 1), ("words of the dataset", "text=camera+a", 1),
                           ("words found nowhere", "text=dim", 0), ("by event", "event=geminids-2026", 1), ("another campaign", "campaign=secret-2026", 0)]:
            check("search %s: %d" % (what, n), J("/api/objects?" + q)["total"] == n)
        for q in ("min=abc", "max=-1", "sort=size"):
            check("search refused: " + q, get(base, "/api/objects?" + q)[0] == 400)
        check("the page of the search is served at /objects", get(base, "/objects")[0] == 200)
        check("the timeline module is served as JavaScript", get(base, "/catalog/timeline.js")[1].get("Content-Type", "").startswith("text/javascript"))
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

        print("the viewer shared with MeteorLink Campaign: its routes, by ids")
        ri = J("/api/replay/info?d=cam-a&s=12&all=1")
        check("replay info: the session, by its ids, as MeteorLink Campaign reads a night", ri["total"] == 19 and ri["kind"] == "night" and ri["live"] is False
              and ri["expected"] == [] and ri["name"] and len(ri["bands"]) == 4 and "folder" not in ri, ri)
        gt = J("/api/gt?d=cam-a&s=12")
        check("ground truth: the published labels, read only, no file", len(gt["entries"]) == 1 and gt["file"] is None and gt["backup"] is None
              and gt["history"] is None and gt["can_undo"] is False and "meteor" in gt["classes"], gt)
        check("ground truth: the names of the annotators are not published by default", all("author" not in e and "created_by" not in e for e in gt["entries"]))
        code, hdr, body = get(base, "/api/replay/frame.png?d=cam-a&s=12&g=3&scale=1&gain=0&stretch=linear&auto=1")
        check("replay frame: a PNG with its time, as /api/frame.png", code == 200 and body[:4] == b"\x89PNG" and json.loads(hdr["X-Frame-Meta"])["g"] == 3)
        pr = J("/api/replay/progress?d=cam-a&s=12")
        check("replay progress: a fraction, never a path", set(pr) <= {"frac", "what"} and tmp not in json.dumps(pr), pr)
        rd = J("/api/replay/ready?d=cam-a&s=12&g=3")
        check("replay ready: raw frames are, at once; a bad frame number is refused", rd == {"ready": 1.0}
              and all(get(base, "/api/replay/ready?d=cam-a&s=12&g=" + g)[0] == 400 for g in ("-1", "x")), rd)
        code, hdr, body = get(base, "/api/gt/export?d=cam-a&s=12")
        check("ground truth export: an fmdt-check file named after the ids", code == 200 and "attachment" in hdr.get("Content-Disposition", "")
              and "cam-a_12_gt.txt" in hdr["Content-Disposition"] and body.strip(), (code, hdr))
        text = json.dumps([ri, gt, pr]) + body.decode()
        check("the viewer routes hold no path of this machine", tmp not in text and "2026_gem" not in text and ".bin" not in text.replace('"segment"', ""), text[:300])
        for path in ("/api/replay/info?d=cam-b&s=12", "/api/gt?d=cam-b&s=12", "/api/replay/frame.png?d=cam-b&s=12&g=0", "/api/replay/ready?d=cam-b&s=12&g=0", "/api/gt/export?d=cam-b&s=12",
                     "/api/replay/progress?d=cam-b&s=12", "/api/replay/info?folder=" + data + "/2026_gem/ground/cam_b/12", "/api/gt?d=cam-a&s=../13"):
            check("404: " + path.split("?")[0] + " of what is not public, or by folder", get(base, path)[0] == 404, path)
        for path in ("/api/gt/save", "/api/gt/delete", "/api/gt/undo"):
            code = get(base, path, method="POST", data=b"{}", headers={"Content-Type": "application/json"})[0]
            check("the ground truth cannot be changed: POST %s refused" % path, code in (404, 405), code)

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
        for path in ("/app/main.js", "/app/shell.js", "/app/roles.js", "/app/start/form.js", "/ui/monitor.css", "/catalog/", "/catalog/main.js/",
                     "/app/replay/", "/app/replay/../main.js"):
            check("404: %s (the script of the campaign application is not served)" % path, get(base, path)[0] == 404)
        check("the files of the page are served, with the shared icons and settings",
              all(get(base, p)[0] == 200 for p in ("/catalog/main.js", "/catalog/catalog.css", "/ui/tokens.css", "/ui/base.css", "/ui/icons.js", "/ui/settings.js")))
        shared = ["/catalog/viewer.js", "/ui/replay.css", "/ui/dashboard.css", "/ui/glyphs.js", "/app/base/core.js", "/app/base/hooks.js", "/app/base/level.js", "/app/base/theme.js"] + \
                 ["/app/replay/%s.js" % n for n in ("source", "merge", "load", "list", "draw", "overlays", "navigate", "groundtruth", "panels", "markup", "video")]
        check("the viewer shared with MeteorLink Campaign is served (app/base, app/replay)", all(get(base, p)[0] == 200 for p in shared),
              [p for p in shared if get(base, p)[0] != 200])
        # every module the viewer loads is served: an import of a file left out of STATIC_FILES would break the page
        import re as _re
        need, seen = ["/catalog/viewer.js"], set()
        while need:
            p = need.pop()
            if p in seen:
                continue
            seen.add(p)
            code, _, body = get(base, p)
            if code != 200:
                break
            for m in _re.finditer(r"""^import\s+(?:[^;']*?\sfrom\s+)?'([^']+)'""", body.decode(), _re.M):   # import statements, not comments
                q = m.group(1)
                need.append(q if q.startswith("/") else os.path.normpath(os.path.join(os.path.dirname(p), q)))
        check("every module the viewer imports is served", code == 200 and len(seen) >= 14, (p, code, len(seen)))
        code, hdr, body = get(base, "/api/thumb.png?d=cam-a")
        check("a dataset has a thumbnail: a PNG kept by the browser only", code == 200 and body[:4] == b"\x89PNG" and "private" in hdr.get("Cache-Control", ""), (code, hdr))
        from meteorlink.catalog import web as webm
        made = webm.THUMBS.get("cam-a")
        check("the thumbnail is made once and kept (the same object served again)", made is not None and made[1] == body
              and get(base, "/api/thumb.png?d=cam-a")[2] == body and webm.THUMBS.get("cam-a") is made)
        code, hdr, body2 = get(base, "/api/thumb.png?d=cam-a", method="HEAD")
        check("HEAD on a thumbnail: no body", code == 200 and body2 == b"")
        check("the shared modules are served as JavaScript (a module needs it)",
              all(get(base, p)[1].get("Content-Type", "").startswith("text/javascript") for p in ("/ui/icons.js", "/ui/settings.js", "/catalog/theme.js")))
        for what, path in [("not public", "/api/thumb.png?d=cam-b"), ("unknown", "/api/thumb.png?d=nope"), ("a path", "/api/thumb.png?d=../cam-a"),
                           ("no dataset", "/api/thumb.png")]:
            check("thumbnail 404: " + what, get(base, path)[0] == 404)
        a, b = get(base, "/api/session?d=cam-a&s=12"), get(base, "/api/session?d=cam-a&s=12")
        check("a session is answered the same twice (made once, kept)", a[2] == b[2] and a[0] == 200)
        from meteorlink.recording import replay as rp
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
              and get(base, "/api/frame.png?d=cam-c&s=n1&g=0")[0] == 404 and get(base, "/api/thumb.png?d=cam-c")[0] == 404)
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
        check("the walk used the cache folder of the catalog, outside the data", os.path.isfile(os.path.join(cat, "cache", "index.json")))
    finally:
        chmod_tree(data, True)
    state = os.path.join(tmp, "home")
    check("nothing was written in the home of the user either", not os.path.exists(state) or not os.listdir(state), os.listdir(state) if os.path.exists(state) else "")


def test_addresses(tmp, data, cat):
    print("fingerprints, versions and stable addresses")
    run = lambda *a: subprocess.run([sys.executable, "-B", os.path.join(ROOT, "catalog.py")] + list(a), capture_output=True, text=True)
    before = fingerprint(data)
    chmod_tree(data, False)
    try:
        r = run("fingerprint", cat, "--jobs", "2")
        check("catalog.py fingerprint runs on read-only data", r.returncode == 0, r.stdout + r.stderr)
        r = run("check", cat)
        check("check: no version declared yet, and the block to add is given", "no version declared yet" in r.stdout
              and "[[versions]]" in r.stdout and 'sessions = { "12" = "sha256:' in r.stdout, r.stdout + r.stderr)
        block = r.stdout.split("cam-a:", 1)[1].split("[[versions]]", 1)[1].split("\n\n", 1)[0]
        block = "[[versions]]" + "\n".join(line.strip() for line in block.splitlines())
        p = os.path.join(cat, "datasets/cam-a.toml")
        text = open(p).read()
        os.rename(p, os.path.join(cat, "datasets/gem26-a.toml"))   # renamed, its former id kept
        with open(os.path.join(cat, "datasets/gem26-a.toml"), "w") as f:
            f.write(text.replace("[sensor]", 'former_ids = ["cam-a"]\n[sensor]') + "\n" + block.replace("What changed.", "First release.") + "\n")
        r = run("check", cat)
        check("check: the recordings are version 1", "gem26-a: " in r.stdout and "= version 1" in r.stdout.split("gem26-a: ")[1].split("\n")[0], r.stdout + r.stderr)
        from meteorlink.catalog import fingerprint as fpm
        cache = fpm.load_cache(os.path.join(cat, "cache"))
        pb = os.path.join(cat, "datasets/cam-b.toml")   # the dataset that is not public: a former id and a version too
        from meteorlink.recording import formats
        fpb, _ = fpm.known(formats.open_session(os.path.join(data, "2026_gem/ground/cam_b/12"), "meteorlink-segments"),
                           os.path.join(data, "2026_gem/ground/cam_b/12"), cache)
        with open(pb, "a") as f:
            f.write('\n[[versions]]\nversion = 1\ndate = 2026-12-19\nsessions = { "12" = "%s" }\n' % fpb)
        text = open(pb).read()
        with open(pb, "w") as f:
            f.write(text.replace('visibility', 'former_ids = ["cam-b-old"]\nvisibility'))
        r = run("index", cat)
        check("index with the fingerprints and the version", r.returncode == 0, r.stdout + r.stderr)
        from meteorlink.catalog import web
        web.prepare(cat)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        d = json.loads(get(base, "/api/dataset?id=gem26-a")[2])
        check("the dataset gives its fingerprint, its version now and its former ids", (d["fingerprint"] or "").startswith("sha256:")
              and d["version_now"] == 1 and d["former_ids"] == ["cam-a"] and d["versions"][0]["current"]
              and all(x["still"] for x in d["versions"][0]["sessions"]), d)
        check("every session gives its fingerprint", all((x.get("fingerprint") or "").startswith("sha256:") for x in d["sessions"]))
        for path in ("/d/gem26-a", "/d/gem26-a/", "/d/gem26-a/12", "/d/gem26-a/v1"):
            code, hdr, body = get(base, path)
            check("the page at %s" % path, code == 200 and b"<title>" in body and "default-src 'self'" in hdr.get("Content-Security-Policy", ""), code)
        for path in ("/d/nope", "/d/gem26-a/v2", "/d/gem26-a/99", "/d/cam-b", "/d/../catalog.py", "/d/gem26-a/12/x", "/d/GEM"):
            code, _, body = get(base, path)
            check("404 with the page: %s" % path, code == 404 and tmp.encode() not in body, code)

        class NoFollow(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        opener = urllib.request.build_opener(NoFollow)

        def where(path):
            try:
                r = opener.open(base + path, timeout=10)
                return r.status, r.headers.get("Location")
            except urllib.error.HTTPError as e:
                return e.code, e.headers.get("Location")
        check("a former id leads to the present one, for good (301), with the rest of the address",
              where("/d/cam-a/12?g=3") == (301, "/d/gem26-a/12?g=3"), where("/d/cam-a/12?g=3"))
        fpd, fps = d["fingerprint"][7:], d["sessions"][0]["fingerprint"][7:]
        code, hdr, body = get(base, "/api/thumb.png?d=cam-a")
        check("a thumbnail through a former id", code == 200 and body[:4] == b"\x89PNG", code)
        check("/h/<12 hex> of the dataset leads to it", where("/h/" + fpd[:12]) == (302, "/d/gem26-a"), where("/h/" + fpd[:12]))
        # every session of the test catalog is a copy of the same night: the same recordings, the same fingerprint
        check("/h/<64 hex> of a session leads to the viewer of a session that has it",
              where("/h/" + fps) in ((302, "/d/gem26-a/12"), (302, "/d/gem26-a/13"), (302, "/d/cam-c/n1")), where("/h/" + fps))
        check("/h/sha256:<hex> works too", where("/h/sha256:" + fpd[:16]) == (302, "/d/gem26-a"))
        check("/h/ with fewer than 12 hex characters, or unknown: 404", where("/h/" + fpd[:8])[0] == 404 and where("/h/" + "0" * 12)[0] == 404)
        cl = json.loads(get(base, "/api/catalog")[2])
        check("the list gives the short fingerprint and the version", any(x["id"] == "gem26-a" and len(x["fingerprint"]) == 12
                                                                           and x["version_now"] == 1 for x in cl["datasets"]), cl["datasets"])
        idx = json.load(open(os.path.join(cat, "cache", "index.json")))
        fpb_set = idx["datasets"]["cam-b"]["fingerprint"][7:]
        check("the dataset that is not public has recordings of its own", fpb and fpb[7:] not in (fpd, fps) and fpb_set != fpd, (fpb, fpd))
        for what, path in [("its address", "/d/cam-b"), ("its former id", "/d/cam-b-old"), ("its version", "/d/cam-b/v1"),
                           ("the fingerprint of its session", "/h/" + fpb[7:]), ("its fingerprint", "/h/" + fpb_set[:12]),
                           ("its former id in the API", "/api/dataset?id=cam-b-old")]:
            check("not public, 404 like what does not exist: " + what, where(path) == (404, None), where(path))
        js = open(os.path.join(ROOT, "static/catalog/main.js")).read()
        check("the page asks the API at absolute addresses only (its own address is /d/...)",
              "fetch('/' + path" in js and not any(x in js for x in ("fetch(`api", "fetch('api", 'fetch("api')), "")
        hidden = json.dumps(cl) + get(base, "/api/dataset?id=gem26-a")[2].decode()
        check("no path of this machine in the answers", tmp not in hidden and '"folder"' not in hidden)
        srv.shutdown()
    finally:
        chmod_tree(data, True)
    check("fingerprints, versions and addresses wrote nothing in the data", before == fingerprint(data))


def test_composite():
    print("composite images (numpy)")
    from meteorlink.catalog import composite
    if not composite.available():
        print("  numpy missing: composite images not tested (see requirements.txt)")
        return
    import numpy as np
    from meteorlink.recording import segz
    vals = [0, 1, 4095, 2048, 17, 4000, 255, 256]
    check("Mono12p frames are read as the camera wrote them", composite.pixels(segz.pack_mono12p(vals), 4, 2, "Mono12p").ravel().tolist() == vals)
    check("Mono8 and Mono16 frames too", composite.pixels(bytes([0, 9, 255, 3]), 2, 2, "Mono8").ravel().tolist() == [0, 9, 255, 3]
          and composite.pixels(np.array([1, 65535], "<u2").tobytes(), 2, 1, "Mono16").ravel().tolist() == [1, 65535])
    check("a crop stays inside the frame and is never tiny", composite.fit_crop((-50, 900, 5, 5), 640, 480) == (0, 464, 16, 16)
          and composite.fit_crop(None, 640, 480) == (0, 0, 640, 480))
    x, y, w, h = composite.around((100, 100, 300, 200), 640, 480)
    check("the crop around a meteor holds it, in 4:3", x <= 100 and y <= 100 and x + w >= 300 and y + h >= 200 and abs(w / h - 4 / 3) < .02, (x, y, w, h))
    rng = np.random.default_rng(3)
    W, H, N = 160, 120, 40
    sky = 100 + rng.normal(0, 3, (N, H, W))
    sky[:, 30, 40] += 2000   # a hot pixel, in every frame
    for g in range(10, 20):   # a meteor: one bright pixel a frame, along a line
        sky[g, 60, 20 + 10 * (g - 10)] += 1500

    class Night:
        total = N

        def frame(self, g):
            return np.clip(sky[g], 0, 4095).astype("<u2").tobytes(), {"w": W, "h": H, "fmt": "Mono12"}
    for mode in composite.MODES:
        png, info = composite.compose(Night(), 8, 22, None, mode)
        check("composite %s: a PNG of the whole stretch" % mode, png[:4] == b"\x89PNG" and info["frames"] == 15 and info["width"] == W, info)
    import zlib as zl

    def rgb(png):   # the pixels of a PNG made by png_rgb (filter 0 on every row)
        w, h = int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")
        raw = zl.decompress(png[png.index(b"IDAT") + 4:png.index(b"IEND") - 8])
        a = np.frombuffer(raw, np.uint8).reshape(h, 1 + 3 * w)[:, 1:].reshape(h, w, 3)
        return a
    a = rgb(composite.compose(Night(), 8, 22, None, "trail")[0])
    check("trail: the meteor is bright all along, the sky dark", a[60, 20:120:10, 0].min() > 150 and np.median(a[..., 0]) < 80, a[60, 20:120:10, 0])
    check("the hot pixel is removed", a[30, 40, 0] < 120, a[30, 40])
    t = rgb(composite.compose(Night(), 8, 22, None, "time")[0])
    check("time: the start of the trail is blue, its end red", t[60, 20, 2] > t[60, 20, 0] and t[60, 110, 0] > t[60, 110, 2], (t[60, 20], t[60, 110]))
    png, info = composite.compose(Night(), 0, N - 1, (30, 40, 64, 48), "max")
    check("a crop is honoured", info["crop"] == [30, 40, 64, 48] and info["width"] == 64, info)
    class Long(Night):
        total = composite.MAX_FRAMES + 10

        def frame(self, g):
            return Night.frame(self, g % N)
    try:
        composite.compose(Long(), 0, composite.MAX_FRAMES + 5, None, "max")
        check("too many frames are refused", False)
    except ValueError:
        check("too many frames are refused", True)
    f = segz.pack_mono12p(list(range(4 * 6)))
    check("only the rows of a crop are unpacked, the same values", composite.pixels(f, 4, 6, "Mono12p", 2, 3).tolist()
          == composite.pixels(f, 4, 6, "Mono12p")[2:5].tolist())
    edge = sky.copy()
    edge[:, 0, 0] += 2000   # a hot pixel in the corner of the image

    class Edge(Night):
        def frame(self, g):
            return np.clip(edge[g], 0, 4095).astype("<u2").tobytes(), {"w": W, "h": H, "fmt": "Mono12"}
    check("a hot pixel on the border is removed too", rgb(composite.compose(Edge(), 8, 22, None, "trail")[0])[0, 0, 0] < 120)


def test_thumbnails(tmp, data, cat):
    print("thumbnails chosen by an admin (development roles)")
    from meteorlink.catalog import composite, web
    before = fingerprint(data)
    chmod_tree(data, False)
    try:
        subprocess.run([sys.executable, "-B", os.path.join(ROOT, "catalog.py"), "index", cat], capture_output=True, text=True)
        web.prepare(cat)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        A = {"X-Catalog-Role": "admin"}
        AJ = dict(A, **{"Content-Type": "application/json"})
        choice = json.dumps({"d": "gem26-a", "session": "13", "first": 2, "last": 9, "crop": None, "mode": "time"}).encode()
        cl = json.loads(get(base, "/api/catalog")[2])
        check("without --dev-roles: no role in the page", cl["dev_roles"] is False and cl["composites"] == composite.available(), cl)
        check("without --dev-roles: POST is refused as before (405)", get(base, "/api/thumbnail", "POST", choice, AJ)[0] == 405)
        check("without --dev-roles: no composite, even asking as admin", get(base, "/api/composite.png?d=gem26-a&s=12&a=0&b=5", headers=A)[0] == 404)
        check("without --dev-roles: the dataset tells no thumbnail choice", "thumbnail" not in json.loads(get(base, "/api/dataset?id=gem26-a", headers=A)[2]))
        srv.shutdown()

        web.prepare(cat, dev_roles=True)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        check("with --dev-roles: the page offers the role", json.loads(get(base, "/api/catalog")[2])["dev_roles"] is True)
        check("a visitor gets no composite", get(base, "/api/composite.png?d=gem26-a&s=12&a=0&b=5")[0] == 404)
        check("a visitor cannot choose (403)", get(base, "/api/thumbnail", "POST", choice, {"Content-Type": "application/json"})[0] == 403)
        check("another site cannot choose (403)", get(base, "/api/thumbnail", "POST", choice, dict(AJ, Origin="http://evil.example"))[0] == 403)
        check("a form cannot choose (415: JSON only)", get(base, "/api/thumbnail", "POST", choice, dict(A, **{"Content-Type": "text/plain"}))[0] == 415)
        check("a choice too big is refused", get(base, "/api/thumbnail", "POST", b" " * 5000 + choice, AJ)[0] == 400)
        check("other POST routes stay refused (405)", get(base, "/api/catalog", "POST", b"{}", AJ)[0] == 405)
        for what, bad in [("end before start", {"first": 9, "last": 2}), ("frame past the end", {"last": 99999}), ("unknown session", {"session": "nope"}),
                          ("unknown mode", {"mode": "fancy"}), ("crop not a list", {"crop": "0,0,10,10"}), ("frame not a number", {"first": "2"}),
                          ("frame true", {"first": True})]:
            body = dict(json.loads(choice), **bad)
            code, _, out = get(base, "/api/thumbnail", "POST", json.dumps(body).encode(), AJ)
            check("refused (400): " + what, code == 400 and tmp.encode() not in out, (code, out))
        check("not public: 404", get(base, "/api/thumbnail", "POST", choice.replace(b"gem26-a", b"cam-b"), AJ)[0] == 404)
        check("a dataset that is not a name: 404", all(get(base, "/api/thumbnail", "POST", json.dumps({"d": v}).encode(), AJ)[0] == 404 for v in ([], {}, 3, None)))
        from meteorlink.catalog import thumbnail
        dd = web.Handler.catalog.fresh().dataset("gem26-a")
        kept = thumbnail.check({"session": "12", "first": 0, "last": 5, "crop": [60, 45, 16, 16], "mode": "max"}, dd)
        check("a crop past the border is moved inside, as it will be made", kept["crop"] == [48, 32, 16, 16], kept)
        errs = []

        def save(k):
            try:
                for i in range(40):
                    thumbnail.write(cat, web.Handler.catalog.fresh().data_roots, dd, dict(json.loads(choice), first=k), by="t")
            except Exception as e:
                errs.append(repr(e))
        ts = [threading.Thread(target=save, args=(k,)) for k in (1, 2, 3)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        left = [n for n in os.listdir(os.path.join(cat, "thumbnails")) if n.endswith(".tmp")]
        check("three admins saving at once: no error, a whole file, nothing left behind", not errs and not left
              and thumbnail.read(cat, dd)["first"] in (1, 2, 3), (errs[:2], left))
        code, _, out = get(base, "/api/thumbnail", "POST", choice, AJ)
        kept = os.path.join(cat, "thumbnails", "gem26-a.json")
        check("an admin chooses: kept in the catalog folder", code == 200 and os.path.isfile(kept) and json.load(open(kept))["mode"] == "time", (code, out))
        d = json.loads(get(base, "/api/dataset?id=gem26-a", headers=A)[2])
        check("the admin sees the choice on the dataset", (d.get("thumbnail") or {}).get("session") == "13" and d["thumbnail"]["last"] == 9, d.get("thumbnail"))
        check("a visitor does not", "thumbnail" not in json.loads(get(base, "/api/dataset?id=gem26-a")[2]))
        code, hdr, png = get(base, "/api/thumb.png?d=gem26-a")
        check("the thumbnail follows the choice", code == 200 and png[:4] == b"\x89PNG" and hdr.get("ETag"), hdr)
        code, hdr2, _ = get(base, "/api/thumb.png?d=gem26-a", headers={"If-None-Match": hdr.get("ETag", "")})
        check("the browser checks it again cheaply (304 while unchanged)", code == 304, code)
        check("the former id leads to the same thumbnail", get(base, "/api/thumb.png?d=cam-a")[2] == png)
        if composite.available():
            code, hdr, c = get(base, "/api/composite.png?d=gem26-a&s=12&a=0&b=10&m=trail&x=4&y=4&w=40&h=30", headers=A)
            info = json.loads(hdr.get("X-Composite", "{}"))
            check("an admin previews a composite", code == 200 and c[:4] == b"\x89PNG" and info.get("frames") == 11 and info.get("crop") == [4, 4, 40, 30], (code, info))
            check("a composite preview is never kept", "no-store" in hdr.get("Cache-Control", ""))
            for what, q in [("bad number", "a=x&b=3"), ("bad mode", "a=0&b=3&m=fancy"), ("end before start", "a=5&b=1"), ("two starts", "a=0&a=1&b=3")]:
                check("composite 400: " + what, get(base, "/api/composite.png?d=gem26-a&s=12&" + q, headers=A)[0] == 400)
            from meteorlink.catalog import thumbnail
            dd = web.Handler.catalog.fresh().dataset("gem26-a")
            dft = thumbnail.default(dd)
            check("default: the first labelled meteor, with its frames and a margin", dft and dft["session"] == "12" and dft["first"] == 0
                  and dft["last"] == 6 and dft["mode"] == "trail", dft)
            from meteorlink.recording import review as rv
            real = rv.GtContext.markers
            rv.GtContext.markers = lambda self: [{"class": "meteor", "gbeg": 2, "gend": None, "xbeg": 10.0, "ybeg": 12.0, "xend": None, "yend": None}]
            try:
                dft = thumbnail.default(dd)
                check("a meteor labelled without its end point: a thumbnail around its start", dft and dft["first"] == 0 and dft["last"] == 5, dft)
            finally:
                rv.GtContext.markers = real
        else:
            check("without numpy the server says why it makes no composite (503)",
                  get(base, "/api/composite.png?d=gem26-a&s=12&a=0&b=3", headers=A)[0] == 503)
        code, _, _ = get(base, "/api/thumbnail", "POST", json.dumps({"d": "gem26-a", "reset": True}).encode(), AJ)
        check("back to the default: the choice is forgotten", code == 200 and not os.path.exists(kept))
        code, _, png2 = get(base, "/api/thumb.png?d=gem26-a")
        check("the default thumbnail is served again", code == 200 and png2[:4] == b"\x89PNG" and (png2 != png or not composite.available()))
        with open(kept, "w") as f:
            f.write("{ broken")
        check("a broken choice file: the default thumbnail, no error", get(base, "/api/thumb.png?d=gem26-a")[0] == 200
              and json.loads(get(base, "/api/dataset?id=gem26-a", headers=A)[2]).get("thumbnail") is None)
        os.remove(kept)
        srv.shutdown()
        web.Handler.dev_roles = False
    finally:
        chmod_tree(data, True)
    check("choosing thumbnails wrote nothing in the data", before == fingerprint(data))


def test_downloads(tmp, data, cat):
    print("downloads: extracts, files of a session, manifest, small files")
    import io
    import zipfile
    from meteorlink.catalog import download, web
    from meteorlink.recording import extract
    from meteorlink.recording import formats, replay
    before = fingerprint(data)
    chmod_tree(data, False)
    try:
        subprocess.run([sys.executable, "-B", os.path.join(ROOT, "catalog.py"), "index", cat], capture_output=True, text=True)
        web.prepare(cat)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        night = replay.Night(os.path.join(data, "2026_gem/ground/cam_a/12"))
        night.refresh(max_age=0)
        orig = [night.frame(g)[0] for g in range(night.total)]
        J = lambda p: json.loads(get(base, p)[2])

        ck = J("/api/extract?d=gem26-a&s=12&a=2&b=12&check=1")
        check("an extract says first what it weighs", ck["frames"] == 11 and ck["bytes"] == 11 * len(orig[0]), ck)
        for fmt in ("bin", "binz"):
            code, hdr, body = get(base, "/api/extract?d=gem26-a&s=12&a=2&b=12&fmt=" + fmt)
            check("extract (%s): a ZIP named after the ids and the frames" % fmt, code == 200 and body[:2] == b"PK"
                  and "gem26-a_12_2-12.zip" in hdr.get("Content-Disposition", ""), (code, hdr.get("Content-Disposition"), body[:60]))
            out = os.path.join(tmp, "x_" + fmt)
            zipfile.ZipFile(io.BytesIO(body)).extractall(out)
            top = os.path.join(out, "gem26-a_12_2-12")
            names = sorted(os.listdir(top))
            check("extract (%s): segments of several files, their times, session, labels, README, sums" % fmt,
                  sum(n.endswith("." + fmt) for n in names) >= 2 and sum(n.endswith(".csv") for n in names) >= 2
                  and any(n.startswith("session_") for n in names) and {"metadata.json", "README.txt", "SHA256SUMS"} <= set(names), names)
            ok = True
            for line in open(os.path.join(top, "SHA256SUMS")):
                h, n = line.split()
                ok = ok and hashlib.sha256(open(os.path.join(top, n), "rb").read()).hexdigest() == h
            check("extract (%s): every file has its SHA-256 right" % fmt, ok)
            ss = formats.open_session(top, "meteorlink-segments")
            check("extract (%s): read by formats.open_session, the same frames as the session" % fmt,
                  ss.frames == 11 and all(ss.frame(i) == orig[2 + i] for i in range(11)), ss.frames)
            check("extract (%s): the same times" % fmt, abs(ss.time_of(0) - night.frame_utc(*night.locate(2)[1:])) < 1e-6)
            lab = json.load(open(os.path.join(top, "metadata.json")))
            md, lab = lab, lab["labels"]
            check("extract (%s): the labels of the range, counted from its first frame" % fmt, len(lab) == 1 and (lab[0]["first"], lab[0]["last"]) == (-1, 1)
                  and "author" not in lab[0] and "created_by" not in lab[0], lab)
            check("extract (%s): metadata.json names the session, its frames and their times, and no more of the camera than the site tells" % fmt,
                  md["source"]["dataset"] == "gem26-a" and md["frames"]["night_first"] == 2 and len(md["utc"]) == 11 and "position" not in md and not {"model", "gain", "gamma"} & set(md["camera"]), md)
            js = json.load(open(os.path.join(top, [n for n in names if n.startswith("session_")][0])))
            check("extract (%s): session_*.json tells the image, nothing of the machine" % fmt, set(js) <= set(extract.SESSION_KEYS) and js["pixel_format"], js)
            text = "".join(open(os.path.join(top, n), errors="replace").read() for n in names if n.endswith((".json", ".txt", ".csv")) or n == "SHA256SUMS")
            check("extract (%s): no path of the server in it" % fmt, tmp not in text and "2026_gem" not in text)
        code, hdr, body = get(base, "/api/extract?d=gem26-a&s=12&a=2&b=12&fmt=fits")
        top = os.path.join(tmp, "x_fits", "gem26-a_12_2-12")
        zipfile.ZipFile(io.BytesIO(body)).extractall(os.path.dirname(top))
        names = sorted(os.listdir(top))
        check("extract (fits): one cube, its times, labels, README, sums", code == 200
              and names == ["README.txt", "SHA256SUMS", "frames.csv", "frames.fits", "metadata.json"], names)
        raw = open(os.path.join(top, "frames.fits"), "rb").read()
        cards = {}
        for i in range(0, len(raw), 80):
            c = raw[i:i + 80].decode("ascii")
            if c.startswith("END "):
                break
            if c[8:10] == "= ":
                cards[c[:8].strip()] = c[10:].split(" / ")[0].strip().strip("'").strip()
        head = (i // 2880 + 1) * 2880
        s0 = ss = formats.open_session(os.path.join(data, "2026_gem/ground/cam_a/12"), "meteorlink-segments")
        w, h = s0.width, s0.height
        check("extract (fits): a FITS cube of 16-bit integers, blocks of 2880 bytes", cards.get("SIMPLE") == "T" and cards.get("BITPIX") == "16"
              and cards.get("NAXIS") == "3" and (cards.get("NAXIS1"), cards.get("NAXIS2"), cards.get("NAXIS3")) == (str(w), str(h), "11")
              and len(raw) % 2880 == 0 and cards.get("DATE-OBS", "").startswith("2026-12-13T"), cards)
        import array as _array
        good = True
        for j in range(11):
            v = _array.array("h", raw[head + j * 2 * w * h: head + (j + 1) * 2 * w * h])
            if sys.byteorder == "little":
                v.byteswap()
            want = list(s0.pixels(2 + j).flatten()) if hasattr(s0.pixels(2 + j), "flatten") else list(s0.pixels(2 + j))
            got = [x for r in range(h - 1, -1, -1) for x in v[r * w:(r + 1) * w]]   # FITS rows count upwards
            good = good and got == [int(x) for x in want]
        check("extract (fits): every frame, the values MeteorLink reads, bottom row first", good)
        t = open(os.path.join(top, "frames.csv")).read().split("\n")
        check("extract (fits): the time of every frame", len([x for x in t if x]) == 12 and t[1].startswith("0,2026") and abs(float(t[1].split(",")[2]) - night.frame_utc(*night.locate(2)[1:])) < 1e-5, t[:2])
        check("extract (fits): its weight is told before", J("/api/extract?d=gem26-a&s=12&a=2&b=12&fmt=fits&check=1")["bytes"] == extract.fits_bytes(w, h, 11))
        try:
            import numpy as np
        except ImportError:
            np = None
        code, hdr, body = get(base, "/api/extract?d=gem26-a&s=12&a=0&b=18&fmt=rms")
        if np is None:
            check("extract (rms): needs numpy on the server, said (400)", code == 400 and b"numpy" in body, body)
        else:
            top = os.path.join(tmp, "x_rms", "gem26-a_12_0-18")
            zipfile.ZipFile(io.BytesIO(body)).extractall(os.path.dirname(top))
            names = sorted(os.listdir(top))
            ffn = [n for n in names if n.startswith("FF_")]
            check("extract (rms): FF files, an FTPdetectinfo, the times, labels, README, sums", code == 200 and len(ffn) == 1
                  and sum(n.startswith("FTPdetectinfo_") for n in names) == 1 and {"README.txt", "SHA256SUMS", "frames.csv", "metadata.json"} <= set(names), names)
            rs = formats.open_session(top)
            check("extract (rms): read back by the reader of RMS: its frames, the meteor of the published labels",
                  formats.probe(top) == "rms-ff" and rs.frames == 19 and (rs.width, rs.height) == (w, h)
                  and [(t["gbeg"], t["gend"]) for t in rs.tracks()] == [(1, 3)], (rs.frames, [(t["gbeg"], t["gend"]) for t in rs.tracks()]))
            from meteorlink.catalog import runner
            lv, ps = runner.frames8(night, s0.pixel_format)
            st = np.stack([np.frombuffer(runner.frame8(night, g, lv, ps, w, h, s0.pixel_format)[0], np.uint8) for g in range(19)])
            pl = rs.ffs[0].planes()
            mx, mf = np.frombuffer(pl["maxpixel"], np.uint8), np.frombuffer(pl["maxframe"], np.uint8)
            rest = (st.astype(np.float64).sum(0) - st.max(0)) / 18
            check("extract (rms): the four images as RMS makes them, from the 8-bit frames FMDT got",
                  (mx == st.max(0)).all() and (mf == st.argmax(0)).all()
                  and np.abs(np.frombuffer(pl["avepixel"], np.uint8) - np.rint(rest)).max() <= 1)
            check("extract (rms): a label of the published truth written by hand with anything is left out, never an error",
                  download.rms_meteors([{"class": "meteor", "gbeg": 1, "gend": 3, "xbeg": "a", "ybeg": 1, "xend": 2, "yend": 2},
                                        {"class": "meteor", "gbeg": 1, "gend": 3, "xbeg": float("nan"), "ybeg": 1, "xend": 2, "yend": 2},
                                        {"class": "meteor", "gbeg": "x"}, {"class": "meteor", "gbeg": 1, "gend": 3, "xbeg": 1, "ybeg": 1, "xend": 2, "yend": 2}],
                                       0, 18, [0], ["FF"]) == [("FF", 1, [(1.0, 1.0, 1.0, 0), (2.0, 1.5, 1.5, 0), (3.0, 2.0, 2.0, 0)])])
            raw = open(os.path.join(top, ffn[0]), "rb").read()
            check("extract (rms): FITS strings of 8 characters at least (XTENSION = 'IMAGE   ')", b"XTENSION= 'IMAGE   '" in raw)
            old_max = download.RMS_READ_MAX
            download.RMS_READ_MAX = 5 * w * h * 2
            try:
                code, _, body = get(base, "/api/extract?d=gem26-a&s=12&a=0&b=18&fmt=rms&check=1")
                check("extract (rms): what it reads is bounded too (said before)", code == 400 and b"at most" in body, (code, body))
            finally:
                download.RMS_READ_MAX = old_max
            check("extract (rms): its weight is told before", J("/api/extract?d=gem26-a&s=12&a=0&b=18&fmt=rms&check=1")["bytes"] == download.rms_bytes(w, h, 19)
                  == os.path.getsize(os.path.join(top, ffn[0])))
        code, _, body = get(base, "/api/extract?d=gem26-a&s=12&a=15&b=900")
        check("an extract past the end stops at the last frame", code == 200 and "gem26-a_12_15-18.zip" in _.get("Content-Disposition", ""))
        for what, path, want in [("not public", "/api/extract?d=cam-b&s=12&a=0&b=3", 404), ("unknown session", "/api/extract?d=gem26-a&s=99&a=0&b=3", 404),
                                 ("empty range", "/api/extract?d=gem26-a&s=12&a=5&b=2", 400), ("bad format", "/api/extract?d=gem26-a&s=12&a=0&b=3&fmt=tar", 400),
                                 ("not a number", "/api/extract?d=gem26-a&s=12&a=x&b=3", 400), ("huge number", "/api/extract?d=gem26-a&s=12&a=0&b=" + "9" * 30, 400)]:
            check("extract refused: " + what, get(base, path)[0] == want, get(base, path)[:2])
        S = web.Handler.settings.values   # the settings of the catalog (settings.toml), set here without the file
        S["downloads.extract_max_gb"] = 3 * len(orig[0]) / 1e9
        code, _, body = get(base, "/api/extract?d=gem26-a&s=12&a=0&b=10")
        check("an extract too heavy is refused, with its weight (413): the limit of the settings", code == 413 and b"GB" in body, (code, body))
        del S["downloads.extract_max_gb"]
        download.EXTRACT_LIMIT.seen.clear()
        S["downloads.extracts_per_10min"] = 2
        codes = [get(base, "/api/extract?d=gem26-a&s=12&a=0&b=1")[0] for _ in range(3)]
        check("extracts are limited per address (429), as many as the settings say", codes == [200, 200, 429], codes)
        check("asking what an extract weighs is not counted", get(base, "/api/extract?d=gem26-a&s=12&a=0&b=1&check=1")[0] == 200)
        del S["downloads.extracts_per_10min"]
        download.EXTRACT_LIMIT.seen.clear()
        # the daily limit of an address: what was sent today counts, a request beyond what is left is refused
        Q = web.Handler.quota
        qa = J("/api/quota")
        check("the page is told what this address downloaded today and may still", qa["downloads"]["used"] > 0
              and qa["downloads"]["limit"] == 20 * 10 ** 9 and qa["signed"] is False and qa["resets_utc"].endswith("T00:00:00Z"), qa)
        used = qa["downloads"]["used"]
        S["downloads.visitor_daily_gb"] = (used + len(orig[0]) * 1.5) / 1e9
        ck = J("/api/extract?d=gem26-a&s=12&a=0&b=3&check=1")
        check("what an extract would weigh says it is beyond what is left today", ck["over_daily"] is True and ck["daily_left"] < 2 * len(orig[0]), ck)
        code, hdr, body = get(base, "/api/extract?d=gem26-a&s=12&a=0&b=3")
        check("an extract beyond what is left today: 429 until 00:00 UTC, said", code == 429 and b"daily limit" in body
              and 0 < int(hdr.get("Retry-After", 0)) <= 86401, (code, body))
        segname = next(x["url"] for x in J("/api/manifest?d=gem26-a&s=12&fmt=json")["files"] if re.search(r"\.binz?$", x["url"])).split("/f/")[1]
        code, _, _ = get(base, "/f/" + segname)
        check("a file beyond what is left today: 429", code == 429, code)
        S["downloads.visitor_daily_gb"] = 0
        check("0 in the settings: no daily limit", get(base, "/f/" + segname)[0] == 200 and J("/api/quota")["downloads"]["limit"] is None)
        del S["downloads.visitor_daily_gb"]
        Q.counts["bytes"].clear()

        from meteorlink.recording import video
        if video.available():
            ck = J("/api/video.mp4?d=gem26-a&s=12&a=2&b=12&check=1")
            check("video: what it would be, told before", ck["frames"] == 11 and ck["width"] == w & ~1 and ck["codec"] in ("H.264", "MPEG-4"), ck)
            JH = {"Content-Type": "application/json"}

            def job(**o):   # a video asked, followed until made (or not), then its file
                code, _, body = get(base, "/api/video/job", "POST", json.dumps(dict({"d": "gem26-a", "s": "12"}, **o)).encode(), JH)
                if code != 200:
                    return code, json.loads(body), None
                jj = json.loads(body)["job"]
                for _ in range(200):
                    st = J("/api/video/job?id=" + jj["id"])["job"]
                    if st["state"] not in ("waiting", "making"):
                        break
                    time.sleep(0.05)
                return code, st, (get(base, "/api/video/file?id=" + jj["id"]) if st["state"] == "done" else None)

            check("video: the queue told before asking (free: it starts at once)", ck["queue"]["start_now"] is True and ck["queue"]["daily"] == 10
                  and ck["queue"]["mine"] == [], ck.get("queue"))
            code, st, got = job(a=2, b=12, gain=1, stretch="sqrt", speed=0.5)
            check("video: asked, made in the queue, then an MP4 as an attachment", code == 200 and st["state"] == "done" and got and got[0] == 200
                  and got[2][4:8] == b"ftyp" and got[1].get("Content-Type") == "video/mp4" and "gem26-a_12_3-13.mp4" in got[1].get("Content-Disposition", ""), (code, st))
            plain = got[2] if got else b""
            code, st, got = job(a=0, b=5, x=0, y=0, w=min(w, 64), h=min(h, 48))
            check("video: a part of the image", code == 200 and got and got[2][4:8] == b"ftyp", (code, st))
            code, st, got = job(a=2, b=12, gain=1, stretch="sqrt", speed=0.5, ov="gt,fmdt,time")
            check("video: with the labels, the detections and the time drawn over the frames (another file)", code == 200 and got and got[2][4:8] == b"ftyp"
                  and got[2] != plain, (code, st))
            code, hdr, body = get(base, "/api/replay/video.json?d=gem26-a&s=12&a=2&b=12&speed=0.5&scale=2&ov=gt")
            vj = json.loads(body) if code == 200 else {}
            check("video: what is known of its frames, a file of the same name", code == 200 and "gem26-a_12_3-13.json" in hdr.get("Content-Disposition", "")
                  and vj["file"] == "gem26-a_12_3-13.mp4" and vj["video"]["scale"] == 2 and vj["video"]["drawn"] == ["gt"] and len(vj["utc"]) == 11
                  and tmp not in body.decode() and "author" not in body.decode() and "position" not in vj, (code, body[:300]))
            check("... nothing for a session that is not public, a place is never told", get(base, "/api/replay/video.json?d=cam-b&s=12&a=0&b=3")[0] == 404
                  and "position" not in json.loads(get(base, "/api/replay/video.json?d=gem26-a&s=12&a=2&b=12&place=1")[2]))
            check("video refused: an overlay unknown (400)", job(a=0, b=3, ov="gt,secret")[0] == 400)
            S = web.Handler.settings.values
            S["videos.per_visitor"] = 1
            jid = json.loads(get(base, "/api/video/job", "POST", json.dumps({"d": "gem26-a", "s": "12", "a": 0, "b": 3}).encode(), JH)[2])["job"]["id"]
            for _ in range(200):
                if J("/api/video/job?id=" + jid)["job"]["state"] == "done":
                    break
                time.sleep(0.05)
            code, _, b2 = get(base, "/api/video/job", "POST", json.dumps({"d": "gem26-a", "s": "12", "a": 0, "b": 3}).encode(), JH)
            check("video: one asked and not downloaded yet per address: the next refused until it is (429)", code == 429 and b"download" in b2, (code, b2[:90]))
            check("video: a video of another visitor is not theirs (404)", get(base, "/api/video/file?id=" + jid, headers={"X-Real-IP": "192.0.2.77"})[0] == 404)
            check("video: cancelled (or taken), the next may be asked", get(base, "/api/video/job/cancel", "POST", json.dumps({"id": jid}).encode(), JH)[0] == 200
                  and job(a=0, b=3)[0] == 200)
            S["videos.visitor_daily"] = 1
            check("video: the videos of a day are counted (429 beyond)", job(a=0, b=3)[0] == 429)
            del S["videos.visitor_daily"], S["videos.per_visitor"]
            S["videos.max_frames"] = 25
            check("video: no more frames than the settings say (400)", job(a=0, b=40)[0] == 400)
            del S["videos.max_frames"]
            Q.counts["videos"].clear()
            check("video: GET without check says to ask it (400)", get(base, "/api/video.mp4?d=gem26-a&s=12&a=0&b=3")[0] == 400)
            for what, path, want in [("not public", "/api/video.mp4?d=cam-b&s=12&a=0&b=3", 404), ("a curve unknown", "/api/video.mp4?d=gem26-a&s=12&a=0&b=3&stretch=x", 400),
                                     ("a crop outside", "/api/video.mp4?d=gem26-a&s=12&a=0&b=3&x=%d&y=0&w=64&h=48" % w, 400), ("empty range", "/api/video.mp4?d=gem26-a&s=12&a=5&b=2", 400),
                                     ("huge number", "/api/video.mp4?d=gem26-a&s=12&a=0&b=" + "9" * 30, 400)]:
                check("video refused: " + what, get(base, path)[0] == want, get(base, path)[:2])
            log = open(os.path.join(cat, "logs", "downloads.jsonl")).read()
            vlog = [json.loads(x) for x in log.splitlines() if '"what":"video"' in x]
            check("a video is logged with the downloads, with its dataset, its session and its frames",
                  vlog and all(x.get("dataset") == "gem26-a" and x.get("session") == "12" and isinstance(x.get("first"), int) and x["last"] >= x["first"] for x in vlog), vlog[:2])
        keep = video.available
        video.available = lambda: None
        check("no ffmpeg: no video (404), and the page is told", get(base, "/api/video.mp4?d=gem26-a&s=12&a=0&b=3&check=1")[0] == 404
              and J("/api/catalog").get("video") is None)
        video.available = keep

        m = J("/api/manifest?d=gem26-a&s=12&fmt=json")
        files = m["files"]
        check("manifest of a session: its segments, their times and its session file, at addresses by ids", len(files) >= 8
              and all(f["url"].startswith(base + "/f/gem26-a/12/") for f in files) and files[0]["path"].startswith("gem26-a/12/session_"), files[:3])
        good = True
        for f in files:
            code, hdr, body = get(base, f["url"][len(base):])
            src = os.path.join(data, "2026_gem/ground/cam_a/12", f["url"].rsplit("/", 1)[1])
            good = good and code == 200 and (f["bytes"] is None or (len(body) == f["bytes"] and body == open(src, "rb").read()))
        check("every file of the manifest is served, as it is on the disk", good)
        txt = get(base, "/api/manifest?d=gem26-a")[2].decode().split()
        check("manifest of a dataset: every session, one address per line (wget -i)", any("/f/gem26-a/13/" in x for x in txt) and any("/f/gem26-a/12/" in x for x in txt))
        cfg = get(base, "/api/manifest?d=gem26-a&s=12&fmt=curl")[2].decode()
        check("manifest for curl -K: the folders made, resumed, one url and its output per file", "create-dirs" in cfg and 'continue-at = "-"' in cfg
              and cfg.count("url = ") == len(m["files"]) and 'output = "gem26-a/12/' in cfg, cfg[:300])
        if shutil.which("curl"):   # the command the page gives, for real: curl -s manifest | curl -K -
            into = os.path.join(tmp, "curl_dl")
            os.makedirs(into)
            for _ in range(2):   # twice: the second run resumes, and changes nothing
                p1 = subprocess.run(["curl", "-s", base + "/api/manifest?d=gem26-a&s=12&fmt=curl"], capture_output=True, timeout=60)
                p2 = subprocess.run(["curl", "-s", "-K", "-"], input=p1.stdout, cwd=into, capture_output=True, timeout=120)
            # each file as the site serves it (a file the tests changed on the disk meanwhile is served as it is now)
            got = all(open(os.path.join(into, f["path"]), "rb").read() == get(base, f["url"][len(base):])[2] for f in m["files"])
            check("curl -K with it fetches every file into <dataset>/<session>/, run again it resumes without error", p2.returncode == 0 and got
                  and len(os.listdir(os.path.join(into, "gem26-a", "12"))) == len(m["files"]),
                  (p2.returncode, p2.stderr[:300], got, sorted(os.listdir(os.path.join(into, "gem26-a", "12"))) if os.path.isdir(os.path.join(into, "gem26-a", "12")) else "none", [f["path"] for f in m["files"]]))
        check("manifest of what is not public: 404", get(base, "/api/manifest?d=cam-b")[0] == 404 and get(base, "/api/manifest?d=gem26-a&s=99")[0] == 404)
        check("no manifest holds a path of the server", tmp not in json.dumps(m) and "2026_gem" not in json.dumps(m))
        seg = next(f for f in files if f["url"].endswith(".bin"))
        u, raw = seg["url"][len(base):], open(os.path.join(data, "2026_gem/ground/cam_a/12", seg["url"].rsplit("/", 1)[1]), "rb").read()
        code, hdr, body = get(base, u, headers={"Range": "bytes=10-19"})
        check("a range of a file: 206 and those bytes (a download resumes)", code == 206 and body == raw[10:20]
              and hdr.get("Content-Range") == "bytes 10-19/%d" % len(raw), (code, hdr.get("Content-Range")))
        code, hdr, body = get(base, u, headers={"Range": "bytes=-5"})
        check("the last bytes of a file", code == 206 and body == raw[-5:])
        code, hdr, body = get(base, u, headers={"Range": "bytes=%d-" % (len(raw) + 5)})
        check("a range past the end: 416", code == 416)
        for bad in ("bytes=5-3", "bytes=-", "bytes=0-1,4-5", "lines=1-2"):
            code, hdr, body = get(base, u, headers={"Range": bad})
            check("a range this server does not read (%s): ignored, the whole file" % bad, code == 200 and body == raw)
        code, hdr, body = get(base, u, headers={"Range": "bytes=-0"})
        check("the last 0 bytes: 416", code == 416)
        code, hdr, body = get(base, u, headers={"Range": "bytes=10-19", "If-Range": '"other"'})
        check("a range of a file that changed since: the whole file", code == 200 and body == raw)
        for what, path in [("the ground truth file", "/f/gem26-a/12/ground_truth.json"), ("a file of the data", "/f/gem26-a/12/..%2F..%2F..%2Fsecret.txt"),
                           ("a made-up segment", "/f/gem26-a/12/seg_20000101_000000.000000.bin"), ("a session that is not public", "/f/cam-b/12/" + u.rsplit("/", 1)[1]),
                           ("a former session file of another session", "/f/gem26-a/99/" + u.rsplit("/", 1)[1]), ("no file", "/f/gem26-a/12/")]:
            check("404: " + what, get(base, path)[0] == 404, path)
        code, hdr, body = get(base, "/api/detections.csv?d=gem26-a&s=12")
        check("FMDT detections as CSV, to download", code == 200 and body.startswith(b"type,track,first_frame") and "attachment" in hdr.get("Content-Disposition", ""))
        code, hdr, body = get(base, "/api/ground_truth.json?d=gem26-a&s=12")
        j = json.loads(body) if code == 200 else {}
        check("the published ground truth as JSON, to download, without the names of the annotators", code == 200 and len(j["labels"]) == 1
              and "author" not in j["labels"][0] and "meteor" in j["classes"], j)
        check("small files of what is not public: 404", get(base, "/api/detections.csv?d=cam-b&s=12")[0] == 404 and get(base, "/api/ground_truth.json?d=cam-b&s=12")[0] == 404)
        log = [json.loads(x) for x in open(os.path.join(cat, "logs", "downloads.jsonl"))]
        check("the downloads are written in the log of the catalog, without the address of the visitor",
              any(x["what"] == "extract" for x in log) and any(x["what"] == "file" for x in log) and "127.0.0.1" not in json.dumps(log), log[:2])
        srv.shutdown()
    finally:
        chmod_tree(data, True)
    check("the downloads wrote nothing in the data", fingerprint(data) == before)


def test_session_files(tmp):
    print("the description of a night given away")
    from meteorlink.catalog import download
    from meteorlink.recording import extract
    two = os.path.join(tmp, "two_starts")   # a night with two starts of the acquisition, Mono12p then Mono8
    os.makedirs(two)
    for name, fmt, fb in (("session_20261213_200000.000000.json", "Mono12p", 4608), ("session_20261213_210000.000000.json", "Mono8", 3072)):
        with open(os.path.join(two, name), "w") as f:
            json.dump({"width": 64, "height": 48, "pixel_format": fmt, "frame_bytes": fb, "hostname": "secret-host", "exposure_us": "1000 us"}, f)
    first, second = extract.session_for(two, 1797192000.0 + 60), extract.session_for(two, 1797192000.0 + 3600 + 60)
    check("a segment is described by the session file written before it (as the reader does)",
          first.endswith("200000.000000.json") and second.endswith("210000.000000.json"), (first, second))
    check("a session file given away keeps the image and the camera only, each value checked",
          download.session_json(second) == {"width": "64", "height": "48", "pixel_format": "Mono8", "frame_bytes": "3072"}, download.session_json(second))
    check("every start of the acquisition is served", [n for n, _ in download.files(two)] == sorted(os.listdir(two)))
    with open(os.path.join(two, "session_20261213_220000.000000.json"), "w") as f:   # a restart that wrote a damaged file
        f.write("[]")
    check("a session file the reader does not take describes nothing, and breaks nothing",
          extract.session_for(two, 1797192000.0 + 7200 + 60).endswith("210000.000000.json") and len(download.files(two)) == 2)
    check("the time of a frame is rounded to the microsecond before its name", extract.utc_name(1797192000.9999997) == "20261213_200001.000000")
    w8 = bytes(range(6)) * 2   # a Mono8 frame of 4 x 3
    rows = extract.fits_frame(w8, 4, 3, "Mono8")
    import array as _array
    v = _array.array("h", rows)
    if sys.byteorder == "little":
        v.byteswap()
    check("a Mono8 frame as FITS: one 16-bit value a pixel, bottom row first", list(v) == list(w8[8:12]) + list(w8[4:8]) + list(w8[0:4]), list(v))
    cards = extract.fits_header(4, 3, 1, [extract.fits_card("EXPTIME", 5e-05), extract.fits_card("COMMENT", comment="x" * 90),
                                           extract.fits_card("LICENSE", "a" * 67 + "'")])
    check("a FITS header: one block, a real with a point and E, a comment of 72 characters, quotes never cut",
          len(cards) == 2880 and b"5.000000000E-05" in cards and cards.count(b"x") == 72 and cards[7 * 80:8 * 80] == b"COMMENT " + b"x" * 72
          and cards[8 * 80:9 * 80].count(b"'") % 2 == 0, cards[6 * 80:9 * 80])


def test_admin(tmp, data, cat):
    print("administration: descriptions, requests of computation, audit log")
    from meteorlink.catalog import tomledit, web
    t = '# the description\ntitle = "Old"  \nsummary = """two\nlines"""\n\n[sensor]\nmodel = "x"\n'
    check("tomledit: a key changed, the rest as written", tomledit.set_key(t, "title", 'New "one"') == t.replace('title = "Old"  ', 'title = "New \\"one\\""'))
    check("tomledit: a multi-line value replaced whole", tomledit.set_key(t, "summary", "one") == t.replace('summary = """two\nlines"""', 'summary = "one"'))
    check("tomledit: a missing key added before the tables", tomledit.set_key(t, "doi", "10.1/x").split("\n")[4] == 'doi = "10.1/x"', tomledit.set_key(t, "doi", "10.1/x"))
    check("tomledit: a key removed", "summary" not in tomledit.set_key(t, "summary", None) and "[sensor]" in tomledit.set_key(t, "summary", None))
    check("tomledit: a key of a table is not a top-level key", 'model = "x"' in tomledit.set_key(t, "model", "y") and tomledit.set_key(t, "model", "y").count("model") == 2)
    before = fingerprint(data)
    chmod_tree(data, False)
    try:
        subprocess.run([sys.executable, "-B", os.path.join(ROOT, "catalog.py"), "index", cat], capture_output=True, text=True)
        web.prepare(cat)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        A = {"X-Catalog-Role": "admin"}
        AJ = dict(A, **{"Content-Type": "application/json"})
        body = json.dumps({"d": "gem26-a", "field": "title", "value": "x"}).encode()
        check("without --dev-roles: no admin page, no admin route", get(base, "/admin")[0] == 404 and get(base, "/api/admin", headers=A)[0] == 404
              and get(base, "/api/admin/dataset", "POST", body, AJ)[0] == 405)
        srv.shutdown()

        web.prepare(cat, dev_roles=True)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        J = lambda p, h=A: json.loads(get(base, p, headers=h)[2])
        P = lambda p, o, h=AJ: get(base, p, "POST", json.dumps(o).encode(), h)
        check("the admin page exists with the development roles", get(base, "/admin")[0] == 200)
        check("a visitor gets no admin data (404) and cannot write (403)", get(base, "/api/admin")[0] == 404
              and P("/api/admin/dataset", {"d": "gem26-a", "field": "title", "value": "x"}, {"Content-Type": "application/json"})[0] == 403)
        a = J("/api/admin")
        check("admin data: datasets with their fields, the FMDT bounds, the queue", any(d["id"] == "gem26-a" for d in a["datasets"])
              and len(a["fmdt"]) == 4 and a["requests"] == [] and "title" in a["fields"], a)
        # a version declared from the page (admin): the block catalog.py check suggests, at the end of the file
        ds_all = [J("/api/dataset?id=" + x["id"]) for x in a["datasets"]]
        free = [x for x in ds_all if x.get("fingerprint") and not x.get("version_now")]
        if free:
            dv = free[0]
            vpath = os.path.join(cat, "datasets", dv["id"] + ".toml")
            vtext = open(vpath, encoding="utf-8").read()
            n0 = len(dv.get("versions") or [])
            V = lambda o, h=AJ: P("/api/admin/version", dict({"d": dv["id"]}, **o), h)
            check("version: a validator may not declare one (403)", V({"note": "x"}, dict(AJ, **{"X-Catalog-Role": "validator"}))[0] == 403)
            check("version: not when the recordings are not those shown (400)", V({"note": "x", "fingerprint": "sha256:" + "0" * 64})[0] == 400)
            check("version: a note on two lines is refused (400)", V({"note": "a\u0007b"})[0] == 400)
            code, _, b = V({"note": 'First "release"', "fingerprint": dv["fingerprint"]})
            got = J("/api/dataset?id=" + dv["id"])
            new_text = open(vpath, encoding="utf-8").read()
            check("version: declared, the file the old one with the block added, the page shows it served now",
                  code == 200 and json.loads(b)["version"]["version"] == n0 + 1 and new_text.startswith(vtext) and "[[versions]]" in new_text[len(vtext):]
                  and got["version_now"] == n0 + 1 and got["versions"][-1]["note"] == 'First "release"', (code, b[:200], got.get("version_now")))
            r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "catalog.py"), "check", cat], capture_output=True, text=True)
            check("version: catalog.py check reads it back as the version served", r.returncode == 0 and ("%s: " % dv["id"]) in r.stdout
                  and ("= version %d" % (n0 + 1)) in r.stdout.split("%s: " % dv["id"], 1)[1].split("\n", 1)[0], r.stdout[-600:] + r.stderr[-300:])
            check("version: not twice for the same recordings (400)", V({"note": "again"})[0] == 400)
            check("version: in the audit log", J("/api/admin")["audit"][0]["action"] == "dataset.version")
            with open(vpath, "w", encoding="utf-8") as f:   # as it was, for the tests after
                f.write(vtext)
            subprocess.run([sys.executable, "-B", os.path.join(ROOT, "catalog.py"), "index", cat], capture_output=True, text=True)
            web.Handler.catalog.load()
        else:
            check("version: a dataset whose fingerprint is known and not a version, for the test", False, [(x["id"], x.get("fingerprint"), x.get("version_now")) for x in ds_all])
        path = os.path.join(cat, "datasets", "gem26-a.toml")
        with open(path, "a") as f:
            f.write("# a comment the admin page must keep\n")
        text0 = open(path).read()
        code, _, b = P("/api/admin/dataset", {"d": "gem26-a", "field": "title", "value": "Camera A, renamed"})
        text1 = open(path).read()
        check("a field changed: 200, the file holds it, the comment and the other lines are kept", code == 200 and 'title = "Camera A, renamed"' in text1
              and "# a comment the admin page must keep" in text1 and len(text1.split("\n")) == len(text0.split("\n")), (code, b, text1))
        check("the site shows it at once (the index too)", J("/api/dataset?id=gem26-a", {})["title"] == "Camera A, renamed")
        code, _, b = P("/api/admin/dataset", {"d": "gem26-a", "field": "summary", "value": "Line one\nline two"})
        check("a summary over two lines", code == 200 and J("/api/dataset?id=gem26-a", {})["summary"] == "Line one\nline two", b)
        code, _, b = P("/api/admin/dataset", {"d": "gem26-a", "field": "doi", "value": ""})
        check("an optional field emptied is removed from the file", code == 200 and "\ndoi =" not in open(path).read() and "doi" not in J("/api/dataset?id=gem26-a", {}), b)
        code, _, b = P("/api/admin/dataset", {"d": "gem26-a", "field": "owners", "value": "Doe, Jane\n\n John  Smith \nDoe, Jane"})
        check("the owners, a name a line: a list in the file and on the page", code == 200 and 'owners = ["Doe, Jane", "John Smith"]\n' in open(path).read()
              and J("/api/dataset?id=gem26-a", {})["owners"] == ["Doe, Jane", "John Smith"], b)
        code, _, b = P("/api/admin/dataset", {"d": "gem26-a", "field": "owners", "value": ""})
        check("... and emptied", code == 200 and "owners" not in open(path).read() and "owners" not in J("/api/dataset?id=gem26-a", {}), b)
        for what, o in [("an empty title", {"d": "gem26-a", "field": "title", "value": "  "}), ("a DOI that is not one", {"d": "gem26-a", "field": "doi", "value": "https://x"}),
                        ("a field of the recordings (path)", {"d": "gem26-a", "field": "path", "value": "/etc"}), ("the sessions", {"d": "gem26-a", "field": "sessions", "value": "x"}),
                        ("a title over two lines", {"d": "gem26-a", "field": "title", "value": "a\nb"}), ("not text", {"d": "gem26-a", "field": "title", "value": 3}),
                        ("a control character", {"d": "gem26-a", "field": "owners", "value": "a\x01"}), ("too long", {"d": "gem26-a", "field": "license", "value": "x" * 101})]:
            check("refused (400): " + what, P("/api/admin/dataset", o)[0] == 400)
        check("a dataset that is not public cannot be changed (404)", P("/api/admin/dataset", {"d": "cam-b", "field": "title", "value": "x"})[0] == 404)
        check("a request from another site is refused", P("/api/admin/dataset", {"d": "gem26-a", "field": "title", "value": "x"}, dict(AJ, Origin="http://evil.example"))[0] == 403)
        good = {"hyst_lo": 12, "hyst_hi": 22, "knn_d": 40, "trk_ddev": 7}
        code, _, b = P("/api/admin/request", {"d": "gem26-a", "session": "12", "fmdt": good, "note": "lower thresholds"})
        r = json.loads(b).get("request", {}) if code == 200 else {}
        check("a request of computation is put in the queue, its settings checked", code == 200 and r["state"] == "waiting"
              and r["options"] == "--ccl-hyst-lo 12 --ccl-hyst-hi 22 --knn-d 40 --trk-ddev 7" and os.path.isfile(os.path.join(cat, "requests", r["id"] + ".json")), b)
        for what, o in [("hyst_lo above hyst_hi", dict(good, hyst_lo=30)), ("out of bounds", dict(good, knn_d=5000)), ("not a number", dict(good, trk_ddev="1; rm -rf /")),
                        ("a setting missing", {"hyst_lo": 1})]:
            check("request refused (400): " + what, P("/api/admin/request", {"d": "gem26-a", "session": "12", "fmdt": o})[0] == 400)
        check("request refused: a session that does not exist", P("/api/admin/request", {"d": "gem26-a", "session": "../12", "fmdt": good})[0] == 400)
        code, _, b = P("/api/admin/request/cancel", {"id": r.get("id")})
        check("a waiting request is cancelled", code == 200 and json.loads(b)["request"]["state"] == "cancelled")
        check("a cancelled request is not cancelled again", P("/api/admin/request/cancel", {"id": r.get("id")})[0] == 400)
        check("cancel: a bad id is refused", P("/api/admin/request/cancel", {"id": "../../x"})[0] == 400 and P("/api/admin/request/cancel", {"id": "r20260101T000000Z-00000000"})[0] == 404)
        rd = os.path.join(cat, "runs", r["id"])   # what a run of the runner leaves (runner.py), shown to the admin
        os.makedirs(rd)
        with open(os.path.join(rd, "tracks.txt"), "w") as f:
            f.write("   1 ||  3 | 1.0 | 2.0 ||  8 | 9.0 | 9.0 ||  meteor\n")
        os.symlink(os.path.join(cat, "catalog.toml"), os.path.join(rd, "run.json"))   # a link: never served
        q = next(x for x in J("/api/admin")["requests"] if x["id"] == r["id"])
        check("the queue lists the files of a run, never a link", list(q["files"]) == ["tracks.txt"], q.get("files"))
        code, hd, b = get(base, "/api/admin/run?id=%s&f=tracks.txt" % r["id"], headers=A)
        check("an admin reads a file of a run, as an attachment", code == 200 and b.startswith(b"   1 ||") and "attachment" in hd.get("Content-Disposition", ""), (code, hd))
        check("a file of a run: not for a visitor, not a link, not another name", get(base, "/api/admin/run?id=%s&f=tracks.txt" % r["id"])[0] == 404
              and get(base, "/api/admin/run?id=%s&f=run.json" % r["id"], headers=A)[0] == 404
              and get(base, "/api/admin/run?id=%s&f=../catalog.toml" % r["id"], headers=A)[0] == 404
              and get(base, "/api/admin/run?id=../x&f=tracks.txt", headers=A)[0] == 404)
        # a run that ended well: its tracks in the viewer of an admin, instead of the night's
        code, _, b = P("/api/admin/request", {"d": "gem26-a", "session": "12", "fmdt": good, "note": "for the viewer"})
        r2 = json.loads(b)["request"]
        rd2 = os.path.join(cat, "runs", r2["id"])
        os.makedirs(rd2)
        tt = "   1 ||  3 | 1.0 | 2.0 ||  8 | 9.0 | 9.0 ||  meteor\n   2 ||  0 | 5.0 | 5.0 ||  2 | 6.0 | 5.0 ||    star\n   3 || 99999999 | 0 | 0 || 99999999 | 0 | 0 || meteor\n"
        with open(os.path.join(rd2, "tracks.txt"), "w") as f:
            f.write(tt)
        with open(os.path.join(rd2, "run.json"), "w") as f:
            info12 = J("/api/replay/info?d=gem26-a&s=12")
            json.dump({"request": r2["id"], "dataset": "gem26-a", "session": "12", "fmdt": good, "started_utc": "2026-12-19T00:00:00Z",
                       "frames": info12["total"], "width": info12["w"], "height": info12["h"],
                       "tracks_sha256": hashlib.sha256(tt.encode()).hexdigest()}, f)
        rq = os.path.join(cat, "requests", r2["id"] + ".json")
        with open(rq) as f:
            j = json.load(f)
        j.update(state="done", tracks=2, meteors=1)
        with open(rq, "w") as f:
            json.dump(j, f)
        runs = J("/api/admin/runs?d=gem26-a&s=12")["runs"]
        check("the runs of a session that ended well, for its viewer", [x["id"] for x in runs] == [r2["id"]] and runs[0]["meteors"] == 1, runs)
        check("the runs of a session: not for a visitor", get(base, "/api/admin/runs?d=gem26-a&s=12")[0] == 404 and get(base, "/api/admin/runs?d=gem26-a&s=x", headers=A)[0] == 404)
        code, _, b = get(base, "/api/replay/info?d=gem26-a&s=12&all=1&run=" + r2["id"], headers=A)
        I = json.loads(b) if code == 200 else {}
        check("the viewer of an admin draws the tracks of a run: its frames are the session's, a track beyond them left out",
              code == 200 and I["run"]["id"] == r2["id"] and [(t["tid"], t["gbeg"], t["gend"], t["type"]) for t in I["detected"]] == [(2, 0, 2, "star"), (1, 3, 8, "meteor")]
              and I["detected"][1]["pts"] == [[3, 1.0, 2.0], [8, 9.0, 9.0]], (code, b[:300]))
        code, _, b = get(base, "/api/replay/info?d=gem26-a&s=12&run=" + r2["id"], headers=A)
        check("... the meteors only, unless all are asked", code == 200 and [t["tid"] for t in json.loads(b)["detected"]] == [1])
        check("the tracks of a run: not for a visitor, not of another session, not a bad id", get(base, "/api/replay/info?d=gem26-a&s=12&run=" + r2["id"])[0] == 404
              and get(base, "/api/replay/info?d=gem26-a&s=13&run=" + r2["id"], headers=A)[0] in (404,)
              and get(base, "/api/replay/info?d=gem26-a&s=12&run=../x", headers=A)[0] == 404)
        rj = os.path.join(rd2, "run.json")
        keep_rj = open(rj).read()
        j = json.loads(keep_rj)
        j["frames"] += 1
        with open(rj, "w") as f:
            json.dump(j, f)
        check("a run of a session that changed since (other frames) is not shown", get(base, "/api/replay/info?d=gem26-a&s=12&run=" + r2["id"], headers=A)[0] == 404)
        with open(rj, "w") as f:
            f.write(keep_rj)
        with open(os.path.join(rd2, "tracks.txt"), "a") as f:
            f.write("   4 ||  1 | 1.0 | 1.0 ||  2 | 2.0 | 2.0 ||  meteor\n")
        check("tracks changed since the run are not shown as its tracks", get(base, "/api/replay/info?d=gem26-a&s=12&run=" + r2["id"], headers=A)[0] == 404)
        code, _, b = get(base, "/api/replay/info?d=gem26-a&s=12", headers=A)
        check("without a run, the night's tracks", code == 200 and json.loads(b).get("run") is None)
        log = J("/api/admin")["audit"]
        acts = [x["action"] for x in log]
        check("every action is in the audit log, newest first, with what it changed", acts[:3] == ["request.add", "request.cancel", "request.add"]
              and "dataset.title" in acts and any(x.get("before") == "Camera A" and x.get("after") == "Camera A, renamed" for x in log), acts)
        srv.shutdown()
    finally:
        chmod_tree(data, True)
    check("the administration wrote nothing in the data", fingerprint(data) == before)


def test_roles_settings(tmp, data, cat):
    print("roles of the team, settings of the site, the tables of a description, what a proposal may say")
    from meteorlink.catalog import accounts, admin, proposals, web
    before = fingerprint(data)
    chmod_tree(data, False)
    try:
        subprocess.run([sys.executable, "-B", os.path.join(ROOT, "catalog.py"), "index", cat], capture_output=True, text=True)
        web.prepare(cat, dev_roles=True)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        H = lambda r: {"X-Catalog-Role": r, "Content-Type": "application/json"}
        J = lambda p, r: json.loads(get(base, p, headers=H(r))[2])
        P = lambda p, o, r: get(base, p, "POST", json.dumps(o).encode(), H(r))
        cl = json.loads(get(base, "/api/catalog")[2])
        check("the page is told the roles and what each may do", cl["roles"] == ["visitor", "reader", "annotator", "validator", "admin"]
              and cl["can"]["fmdt"] == "validator" and cl["can"]["admin"] == "admin", cl.get("can"))
        check("an annotator has no administration (404)", get(base, "/api/admin", headers=H("annotator"))[0] == 404)
        v = J("/api/admin", "validator")
        check("a validator: the proposals and the computations, not the settings, the roles nor the audit log",
              "proposals" in v and "requests" in v and "settings" not in v and "audit" not in v and "roles" not in v and v["can"]["fmdt"] is True, sorted(v))
        a = J("/api/admin", "admin")
        check("an admin: also the settings, the roles, the downloads and the audit log", all(k in a for k in ("settings", "roles", "audit", "downloads"))
              and a["roles"]["defaults"]["validator"] == "meteorlink_validator", sorted(a))
        good = {"hyst_lo": 12, "hyst_hi": 22, "knn_d": 40, "trk_ddev": 7}
        code, _, b = P("/api/admin/request", {"d": "gem26-a", "session": "12", "fmdt": good, "note": "by a validator"}, "validator")
        check("a validator may ask FMDT again", code == 200, b)
        check("an annotator may not (403)", P("/api/admin/request", {"d": "gem26-a", "session": "12", "fmdt": good}, "annotator")[0] == 403)
        rid = json.loads(b)["request"]["id"]
        check("... and cancel it", P("/api/admin/request/cancel", {"id": rid}, "validator")[0] == 200)
        # the more settings of FMDT (fmdt_more), and FMDT running seen by every visitor of the session
        code, _, b = P("/api/admin/request", {"d": "gem26-a", "session": "12", "fmdt": good, "more": {"trk_angle": 25, "mrp_s_min": "4"}, "note": "more"}, "validator")
        r = json.loads(b).get("request", {}) if code == 200 else {}
        check("more settings: checked, kept, said in the options", code == 200 and r.get("fmdt_more") == {"trk_angle": "25", "mrp_s_min": "4"}
              and r["options"].endswith("--trk-angle 25 --mrp-s-min 4"), b)
        for what, m in [("not a number", {"trk_angle": "1; x"}), ("out of bounds", {"trk_angle": 500}), ("not an integer", {"mrp_s_min": 2.5}),
                        ("unknown", {"vid_out_path": "/tmp/x"}), ("min above max", {"mrp_s_min": 9, "mrp_s_max": 3}), ("yes / no", {"knn_k": True})]:
            check("more settings refused (400): " + what, P("/api/admin/request", {"d": "gem26-a", "session": "12", "fmdt": good, "more": m}, "validator")[0] == 400)
        # the command the runner would run, before asking; FMDT_EXTRA against the --help of the runner's FMDT
        pv = json.loads(P("/api/admin/fmdt/preview", {"d": "gem26-a", "session": "12", "fmdt": good, "more": {"trk_angle": 25}}, "validator")[2])
        check("preview without a runner yet: the command with the default fixed options, nothing of a runner", pv["runner"] is None
              and pv["command"].startswith(".../fmdt-detect") and "--trk-angle 25" in pv["command"] and pv["command"].index("--trk-angle 25") < pv["command"].index("--trk-angle 10"), pv)
        pv = json.loads(P("/api/admin/fmdt/preview", {"d": "gem26-a", "session": "12", "fmdt": good, "extra": "--knn-s 0.2"}, "validator")[2])
        check("preview: FMDT_EXTRA needs the options of the runner's FMDT", pv["command"] is None and "not known yet" in pv["error"], pv)
        os.makedirs(os.path.join(cat, "runs"), exist_ok=True)
        admin.write_json(os.path.join(cat, "runs"), "runner.json", {"program": "fmdt-detect-opt-no-fail", "tag": "v1.0.0", "since_tag": 365, "commit": "0dd90916",
                                                                    "options": {"--knn-s": True, "--trk-all": False, "--vid-out-path": True}, "opts": ["--trk-all"],
                                                                    "seen_utc": admin._now()})
        pv = json.loads(P("/api/admin/fmdt/preview", {"d": "gem26-a", "session": "12", "fmdt": good, "extra": "--knn-s 0.2", "live_tracks": True}, "validator")[2])
        check("preview with the runner: its program, FMDT_EXTRA, --log-path for live tracks, its fixed options",
              pv["command"] == ".../fmdt-detect-opt-no-fail --vid-in-dec RAW-STREAM --vid-in-path 'runs/<request>/.frames' --ccl-hyst-lo 12 --ccl-hyst-hi 22 --knn-d 40 "
              "--trk-ddev 7 --knn-s 0.2 --log-path 'runs/<request>/.live' --trk-all" and pv["runner"]["commit"] == "0dd90916", pv)
        pv = json.loads(P("/api/admin/fmdt/preview", {"d": "gem26-a", "session": "12", "fmdt": good, "extra": "--vid-out-path x"}, "validator")[2])
        check("preview: an option that writes files is refused, said", pv["command"] is None and "files" in pv["error"], pv)
        check("preview and the panel: not for an annotator", P("/api/admin/fmdt/preview", {"d": "gem26-a", "session": "12", "fmdt": good}, "annotator")[0] == 403
              and get(base, "/api/admin/fmdt?d=gem26-a&s=12", headers=H("annotator"))[0] == 404)
        fp = J("/api/admin/fmdt?d=gem26-a&s=12", "validator")
        check("the FMDT panel: the settings, the requests of the session, the runner", len(fp["fmdt"]) == 4 and fp["runner"]["tag"] == "v1.0.0"
              and any(x.get("fmdt_more") == {"trk_angle": "25", "mrp_s_min": "4"} for x in fp["requests"]) and "who" not in fp["requests"][0], fp)
        os.remove(os.path.join(cat, "runs", "runner.json"))
        lv = json.loads(get(base, "/api/run/live?d=gem26-a&s=12")[2])
        check("a visitor sees the requests waiting for the session, nothing running yet", lv == {"running": None, "waiting": 1}, lv)
        rq = os.path.join(cat, "requests", r["id"] + ".json")
        with open(rq) as f:
            j = json.load(f)
        j.update(state="running", progress=12.5, started_utc="2026-12-19T00:00:00Z")
        with open(rq, "w") as f:
            json.dump(j, f)
        os.makedirs(os.path.join(cat, "runs", r["id"]))
        admin.write_json(os.path.join(cat, "runs", r["id"]), "live.json", {"frame": 9, "sent": 11, "total": 40, "meteors": 1, "tracks": [
            {"id": 1, "type": "meteor", "fbeg": 3, "fend": 8, "xbeg": 1, "ybeg": 2, "xend": 9, "yend": 9, "secret": "x"}]})
        time.sleep(1.1)   # the queue is read at most once a second
        lv = json.loads(get(base, "/api/run/live?d=gem26-a&s=12")[2])
        run = lv.get("running") or {}
        check("FMDT running: every visitor sees how far, the settings and the tracks so far, not who asked",
              run.get("frame") == 9 and run.get("total") == 40 and run.get("progress") == 12.5 and run.get("fmdt_more") == {"trk_angle": "25", "mrp_s_min": "4"}
              and run["tracks"] == [{"id": 1, "type": "meteor", "fbeg": 3, "fend": 8, "xbeg": 1, "ybeg": 2, "xend": 9, "yend": 9}] and "who" not in run and "note" not in run, lv)
        check("live: another session is quiet, an unknown one 404", json.loads(get(base, "/api/run/live?d=gem26-a&s=13")[2])["running"] is None
              if get(base, "/api/run/live?d=gem26-a&s=13")[0] == 200 else True)
        check("live: an unknown session (404)", get(base, "/api/run/live?d=gem26-a&s=zz")[0] == 404 and get(base, "/api/run/live?d=nope&s=12")[0] == 404)
        j.update(state="failed", error="test")
        with open(rq, "w") as f:
            json.dump(j, f)
        shutil.rmtree(os.path.join(cat, "runs", r["id"]))
        check("a validator may not change the settings nor the roles (403)", P("/api/admin/settings", {"key": "proposals.visitor_daily", "value": 3}, "validator")[0] == 403
              and P("/api/admin/roles", {"role": "admin", "users": ["x"], "groups": []}, "validator")[0] == 403)
        code, _, b = P("/api/admin/settings", {"key": "proposals.visitor_daily", "value": 4}, "admin")
        check("an admin changes a setting: used at once; with --dev-roles in settings.dev.toml, never in the settings.toml of a real site",
              code == 200 and web.Handler.settings.get("proposals.visitor_daily") == 4 and not os.path.exists(os.path.join(cat, "settings.toml"))
              and "visitor_daily = 4" in open(os.path.join(cat, "settings.dev.toml")).read(), b)
        check("a setting out of its bounds or not a number is refused (400)", P("/api/admin/settings", {"key": "proposals.max_objects", "value": 10001}, "admin")[0] == 400
              and P("/api/admin/settings", {"key": "proposals.max_objects", "value": True}, "admin")[0] == 400
              and P("/api/admin/settings", {"key": "data_roots", "value": 1}, "admin")[0] == 400)
        check("back to its default (null): the key goes", P("/api/admin/settings", {"key": "proposals.visitor_daily", "value": None}, "admin")[0] == 200
              and web.Handler.settings.get("proposals.visitor_daily") == 10)
        with open(os.path.join(cat, "settings.dev.toml"), "a") as f:
            f.write("[downloads]\nvisitor_daily_gb = 'lots'\n")
        web.Handler.settings.reload(force=True)
        ls = web.Handler.settings.listing()
        check("a value written by hand that is not valid: its default holds, and the page says why",
              web.Handler.settings.get("downloads.visitor_daily_gb") == 20.0 and any("visitor_daily_gb" in k for k in ls["errors"]), ls["errors"])
        os.remove(os.path.join(cat, "settings.dev.toml"))
        web.Handler.settings.reload(force=True)
        code, _, b = P("/api/admin/roles", {"role": "validator", "users": ["ada"], "groups": ["meteorlink_validator"]}, "admin")
        rp = os.path.join(cat, "roles.dev.toml")
        check("an admin gives a role to logins and groups: with --dev-roles in roles.dev.toml (never the roles.toml a real site takes), read back",
              code == 200 and accounts.read_roles(rp)[0].get("validator") == {"users": ["ada"], "groups": ["meteorlink_validator"]}
              and not os.path.exists(os.path.join(cat, "roles.toml")), b)
        check("a name that is not a login is refused (400)", P("/api/admin/roles", {"role": "admin", "users": ["a b"], "groups": []}, "admin")[0] == 400
              and P("/api/admin/roles", {"role": "reader", "users": ["x"], "groups": []}, "admin")[0] == 400)
        acts = [x["action"] for x in J("/api/admin", "admin")["audit"]][:2]
        check("both in the audit log", acts == ["roles", "settings"], acts)
        # the tables of a description and its event and campaign
        path = os.path.join(cat, "datasets", "gem26-a.toml")
        dv = J("/api/dataset?id=gem26-a", "validator")
        tk = dv.get("table_keys") or {}
        check("the page is offered the usual keys of each table, valid keys (latitude, longitude for the map)",
              set(tk) == set(admin.TABLES) and {"latitude", "longitude"} <= {x["key"] for x in tk["position"]}
              and all(admin.TKEY_RE.fullmatch(x["key"]) and x["kind"] in ("text", "number") for v in tk.values() for x in v), tk)
        check("... not to a visitor", "table_keys" not in json.loads(get(base, "/api/dataset?id=gem26-a")[2]))
        code, _, b = P("/api/admin/dataset/table", {"d": "gem26-a", "table": "sensor", "key": "pixel_um", "value": 3.45}, "validator")
        check("a validator sets a key of the sensor: the file and the page have it", code == 200 and "pixel_um = 3.45" in open(path).read()
              and json.loads(get(base, "/api/dataset?id=gem26-a")[2])["sensor"]["pixel_um"] == 3.45, b)
        check("... and removes it", P("/api/admin/dataset/table", {"d": "gem26-a", "table": "sensor", "key": "pixel_um", "value": None}, "validator")[0] == 200
              and "pixel_um" not in open(path).read())
        for what, o in [("a table that is not one", {"table": "sessions", "key": "x", "value": 1}), ("a key with a dot", {"table": "sensor", "key": "a.b", "value": 1}),
                        ("a value over two lines", {"table": "sensor", "key": "x", "value": "a\nb"}), ("a list", {"table": "sensor", "key": "x", "value": [1]})]:
            check("table refused (400): " + what, P("/api/admin/dataset/table", dict(o, d="gem26-a"), "validator")[0] == 400)
        check("an annotator cannot change a description (403)", P("/api/admin/dataset/table", {"d": "gem26-a", "table": "sensor", "key": "x", "value": 1}, "annotator")[0] == 403)
        check("the event: one of the catalog only", P("/api/admin/dataset", {"d": "gem26-a", "field": "event", "value": "perseids-1999"}, "validator")[0] == 400
              and P("/api/admin/dataset", {"d": "gem26-a", "field": "event", "value": ""}, "validator")[0] == 200
              and "event" not in json.loads(get(base, "/api/dataset?id=gem26-a")[2])
              and P("/api/admin/dataset", {"d": "gem26-a", "field": "event", "value": "geminids-2026"}, "validator")[0] == 200
              and json.loads(get(base, "/api/dataset?id=gem26-a")[2])["event"] == "geminids-2026")
        # what a proposal may say: an e-mail address and a comment, for the team only
        info = json.loads(get(base, "/api/replay/info?d=gem26-a&s=12")[2])
        night = web.Handler.catalog.session({"d": ["gem26-a"], "s": ["12"]})[1]
        utc0 = night["start_utc"]
        ents = [{"id": "e1", "class": "meteor", "gbeg": 2, "gend": 4, "xbeg": 1, "ybeg": 1, "xend": 5, "yend": 5, "utc_beg": utc0 + 0.1, "utc_end": utc0 + 0.2}]
        f = {"format": "meteorlink-catalog-labels", "version": 1, "dataset": "gem26-a", "session": "12", "entries": ents}
        web.PROPOSAL_TRIES.seen.clear()
        web.Handler.quota.counts["proposals"].clear()
        code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Eve", "file": f, "email": "eve@example.org",
                                         "comment": "I added a faint one\nnear the edge"}, "visitor")
        pr = json.loads(b).get("proposal", {})
        kept = proposals.read(cat, pr.get("id", "")) or {}
        check("an e-mail address and a comment are kept with the proposal, never sent back to the visitor", code == 200
              and kept.get("email") == "eve@example.org" and kept.get("comment") == "I added a faint one\nnear the edge" and "email" not in pr, b)
        ff = json.loads(get(base, "/api/admin/proposal/file?id=" + pr["id"], headers=H("validator"))[2])
        log = open(os.path.join(cat, "logs", "audit.jsonl")).read()
        check("... never in the file for Campaign nor in the audit log", "eve@example.org" not in json.dumps(ff) and "eve@example.org" not in log)
        check("... the team sees them", any(x.get("email") == "eve@example.org" for x in J("/api/admin", "validator")["proposals"]))
        web.Handler.settings.values["proposals.waiting_max"] = 1
        web._WAIT["at"] = -1e9
        qf = json.loads(get(base, "/api/quota?p=1", headers=H("visitor"))[2])["proposals"]
        code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Zed", "file": f}, "visitor")
        check("the queue of the team full: the page knows it before, a proposal is refused (400), the visitor told their labels stay",
              "look at already" in qf["queue_full"] and code == 400 and b"stay in this browser" in b, (qf, b))
        web.Handler.settings.values.pop("proposals.waiting_max")
        web._WAIT["at"] = -1e9
        check("... not full again", json.loads(get(base, "/api/quota?p=1", headers=H("visitor"))[2])["proposals"]["queue_full"] is False)
        check("a bad e-mail address is refused (400)", P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Eve", "file": f, "email": "eve@"}, "visitor")[0] == 400)
        many = [dict(ents[0], id="m%d" % i, gbeg=i, gend=i) for i in range(min(info["total"] - 1, 40))]
        S = web.Handler.settings.values
        S["proposals.max_per_minute"] = 1e6   # the test night lasts a few seconds
        code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Eve", "file": dict(f, entries=many)}, "visitor")
        check("a burst no shower gives is refused (400), said", code == 400 and b"within 10 seconds" in b, b)
        S["proposals.max_per_minute"], S["proposals.max_in_10s"] = 0.1, 1
        code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Eve", "file": dict(f, entries=many[:3])}, "visitor")
        check("more objects per minute than a real night: refused (400), said", code == 400 and b"minutes of recording" in b, b)
        stars = [dict(e, **{"class": "star"}) for e in many]
        code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Eve", "file": dict(f, entries=stars)}, "visitor")
        sp = json.loads(b).get("proposal", {}) if code == 200 else {}
        check("the stars are not counted by those rules: as many as the sky holds, within max_objects", code == 200 and sp.get("count") == len(stars), b)
        if sp.get("id"):
            proposals.remove(cat, [sp["id"]], "test")
        S["proposals.max_objects"] = 5
        check("... but no more than max_objects, stars included (400)", P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Eve", "file": dict(f, entries=stars)}, "visitor")[0] == 400)
        S.clear()
        proposals.remove(cat, [pr["id"]], "test")
    finally:
        chmod_tree(data, True)
    check("roles, settings and descriptions wrote nothing in the data", before == fingerprint(data))


def _says(fn, word):
    """fn is refused, and the message holds this word."""
    try:
        fn()
    except ValueError as e:
        return word in str(e)
    return False


def _refused(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


def test_proposals(tmp, data, cat):
    print("proposals of labels by the visitors: the queue of the admins, the differences, the file for Campaign")
    import bisect
    from meteorlink.catalog import proposals, web
    from meteorlink.recording import replay
    before = fingerprint(data)
    chmod_tree(data, False)
    try:
        web.prepare(cat)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        V = {"Content-Type": "application/json"}
        P = lambda p, o, h=V: get(base, p, "POST", json.dumps(o).encode(), h)
        check("without roles (no admin to read them): no proposal (405), none offered", P("/api/proposal", {"d": "gem26-a", "s": "12"})[0] == 405
              and json.loads(get(base, "/api/catalog")[2])["proposals"] is False)
        srv.shutdown()

        c = web.prepare(cat, dev_roles=True)

        def fresh():   # the limits of an address, as at the start of a day
            web.PROPOSAL_TRIES.seen.clear()
            web.Handler.quota.counts["proposals"].clear()
        fresh()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        A = {"X-Catalog-Role": "admin"}
        AJ = dict(A, **V)
        J = lambda p, h=A: json.loads(get(base, p, headers=h)[2])
        check("with roles: the page may offer it", json.loads(get(base, "/api/catalog")[2])["proposals"] is True)
        night = replay.Night(c.session({"d": ["gem26-a"], "s": ["12"]})[1]["folder"])
        night.refresh()

        def utc(g):   # the time of frame g as the viewer gives it (start of its segment, to the ms, + k / fps)
            i = bisect.bisect_right(night.starts, g) - 1
            sg = night.segs[i]
            return round(round(sg.utc0, 3) + (g - night.starts[i]) / (sg.fps or 25.0), 3)

        pub = J("/api/gt?d=gem26-a&s=12", {})["entries"]
        total = J("/api/replay/info?d=gem26-a&s=12", {})["total"]
        ents = [{"id": "v1", "class": "meteor", "gbeg": 10, "gend": 14, "xbeg": 100, "ybeg": 50, "xend": 140, "yend": 70, "note": "a  faint\none"},
                {"id": "v2", "class": "plane", "gbeg": total - 3, "gend": total - 1, "xbeg": None, "ybeg": None, "xend": None, "yend": None}]
        ents += [dict({k: e.get(k) for k in ("class", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend", "note")}, id="p%d" % i) for i, e in enumerate(pub)]
        for e in ents:
            e["utc_beg"], e["utc_end"] = utc(e["gbeg"]), utc(e["gend"])
        bad = [{"class": "dragon", "gbeg": 1, "gend": 2}, {"class": "meteor", "gbeg": 5, "gend": 2}, {"class": "meteor", "gbeg": 0, "gend": total}, "x"]
        f = {"format": "meteorlink-catalog-labels", "version": 1, "dataset": "gem26-a", "session": "12", "entries": ents + bad, "evil": "<script>"}
        code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "  Ada   L. ", "file": f})
        r = json.loads(b).get("proposal", {})
        check("a visitor proposes their labels: 200, kept with the name they typed (one line)", code == 200 and r.get("name") == "Ada L."
              and r.get("count") == len(ents) and r.get("left_out") == 4 and r.get("state") == "waiting" and "place" not in r, (code, b))
        kept = proposals.read(cat, r["id"])
        check("only what is checked is kept: the objects, a keyed hash of the address, nothing else of the file",
              kept and "evil" not in json.dumps(kept) and len(kept["place"]) == 12 and "127.0.0.1" not in json.dumps(kept)
              and kept["entries"][0]["note"] == "a faint one" and set(kept["entries"][0]) <= {"class", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend", "utc_beg", "utc_end", "note", "id"}, kept)
        check("nothing of it is public: no route, no file", get(base, "/api/admin/proposal?id=" + r["id"])[0] == 404
              and get(base, "/proposals/%s.json" % r["id"])[0] == 404 and "Ada" not in get(base, "/api/gt?d=gem26-a&s=12")[2].decode())
        for what, o in [("no name", {"d": "gem26-a", "s": "12", "name": " ", "file": f}), ("a name too long", {"d": "gem26-a", "s": "12", "name": "x" * 41, "file": f}),
                        ("a name with a control character", {"d": "gem26-a", "s": "12", "name": "a\x07b", "file": f}),
                        ("not a file of labels", {"d": "gem26-a", "s": "12", "name": "a", "file": {"entries": ents}}),
                        ("no label", {"d": "gem26-a", "s": "12", "name": "a", "file": dict(f, entries=[])}),
                        ("only labels that cannot be read", {"d": "gem26-a", "s": "12", "name": "a", "file": dict(f, entries=bad)}),
                        ("too many labels", {"d": "gem26-a", "s": "12", "name": "a", "file": dict(f, entries=ents[:1] * (proposals.ENTRIES_MAX + 1))})]:
            fresh()   # the limit per address is tried below
            check("proposal refused (400): " + what, P("/api/proposal", o)[0] == 400)
        fresh()
        check("proposal refused: a session that is not public (404)", P("/api/proposal", {"d": "cam-b", "s": "x", "name": "a", "file": f})[0] == 404)
        check("proposal refused: from another site (403)", P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "a", "file": f}, dict(V, Origin="http://evil.example"))[0] == 403)
        fresh()
        big = json.dumps({"d": "gem26-a", "s": "12", "name": "a", "file": dict(f, pad="x" * (64 * 1024 + 600 * 2000))}).encode()
        code, _, b = get(base, "/api/proposal", "POST", big, V)
        check("proposal refused: a body larger than max_objects objects take (400), said", code == 400 and b"too large" in b, b)
        fresh()
        web.Handler.settings.values["proposals.visitor_daily"] = 3
        code = [P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "b", "file": f})[0] for _ in range(4)]
        check("proposals per address and day: as many as the settings say, then 429", code == [200, 200, 200, 429], code)
        qa = json.loads(get(base, "/api/quota")[2])
        check("... and the page is told how many are left", (qa["proposals"]["used"], qa["proposals"]["limit"]) == (3, 3), qa)
        code = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "b", "file": f}, dict(V, **{"X-Catalog-Role": "annotator"}))
        check("... an annotator (development roles) has the limits of the team, and proposes under its role", code[0] == 200
              and json.loads(code[2])["proposal"]["name"] == "b", code[:2])
        del web.Handler.settings.values["proposals.visitor_daily"]
        fresh()
        a = J("/api/admin")
        check("the admins see the queue, without the objects", any(x["id"] == r["id"] and x["name"] == "Ada L." and "entries" not in x for x in a["proposals"])
              and a["proposals_max"] == min(proposals.QUEUE_MAX, 300), a["proposals"])
        d = J("/api/admin/proposal?id=" + r["id"])
        cnt = (d.get("diff") or {}).get("count", {})
        check("its differences with the published ground truth (the comparison of Campaign): 2 new, the published ones the same",
              cnt.get("new") == 2 and cnt.get("same") == len(pub) and cnt.get("changed") == 0 and d["diff_error"] is None, (cnt, [(x.get("changes"), x.get("entry"), x.get("was")) for x in d["diff"]["rows"] if x["status"] == "changed"], pub))
        code, hdr, b = get(base, "/api/admin/proposal/file?id=" + r["id"], headers=A)
        ff = json.loads(b)
        check("the file for Proposal... of Campaign: its labels as proposed, and who proposed them", code == 200 and "attachment" in hdr.get("Content-Disposition", "")
              and ff["format"] == "meteorlink-catalog-labels" and ff["proposed_by"] == "Ada L." and len(ff["entries"]) == len(ents)
              and ff["entries"][0]["note"] == "a faint one", ff)
        # object by object, as a merge: the new ones decided, the same ones skipped
        rows = d["diff"]["rows"]
        news = [x["index"] for x in rows if x["status"] == "new"]
        same = [x["index"] for x in rows if x["status"] == "same"]
        check("each row says which object of the proposal it is, none decided yet", sorted(x["index"] for x in rows) == list(range(len(rows)))
              and all(x["decision"] is None for x in rows), rows)
        code, _, b = P("/api/admin/proposal/decide", {"id": r["id"], "decisions": {str(news[0]): "accepted"}, "skip": same}, AJ)
        check("one object accepted: the proposal still waits for the other", code == 200 and json.loads(b)["proposal"]["state"] == "waiting", b)
        code, _, b = P("/api/admin/proposal/decide", {"id": r["id"], "decisions": {str(news[1]): "refused"}, "skip": same}, AJ)
        check("... the last one refused: the proposal is accepted (one object at least)", code == 200 and json.loads(b)["proposal"]["state"] == "accepted", b)
        dd = J("/api/admin/proposal?id=" + r["id"])["diff"]["rows"]
        check("... the comparison says the decision of each object", {x["index"]: x["decision"] for x in dd if x["status"] == "new"}
              == {news[0]: "accepted", news[1]: "refused"}, dd)
        ff = json.loads(get(base, "/api/admin/proposal/file?id=" + r["id"], headers=A)[2])
        check("... and the file for Campaign carries them", ff["entries"][news[0]].get("decision") == "accepted" and ff["entries"][news[1]].get("decision") == "refused"
              and "decision" not in ff["entries"][same[0]], ff["entries"])
        check("... an object that is not one, or a decision that is not one, is refused (400)",
              P("/api/admin/proposal/decide", {"id": r["id"], "decisions": {"999": "accepted"}}, AJ)[0] == 400
              and P("/api/admin/proposal/decide", {"id": r["id"], "decisions": {str(news[0]): "maybe"}}, AJ)[0] == 400
              and P("/api/admin/proposal/decide", {"id": r["id"], "decisions": {"-1": "accepted"}}, AJ)[0] == 400)
        check("... not for a visitor nor an annotator (403)", P("/api/admin/proposal/decide", {"id": r["id"], "decisions": {"0": "accepted"}})[0] == 403
              and P("/api/admin/proposal/decide", {"id": r["id"], "decisions": {"0": "accepted"}}, dict(AJ, **{"X-Catalog-Role": "annotator"}))[0] == 403)
        code, _, b = P("/api/admin/proposal/decide", {"id": r["id"], "decisions": {str(news[0]): None}, "skip": same}, AJ)
        check("... to decide again: waiting again", code == 200 and json.loads(b)["proposal"]["state"] == "waiting", b)
        P("/api/admin/proposal/state", {"id": r["id"], "state": "refused"}, AJ)
        check("refuse all: every object refused", set((proposals.read(cat, r["id"]).get("decisions") or {}).values()) == {"refused"}
              and len(proposals.read(cat, r["id"])["decisions"]) == len(proposals.read(cat, r["id"])["entries"]))
        code, _, b = P("/api/admin/proposal/state", {"id": r["id"], "state": "accepted"}, AJ)
        check("an admin marks it accepted", code == 200 and proposals.read(cat, r["id"])["state"] == "accepted", b)
        check("... a state that is not one is refused", P("/api/admin/proposal/state", {"id": r["id"], "state": "published"}, AJ)[0] == 400)
        check("... a visitor cannot (403)", P("/api/admin/proposal/state", {"id": r["id"], "state": "refused"})[0] == 403)
        check("... an unknown proposal (404)", P("/api/admin/proposal/state", {"id": "p20261219T000000Z-00000000", "state": "refused"}, AJ)[0] == 404)
        code, _, b = P("/api/admin/proposal/remove", {"ids": [r["id"], "../x"]}, AJ)
        check("an admin removes it: its file goes", code == 200 and json.loads(b)["removed"] == [r["id"]] and proposals.read(cat, r["id"]) is None, b)
        acts = [x["action"] for x in J("/api/admin")["audit"]]
        acts = [a for i, a in enumerate(acts) if i == 0 or a != acts[i - 1]][:4]
        check("each step in the audit log", acts == ["proposal.remove", "proposal.state", "proposal.decide", "proposal.add"], acts)
        # what a crafted request may try
        fresh()
        for what, nm in [("a direction override", "Ada\u202eL"), ("zero-width characters only", "\u200b\u200b"), ("a byte order mark", "\ufeffAda"),
                         ("no letter nor digit", "-- !")]:
            check("name refused (400): " + what, P("/api/proposal", {"d": "gem26-a", "s": "12", "name": nm, "file": f})[0] == 400)
        fresh()
        odd = [dict(ents[0], xbeg=10 ** 400, utc_end=10 ** 400, note="bell\x07 and \u202edir\u202c"), dict(ents[1], utc_beg=None)]
        code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Ｂｏｂ", "file": dict(f, entries=odd)})
        rr = json.loads(b).get("proposal", {})
        kk = proposals.read(cat, rr.get("id", "")) or {}
        check("huge numbers are no points; an object without its time is left out; notes without controls; the name NFKC",
              code == 200 and rr.get("count") == 1 and rr.get("left_out") == 1 and rr.get("name") == "Bob"
              and kk["entries"][0]["xbeg"] is None and kk["entries"][0]["note"] == "bell and dir", (code, b, kk.get("entries")))
        deep = b'{"d":' + b'[' * 100000 + b']' * 100000 + b'}'
        check("JSON nested deep: refused, never a 500", get(base, "/api/proposal", "POST", deep[:proposals.BODY_MAX], V)[0] in (400, 404))
        old_max = proposals.FILE_MAX
        proposals.FILE_MAX = 300
        try:
            fresh()
            code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Big", "file": f})
            check("a proposal larger than what is kept is refused, never written", code == 400 and b"too large" in b and not any(
                x.get("name") == "Big" for x in proposals.listing(cat)), b)
        finally:
            proposals.FILE_MAX = old_max
        junk = os.path.join(cat, "proposals", "p20261219T000000Z-0badf11e.json")
        with open(junk, "w") as fo:
            fo.write("{not json")
        lst = J("/api/admin")["proposals"]
        check("a file of the queue that cannot be read is listed, and an admin can remove it", any(x["id"] == "p20261219T000000Z-0badf11e" and x["state"] == "unreadable" for x in lst)
              and P("/api/admin/proposal/remove", {"ids": ["p20261219T000000Z-0badf11e"]}, AJ)[0] == 200 and not os.path.exists(junk))
        st = os.stat(os.path.join(cat, "proposals"))
        check("the queue is not for the other accounts of the machine (0750, files 0640)", stat.S_IMODE(st.st_mode) & 0o007 == 0
              and all(stat.S_IMODE(os.stat(os.path.join(cat, "proposals", n)).st_mode) & 0o007 == 0 for n in os.listdir(os.path.join(cat, "proposals")) if n.endswith(".json")))
        check("an IPv6 address counts as its /56; mapped, 6to4 and Teredo as their IPv4", proposals.place_of("2001:db8:1:2:3:4:5:6")
              == proposals.place_of("2001:db8:1:ff::1") == "2001:db8:1::/56" and proposals.place_of("::ffff:192.0.2.1") == "192.0.2.1"
              and proposals.place_of("192.0.2.1") == "192.0.2.1" and proposals.place_of("2002:102:304:1::") == proposals.place_of("2002:102:304:2::") == "1.2.3.4"
              and proposals.place_of("2001:0:4136:e378:8000:63bf:3fff:fdd2") == "192.0.2.45" and proposals.place_of("fe80::1%en0") == "fe80::/56"
              and proposals.place_of("garbage") == "garbage")
        check("names: ZWNJ and ZWJ kept between two signs, soft hyphen taken out, C1 controls refused",
              proposals.clean_name("\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645") == "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"
              and proposals.clean_name("\U0001f468\u200d\U0001f469 Bob") == "\U0001f468\u200d\U0001f469 Bob"
              and proposals.clean_name("Ad\u00ada") == "Ada" and _refused(lambda: proposals.clean_name("a\x85b"))
              and _refused(lambda: proposals.clean_name("Bob\u200d")) and proposals._text("x \u200d y") == "x y")
        e0 = dict(ents[0], note="x" * (proposals.NOTE_MAX - 1) + " tail words")
        ce = proposals.clean_entry(e0, 10 ** 6, 10 ** 4, 10 ** 4)
        check("a note cut on a space keeps no space at its end", ce and ce["note"] == "x" * (proposals.NOTE_MAX - 1), ce and ce["note"][-3:])
        check("a time that rounds to the bound is refused", proposals.clean_entry(dict(ents[0], utc_beg=9999999999.9999), 10 ** 6, 10 ** 4, 10 ** 4) is None)
        # the removal of an admin: any shape of ids, twice the same, always written in the audit log
        fresh()
        code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Twice", "file": f})
        pid = json.loads(b)["proposal"]["id"]
        n_audit = len(J("/api/admin")["audit"])
        r1 = P("/api/admin/proposal/remove", {"ids": [["x"], {}, 3, pid, pid]}, AJ)
        log = J("/api/admin")["audit"]
        check("remove: ids of any shape and twice the same: 200, removed once, written in the audit log",
              r1[0] == 200 and json.loads(r1[2])["removed"] == [pid] and len(log) == n_audit + 1 and log[0]["action"] == "proposal.remove", r1)
        check("remove: a body of the wrong shape is a 400, never a 500", P("/api/admin/proposal/remove", {"ids": "p1"}, AJ)[0] == 400
              and P("/api/admin/proposal/state", {"id": ["x"], "state": "accepted"}, AJ)[0] in (400, 404))
        os.chmod(os.path.join(cat, "proposals"), 0o777)
        with proposals._lock(cat):
            pass
        check("a queue folder open to the others is closed again", stat.S_IMODE(os.stat(os.path.join(cat, "proposals")).st_mode) == 0o750)
        old = proposals.PER_NAME
        proposals.PER_NAME = 1
        try:
            P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "Zed", "file": f})
            code, _, b = P("/api/proposal", {"d": "gem26-a", "s": "12", "name": "zed", "file": f})
            check("proposals of one name waiting: limited", code == 400 and b"wait" in b, b)
        finally:
            proposals.PER_NAME = old
        srv.shutdown()
    finally:
        chmod_tree(data, True)
    check("the proposals wrote nothing in the data", fingerprint(data) == before)


def test_names_directory(tmp, cat):
    print("names of the people: settings, credits withdrawn; the simulated directory, its accounts and the members")
    import types
    from meteorlink.catalog import accounts, settings, web
    from meteorlink.recording import proposal as compare
    # the credit a proposal leaves in a note, as the site serves it
    n = "bright, long (proposed by Jane Doe)"
    check("credit: the name read at the end of the note", compare.credit(n) == "Jane Doe" and compare.credit("no credit") is None)
    check("credit: kept when names are shown and not withdrawn", compare.mask_credit(n, True, ["Other"]) == n)
    check("credit: hidden when names are not shown", compare.mask_credit(n, False, []) == "bright, long (proposed by a visitor)")
    check("credit: hidden when withdrawn (case and spaces ignored)", compare.mask_credit(n, True, ["  jane   DOE "]) == "bright, long (proposed by a visitor)")
    check("credit: a note that is only a credit", compare.mask_credit("(proposed by X (FR))", False) == "(proposed by a visitor)")
    for odd in ("Bob :)", "a (b", "A ((B))"):   # parentheses that do not close, written before they were refused: still masked
        nn = "faint (proposed by %s)" % odd
        check("credit: an odd name is masked all the same: " + odd, compare.mask_credit(nn, False) == "faint (proposed by a visitor)"
              and compare.mask_credit(nn, True, [odd.upper()]) == "faint (proposed by a visitor)" and compare.mask_credit(nn, True, []) == nn)
    from meteorlink.catalog import people as cpeople, proposals
    check("names: parentheses must close, one level", _refused(lambda: proposals.clean_name("Bob :)")) and _refused(lambda: proposals.clean_name("A ((B))"))
          and proposals.clean_name("Jane (FR)") == "Jane (FR)")
    check("names compared as written: full-width letters, soft hyphens, spaces, case", cpeople.name_key("\uff2a\uff44o\u00ade") == "jdoe"
          and cpeople.name_key("  Jane   DOE ") == "jane doe")
    # settings: yes / no, and lists of names
    folder = os.path.join(tmp, "names_settings")
    os.makedirs(folder)
    st = settings.Settings(folder, None, {"names.publish_annotators": True})
    check("settings: a default given by catalog.toml", st.get("names.publish_annotators") is True and st.get("names.publish_proposers") is True
          and st.get("names.withdrawn") == [])
    for what, k, v in [("a number for yes / no", "names.publish_proposers", 1), ("a text", "names.publish_proposers", "maybe"),
                       ("a name on two lines", "names.withdrawn", ["a\x07b"]), ("a name too long", "names.withdrawn", ["x" * 81]),
                       ("not a list", "names.withdrawn", {"a": 1})]:
        check("settings refused: " + what, _refused(lambda: settings.check(k, v)))
    check("settings: names one a line (a comma is part of a name), without repeats",
          settings.check("names.withdrawn", "Jane Doe\n jane doe\nDupont, Jean ") == ["Jane Doe", "Dupont, Jean"])
    st.set("names.withdrawn", ["Jane Doe"])
    st.set("names.publish_proposers", False)
    ok = st.get("names.withdrawn") == ["Jane Doe"] and st.get("names.publish_proposers") is False
    lst = {x["key"]: x for x in st.listing()["settings"]}
    check("settings: written and read back; the page told their type", ok and lst["names.withdrawn"]["type"] == "names"
          and lst["names.publish_proposers"]["type"] == "bool", lst.get("names.withdrawn"))
    sf = os.path.join(folder, "settings.toml")
    with open(sf, "w") as f:
        f.write('# mine\n[downloads]\nextract_max_gb = 1.5  # small disk\n\n# names\n[names]\nwithdrawn = [\n  "Jane Doe",\n  "a # b",\n]\n')
    st.reload(force=True)
    st.set("downloads.extract_max_gb", 3)
    st.set("downloads.visitor_daily_gb", 5)
    st.set("names.withdrawn", ["Jane Doe"])
    got = open(sf).read()
    check("settings: one value changed, the comments and the rest as they were", got ==
          '# mine\n[downloads]\nextract_max_gb = 3.0  # small disk\nvisitor_daily_gb = 5.0\n\n# names\n[names]\nwithdrawn = ["Jane Doe"]\n', got)
    with open(sf, "w") as f:
        f.write("downloads = 3\n")
    st.reload(force=True)
    check("settings: a file of another shape is not changed from the site", _refused(lambda: st.set("downloads.extract_max_gb", 3)) and open(sf).read() == "downloads = 3\n")
    os.remove(sf)
    with open(os.path.join(folder, "settings.yaml"), "w") as f:
        f.write("downloads: {}\n")
    st.reload(force=True)
    check("settings: a settings.yaml of before is said, never dropped in silence", "settings.yaml" in st.listing()["errors"].get("*", ""))
    os.remove(os.path.join(folder, "settings.yaml"))
    st.set("names.withdrawn", ["Jane Doe"])
    st.set("names.publish_proposers", False)
    # every label that leaves the site goes through read_session: the names as the settings say now
    fake = types.SimpleNamespace(settings=st)
    fake.names = types.MethodType(web.Handler.names, fake)
    fake.public_note = types.MethodType(web.Handler.public_note, fake)
    fake._read_session = lambda c, d, s: ({}, [{"note": n, "author": "alice", "created_by": "bob", "class": "meteor"}], 0)
    st.set("names.publish_annotators", False)
    got = web.Handler.read_session(fake, None, None, None)[1][0]
    check("labels served: logins of the team hidden, credit of a withdrawn name hidden", "author" not in got and "created_by" not in got
          and got["note"] == "bright, long (proposed by a visitor)", got)
    st.set("names.publish_annotators", True)
    st.set("names.publish_proposers", True)
    st.set("names.withdrawn", [])
    got = web.Handler.read_session(fake, None, None, None)[1][0]
    check("labels served: shown again when the settings say so (nothing was changed in the data)", got.get("author") == "alice" and got["note"] == n, got)
    # the simulated directory of --dev-roles: the real searches, on a directory in memory
    with open(os.path.join(folder, accounts.SIM_FILE), "w") as f:
        f.write("[users]\nann = 'Ann A.'\nval = 'Val V.'\nout = 'Nobody'\n[groups]\nmeteorlink_annotator = ['ann']\n"
                "meteorlink_validator = ['val']\nmeteor = ['val', 'ann']\n")
    with open(os.path.join(folder, "roles.dev.toml"), "w") as f:
        f.write("[annotator]\ngroups = ['meteorlink_annotator']\n[validator]\ngroups = ['Meteorlink_Validator']\n")
    acc, sim = accounts.dev_accounts(folder)
    check("simulated directory: the groups of a login", sim.groups_of("val") == {"meteorlink_validator", "meteor"} and sim.groups_of("out") == set())
    check("simulated directory: the roles as the real site gives them (groups without case)", acc.role_of("ann") == "annotator"
          and acc.role_of("val") == "validator" and acc.role_of("out") == "reader")
    m = acc.members()
    check("members of the groups of the roles and of meteorlink_*, with names and roles", m["groups"]["meteorlink_validator"] == ["val"]
          and m["groups"]["meteorlink_admin"] is None and m["names"]["ann"] == "Ann A." and m["roles"] == {"ann": "annotator", "val": "validator"}
          and m["error"] is None, m)
    with open(os.path.join(folder, accounts.SIM_FILE), "w") as f:
        f.write("users = ['x']\n")
    users, err = sim.accounts()
    check("simulated directory: a file of the wrong shape is not used, and said", users == [] and err and "not used" in err, err)
    # the page takes an account of the simulated directory (X-Catalog-Login); its role is computed
    with open(os.path.join(cat, accounts.SIM_FILE), "w") as f:
        f.write("[users]\nboss = 'The Boss'\nann = 'Ann A.'\n[groups]\nmeteorlink_admin = ['boss']\nmeteorlink_annotator = ['ann']\n")
    with open(os.path.join(cat, "roles.dev.toml"), "w") as f:
        f.write("[admin]\ngroups = ['meteorlink_admin']\n[annotator]\ngroups = ['meteorlink_annotator']\n")
    try:
        web.prepare(cat, dev_roles=True)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        L = lambda who: {"X-Catalog-Login": who}
        cl = json.loads(get(base, "/api/catalog", headers=L("boss"))[2])
        check("demo: the accounts of the directory offered, with their roles; the one taken", cl["dev_account"]["login"] == "boss"
              and cl["dev_account"]["role"] == "admin" and {a["login"]: a["role"] for a in cl["dev_account"]["accounts"]} == {"ann": "annotator", "boss": "admin"},
              cl.get("dev_account"))
        check("demo: an annotator account has no administration", get(base, "/api/admin", headers=L("ann"))[0] == 404)
        check("demo: a login not in the directory is a visitor", json.loads(get(base, "/api/catalog", headers=L("nobody"))[2])["dev_account"]["login"] is None)
        a = json.loads(get(base, "/api/admin", headers=L("boss"))[2])
        check("demo: the admin sees the members of the groups, from the simulated directory", a["members"]["groups"]["meteorlink_admin"] == ["boss"]
              and a["directory"].startswith("simulated"), a.get("members"))
        # the review (15th audit): a demonstration answers this machine only; no visitor under a login of the team;
        # the answer of a session kept per settings of the names; a body sent too slowly is cut
        check("demo: a request for another host name (DNS rebinding) is refused", get(base, "/api/catalog", headers={"Host": "evil.example:80"})[0] == 421
              and get(base, "/api/catalog", headers={"Host": "localhost:1"})[0] == 200)
        r = get(base, "/api/proposal", "POST", json.dumps({"d": "gem26-a", "s": "12", "name": " BOSS ", "file": {}}).encode(), {"Content-Type": "application/json"})
        check("demo: a visitor may not propose under a login of the team", r[0] == 400 and b"someone of the team" in r[2], r)
        r = get(base, "/api/proposal", "POST", json.dumps({"d": "gem26-a", "s": "12", "name": "\uff42\uff4f\uff53\uff53", "file": {}}).encode(), {"Content-Type": "application/json"})
        check("demo: nor under it in full-width letters", r[0] == 400 and b"someone of the team" in r[2], r)
        r = get(base, "/api/proposal", "POST", json.dumps({"d": "gem26-a", "s": "12", "name": "The Boss", "file": {}}).encode(), {"Content-Type": "application/json"})
        check("demo: nor under the name of the directory of one of the team", r[0] == 400 and b"someone of the team" in r[2], r)
        get(base, "/api/session?d=gem26-a&s=12")
        keys = [k for k in web.BODIES if k[:2] == ("gem26-a", "12")]
        check("the answer of a session is kept per settings of the names (a name withdrawn is never served from the cache)",
              keys and all(len(k) == 4 and isinstance(k[3], tuple) for k in keys), keys)
        import socket
        old_deadline, web.BODY_DEADLINE = web.BODY_DEADLINE, 1.0
        try:
            so = socket.create_connection(("127.0.0.1", srv.server_address[1]), timeout=10)
            so.sendall(b"POST /api/proposal HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\nContent-Length: 2000\r\n\r\n" + b" " * 10)
            time.sleep(1.5)
            so.sendall(b" " * 10)
            answer = so.recv(200)
            so.close()
        finally:
            web.BODY_DEADLINE = old_deadline
        check("a body sent a few bytes at a time is cut (408), holding no slot of the proposals", answer.startswith(b"HTTP/1.0 408") or answer.startswith(b"HTTP/1.1 408"), answer[:40])
        # the name an account gives itself (people.py): written with what it proposes, instead of its login
        NJ = dict(L("ann"), **{"Content-Type": "application/json"})
        r = get(base, "/api/me/name", "POST", json.dumps({"name": "Ann Annotator"}).encode(), NJ)
        cl = json.loads(get(base, "/api/catalog", headers=L("ann"))[2])
        check("an account gives itself a name; the page is told it", r[0] == 200 and cl["dev_account"]["name"] == "Ann Annotator", (r[:1], cl["dev_account"].get("name")))
        check("a visitor has no name of an account (403)", get(base, "/api/me/name", "POST", json.dumps({"name": "X"}).encode(), {"Content-Type": "application/json"})[0] == 403)
        check("a name may not be the login of another of the team (400)", get(base, "/api/me/name", "POST", json.dumps({"name": "boss"}).encode(), NJ)[0] == 400)
        check("a name with a control character is refused (400)", get(base, "/api/me/name", "POST", json.dumps({"name": "a\u0007b"}).encode(), NJ)[0] == 400)
        m = json.loads(get(base, "/api/admin", headers=L("boss"))[2])["members"]
        check("the admin sees the name an account gave itself", m["chosen"].get("ann") == "Ann Annotator", m.get("chosen"))
        BJ = dict(L("boss"), **{"Content-Type": "application/json"})
        check("a name may not be the name another account gave itself (400)", get(base, "/api/me/name", "POST", json.dumps({"name": "ann  ANNOTATOR"}).encode(), BJ)[0] == 400)
        check("a name may not be the name of someone else in the directory (400)", get(base, "/api/me/name", "POST", json.dumps({"name": "Ann A."}).encode(), BJ)[0] == 400)
        check("a login written in full-width letters is that login (400)", get(base, "/api/me/name", "POST", json.dumps({"name": "\uff41\uff4e\uff4e"}).encode(), BJ)[0] == 400)
        check("its own name of the directory is free for an account", get(base, "/api/me/name", "POST", json.dumps({"name": "The Boss"}).encode(), BJ)[0] == 200
              and get(base, "/api/me/name", "POST", json.dumps({"name": ""}).encode(), BJ)[0] == 200)
        check("back to the login: an empty name", get(base, "/api/me/name", "POST", json.dumps({"name": ""}).encode(), NJ)[0] == 200
              and json.loads(get(base, "/api/catalog", headers=L("ann"))[2])["dev_account"]["name"] is None)
        check("demo: the audit log names the account", get(base, "/api/admin/settings", "POST", json.dumps({"key": "names.publish_proposers", "value": False}).encode(),
                                                            dict(L("boss"), **{"Content-Type": "application/json"}))[0] == 200
              and json.loads(get(base, "/api/admin", headers=L("boss"))[2])["audit"][0]["who"] == "boss")
        srv.shutdown()
    finally:
        for f in (accounts.SIM_FILE, "roles.dev.toml", "settings.dev.toml", "people.dev.json"):
            try:
                os.remove(os.path.join(cat, f))
            except FileNotFoundError:
                pass
        web.prepare(cat, dev_roles=False)


def main():
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="catalog_test_"))
    os.makedirs(os.path.join(tmp, "home"))
    os.makedirs(os.path.join(tmp, "src"))
    os.environ["HOME"] = os.path.join(tmp, "home")
    try:
        data, cat = make(tmp)
        test_descriptions(tmp, data, cat)
        test_fingerprint(tmp, data)
        test_site(tmp, data, cat)
        test_addresses(tmp, data, cat)
        test_composite()
        test_thumbnails(tmp, data, cat)
        test_downloads(tmp, data, cat)
        test_session_files(tmp)
        test_admin(tmp, data, cat)
        test_proposals(tmp, data, cat)
        test_roles_settings(tmp, data, cat)
        test_names_directory(tmp, cat)
    finally:
        chmod_tree(tmp, True)
        shutil.rmtree(tmp, ignore_errors=True)
    print("%d checks, %d failed" % (OK[0] + OK[1], OK[1]))
    return 1 if OK[1] else 0


if __name__ == "__main__":
    sys.exit(main())
