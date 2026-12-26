"""Roles of the dashboard: who may change things, who is connected, who signs the annotations.

Two roles: operator (everything) and observer (read only). Everybody arrives as observer; one becomes operator with
the operator password and a name (unique among the connected operators), used to sign the ground truth labels.
Several operators at the same time are allowed.

No password defined = open mode: everybody can do everything, as before the roles existed (a dashboard that is
updated keeps working at once). The password is stored as a salted hash (scrypt, else PBKDF2) in a file of mode 0600;
it is never logged nor returned. Sessions live in memory (a restart = the operators log in again); a browser is known
by a random token in an HttpOnly, SameSite=Strict cookie, which also counts the people connected.

The rule of the routes is default-deny: every POST is for operators, except the short list OPEN_POST.
Used by campaign.py (the routes of meteorlink/web.py) and by dev/mock_server.py (same behaviour on both). Standard library only.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time

COOKIE = "meteorlink_sid"
COOKIE_RE = re.compile(r"(?:^|;\s*)%s=([A-Za-z0-9_-]{20,64})(?:;|$)" % COOKIE)
COOKIE_MAX_AGE = 30 * 86400
PRESENCE_S = 25            # connected = seen in the last 25 s (the page asks the status every 0.5 to 10 s, ⚙ > Refresh)
SESSION_IDLE_S = 24 * 3600  # an operator that was not seen for a day logs in again
NAME_HOLD_S = 120          # a name stays taken that long after its operator was last seen (a page in a background tab
#                            is slowed down by the browser); after that, somebody else can take it (the old session ends)
FAIL_MAX, FAIL_WINDOW_S, FAIL_DELAY_S = 5, 60, 0.5   # wrong passwords: a delay each, then a pause, per client address
PW_MIN, PW_MAX, NAME_MAX = 4, 128, 24
FIRST_PASSWORD_CMD = "python3 campaign.py set-operator-password"
MAX_CLIENTS = 5000         # never more tokens in memory than this, whatever is sent

DENIED = {"error": "operator only", "need": "operator"}
# POST routes that everybody may call: log in, log out, and a check that changes nothing (options of the Start form)
OPEN_POST = frozenset(["/api/auth/login", "/api/auth/logout", "/api/start/check"])
AUTH_POST = ("/api/auth/login", "/api/auth/logout", "/api/auth/password")


def clean_name(v):
    """A name as it is stored and shown: printable, single spaces, at most NAME_MAX characters ('' = none)."""
    if not isinstance(v, str):
        return ""
    v = "".join(c for c in v if c.isprintable())
    return " ".join(v.split())[:NAME_MAX].strip()


def name_key(name):
    return clean_name(name).casefold()


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    if hasattr(hashlib, "scrypt"):
        rec = {"algo": "scrypt", "n": 1 << 14, "r": 8, "p": 1}
        h = hashlib.scrypt(password.encode(), salt=salt, n=rec["n"], r=rec["r"], p=rec["p"], dklen=32)
    else:  # a Python built without scrypt
        rec = {"algo": "pbkdf2_sha256", "iterations": 300000}
        h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rec["iterations"], dklen=32)
    rec.update(salt=salt.hex(), hash=h.hex())
    return rec


def check_password(rec, password):
    """Constant-time comparison of the hash; False for a record that cannot be read."""
    try:
        salt, want = bytes.fromhex(rec["salt"]), bytes.fromhex(rec["hash"])
        if rec.get("algo") == "scrypt":
            got = hashlib.scrypt(password.encode(), salt=salt, n=int(rec["n"]), r=int(rec["r"]), p=int(rec["p"]), dklen=len(want))
        elif rec.get("algo") == "pbkdf2_sha256":
            got = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(rec["iterations"]), dklen=len(want))
        else:
            return False
    except (KeyError, TypeError, ValueError, AttributeError):   # ValueError: also a password that cannot be encoded
        return False
    return hmac.compare_digest(got, want)


def password_error(password):
    if not isinstance(password, str) or not PW_MIN <= len(password) <= PW_MAX:
        return "the operator password must have %d to %d characters" % (PW_MIN, PW_MAX)
    try:
        password.encode()
    except UnicodeEncodeError:
        return "the operator password holds a character that cannot be stored"
    return None


def write_password_file(path, password):
    """Store the hash of the password (None or '': remove the file = open mode). File mode 0600, written atomically."""
    if not password:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    err = password_error(password)
    if err:
        raise ValueError(err)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(dict(hash_password(password), set_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())), f)
        f.flush()
        os.fsync(f.fileno())   # a power cut right after the rename must not leave an empty file: it would lock everybody out
    os.chmod(tmp, 0o600)   # also when the temporary file was already there with another mode
    os.replace(tmp, path)


class Roles:
    """path: the password file (None: the password is kept in memory only, as the local demo does)."""

    def __init__(self, path=None, password=None):
        self.path = path
        self.lock = threading.RLock()
        self.check_lock = threading.Lock()
        self.rec, self.sig = None, ()
        # Every time kept here (seen, since, fails; the "now" of the methods) is read on the monotonic clock: the clock of
        # the machine may be set by hand, by months, while people are connected. The date of a login is worked out when
        # it is shown (presence).
        self.clients = {}   # token -> {"seen": t, "name": operator name or None, "since": t of the login}
        self.fails = {}     # client address -> times of its wrong passwords
        self.fake = {"operators": [], "observers": 0}   # other people shown by the local demo (never on the real server)
        if password:
            self.rec = hash_password(password)

    # --- password --------------------------------------------------------------------------------------------------- #
    def _file_sig(self):
        try:
            st = os.stat(self.path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def _load(self):
        """Read the password file again when it changed (python3 campaign.py set-operator-password while it runs):
        a password changed from outside ends every operator session."""
        if not self.path:
            return
        sig = self._file_sig()
        if sig == self.sig:
            return
        rec = None
        if sig is not None:
            try:
                with open(self.path) as f:
                    rec = json.load(f)
            except (OSError, ValueError):
                rec = {}
            if not (isinstance(rec, dict) and rec.get("hash") and rec.get("salt")):
                rec = {"algo": "unreadable"}   # a damaged file never opens the dashboard: nobody logs in until it is set again
        if self.sig != () and rec != self.rec:
            self._drop_operators()
        self.rec, self.sig = rec, sig

    def enabled(self):
        """True when an operator password is defined (roles enforced), False in open mode."""
        with self.lock:
            self._load()
            return self.rec is not None

    def _store(self, password):
        if self.path:
            write_password_file(self.path, password)
            self.sig = self._file_sig()
            self.rec = None
            if password:
                with open(self.path) as f:
                    self.rec = json.load(f)
        else:
            if password and password_error(password):
                raise ValueError(password_error(password))
            self.rec = hash_password(password) if password else None

    def _drop_operators(self, keep=None):
        for sid, c in self.clients.items():
            if sid != keep:
                c["name"] = c["since"] = None

    # --- who is asking ---------------------------------------------------------------------------------------------- #
    def identify(self, cookie_header, now=None):
        """The client of a request, from its Cookie header. -> {"sid", "new", "operator", "name"}.
        new: no (valid) cookie came with the request, the answer must set one (cookie()). Such a client is not counted
        as connected until it comes back with its cookie: a script that polls the status without cookies is nobody."""
        now = now or time.monotonic()
        m = COOKIE_RE.search(cookie_header or "")
        with self.lock:
            enabled = self.enabled()
            self._prune(now)
            if not m:
                return {"sid": secrets.token_urlsafe(24), "new": True, "operator": not enabled, "name": None}
            sid = m.group(1)
            c = self.clients.get(sid)
            if c is None:   # unknown token (the dashboard restarted, or an invented one): an observer
                if len(self.clients) >= MAX_CLIENTS:
                    return {"sid": sid, "new": False, "operator": not enabled, "name": None}
                c = self.clients[sid] = {"seen": now, "name": None, "since": None}
            c["seen"] = now
            name = c["name"] if enabled else None
            return {"sid": sid, "new": False, "operator": bool(name) or not enabled, "name": name}

    def _prune(self, now):
        for sid in [s for s, c in self.clients.items() if now - c["seen"] > (SESSION_IDLE_S if c["name"] else 4 * PRESENCE_S)]:
            del self.clients[sid]
        for a in [a for a, t in self.fails.items() if not t or now - t[-1] > FAIL_WINDOW_S]:
            del self.fails[a]

    @staticmethod
    def cookie(sid):
        """Set-Cookie value. HttpOnly: the page script never sees the token; SameSite=Strict: another site cannot
        make the browser act with it. No Secure flag: the dashboard is served in plain HTTP on the campaign Wi-Fi."""
        return "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict" % (COOKIE, sid, COOKIE_MAX_AGE)

    def may(self, who, method, path):
        """Default-deny: a POST is for operators unless it is in OPEN_POST. GET routes only read."""
        return method != "POST" or path in OPEN_POST or who["operator"]

    def author(self, who, claimed=None):
        """Name that signs a ground truth change: the operator's name; in open mode, the name the page sends (or none)."""
        return who["name"] if self.enabled() else (clean_name(claimed) or None)

    # --- presence --------------------------------------------------------------------------------------------------- #
    def presence(self, who, now=None):
        now = now or time.monotonic()
        with self.lock:
            enabled = self.enabled()
            live = {s: c for s, c in self.clients.items() if now - c["seen"] <= PRESENCE_S}
            live.setdefault(who["sid"], {"seen": now, "name": None, "since": None})   # the one who asks is there
            wall = time.time()   # (the date of a login: the clock as it is now, less the time passed since)
            ops = [{"name": c["name"], "since": int(wall - (now - c["since"]))} for c in live.values() if c["name"]] if enabled else []
            fake = self.fake
            if enabled:
                ops += [dict(o) for o in fake["operators"]]
            ops.sort(key=lambda o: (o["since"] or 0, o["name"]))
            count = len(live) + len(fake["operators"]) + fake["observers"]
            return {"mode": "roles" if enabled else "open", "count": count, "operators": ops,
                    "observers": count - len(ops) if enabled else 0,
                    "me": {"role": "operator" if who["operator"] else "observer", "name": who["name"]}}

    # --- log in, log out, password ---------------------------------------------------------------------------------- #
    def _name_free(self, name, sid, now):
        """None when the name can be taken by sid, else the error. Sessions of that name not seen for NAME_HOLD_S end."""
        key = name_key(name)
        if any(name_key(o["name"]) == key for o in self.fake["operators"]):
            return "the name “%s” is already used by a connected operator: choose another one" % name
        for s, c in self.clients.items():
            if s != sid and c["name"] and name_key(c["name"]) == key:
                if now - c["seen"] <= NAME_HOLD_S:
                    return "the name “%s” is already used by a connected operator: choose another one" % name
                c["name"] = c["since"] = None
        return None

    def _become(self, who, name, now):
        """A new token at each login (the one of before the login is never promoted). -> the new token."""
        self.clients.pop(who["sid"], None)
        sid = secrets.token_urlsafe(24)
        self.clients[sid] = {"seen": now, "name": name, "since": now}
        return sid

    def login(self, who, addr, p, now=None):
        """-> (code, answer, token to set in the cookie or None)."""
        now = now or time.monotonic()
        if not self.enabled():
            return 400, {"error": "no operator password is defined: everybody can already do everything"}, None
        with self.lock:
            fails = [t for t in self.fails.get(addr, []) if now - t <= FAIL_WINDOW_S]
            if len(fails) >= FAIL_MAX:
                wait = int(FAIL_WINDOW_S - (now - fails[0])) + 1
                return 429, {"error": "too many wrong passwords: try again in %d s" % wait, "retry_after": wait}, None
            # Counted BEFORE the check, taken back when the password is right: requests sent in parallel cannot get
            # more tries than FAIL_MAX. An address that cannot be tracked (table full) is refused.
            if len(self.fails) >= MAX_CLIENTS and addr not in self.fails:
                return 429, {"error": "too many wrong passwords from this network: try again in a minute", "retry_after": 60}, None
            self.fails[addr] = fails + [now]
            unreadable = (self.rec or {}).get("algo") == "unreadable"
        if unreadable:
            return 503, {"error": "the operator password file cannot be read (%s): set it again on the machine with "
                                  "python3 campaign.py set-operator-password" % self.path}, None
        password = p.get("password")
        with self.check_lock:   # one hash at a time (16 MB and ~50 ms each): a burst of tries cannot load the machine
            ok = isinstance(password, str) and len(password) <= PW_MAX and check_password(self.rec, password)
        if not ok:
            time.sleep(FAIL_DELAY_S)   # outside the locks: the other requests are not slowed down
            return 403, {"error": "wrong password", "field": "password"}, None
        with self.lock:
            left = [t for t in self.fails.get(addr, []) if t != now]
            if left:
                self.fails[addr] = left
            else:
                self.fails.pop(addr, None)
        name = clean_name(p.get("name"))
        if not name:
            return 400, {"error": "a name is required: it signs your annotations", "field": "name"}, None
        with self.lock:
            err = self._name_free(name, who["sid"], now)
            if err:
                return 409, {"error": err, "field": "name"}, None
            self.fails.pop(addr, None)
            sid = self._become(who, name, now)
        return 200, {"ok": True, "presence": self.presence({"sid": sid, "operator": True, "name": name}, now)}, sid

    def logout(self, who, now=None):
        with self.lock:
            self.clients.pop(who["sid"], None)
            sid = secrets.token_urlsafe(24)   # the old token is forgotten, the browser goes on as an observer
            self.clients[sid] = {"seen": now or time.monotonic(), "name": None, "since": None}
            me = {"sid": sid, "operator": not self.enabled(), "name": None}
        return 200, {"ok": True, "presence": self.presence(me, now)}, sid

    def set_password(self, who, p, now=None):
        """Define, change (password) or remove (password '') the operator password. The caller is an operator, or the
        mode is open (checked by may()). From open mode the caller gives a name and becomes the first operator."""
        now = now or time.monotonic()
        password = p.get("password")
        if not isinstance(password, str):
            return 400, {"error": "password is required ('' removes it)"}, None
        with self.lock:
            was = self.enabled()
            sid = None
            if not was and password != "":
                # Open mode: the FIRST password is never set from the page. Anybody on the Wi-Fi could define one and
                # lock the others out in the middle of a night; only somebody with a shell on the machine can.
                return 403, {"error": "the first operator password is set on the machine, not from the page: " + FIRST_PASSWORD_CMD,
                             "need": "machine"}, None
            if password == "":
                self._store(None)
                self._drop_operators()
                me = dict(who, operator=True, name=None)
            else:
                err = password_error(password)
                if err:
                    return 400, {"error": err, "field": "password"}, None
                name = who["name"] if was else clean_name(p.get("name"))
                if not name:
                    return 400, {"error": "a name is required: it signs your annotations", "field": "name"}, None
                if not was:
                    err = self._name_free(name, who["sid"], now)
                    if err:
                        return 409, {"error": err, "field": "name"}, None
                self._store(password)
                self._drop_operators()   # every other operator logs in again with the new password
                sid = self._become(who, name, now)
                me = {"sid": sid, "operator": True, "name": name}
        return 200, {"ok": True, "presence": self.presence(me, now)}, sid

    def post(self, path, who, addr, p):
        """The POST routes of this module. -> (code, answer, token or None), or None for another path."""
        if path == "/api/auth/login":
            return self.login(who, addr, p)
        if path == "/api/auth/logout":
            return self.logout(who)
        if path == "/api/auth/password":
            return self.set_password(who, p)
        return None


def set_password_cli(path):
    """python3 campaign.py set-operator-password: ask the password on the terminal (twice, not shown), or read one
    line from the standard input when it is not a terminal. An empty one removes the password (open mode)."""
    import getpass
    import sys
    if sys.stdin.isatty():
        password = getpass.getpass("Operator password (empty: remove it, everybody can do everything): ")
        if password and getpass.getpass("Again: ") != password:
            print("(EE) the two passwords differ: nothing changed")
            return 1
    else:
        password = sys.stdin.readline().rstrip("\r\n")
        if not password:   # a failed command on the left of the pipe, or < /dev/null: never opens the dashboard
            print("(EE) no password on the standard input: nothing changed (to remove it, run this command in a terminal "
                  "and give an empty password)")
            return 1
    try:
        write_password_file(path, password)
    except (ValueError, OSError) as e:
        print("(EE) %s: nothing changed" % e)
        return 1
    print("operator password %s (%s); a running dashboard takes it at once, its operators log in again"
          % ("stored as a salted hash" if password else "removed: open mode", path))
    return 0
