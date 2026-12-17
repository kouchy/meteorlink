"""HTTP side of MeteorLink Catalog. Read-only by construction:

  - only GET and HEAD are answered; there is no route that writes;
  - a request never carries a path: a visitor names a dataset and a session by their ids, looked up in the index;
  - what is not public is not in the tables of this server at all (no list, no search, no guessed address shows it);
  - an error never tells a path of this machine.
"""

import json
import os
import re
import threading
import time
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler

from meteorlink.catalog import index as cindex
from meteorlink.catalog import model
from meteorlink.core import HERE
from meteorlink.review import formats
from meteorlink.review import host
from meteorlink.review import replay
from meteorlink.review import review

STATIC = os.path.join(HERE, "static")
STATIC_DIRS = ("ui", "app", "catalog")
STATIC_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
                ".html": "text/html; charset=utf-8"}
CSP = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; object-src 'none'; "
       "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
DECODERS = threading.BoundedSemaphore(4)   # frames decoded at the same time: a crawler cannot take every core
PUBLIC_DATASET = ("id", "title", "summary", "event", "campaign", "platform", "format", "license", "doi", "cite", "owner",
                  "sensor", "optics", "settings", "position")
PUBLIC_SESSION = ("id", "title", "frames", "width", "height", "pixel_format", "bit_depth", "fps", "start_utc", "end_utc",
                  "files", "bytes", "labels", "kind")
INT_RE = re.compile(r"^-?\d{1,12}$")
NUM_RE = re.compile(r"^-?\d{1,6}(\.\d{1,6})?$")


class Catalog:
    """The index in memory: only what a visitor without an account may see. Reloaded when `catalog.py index` rewrites it."""

    def __init__(self, folder):
        self.folder, self.lock, self.mtime, self.checked = folder, threading.Lock(), 0, 0.0
        self.datasets, self.events, self.campaigns, self.info = {}, {}, {}, {}
        self.load()

    def load(self):
        idx, mtime = cindex.read(self.folder)
        ds = {i: d for i, d in idx["datasets"].items() if d.get("visibility") == "public"}
        for d in ds.values():
            d["sessions"] = [s for s in d["sessions"] if not s.get("error")]
        used_e = {d.get("event") for d in ds.values()}
        used_c = {d.get("campaign") for d in ds.values()}
        with self.lock:
            self.datasets = ds
            self.events = {i: e for i, e in idx["events"].items() if i in used_e}
            self.campaigns = {i: c for i, c in idx["campaigns"].items() if i in used_c}
            c = idx["catalog"]
            self.info = {"title": c["title"], "summary": c.get("summary", ""), "built_utc": idx.get("built_utc"),
                         "publish_annotators": bool(c.get("publish_annotators"))}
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

    def session(self, q):
        """(dataset, session) named by d= and s=, None when either does not exist (or is not public)."""
        d = self.datasets.get(q.get("d", [""])[0])
        s = next((s for s in d["sessions"] if s["id"] == q.get("s", [""])[0]), None) if d else None
        return (d, s) if s else None


class CatalogHost(host.Host):
    """What the catalogue answers to review/: the nights are the sessions of its index, none is being written."""

    def __init__(self, catalog):
        self.catalog = catalog

    def night_roots(self):
        return sorted({(os.path.dirname(s["folder"]), "night") for d in self.catalog.datasets.values() for s in d["sessions"]})


def _summary(d):
    ss = d["sessions"]
    out = {k: d[k] for k in ("id", "title", "summary", "event", "campaign", "platform", "format", "license", "doi") if k in d}
    out.update(sessions=len(ss), frames=sum(s["frames"] for s in ss), bytes=sum(s["bytes"] for s in ss),
               start_utc=min((s["start_utc"] for s in ss), default=None), end_utc=max((s["end_utc"] for s in ss), default=None),
               labels=sum(s["labels"] for s in ss))
    if ss:
        out.update(width=ss[0]["width"], height=ss[0]["height"], pixel_format=ss[0]["pixel_format"], fps=ss[0]["fps"])
    return out


READ_EXAMPLE = '''from meteorlink.review import formats

s = formats.open_session("<folder of the session>", "%s")
print(s.frames, s.width, s.height, s.fps)
pixels = s.pixels(0)        # first frame, one value per pixel
utc = s.time_of(0)          # its UTC time, seconds since 1970'''


class Handler(BaseHTTPRequestHandler):
    server_version = "MeteorLinkCatalog"
    sys_version = ""
    timeout = 30            # a connection that sends nothing is closed
    catalog = None          # set by serve()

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
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "same-origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code, obj):
        body = json.dumps(obj, separators=(",", ":")).encode()
        extra = {}
        if len(body) > 65536 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            c = zlib.compressobj(1, zlib.DEFLATED, 31)
            body, extra = c.compress(body) + c.flush(), {"Content-Encoding": "gzip"}
        self._send(code, body, "application/json", extra=extra)

    def not_found(self):
        self.send_json(404, {"error": "not found"})

    # ---- routes: every one only reads ---- #
    def get_page(self, q):
        with open(os.path.join(STATIC, "catalog.html"), "rb") as f:
            self._send(200, f.read(), "text/html; charset=utf-8")

    def get_catalog(self, q):
        c = self.catalog.fresh()
        self.send_json(200, dict(c.info, datasets=[_summary(d) for _, d in sorted(c.datasets.items())],
                                 events=c.events, campaigns=c.campaigns))

    def get_dataset(self, q):
        c = self.catalog.fresh()
        d = c.datasets.get(q.get("id", [""])[0])
        if not d:
            return self.not_found()
        out = {k: d[k] for k in PUBLIC_DATASET if k in d}
        out["sessions"] = [{k: s[k] for k in PUBLIC_SESSION if k in s} for s in d["sessions"]]
        out["event_info"], out["campaign_info"] = c.events.get(d.get("event")), c.campaigns.get(d.get("campaign"))
        r = formats.reader(d["format"])
        out["reader"] = {"name": r.name, "description": r.description, "example": READ_EXAMPLE % r.name}
        self.send_json(200, out)

    def get_session(self, q):
        c = self.catalog.fresh()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        d, s = ds
        try:
            info = review.replay_info({"folder": [s["folder"]], "all": ["1"]})
            gt = review.GtContext({"folder": s["folder"]}).markers()
        except (ValueError, OSError, KeyError):
            return self.send_json(503, {"error": "this session cannot be read now"})
        hide = () if c.info["publish_annotators"] else ("author", "created_by")
        out = {k: info[k] for k in ("total", "fps", "w", "h", "fmt", "bands", "detected")}
        out.update(dataset=d["id"], session=s["id"], title=s.get("title") or s["id"], start_utc=s["start_utc"], end_utc=s["end_utc"],
                   ground_truth=[{k: v for k, v in m.items() if k not in hide} for m in gt])
        self.send_json(200, out)

    def get_frame(self, q):
        ds = self.catalog.fresh().session(q)
        if not ds:
            return self.not_found()
        ok = lambda k, rx: all(rx.match(v) for v in q.get(k, []))
        if not (all(ok(k, INT_RE) for k in ("g", "gain", "scale", "auto")) and all(ok(k, NUM_RE) for k in ("black", "white"))
                and all(v in ("linear", "sqrt", "log") for v in q.get("stretch", []))):
            return self.send_json(400, {"error": "bad parameter"})
        if int(q.get("g", ["0"])[0]) < 0:
            return self.send_json(400, {"error": "bad parameter"})
        p = {k: q[k] for k in ("g", "gain", "scale", "auto", "black", "white", "stretch") if k in q}
        p["folder"] = [ds[1]["folder"]]
        if not DECODERS.acquire(timeout=20):
            return self.send_json(503, {"error": "busy, try again"})
        try:
            png, meta = review.replay_frame(p)
        except (ValueError, OSError, KeyError, IndexError):
            return self.send_json(404, {"error": "no such frame"})
        finally:
            DECODERS.release()
        meta = {k: meta[k] for k in ("g", "w", "h", "fmt", "utc", "total", "scale", "segment", "frame", "p01", "p50", "p99", "p999",
                                        "max", "saturated_pct", "black", "white") if k in meta}
        self._send(200, png, "image/png", cache="public, max-age=3600", extra={"X-Frame-Meta": json.dumps(meta)})

    def get_static(self, path):
        p = os.path.realpath(os.path.join(STATIC, path.lstrip("/")))
        roots = [os.path.realpath(os.path.join(STATIC, d)) + os.sep for d in STATIC_DIRS]
        ctype = STATIC_TYPES.get(os.path.splitext(p)[1])
        if not ctype or not any(p.startswith(r) for r in roots) or not os.path.isfile(p):
            return self.not_found()
        with open(p, "rb") as f:
            self._send(200, f.read(), ctype)

    GET = {"/": get_page, "/api/catalog": get_catalog, "/api/dataset": get_dataset, "/api/session": get_session,
           "/api/frame.png": get_frame}

    def do_GET(self):
        try:
            u = urllib.parse.urlsplit(self.path)
            if len(self.path) > 2000:
                return self.send_json(414, {"error": "address too long"})
            fn = self.GET.get(u.path)
            if fn:
                return fn(self, urllib.parse.parse_qs(u.query, max_num_fields=20))
            if u.path.startswith(tuple("/%s/" % d for d in STATIC_DIRS)):
                return self.get_static(u.path)
            return self.not_found()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:   # never a traceback nor a path to the visitor
            if getattr(self.server, "verbose", False):
                self.log_error("error on %s: %s: %s", self.path, type(e).__name__, e)
            try:
                self.send_json(500, {"error": "internal error"})
            except OSError:
                pass

    do_HEAD = do_GET

    def refuse(self):
        self.send_response(405)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = refuse


def prepare(folder):
    """Load the index of the catalogue folder and tell review/ where the nights are. Returns the Catalog."""
    c = Catalog(folder)
    host.set_host(CatalogHost(c))
    replay.set_traj_dir(os.path.join(c.cache, "trajectories"))   # never in the data
    Handler.catalog = c
    return c
