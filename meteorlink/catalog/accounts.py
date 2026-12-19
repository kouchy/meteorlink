"""Who asks, and what they may do: the accounts of the catalog (design, section 14; docs/catalog.md, "Accounts").

The catalog never sees a password. The front server (Apache or nginx, the one with HTTPS) signs the visitor in
against the LDAP of the laboratory and passes the login in a header it sets itself (header = of [accounts], e.g.
X-Remote-User), after removing any header of that name the visitor sent. The catalog listens on this machine only, and
takes that header only from a connection of this machine (the front server).

The groups of a login come from the LDAP: the posixGroup entries whose memberUid is the login, under groups_base (the
directory of the laboratory does not give memberOf; an anonymous search is enough). They are kept GROUPS_TTL seconds.

roles.yaml, in the catalog folder, gives the roles to logins and to groups; a login takes the highest of its own and
of its groups. A login in none is a reader, as a visitor without an account. A roles file that cannot be read is never
taken: the last good one stays, and the error is shown to the admins. rescue_admin (in catalog.toml, not in roles.yaml
and not changeable from the site) is always an admin, so that nobody is ever locked out.

    # roles.yaml
    roles:
      admin:     {users: [acassagne]}             # FMDT requests, and everything below
      validator: {groups: [meteor]}               # publishes: descriptions, thumbnails, proposals of labels
      annotator: {groups: [interns], users: [x]}  # proposes labels

    # catalog.toml
    [accounts]
    header = "X-Remote-User"
    ldap = "ldap://front.dalek"
    groups_base = "ou=Groups,dc=dalek"
    rescue_admin = "acassagne"
    login_url = "/login"      # where the front server signs in (optional)
    logout_url = "/logout"    # where it signs out (optional)

ldap3 reads the directory, ruamel.yaml the roles (python3-ldap3, python3-ruamel.yaml on Ubuntu; requirements.txt):
without them, every account is a reader, the rescue admin excepted, and the server says why.
"""

import os
import re
import threading
import time

ROLES = ("reader", "annotator", "validator", "admin")   # lowest first; "visitor": no account
LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
GROUP_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,63}")
GROUPS_TTL = 600.0      # seconds the groups of a login are kept
GROUPS_KEPT = 500       # logins whose groups are kept at most
CONFIG_KEYS = {"header": str, "ldap": str, "groups_base": str, "rescue_admin": str, "login_url": str, "logout_url": str,
               "roles": str}
HEADER_RE = re.compile(r"X-[A-Za-z0-9-]{1,40}")


class AccountsError(ValueError):
    """The [accounts] of catalog.toml cannot be used (said at start: the server does not start with it)."""


def rank(role):
    return ROLES.index(role) if role in ROLES else -1


def at_least(role, need):
    """True when role is need or higher (a visitor is below a reader)."""
    return rank(role) >= rank(need) >= 0


def parse_roles(text):
    """{role: {"users": set, "groups": set}} of the text of roles.yaml. ValueError: what is wrong in it."""
    try:
        from ruamel.yaml import YAML
    except ImportError:
        raise ValueError("ruamel.yaml is not installed (python3-ruamel.yaml): roles.yaml cannot be read")
    try:
        doc = YAML(typ="safe", pure=True).load(text)
    except Exception as e:   # ruamel raises its own errors: any of them means "not this file"
        raise ValueError("not YAML: %s" % str(e).splitlines()[0][:200])
    if not isinstance(doc, dict) or not isinstance(doc.get("roles"), dict) or set(doc) - {"roles"}:
        raise ValueError("roles.yaml holds one key, roles: {role: {users: [...], groups: [...]}}")
    out = {}
    for role, who in doc["roles"].items():
        if role not in ROLES or role == "reader":
            raise ValueError("unknown role %r (roles: %s)" % (role, ", ".join(ROLES[1:])))
        if who is None:
            who = {}
        if not isinstance(who, dict) or set(who) - {"users", "groups"}:
            raise ValueError("%s: users and groups only" % role)
        ent = {}
        for key, rx in (("users", LOGIN_RE), ("groups", GROUP_RE)):
            v = who.get(key) or []
            if not isinstance(v, list) or not all(isinstance(x, str) and rx.fullmatch(x) for x in v):
                raise ValueError("%s.%s: a list of names (letters, digits, . _ -)" % (role, key))
            ent[key] = set(v)
        out[role] = ent
    return out


def ldap_groups(url, base, login, connection=None):
    """The cn of the posixGroup entries under base whose memberUid is login (an anonymous search). connection: an
    ldap3 Connection already made (the tests give a mock one). Raises on any failure of the directory."""
    import ldap3
    from ldap3.utils.conv import escape_filter_chars
    conn = connection or ldap3.Connection(ldap3.Server(url, connect_timeout=5), auto_bind=True, receive_timeout=10,
                                          read_only=True)
    try:
        ok = conn.search(base, "(&(objectClass=posixGroup)(memberUid=%s))" % escape_filter_chars(login),
                         search_scope=ldap3.SUBTREE, attributes=["cn"], size_limit=1000)
        if not ok and conn.result.get("result") not in (0, 4, 32):   # 4: more than size_limit; 32: no such base
            raise RuntimeError("LDAP search failed: %s" % conn.result.get("description"))
        out = set()
        for e in conn.entries:
            for v in e.entry_attributes_as_dict.get("cn", []):
                if isinstance(v, str):
                    out.add(v)
        return out
    finally:
        if connection is None:
            conn.unbind()


class Accounts:
    """The accounts of one catalog folder: identity (header), groups (LDAP), roles (roles.yaml)."""

    def __init__(self, folder, conf, groups_of=None):
        conf = dict(conf or {})
        bad = set(conf) - set(CONFIG_KEYS)
        if bad:
            raise AccountsError("[accounts]: unknown key(s) %s (keys: %s)" % (", ".join(sorted(bad)), ", ".join(CONFIG_KEYS)))
        for k, v in conf.items():
            if not isinstance(v, CONFIG_KEYS[k]):
                raise AccountsError("[accounts] %s: a text" % k)
        self.header = conf.get("header", "")
        if not HEADER_RE.fullmatch(self.header):
            raise AccountsError("[accounts] header: the name of the header the front server sets, X-... (e.g. X-Remote-User)")
        self.rescue = conf.get("rescue_admin", "")
        if self.rescue and not LOGIN_RE.fullmatch(self.rescue):
            raise AccountsError("[accounts] rescue_admin: a login")
        self.ldap, self.base = conf.get("ldap", ""), conf.get("groups_base", "")
        if bool(self.ldap) != bool(self.base):
            raise AccountsError("[accounts]: ldap and groups_base go together")
        if self.ldap and not re.fullmatch(r"ldaps?://[A-Za-z0-9.-]+(:\d{1,5})?/?", self.ldap):
            raise AccountsError("[accounts] ldap: ldap://host or ldaps://host[:port]")
        for k in ("login_url", "logout_url"):
            v = conf.get(k, "")
            if v and not re.fullmatch(r"/[A-Za-z0-9._~/?=&%-]{0,200}|https://[A-Za-z0-9.-]+(:\d{1,5})?(/[A-Za-z0-9._~/?=&%-]{0,200})?", v):
                raise AccountsError("[accounts] %s: a path of this site (/...) or an https:// address" % k)
        self.login_url, self.logout_url = conf.get("login_url", ""), conf.get("logout_url", "")
        name = conf.get("roles", "roles.yaml")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}\.ya?ml", name):
            raise AccountsError("[accounts] roles: a file name of the catalog folder (roles.yaml)")
        self.path = os.path.join(folder, name)
        self._groups_of = groups_of or (lambda login: ldap_groups(self.ldap, self.base, login) if self.ldap else set())
        self.lock = threading.Lock()
        self.roles, self.error, self.sig = {}, None, None
        self.cache = {}   # login -> (time, groups or None, error)
        self.ldap_error = None
        self.reload()

    # ---- roles.yaml: read again when it changes; a bad one is never taken ----
    def reload(self):
        try:
            st = os.stat(self.path)
            sig = (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            sig = None
        except OSError as e:
            with self.lock:
                self.error = "%s cannot be read: %s" % (os.path.basename(self.path), type(e).__name__)
            return
        with self.lock:
            if sig == self.sig:
                return
        if sig is None:
            roles, err = {}, None   # no file: no role but the rescue admin's
        else:
            try:
                with open(self.path, encoding="utf-8") as f:
                    roles, err = parse_roles(f.read(256 * 1024)), None
            except (OSError, ValueError, UnicodeDecodeError) as e:
                roles, err = None, "%s is not used (the last good one is): %s" % (os.path.basename(self.path), e)
        with self.lock:
            self.sig = sig
            if roles is not None:
                self.roles = roles
            self.error = err

    # ---- who asks ----
    def login(self, headers, peer):
        """The login the front server gives, None for a visitor without an account (or a header not from it)."""
        if peer not in ("127.0.0.1", "::1"):   # only the front server on this machine says who it is
            return None
        v = (headers.get(self.header) or "").strip()
        return v if LOGIN_RE.fullmatch(v) else None

    def groups(self, login):
        now = time.monotonic()
        with self.lock:
            hit = self.cache.get(login)
        if hit and now - hit[0] < (GROUPS_TTL if hit[1] is not None else 30.0):   # a failure is tried again sooner
            return hit[1] or set()
        try:
            g, err = set(self._groups_of(login)), None
        except Exception as e:   # the directory cannot be reached or answers wrong: no group (the lowest roles)
            g, err = None, "%s: %s" % (type(e).__name__, str(e)[:200])
        with self.lock:
            if len(self.cache) >= GROUPS_KEPT:
                self.cache.pop(next(iter(self.cache)))
            self.cache[login] = (now, g, err)
            self.ldap_error = err
        return g or set()

    def role_of(self, login):
        """The highest role of the login and of its groups; reader when none."""
        if not login:
            return "visitor"
        if self.rescue and login == self.rescue:
            return "admin"
        self.reload()
        with self.lock:
            roles = self.roles
        best = "reader"
        need_groups = any(ent["groups"] for ent in roles.values())
        groups = self.groups(login) if need_groups else set()
        for role, ent in roles.items():
            if (login in ent["users"] or groups & ent["groups"]) and rank(role) > rank(best):
                best = role
        return best

    def status(self):
        """What an admin sees of the accounts: the roles file, its error, the directory."""
        self.reload()
        with self.lock:
            return {"roles_file": os.path.basename(self.path), "roles_error": self.error, "ldap": self.ldap or None,
                    "ldap_error": self.ldap_error, "rescue_admin": self.rescue or None,
                    "roles": {r: {"users": sorted(e["users"]), "groups": sorted(e["groups"])} for r, e in self.roles.items()}}


def startup_notes(acc, bind):
    """What the server says when it starts with accounts: how the login reaches it, what is missing."""
    out = ["Accounts: the login comes from the front server in %s (taken from this machine only: 127.0.0.1, ::1); "
           "the roles from %s%s." % (acc.header, acc.path, " and the groups from " + acc.ldap if acc.ldap else "")]
    for mod, pkg in (("ruamel.yaml", "python3-ruamel.yaml"), ("ldap3", "python3-ldap3")):
        if mod == "ldap3" and not acc.ldap:
            continue
        try:
            __import__(mod)
        except ImportError:
            out.append("WARNING: %s is missing (%s): every account is a reader%s." % (mod, pkg, ", the rescue admin excepted" if acc.rescue else ""))
    if acc.error:
        out.append("WARNING: " + acc.error)
    if bind not in ("127.0.0.1", "::1", "localhost"):
        out.append("WARNING: listening on %s: put the front server in front; a login is still taken from this machine only." % bind)
    return out


def from_catalog(folder, groups_of=None):
    """The Accounts of the [accounts] table of catalog.toml, None when it has none."""
    import tomllib
    with open(os.path.join(folder, "catalog.toml"), "rb") as f:
        conf = tomllib.load(f).get("accounts")
    if conf is None:
        return None
    if not isinstance(conf, dict):
        raise AccountsError("[accounts] of catalog.toml: a table")
    return Accounts(folder, conf, groups_of)
