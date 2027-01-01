"""HTTP side of MeteorLink Catalog. No request ever writes in the data (the recordings and their files):

  - GET and HEAD read. POST is answered on a short list of routes only (do_POST), each checked against the role of
    the request: anyone may ask a video (made in the cache of the catalog, videojobs.py); where roles exist, a
    visitor proposes labels, a signed-in account gives itself a name (people.py), the team (validators) changes
    descriptions and thumbnails, asks FMDT again and decides proposals, and an admin also declares versions and
    changes the settings and the roles (POST_NEEDS, accounts.CAN). What they write is kept in the catalog folder or
    its cache;
  - roles: the login set by the front server and the groups read from the LDAP ([accounts] of catalog.toml,
    accounts.py). For the development, `catalog.py serve --dev-roles` lets the page choose its role in its header
    (anyone may then be admin: never on a public site). With neither, the only routes that write are those of the
    videos;
  - a request never carries a path: a visitor names a dataset and a session by their ids, looked up in the index;
  - what is not public is not in the tables of this server at all (no list, no search, no guessed address shows it);
  - an error never tells a path of this machine.
"""

import contextlib
import copy
import io
import json
import os
import re
import shlex
import shutil
import stat
import tempfile
import threading
import time
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler

from meteorlink.catalog import accounts
from meteorlink.catalog import fingerprint
from meteorlink.catalog import index as cindex
from meteorlink.catalog import manage
from meteorlink.catalog import admin
from meteorlink.catalog import composite
from meteorlink.catalog import download
from meteorlink.catalog import model
from meteorlink.catalog import people
from meteorlink.catalog import proposals
from meteorlink.catalog import quota
from meteorlink.catalog import settings as csettings
from meteorlink.catalog import runner
from meteorlink.catalog import thumbnail
from meteorlink.catalog import videojobs
from meteorlink.core import HERE
from meteorlink.recording import fmdtparams
from meteorlink.recording import formats
from meteorlink.recording import groundtruth
from meteorlink.recording import host
from meteorlink.recording import metadata
from meteorlink.recording import proposal as compare
from meteorlink.recording import replay
from meteorlink.recording import review
from meteorlink.recording import overlay
from meteorlink.recording import video

STATIC = os.path.join(HERE, "static")
# What is served besides the page: its own files, and what it shares with MeteorLink Campaign: the style sheets, the
# icons, the settings, and the viewer of a recorded night (app/base/, app/replay/). Nothing else of static/ (the
# modules that drive a campaign are not the business of a visitor).
JS, CSS = "text/javascript; charset=utf-8", "text/css; charset=utf-8"
STATIC_FILES = dict({"/catalog/main.js": JS, "/catalog/timeline.js": JS, "/catalog/viewer.js": JS, "/catalog/layer.js": JS, "/catalog/map.js": JS, "/catalog/world.js": JS, "/catalog/globe.js": JS, "/catalog/catalog.css": CSS,
                     "/ui/tokens.css": CSS, "/ui/dashboard.css": CSS, "/ui/base.css": CSS, "/ui/replay.css": CSS,
                     "/ui/icons.js": JS, "/ui/glyphs.js": JS, "/ui/settings.js": JS,
                     "/catalog/theme.js": JS, "/catalog/favicon.svg": "image/svg+xml"},
                    **{"/app/base/%s.js" % n: JS for n in ("core", "hooks", "level", "refresh", "theme")},
                    **{"/app/replay/%s.js" % n: JS for n in ("source", "merge", "marks", "passage", "load", "list", "draw", "overlays", "navigate", "groundtruth", "panels", "markup", "video")},
                    **{"/app/vendor/fzstd.js": JS, "/app/vendor/zstd.wasm": "application/wasm"})   # the zstd decoders of the frames (Image > Transfer compress)
OBJECTS_MAX = 500                          # labelled objects in one answer of the search
THUMB_W = 640                              # width of a thumbnail of a dataset, at most (px)
THUMBS = {}                                # dataset -> (what it shows, PNG, or None and the time of a failure)
THUMBS_LOCK = threading.Lock()
THUMB_MAKING = {}                          # dataset -> lock held while its thumbnail is made: made once, not by every visitor
THUMB_RETRY_S = 300                        # a thumbnail that could not be made is not tried again before this
# img-src data:: the cursor of the viewer while a label is placed is an SVG made in the page (an image cannot run code)
# the origin of the tiles of the map ([map] of catalog.toml), when there is one, is the only other source of images
# script-src 'wasm-unsafe-eval': the zstd decoder of the frames (app/vendor/zstd.wasm) is compiled by the page; no
# script other than the files of this server runs
CSP = ("default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; img-src 'self' data:%s; style-src 'self' 'unsafe-inline'; object-src 'none'; "
       "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
CSP_TILES = {"origin": ""}


def csp():
    return CSP % (" " + CSP_TILES["origin"] if CSP_TILES["origin"] else "")
DECODERS = threading.BoundedSemaphore(4)   # frames decoded at the same time: a crawler cannot take every core
BODY_DEADLINE = 30.0   # seconds to send the body of a POST, in all
PROPOSAL_READ = threading.BoundedSemaphore(2)   # proposals read and parsed at once (up to a few MB of JSON each)
PROPOSAL_TRIES = download.Limits(30, 3600)   # proposals tried per address and hour, kept or not (the kept ones: settings, per day)
SESSIONS = threading.BoundedSemaphore(2)   # sessions whose tracks and labels are being read at the same time
BODIES = {}                                # (dataset, session, index time) -> encoded answer of /api/session
BODIES_MAX = 8
BODIES_LOCK = threading.Lock()
READ = {}                                  # (dataset, session, index time) -> what the reader found: (tracks..., labels)
READ_MAX = 6
TRACK_HIDE = ("clip",)                     # what a track does not tell a visitor: the clip is a file of the night, not served
PUBLIC_DATASET = ("id", "title", "summary", "event", "campaign", "platform", "format", "license", "doi", "cite", "owners",
                  "sensor", "optics", "settings", "position", "former_ids", "fingerprint", "version_now")
PUBLIC_SESSION = ("id", "title", "frames", "width", "height", "pixel_format", "bit_depth", "fps", "start_utc", "end_utc",
                  "files", "bytes", "labels", "kind", "fingerprint")
# The addresses of the page (the server answers them with the page, which shows what they name):
#   /d/<dataset>   /d/<dataset>/<session>   /d/<dataset>/v<n>   and /h/<fingerprint> which leads to one of them
PAGE_RE = re.compile(r"/d/([a-z0-9][a-z0-9-]{0,63})(/(?:v\d{1,4}|[a-z0-9][a-z0-9-]{0,63}))?/?")
CAMPAIGN_RE = re.compile(r"/c/([a-z0-9][a-z0-9-]{0,63})/?")
EVENT_RE = re.compile(r"/e/([a-z0-9][a-z0-9-]{0,63})/?")
HASH_RE = re.compile(r"/h/(?:sha256:)?([0-9a-f]{%d,64})/?" % fingerprint.SHORT)
INT_RE = re.compile(r"-?\d{1,12}")
VIEWER_FORMATS = ("meteorlink-segments", "rms-ff", "video")   # what the viewer and the videos read (recording/rmsnight.py for RMS and videos); the others: their files
EXTRACT_FORMATS = ("meteorlink-segments",)   # what the extracts and the runner read (the frames as the camera gave them)
JOBS_LOCK = threading.Lock()
FILE_PATH_RE = re.compile(r"/f/([a-z0-9][a-z0-9-]{0,63})/([a-z0-9][a-z0-9-]{0,63})/([^/]{1,765})")   # names compared, never joined
NUM_RE = re.compile(r"-?\d{1,6}(\.\d{1,6})?")
ADMIN_TAB_RE = re.compile(r"/admin/(datasets|manage|proposals|computations|downloads|settings|roles|audit)/?")   # the tabs of the page


_REQ = {"at": 0.0, "folder": None, "list": []}
_REQ_LOCK = threading.Lock()


def fmdt_preview(folder, d, body):
    """The command the runner would run for these settings (runner.command, as it builds it), with what the runner said
    of its FMDT; or the first thing wrong. The names of the run are those it will have (runs/<request id>/)."""
    info = admin.runner_info(folder)
    out = {"runner": info, "command": None, "error": None}
    sid = body.get("session")
    if not any(s["id"] == sid for s in d["sessions"]):
        out["error"] = "no such session"
        return out
    vals, err = admin.check_fmdt_params(body.get("fmdt") if isinstance(body.get("fmdt"), dict) else {})
    more, toks = None, None
    if not err:
        more, err = admin.check_fmdt_more(body.get("more"))
    if not err:
        x = body.get("extra")
        toks, err = admin.check_fmdt_extra(x if x is not None else "", (info or {}).get("options"), admin.field_options(more))
    if err:
        out["error"] = err
        return out
    opts = info["opts"] if info else shlex.split(runner.DEFAULT_OPTS)
    run = "runs/<request>/"
    cmd = runner.command(".../" + ((info or {}).get("program") or "fmdt-detect"),   # without a runner: the --fmdt it will be given
                         vals, run + ".frames", opts, more, run + runner.LIVE_DIR if body.get("live_tracks") is True else None, toks)
    out["command"] = " ".join(shlex.quote(c) for c in cmd)
    out["fixed_opts_known"] = info is not None
    return out


_WAIT = {"at": -1e9, "key": None, "full": None}


def _queue_full(folder, limits):
    """Why the queue of the proposals takes none now (proposals.queue_full), None when it takes one; read at most
    every 10 s: the page asks it when a visitor proposes."""
    with _REQ_LOCK:
        if _WAIT["key"] == (folder, limits["waiting_max"]) and time.monotonic() - _WAIT["at"] < 10.0:
            return _WAIT["full"]
    full = proposals.queue_full(proposals.listing(folder), limits)
    with _REQ_LOCK:
        _WAIT.update(at=time.monotonic(), key=(folder, limits["waiting_max"]), full=full)
    return full


def _requests_cached(folder):
    """The queue of requests, read at most once a second (every viewer of a session asks it every few seconds)."""
    with _REQ_LOCK:
        if _REQ["folder"] == folder and time.monotonic() - _REQ["at"] < 1.0:
            return _REQ["list"]
    got = admin.requests(folder)
    with _REQ_LOCK:
        _REQ.update(at=time.monotonic(), folder=folder, list=got)
    return got


def _gb(n):
    return "%.2f GB" % (n / 1e9) if n >= 1e8 else "%.0f MB" % (n / 1e6)


def gzip_bytes(body):
    c = zlib.compressobj(1, zlib.DEFLATED, 31)
    return c.compress(body) + c.flush()


def _visible(d, groups):
    """THE rule of what is seen (docs/dev/catalog-security.md, "What is not public does not exist"): a public dataset by
    everyone; one with a list of groups by the accounts of one of them (groups: their set, "all" for an admin, None
    for a visitor). What is not seen does not exist."""
    vis = d.get("visibility", "public")
    if vis == "public" or groups == "all":
        return True
    return bool(groups) and isinstance(vis, list) and bool(set(vis) & set(groups))


class Catalog:
    """The index in memory: what a visitor without an account may see (datasets, events, campaigns, former ids,
    fingerprints). view(groups) is the same for an account that sees more (its groups). Reloaded when `catalog.py index`
    rewrites it."""

    def __init__(self, folder):
        self.folder, self.lock, self.mtime, self.checked = folder, threading.Lock(), 0, 0.0
        self.datasets, self.events, self.campaigns, self.info = {}, {}, {}, {}
        self.former, self.prints, self.url = {}, [], ""
        self.everything, self.idx, self.views = {}, None, {}
        self.load()

    def view(self, groups):
        """The catalog as an account of these groups sees it ("all": an admin; None or nothing: a visitor's, self).
        Made once per index and set of groups."""
        if not groups:
            return self
        key = "all" if groups == "all" else frozenset(groups)
        with self.lock:
            v = self.views.get(key)
            if v is not None and v.mtime == self.mtime:
                return v
            idx, everything = self.idx, self.everything
        if idx is None or (key != "all" and not any(_visible(d, key) and d.get("visibility") != "public" for d in everything.values())):
            return self   # nothing more for these groups: the public view
        v = copy.copy(self)
        v.load = self.load   # a change made through a view reloads the catalog itself
        v._fill(idx, everything, lambda d: _visible(d, key))
        with self.lock:
            if len(self.views) > 50:
                self.views.clear()
            self.views[key] = v
        return v

    def load(self):
        idx, mtime = cindex.read(self.folder)
        everything = {}
        for i, d in idx["datasets"].items():
            d["sessions"] = [s for s in d["sessions"] if not s.get("error")]
            everything[i] = d
        with self.lock:
            self.idx, self.everything, self.views = idx, everything, {}
        self._fill(idx, everything, lambda d: _visible(d, None), mtime)

    def _fill(self, idx, everything, seen, mtime=None):
        ds = {i: d for i, d in everything.items() if seen(d)}
        former, prints = {}, []
        for i, d in ds.items():
            former.update((f, i) for f in d.get("former_ids", []))
            # what an address /h/<fingerprint> may lead to, the first found wins: what is served now (in every
            # dataset), then the versions
            # (a session of a format the viewer does not read has no page of its own: its dataset)
            prints += [(s["fingerprint"], "/d/%s/%s" % (i, s["id"]) if d.get("format", VIEWER_FORMATS[0]) in VIEWER_FORMATS else "/d/" + i)
                       for s in d["sessions"] if s.get("fingerprint")]
            if d.get("fingerprint"):
                prints.append((d["fingerprint"], "/d/" + i))
        for i, d in ds.items():
            for v in d.get("versions", []):
                prints.append((v["fingerprint"], "/d/%s/v%d" % (i, v["version"])))
                prints += [(fp, "/d/%s/v%d" % (i, v["version"])) for fp in v["sessions"].values()]
        used_e = {d.get("event") for d in ds.values()}
        used_c = {d.get("campaign") for d in ds.values()}
        with self.lock:
            self.data_roots = idx["catalog"]["data_roots"]
            self.url = (idx["catalog"].get("url") or "").rstrip("/")
            self.datasets, self.former, self.prints = ds, former, prints
            self.events = {i: e for i, e in idx["events"].items() if i in used_e}
            self.campaigns = {i: c for i, c in idx["campaigns"].items() if i in used_c}
            c = idx["catalog"]
            self.info = {"title": c["title"], "summary": c.get("summary", ""), "built_utc": idx.get("built_utc"),
                         "publish_annotators": bool(c.get("publish_annotators"))}
            m = c.get("map")
            try:   # checked by model.load when the index was made; again here (the index is only a file)
                CSP_TILES["origin"] = model.check_map(m, "catalog.toml") if isinstance(m, dict) else ""
                self.info["map"] = {"tiles": m["tiles"], "attribution": m["attribution"], "max_zoom": m.get("max_zoom", 19)} if CSP_TILES["origin"] else None
            except model.DescriptionError:
                CSP_TILES["origin"], self.info["map"] = "", None
            if mtime is not None:
                self.cache, self.mtime, self.checked = c["cache"], mtime, time.time()

    def fresh(self):
        if time.time() - self.checked > 5:
            self.checked = time.time()
            try:
                if os.path.getmtime(os.path.join(self.cache, cindex.INDEX_FILE)) != self.mtime:
                    self.load()
            except (OSError, model.DescriptionError):
                pass   # an index being rewritten or broken: the one in memory keeps serving
        return self

    def dataset(self, did):
        """The dataset with this id, or with this former id; None when there is none (or it is not public)."""
        return self.datasets.get(did) or self.datasets.get(self.former.get(did, ""))

    def resolve(self, hexa):
        """The address a fingerprint (or its first 12+ hex characters) leads to, None when it is not known."""
        return next((to for fp, to in self.prints if fp[len("sha256:"):].startswith(hexa)), None)

    def session(self, q, any_format=False, formats=VIEWER_FORMATS):
        """(dataset, session) named by d= and s=, None when either does not exist (or is not public), or when its
        format is not one of formats (the viewer's; any_format: its files only)."""
        d = self.dataset(q.get("d", [""])[0])
        if d and not any_format and d["format"] not in formats:
            return None
        s = next((s for s in d["sessions"] if s["id"] == q.get("s", [""])[0]), None) if d else None
        if not s or os.path.realpath(s["folder"]) != s["folder"]:   # replaced by a link since the index: not served
            return None
        return d, s


class CatalogHost(host.Host):
    """What the catalog answers to recording/: the nights are the sessions of its index, none is being written."""

    def __init__(self, catalog):
        self.catalog = catalog

    def night_roots(self):
        return sorted({(os.path.dirname(s["folder"]), "night") for d in self.catalog.everything.values() for s in d["sessions"]})


def _summary(d):
    ss = d["sessions"]
    out = {k: d[k] for k in ("id", "title", "summary", "event", "campaign", "platform", "format", "license", "doi", "version_now") if k in d}
    out["fingerprint"] = fingerprint.short(d.get("fingerprint"))
    try:   # where it was recorded, when its position table says it in degrees (the map of the places)
        ll = model.coordinates(d.get("position") or {}, "") if isinstance(d.get("position"), dict) else None
    except model.DescriptionError:
        ll = None
    if ll:
        out["lat"], out["lon"] = ll
    out["viewer"] = d.get("format", VIEWER_FORMATS[0]) in VIEWER_FORMATS   # its sessions open in the viewer (else: their files)
    out["extract"] = d.get("format", EXTRACT_FORMATS[0]) in EXTRACT_FORMATS   # extracts of frames (else: its files only)
    out.update(sessions=len(ss), frames=sum(s["frames"] for s in ss), bytes=sum(s["bytes"] for s in ss),
               start_utc=min((s["start_utc"] for s in ss), default=None), end_utc=max((s["end_utc"] for s in ss), default=None),
               labels=sum(s["labels"] for s in ss))
    if ss:
        out.update(width=ss[0]["width"], height=ss[0]["height"], pixel_format=ss[0]["pixel_format"], fps=ss[0]["fps"])
    return out


READ_EXAMPLE = '''from meteorlink.recording import formats

s = formats.open_session("<folder of the session>", "%s")
print(s.frames, s.width, s.height, s.fps)
pixels = s.pixels(0)        # first frame, one value per pixel
utc = s.time_of(0)          # its UTC time, seconds since 1970'''


RUN_FILE_MAX = 64 * 1000 * 1000   # bytes: a file of a run shown to an admin (the tracks of a night: a few MB)


class Handler(BaseHTTPRequestHandler):
    server_version = "MeteorLinkCatalog"
    sys_version = ""
    timeout = 30            # a connection that sends nothing is closed
    catalog = None          # set by serve()
    dev_roles = False       # serve --dev-roles: the page says its role (development only, never with [accounts])
    jobs = None             # the queue of the videos (videojobs.Jobs)
    dev_acc = None          # with it: (accounts.Accounts, accounts.SimDirectory): the accounts of the simulated directory
    accounts = None         # accounts.Accounts of [accounts] in catalog.toml: the login from the front server, its role
    settings = None         # settings.Settings of the catalog folder (settings.toml): the limits an admin changes
    quota = None            # quota.Daily: what each place used today (bytes downloaded, proposals sent)

    def log_message(self, fmt, *args):
        if getattr(self.server, "verbose", False):
            BaseHTTPRequestHandler.log_message(self, fmt, *args)

    # ---- answers ---- #
    def _send(self, code, body, ctype, cache="no-cache", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", csp())
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code, obj):
        self.send_body(code, json.dumps(obj, separators=(",", ":"), allow_nan=False).encode())

    def send_busy(self, code, error, wait=60):
        """429 or 503: try again later (Retry-After: seconds), for a download tool that waits."""
        body = json.dumps({"error": error}).encode()
        self._send(code, body, "application/json", extra={"Retry-After": str(wait)})

    def send_body(self, code, body, packed=None):
        """A JSON answer already encoded; packed: the same, gzipped (kept by the caller for the next visitor). With
        accounts, what is answered may depend on who asks: never kept by a cache between (private, no-store)."""
        extra = {"Vary": "Accept-Encoding"}
        if len(body) > 65536 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body, extra["Content-Encoding"] = packed or gzip_bytes(body), "gzip"
        self._send(code, body, "application/json", "private, no-store" if self.accounts is not None else "no-cache", extra=extra)

    def not_found(self):
        self.send_json(404, {"error": "not found"})

    def roles_on(self):
        """Roles exist on this site: accounts (the front server and the LDAP), or --dev-roles. Without them, no route
        that writes exists (a site of reading only)."""
        return self.accounts is not None or self.dev_roles

    def login(self):
        if self.accounts is not None:
            return self.accounts.login(self.headers, self.client_address[0])
        return self.dev_login()

    def dev_login(self):
        """--dev-roles: the account of the simulated directory the page says (X-Catalog-Login), None without one."""
        if not self.dev_roles or self.dev_acc is None:
            return None
        v = self.dev_acc[0].login(self.headers, self.client_address[0])
        return v if v and self.dev_acc[1].has(v) else None

    def role(self):
        """visitor, reader, annotator, validator or admin (accounts.py). --dev-roles: the role the page says
        (visitor, annotator, validator or admin), for development only."""
        if self.accounts is not None:
            return self.accounts.role_of(self.login())
        dl = self.dev_login()
        if dl:   # an account of the simulated directory: its role as the real site would give it (roles.dev.toml + groups)
            return self.dev_acc[0].role_of(dl)
        r = self.headers.get("X-Catalog-Role")
        if self.dev_roles and r in accounts.ROLES and r != "reader":
            return r
        return "visitor"

    def can(self, need):
        return accounts.at_least(self.role(), need)

    def may(self, what):
        """May do this (accounts.CAN: propose, propose_signed, review, describe, fmdt, version, admin)."""
        need = accounts.CAN[what][0]
        return need == "visitor" or self.can(need)

    def is_admin(self):
        """Sees and does what the team does on the site (descriptions, thumbnails, proposals, FMDT, the
        administration page): a validator or an admin. The settings, the roles and the audit log: may("admin")."""
        return self.can("validator")

    def signed(self):
        """Signed in (an account, or a role of the team chosen with --dev-roles): the limits of an account."""
        return self.role() != "visitor"

    def seen(self):
        """The groups whose datasets this request may see: "all" for an admin, the LDAP groups of the account, None
        for a visitor (the public ones only)."""
        if self.accounts is None:   # --dev-roles too: anyone may say admin there, so it never shows what is not public
            return None
        login = self.login()
        if not login:
            return None
        if self.can("admin"):
            return "all"
        return self.accounts.groups(login) or None

    def unseen(self, path, oid, c):
        """True when the request or proposal oid belongs to a dataset this request may not see (hidden())."""
        if not isinstance(oid, str):
            return False
        if "/request/" in path:
            r = admin.read_request(os.path.join(c.folder, "requests", oid + ".json")) if admin.RID_RE.fullmatch(oid) else None
        else:
            r = proposals.read(c.folder, oid)
        return bool(r) and self.hidden(r.get("dataset"), c)

    def hidden(self, did, c=None):
        """True when the dataset did exists but this request may not see it: its requests, runs and proposals are not
        shown either (a validator of one group never reads the embargoed work of another)."""
        return did in self.catalog.fresh().everything and (c or self.cat()).dataset(did) is None

    def cat(self):
        """The catalog as this request may see it: the one place where what is not visible stops existing."""
        return self.catalog.fresh().view(self.seen())

    def who(self):
        """Who acts, for the audit log: the login; "<role> (dev roles)" with --dev-roles."""
        return self.login() or ("%s (dev roles)" % self.role() if self.dev_roles else "?")

    # ---- routes: every one only reads ---- #
    def get_page(self, q, code=200):
        with open(os.path.join(STATIC, "catalog.html"), "rb") as f:
            self._send(code, f.read(), "text/html; charset=utf-8")

    def redirect(self, to, code=302):
        self.send_response(code)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

    def page_at(self, u):
        """/d/..., /c/... and /h/...: the page when the address names something public, else the page with 404 (it says so).
        A former id leads to the present one (301: for good); a fingerprint to what has it (302: it may change)."""
        c = self.cat()
        m = PAGE_RE.fullmatch(u.path)
        if m:
            did, rest = m.group(1), m.group(2) or ""
            if did not in c.datasets and did in c.former:
                return self.redirect("/d/" + c.former[did] + rest + ("?" + u.query if u.query else ""), 301)
            d = c.datasets.get(did)
            ok = d and (not rest or any(rest == "/" + s["id"] for s in d["sessions"])
                        or any(rest == "/v%d" % v["version"] for v in d.get("versions", [])))
            return self.get_page({}, 200 if ok else 404)
        m = CAMPAIGN_RE.fullmatch(u.path)
        if m:   # a campaign is shown when it has a public dataset (the others are not in the tables)
            return self.get_page({}, 200 if m.group(1) in c.campaigns else 404)
        m = EVENT_RE.fullmatch(u.path)
        if m:   # the same for an event
            return self.get_page({}, 200 if m.group(1) in c.events else 404)
        m = HASH_RE.fullmatch(u.path)
        to = c.resolve(m.group(1)) if m else None
        return self.redirect(to) if to else self.get_page({}, 404)

    def get_catalog(self, q):
        c = self.cat()
        self.send_json(200, dict(c.info, datasets=[_summary(d) for _, d in sorted(c.datasets.items())],
                                 events=c.events, campaigns=c.campaigns, dev_roles=self.dev_roles and self.accounts is None,
                                 account=self.account(), dev_account=self.dev_directory() if self.dev_acc and self.accounts is None else None,
                                 composites=composite.available(), video=video.available(),
                                 proposals=self.roles_on(),   # where admins exist (roles), a visitor may propose labels
                                 roles=list(accounts.ALL_ROLES), can={k: v[0] for k, v in accounts.CAN.items()}))

    def account(self):
        """What the page shows of who is signed in (accounts only): {login, role, login_url, logout_url}."""
        if self.accounts is None:
            return None
        login = self.login()
        return {"login": login, "role": self.role(), "name": people.name_of(self.cat().folder, login), "login_url": self.accounts.login_url or None,
                "logout_url": self.accounts.logout_url or None}

    def dev_directory(self):
        """--dev-roles: the accounts of the simulated directory the page may take (each with the role the real site
        would give it), and the one it took: {"dev": true, "login", "role", "accounts", "error"}."""
        acc, sim = self.dev_acc
        users, err = sim.accounts()
        for u in users:
            u["role"] = acc.role_of(u["login"])
        dl = self.dev_login()
        return {"dev": True, "login": dl, "role": self.role(), "name": people.name_of(self.cat().folder, dl, dev=True), "accounts": users, "error": err or acc.error,
                "file": accounts.SIM_FILE}

    def get_dataset(self, q):
        c = self.cat()
        d = c.dataset(q.get("id", [""])[0])
        if not d:
            return self.not_found()
        out = {k: d[k] for k in PUBLIC_DATASET if k in d}
        out["versions"] = [{"version": v["version"], "date": v["date"], "note": v.get("note", ""), "fingerprint": v["fingerprint"],
                            "current": v["current"], "sessions": [{"id": sid, "fingerprint": fp, "still": v["still"][sid]}
                                                                  for sid, fp in v["sessions"].items()]}
                           for v in d.get("versions", [])]
        out["sessions"] = [{k: s[k] for k in PUBLIC_SESSION if k in s} for s in d["sessions"]]
        out["event_info"], out["campaign_info"] = c.events.get(d.get("event")), c.campaigns.get(d.get("campaign"))
        r = formats.reader(d["format"])
        out["reader"] = {"name": r.name, "description": r.description, "example": READ_EXAMPLE % r.name}
        out["viewer"] = d["format"] in VIEWER_FORMATS
        out["extract"] = d["format"] in EXTRACT_FORMATS
        if self.is_admin():
            out["thumbnail"] = thumbnail.read(c.folder, d)
        if self.may("describe"):   # what its event and its campaign may become: every one of the catalog
            idx = self.catalog.idx or {}
            out["choices"] = {k: {i: x.get("title", i) for i, x in sorted((idx.get(k) or {}).items())} for k in ("events", "campaigns")}
            out["tables"] = list(admin.TABLES)
            out["table_keys"] = {t: [{"key": k, "kind": kd, "unit": u, "what": w, "example": ex} for k, kd, u, w, ex in v] for t, v in admin.TABLE_KEYS.items()}
        self.send_json(200, out)

    def get_group(self, q, kind):
        """One campaign or one event: its description and its public datasets, with the times of their sessions (its
        timeline), and the events (of a campaign) or the campaigns (of an event) these datasets have."""
        c = self.cat()
        gid = q.get("id", [""])[0]
        g = (c.campaigns if kind == "campaign" else c.events).get(gid)
        if not g:
            return self.not_found()
        ds = []
        for _, d in sorted(c.datasets.items()):
            if d.get(kind) != gid:
                continue
            out = _summary(d)
            out["nights"] = [{k: s.get(k) for k in ("id", "title", "start_utc", "end_utc", "frames", "fps", "labels")} for s in d["sessions"]]
            ds.append(out)
        if kind == "campaign":
            return self.send_json(200, dict(g, datasets=ds, events={e: c.events[e] for e in {d.get("event") for d in ds} if e in c.events}))
        self.send_json(200, dict(g, datasets=ds, events={gid: g}, campaigns={k: c.campaigns[k] for k in {d.get("campaign") for d in ds} if k in c.campaigns}))

    def get_objects(self, q):
        """/api/objects: the labelled objects of every public session (the search across the catalog): class=,
        min= and max= (duration, seconds), event=, campaign=, text= (words of the note or of the dataset), sort=
        duration|time. At most OBJECTS_MAX, the longest (or the newest) first, and how many there are in all."""
        c = self.cat()
        one = lambda k: q.get(k, [""])[0].strip()
        cls, ev, camp, sort = one("class"), one("event"), one("campaign"), one("sort") or "duration"
        words = one("text").lower().split()[:8]
        try:
            lo = float(one("min")) if one("min") else None
            hi = float(one("max")) if one("max") else None
        except ValueError:
            return self.send_json(400, {"error": "min and max are durations in seconds"})
        if sort not in ("duration", "time") or any(x is not None and not (0 <= x < 1e7) for x in (lo, hi)):
            return self.send_json(400, {"error": "bad parameter"})
        out, names = [], self.names()
        for _, d in sorted(c.datasets.items()):
            if (ev and d.get("event") != ev) or (camp and d.get("campaign") != camp):
                continue
            for s in d["sessions"]:
                for o in s.get("objects", []):
                    if (cls and o["class"] != cls) or (lo is not None and o["s"] < lo) or (hi is not None and o["s"] > hi):
                        continue
                    o = dict(o, note=self.public_note(o["note"], names))   # a name withdrawn is not found either
                    if words and not all(w in (o["note"] + " " + d["title"] + " " + d["id"]).lower() for w in words):
                        continue
                    out.append(dict(o, dataset=d["id"], session=s["id"], title=d["title"], session_title=s.get("title") or s["id"]))
        out.sort(key=(lambda o: -o["s"]) if sort == "duration" else (lambda o: -o["utc"]))
        classes = sorted({o["class"] for d in c.datasets.values() for s in d["sessions"] for o in s.get("objects", [])})
        self.send_json(200, {"total": len(out), "objects": out[:OBJECTS_MAX], "max": OBJECTS_MAX, "classes": classes})

    def get_campaign(self, q):
        return self.get_group(q, "campaign")

    def get_event(self, q):
        return self.get_group(q, "event")

    def names(self):
        """How the names of the people are shown now (Administration > Settings, names.*): (annotators shown, credits
        of visitors shown, names withdrawn)."""
        st = self.settings
        return st.get("names.publish_annotators"), st.get("names.publish_proposers"), st.get("names.withdrawn")

    def public_note(self, note, names=None):
        _, pp, wd = names or self.names()
        return compare.mask_credit(note, pp, wd)

    def read_session(self, c, d, s):
        """What the readers find in a session: its replay info (every track) and its labels, as visitors may see them
        (the names as the settings say now: every label that leaves the site comes from here). None when it cannot be
        read now (an answer has been sent)."""
        got = self._read_session(c, d, s)
        if got is None:
            return None
        names = self.names()
        hide = () if names[0] else ("author", "created_by")
        labels = []
        for m in got[1]:
            m = {k: v for k, v in m.items() if k not in hide}
            if isinstance(m.get("note"), str):
                m["note"] = self.public_note(m["note"], names)
            labels.append(m)
        return got[0], labels, got[2]

    def _read_session(self, c, d, s):
        """read_session, the names not hidden yet: read once per index (the data do not change between two indexes),
        for the session answer and for the viewer."""
        key = (d["id"], s["id"], c.mtime)
        with BODIES_LOCK:
            hit = READ.get(key)
        if hit:
            return hit
        if not SESSIONS.acquire(timeout=20):
            return self.send_busy(503, "busy, try again")
        try:
            info = review.replay_info({"folder": [s["folder"]], "all": ["1"]})
            gc = review.GtContext({"folder": s["folder"]})
            marks = gc.markers()
            absent = getattr(gc, "absent", 0)
        except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError):
            return self.send_busy(503, "this session cannot be read now")
        finally:
            SESSIONS.release()
        labels = []
        for m in marks:   # the origin of a label says which FMDT track it was made from (pairing), not which night
            m = dict(m)
            o = m.get("origin")
            m["origin"] = {k: o[k] for k in ("kind", "launch", "run", "tid") if k in o} if isinstance(o, dict) else None
            labels.append(m)
        tracks = [{k: v for k, v in t.items() if k not in TRACK_HIDE} for t in info["detected"]]
        hit = (dict({k: info[k] for k in ("total", "fps", "w", "h", "fmt", "bands", "detector")}, kept=info.get("kept") or [], detected=tracks), labels, absent)
        with BODIES_LOCK:
            for k in [k for k in READ if k[2] != c.mtime] + list(READ)[:max(0, len(READ) - READ_MAX + 1)]:
                READ.pop(k, None)
            READ[key] = hit
        return hit

    def get_session(self, q):
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        d, s = ds
        nm = self.names()   # the names shown change with the settings, not with the index: part of the key
        key = (d["id"], s["id"], c.mtime, (nm[0], nm[1], tuple(nm[2])))
        with BODIES_LOCK:
            hit = BODIES.get(key)
        if hit:   # the data do not change between two indexes: the answer is made once
            return self.send_body(200, *hit)
        got = self.read_session(c, d, s)
        if got is None:
            return
        info, labels, _ = got
        out = dict(info)
        out.update(dataset=d["id"], session=s["id"], title=s.get("title") or s["id"], start_utc=s["start_utc"], end_utc=s["end_utc"],
                   ground_truth=[{k: v for k, v in m.items() if k != "origin"} for m in labels])
        body = json.dumps(out, separators=(",", ":"), allow_nan=False).encode()
        hit = (body, gzip_bytes(body) if len(body) > 65536 else None)
        with BODIES_LOCK:
            for k in [k for k in BODIES if k[2] != c.mtime] + list(BODIES)[:max(0, len(BODIES) - BODIES_MAX + 1)]:
                BODIES.pop(k, None)
            BODIES[key] = hit
        self.send_body(200, *hit)

    # ---- the viewer of MeteorLink Campaign (app/replay/), on a session named by ids: the same answers as its server,
    # without what a visitor must not see (paths, files, history) ----
    def get_replay_info(self, q):
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        got = self.read_session(c, *ds)
        if got is None:
            return
        info, _, _ = got
        d, s = ds
        run, rid = None, q.get("run", [""])[0]
        if rid:   # the tracks of a run of the runner instead of the night's: an admin's (its results are not published)
            if not self.is_admin():
                return self.not_found()
            got = runner.run_tracks(c.folder, rid, d["id"], s["id"], info["total"], (info["w"], info["h"]))
            if got is None:
                return self.not_found()
            run, tracks = got
            info = dict(info, detected=tracks)
        det = info["detected"] if q.get("all", ["0"])[0] == "1" else [t for t in info["detected"] if t.get("type") == "meteor"]
        self.send_json(200, dict(info, kind="night", name=s.get("title") or s["id"], live=False, detected=det, expected=[],
                                 expected_note=None, demo=False, dataset=d["id"], session=s["id"], run=run))

    def get_replay_progress(self, q):
        ds = self.cat().session(q)
        if not ds:
            return self.not_found()
        p = replay.progress(ds[1]["folder"])
        self.send_json(200, {"frac": p["frac"], "what": "reading the times of the frames"} if p else {"frac": None})

    def get_gt(self, q):
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        got = self.read_session(c, *ds)
        if got is None:
            return
        info, labels, absent = got
        self.send_json(200, {"kind": "night", "entries": labels, "absent": absent, "file": None, "backup": None, "history": None,
                             "note": "the ground truth published with these recordings (read only)", "classes": groundtruth.CLASSES,
                             "can_undo": False, "can_redo": False, "shared": False, "w": info["w"], "h": info["h"]})

    def get_gt_export(self, q):
        """The published ground truth of a session as an fmdt-check / fmdt-visu --gt-path file (frames of its timeline)."""
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        got = self.read_session(c, *ds)
        if got is None:
            return
        text = groundtruth.fmdt_lines([dict(m, fbeg=m["gbeg"], fend=m["gend"]) for m in got[1]])
        name = "%s_%s_gt.txt" % (ds[0]["id"], ds[1]["id"])
        self._send(200, text.encode(), "text/plain; charset=utf-8", cache="private, max-age=600",
                   extra={"Content-Disposition": 'attachment; filename="%s"' % name})

    # ---- downloads (download.py): an extract, the files of a session one by one, the small files ---- #
    def visitor(self):
        """Who asks, for the limits per address: the address of the connection; behind a front server on this machine
        (a connection from 127.0.0.1 or ::1), the one it gives in X-Real-IP, which it must set itself (never pass on
        the visitor's)."""
        peer = self.client_address[0]
        if peer in ("127.0.0.1", "::1") and (self.headers.get("X-Real-IP") or "").strip():
            return self.headers.get("X-Real-IP").strip()[:64]
        return peer

    def base_url(self):
        """http(s)://host of this site, for the links of a manifest: url = of catalog.toml when it is given, else the
        Host the visitor used, when it is a host name."""
        if self.catalog.url:
            return self.catalog.url
        h = self.headers.get("Host") or ""
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}(:\d{1,5})?|\[[0-9A-Fa-f:.]{2,45}\](:\d{1,5})?", h):
            return ""
        proxied = self.client_address[0] in ("127.0.0.1", "::1")   # as X-Real-IP: only a front server on this machine says it
        return ("https" if proxied and self.headers.get("X-Forwarded-Proto") == "https" else "http") + "://" + h

    def send_stream(self, f, size, ctype, name, code=200, extra=None):
        """A file object of size bytes, sent by blocks (an extract or a segment may weigh gigabytes)."""
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", csp())
        self.send_header("Content-Disposition", 'attachment; filename="%s"' % name)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return 0
        left, t0 = size, time.monotonic()
        try:
            while left > 0:
                blk = f.read(min(download.SEND_BLOCK, left))   # small blocks: the timeout of the socket counts per block
                if not blk:
                    break
                self.wfile.write(blk)
                left -= len(blk)
                spent = time.monotonic() - t0   # a reader too slow keeps a place others wait for: it is let go
                if spent > download.SLOW_AFTER and (size - left) / spent < download.SLOW_RATE:
                    break
        except OSError:   # the reader went away, or read nothing for the timeout of the socket
            pass
        if left > 0:
            self.close_connection = True   # the answer was cut: nothing more is written on this connection
        return size - left   # what was sent: what counts in the daily limit of the address

    # ---- the limits of a day (settings.py: their values; quota.py: what each place used) ---- #
    def daily_left(self):
        """Bytes this address may still download today; None: no limit (0 in the settings)."""
        gb = self.settings.get("downloads.account_daily_gb" if self.signed() else "downloads.visitor_daily_gb")
        return quota.left(self.quota.used("bytes", self.visitor()), gb * 1e9) if gb else None

    def over_daily(self, need):
        """True (and answered 429) when need bytes are more than this address may still download today. Else they
        are held for it at once (so that downloads at the same time cannot go beyond the limit together); counted()
        then counts what was sent, and what was held and not sent is given back at the end of the request (release)."""
        left = self.daily_left()
        if left is None:
            return False
        if need <= left:
            self.quota.add("bytes", self.visitor(), need)
            self._held = getattr(self, "_held", 0) + need
            return False
        gb = self.settings.get("downloads.account_daily_gb" if self.signed() else "downloads.visitor_daily_gb")
        wait = int(86400 - time.time() % 86400) + 1
        self.send_busy(429, "the daily limit of downloads of your address is reached (%.1f GB a day, %s left): it starts again at "
                       "00:00 UTC%s" % (gb, _gb(left), "" if self.signed() else ". The team of the catalog has larger limits"), wait)
        return True

    def counted(self, n):
        """n bytes sent to this address: counted for today (less what over_daily held for it)."""
        held, self._held = getattr(self, "_held", 0), 0
        self.quota.add("bytes", self.visitor(), n - held)

    def release(self):
        """What over_daily held for a request that sent nothing (refused after, failed): given back."""
        held, self._held = getattr(self, "_held", 0), 0
        if held:
            self.quota.add("bytes", self.visitor(), -held)

    def extract_max(self):
        return int(self.settings.get("downloads.extract_max_gb") * 1e9)

    def get_quota(self, q):
        """/api/quota: what this address (or this account) used today and may still use: bytes downloaded, proposals
        sent. The page shows it where it downloads and proposes."""
        signed = self.signed()
        gb = self.settings.get("downloads.account_daily_gb" if signed else "downloads.visitor_daily_gb")
        np = self.settings.get("proposals.account_daily" if signed else "proposals.visitor_daily") if self.roles_on() else 0
        self.send_json(200, {"signed": signed, "role": self.role(), "resets_utc": quota.resets_utc(),
                             "downloads": {"used": self.quota.used("bytes", self.visitor()), "limit": int(gb * 1e9) if gb else None},
                             "proposals": {"used": self.quota.used("proposals", self.prop_key()), "limit": np,
                                           # the queue of the team is full: nobody can propose until it has looked at some
                                           "queue_full": (self.roles_on() and q.get("p") and _queue_full(self.cat().folder,
                                                          {"waiting_max": self.settings.get("proposals.waiting_max")})) or False,
                                           # the name is shown with the new objects accepted (Settings, names.publish_proposers)
                                           "credit": bool(self.settings.get("names.publish_proposers"))},
                             "extract_max": self.extract_max()})

    def prop_key(self):
        """What the proposals of a day count for: the account (signed in), else the address."""
        login = self.login()
        return "account:" + login if login else self.visitor() if not self.signed() else "role:" + self.role()

    def get_extract(self, q):
        """/api/extract?d=&s=&a=&b=&fmt=bin|binz|fits|rms: the frames a..b of a session, as a session folder in a ZIP
        (fits: one FITS cube and the times of its frames; rms: FF files and an FTPdetectinfo of the labels).
        &check=1: only what it would be (frames, bytes), without making it. Two are made at a time, four made or
        being sent, one per address; the ZIP waits in the cache of the catalog (cache/tmp/) until it is sent."""
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        if ds[0]["format"] not in EXTRACT_FORMATS:   # RMS: its files are the data, served one by one (/f/)
            return self.send_json(400, {"error": "no extract of frames for this format: download its files"})
        a, b, fmt = q.get("a", [""])[0], q.get("b", [""])[0], q.get("fmt", ["bin"])[0]
        if not (INT_RE.fullmatch(a) and INT_RE.fullmatch(b) and len(a) < 10 and len(b) < 10) or fmt not in ("bin", "binz", "fits", "rms"):
            return self.send_json(400, {"error": "bad parameter"})
        d, s = ds
        night = review.get_night(s["folder"])
        try:
            most = self.extract_max()
            a0, b0, _, size, _, form = download.prepare(night, int(a), int(b), fmt, most, most)   # what extract() would refuse, refused now
            kept = download.frames_out.kept_as(form) if form.codec else None
        except download.TooHeavy as e:
            return self.send_json(413, {"error": str(e)})
        except download.DownloadError as e:
            return self.send_json(400, {"error": str(e)})
        except (ValueError, OSError):   # a message of the readers may name a path: never sent
            return self.send_busy(503, "these frames cannot be read now")
        most = self.extract_max()
        if size > most:
            return self.send_json(413, {"error": "%d frames weigh %.1f GB: at most %.1f GB in one extract"
                                                 % (b0 - a0 + 1, size / 1e9, most / 1e9)})
        left = self.daily_left()
        if q.get("check") == ["1"] or self.command == "HEAD":   # what it would be, without making it
            return self.send_json(200, {"first": a0, "last": b0, "frames": b0 - a0 + 1, "bytes": size, "max_bytes": most, "kept": kept,
                                        "daily_left": left, "over_daily": left is not None and size > left})
        if self.over_daily(size):
            return
        who, L = proposals.place_of(self.visitor()), download.EXTRACT_LIMIT   # an IPv6 /56 is one place
        L.n = self.settings.get("downloads.extracts_per_10min")
        if not download.SENDING.acquire(blocking=False):
            return self.send_busy(503, "other extracts are being made: try again in a minute")
        try:
            with L.lock:   # nothing is sent while the lock of the limits is held
                taken = who in L.busy
                L.busy.add(who)
            if taken:
                return self.send_busy(429, "one extract at a time: wait until the one being made or sent is done")
            try:
                if not L.allow(who):
                    return self.send_busy(429, "too many extracts from this address: try again in a few minutes", download.EXTRACT_LIMIT.s)
                got = self.read_session(c, d, s)
                if got is None:
                    return
                about = {"dataset": d["id"], "session": s["id"], "title": "%s, %s" % (d["title"], s.get("title") or s["id"]),
                         "license": d.get("license") or "not stated", "citation": d.get("cite") or d["title"],
                         "url": self.base_url() + "/d/%s/%s" % (d["id"], s["id"])}
                tmp = os.path.join(c.cache, "tmp")   # in the cache: never inside the data, not in a /tmp held in memory
                os.makedirs(tmp, exist_ok=True)
                if shutil.disk_usage(tmp).free < size * 4 + 2e9:   # the extracts made at once (4), and room left for the rest
                    return self.send_busy(503, "the disk of the cache of the site is nearly full: try again later", 600)
                with tempfile.TemporaryFile(dir=tmp) as f:
                    if not download.EXTRACTS.acquire(timeout=10):
                        return self.send_busy(503, "other extracts are being made: try again in a minute")
                    try:   # made, then the place is free for another while this one is sent
                        name, _, _ = download.extract(night, a0, b0, fmt, got[1], about, f, tmpdir=tmp, max_bytes=most, tracks=got[0].get("detected"))
                    except download.DownloadError as e:
                        return self.send_json(400, {"error": str(e)})
                    except (ValueError, OSError):
                        return self.send_busy(503, "these frames cannot be read now")
                    finally:
                        download.EXTRACTS.release()
                    total = f.tell()
                    f.seek(0)
                    download.LOG.add(c.folder, what="extract", dataset=d["id"], session=s["id"], first=a0, last=b0, fmt=fmt, bytes=total)
                    self.counted(self.send_stream(f, total, "application/zip", name))
            finally:
                with L.lock:
                    L.busy.discard(who)
        finally:
            download.SENDING.release()

    # ---- videos: asked, made in a queue (videojobs.py), then downloaded ---- #
    def video_limits(self):
        S, signed = self.settings, self.signed()
        return {"workers": S.get("videos.workers"), "queue_max": S.get("videos.queue_max"),
                "per_owner": S.get("videos.per_account" if signed else "videos.per_visitor"),
                "daily": S.get("videos.account_daily" if signed else "videos.visitor_daily")}

    def video_owner(self):
        """Whose a video is: the account, else the place (an IPv6 /56 is one place)."""
        login = self.login()
        return "account:" + login if login else "place:" + proposals.place_of(self.visitor())

    def video_plan(self, q):
        """(dataset, session, night, settings, first, last, width, height, overlays) of a video asked (the query of the
        viewer: d, s, a, b, the display settings of video.settings, ov), None when refused (answered)."""
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        if not video.available():
            return self.send_json(404, {"error": "no video on this site (ffmpeg is not installed)"})
        a, b = q.get("a", [""])[0], q.get("b", [""])[0]
        if not (INT_RE.fullmatch(a) and INT_RE.fullmatch(b) and len(a) < 10 and len(b) < 10):
            return self.send_json(400, {"error": "bad parameter"})
        d, s = ds
        night = review.get_night(s["folder"])
        try:
            ov = overlay.parse(q.get("ov", [""])[0])
            if ov and not overlay.available():
                raise video.VideoError("no overlay on this site (numpy is not installed)")
            st = video.settings(q)
            night.refresh(max_age=60)
            most = self.settings.get("videos.max_frames")
            if int(b) - int(a) + 1 > most:
                raise video.VideoError("%d frames: at most %d in one video on this site" % (int(b) - int(a) + 1, most))
            if night.absent(int(a), int(b)):
                raise video.VideoError("some of these frames were not kept: only the frames around the meteors of this night were")
            if not DECODERS.acquire(timeout=20):   # the plan reads a frame (its size): one of the frames decoded at once
                return self.send_busy(503, "busy, try again")
            try:
                a0, b0, vw, vh, _ = video.plan(night, int(a), int(b), st)
            finally:
                DECODERS.release()
        except (video.VideoError, ValueError) as e:
            return self.send_json(400, {"error": str(e) if isinstance(e, video.VideoError) or str(e).startswith("overlays") else "bad parameter"})
        except OSError:   # a message of the readers may name a path: never sent
            return self.send_busy(503, "these frames cannot be read now")
        return d, s, night, st, a0, b0, vw, vh, ov

    def video_state(self):
        L = self.video_limits()
        st = self.video_jobs().state(self.video_owner(), L)
        used = self.quota.used("videos", self.prop_key())
        st.update(daily=L["daily"], daily_used=used, overlays=overlay.available(), max_frames=self.settings.get("videos.max_frames"))
        return st

    @classmethod
    def video_jobs(cls):
        with JOBS_LOCK:   # made once, by the first request that needs it
            if cls.jobs is None:
                cls.jobs = videojobs.Jobs(cls.catalog.cache, make_video)
                cls.jobs.sweep()
            return cls.jobs

    def get_video(self, q):
        """/api/video.mp4?d=&s=&a=&b= and the display settings of the viewer (video.settings: gain, black, white,
        auto, stretch, scale, x y w h, speed; ov: overlays) &check=1: what it would be, and the state of the queue of
        the videos. A video is asked with POST /api/video/job (made in the queue, then downloaded)."""
        got = self.video_plan(q)
        if got is None:
            return
        d, s, night, st, a0, b0, vw, vh, ov = got
        left = self.daily_left()
        if q.get("check") == ["1"] or self.command == "HEAD":
            return self.send_json(200, {"first": a0, "last": b0, "frames": b0 - a0 + 1, "width": vw, "height": vh, "codec": video.available(),
                                        "max_frames": self.settings.get("videos.max_frames"), "daily_left": left,
                                        "over_daily": left is not None and left <= 0, "queue": self.video_state()})
        return self.send_json(400, {"error": "a video is asked with POST /api/video/job, made in turn, then downloaded"})

    def get_video_json(self, q):
        """/api/replay/video.json?(the query of a video): what is known of the frames of that video (recording/metadata.py), as
        visitors may see it, in a file with its name. No place: the page of the dataset says what its owner tells."""
        got = self.video_plan(q)
        if got is None:
            return
        d, s, night, st, a0, b0, vw, vh, ov = got
        seen = self.read_session(self.cat(), d, s)
        if seen is None:
            return
        if not DECODERS.acquire(timeout=20):
            return self.send_busy(503, "busy, try again")
        try:
            a0, b0, vw, vh, crop = video.plan(night, a0, b0, st)
        except video.VideoError as e:
            return self.send_json(400, {"error": str(e)})
        except (ValueError, OSError):
            return self.send_busy(503, "these frames cannot be read now")
        finally:
            DECODERS.release()
        if not SESSIONS.acquire(timeout=20):   # (the times of the whole night may have to be read: not while holding up the frames)
            return self.send_busy(503, "busy, try again")
        try:
            name = "%s_%s_%d-%d" % (d["id"], s["id"], a0 + 1, b0 + 1)
            source = {"dataset": d["id"], "session": s["id"], "title": "%s, %s" % (d["title"], s.get("title") or s["id"]), "url": self.base_url() + "/d/%s/%s" % (d["id"], s["id"]),
                      "license": d.get("license") or "not stated", "citation": d.get("cite") or d["title"]}
            pieces = metadata.extract.plan(night, a0, b0)[2]
            body = metadata.dump(metadata.build(night, a0, b0, pieces, seen[1], seen[0].get("detected"), source, name + ".mp4", less=download.NOT_TOLD,
                                                video=metadata.shown(st, crop, (vw, vh), video.fps_of(night), ov)))
        except (video.VideoError, download.DownloadError) as e:
            return self.send_json(400, {"error": str(e)})
        except (ValueError, OSError, KeyError, TypeError):
            return self.send_busy(503, "these frames cannot be read now")
        finally:
            SESSIONS.release()
        self.send_stream(io.BytesIO(body), len(body), "application/json; charset=utf-8", name + ".json")

    def post_video_job(self):
        """{d, s, a, b, display settings, ov}: a video asked; it waits its turn in the queue of the videos."""
        body = self.json_body(4096)
        if body is None:
            return
        q = {k: [str(v)] for k, v in body.items() if isinstance(v, (str, int, float)) and not isinstance(v, bool)}
        got = self.video_plan(q)
        if got is None:
            return
        d, s, night, st, a0, b0, vw, vh, ov = got
        L, key = self.video_limits(), self.prop_key()
        if L["daily"] == 0 or self.quota.used("videos", key) >= L["daily"]:
            return self.send_busy(429, "%s: thank you! It starts again at 00:00 UTC" % ("%d videos a day at most" % L["daily"] if L["daily"]
                                  else "no video for a visitor on this site"), int(86400 - time.time() % 86400) + 1)
        left = self.daily_left()
        if left is not None and left <= 0:
            return self.send_busy(429, "the downloads of today are used up: it starts again at 00:00 UTC", int(86400 - time.time() % 86400) + 1)
        objs = []
        if ov & {"gt", "fmdt"}:
            seen = self.read_session(self.cat(), d, s)   # the labels as visitors may see them (names as the settings say)
            if seen is None:
                return
            objs = overlay.objects(seen[1], seen[0].get("detected"), ov)
        url = self.base_url() + "/d/%s/%s?g=%d" % (d["id"], s["id"], a0)
        if not DECODERS.acquire(timeout=20):
            return self.send_busy(503, "busy, try again")
        try:
            u0 = night.frame(a0)[1].get("utc")
        except (ValueError, OSError):
            return self.send_busy(503, "these frames cannot be read now")
        finally:
            DECODERS.release()
        about = {"title": "%s, %s: frames %d to %d" % (d["title"], s.get("title") or s["id"], a0 + 1, b0 + 1),
                 "comment": "%s. First frame %s UTC. Shown as the viewer showed it (8 bits, display settings%s), not the data: "
                            "the frames themselves are in the extracts." % (url, video.utc_text(u0), ", " + ", ".join(sorted(ov)) if ov else ""),
                 "copyright": d.get("license") or "not stated", "artist": ", ".join(d.get("owners") or [])}
        what = {"d": d["id"], "s": s["id"], "folder": s["folder"], "a": a0, "b": b0, "st": st, "objs": objs, "time": "time" in ov,
                "about": about, "name": "%s_%s_%d-%d.mp4" % (d["id"], s["id"], a0 + 1, b0 + 1), "catalog": self.cat().folder}
        try:
            job = self.video_jobs().submit(self.video_owner(), what, L)
        except videojobs.JobError as e:
            return self.send_busy(e.code, str(e), e.retry or 60) if e.code in (429, 503) else self.send_json(e.code, {"error": str(e)})
        self.quota.add("videos", key, 1)
        self.send_json(200, {"job": job, "queue": self.video_state()})

    def get_video_job(self, q):
        """/api/video/job?id=: where a video asked is (waiting: its place; making: how far; done; failed)."""
        j = self.video_jobs().get(q.get("id", [""])[0], self.video_owner())
        return self.send_json(200, {"job": j, "queue": self.video_state()}) if j else self.not_found()

    def get_video_queue(self, q):
        """/api/video/queue: is the queue busy, may a video start now, the videos of who asks."""
        self.send_json(200, self.video_state())

    def get_video_file(self, q):
        """/api/video/file?id=: the video made (counted in the downloads of the day), until it goes (an hour)."""
        got = self.video_jobs().take(q.get("id", [""])[0], self.video_owner())
        if not got:
            return self.not_found()
        path, size, name, what = got
        if self.over_daily(size):
            return
        try:
            f = open(path, "rb")
        except OSError:
            return self.not_found()
        with f:
            download.LOG.add(self.cat().folder, what="video", dataset=what.get("d"), session=what.get("s"), first=what.get("a"), last=what.get("b"),
                             fmt="mp4", bytes=size)
            self.counted(self.send_stream(f, size, "video/mp4", name))

    def taken_names(self, me=None):
        """The names nobody may propose under but their owner (people.name_key forms): the logins of the team, the names
        the accounts gave themselves, the names of the directory. me: a login, whose own names stay free for it."""
        acc = self.accounts or (self.dev_acc[0] if self.dev_acc else None)
        mine = (me or "").casefold()
        out = set()
        if acc is not None:
            out |= acc.known_logins()
            hit = acc.members_cache
            if hit:
                out |= {people.name_key(v) for k, v in hit[2][1].items() if k.casefold() != mine and isinstance(v, str)}
        out |= {people.name_key(v) for k, v in people.names(self.cat().folder, dev=self.accounts is None).items() if k.casefold() != mine}
        out.discard(mine)
        out.discard("")
        return out

    def post_my_name(self):
        """{name}: the first and last name, or the pseudonym, a signed-in account gives itself (people.py): written
        with the labels it proposes that the team accepts, instead of its login. "" : back to the login."""
        login = self.login()
        if not login:
            return self.send_json(403, {"error": "for an account signed in"})
        body = self.json_body(1024)
        if body is None:
            return
        c = self.cat()
        try:
            before, after = people.set_name(c.folder, login, body.get("name"), dev=self.accounts is None, taken=self.taken_names(login))
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        admin.audit(c.folder, login, "account.name", before=before, after=after)
        self.send_json(200, {"ok": True, "name": after})

    def post_video_cancel(self):
        body = self.json_body(1024)
        if body is None:
            return
        ok = self.video_jobs().cancel(body.get("id"), self.video_owner())
        return self.send_json(200, {"ok": True}) if ok else self.not_found()

    def get_file(self, u):
        """/f/<dataset>/<session>/<file>: a segment of a session or the times of one, by byte ranges when asked; and
        session_<time>.json, the image size and format of the session (made here: nothing of the machine)."""
        c = self.cat()
        m = FILE_PATH_RE.fullmatch(u.path)
        ds = c.session({"d": [m.group(1)], "s": [m.group(2)]}, any_format=True) if m else None
        if not ds:
            return self.not_found()
        try:   # the name as the folder has it (a video file may hold spaces, accents...: percent-encoded in the address)
            name = urllib.parse.unquote(m.group(3), errors="strict")
        except UnicodeDecodeError:
            return self.not_found()
        if not name or len(name) > 255 or any(ord(ch) < 32 or ch in "/\\" for ch in name):
            return self.not_found()
        folder, fmt = ds[1]["folder"], ds[0]["format"]   # listed from the folder: no night is opened
        if fmt == download.SEGMENTS and name in download.session_files(folder):
            try:
                body = json.dumps(download.session_json(download.session_path(folder, name)), indent=1).encode()
            except (download.DownloadError, OSError):
                return self.not_found()
            return self._send(200, body, "application/json", cache="private, max-age=3600",
                              extra={"Content-Disposition": 'attachment; filename="%s"' % name})
        path = download.file_path(folder, name, fmt)
        if not path:
            return self.not_found()
        download.FILE_LIMIT.n = self.settings.get("downloads.files_per_10min")
        if not download.FILE_LIMIT.allow(proposals.place_of(self.visitor())):
            return self.send_busy(429, "too many downloads from this address: try again in a few minutes", download.FILE_LIMIT.s)
        if not download.FILES.acquire(timeout=5):
            return self.send_busy(503, "busy, try again")
        try:
            try:
                f = download.open_plain(path)
            except OSError:
                return self.not_found()
            with f:
                st = os.fstat(f.fileno())
                tag = '"%x-%x"' % (st.st_size, st.st_mtime_ns)
                rng = download.parse_range(self.headers.get("Range"), st.st_size)
                if rng is not None and self.headers.get("If-Range") not in (None, tag):
                    rng = None   # the file changed since the first part: all of it
                ctype = "text/csv; charset=utf-8" if name.endswith(".csv") else "text/plain; charset=utf-8" if name.endswith(".txt") else "application/octet-stream"
                extra = {"Accept-Ranges": "bytes", "ETag": tag}
                if rng and self.command != "HEAD" and self.over_daily(rng[1] - rng[0] + 1):
                    return
                if not rng and rng is not False and self.command != "HEAD" and self.over_daily(st.st_size):
                    return
                if rng is False:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % st.st_size)
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                if rng:
                    f.seek(rng[0])
                    extra["Content-Range"] = "bytes %d-%d/%d" % (rng[0], rng[1], st.st_size)
                    if self.command != "HEAD":   # a download resumed: logged with what it sends
                        download.LOG.add(c.folder, what="file", dataset=ds[0]["id"], session=ds[1]["id"], file=name,
                                         bytes=rng[1] - rng[0] + 1, range=True)
                    self.counted(self.send_stream(f, rng[1] - rng[0] + 1, ctype, name, 206, extra))
                else:
                    if self.command != "HEAD":
                        download.LOG.add(c.folder, what="file", dataset=ds[0]["id"], session=ds[1]["id"], file=name, bytes=st.st_size)
                    self.counted(self.send_stream(f, st.st_size, ctype, name, 200, extra))
        finally:
            download.FILES.release()

    def get_manifest(self, q):
        """`/api/manifest?d=[&s=][&fmt=txt|json|curl]`: the addresses of every file of a session (or of every session of a
        dataset), for a download tool: wget -x -nH --cut-dirs=1 -i manifest.txt puts them in <dataset>/<session>/;
        fmt=curl, a config of curl (curl -K) that does the same, resuming: curl is in Windows 10 and 11 (curl.exe), macOS
        and Linux."""
        c = self.cat()
        d = c.dataset(q.get("d", [""])[0])
        sid = q.get("s", [None])[0]
        fmt = q.get("fmt", ["txt"])[0]
        if not d or fmt not in ("txt", "json", "curl") or (sid is not None and not any(x["id"] == sid for x in d["sessions"])):
            return self.not_found()
        base, out = self.base_url(), []
        for s in d["sessions"]:
            if sid is not None and s["id"] != sid:
                continue
            if not c.session({"d": [d["id"]], "s": [s["id"]]}, any_format=True):
                continue
            fl = download.files(s["folder"], d["format"])   # from the folder: no night is opened
            out += [{"url": base + "/f/%s/%s/%s" % (d["id"], s["id"], urllib.parse.quote(n, safe="")), "path": "%s/%s/%s" % (d["id"], s["id"], n), "bytes": b}
                    for n, b in fl]
        name = "%s%s_manifest.%s" % (d["id"], "_" + sid if sid else "", fmt)
        if fmt == "json":
            body = json.dumps({"dataset": d["id"], "title": d["title"], "license": d.get("license"), "files": out,
                               "bytes": sum(x["bytes"] or 0 for x in out)}, indent=1).encode()
            ctype = "application/json"
        elif fmt == "curl":   # one url and its output per file; the folders made, a file already there resumed (or left as it is)
            q = lambda v: '"%s"' % v.replace("\\", "\\\\").replace('"', '\\"')
            body = ("# MeteorLink Catalog: every file of %s, for curl -K (curl.exe -K on Windows)\ncreate-dirs\ncontinue-at = \"-\"\nfail\nretry = 3\n" % d["id"]
                    + "".join("url = %s\noutput = %s\n" % (q(x["url"]), q(x["path"])) for x in out)).encode()
            ctype = "text/plain; charset=utf-8"
        else:
            body = "".join(x["url"] + "\n" for x in out).encode()
            ctype = "text/plain; charset=utf-8"
        self._send(200, body, ctype, extra={"Content-Disposition": 'attachment; filename="%s"' % name})

    def get_export(self, q, what):
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        got = self.read_session(c, *ds)
        if got is None:
            return
        info, labels, _ = got
        d, s = ds
        if what == "detections":
            body, ctype, ext = download.detections_csv(info["detected"], info["fps"]).encode(), "text/csv; charset=utf-8", "detections.csv"
        else:
            body = json.dumps({"dataset": d["id"], "session": s["id"], "classes": groundtruth.CLASSES,
                               "note": "frames count from the first frame of the session (0); utc in seconds since 1970",
                               "labels": [{k: m[k] for k in download.LABEL_KEYS if k in m} for m in labels]}, indent=1).encode()
            ctype, ext = "application/json", "ground_truth.json"
        self._send(200, body, ctype, cache="private, max-age=600",
                   extra={"Content-Disposition": 'attachment; filename="%s_%s_%s"' % (d["id"], s["id"], ext)})

    def get_detections(self, q):
        return self.get_export(q, "detections")

    def get_labels(self, q):
        return self.get_export(q, "labels")

    def get_frame(self, q):
        ds = self.cat().session(q)
        if not ds:
            return self.not_found()
        ok = lambda k, rx: all(rx.fullmatch(v) for v in q.get(k, []))
        if not (all(ok(k, INT_RE) for k in ("g", "gain", "scale", "auto", "play")) and all(ok(k, NUM_RE) for k in ("black", "white"))
                and all(v in ("linear", "sqrt", "log") for v in q.get("stretch", []))
                and all(v in review.PACKS for v in q.get("pack", []))):
            return self.send_json(400, {"error": "bad parameter"})
        if int(q.get("g", ["0"])[0]) < 0:
            return self.send_json(400, {"error": "bad parameter"})
        p = {k: q[k] for k in ("g", "gain", "scale", "auto", "black", "white", "stretch", "pack", "play") if k in q}
        p["folder"] = [ds[1]["folder"]]
        if not DECODERS.acquire(timeout=20):
            return self.send_busy(503, "busy, try again")
        try:
            png, meta = review.replay_frame(p)
        except IndexError:
            return self.send_json(404, {"error": "no such frame"})
        except (ValueError, OSError, KeyError, TypeError):
            return self.send_busy(503, "this frame cannot be read now")
        finally:
            DECODERS.release()
        meta = {k: meta[k] for k in ("g", "w", "h", "fmt", "utc", "total", "scale", "segment", "frame", "frames", "p01", "p50", "p99", "p999",
                                        "max", "saturated_pct", "black", "white", "pack", "dw", "dh") if k in meta}
        # kept by the browser only, and not for long: a dataset that stops being public stops being shown
        self._send(200, png, "application/octet-stream" if meta.get("pack") else "image/png", cache="private, max-age=600",
                   extra={"X-Frame-Meta": json.dumps(meta)})

    def get_replay_ready(self, q):
        """{ready: 0 to 1}: how far the frames a playback from frame g needs first are (review.replay_ready)."""
        ds = self.cat().session(q)
        if not ds:
            return self.not_found()
        g = q.get("g", ["0"])[0]
        if not INT_RE.fullmatch(g) or int(g) < 0:
            return self.send_json(400, {"error": "bad parameter"})
        if not DECODERS.acquire(timeout=2):   # (it may open the session; the page then plays without waiting)
            return self.send_busy(503, "busy, try again")
        try:
            r = review.replay_ready({"folder": [ds[1]["folder"]], "g": [g]})
        except (ValueError, OSError, KeyError, TypeError, IndexError):
            return self.send_busy(503, "this frame cannot be read now")
        finally:
            DECODERS.release()
        self.send_json(200, r)

    def get_thumb(self, q):
        """The thumbnail of a dataset (thumbnail.py): the choice of an admin, else its first labelled meteor, else the
        middle of its first session. Made once, kept while neither the recordings nor the choice change."""
        c = self.cat()
        d = c.dataset(q.get("d", [""])[0])
        s = next((s for s in d["sessions"] if s["frames"] > 0), None) if d else None
        if not s or any(os.path.realpath(x["folder"]) != x["folder"] for x in d["sessions"]):
            return self.not_found()
        choice = thumbnail.read(c.folder, d) if composite.available() else None
        # an index rebuilt on the same recordings keeps it; a default one is made again with a new index (new labels)
        what = (tuple((x["folder"], x["frames"], x.get("fingerprint")) for x in d["sessions"]),
                json.dumps({k: choice[k] for k in thumbnail.KEYS}) if choice else ("default", c.mtime))
        with THUMBS_LOCK:
            for k in [k for k in THUMBS if k not in c.datasets]:
                THUMBS.pop(k, None)   # a dataset no longer public
            making = THUMB_MAKING.setdefault(d["id"], threading.Lock())
        if not making.acquire(timeout=60):   # the other visitors asking it meanwhile wait for it instead of decoding it too
            return self.send_busy(503, "busy, try again")
        try:
            with THUMBS_LOCK:
                hit = THUMBS.get(d["id"])
            if not hit or hit[0] != what or (hit[1] is None and time.time() - hit[2] > THUMB_RETRY_S):
                if not DECODERS.acquire(timeout=20):
                    return self.send_busy(503, "busy, try again")
                try:
                    if d["format"] not in EXTRACT_FORMATS and not choice:   # a format of its own: the summary its reader gives (RMS: a maxpixel)
                        png = thumbnail.summary(s, d["format"], THUMB_W)
                    else:
                        try:
                            pick = choice or (thumbnail.default(d) if composite.available() else None)
                            png = thumbnail.make(d, pick)[0] if pick else thumbnail.middle(s, THUMB_W)
                        except (IndexError, ValueError, OSError, KeyError, TypeError, RuntimeError, MemoryError):
                            png = thumbnail.middle(s, THUMB_W)   # a composite that cannot be made: a plain frame
                    hit = (what, png, time.time())
                except Exception:   # whatever went wrong is kept THUMB_RETRY_S, not tried again at every visit
                    hit = (what, None, time.time())
                finally:
                    DECODERS.release()
                with THUMBS_LOCK:
                    THUMBS[d["id"]] = hit
        finally:
            making.release()
        if hit[1] is None:
            return self.send_busy(503, "this dataset has no thumbnail now")
        # asked again at every view (an admin may have chosen another one), sent again only when it changed
        tag = '"%08x"' % zlib.crc32(hit[1])
        if self.headers.get("If-None-Match") == tag:
            self.send_response(304)
            self.send_header("ETag", tag)
            self.send_header("Cache-Control", "private, no-cache")
            self.end_headers()
            return
        self._send(200, hit[1], "image/png", cache="private, no-cache", extra={"ETag": tag})

    def get_composite(self, q):
        """A composite image of a stretch of a session, for the team (is_admin) choosing a thumbnail (it costs a few
        seconds of the machine: not for a visitor). d, s, a (first frame), b (last), m (mode), x y w h (crop, all or
        none)."""
        if not self.is_admin():
            return self.not_found()
        if not composite.available():
            return self.send_busy(503, "composite images need numpy on the server (requirements.txt)")
        ds = self.cat().session(q)
        if not ds:
            return self.not_found()
        d, s = ds
        if not all(INT_RE.fullmatch(q.get(k, ["0"])[0]) for k in ("a", "b", "x", "y", "w", "h")) or len(q.get("a", [])) != 1 or len(q.get("b", [])) != 1:
            return self.send_json(400, {"error": "bad parameter"})
        crop = [int(q[k][0]) for k in ("x", "y", "w", "h")] if all(k in q for k in ("x", "y", "w", "h")) else None
        try:
            choice = thumbnail.check({"session": s["id"], "first": int(q["a"][0]), "last": int(q["b"][0]), "crop": crop,
                                      "mode": q.get("m", ["trail"])[0]}, d)
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        if not DECODERS.acquire(timeout=20):
            return self.send_busy(503, "busy, try again")
        try:
            png, info = thumbnail.make(d, choice)
        except (IndexError, ValueError, OSError, KeyError, TypeError, MemoryError) as e:
            return self.send_json(503, {"error": "this composite cannot be made now: %s" % type(e).__name__})
        finally:
            DECODERS.release()
        self._send(200, png, "image/png", cache="no-store", extra={"X-Composite": json.dumps(info)})

    def admin_body(self, most=4096, need="validator"):
        """The JSON object of a request that writes, from someone of the team with the role need; None when refused
        (answered)."""
        if not self.roles_on():
            return self.refuse()   # no role, no route: as before roles existed
        if not self.can(need):
            return self.send_json(403, {"error": "for a%s %s only" % ("n" if need[0] in "aeiou" else "", need)})
        return self.json_body(most)

    def same_site(self, origin):
        """The page that sends a POST is one of this site: its Origin is the Host asked, or the address of the site
        (url of catalog.toml: behind a front server, the Host the catalog gets may be its own, 127.0.0.1:port)."""
        o = urllib.parse.urlsplit(origin)
        if o.netloc and o.netloc == self.headers.get("Host"):
            return True
        u = urllib.parse.urlsplit(self.catalog.url or "")
        return bool(u.netloc) and (o.scheme, o.netloc.lower()) == (u.scheme, u.netloc.lower())

    def json_body(self, most, before=None, parse_lock=None):
        """The JSON object of a POST of a page of this site (Origin, JSON, at most `most` bytes); None when refused
        (answered). The body is read within BODY_DEADLINE seconds in all (a client that sends it a byte at a time is
        cut), before parse_lock is taken: only the parsing waits for it, never a slow sender."""
        origin = self.headers.get("Origin")
        if origin and not self.same_site(origin):
            return self.send_json(403, {"error": "from another site"})
        if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            return self.send_json(415, {"error": "JSON only"})
        if before is not None and not before():   # refused (answered) before anything is read: the body is left unread
            self.close_connection = True
            return None
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 < n <= most:
            if most < n <= min(2 * most, 16 * 2 ** 20):   # read and dropped, so that the page gets the answer (not a cut connection)
                left = n
                while left > 0:
                    got = self.rfile.read(min(left, 1 << 16))
                    if not got:
                        break
                    left -= len(got)
            else:
                self.close_connection = True
            return self.send_json(400, {"error": ("too large: %d MB at most" % (most // 2 ** 20) if most >= 2 ** 20 else "too large: %d kB at most"
                                                  % max(1, most // 1024)) if n > most else "bad length"})
        raw, end = [], time.monotonic() + BODY_DEADLINE
        left = n
        while left > 0:
            got = self.rfile.read1(min(left, 1 << 16))
            if not got:
                break
            raw.append(got)
            left -= len(got)
            if left > 0 and time.monotonic() > end:
                self.close_connection = True
                return self.send_json(408, {"error": "the request came too slowly"})
        if left > 0:
            self.close_connection = True
            return self.send_json(400, {"error": "bad length"})
        if parse_lock is not None and not parse_lock.acquire(timeout=15):
            self.close_connection = True
            return self.send_busy(503, "busy reading other proposals: try again in a minute", 60)
        try:
            body = json.loads(b"".join(raw))
        except (ValueError, RecursionError):   # RecursionError: JSON nested too deep
            return self.send_json(400, {"error": "not JSON"})
        finally:
            if parse_lock is not None:
                parse_lock.release()
        if not isinstance(body, dict):
            return self.send_json(400, {"error": "a JSON object expected"})
        return body

    def post_thumbnail(self):
        """The thumbnail chosen by the team (a validator or an admin) for a dataset ({"d", "session", "first", "last",
        "crop", "mode"}), or the default again ({"d", "reset": true}). Kept in the catalog folder; the card shows it at
        once."""
        body = self.admin_body()
        if body is None:
            return
        c = self.cat()
        did = body.get("d") if isinstance(body, dict) else None
        d = c.dataset(did) if isinstance(did, str) else None
        if not d:
            return self.not_found()
        try:
            if body.get("reset"):
                thumbnail.forget(c.folder, c.data_roots, d)
                kept = None
            else:
                kept = thumbnail.write(c.folder, c.data_roots, d, {k: body.get(k) for k in thumbnail.KEYS}, by=self.who())
            admin.audit(c.folder, self.who(), "thumbnail.reset" if kept is None else "thumbnail.choose", dataset=d["id"],
                        **({"choice": {k: kept.get(k) for k in thumbnail.KEYS}} if kept else {}))
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        except OSError as e:
            return self.send_json(500, {"error": "cannot be kept: %s" % type(e).__name__})
        with THUMBS_LOCK:
            THUMBS.pop(d["id"], None)
        self.send_json(200, {"ok": True, "thumbnail": kept})

    # ---- administration (admin.py): where roles exist (accounts or --dev-roles), for the team; else none of it ---- #
    def get_admin(self, q):
        """The administration, as the role of who asks sees it: a validator the proposals and the computations; an
        admin also the settings, the roles, the downloads and the audit log."""
        if not self.roles_on() or not self.is_admin():
            return self.not_found()
        c = self.cat()
        reqs = [r for r in admin.requests(c.folder) if not self.hidden(r.get("dataset"), c)]
        for r in reqs:   # what the runner left (runs/<id>/): the files the page can show
            r["files"] = runner.results(c.folder, r.get("id", "")) if admin.RID_RE.fullmatch(str(r.get("id", ""))) else {}
        top = self.may("admin")
        removed = manage.removed(c.folder) if self.may("datasets") else []
        out = {"requests": reqs, "proposals": [p for p in proposals.listing(c.folder) if not self.hidden(p.get("dataset"), c)],
               "proposals_max": min(proposals.QUEUE_MAX, self.settings.get("proposals.waiting_max")), "proposals_files_max": proposals.FILES_MAX,
               "queue_max": admin.QUEUE_MAX,
               "fields": {k: {"max": m, "help": h, "required": k in admin.REQUIRED} for k, (m, h) in admin.FIELDS.items()},
               "fmdt": [{"key": k, "option": o, "min": lo, "max": hi, "integer": i} for k, _, o, (lo, hi), i in admin.FMDT_PARAMS],
               "fmdt_more": [{"key": k, "option": o, "min": lo, "max": hi, "integer": i, "help": h} for k, o, (lo, hi), i, h in admin.FMDT_MORE],
               "datasets": [dict({k: d.get(k) or "" for k in admin.FIELDS}, id=d["id"], sessions=[s["id"] for s in d["sessions"]])
                            for _, d in sorted(c.datasets.items())],
               "who": self.who(), "role": self.role(), "can": {k: self.may(k) for k in accounts.CAN}}
        if top:
            rpath = accounts.roles_file(c.folder, self.accounts)
            roles, err = accounts.read_roles(rpath)
            out.update(removed=removed, site=[{"key": k, "max": m, "help": h, "value": c.url if k == "url" else c.info.get(k) or ""} for k, (m, h) in admin.SITE.items()], audit=admin.read_log(c.folder, "audit"), downloads=admin.downloads(c.folder), settings=self.settings.listing(),
                       accounts=self.accounts.status() if self.accounts is not None else None,
                       members=self.members_seen(q),
                       directory="simulated: " + accounts.SIM_FILE if self.accounts is None and self.dev_acc else
                       (self.accounts.ldap or "none") if self.accounts else "none",
                       roles={"file": os.path.basename(rpath), "roles": roles, "error": err, "defaults": accounts.DEFAULT_GROUPS,
                              "can": {k: {"need": n, "what": w} for k, (n, w) in accounts.CAN.items()}, "all": list(accounts.ALL_ROLES),
                              "live": self.accounts is not None})
        self.send_json(200, out)

    def members_seen(self, q):
        """The members of the groups (accounts.members), with the names they gave themselves (people.py)."""
        acc = self.accounts or (self.dev_acc[0] if self.dev_acc else None)
        if acc is None:
            return None
        m = acc.members(fresh=q.get("fresh") == ["1"])
        chosen = people.names(self.cat().folder, dev=self.accounts is None)
        m["chosen"] = {k: chosen[k] for k in m["roles"] if k in chosen}
        return m

    def get_run_live(self, q):
        """/api/run/live?d=&s=: FMDT running again on this session (a request of the team, runner.py), for every
        visitor of its viewer: how far it went and the tracks it found so far (live.json, the table of its newest
        log); the requests that wait for this session. Nothing of who asked, nor any file name."""
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        mine = [r for r in _requests_cached(c.folder) if r.get("dataset") == ds[0]["id"] and r.get("session") == ds[1]["id"]]
        run = next((r for r in mine if r.get("state") == "running" and admin.RID_RE.fullmatch(str(r.get("id", "")))), None)
        out = {"running": None, "waiting": sum(r.get("state") == "waiting" for r in mine)}
        if run:
            live = admin.read_request(os.path.join(c.folder, "runs", run["id"], runner.LIVE_FILE), 4 * 2 ** 20) or {}
            tracks = [{k: t.get(k) for k in ("id", "type", "fbeg", "fend", "xbeg", "ybeg", "xend", "yend")}
                      for t in (live.get("tracks") or []) if isinstance(t, dict)]
            num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None   # live.json is only a file
            out["running"] = {"id": run["id"], "started_utc": run.get("started_utc"), "progress": num(run.get("progress")) or 0,
                              "fmdt": run.get("fmdt"), "fmdt_more": run.get("fmdt_more"), "fmdt_extra": run.get("fmdt_extra"),
                              "frame": num(live.get("frame")), "sent": num(live.get("sent")), "total": num(live.get("total")),
                              "meteors": num(live.get("meteors")), "live_tracks": run.get("live_tracks") is True,
                              "tracks": [t for t in tracks if all(num(t[k]) is not None for k in ("id", "fbeg", "fend", "xbeg", "ybeg", "xend", "yend"))
                                         and t.get("type") == "meteor"]}
        self.send_json(200, out)

    def not_local(self):
        """--dev-roles, where anyone may say admin: the folders of the data are shown, and datasets added or removed,
        to this machine only. True when refused (answered)."""
        if not self.dev_roles or self.client_address[0] in ("127.0.0.1", "::1"):
            return False
        self.send_json(403, {"error": "a demonstration does this from its own machine only"})
        return True

    def get_admin_folders(self, q):
        """/api/admin/folders?root=&path=: the sub-folders of one folder of the data and what they hold, to choose the
        recordings of a new dataset (admin). The only answer that names folders of the machine."""
        if not self.roles_on() or not self.may("datasets"):
            return self.not_found()
        if self.not_local():
            return
        try:
            self.send_json(200, manage.browse(self.cat().folder, q.get("root", [""])[0], q.get("path", [""])[0]))
        except (ValueError, OSError) as e:
            self.send_json(400, {"error": str(e) if isinstance(e, ValueError) else "this folder cannot be read"})

    def get_admin_fmdt(self, q):
        """/api/admin/fmdt?d=&s=: what the panel FMDT of the viewer needs (validator and admin): the settings and their
        bounds, the requests of this session, what the runner said of its FMDT."""
        if not self.roles_on() or not self.may("fmdt"):
            return self.not_found()
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        mine = [r for r in admin.requests(c.folder) if r.get("dataset") == ds[0]["id"] and r.get("session") == ds[1]["id"]]
        keep = ("id", "utc", "state", "options", "progress", "tracks", "meteors", "error", "fmdt", "fmdt_more", "fmdt_extra", "live_tracks", "note")
        self.send_json(200, {"fmdt": [{"key": k, "option": o, "min": lo, "max": hi, "integer": i} for k, _, o, (lo, hi), i in admin.FMDT_PARAMS],
                             "fmdt_more": [{"key": k, "option": o, "min": lo, "max": hi, "integer": i, "help": h} for k, o, (lo, hi), i, h in admin.FMDT_MORE],
                             "requests": [{k: r.get(k) for k in keep} for r in sorted(mine, key=lambda r: str(r.get("id")), reverse=True)][:20],
                             "runner": admin.runner_info(c.folder), "frames": sum(int(s.get("frames") or 0) for s in [ds[1]]),
                             "extra_max": fmdtparams.EXTRA_MAX})

    def get_admin_runs(self, q):
        """The runs of one session that ended well, for the viewer of an admin (its tracks next to the night's)."""
        if not self.roles_on() or not self.is_admin():
            return self.not_found()
        c = self.cat()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        if ds[0]["format"] not in EXTRACT_FORMATS:   # the runner reads the frames of MeteorLink only: no run of it
            return self.send_json(200, {"runs": []})
        self.send_json(200, {"runs": runner.session_runs(c.folder, ds[0]["id"], ds[1]["id"])})

    def get_admin_run(self, q):
        """One file a run of the runner left (tracks.txt, stderr.log, fmdt_params.txt, run.json), as text."""
        if not self.roles_on() or not self.is_admin():
            return self.not_found()
        rid, name = q.get("id", [""])[0], q.get("f", [""])[0]
        if not admin.RID_RE.fullmatch(rid) or name not in runner.RESULT_FILES:
            return self.not_found()
        req = next((r for r in admin.requests(self.cat().folder) if r.get("id") == rid), None)
        if req is None or self.hidden(req.get("dataset")):   # the run of a dataset this account may not see: none
            return self.not_found()
        try:   # never through a link, the folder of the run included, even one put there after a check
            dfd = os.open(os.path.join(self.cat().folder, "runs", rid), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            return self.not_found()
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
        except OSError:
            return self.not_found()
        finally:
            os.close(dfd)
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > RUN_FILE_MAX:
                return self.not_found()
            body = f.read()
        self._send(200, body, "text/plain; charset=utf-8", extra={"Content-Disposition": 'attachment; filename="%s_%s"' % (rid, name)})

    # ---- proposals of labels by the visitors (proposals.py) ---- #
    def post_proposal(self):
        """{"d", "s", "name", "file", "email", "comment"}: the labels of a visitor (layer.toFile), put in the queue of
        the team. At most proposals.visitor_daily a day from one address (an account: proposals.account_daily, counted
        by account); an annotator's is sent under the login."""
        if not self.roles_on():
            return self.refuse()   # no admin to read them: the route does not exist
        signed = self.may("propose_signed")
        most = self.settings.get("proposals.account_daily" if self.signed() else "proposals.visitor_daily")
        key = self.prop_key()

        def allowed():   # after the checks of the site (a page of another site cannot use up the limit of an address), before reading
            if not PROPOSAL_TRIES.allow(proposals.place_of(self.visitor())):   # refused ones too: reading them costs
                self.send_busy(429, "too many tries from this address: try again in an hour", PROPOSAL_TRIES.s)
                return False
            if self.quota.used("proposals", key) >= most:
                self.send_busy(429, "%d proposals a day at most from %s: thank you! It starts again at 00:00 UTC"
                               % (most, "your account" if self.login() else "one address"), int(86400 - time.time() % 86400) + 1)
                return False
            return True
        # what max_objects objects take as the page writes them (about 600 bytes each), never more than BODY_MAX
        cap = min(proposals.BODY_MAX, 64 * 1024 + 600 * int(self.settings.get("proposals.max_objects")))
        body = self.json_body(cap, before=allowed, parse_lock=PROPOSAL_READ)   # read first: a slow sender holds no slot
        if body is None:
            return
        c = self.cat()
        d, s = body.get("d"), body.get("s")
        ds = c.session({"d": [d], "s": [s]}) if isinstance(d, str) and isinstance(s, str) else None
        if not ds:
            return self.not_found()
        S = self.settings
        limits = {k: S.get("proposals." + k) for k in ("max_objects", "max_per_minute", "max_in_10s", "waiting_max")}
        login = self.login() if signed else None
        # an account proposes under the name it gave itself (the menu of its account), else its login
        name = (people.name_of(c.folder, login, dev=self.accounts is None) or login) if login else body.get("name")
        if not login and isinstance(name, str) and people.name_key(name) in self.taken_names():
            return self.send_json(400, {"error": "this name is that of someone of the team: choose another (or sign in)"})
        try:
            r = proposals.submit(c.folder, ds[0], ds[1], body.get("file"), name, self.visitor(), email=body.get("email"),
                                 comment=body.get("comment"), limits=limits, login=login)
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        except OSError as e:
            return self.send_json(500, {"error": "cannot be kept now: %s" % type(e).__name__})
        self.quota.add("proposals", key, 1)
        self.send_json(200, {"ok": True, "proposal": r, "left": max(0, most - self.quota.used("proposals", key))})

    def _proposal(self, q):
        """(catalog, proposal, (dataset, session) or None) for the team (is_admin); None when refused (answered)."""
        if not self.roles_on() or not self.is_admin():
            return self.not_found()
        c = self.cat()
        r = proposals.read(c.folder, q.get("id", [""])[0])
        if r is None or self.hidden(r.get("dataset"), c):
            return self.not_found()
        return c, r, c.session({"d": [r.get("dataset", "")], "s": [r.get("session", "")]})

    def get_admin_proposal(self, q):
        """One proposal and its differences with the published ground truth (recording/proposal.py, as Campaign shows them)."""
        got = self._proposal(q)
        if got is None:
            return
        c, r, ds = got
        diff, why = None, None
        if not ds:
            why = "this session is not published now"
        elif not SESSIONS.acquire(timeout=20):
            return self.send_busy(503, "busy, try again")
        else:
            try:
                gc = review.GtContext({"folder": ds[1]["folder"]})
                diff = compare.proposal(proposals.as_file(r), gc.night, gc.markers(), gc.size())
            except compare.ProposalError as e:
                why = str(e)
            except (ValueError, OSError, KeyError, TypeError, IndexError):
                why = "this session cannot be read now"
            finally:
                SESSIONS.release()
        self.send_json(200, {"proposal": r, "diff": diff, "diff_error": why})

    def get_admin_proposal_file(self, q):
        """The proposal as a file of labels, for Proposal... of the Viewer of MeteorLink Campaign."""
        got = self._proposal(q)
        if got is None:
            return
        c, r, ds = got
        title = ds and "%s, %s" % (ds[0]["title"], ds[1].get("title") or ds[1]["id"])
        body = json.dumps(proposals.as_file(r, title, self.base_url() + "/d/%s/%s" % (r["dataset"], r["session"])), indent=1).encode()
        self._send(200, body, "application/json", extra={"Content-Disposition": 'attachment; filename="%s_%s_%s.json"'
                                                         % (r["dataset"], r["session"], r["id"])})

    # what each route that writes needs (accounts.CAN): the server checks it, whatever the page shows
    POST_NEEDS = {"/api/admin/dataset": "describe", "/api/admin/dataset/table": "describe", "/api/admin/version": "version", "/api/admin/request": "fmdt",
                  "/api/admin/dataset/add": "datasets", "/api/admin/dataset/remove": "datasets", "/api/admin/dataset/restore": "datasets",
                  "/api/admin/request/cancel": "fmdt", "/api/admin/fmdt/preview": "fmdt", "/api/admin/proposal/state": "review", "/api/admin/proposal/remove": "review",
                  "/api/admin/proposal/decide": "review",
                  "/api/admin/settings": "admin", "/api/admin/site": "admin", "/api/admin/roles": "admin"}

    def post_admin(self, path):
        body = self.admin_body(64 * 1024 if path in ("/api/admin/roles", "/api/admin/dataset/add") else 512 * 1024 if path == "/api/admin/proposal/decide" else 4096,   # the roles: up to 500 logins and 500 groups; the decisions of 10 000 objects
                               need=accounts.CAN[self.POST_NEEDS[path]][0])
        if body is None:
            return
        c = self.cat()
        try:
            if path in ("/api/admin/dataset", "/api/admin/dataset/table"):
                d = c.dataset(body.get("d") if isinstance(body.get("d"), str) else "")
                if not d:
                    return self.not_found()
                if path == "/api/admin/dataset":
                    before, after = admin.set_field(c.folder, d["id"], body.get("field"), body.get("value"), self.who())
                else:
                    before, after = admin.set_table_key(c.folder, d["id"], body.get("table"), body.get("key"), body.get("value"), self.who())
                c.load()   # the index just changed: every page shows it at once, not in 5 s
                return self.send_json(200, {"ok": True, "before": before, "after": after})
            if path == "/api/admin/version":   # the recordings as they are, declared the next version (to be cited)
                d = c.dataset(body.get("d") if isinstance(body.get("d"), str) else "")
                if not d:
                    return self.not_found()
                v = admin.declare_version(c.folder, d["id"], body.get("note"), self.who(),
                                          body.get("fingerprint") if isinstance(body.get("fingerprint"), str) else None)
                c.load()
                return self.send_json(200, {"ok": True, "version": v})
            if path in ("/api/admin/dataset/add", "/api/admin/dataset/remove", "/api/admin/dataset/restore"):
                if self.not_local():
                    return
                if path == "/api/admin/dataset/remove":
                    d = c.dataset(body.get("d") if isinstance(body.get("d"), str) else "")
                    if not d:
                        return self.not_found()
                    out = {"kept": manage.remove(c.folder, d["id"], body.get("confirm"), self.who())}
                elif path == "/api/admin/dataset/restore":
                    out = {"id": manage.restore(c.folder, body.get("name"), self.who())}
                else:
                    out = {"id": manage.add(c.folder, body, self.who())}
                c.load()
                return self.send_json(200, dict(out, ok=True))
            if path == "/api/admin/site":
                if self.not_local():
                    return
                before, after = admin.set_site(c.folder, body.get("key"), body.get("value"), self.who())
                c.load()
                return self.send_json(200, {"ok": True, "before": before, "after": after})
            if path == "/api/admin/settings":
                key = body.get("key")
                before, after = self.settings.set(key, body.get("value"))
                admin.audit(c.folder, self.who(), "settings", key=key, before=before, after=after)
                return self.send_json(200, {"ok": True, "before": before, "after": after, "settings": self.settings.listing()})
            if path == "/api/admin/roles":
                rpath = accounts.roles_file(c.folder, self.accounts)
                before, after = accounts.set_role(rpath, body.get("role"), body.get("users"), body.get("groups"))
                admin.audit(c.folder, self.who(), "roles", role=body.get("role"), before=before, after=after)
                if self.accounts is not None:
                    self.accounts.reload()
                return self.send_json(200, {"ok": True, "before": before, "after": after})
            if path == "/api/admin/request":
                d = c.dataset(body.get("d") if isinstance(body.get("d"), str) else "")
                if not d:
                    return self.not_found()
                return self.send_json(200, {"ok": True, "request": admin.add_request(c.folder, d, body.get("session"), body.get("fmdt"),
                                                                                       body.get("note"), self.who(), body.get("more"),
                                                                                       body.get("extra"), body.get("live_tracks", False))})
            if path == "/api/admin/fmdt/preview":
                d = c.dataset(body.get("d") if isinstance(body.get("d"), str) else "")
                if not d:
                    return self.not_found()
                return self.send_json(200, fmdt_preview(c.folder, d, body))
            if path in ("/api/admin/request/cancel", "/api/admin/proposal/state", "/api/admin/proposal/decide") and self.unseen(path, body.get("id"), c):
                return self.send_json(404, {"error": "no such " + ("request" if "request" in path else "proposal")})   # as if absent
            if path == "/api/admin/proposal/remove" and isinstance(body.get("ids"), list) and any(self.unseen(path, x, c) for x in body["ids"]):
                return self.send_json(404, {"error": "no such proposal"})
            if path == "/api/admin/request/cancel":
                return self.send_json(200, {"ok": True, "request": admin.cancel_request(c.folder, body.get("id"), self.who())})
            if path == "/api/admin/proposal/state":
                return self.send_json(200, {"ok": True, "proposal": proposals.set_state(c.folder, body.get("id"), body.get("state"), self.who())})
            if path == "/api/admin/proposal/decide":   # object by object, as a merge
                skip = body.get("skip") if isinstance(body.get("skip"), list) else []
                return self.send_json(200, {"ok": True, "proposal": proposals.decide(c.folder, body.get("id"), body.get("decisions"), self.who(), skip=skip[:proposals.ENTRIES_MAX])})
            if path == "/api/admin/proposal/remove":
                return self.send_json(200, {"ok": True, "removed": proposals.remove(c.folder, body.get("ids"), self.who())})
        except csettings.SettingsError as e:
            return self.send_json(400, {"error": str(e)})
        except KeyError as e:
            return self.send_json(404, {"error": str(e.args[0])})
        except (ValueError, TypeError) as e:   # TypeError: a body of the wrong shape
            return self.send_json(400, {"error": str(e) if isinstance(e, ValueError) else "bad parameter"})
        except OSError as e:
            return self.send_json(500, {"error": "cannot be written: %s" % type(e).__name__})
        return self.refuse()

    def get_static(self, path):
        ctype = STATIC_FILES.get(path)   # a fixed list: the address is never turned into a path
        if not ctype:
            return self.not_found()
        with open(os.path.join(STATIC, *path.strip("/").split("/")), "rb") as f:
            self._send(200, f.read(), ctype)

    GET = {"/": get_page, "/api/catalog": get_catalog, "/api/dataset": get_dataset, "/api/campaign": get_campaign, "/api/event": get_event, "/api/objects": get_objects, "/api/session": get_session,
           "/api/frame.png": get_frame, "/api/thumb.png": get_thumb, "/api/composite.png": get_composite,
           "/api/replay/info": get_replay_info, "/api/replay/frame.png": get_frame, "/api/replay/ready": get_replay_ready, "/api/replay/progress": get_replay_progress,
           "/api/gt": get_gt, "/api/gt/export": get_gt_export, "/api/extract": get_extract, "/api/manifest": get_manifest,
           "/api/detections.csv": get_detections, "/api/ground_truth.json": get_labels, "/api/admin": get_admin, "/api/admin/run": get_admin_run,
           "/api/admin/runs": get_admin_runs, "/api/admin/fmdt": get_admin_fmdt, "/api/admin/folders": get_admin_folders, "/api/video.mp4": get_video,
           "/api/video/job": get_video_job, "/api/video/queue": get_video_queue, "/api/video/file": get_video_file,
           "/api/admin/proposal": get_admin_proposal, "/api/admin/proposal/file": get_admin_proposal_file,
           "/api/replay/video.mp4": get_video, "/api/replay/video.json": get_video_json, "/api/quota": get_quota, "/api/run/live": get_run_live}   # the address the shared page asks (app/replay/video.js), as MeteorLink Campaign

    def foreign_host(self):
        """--dev-roles (anyone may say admin): a request whose Host is not this machine is refused (answered), so that
        a page of another site whose name was pointed at 127.0.0.1 (DNS rebinding) cannot use the demonstration."""
        if not self.dev_roles:
            return False
        h = (self.headers.get("Host") or "").strip().lower()
        name = h[1:h.index("]")] if h.startswith("[") and "]" in h else h.rsplit(":", 1)[0] if h.count(":") == 1 else h
        if name in ("localhost", "127.0.0.1", "::1") or name.endswith(".localhost"):
            return False
        self.send_json(421, {"error": "a demonstration answers on this machine only (Host: localhost or 127.0.0.1)"})
        return True

    def do_GET(self):
        try:
            if self.foreign_host():
                return
            u = urllib.parse.urlsplit(self.path)
            if len(self.path) > 2000:
                return self.send_json(414, {"error": "address too long"})
            if u.path.startswith(("/d/", "/c/", "/e/", "/h/")):
                return self.page_at(u)
            if u.path.startswith("/f/"):
                return self.get_file(u)
            if u.path in ("/objects", "/objects/"):   # the page of the search across the catalog
                return self.get_page({})
            if u.path in ("/admin", "/admin/") or ADMIN_TAB_RE.fullmatch(u.path):   # the page of the team: only where roles exist
                return self.get_page({}, 200 if self.roles_on() else 404)
            fn = self.GET.get(u.path)
            if fn:
                try:
                    q = urllib.parse.parse_qs(u.query, max_num_fields=20)
                except ValueError:
                    return self.send_json(400, {"error": "too many parameters"})
                return fn(self, q)
            return self.get_static(u.path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:   # never a traceback nor a path to the visitor
            if getattr(self.server, "verbose", False):
                self.log_error("error on %s: %s: %s", self.path, type(e).__name__, e)
            try:
                self.send_json(500, {"error": "internal error"})
            except OSError:
                pass
        finally:
            self.release()

    do_HEAD = do_GET

    def refuse(self):
        self.send_response(405)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        try:
            if self.foreign_host():
                return
            path = urllib.parse.urlsplit(self.path).path
            if path == "/api/thumbnail":
                return self.post_thumbnail()
            if path in self.POST_NEEDS:
                return self.post_admin(path)
            if path == "/api/proposal":
                return self.post_proposal()
            if path == "/api/video/job":
                return self.post_video_job()
            if path == "/api/me/name":
                return self.post_my_name()
            if path == "/api/video/job/cancel":
                return self.post_video_cancel()
            return self.refuse()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            if getattr(self.server, "verbose", False):
                self.log_error("error on POST %s: %s: %s", self.path, type(e).__name__, e)
            try:
                self.send_json(500, {"error": "internal error"})
            except OSError:
                pass

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = refuse


def make_video(job, say):
    """A video of the queue (videojobs.py), in a worker: made to a file beside, then given its name (a download never
    sees half of it)."""
    night = review.get_night(job["folder"])
    night.refresh(max_age=60)
    tmp = job["path"] + ".part"
    try:
        info = video.make(night, job["a"], job["b"], job["st"], tmp, job["about"], say, job["objs"], job["time"])
        os.replace(tmp, job["path"])
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise
    return info


def prepare(folder, dev_roles=False, accounts_=None):
    """Load the index of the catalog folder and tell recording/ where the nights are. Returns the Catalog. accounts_:
    the accounts.Accounts of the site (never with dev_roles)."""
    if dev_roles and accounts_ is not None:
        raise accounts.AccountsError("--dev-roles and [accounts]: one or the other")
    c = Catalog(folder)
    Handler.settings = csettings.Settings(folder, "settings.dev.toml" if dev_roles else None,
                                          {"names.publish_annotators": bool(c.info["publish_annotators"])})
    Handler.quota = quota.Daily(folder, c.cache)
    Handler.dev_roles = bool(dev_roles)
    Handler.dev_acc = accounts.dev_accounts(folder) if dev_roles else None
    Handler.accounts = accounts_
    acc = accounts_ or (Handler.dev_acc[0] if Handler.dev_acc else None)
    if acc is not None:   # the members of the groups read once at start (in the background): their logins and names are taken
        threading.Thread(target=lambda: acc.members(pause=False), name="members", daemon=True).start()
    host.set_host(CatalogHost(c))
    replay.set_traj_dir(None)   # nothing is computed into the nights nor anywhere else:
    replay.set_follow(False)    # the tracks are those the recording left (tracks.txt, saved trajectories)
    Handler.catalog = c
    Handler.jobs = None   # the queue of the videos of this catalog, made when first asked
    return c
