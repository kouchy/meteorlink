#!/usr/bin/env python3
"""Tests of the accounts of MeteorLink Catalog (meteorlink/catalog/accounts.py): the login from the front server, the
groups from the LDAP (a mock directory of ldap3, as the one of the laboratory: posixGroup and memberUid), the roles of
roles.yaml, the rescue admin, and the site with them (what each role may see and do).

    python3 dev/test_accounts.py      # needs ruamel.yaml and ldap3 (requirements.txt); said and skipped without them
"""

import json
import os
import shutil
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
roles:
  admin:     {users: [boss]}
  validator: {groups: [meteor]}       # the team
  annotator: {groups: [interns], users: [solo]}
"""


def mock_directory():
    """A directory like the laboratory's: groups under ou=Groups,dc=dalek, posixGroup, memberUid = the login."""
    import ldap3
    srv = ldap3.Server("mock")
    conn = ldap3.Connection(srv, client_strategy=ldap3.MOCK_SYNC)
    for cn, members in (("meteor", ["alice", "bob"]), ("interns", ["carol", "bob"]), ("admins", ["alice", "eve"])):
        conn.strategy.add_entry("cn=%s,ou=Groups,dc=dalek" % cn, {"objectClass": ["posixGroup"], "cn": cn, "memberUid": members,
                                                                  "gidNumber": 1000})
    conn.strategy.add_entry("uid=alice,ou=Users,dc=dalek", {"objectClass": ["posixAccount"], "uid": "alice", "cn": "Alice"})
    conn.bind()
    return conn


def test_parse():
    r = accounts.parse_roles(ROLES)
    check("roles.yaml: roles, users and groups read, comments allowed", r["admin"]["users"] == {"boss"} and r["validator"]["groups"] == {"meteor"}
          and r["annotator"] == {"users": {"solo"}, "groups": {"interns"}}, r)
    for what, text in [("an unknown role", "roles:\n  king: {users: [x]}\n"), ("reader is no role to give", "roles:\n  reader: {users: [x]}\n"),
                       ("a name with a space or a quote", "roles:\n  admin: {users: [\"a b'\"]}\n"), ("another key", "roles: {}\nusers: [x]\n"),
                       ("not YAML", "roles: [\n"), ("a list for users", "roles:\n  admin: {users: x}\n"), ("an unknown key", "roles:\n  admin: {who: [x]}\n")]:
        check("roles.yaml refused: " + what, refused(lambda: accounts.parse_roles(text)))
    check("roles.yaml: a role with nobody is allowed", accounts.parse_roles("roles:\n  admin:\n")["admin"] == {"users": set(), "groups": set()})


def test_ldap():
    conn = mock_directory()
    g = accounts.ldap_groups("ldap://front.dalek", "ou=Groups,dc=dalek", "bob", connection=conn)
    check("LDAP: the groups of a login by memberUid (no memberOf)", g == {"meteor", "interns"}, g)
    check("LDAP: a login in no group", accounts.ldap_groups("", "ou=Groups,dc=dalek", "zed", connection=conn) == set())
    check("LDAP: a login with filter characters is escaped, finds nothing", accounts.ldap_groups("", "ou=Groups,dc=dalek", "*", connection=conn) == set())


def test_roles(tmp):
    folder = os.path.join(tmp, "acc")
    os.makedirs(folder)
    with open(os.path.join(folder, "roles.yaml"), "w") as f:
        f.write(ROLES)
    conn, calls = mock_directory(), []

    def groups_of(login):
        calls.append(login)
        if login == "down":
            raise OSError("the directory cannot be reached")
        return accounts.ldap_groups("", "ou=Groups,dc=dalek", login, connection=conn)

    a = accounts.Accounts(folder, {"header": "X-Remote-User", "ldap": "ldap://front.dalek", "groups_base": "ou=Groups,dc=dalek",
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
    with open(os.path.join(folder, "roles.yaml"), "w") as f:
        f.write("roles:\n  emperor: {users: [carol]}\n")
    os.utime(os.path.join(folder, "roles.yaml"), (time.time() + 5, time.time() + 5))
    check("roles: a roles.yaml that cannot be used is not taken, the last good one stays, the error said",
          a.role_of("boss") == "admin" and "emperor" in (a.status()["roles_error"] or ""), a.status())
    with open(os.path.join(folder, "roles.yaml"), "w") as f:
        f.write("roles:\n  admin: {users: [carol]}\n")
    os.utime(os.path.join(folder, "roles.yaml"), (time.time() + 10, time.time() + 10))
    check("roles: a new good roles.yaml is taken at once", a.role_of("carol") == "admin" and a.role_of("boss") == "reader" and a.status()["roles_error"] is None)
    for what, conf in [("no header", {}), ("a header not X-", {"header": "Remote-User"}), ("ldap without groups_base", {"header": "X-U", "ldap": "ldap://x"}),
                       ("an unknown key", {"header": "X-U", "password": "x"}), ("a rescue admin that is no login", {"header": "X-U", "rescue_admin": "a b"}),
                       ("a logout address elsewhere in http", {"header": "X-U", "logout_url": "http://evil.example/"}),
                       ("a roles file elsewhere", {"header": "X-U", "roles": "../roles.yaml"})]:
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
            f.write('title = "Dataset %s"\nformat = "rms-ff"\npath = "."\nvisibility = %s\nlicense = "CC-BY-4.0"\nowner = "tests"\n'
                    '[[sessions]]\nid = "n1"\npath = "%s"\n' % (oid, vis, st))
    with open(os.path.join(cat, "catalog.toml"), "w") as f:
        f.write('title = "Accounts test"\ndata_root = "%s"\n[accounts]\nheader = "X-Remote-User"\nldap = "ldap://front.dalek"\n'
                'groups_base = "ou=Groups,dc=dalek"\nrescue_admin = "rescue"\nlogin_url = "/login"\nlogout_url = "/logout"\n' % data)
    with open(os.path.join(cat, "roles.yaml"), "w") as f:
        f.write(ROLES)
    import subprocess
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    subprocess.run([sys.executable, os.path.join(root, "catalog.py"), "fingerprint", cat], capture_output=True)
    index.write(index.build(cat))
    conn = mock_directory()
    acc = accounts.from_catalog(cat, lambda login: accounts.ldap_groups("", "ou=Groups,dc=dalek", login, connection=conn))
    check("prepare: --dev-roles and [accounts] together are refused", refused(lambda: web.prepare(cat, dev_roles=True, accounts_=acc)))
    web.prepare(cat, accounts_=acc)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    U = lambda login: {"X-Remote-User": login, "Origin": base} if login else {"Origin": base}
    try:
        c0 = json.loads(get(base, "/api/catalog")[1])
        check("site: a visitor, the address to sign in; no dev roles", c0["account"] == {"login": None, "role": "visitor", "login_url": "/login", "logout_url": "/logout"}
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
        check("site: a validator sees its role, not the accounts (an admin's)", A["role"] == "validator" and A["who"] == "alice" and A["accounts"] is None)
        A = json.loads(get(base, "/api/admin", U("boss"))[1])
        check("site: an admin sees the roles and the state of the directory", A["accounts"]["roles"]["validator"]["groups"] == ["meteor"]
              and A["accounts"]["rescue_admin"] == "rescue" and A["accounts"]["ldap_error"] is None, A["accounts"])
        r = get(base, "/api/admin/request", U("alice"), {"d": "x", "session": "y", "fmdt": {}})
        check("site: an FMDT request is an admin's: a validator gets a 403 that says so", r[0] == 403 and b"admin" in r[1], r)
        r = get(base, "/api/admin/request", U("boss"), {"d": "x", "session": "y", "fmdt": {}})
        check("site: an admin's request goes past the role (here: no such dataset)", r[0] == 404, r)
        r = get(base, "/api/admin/proposal/remove", U("alice"), {"ids": ["p20261219T000000Z-00000000"]})
        check("site: a validator decides on proposals", r[0] == 200, r)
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
    finally:
        srv.shutdown()
        web.Handler.accounts = None
    notes = accounts.startup_notes(acc, "0.0.0.0")
    check("start: the server says where the login and the roles come from, and warns when it listens beyond this machine",
          "X-Remote-User" in notes[0] and any("0.0.0.0" in n for n in notes), notes)


def main():
    try:
        import ldap3  # noqa: F401
        import ruamel.yaml  # noqa: F401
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
