"""First installation of a Catalog from the web (docs/users/install-catalog.md): `catalog.py serve FOLDER` while FOLDER
has no catalog.toml.

A small server apart, which knows one page. Nothing can be read nor written through it without a **code** made at each
start and printed on the machine only (the terminal, or the journal of the service): without it the first visitor
would choose the folders the site publishes and its admin. The page then asks for the title, the folders of the
recordings and, for a site with accounts, the login of the first admin. It writes catalog.toml (and proxy.secret with
accounts), makes the index, and stops: the site itself starts in its place. A file that exists is never replaced, and
once catalog.toml is there this server is never started again.
"""

import hmac
import json
import os
import pwd
import re
import secrets
import threading
import tomllib
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from meteorlink.catalog import accounts
from meteorlink.catalog import index as cindex
from meteorlink.catalog import model, tomledit, web

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # nothing that reads as something else (I L O 0 1)
BODY_MAX = 32 * 1024
URL_RE = re.compile(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?")
CSP = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
STATIC_FILES = {k: v for k, v in web.STATIC_FILES.items() if k.startswith("/ui/") or k in ("/catalog/theme.js", "/catalog/favicon.svg", "/catalog/catalog.css")}
STATIC_FILES["/catalog/setup.js"] = web.JS
ACCOUNT_KEYS = ("header", "rescue_admin", "ldap", "groups_base", "users_base", "login_url", "logout_url")


def _user():
    """Who runs this program, whatever the environment says."""
    try:
        return pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        return str(os.geteuid())


def needed(folder):
    """No catalog.toml yet. A catalog.yaml of before is not a new catalog: `serve` says what is wrong."""
    return not any(os.path.lexists(os.path.join(folder, n)) for n in ("catalog.toml", "catalog.yaml"))


def new_code():
    """60 bits: no number of tries through the web finds it, so nobody has to be locked out."""
    c = "".join(secrets.choice(ALPHABET) for _ in range(12))
    return "-".join((c[:4], c[4:8], c[8:]))


def same_code(given, code):
    plain = lambda x: re.sub(r"[^A-Z0-9]", "", x.upper()).encode()
    return isinstance(given, str) and len(given) < 100 and hmac.compare_digest(plain(given), plain(code))


def _text(body, key, most, required=False):
    v = body.get(key) or ""
    if not isinstance(v, str) or len(v.strip()) > most or any(ord(c) < 32 for c in v.strip()):
        raise ValueError("%s: one line of %d characters at most" % (key, most))
    if required and not v.strip():
        raise ValueError("%s is needed" % key)
    return v.strip()


def _roots(given):
    if not isinstance(given, list) or not given or len(given) > 50 or not all(isinstance(r, str) for r in given):
        raise ValueError("data_roots: the folders of the recordings, one at least")
    out = []
    for r in given:
        p = os.path.expanduser(r.strip())
        if not os.path.isabs(p) or "\x00" in p:
            raise ValueError("data_roots: a whole path is expected (/...): %s" % r[:200])
        if not os.path.isdir(p):
            raise ValueError("data_roots: %s is not a folder of this machine" % p)
        if not os.access(p, os.R_OK | os.X_OK):
            raise ValueError("data_roots: %s cannot be read by the user %s" % (p, _user()))
        out.append(p)
    return out


def write(folder, body):
    """Check everything, then write the catalog. Returns {"accounts", "secret_file", "header", "datasets"}."""
    folder = os.path.abspath(folder)
    cpath = os.path.join(folder, "catalog.toml")
    keys = [("title", _text(body, "title", 200, True)), ("summary", _text(body, "summary", 500)), ("url", _text(body, "url", 300).rstrip("/")),
            ("data_roots", _roots(body.get("data_roots")))]
    if keys[2][1] and not URL_RE.fullmatch(keys[2][1]):
        raise ValueError("url: the address of the site, https://meteors.example.org")
    acc = body.get("accounts")
    lines = ["# Written by the first installation of MeteorLink Catalog; changed by hand from now on, then the site is started again."]
    lines += ["%s = %s" % (k, tomledit.value(v)) for k, v in keys if v]
    if acc is not None:
        if not isinstance(acc, dict):
            raise ValueError("accounts: a table")
        conf = {k: _text(acc, k, 300, k in ("header", "rescue_admin")) for k in ACCOUNT_KEYS}
        lines += ["", "[accounts]"] + ["%s = %s" % (k, tomledit.value(v)) for k, v in conf.items() if v]
        lines += ['proxy_secret_file = "proxy.secret"']
    text = "\n".join(lines) + "\n"
    model.check_catalog(folder, tomllib.loads(text), cpath)   # before anything is written
    made = []
    try:
        for sub in ("", "datasets", "events", "campaigns"):
            os.makedirs(os.path.join(folder, sub), exist_ok=True)
        if acc is not None:
            sec = os.path.join(folder, "proxy.secret")
            if not os.path.lexists(sec):
                tomledit.create(sec, secrets.token_hex(32) + "\n", 0o600)
                made.append(sec)
            accounts.Accounts(folder, tomllib.loads(text)["accounts"])
        tomledit.create(cpath, text)
        made.append(cpath)
        idx = cindex.build(folder)   # descriptions may be there already
        cindex.write(idx)
    except BaseException:
        for p in made:   # the files made here, a moment ago
            os.remove(p)
        raise
    return {"accounts": acc is not None, "secret_file": os.path.join(folder, "proxy.secret") if acc is not None else None,
            "header": conf["header"] if acc is not None else None, "datasets": len(idx["datasets"])}


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, timeout = "MeteorLinkCatalog", "", 15

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     ("Content-Security-Policy", CSP), ("Referrer-Policy", "same-origin")):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code, obj):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        name = "catalog/setup.html" if path == "/" else path.strip("/") if path in STATIC_FILES else None
        if not name:   # the page asks /api/catalog until the site itself answers
            return self.send_json(404, {"error": "this catalog is not set up yet"})
        with open(os.path.join(web.STATIC, *name.split("/")), "rb") as f:
            self._send(200, f.read(), STATIC_FILES.get(path, "text/html; charset=utf-8"))

    do_HEAD = do_GET

    def do_POST(self):
        srv, path = self.server, urllib.parse.urlsplit(self.path).path
        self.close_connection = True
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if path not in ("/api/setup/check", "/api/setup") or not 0 < n <= BODY_MAX \
                or (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            return self.send_json(400, {"error": "bad request"})
        try:
            body = json.loads(self.rfile.read(n))
        except (ValueError, RecursionError):
            return self.send_json(400, {"error": "not JSON"})
        if not isinstance(body, dict) or not same_code(body.get("code"), srv.code):   # before anything of the machine is said
            return self.send_json(403, {"error": "this is not the code printed on the machine (it changes at every start)"})
        if path == "/api/setup/check":
            return self.send_json(200, {"folder": srv.folder, "user": _user()})
        with srv.once:
            if srv.done.is_set():
                return self.send_json(409, {"error": "already set up"})
            try:
                out = write(srv.folder, body)
            except FileExistsError as e:
                return self.send_json(409, {"error": "%s is there already: nothing was changed" % e.filename})
            except OSError as e:
                return self.send_json(400, {"error": "%s cannot be written: %s" % (e.filename or srv.folder, e.strerror or type(e).__name__)})
            except ValueError as e:   # DescriptionError and AccountsError too
                return self.send_json(400, {"error": str(e)})
            try:
                self.send_json(200, dict(out, ok=True))
            finally:
                srv.done.set()


def server(folder, bind, port):
    srv = ThreadingHTTPServer((bind, port), Handler)
    srv.daemon_threads = True
    srv.folder, srv.code, srv.done, srv.once = os.path.abspath(folder), new_code(), threading.Event(), threading.Lock()
    return srv


def run(folder, bind, port, say=print):
    """Serve the page of the installation until it is done. False when stopped before (Ctrl+C)."""
    srv = server(folder, bind, port)
    say("No catalog.toml in %s: this catalog is not set up yet." % srv.folder)
    say("Open http://%s:%d/ and give this code (another one is made at every start):\n\n    %s\n" % (bind, srv.server_address[1], srv.code))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        srv.done.wait()
        say("The catalog is set up in %s." % srv.folder)
        return True
    except KeyboardInterrupt:
        return False
    finally:
        srv.shutdown()
        srv.server_close()
