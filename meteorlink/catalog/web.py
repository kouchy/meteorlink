"""HTTP side of MeteorLink Catalog. Read-only for a visitor by construction:

  - only GET and HEAD are answered; the one route that writes (POST /api/thumbnail: the thumbnail chosen for a
    dataset, kept in the catalog folder, never in the data) is for an admin only;
  - roles: none yet (LDAP later). For the development, `catalog.py serve --dev-roles` lets the page choose its role
    in its header (anyone may then be admin: never on a public site);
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

from meteorlink.catalog import fingerprint
from meteorlink.catalog import index as cindex
from meteorlink.catalog import composite
from meteorlink.catalog import model
from meteorlink.catalog import thumbnail
from meteorlink.core import HERE
from meteorlink.review import formats
from meteorlink.review import host
from meteorlink.review import replay
from meteorlink.review import review

STATIC = os.path.join(HERE, "static")
# What is served besides the page: its own files, and the two style sheets it shares with MeteorLink Campaign.
# Nothing else of static/ (the script of the campaign application is not the business of a visitor).
STATIC_FILES = {"/catalog/main.js": "text/javascript; charset=utf-8", "/catalog/timeline.js": "text/javascript; charset=utf-8", "/catalog/catalog.css": "text/css; charset=utf-8",
                "/ui/tokens.css": "text/css; charset=utf-8", "/ui/base.css": "text/css; charset=utf-8",
                "/ui/icons.js": "text/javascript; charset=utf-8", "/ui/settings.js": "text/javascript; charset=utf-8",
                "/catalog/theme.js": "text/javascript; charset=utf-8", "/catalog/favicon.svg": "image/svg+xml"}
THUMB_W = 640                              # width of a thumbnail of a dataset, at most (px)
THUMBS = {}                                # dataset -> (what it shows, PNG, or None and the time of a failure)
THUMBS_LOCK = threading.Lock()
THUMB_MAKING = {}                          # dataset -> lock held while its thumbnail is made: made once, not by every visitor
THUMB_RETRY_S = 300                        # a thumbnail that could not be made is not tried again before this
CSP = ("default-src 'self'; img-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
       "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
DECODERS = threading.BoundedSemaphore(4)   # frames decoded at the same time: a crawler cannot take every core
SESSIONS = threading.BoundedSemaphore(2)   # sessions whose tracks and labels are being read at the same time
BODIES = {}                                # (dataset, session, index time) -> encoded answer of /api/session
BODIES_MAX = 8
BODIES_LOCK = threading.Lock()
PUBLIC_DATASET = ("id", "title", "summary", "event", "campaign", "platform", "format", "license", "doi", "cite", "owner",
                  "sensor", "optics", "settings", "position", "former_ids", "fingerprint", "version_now")
PUBLIC_SESSION = ("id", "title", "frames", "width", "height", "pixel_format", "bit_depth", "fps", "start_utc", "end_utc",
                  "files", "bytes", "labels", "kind", "fingerprint")
# The addresses of the page (the server answers them with the page, which shows what they name):
#   /d/<dataset>   /d/<dataset>/<session>   /d/<dataset>/v<n>   and /h/<fingerprint> which leads to one of them
PAGE_RE = re.compile(r"/d/([a-z0-9][a-z0-9-]{0,63})(/(?:v\d{1,4}|[a-z0-9][a-z0-9-]{0,63}))?/?")
CAMPAIGN_RE = re.compile(r"/c/([a-z0-9][a-z0-9-]{0,63})/?")
HASH_RE = re.compile(r"/h/(?:sha256:)?([0-9a-f]{%d,64})/?" % fingerprint.SHORT)
INT_RE = re.compile(r"-?\d{1,12}")
NUM_RE = re.compile(r"-?\d{1,6}(\.\d{1,6})?")


def gzip_bytes(body):
    c = zlib.compressobj(1, zlib.DEFLATED, 31)
    return c.compress(body) + c.flush()


class Catalog:
    """The index in memory: only what a visitor without an account may see. Reloaded when `catalog.py index` rewrites it."""

    def __init__(self, folder):
        self.folder, self.lock, self.mtime, self.checked = folder, threading.Lock(), 0, 0.0
        self.datasets, self.events, self.campaigns, self.info = {}, {}, {}, {}
        self.former, self.prints = {}, []
        self.load()

    def load(self):
        idx, mtime = cindex.read(self.folder)
        ds = {i: d for i, d in idx["datasets"].items() if d.get("visibility") == "public"}
        former, prints = {}, []
        for i, d in ds.items():
            d["sessions"] = [s for s in d["sessions"] if not s.get("error")]
            former.update((f, i) for f in d.get("former_ids", []))
            # what an address /h/<fingerprint> may lead to, the first found wins: what is served now (in every
            # dataset), then the versions
            prints += [(s["fingerprint"], "/d/%s/%s" % (i, s["id"])) for s in d["sessions"] if s.get("fingerprint")]
            if d.get("fingerprint"):
                prints.append((d["fingerprint"], "/d/" + i))
        for i, d in ds.items():
            for v in d.get("versions", []):
                prints.append((v["fingerprint"], "/d/%s/v%d" % (i, v["version"])))
                prints += [(fp, "/d/%s/v%d" % (i, v["version"])) for fp in v["sessions"].values()]
        used_e = {d.get("event") for d in ds.values()}
        used_c = {d.get("campaign") for d in ds.values()}
        with self.lock:
            self.data_root = idx["catalog"]["data_root"]
            self.datasets, self.former, self.prints = ds, former, prints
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

    def dataset(self, did):
        """The dataset with this id, or with this former id; None when there is none (or it is not public)."""
        return self.datasets.get(did) or self.datasets.get(self.former.get(did, ""))

    def resolve(self, hexa):
        """The address a fingerprint (or its first 12+ hex characters) leads to, None when it is not known."""
        return next((to for fp, to in self.prints if fp[len("sha256:"):].startswith(hexa)), None)

    def session(self, q):
        """(dataset, session) named by d= and s=, None when either does not exist (or is not public)."""
        d = self.dataset(q.get("d", [""])[0])
        s = next((s for s in d["sessions"] if s["id"] == q.get("s", [""])[0]), None) if d else None
        if not s or os.path.realpath(s["folder"]) != s["folder"]:   # replaced by a link since the index: not served
            return None
        return d, s


class CatalogHost(host.Host):
    """What the catalog answers to review/: the nights are the sessions of its index, none is being written."""

    def __init__(self, catalog):
        self.catalog = catalog

    def night_roots(self):
        return sorted({(os.path.dirname(s["folder"]), "night") for d in self.catalog.datasets.values() for s in d["sessions"]})


def _summary(d):
    ss = d["sessions"]
    out = {k: d[k] for k in ("id", "title", "summary", "event", "campaign", "platform", "format", "license", "doi", "version_now") if k in d}
    out["fingerprint"] = fingerprint.short(d.get("fingerprint"))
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
    dev_roles = False       # serve --dev-roles: the page says its role (development only, before LDAP)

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
        self.send_body(code, json.dumps(obj, separators=(",", ":"), allow_nan=False).encode())

    def send_body(self, code, body, packed=None):
        """A JSON answer already encoded; packed: the same, gzipped (kept by the caller for the next visitor)."""
        extra = {"Vary": "Accept-Encoding"}
        if len(body) > 65536 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body, extra["Content-Encoding"] = packed or gzip_bytes(body), "gzip"
        self._send(code, body, "application/json", extra=extra)

    def not_found(self):
        self.send_json(404, {"error": "not found"})

    def is_admin(self):
        """For now the role the page says, with --dev-roles only. LDAP will replace this, and only this."""
        return self.dev_roles and self.headers.get("X-Catalog-Role") == "admin"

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
        c = self.catalog.fresh()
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
        m = HASH_RE.fullmatch(u.path)
        to = c.resolve(m.group(1)) if m else None
        return self.redirect(to) if to else self.get_page({}, 404)

    def get_catalog(self, q):
        c = self.catalog.fresh()
        self.send_json(200, dict(c.info, datasets=[_summary(d) for _, d in sorted(c.datasets.items())],
                                 events=c.events, campaigns=c.campaigns, dev_roles=self.dev_roles,
                                 composites=composite.available()))

    def get_dataset(self, q):
        c = self.catalog.fresh()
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
        if self.is_admin():
            out["thumbnail"] = thumbnail.read(c.folder, d)
        self.send_json(200, out)

    def get_campaign(self, q):
        """One campaign: its description and its public datasets, with the times of their sessions (its timeline)."""
        c = self.catalog.fresh()
        cid = q.get("id", [""])[0]
        camp = c.campaigns.get(cid)
        if not camp:
            return self.not_found()
        ds = []
        for _, d in sorted(c.datasets.items()):
            if d.get("campaign") != cid:
                continue
            out = _summary(d)
            out["nights"] = [{k: s.get(k) for k in ("id", "title", "start_utc", "end_utc", "frames", "fps", "labels")} for s in d["sessions"]]
            ds.append(out)
        self.send_json(200, dict(camp, datasets=ds, events={e: c.events[e] for e in {d.get("event") for d in ds} if e in c.events}))

    def get_session(self, q):
        c = self.catalog.fresh()
        ds = c.session(q)
        if not ds:
            return self.not_found()
        d, s = ds
        key = (d["id"], s["id"], c.mtime)
        with BODIES_LOCK:
            hit = BODIES.get(key)
        if hit:   # the data do not change between two indexes: the answer is made once
            return self.send_body(200, *hit)
        if not SESSIONS.acquire(timeout=20):
            return self.send_json(503, {"error": "busy, try again"})
        try:
            info = review.replay_info({"folder": [s["folder"]], "all": ["1"]})
            gt = review.GtContext({"folder": s["folder"]}).markers()
        except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError):
            return self.send_json(503, {"error": "this session cannot be read now"})
        finally:
            SESSIONS.release()
        hide = ("origin",) if c.info["publish_annotators"] else ("origin", "author", "created_by")
        out = {k: info[k] for k in ("total", "fps", "w", "h", "fmt", "bands", "detected")}
        out.update(dataset=d["id"], session=s["id"], title=s.get("title") or s["id"], start_utc=s["start_utc"], end_utc=s["end_utc"],
                   ground_truth=[{k: v for k, v in m.items() if k not in hide} for m in gt])
        body = json.dumps(out, separators=(",", ":"), allow_nan=False).encode()
        hit = (body, gzip_bytes(body) if len(body) > 65536 else None)
        with BODIES_LOCK:
            for k in [k for k in BODIES if k[2] != c.mtime] + list(BODIES)[:max(0, len(BODIES) - BODIES_MAX + 1)]:
                BODIES.pop(k, None)
            BODIES[key] = hit
        self.send_body(200, *hit)

    def get_frame(self, q):
        ds = self.catalog.fresh().session(q)
        if not ds:
            return self.not_found()
        ok = lambda k, rx: all(rx.fullmatch(v) for v in q.get(k, []))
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
        except IndexError:
            return self.send_json(404, {"error": "no such frame"})
        except (ValueError, OSError, KeyError, TypeError):
            return self.send_json(503, {"error": "this frame cannot be read now"})
        finally:
            DECODERS.release()
        meta = {k: meta[k] for k in ("g", "w", "h", "fmt", "utc", "total", "scale", "segment", "frame", "p01", "p50", "p99", "p999",
                                        "max", "saturated_pct", "black", "white") if k in meta}
        # kept by the browser only, and not for long: a dataset that stops being public stops being shown
        self._send(200, png, "image/png", cache="private, max-age=600", extra={"X-Frame-Meta": json.dumps(meta)})

    def get_thumb(self, q):
        """The thumbnail of a dataset (thumbnail.py): the choice of an admin, else its first labelled meteor, else the
        middle of its first session. Made once, kept while neither the recordings nor the choice change."""
        c = self.catalog.fresh()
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
            return self.send_json(503, {"error": "busy, try again"})
        try:
            with THUMBS_LOCK:
                hit = THUMBS.get(d["id"])
            if not hit or hit[0] != what or (hit[1] is None and time.time() - hit[2] > THUMB_RETRY_S):
                if not DECODERS.acquire(timeout=20):
                    return self.send_json(503, {"error": "busy, try again"})
                try:
                    try:
                        pick = choice or (thumbnail.default(d) if composite.available() else None)
                        png = thumbnail.make(d, pick)[0] if pick else thumbnail.middle(s, THUMB_W)
                    except (IndexError, ValueError, OSError, KeyError, TypeError, RuntimeError, MemoryError):
                        png = thumbnail.middle(s, THUMB_W)   # a composite that cannot be made: a plain frame
                    hit = (what, png, time.time())
                except (IndexError, ValueError, OSError, KeyError, TypeError):
                    hit = (what, None, time.time())
                finally:
                    DECODERS.release()
                with THUMBS_LOCK:
                    THUMBS[d["id"]] = hit
        finally:
            making.release()
        if hit[1] is None:
            return self.send_json(503, {"error": "this dataset has no thumbnail now"})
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
        """A composite image of a stretch of a session, for an admin who chooses a thumbnail (it costs a few seconds
        of the machine: not for a visitor). d, s, a (first frame), b (last), m (mode), x y w h (crop, all or none)."""
        if not self.is_admin():
            return self.not_found()
        if not composite.available():
            return self.send_json(503, {"error": "composite images need numpy on the server (requirements.txt)"})
        ds = self.catalog.fresh().session(q)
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
            return self.send_json(503, {"error": "busy, try again"})
        try:
            png, info = thumbnail.make(d, choice)
        except (IndexError, ValueError, OSError, KeyError, TypeError, MemoryError) as e:
            return self.send_json(503, {"error": "this composite cannot be made now: %s" % type(e).__name__})
        finally:
            DECODERS.release()
        self._send(200, png, "image/png", cache="no-store", extra={"X-Composite": json.dumps(info)})

    def post_thumbnail(self):
        """The thumbnail chosen by an admin for a dataset ({"d", "session", "first", "last", "crop", "mode"}), or the
        default again ({"d", "reset": true}). Kept in the catalog folder; the card shows it at once."""
        if not self.dev_roles:
            return self.refuse()   # no role, no route: as before roles existed
        if not self.is_admin():
            return self.send_json(403, {"error": "for an admin only"})
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
            return self.send_json(403, {"error": "from another site"})
        if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
            return self.send_json(415, {"error": "JSON only"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 < n <= 4096:
            return self.send_json(400, {"error": "bad length"})
        try:
            body = json.loads(self.rfile.read(n))
        except ValueError:
            return self.send_json(400, {"error": "not JSON"})
        c = self.catalog.fresh()
        did = body.get("d") if isinstance(body, dict) else None
        d = c.dataset(did) if isinstance(did, str) else None
        if not d:
            return self.not_found()
        try:
            if body.get("reset"):
                thumbnail.forget(c.folder, c.data_root, d)
                kept = None
            else:
                kept = thumbnail.write(c.folder, c.data_root, d, {k: body.get(k) for k in thumbnail.KEYS}, by="admin (dev roles)")
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        except OSError as e:
            return self.send_json(500, {"error": "cannot be kept: %s" % type(e).__name__})
        with THUMBS_LOCK:
            THUMBS.pop(d["id"], None)
        self.send_json(200, {"ok": True, "thumbnail": kept})

    def get_static(self, path):
        ctype = STATIC_FILES.get(path)   # a fixed list: the address is never turned into a path
        if not ctype:
            return self.not_found()
        with open(os.path.join(STATIC, *path.strip("/").split("/")), "rb") as f:
            self._send(200, f.read(), ctype)

    GET = {"/": get_page, "/api/catalog": get_catalog, "/api/dataset": get_dataset, "/api/campaign": get_campaign, "/api/session": get_session,
           "/api/frame.png": get_frame, "/api/thumb.png": get_thumb, "/api/composite.png": get_composite}

    def do_GET(self):
        try:
            u = urllib.parse.urlsplit(self.path)
            if len(self.path) > 2000:
                return self.send_json(414, {"error": "address too long"})
            if u.path.startswith(("/d/", "/c/", "/h/")):
                return self.page_at(u)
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

    do_HEAD = do_GET

    def refuse(self):
        self.send_response(405)
        self.send_header("Allow", "GET, HEAD")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        try:
            if urllib.parse.urlsplit(self.path).path == "/api/thumbnail":
                return self.post_thumbnail()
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


def prepare(folder, dev_roles=False):
    """Load the index of the catalog folder and tell review/ where the nights are. Returns the Catalog."""
    c = Catalog(folder)
    Handler.dev_roles = bool(dev_roles)
    host.set_host(CatalogHost(c))
    replay.set_traj_dir(None)   # nothing is computed into the nights nor anywhere else:
    replay.set_follow(False)    # the tracks are those the recording left (tracks.txt, saved trajectories)
    Handler.catalog = c
    return c
