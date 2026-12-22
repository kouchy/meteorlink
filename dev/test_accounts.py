#!/usr/bin/env python3
"""Tests of the accounts of MeteorLink Catalog (meteorlink/catalog/accounts.py): the login from the front server, the
groups from the LDAP (a mock directory of ldap3, as the one of the laboratory: posixGroup and memberUid), the roles of
roles.toml, the rescue admin, and the site with them (what each role may see and do).

    python3 dev/test_accounts.py      # needs ldap3 (requirements.txt); said and skipped without it
"""

import importlib
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # dev/rms_fixture.py

from meteorlink.catalog import accounts  # noqa: E402

FAILED, COUNT = [], [0]


def check(what, ok, detail=None):
    COUNT[0] += 1
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, "" if ok or detail is None else "   " + str(detail)[:300]))
    if not ok:
        FAILED.append(what)


def refused(fn):
    try:
        fn()
    except (ValueError, accounts.AccountsError):
        return True
    return False


ROLES = """# roles of the tests
[admin]
users = ["boss"]
[validator]       # the team
groups = ["meteor"]
[annotator]
groups = ["interns"]
users = ["solo"]
"""


def mock_directory():
    """A directory like the laboratory's: groups under ou=Groups,dc=example,dc=org, posixGroup, memberUid = the login."""
    import ldap3
    srv = ldap3.Server("mock")
    conn = ldap3.Connection(srv, client_strategy=ldap3.MOCK_SYNC)
    for cn, members in (("meteor", ["alice", "bob"]), ("interns", ["carol", "bob"]), ("admins", ["alice", "eve"])):
        conn.strategy.add_entry("cn=%s,ou=Groups,dc=example,dc=org" % cn, {"objectClass": ["posixGroup"], "cn": cn, "memberUid": members,
                                                                  "gidNumber": 1000})
    conn.strategy.add_entry("uid=alice,ou=Users,dc=example,dc=org", {"objectClass": ["posixAccount"], "uid": "alice", "cn": "Alice"})
    conn.bind()
    return conn


def test_parse():
    r = accounts.parse_roles(ROLES)
    check("roles.toml: roles, users and groups read, comments allowed", r["admin"]["users"] == {"boss"} and r["validator"]["groups"] == {"meteor"}
          and r["annotator"] == {"users": {"solo"}, "groups": {"interns"}}, r)
    for what, text in [("an unknown role", "[king]\nusers = ['x']\n"), ("reader is no role to give", "[reader]\nusers = ['x']\n"),
                       ("a name with a space or a quote", "[admin]\nusers = [\"a b'\"]\n"), ("another key", "users = ['x']\n"),
                       ("not TOML (YAML, as before)", "roles:\n  admin: {users: [x]}\n"), ("a list for users", "[admin]\nusers = 'x'\n"), ("an unknown key", "[admin]\nwho = ['x']\n")]:
        check("roles.toml refused: " + what, refused(lambda: accounts.parse_roles(text)))
    check("roles.toml: a role with nobody is allowed", accounts.parse_roles("[admin]\n")["admin"] == {"users": set(), "groups": set()})


def test_ldap():
    conn = mock_directory()
    g = accounts.ldap_groups("ldap://ldap.example.org", "ou=Groups,dc=example,dc=org", "bob", connection=conn)
    check("LDAP: the groups of a login by memberUid (no memberOf)", g == {"meteor", "interns"}, g)
    check("LDAP: a login in no group", accounts.ldap_groups("", "ou=Groups,dc=example,dc=org", "zed", connection=conn) == set())
    check("LDAP: a login with filter characters is escaped, finds nothing", accounts.ldap_groups("", "ou=Groups,dc=example,dc=org", "*", connection=conn) == set())


def test_roles(tmp):
    folder = os.path.join(tmp, "acc")
    os.makedirs(folder)
    with open(os.path.join(folder, "roles.toml"), "w") as f:
        f.write(ROLES)
    conn, calls = mock_directory(), []

    def groups_of(login):
        calls.append(login)
        if login == "down":
            raise OSError("the directory cannot be reached")
        return accounts.ldap_groups("", "ou=Groups,dc=example,dc=org", login, connection=conn)

    a = accounts.Accounts(folder, {"header": "X-Remote-User", "ldap": "ldap://ldap.example.org", "groups_base": "ou=Groups,dc=example,dc=org",
                                   "rescue_admin": "rescue"}, groups_of)
    want = {"boss": "admin", "alice": "validator", "bob": "validator", "carol": "annotator", "solo": "annotator", "eve": "reader",
            "zed": "reader", "rescue": "admin", None: "visitor"}
    got = {k: a.role_of(k) for k in want}
    check("roles: the highest of the login and of its groups; none: reader; no login: visitor; rescue admin", got == want, got)
    n = len(calls)
    a.role_of("alice")
    check("roles: the groups of a login are kept a while (one search)", len(calls) == n, calls)
    check("roles: the directory down: no group (the lowest role), the error kept for the admins",
          a.role_of("down") == "reader" and "cannot be reached" in (a.status()["ldap_error"] or ""))
    check("identity: the header of the front server, from this machine only", a.login({"X-Remote-User": "alice"}, "127.0.0.1") == "alice"
          and a.login({"X-Remote-User": "alice"}, "::1") == "alice" and a.login({"X-Remote-User": "alice"}, "192.0.2.7") is None
          and a.login({"X-Remote-User": "al ice"}, "127.0.0.1") is None and a.login({"X-Remote-User": "x" * 80}, "127.0.0.1") is None
          and a.login({}, "127.0.0.1") is None)
    import time
    time.sleep(0.01)
    with open(os.path.join(folder, "roles.toml"), "w") as f:
        f.write("[emperor]\nusers = ['carol']\n")
    os.utime(os.path.join(folder, "roles.toml"), (time.time() + 5, time.time() + 5))
    check("roles: a roles.toml that cannot be used is not taken, the last good one stays, the error said",
          a.role_of("boss") == "admin" and "emperor" in (a.status()["roles_error"] or ""), a.status())
    with open(os.path.join(folder, "roles.toml"), "w") as f:
        f.write("[admin]\nusers = ['carol']\n")
    os.utime(os.path.join(folder, "roles.toml"), (time.time() + 10, time.time() + 10))
    check("roles: a new good roles.toml is taken at once", a.role_of("carol") == "admin" and a.role_of("boss") == "reader" and a.status()["roles_error"] is None)
    # a directory slow or down: one search for a login at a time, then a pause for everybody
    import threading as th
    slow_calls = []

    def slow(login):
        slow_calls.append(login)
        time.sleep(0.4)
        return {"Meteor"}

    b = accounts.Accounts(folder, {"header": "X-U", "ldap": "ldap://x", "groups_base": "dc=x"}, slow)
    with open(os.path.join(folder, "roles.toml"), "w") as f:
        f.write("[admin]\nusers = ['boss']\n[validator]\ngroups = ['METEOR']\n")
    os.utime(os.path.join(folder, "roles.toml"), (time.time() + 20, time.time() + 20))
    got = []
    ts = [th.Thread(target=lambda: got.append(b.role_of("ann"))) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    check("directory: six requests of one login at once make one search; group names without case", slow_calls == ["ann"] and got == ["validator"] * 6,
          (slow_calls, got))
    check("directory: a login whose own role is the highest is not looked up", b.role_of("boss") == "admin" and slow_calls == ["ann"])
    calls = []

    def down(login):
        calls.append(login)
        raise TimeoutError("no answer")

    b._groups_of = down
    b.cache["ann"] = (time.monotonic() - 2 * accounts.GROUPS_TTL, {"meteor"}, None)   # known, but old
    r1, r2, r3 = b.role_of("ann"), b.role_of("zoe"), b.role_of("ann")
    check("directory down: the groups known before are kept, and nobody asks it again for a while", r1 == r3 == "validator" and r2 == "reader"
          and calls == ["ann"] and "no answer" in (b.status()["ldap_error"] or ""), (r1, r2, r3, calls))
    # changed from the site: one role at a time, the rest as it was written
    p = os.path.join(folder, "edit.toml")
    with open(p, "w") as f:
        f.write(ROLES + '[validator2]\n')
    check("roles: a file the server does not take is not changed from the site", refused(lambda: accounts.set_role(p, "admin", ["x"], [])))
    with open(p, "w") as f:
        f.write(ROLES.replace('["boss"]', '[\n  "boss",   # the first\n]'))
    os.chmod(p, 0o600)
    before, after = accounts.set_role(p, "admin", ["boss", "ada"], ["meteorlink_admin"])
    with open(p) as f:
        t = f.read()
    check("roles: one role changed (a list over several lines too), the others and the comments as they were",
          before == {"users": ["boss"], "groups": []} and 'users = ["boss", "ada"]\ngroups = ["meteorlink_admin"]\n[validator]       # the team\n' in t
          and t.startswith("# roles of the tests\n") and t.endswith(ROLES.split("[validator]")[1]), t)
    check("roles: the file before kept as .bak, both as closed as it was", stat.S_IMODE(os.stat(p).st_mode) == stat.S_IMODE(os.stat(p + ".bak").st_mode) == 0o600)
    accounts.set_role(p, "admin", [], [])
    check("roles: a role taken from everybody", accounts.read_roles(p)[0]["admin"] == {"users": [], "groups": []}, accounts.read_roles(p))
    n = os.path.join(folder, "new.toml")
    with open(os.path.join(folder, "new.yaml"), "w") as f:
        f.write("roles: {}\n")
    check("roles: a .yaml of before without its .toml is said, never dropped in silence", "new.yaml" in (accounts.read_roles(n)[1] or "")
          and "new.yaml" in (accounts.Accounts(folder, {"header": "X-U", "roles": "new.toml"}).error or ""))
    accounts.set_role(n, "validator", ["ann"], [])
    check("roles: a file made from the site", accounts.read_roles(n) == ({"validator": {"users": ["ann"], "groups": []}}, None), accounts.read_roles(n))
    # the secret of the front server
    sec = os.path.join(folder, "proxy.secret")
    with open(sec, "w") as f:
        f.write("0123456789abcdef-secret\n")
    os.chmod(sec, 0o644)
    check("[accounts] refused: a proxy secret others may read", refused(lambda: accounts.Accounts(folder, {"header": "X-U", "proxy_secret_file": "proxy.secret"})))
    os.chmod(sec, 0o600)
    c = accounts.Accounts(folder, {"header": "X-U", "proxy_secret_file": "proxy.secret"})
    check("identity: with a proxy secret, a login is taken only with it (a local process cannot say one)",
          c.login({"X-U": "alice", "X-Catalog-Proxy": "0123456789abcdef-secret"}, "127.0.0.1") == "alice"
          and c.login({"X-U": "alice"}, "127.0.0.1") is None and c.login({"X-U": "alice", "X-Catalog-Proxy": "wrong"}, "127.0.0.1") is None)
    with open(sec, "w") as f:
        f.write("short")
    check("[accounts] refused: a proxy secret too short", refused(lambda: accounts.Accounts(folder, {"header": "X-U", "proxy_secret_file": "proxy.secret"})))
    big = os.path.join(folder, "big.toml")
    with open(big, "w") as f:
        f.write("[admin]\nusers = ['boss']\n" + "# x\n" * (accounts.ROLES_MAX // 4 + 10))
    d = accounts.Accounts(folder, {"header": "X-U", "roles": "big.toml"})
    check("roles.toml larger than the limit is refused, never read in part", d.role_of("boss") == "reader" and "larger" in (d.error or ""), d.error)
    check("roles.toml: users = 0 is refused (not an empty list)", refused(lambda: accounts.parse_roles("[admin]\nusers = 0\n")))
    check("catalog.toml that cannot be read: no accounts here (the reading of the catalog says why)", accounts.from_catalog(os.path.join(folder, "nowhere")) is None)
    tf = os.path.join(folder, "nosecret")
    os.makedirs(tf, exist_ok=True)
    with open(os.path.join(tf, "catalog.toml"), "w") as f:
        f.write('[accounts]\nheader = "X-U"\n')
    check("[accounts] refused without proxy_secret_file (a front server passing the header on would make anyone admin)",
          refused(lambda: accounts.from_catalog(tf)))
    with open(os.path.join(tf, "catalog.toml"), "w") as f:
        f.write('[accounts]\nheader = "X-U"\nno_proxy_secret = "%s"\n' % accounts.NO_SECRET)
    check("... unless said in words (no_proxy_secret)", accounts.from_catalog(tf) is not None)
    for what, conf in [("no header", {}), ("an ldap address with a path", {"header": "X-U", "ldap": "ldap://h/", "groups_base": "dc=x"}),
                       ("ldap_ca without ldaps", {"header": "X-U", "ldap": "ldap://h", "groups_base": "dc=x", "ldap_ca": "/etc/hosts"}),
                       ("a login address to another host (//host)", {"header": "X-U", "login_url": "//evil.example/x"}), ("a header not X-", {"header": "Remote-User"}), ("ldap without groups_base", {"header": "X-U", "ldap": "ldap://x"}),
                       ("an unknown key", {"header": "X-U", "password": "x"}), ("a rescue admin that is no login", {"header": "X-U", "rescue_admin": "a b"}),
                       ("a logout address elsewhere in http", {"header": "X-U", "logout_url": "http://evil.example/"}),
                       ("a roles file elsewhere", {"header": "X-U", "roles": "../roles.toml"})]:
        check("[accounts] refused: " + what, refused(lambda: accounts.Accounts(folder, conf)))


def get(base, path, headers=None, body=None):
    h = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h.update({"Content-Type": "application/json"})
    rq = urllib.request.Request(base + path, data=data, headers=h, method="POST" if body is not None else "GET")
    try:
        r = urllib.request.urlopen(rq, timeout=20)
    except urllib.error.HTTPError as e:
        r = e
    return r.status if hasattr(r, "status") else r.code, r.read()


def test_site(tmp):
    from http.server import ThreadingHTTPServer
    from meteorlink.catalog import admin, index, web
    cat, data = os.path.join(tmp, "catalog"), os.path.join(tmp, "data")
    os.makedirs(os.path.join(cat, "datasets"))
    import rms_fixture
    old = 1797195600.0 - 3600
    for st in ("st0", "st1"):
        rms_fixture.night(os.path.join(data, st), files=2, w=96, h=72, seed=int(st[-1]) + 3)   # two different nights
        for n in os.listdir(os.path.join(data, st)):   # settled: read as a whole night
            os.utime(os.path.join(data, st, n), (old, old))
    for oid, vis, st in (("pub", '"public"', "st0"), ("team", '["meteor"]', "st1")):
        with open(os.path.join(cat, "datasets", oid + ".toml"), "w") as f:
            f.write('title = "Dataset %s"\nformat = "rms-ff"\npath = "."\nvisibility = %s\nlicense = "CC-BY-4.0"\nowners = ["tests"]\n'
                    '[[sessions]]\nid = "n1"\npath = "%s"\n' % (oid, vis, st))
    with open(os.path.join(cat, "catalog.toml"), "w") as f:
        f.write('title = "Accounts test"\ndata_roots = ["%s"]\n[accounts]\nheader = "X-Remote-User"\nldap = "ldap://ldap.example.org"\n'
                'groups_base = "ou=Groups,dc=example,dc=org"\nrescue_admin = "rescue"\nlogin_url = "/login"\nlogout_url = "/logout"\n'
                'no_proxy_secret = "%s"\n' % (data, accounts.NO_SECRET))
    with open(os.path.join(cat, "catalog.toml")) as f:
        t = f.read()
    with open(os.path.join(cat, "catalog.toml"), "w") as f:   # the address of the site, above [accounts]
        f.write(t.replace("[accounts]", 'url = "https://catalog.example.org"\n[accounts]'))
    with open(os.path.join(cat, "roles.toml"), "w") as f:
        f.write(ROLES)
    import subprocess
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    subprocess.run([sys.executable, os.path.join(root, "catalog.py"), "fingerprint", cat], capture_output=True)
    index.write(index.build(cat))
    conn = mock_directory()
    acc = accounts.from_catalog(cat, lambda login: accounts.ldap_groups("", "ou=Groups,dc=example,dc=org", login, connection=conn))
    check("prepare: --dev-roles and [accounts] together are refused", refused(lambda: web.prepare(cat, dev_roles=True, accounts_=acc)))
    web.prepare(cat, accounts_=acc)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    U = lambda login: {"X-Remote-User": login, "Origin": base} if login else {"Origin": base}
    try:
        c0 = json.loads(get(base, "/api/catalog")[1])
        check("site: a visitor, the address to sign in; no dev roles", c0["account"] == {"login": None, "role": "visitor", "name": None, "login_url": "/login", "logout_url": "/logout"}
              and c0["dev_roles"] is False and c0["proposals"] is True, c0.get("account"))
        c1 = json.loads(get(base, "/api/catalog", U("alice"))[1])
        check("site: a signed-in account and its role", c1["account"]["login"] == "alice" and c1["account"]["role"] == "validator", c1["account"])
        check("site: the role a page says is not taken with accounts", get(base, "/api/admin", {"X-Catalog-Role": "admin"})[0] == 404)
        for who, code in [(None, 404), ("eve", 404), ("carol", 404), ("alice", 200), ("boss", 200), ("rescue", 200)]:
            check("site: the administration for %s: %d" % (who or "a visitor", code), get(base, "/api/admin", U(who))[0] == code)
        check("site: the page /admin exists (the page says who may)", get(base, "/admin")[0] == 200)
        ids = lambda who: sorted(d["id"] for d in json.loads(get(base, "/api/catalog", U(who))[1])["datasets"])
        seen = {who: ids(who) for who in (None, "eve", "carol", "alice", "boss")}
        check("visibility: a dataset of the group meteor exists for its accounts and the admins only", seen == {
            None: ["pub"], "eve": ["pub"], "carol": ["pub"], "alice": ["pub", "team"], "boss": ["pub", "team"]}, seen)
        for path in ("/api/dataset?id=team", "/api/session?d=team&s=n1", "/api/replay/frame.png?d=team&s=n1&g=3", "/api/thumb.png?d=team",
                     "/api/manifest?d=team", "/d/team"):
            codes = (get(base, path)[0], get(base, path, U("eve"))[0], get(base, path, U("alice"))[0])
            check("visibility: %s: 404 for a visitor and an account of another group, 200 for the group" % path,
                  codes[0] == codes[1] == 404 and codes[2] == 200, codes)
        fp = json.loads(get(base, "/api/dataset?id=team", U("alice"))[1])["sessions"][0].get("fingerprint", "")
        ff = sorted(n for n in os.listdir(os.path.join(data, "st1")) if n.startswith("FF_"))[0]
        got = (get(base, "/f/team/n1/" + ff)[0], get(base, "/f/team/n1/" + ff, U("alice"))[0], bool(fp),
               fp and get(base, "/h/" + fp.split(":")[-1][:16])[0])
        check("visibility: its files and its fingerprint do not exist for a visitor", got == (404, 200, True, 404), (got, fp))
        check("visibility: a public dataset stays public", get(base, "/f/pub/n1/" + ff)[0] == 200)
        A = json.loads(get(base, "/api/admin", U("alice"))[1])
        check("site: a validator sees its role, not the accounts (an admin's)", A["role"] == "validator" and A["who"] == "alice" and "accounts" not in A)
        A = json.loads(get(base, "/api/admin", U("boss"))[1])
        check("site: an admin sees the roles and the state of the directory", A["accounts"]["roles"]["validator"]["groups"] == ["meteor"]
              and A["accounts"]["rescue_admin"] == "rescue" and A["accounts"]["ldap_error"] is None, A["accounts"])
        r = get(base, "/api/admin/request", U("carol"), {"d": "x", "session": "y", "fmdt": {}})
        check("site: an FMDT request is a validator's: an annotator gets a 403 that says so", r[0] == 403 and b"validator" in r[1], r)
        r = get(base, "/api/admin/request", U("alice"), {"d": "x", "session": "y", "fmdt": {}})
        check("site: a validator's request goes past the role (here: no such dataset)", r[0] == 404, r)
        r = get(base, "/api/admin/request", U("boss"), {"d": "x", "session": "y", "fmdt": {}})
        check("site: an admin's request goes past the role (here: no such dataset)", r[0] == 404, r)
        r = get(base, "/api/admin/proposal/remove", U("alice"), {"ids": ["p20261219T000000Z-00000000"]})
        check("site: a validator decides on proposals", r[0] == 200, r)
        r = get(base, "/api/admin/proposal/remove", dict(U("alice"), Origin="https://catalog.example.org"), {"ids": []})
        r2 = get(base, "/api/admin/proposal/remove", dict(U("alice"), Origin="https://evil.example"), {"ids": []})
        check("site: behind a front server, a POST from the address of the site (url) passes, from another one not",
              r[0] != 403 and r2[0] == 403, (r, r2))
        rq = urllib.request.Request(base + "/api/catalog", headers=U("alice"))
        check("site: with accounts, an answer is never kept by a cache between (private, no-store)",
              urllib.request.urlopen(rq, timeout=10).headers.get("Cache-Control") == "private, no-store")
        r = get(base, "/api/admin/proposal/remove", U("carol"), {"ids": ["p20261219T000000Z-00000000"]})
        check("site: an annotator does not (403)", r[0] == 403, r)
        rq = urllib.request.Request(base + "/api/admin", headers={"X-Remote-User": "boss"})
        rq.add_header("X-Forwarded-For", "192.0.2.1")
        check("site: the login header is taken from this machine (the front server) only: it is here (a local test)",
              urllib.request.urlopen(rq, timeout=10).status == 200)
        h = web.Handler.__new__(web.Handler)
        h.headers, h.client_address = {"X-Remote-User": "boss"}, ("192.0.2.9", 4000)
        check("site: ... and not from another machine (a visitor who writes the header himself)", h.login() is None and h.role() == "visitor")
        os.makedirs(os.path.join(cat, "proposals"), exist_ok=True)
        with open(os.path.join(cat, "proposals", "p20261219T000000Z-0000abcd.json"), "w") as fo:
            fo.write("{}")
        r = get(base, "/api/admin/proposal/remove", U("alice"), {"ids": ["p20261219T000000Z-0000abcd"]})
        log = admin.read_log(cat, "audit")
        check("site: the audit log names the login that acted", r[0] == 200 and log and log[0].get("who") == "alice"
              and log[0].get("action") == "proposal.remove", (r, log[:1]))
        # the work of a dataset a validator may not see: its requests, runs and proposals do not exist for them
        with open(os.path.join(cat, "roles.toml"), "w") as fo:
            fo.write(ROLES.replace('groups = ["meteor"]', 'groups = ["meteor"]\nusers = ["dave"]'))
        rq = {"id": "r20261219T000000Z-0000beef", "dataset": "team", "session": "n1", "state": "done", "note": "embargoed", "who": "alice"}
        os.makedirs(os.path.join(cat, "requests"), exist_ok=True)
        admin.write_json(os.path.join(cat, "requests"), rq["id"] + ".json", rq)
        os.makedirs(os.path.join(cat, "runs", rq["id"]), exist_ok=True)
        with open(os.path.join(cat, "runs", rq["id"], "run.json"), "w") as fo:
            fo.write("{}")
        pid = "p20261219T000000Z-0000beef"
        with open(os.path.join(cat, "proposals", pid + ".json"), "w") as fo:
            json.dump({"id": pid, "dataset": "team", "session": "n1", "state": "waiting"}, fo)
        Ad, Aa = json.loads(get(base, "/api/admin", U("dave"))[1]), json.loads(get(base, "/api/admin", U("alice"))[1])
        check("visibility: the requests of a dataset seen by the group only, not by a validator outside it",
              rq["id"] in [r["id"] for r in Aa["requests"]] and rq["id"] not in [r["id"] for r in Ad["requests"]], (Ad["role"], len(Ad["requests"])))
        check("visibility: ... nor its proposals", all(p.get("dataset") != "team" for p in Ad["proposals"]))
        check("visibility: ... nor the files of its runs, nor a proposal of it (404)",
              get(base, "/api/admin/run?id=%s&f=run.json" % rq["id"], U("dave"))[0] == 404
              and get(base, "/api/admin/run?id=%s&f=run.json" % rq["id"], U("alice"))[0] == 200
              and get(base, "/api/admin/proposal?id=" + pid, U("dave"))[0] == 404)
        check("logs and requests: for the catalog and its group only", stat.S_IMODE(os.stat(os.path.join(cat, "logs")).st_mode) & 0o007 == 0
              and stat.S_IMODE(os.stat(os.path.join(cat, "logs", "audit.jsonl")).st_mode) & 0o007 == 0
              and stat.S_IMODE(os.stat(os.path.join(cat, "requests", rq["id"] + ".json")).st_mode) & 0o007 == 0)
    finally:
        srv.shutdown()
        web.Handler.accounts = None
    notes = accounts.startup_notes(acc, "0.0.0.0")
    check("start: the server says where the login and the roles come from, and warns when it listens beyond this machine",
          "X-Remote-User" in notes[0] and any("0.0.0.0" in n for n in notes), notes)


def main():
    try:
        importlib.import_module("ldap3")
    except ImportError as e:
        print("skipped: %s (pip install -r requirements.txt)" % e)
        return 0
    tmp = tempfile.mkdtemp(prefix="catalog_accounts_")
    try:
        test_parse()
        test_ldap()
        test_roles(tmp)
        test_site(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("%d checks, %d failed" % (COUNT[0], len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
