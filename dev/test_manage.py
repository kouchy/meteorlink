#!/usr/bin/env python3
"""Tests of what changes the list of the datasets of a Catalog without a terminal: the first installation from the web
(meteorlink/catalog/setup.py) and the datasets added, removed and put back by an admin (meteorlink/catalog/manage.py).

    python3 dev/test_manage.py

Everything happens in a temporary folder; the data are read-only during the tests and must not change by a byte.
"""

import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import tomllib
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]

import test_catalog as tc                                       # noqa: E402
from meteorlink.catalog import accounts, admin, index, manage, model, setup, web   # noqa: E402

FAILS, COUNT = [], [0]


def check(what, ok, got=""):
    COUNT[0] += 1
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, "" if ok else "   " + str(got)[:300]))
    if not ok:
        FAILS.append(what)


def says(fn, word):
    try:
        fn()
    except (ValueError, KeyError) as e:
        return word in str(e)
    return False


def ask(srv, method, path, body=None, **headers):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=20)
    h = {k.replace("_", "-"): v for k, v in headers.items()}
    if body is not None:
        body = json.dumps(body)
        h.setdefault("Content-Type", "application/json")
    c.request(method, path, body, h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    try:
        return r.status, json.loads(raw)
    except ValueError:
        return r.status, raw.decode("utf-8", "replace")


def start(srv):
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_setup(tmp, data):
    print("first installation from the web")
    folder = os.path.join(tmp, "new", "catalog")
    check("a folder without catalog.toml, or not there: to be set up", setup.needed(folder))
    os.makedirs(os.path.join(tmp, "old"))
    open(os.path.join(tmp, "old", "catalog.yaml"), "w").close()
    check("a catalog.yaml of before is not a new catalog", not setup.needed(os.path.join(tmp, "old")))
    srv = start(setup.server(folder, "127.0.0.1", 0))
    code = srv.code
    check("the code: 12 characters, another one each time", len(code.replace("-", "")) == 12 and code != setup.new_code())
    st, page = ask(srv, "GET", "/")
    check("the page is served, and says neither the code nor a path", st == 200 and "First installation" in page and code not in page and tmp not in page)
    check("its files too, nothing else", ask(srv, "GET", "/catalog/setup.js")[0] == 200 and ask(srv, "GET", "/api/catalog")[0] == 404
          and ask(srv, "GET", "/catalog/main.js")[0] == 404 and ask(srv, "GET", "/../catalog.py")[0] == 404)
    good = {"code": code, "title": "New catalog", "summary": 'With "quotes"', "url": "https://meteors.example.org/", "data_roots": [data],
            "accounts": {"rescue_admin": "jdoe", "header": "X-Remote-User", "login_url": "/login"}}
    for what, c in (("none", None), ("empty", ""), ("wrong", "AAAA-AAAA-AAAA"), ("not a text", ["A"]), ("not ASCII", "é" * 12)):
        for path in ("/api/setup/check", "/api/setup"):
            st, r = ask(srv, "POST", path, dict(good, code=c))
            check("%s, code %s: refused, nothing said of the machine" % (path, what), st == 403 and tmp not in json.dumps(r), (st, r))
    check("nothing was written", not os.path.exists(folder))
    check("a form of another site (not JSON) is refused", ask(srv, "POST", "/api/setup", good, Content_Type="text/plain")[0] == 400)
    check("the code is taken in lower case, without its dashes", ask(srv, "POST", "/api/setup/check", {"code": code.lower().replace("-", " ")})
          [1].get("folder") == folder)
    link = os.path.join(tmp, "file")
    open(link, "w").close()
    for what, change, word in (("no title", {"title": " "}, "title"), ("a title over two lines", {"title": "a\nb"}, "one line"), ("no folder", {"data_roots": []}, "one at least"),
                               ("a relative folder", {"data_roots": ["data"]}, "whole path"), ("a folder not there", {"data_roots": [tmp + "/none"]}, "not a folder"),
                               ("a file", {"data_roots": [link]}, "not a folder"), ("the whole machine", {"data_roots": ["/"]}, "whole machine"),
                               ("the catalog inside the data", {"data_roots": [tmp]}, "inside data_roots"), ("a bad address", {"url": "javascript:x"}, "url"),
                               ("accounts without an admin", {"accounts": {"header": "X-U"}}, "rescue_admin"), ("a bad header", {"accounts": {"header": "Cookie", "rescue_admin": "j"}}, "header"),
                               ("a bad login", {"accounts": {"header": "X-U", "rescue_admin": "a b"}}, "rescue_admin")):
        st, r = ask(srv, "POST", "/api/setup", dict(good, **change))
        check("refused: " + what, st == 400 and word in r.get("error", ""), (st, r))
    left = [n for _, _, files in os.walk(folder) for n in files]
    check("a refusal leaves no file behind", left == [], left)
    st, r = ask(srv, "POST", "/api/setup", good)
    check("set up", st == 200 and r["ok"] and r["accounts"] and r["datasets"] == 0, (st, r))
    check("... and only once", srv.done.is_set() and ask(srv, "POST", "/api/setup", good)[0] == 409)
    srv.shutdown()
    srv.server_close()
    cat = tomllib.load(open(os.path.join(folder, "catalog.toml"), "rb"))
    check("catalog.toml holds what was asked", (cat["title"], cat["summary"], cat["url"], cat["data_roots"]) == ("New catalog", 'With "quotes"', "https://meteors.example.org", [data]), cat)
    check("the secret of the front server: made, for its owner only", os.stat(os.path.join(folder, "proxy.secret")).st_mode & 0o777 == 0o600)
    acc = accounts.from_catalog(folder)
    check("the admin is the login given, nobody else", acc.role_of("jdoe") == "admin" and acc.role_of("asmith") != "admin")
    check("the index is there: the site starts", index.read(folder)[0]["datasets"] == {} and not setup.needed(folder))
    check("a catalog.toml that exists is never replaced", isinstance(_error(lambda: setup.write(folder, good)), FileExistsError)
          and tomllib.load(open(os.path.join(folder, "catalog.toml"), "rb")) == cat and os.path.exists(os.path.join(folder, "proxy.secret")))
    plain = os.path.join(tmp, "plain")
    r = setup.write(plain, {"title": "T", "data_roots": [data], "accounts": None})
    check("without accounts: no [accounts], no secret", not r["accounts"] and accounts.from_catalog(plain) is None and not os.path.exists(os.path.join(plain, "proxy.secret")))


def _error(fn):
    try:
        fn()
    except Exception as e:
        return e
    return None


def test_manage(tmp, data, cat):
    print("datasets added, removed and put back")
    root = os.path.realpath(data)
    index.write(index.build(cat))
    os.symlink(tmp, os.path.join(cat, "zz"))   # nothing of the catalog folder is ever listed
    acc = accounts.Accounts(cat, {"header": "X-U", "rescue_admin": "boss"})
    accounts.set_role(acc.path, "validator", ["val"], [])
    acc.reload()
    web.prepare(cat, accounts_=acc)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    srv.daemon_threads = True
    start(srv)
    boss = {"X_U": "boss"}
    new = {"id": "new-one", "title": "New one", "root": root, "visibility": "public", "sessions": [{"path": "more/n1", "id": "n1", "title": "First night"}, {"path": "more/n2", "id": "n2"}]}
    for who, h, want in (("a visitor", {}, (404, 403)), ("a validator", {"X_U": "val"}, (404, 403))):
        got = ask(srv, "GET", "/api/admin/folders", **h)[0], ask(srv, "POST", "/api/admin/dataset/add", new, **h)[0]
        check("%s neither sees the folders nor adds" % who, got == want, got)
        check("... nor removes, nor puts back", ask(srv, "POST", "/api/admin/dataset/remove", {"d": "cam-c", "confirm": "cam-c"}, **h)[0] == 403
              and ask(srv, "POST", "/api/admin/dataset/restore", {"name": "x"}, **h)[0] == 403)
    check("from another site: refused", ask(srv, "POST", "/api/admin/dataset/add", new, Origin="https://evil.example", **boss)[0] == 403)

    st, r = ask(srv, "GET", "/api/admin/folders", **boss)
    check("the data folders", st == 200 and r == {"roots": [{"path": root, "there": True}]}, r)
    q = "/api/admin/folders?root=%s&path=" % root
    st, r = ask(srv, "GET", q, **boss)
    names = [f["name"] for f in r["folders"]]
    check("the sub-folders of one: no link, no hidden folder", names == ["2026_gem", "alone", "isolated", "more"], names)
    more = next(f for f in r["folders"] if f["name"] == "more")
    check("the recordings one level below are shown at once", [(b["path"], b["format"]) for b in more["below"]] == [("more/n1", "meteorlink-segments"), ("more/n2", "meteorlink-segments")], more)
    iso = ask(srv, "GET", q + "isolated/cam_c", **boss)[1]
    check("a recording says the dataset that has it", iso["folders"][0]["dataset"] == "cam-c", iso)
    for what, path in (("..", q + ".."), ("a link", q + "link"), ("a whole path", q + "/etc"), ("another root", "/api/admin/folders?root=/etc&path=")):
        st, r = ask(srv, "GET", path, **boss)
        check("never outside the data: " + what, st == 400, (st, r))

    for what, change, word in (("a bad id", {"id": "Bad Id"}, "lower-case"), ("an id taken", {"id": "cam-c"}, "taken"), ("no title", {"title": ""}, "title"),
                               ("no visibility: never public by omission", {"visibility": None}, "visibility"), ("no group", {"visibility": []}, "visibility"),
                               ("no recording", {"sessions": []}, "choose"), ("a folder without a recording", {"sessions": [{"path": "more", "id": "a"}]}, "no recording"),
                               ("a recording outside", {"sessions": [{"path": "../catalog", "id": "a"}]}, "leaves"), ("another root", {"root": "/etc"}, "data_roots"),
                               ("the same id twice", {"sessions": [{"path": "more/n1", "id": "a"}, {"path": "more/n2", "id": "a"}]}, "twice"),
                               ("a recording of another dataset (it may be under embargo)", {"sessions": [{"path": "2026_gem/ground/cam_b/12", "id": "a"}]}, "share a folder"),
                               ("a title that would write TOML", {"title": 'x"\nvisibility = "public'}, "one line")):
        st, r = ask(srv, "POST", "/api/admin/dataset/add", dict(new, **change), **boss)
        check("refused: " + what, st == 400 and word in r.get("error", ""), (st, r))
    check("nothing was written", sorted(os.listdir(os.path.join(cat, "datasets"))) == ["cam-a.toml", "cam-b.toml", "cam-c.toml"])

    st, r = ask(srv, "POST", "/api/admin/dataset/add", new, **boss)
    check("added", st == 200 and r["id"] == "new-one", (st, r))
    st, d = ask(srv, "GET", "/api/dataset?id=new-one")
    check("... a visitor sees it at once, with its sessions", st == 200 and [s["id"] for s in d["sessions"]] == ["n1", "n2"] and d["sessions"][0]["frames"] > 0, (st, d))
    doc = tomllib.load(open(os.path.join(cat, "datasets/new-one.toml"), "rb"))
    check("... its paths are relative to the data root", doc["path"] == "more" and [s["path"] for s in doc["sessions"]] == ["n1", "n2"], doc)
    a, b = index.read(cat)[0], index.build(cat)
    check("... the index is the one catalog.py index makes", a["datasets"] == json.loads(json.dumps(b["datasets"])))
    st, r = ask(srv, "POST", "/api/admin/dataset/add", dict(new, id="closed", sessions=[{"path": "single", "id": "s"}]), **boss)
    check("a folder that is not there is refused", st == 400, r)

    rm = lambda did, confirm, **h: ask(srv, "POST", "/api/admin/dataset/remove", {"d": did, "confirm": confirm}, **(h or boss))
    check("removed only when its id is written", rm("new-one", "")[0] == 400 and rm("new-one", "cam-a")[0] == 400 and rm("none", "none")[0] == 404)
    st, r = rm("new-one", "new-one")
    check("removed: its address does not exist any more", st == 200 and ask(srv, "GET", "/api/dataset?id=new-one")[0] == 404
          and ask(srv, "GET", "/d/new-one")[0] == 404, (st, r))
    kept = r["kept"]
    check("... its description is kept", os.path.isfile(os.path.join(cat, "removed", kept)) and not os.path.exists(os.path.join(cat, "datasets/new-one.toml")))
    check("... its recordings are where they were", os.path.isdir(os.path.join(root, "more/n1")))
    st, r = ask(srv, "POST", "/api/admin/dataset/add", new, **boss)
    check("its id is not given to another dataset", st == 400 and "restore" in r["error"], r)
    st, r = ask(srv, "GET", "/api/admin", **boss)
    check("an admin sees what was removed, a validator does not", [x["id"] for x in r["removed"]] == ["new-one"] and "removed" not in ask(srv, "GET", "/api/admin", X_U="val")[1])
    check("put back: only what is in removed/", all(ask(srv, "POST", "/api/admin/dataset/restore", {"name": n}, **boss)[0] in (400, 404)
                                                 for n in ("../catalog.toml", "x", None, "new-one.20200101T000000Z.toml")))
    st, r = ask(srv, "POST", "/api/admin/dataset/restore", {"name": kept}, **boss)
    check("put back, as it was", st == 200 and tomllib.load(open(os.path.join(cat, "datasets/new-one.toml"), "rb")) == doc
          and ask(srv, "GET", "/api/dataset?id=new-one")[0] == 200 and manage.removed(cat) == [], (st, r))
    check("all of it is in the audit log", [x["action"] for x in admin.read_log(cat, "audit")][:3] == ["dataset.restore", "dataset.remove", "dataset.add"])

    p = os.path.join(cat, "catalog.toml")
    was = open(p).read()
    open(p, "w").write("# a comment\n" + was)
    site = lambda k, v, h=boss: ask(srv, "POST", "/api/admin/site", {"key": k, "value": v}, **h)
    check("the title, the summary and the address of the site: an admin only", site("title", "X", {"X_U": "val"})[0] == 403 and site("title", "X", {})[0] == 403)
    check("... changed, seen at once", site("title", 'My "site"')[0] == 200 and site("summary", "")[0] == 200 and site("url", "https://m.example.org/")[0] == 200
          and ask(srv, "GET", "/api/catalog")[1]["title"] == 'My "site"')
    now = tomllib.load(open(p, "rb"))
    check("... in catalog.toml, the rest as it was", now == {"title": 'My "site"', "data_roots": ["../data"], "url": "https://m.example.org"} and open(p).read().startswith("# a comment\n"), now)
    check("... the index is the one catalog.py index makes", {k: v for k, v in index.read(cat)[0]["catalog"].items()} == index.build(cat)["catalog"])
    check("... the data folders and the accounts: never from the site", all(site(k, v)[0] == 400 for k, v in
          (("data_roots", ["/"]), ("accounts", {}), ("cache", "/tmp"), ("title", ""), ("title", "a\nb"), ("url", "javascript:x"), ("url", 3), (None, "x"))) and tomllib.load(open(p, "rb")) == now)
    open(p, "w").write(was)
    index.write(index.build(cat))

    real = index.write
    index.write = lambda idx: (_ for _ in ()).throw(OSError(28, "full"))
    try:
        st = rm("new-one", "new-one")[0], ask(srv, "POST", "/api/admin/dataset/add", dict(new, id="other", sessions=[{"path": "alone", "id": "x"}]), **boss)[0]
    finally:
        index.write = real
    check("a disk that is full: nothing is done by half", st == (500, 500) and os.path.isfile(os.path.join(cat, "datasets/new-one.toml"))
          and not os.path.exists(os.path.join(cat, "datasets/other.toml")) and manage.removed(cat) == [], st)
    manage.BUSY.acquire()
    check("one at a time", "another dataset" in rm("new-one", "new-one")[1].get("error", ""))
    manage.BUSY.release()

    two = os.path.join(tmp, "data2")
    shutil.copytree(os.path.join(data, "alone"), os.path.join(two, "alone"))
    p = os.path.join(cat, "catalog.toml")
    text = open(p).read().replace('["../data"]', '["../data", "../data2"]')
    open(p, "w").write(text)
    index.write(index.build(cat))
    did = manage.add(cat, dict(new, id="second-disk", root=os.path.realpath(two), sessions=[{"path": "alone", "id": "x"}]), "boss")
    m = model.load(cat)["datasets"][did]
    check("a folder that exists under two data roots: the one chosen is published", m["sessions"][0]["folder"] == os.path.join(os.path.realpath(two), "alone"), m)

    web.prepare(cat, dev_roles=True)
    check("--dev-roles, this machine: allowed", ask(srv, "GET", "/api/admin/folders", X_Catalog_Role="admin")[0] == 200)
    real, web.Handler.not_local = web.Handler.not_local, lambda self: (setattr(self, "client_address", ("192.0.2.1", 1)), real(self))[1]
    check("--dev-roles, another machine: refused", ask(srv, "GET", "/api/admin/folders", X_Catalog_Role="admin")[0] == 403
          and ask(srv, "POST", "/api/admin/dataset/remove", {"d": "cam-c", "confirm": "cam-c"}, X_Catalog_Role="admin")[0] == 403)
    web.Handler.not_local = real
    srv.shutdown()
    srv.server_close()


def main():
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="manage_test_"))
    data = os.path.join(tmp, "data")
    try:
        os.makedirs(os.path.join(tmp, "src"))
        data, cat = tc.make(tmp)
        for rel in ("more/n1", "more/n2", "alone"):
            shutil.copytree(os.path.join(data, "isolated/cam_c/n1"), os.path.join(data, rel))
        os.makedirs(os.path.join(data, ".hidden"))
        os.symlink("/etc", os.path.join(data, "link"))
        tc.chmod_tree(data, False)
        before = tc.fingerprint(data)
        test_setup(tmp, data)
        test_manage(tmp, data, cat)
        check("the data did not change by a byte", tc.fingerprint(data) == before)
    finally:
        tc.chmod_tree(tmp, True)
        shutil.rmtree(tmp)
    print("%d checks, %d failed" % (COUNT[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
