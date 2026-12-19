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

import hmac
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
               "roles": str, "proxy_secret_file": str, "ldap_ca": str, "users_base": str, "no_proxy_secret": str}
NO_SECRET = "any process of this machine may say any login"   # no_proxy_secret = this: a site without the secret (tests)
PROXY_HEADER = "X-Catalog-Proxy"   # the secret of the front server (proxy_secret_file): a local process cannot say a login
LDAP_TIMEOUT = 3.0      # seconds to reach the directory and to get its answer
LDAP_PAUSE = 60.0       # after a failure of the directory, nobody asks it again for this long (its own roles meanwhile)
ROLES_MAX = 256 * 1024  # bytes of roles.yaml at most (a larger one is refused, never read in part)
HEADER_RE = re.compile(r"X-[A-Za-z0-9-]{1,40}")
MEMBERS_MAX = 2000      # logins of one group shown at most
MEMBERS_TTL = 600.0     # seconds the members of the groups are kept (Administration > Accounts and roles)


class AccountsError(ValueError):
    """The [accounts] of catalog.toml cannot be used (said at start: the server does not start with it)."""


def rank(role):
    return ROLES.index(role) if role in ROLES else -1


def at_least(role, need):
    """True when role is need or higher (a visitor is below a reader)."""
    return rank(role) >= rank(need) >= 0


# What each role may do on the site: the lowest role that may (a higher one may too). The one table the server checks
# (web.py, Handler.can) and the page shows (Administration > Accounts and roles, the colours of the bubbles).
CAN = {
    "propose": ("visitor", "propose labels to the team (a visitor: under a name, within the limits of an address)"),
    "propose_signed": ("annotator", "propose labels under the account, with the larger limits of the team"),
    "review": ("validator", "decide the proposals of labels; see the queue of the computations and their tracks"),
    "describe": ("validator", "change the descriptions of the datasets (text, sensor, event, campaign) and their thumbnails"),
    "fmdt": ("validator", "ask FMDT again on a session, with other settings"),
    "version": ("admin", "declare a version of a dataset: its recordings as they are, to be cited"),
    "admin": ("admin", "the settings of the site, the roles, the downloads and the audit log"),
}
ALL_ROLES = ("visitor",) + ROLES   # for the page: every role, lowest first
DEFAULT_GROUPS = {"annotator": "meteorlink_annotator", "validator": "meteorlink_validator", "admin": "meteorlink_admin"}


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
            v = who.get(key, [])
            if v is None:
                v = []
            if not isinstance(v, list) or not all(isinstance(x, str) and rx.fullmatch(x) for x in v):
                raise ValueError("%s.%s: a list of names (letters, digits, . _ -)" % (role, key))
            ent[key] = set(v) if key == "users" else {x.casefold() for x in v}   # group names: without case, as LDAP
        out[role] = ent
    return out


def _connect(url, ca=None):
    """An anonymous, read-only ldap3 Connection to the directory (ldaps:// checked against ca when given)."""
    import ldap3
    tls = None
    if ca:
        import ssl
        tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=ca)
    return ldap3.Connection(ldap3.Server(url, connect_timeout=LDAP_TIMEOUT, tls=tls), auto_bind=True,
                            receive_timeout=LDAP_TIMEOUT, read_only=True)


def ldap_members(url, base, groups, users_base="", connection=None, ca=None):
    """The members of the posixGroup entries named groups under base: {group (case folded): [logins, sorted]} (a
    group the directory does not have: absent), and their names {login: cn} when users_base is given (the posixAccount
    entries uid=<login> under it). One connection for all; raises on any failure of the directory."""
    import ldap3
    from ldap3.utils.conv import escape_filter_chars
    conn = connection or _connect(url, ca)
    try:
        out, names = {}, {}
        for g in groups:
            ok = conn.search(base, "(&(objectClass=posixGroup)(cn=%s))" % escape_filter_chars(g), search_scope=ldap3.SUBTREE,
                             attributes=["cn", "memberUid"], size_limit=10)
            if not ok and conn.result.get("result") not in (0, 4, 32):   # 32: no such object (an empty base)
                raise RuntimeError("LDAP search failed under %s: %s" % (base, conn.result.get("description")))
            for e in conn.entries:
                a = e.entry_attributes_as_dict
                ms = sorted({m for m in a.get("memberUid", []) if isinstance(m, str) and LOGIN_RE.fullmatch(m)})
                out[g.casefold()] = ms[:MEMBERS_MAX]
        if users_base:
            for login in sorted({m for ms in out.values() for m in ms})[:MEMBERS_MAX]:
                ok = conn.search(users_base, "(&(objectClass=posixAccount)(uid=%s))" % escape_filter_chars(login),
                                 search_scope=ldap3.SUBTREE, attributes=["cn", "displayName"], size_limit=1)
                for e in conn.entries if ok else []:
                    a = e.entry_attributes_as_dict
                    v = (a.get("displayName") or a.get("cn") or [""])[0]
                    if isinstance(v, str) and v:
                        names[login] = v[:80]
        return out, names
    finally:
        if connection is None:
            conn.unbind()


def ldap_groups(url, base, login, connection=None, ca=None):
    """The cn of the posixGroup entries under base whose memberUid is login (an anonymous search), case folded (the
    names of LDAP are compared without case). connection: an ldap3 Connection already made (the tests give a mock one).
    ca: the certificates that sign the directory's: ldaps:// is then checked (else it is encrypted, not authenticated).
    Raises on any failure of the directory."""
    import ldap3
    from ldap3.utils.conv import escape_filter_chars
    conn = connection or _connect(url, ca)
    try:
        ok = conn.search(base, "(&(objectClass=posixGroup)(memberUid=%s))" % escape_filter_chars(login),
                         search_scope=ldap3.SUBTREE, attributes=["cn"], size_limit=1000)
        if not ok and conn.result.get("result") not in (0, 4):   # 4: more than size_limit (the first ones are taken)
            raise RuntimeError("LDAP search failed under %s: %s" % (base, conn.result.get("description")))
        out = set()
        for e in conn.entries:
            for v in e.entry_attributes_as_dict.get("cn", []):
                if isinstance(v, str):
                    out.add(v.casefold())
        return out
    finally:
        if connection is None:
            conn.unbind()


class Accounts:
    """The accounts of one catalog folder: identity (header), groups (LDAP), roles (roles.yaml)."""

    def __init__(self, folder, conf, groups_of=None, members_of=None):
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
        self.users_base = conf.get("users_base", "")   # optional: the names of the members (Accounts and roles)
        if self.users_base and not self.ldap:
            raise AccountsError("[accounts] users_base goes with ldap")
        if bool(self.ldap) != bool(self.base):
            raise AccountsError("[accounts]: ldap and groups_base go together")
        if self.ldap and not re.fullmatch(r"ldaps?://[A-Za-z0-9.-]+(:\d{1,5})?", self.ldap):
            raise AccountsError("[accounts] ldap: ldap://host or ldaps://host[:port], nothing after")
        self.ca = conf.get("ldap_ca", "")
        if self.ca and not (os.path.isabs(self.ca) and os.path.isfile(self.ca)):
            raise AccountsError("[accounts] ldap_ca: the absolute path of the certificates (PEM) that sign the directory's")
        if self.ca and not self.ldap.startswith("ldaps://"):
            raise AccountsError("[accounts] ldap_ca goes with ldaps://")
        sf = conf.get("proxy_secret_file", "")
        self.secret = b""
        if sf:
            sp = sf if os.path.isabs(sf) else os.path.join(folder, sf)
            try:
                st = os.stat(sp)
                with open(sp, "rb") as f:
                    self.secret = f.read(4096).strip()
            except OSError as e:
                raise AccountsError("[accounts] proxy_secret_file %s cannot be read: %s" % (sp, type(e).__name__))
            if st.st_mode & 0o077:
                raise AccountsError("[accounts] proxy_secret_file %s: for its owner only (chmod 600)" % sp)
            if len(self.secret) < 16:
                raise AccountsError("[accounts] proxy_secret_file %s: 16 characters at least" % sp)
        for k in ("login_url", "logout_url"):
            v = conf.get(k, "")
            if v and not re.fullmatch(r"/(?!/)[A-Za-z0-9._~/?=&%-]{0,200}|https://[A-Za-z0-9.-]+(:\d{1,5})?(/[A-Za-z0-9._~/?=&%-]{0,200})?", v):
                raise AccountsError("[accounts] %s: a path of this site (/...) or an https:// address" % k)
        self.login_url, self.logout_url = conf.get("login_url", ""), conf.get("logout_url", "")
        name = conf.get("roles", "roles.yaml")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}\.ya?ml", name):
            raise AccountsError("[accounts] roles: a file name of the catalog folder (roles.yaml)")
        self.path = os.path.join(folder, name)
        self._groups_of = groups_of or (lambda login: ldap_groups(self.ldap, self.base, login, ca=self.ca or None) if self.ldap else set())
        self._members_of = members_of or (lambda gs: ldap_members(self.ldap, self.base, gs, self.users_base, ca=self.ca or None)
                                          if self.ldap else ({}, {}))
        self.members_cache = None   # (time, groups asked, (members, names), error)
        self.members_lock = threading.Lock()
        self.lock = threading.Lock()
        self.roles, self.error, self.sig = {}, None, None
        self.cache = {}   # login -> (time, groups or None, error)
        self.asking = {}  # login -> threading.Event: one search at a time for a login, the others wait for it
        self.ldap_error, self.down_until = None, 0.0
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
            before = self.sig
        if sig is None:
            roles, err = {}, None   # no file: no role but the rescue admin's
        else:
            try:
                if sig[1] > ROLES_MAX:
                    raise ValueError("larger than %d kB" % (ROLES_MAX // 1024))
                with open(self.path, encoding="utf-8") as f:
                    roles, err = parse_roles(f.read(ROLES_MAX + 1)), None
            except (OSError, ValueError, UnicodeDecodeError) as e:
                roles, err = None, "%s is not used (%s): %s" % (os.path.basename(self.path), "the last good one is" if self.roles
                                                                 else "no role but the rescue admin's", e)
        with self.lock:
            if self.sig != before:   # another thread read a newer file meanwhile: its result stays
                return
            self.sig = sig
            if roles is not None:
                self.roles = roles
            self.error = err

    # ---- who asks ----
    def login(self, headers, peer):
        """The login the front server gives, None for a visitor without an account (or a header not from it): from a
        connection of this machine, with the secret of the front server when there is one (else any process of this
        machine may say a login)."""
        if peer not in ("127.0.0.1", "::1"):   # only the front server on this machine says who it is
            return None
        if self.secret and not hmac.compare_digest((headers.get(PROXY_HEADER) or "").strip().encode("utf-8", "replace"), self.secret):
            return None
        v = (headers.get(self.header) or "").strip()
        return v if LOGIN_RE.fullmatch(v) else None

    def groups(self, login):
        """The groups of the login (case folded): kept GROUPS_TTL; one search at a time for a login; when the directory
        failed, nobody asks it for LDAP_PAUSE (the groups known before are used meanwhile, else none)."""
        while True:
            now = time.monotonic()
            with self.lock:
                hit = self.cache.get(login)
                if hit and hit[1] is not None and now - hit[0] < GROUPS_TTL:
                    return hit[1]
                if now < self.down_until:   # the directory failed a moment ago: not asked again yet
                    return hit[1] if hit and hit[1] is not None else set()
                ev = self.asking.get(login)
                if ev is None:
                    ev = self.asking[login] = threading.Event()
                    mine = True
                else:
                    mine = False
            if not mine:
                ev.wait(2 * LDAP_TIMEOUT + 1)
                continue   # its answer is in the cache now (or the directory is paused)
            try:
                try:
                    g, err = {x.casefold() for x in self._groups_of(login)}, None
                except Exception as e:   # the directory cannot be reached or answers wrong: the groups known, else none
                    g, err = None, "%s: %s" % (type(e).__name__, str(e)[:200])
                with self.lock:
                    if g is None:
                        self.down_until = time.monotonic() + LDAP_PAUSE
                        old = self.cache.get(login)
                        g_kept = old[1] if old and old[1] is not None else None
                    else:
                        if login not in self.cache and len(self.cache) >= GROUPS_KEPT:
                            self.cache.pop(next(iter(self.cache)))
                        self.cache[login] = (time.monotonic(), g, None)
                        g_kept = g
                    self.ldap_error = err
                return g_kept or set()
            finally:
                with self.lock:
                    self.asking.pop(login, None)
                ev.set()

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
        for role, ent in roles.items():   # its own roles first: the directory is asked only when a group may give more
            if login in ent["users"] and rank(role) > rank(best):
                best = role
        more = [ent["groups"] for role, ent in roles.items() if rank(role) > rank(best) and ent["groups"]]
        if more:
            groups = self.groups(login)
            for role, ent in roles.items():
                if groups & ent["groups"] and rank(role) > rank(best):
                    best = role
        return best

    def members(self, extra=(), fresh=False, pause=True):
        """Who is in the groups of the roles (those of DEFAULT_GROUPS, those of roles.yaml, extra): {"groups": {group:
        [logins] or None when the directory does not have it}, "names": {login: name}, "error": what the directory said,
        "roles": {login: role}, "utc": when it was read}. Kept MEMBERS_TTL (fresh: read again); one reading at a
        time, the directory's pause after a failure respected (pause=False: a failure here starts none, as the reading at
        start, which must never keep the accounts from their groups)."""
        self.reload()
        with self.lock:
            roles = {r: {"users": set(e["users"]), "groups": set(e["groups"])} for r, e in self.roles.items()}
        want = sorted({g.casefold() for g in DEFAULT_GROUPS.values()} | {g for e in roles.values() for g in e["groups"]}
                      | {g.casefold() for g in extra if GROUP_RE.fullmatch(g)})
        with self.members_lock:
            hit = self.members_cache
            if not (hit and hit[1] == want and not fresh and time.monotonic() - hit[0] < MEMBERS_TTL):
                got, err = ({}, {}), None
                if time.monotonic() < self.down_until:
                    err = "the directory did not answer a moment ago: asked again in a minute"
                    got = hit[2] if hit else got
                else:
                    try:
                        got = self._members_of(want)
                    except Exception as e:   # ldap3 raises its own errors: any of them means "no answer"
                        err = "%s: %s" % (type(e).__name__, str(e)[:200])
                        if pause:
                            with self.lock:
                                self.down_until = time.monotonic() + LDAP_PAUSE
                        got = hit[2] if hit else got
                # a failure at start (pause=False) is kept stale: the next asking reads the directory again
                hit = self.members_cache = (time.monotonic() - (MEMBERS_TTL if err and not pause else 0), want, got, err, time.time())
        members, names = hit[2]
        out_roles = {}
        for login in sorted({m for ms in members.values() for m in ms} | {u for e in roles.values() for u in e["users"]}):
            best = "reader"
            for r, e in roles.items():
                if (login in e["users"] or any(login in members.get(g, []) for g in e["groups"])) and rank(r) > rank(best):
                    best = r
            out_roles[login] = "admin" if login == self.rescue else best
        return {"groups": {g: members.get(g) for g in want}, "names": dict(names), "error": hit[3], "roles": out_roles,
                "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(hit[4]))}

    def known_logins(self):
        """The logins of the team this catalog knows without asking the directory (case folded): the rescue admin,
        the logins of the roles file, the members of the groups last read. A visitor may not propose under one."""
        self.reload()
        with self.lock:
            out = {self.rescue} if self.rescue else set()
            for e in self.roles.values():
                out |= set(e["users"])
        hit = self.members_cache
        if hit:
            out |= {m for ms in hit[2][0].values() for m in ms}
        return {x.casefold() for x in out}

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
    for mod, pkg, what in (("ruamel.yaml", "python3-ruamel.yaml", "roles.yaml cannot be read: every account is a reader"),
                           ("ldap3", "python3-ldap3", "no group is known: the roles given to groups are given to nobody")):
        if mod == "ldap3" and not acc.ldap:
            continue
        try:
            __import__(mod)
        except ImportError:
            out.append("WARNING: %s is missing (%s): %s%s." % (mod, pkg, what, ", the rescue admin excepted" if acc.rescue else ""))
    if acc.error:
        out.append("WARNING: " + acc.error)
    if not acc.secret:
        out.append("WARNING: no proxy_secret_file: any process of this machine may say a login (%s). Give the front server "
                   "a secret to send in %s." % (acc.header, PROXY_HEADER))
    if acc.ldap.startswith("ldap://"):
        out.append("NOTE: %s is not encrypted: the groups are as trustworthy as the network to the directory "
                   "(ldaps:// with ldap_ca checks it)." % acc.ldap)
    elif acc.ldap and not acc.ca:
        out.append("NOTE: %s without ldap_ca: encrypted, but the directory is not checked." % acc.ldap)
    if bind not in ("127.0.0.1", "localhost"):
        out.append("WARNING: listening on %s: put the front server in front; a login is still taken from this machine only." % bind)
    return out


def from_catalog(folder, groups_of=None):
    """The Accounts of the [accounts] table of catalog.toml, None when it has none."""
    import tomllib
    try:
        with open(os.path.join(folder, "catalog.toml"), "rb") as f:
            conf = tomllib.load(f).get("accounts")
    except (OSError, tomllib.TOMLDecodeError):
        return None   # said by the reading of the catalog, which follows (model.load)
    if conf is None:
        return None
    if not isinstance(conf, dict):
        raise AccountsError("[accounts] of catalog.toml: a table")
    if not conf.get("proxy_secret_file") and conf.get("no_proxy_secret") != NO_SECRET:
        # without the secret, the login header is believed from any connection of this machine: a front server that
        # passes the visitor's own header on (the default of nginx) makes anyone admin. Refused unless said in words.
        raise AccountsError("[accounts]: proxy_secret_file is needed (the secret the front server sends in %s); "
                            "without it, write no_proxy_secret = \"%s\"" % (PROXY_HEADER, NO_SECRET))
    return Accounts(folder, conf, groups_of)


ROLES_HEAD = """# Roles of the catalog. An account takes the highest role among those of its login and of its groups (LDAP).
# An account in none is a reader, as a visitor without an account. Changed from Administration > Accounts and
# roles, or by hand; the file before a change is kept as roles.yaml.bak.
"""


def roles_file(folder, accounts=None):
    """The path of the roles file of the catalog: the one of [accounts] (roles =). Without accounts (serve
    --dev-roles, where anyone may say admin), roles.dev.yaml: a demonstration never writes the roles a real site
    would take."""
    return accounts.path if accounts is not None else os.path.join(folder, "roles.dev.yaml")


def read_roles(path):
    """(roles, error) of a roles file: {role: {"users": [...], "groups": [...]}} (lists, sorted), and what is wrong
    (None when it is fine or missing)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read(ROLES_MAX + 1)
    except FileNotFoundError:
        return {}, None
    except (OSError, UnicodeDecodeError) as e:
        return {}, "%s cannot be read: %s" % (os.path.basename(path), type(e).__name__)
    if len(text) > ROLES_MAX:
        return {}, "%s is larger than %d kB" % (os.path.basename(path), ROLES_MAX // 1024)
    try:
        r = parse_roles(text)
    except ValueError as e:
        return {}, "%s: %s" % (os.path.basename(path), e)
    return {k: {"users": sorted(v["users"]), "groups": sorted(v["groups"])} for k, v in r.items()}, None


_ROLES_LOCK = threading.Lock()   # two admins saving at the same time: one after the other, none lost


def set_role(path, role, users, groups):
    """One change of the roles file at a time (_set_role)."""
    with _ROLES_LOCK:
        return _set_role(path, role, users, groups)


def _set_role(path, role, users, groups):
    """Write the logins and the groups of one role in the roles file, the rest of it as it was (comments too, with
    ruamel.yaml); the file before is kept as <file>.bak. The text written is read back by parse_roles: a file the
    server would not take is never written. Returns (before, after) as {users, groups}."""
    if role not in ROLES or role == "reader":
        raise ValueError("role: one of %s" % ", ".join(ROLES[1:]))
    out = {}
    for key, v, rx in (("users", users, LOGIN_RE), ("groups", groups, GROUP_RE)):
        if not isinstance(v, list) or len(v) > 500 or not all(isinstance(x, str) for x in v):
            raise ValueError("%s: a list of names" % key)
        v = [x.strip() for x in v if x.strip()]
        bad = [x for x in v if not rx.fullmatch(x)]
        if bad:
            raise ValueError("%s: not a %s: %s (letters, digits, . _ -)" % (key, key[:-1], bad[0][:64]))
        out[key] = list(dict.fromkeys(v))
    try:
        from ruamel.yaml import YAML
        from ruamel.yaml.comments import CommentedMap, CommentedSeq
    except ImportError:
        raise ValueError("ruamel.yaml is not installed (python3-ruamel.yaml): roles cannot be changed from the site")
    import io
    import tempfile
    y = YAML(typ="rt", pure=True)
    y.indent(mapping=2, sequence=4, offset=2)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read(ROLES_MAX + 1)
    except FileNotFoundError:
        text = None
    if text is not None and len(text) > ROLES_MAX:
        raise ValueError("%s is too large to be changed from the site" % os.path.basename(path))
    if text is not None:
        parse_roles(text)   # a file the server does not take: corrected by hand first (ValueError says what is wrong)
        doc = y.load(text)
    else:
        doc = None
    head = ROLES_HEAD if text is None else ""
    if doc is None:
        doc = CommentedMap()
    if doc.get("roles") is None:
        doc["roles"] = CommentedMap()
    ent = doc["roles"].get(role)
    before = {"users": list((ent or {}).get("users") or []), "groups": list((ent or {}).get("groups") or [])}
    if not out["users"] and not out["groups"]:
        doc["roles"].pop(role, None)
    else:
        if not isinstance(ent, dict):
            doc["roles"][role] = ent = CommentedMap()
        for key in ("users", "groups"):
            if out[key]:
                seq = CommentedSeq(out[key])
                seq.fa.set_flow_style()
                ent[key] = seq
            else:
                ent.pop(key, None)
    buf = io.StringIO()
    y.dump(doc, buf)
    data = head + buf.getvalue()
    got = parse_roles(data).get(role, {"users": set(), "groups": set()})   # read back: what was meant, else nothing written
    if got["users"] != set(out["users"]) or got["groups"] != {g.casefold() for g in out["groups"]}:
        raise ValueError("%s could not be written safely: edit it by hand" % os.path.basename(path))
    folder = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".roles.", suffix=".yaml")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        mode = 0o640
        if text is not None:
            mode = os.stat(path).st_mode & 0o777
            with open(path + ".bak", "w", encoding="utf-8") as f:
                f.write(text)
            os.chmod(path + ".bak", mode)   # as closed as the file itself (it names logins)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return before, out


SIM_FILE = "directory.dev.yaml"
SIM_BASE, SIM_USERS = "ou=Groups,dc=dalek", "ou=Users,dc=dalek"
SIM_MAX = 64 * 1024


class SimDirectory:
    """A simulated LDAP directory for serve --dev-roles (development only, never with [accounts]): directory.dev.yaml
    of the catalog folder, with the structure of the laboratory's (posixGroup / memberUid under ou=Groups, posixAccount
    under ou=Users), loaded into an ldap3 directory in memory and searched by the very functions that search the real
    one (ldap_groups, ldap_members). Read again when the file changes. Without ldap3, the same answers from the file.

        # directory.dev.yaml
        users:                         # login: name
          acassagne: Adrien Cassagne
          jdoe: Jane Doe
        groups:                        # cn: [logins]
          meteorlink_admin: [acassagne]
          meteorlink_annotator: [jdoe]
    """

    def __init__(self, folder):
        self.path = os.path.join(folder, SIM_FILE)
        self.lock = threading.Lock()
        self.sig, self.users, self.groups, self.conn, self.error = None, {}, {}, None, None

    def _load(self):
        try:
            st = os.stat(self.path)
            sig = (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            sig = None
        if sig == self.sig:
            return
        self.sig, self.users, self.groups, self.conn, self.error = sig, {}, {}, None, None
        if sig is None:
            return
        try:
            if sig[1] > SIM_MAX:
                raise ValueError("larger than %d kB" % (SIM_MAX // 1024))
            from ruamel.yaml import YAML
            with open(self.path, encoding="utf-8") as f:
                doc = YAML(typ="safe", pure=True).load(f.read(SIM_MAX + 1)) or {}
            if not isinstance(doc, dict) or set(doc) - {"users", "groups"}:
                raise ValueError("users: {login: name} and groups: {cn: [logins]}, nothing else")
            users, groups = doc.get("users") or {}, doc.get("groups") or {}
            if not isinstance(users, dict) or not isinstance(groups, dict):
                raise ValueError("users and groups: tables")
            for k, v in users.items():
                if not (isinstance(k, str) and LOGIN_RE.fullmatch(k) and isinstance(v, str) and 0 < len(v) <= 80):
                    raise ValueError("users: a login and its name (80 characters at most): %r" % (k,))
            for k, v in groups.items():
                if not (isinstance(k, str) and GROUP_RE.fullmatch(k) and isinstance(v, list)
                        and all(isinstance(x, str) and LOGIN_RE.fullmatch(x) for x in v)):
                    raise ValueError("groups: a name and its logins: %r" % (k,))
            self.users, self.groups = dict(users), {k: list(dict.fromkeys(v)) for k, v in groups.items()}
        except Exception as e:   # ruamel raises its own errors: any of them means "not this file"
            self.error = "%s is not used: %s" % (SIM_FILE, str(e).splitlines()[0][:200] if str(e) else type(e).__name__)
            return
        try:
            import ldap3
        except ImportError:
            return   # the same answers from the file
        conn = ldap3.Connection(ldap3.Server("simulated"), client_strategy=ldap3.MOCK_SYNC)
        for cn, members in self.groups.items():
            conn.strategy.add_entry("cn=%s,%s" % (cn, SIM_BASE), {"objectClass": ["posixGroup"], "cn": cn, "memberUid": members,
                                                                  "gidNumber": 1000})
        for login, name in self.users.items():
            conn.strategy.add_entry("uid=%s,%s" % (login, SIM_USERS), {"objectClass": ["posixAccount"], "uid": login, "cn": name})
        conn.bind()
        self.conn = conn

    def groups_of(self, login):
        with self.lock:
            self._load()
            if self.conn is not None:
                return ldap_groups(None, SIM_BASE, login, connection=self.conn)
            return {g.casefold() for g, ms in self.groups.items() if login in ms}

    def members_of(self, groups):
        with self.lock:
            self._load()
            if self.conn is not None:
                return ldap_members(None, SIM_BASE, groups, SIM_USERS, connection=self.conn)
            byname = {g.casefold(): sorted(ms) for g, ms in self.groups.items()}
            out = {g: byname[g.casefold()] for g in groups if g.casefold() in byname}
            return out, {m: self.users[m] for ms in out.values() for m in ms if m in self.users}

    def accounts(self):
        """The logins of the directory (users, and members of a group), with their names; and what is wrong."""
        with self.lock:
            self._load()
            logins = sorted(set(self.users) | {m for ms in self.groups.values() for m in ms})
            return [{"login": x, "name": self.users.get(x, "")} for x in logins], self.error

    def has(self, login):
        return any(a["login"] == login for a in self.accounts()[0])


def dev_accounts(folder):
    """(Accounts, SimDirectory) of serve --dev-roles: the roles of roles.dev.yaml, the groups of the simulated
    directory, the login in X-Catalog-Login (said by the page; anyone may say any)."""
    sim = SimDirectory(folder)
    acc = Accounts(folder, {"header": "X-Catalog-Login", "roles": "roles.dev.yaml"}, groups_of=sim.groups_of, members_of=sim.members_of)
    return acc, sim
