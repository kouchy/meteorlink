#!/usr/bin/env python3
"""The roles of MeteorLink Campaign (meteorlink/roles.py): the operator password and its file, the open mode, who may
call a route, the logins and their limits. Standard library only, nothing is started.

    python3 dev/test_roles.py
"""

import json
import os
import stat
import sys
import tempfile
import time
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from meteorlink import roles  # noqa: E402

FAIL = N = 0


def check(what, ok, got=None):
    global FAIL, N
    N += 1
    print(("ok   " if ok else "FAIL ") + what + ("" if ok or got is None else "   (got %r)" % (got,)))
    FAIL += not ok


def cookie(sid):
    return "%s=%s" % (roles.COOKIE, sid)


roles.FAIL_DELAY_S = 0   # the delay after a wrong password: not waited for here

# --- the password and its file ------------------------------------------------------------------------------------- #
rec = roles.hash_password("correct horse")
check("a password is stored as a salted hash, never as it is", "correct horse" not in json.dumps(rec) and len(rec["salt"]) == 32, rec)
check("the right password is accepted, another one refused", roles.check_password(rec, "correct horse") and not roles.check_password(rec, "wrong"))
check("two hashes of one password differ (the salt)", roles.hash_password("correct horse")["hash"] != rec["hash"])
check("a record that cannot be read is refused, not an error",
      not roles.check_password({}, "x") and not roles.check_password({"algo": "md5", "salt": "00", "hash": "00"}, "x")
      and not roles.check_password(dict(rec, salt="not hex"), "correct horse"))
check("a password too short, too long or not a text is refused", all(roles.password_error(p) for p in ("abc", "x" * 129, None, 1234))
      and roles.password_error("abcd") is None)
check("a name: printable characters, single spaces, at most %d" % roles.NAME_MAX,
      roles.clean_name("  Jane \t  Doe\x07 ") == "Jane Doe" and len(roles.clean_name("x" * 80)) == roles.NAME_MAX and roles.clean_name(3) == "")

with tempfile.TemporaryDirectory() as d:
    path = os.path.join(d, "state", "operator_password.json")
    r = roles.Roles(path)
    check("no password file: open mode", not r.enabled())
    who = r.identify("")
    check("open mode: a browser without a cookie gets one and may do everything", who["new"] and who["operator"] and who["name"] is None, who)
    check("open mode: every POST is allowed", r.may(who, "POST", "/api/start") and r.may(who, "GET", "/api/status"))
    check("open mode: a label is signed with the name the page gives", r.author(who, "  Jane   Doe ") == "Jane Doe" and r.author(who) is None)
    code, ans, sid = r.set_password(who, {"password": "correct horse", "name": "Jane"})
    check("open mode: the first password is never set from the page (403, the command to run)",
          code == 403 and ans.get("need") == "machine" and roles.FIRST_PASSWORD_CMD in ans["error"] and not r.enabled(), (code, ans))
    code, ans, sid = r.login(who, "10.0.0.2", {"password": "x", "name": "Jane"})
    check("open mode: nothing to log in to (400)", code == 400, (code, ans))

    try:
        roles.write_password_file(path, "abc")
        refused = False
    except ValueError:
        refused = True
    check("a password too short is not written", refused and not os.path.exists(path))
    roles.write_password_file(path, "correct horse")
    mode = stat.S_IMODE(os.stat(path).st_mode)
    check("the password file: mode 0600, a hash and its date, no temporary file left",
          mode == 0o600 and "correct horse" not in open(path).read() and "set_utc" in json.load(open(path))
          and os.listdir(os.path.dirname(path)) == ["operator_password.json"], oct(mode))
    check("the file is seen without a restart: the roles are enforced", r.enabled())

    # --- observers and operators ----------------------------------------------------------------------------------- #
    obs = r.identify(cookie(who["sid"]))
    check("with a password, everybody arrives as an observer", not obs["operator"] and obs["name"] is None and not obs["new"], obs)
    check("an observer reads, and may call only the POST routes open to all",
          r.may(obs, "GET", "/api/status") and not r.may(obs, "POST", "/api/start") and not r.may(obs, "POST", "/api/auth/password")
          and all(r.may(obs, "POST", p) for p in roles.OPEN_POST))
    code, ans, sid = r.login(obs, "10.0.0.2", {"password": "wrong", "name": "Jane"})
    check("a wrong password: 403, no token", code == 403 and sid is None and ans.get("field") == "password", (code, ans))
    code, ans, sid = r.login(obs, "10.0.0.2", {"password": "correct horse", "name": "  "})
    check("the right password without a name: 400 (the name signs the labels)", code == 400 and ans.get("field") == "name" and sid is None, (code, ans))
    code, ans, sid = r.login(obs, "10.0.0.2", {"password": "correct horse", "name": "Jane"})
    check("the right password and a name: operator, with a NEW token", code == 200 and sid and sid != obs["sid"], (code, ans))
    jane = r.identify(cookie(sid))
    check("the operator is known by her cookie, the token of before the login is not",
          jane["operator"] and jane["name"] == "Jane" and not r.identify(cookie(obs["sid"]))["operator"], jane)
    check("an operator may call every POST, and signs with her name whatever the page says",
          r.may(jane, "POST", "/api/start") and r.author(jane, "Somebody Else") == "Jane")
    check("the Set-Cookie: HttpOnly and SameSite=Strict", "HttpOnly" in r.cookie(sid) and "SameSite=Strict" in r.cookie(sid) and sid in r.cookie(sid))

    other = r.identify("")
    code, ans, sid2 = r.login(other, "10.0.0.3", {"password": "correct horse", "name": "JANE"})
    check("a name used by a connected operator is refused (409), whatever its case", code == 409 and sid2 is None, (code, ans))
    code, ans, sid2 = r.login(other, "10.0.0.3", {"password": "correct horse", "name": "Paul"})
    check("several operators at the same time", code == 200 and r.identify(cookie(sid2))["name"] == "Paul" and r.identify(cookie(sid))["name"] == "Jane")
    pres = r.presence(r.identify(cookie(sid2)))
    check("the presence lists both operators", sorted(o["name"] for o in pres.get("operators", [])) == ["Jane", "Paul"], pres)

    # --- wrong passwords: counted per address ---------------------------------------------------------------------- #
    bad = r.identify("")
    codes = [r.login(bad, "10.0.0.9", {"password": "wrong %d" % i, "name": "X"})[0] for i in range(roles.FAIL_MAX + 1)]
    check("%d wrong passwords from one address, then a pause (429)" % roles.FAIL_MAX, codes == [403] * roles.FAIL_MAX + [429], codes)
    code, ans, _ = r.login(bad, "10.0.0.9", {"password": "correct horse", "name": "X"})
    check("during the pause the right password waits too, and the answer says for how long", code == 429 and ans.get("retry_after", 0) > 0, (code, ans))
    check("another address is not slowed down", r.login(bad, "10.0.0.10", {"password": "correct horse", "name": "Zoe"})[0] == 200)

    # --- log out, change, remove ----------------------------------------------------------------------------------- #
    code, ans, sid3 = r.logout(r.identify(cookie(sid2)))
    check("log out: an observer again, with another token", code == 200 and sid3 != sid2 and not r.identify(cookie(sid3))["operator"]
          and not r.identify(cookie(sid2))["operator"])
    jane = r.identify(cookie(sid))
    code, ans, _ = r.set_password(jane, {"password": "abc"})
    check("an operator cannot set a password too short (400)", code == 400 and ans.get("field") == "password", (code, ans))
    code, ans, sid4 = r.set_password(jane, {"password": "another one"})
    check("an operator changes the password: she stays operator, with a new token", code == 200 and r.identify(cookie(sid4))["name"] == "Jane", (code, ans))
    check("the old password is refused, the new one accepted",
          r.login(r.identify(""), "10.0.0.20", {"password": "correct horse", "name": "Ann"})[0] == 403
          and r.login(r.identify(""), "10.0.0.21", {"password": "another one", "name": "Ann"})[0] == 200)
    code, ans, _ = r.set_password(r.identify(cookie(sid4)), {"password": ""})
    check("an empty password removes it: the file goes, open mode again", code == 200 and not os.path.exists(path) and not r.enabled()
          and r.identify("")["operator"], (code, ans))
    check("another path is not a route of the roles", r.post("/api/start", who, "10.0.0.2", {}) is None)

mem = roles.Roles(None, "demo password")
check("a password kept in memory only (the local demo): the roles are enforced, nothing is written", mem.enabled() and not mem.identify("")["operator"])

# The clock of the machine may be set by hand, by months, while people are connected (Machine, manual time source).
T = 5000.0   # (a time of the monotonic clock, as the roles read it)
month = 30 * 86400.0
wall = time.time()
code, ans, sid = mem.login(mem.identify("", now=T), "10.0.0.30", {"password": "demo password", "name": "Jane"}, now=T)
ck = "%s=%s" % (roles.COOKIE, sid)
ops = mem.presence(mem.identify(ck, now=T + 90), now=T + 90)["operators"]
check("the date of a login shown: the clock of the machine, less the time passed since", [o["name"] for o in ops] == ["Jane"]
      and wall - 91 <= ops[0]["since"] <= time.time() - 89, ops)
for jump in (month, -month, 3600.0):
    with mock.patch.object(roles.time, "time", lambda: wall + jump):   # the clock jumps; the monotonic one goes on
        jane = mem.identify(ck, now=T + 120)
        ops = mem.presence(jane, now=T + 120)["operators"]
    check("the clock jumps by %+d h: the operator stays logged in, and the date of the login follows the clock" % (jump / 3600), jane["name"] == "Jane"
          and ops == [{"name": "Jane", "since": int(wall + jump - 120)}] and mem.clients[sid]["seen"] == T + 120, (jane, ops))
check("... and the sessions still end by the time that really passed", mem.identify(ck, now=T + 120 + roles.SESSION_IDLE_S)["name"] == "Jane"
      and not mem.identify(ck, now=T + 121 + 2 * roles.SESSION_IDLE_S)["operator"])
src = open(roles.__file__).read()
check("the roles keep and compare no time read on the clock of the machine", src.count("time.time()") == 1 and "wall = time.time()" in src)

print("%d checks, %d failed" % (N, FAIL))
sys.exit(1 if FAIL else 0)
