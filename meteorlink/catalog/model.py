"""The description files of a catalog: what they may hold, and how they are checked.

A catalog is a folder, apart from the data (the data are never written, this folder is what an administrator edits):

    catalog.toml            title, where the data are, where the cache goes
    datasets/<id>.toml      one per dataset: THE object of the catalog (one camera, one format, one licence, one DOI)
    events/<id>.toml        optional: what was observed (a shower and its year, a cluster, a fireball)
    campaigns/<id>.toml     optional: who observed and how; several datasets share its description

The id of an object is the name of its file: a short name chosen by hand (gem26-b12), its address on the site
(/d/gem26-b12). A dataset may be renamed: its former ids are listed in former_ids, their addresses lead to the new one,
and an id once used is never given to another dataset (load() refuses it). Its versions are declared by hand
([[versions]]): each says which recordings it had, by their fingerprints (catalog/fingerprint.py).
A dataset names its event and its campaign when it has them; nothing is deduced from where its files are.
A key that is not listed here is an error: a typing mistake must not silently drop a licence or a visibility.
"""

import datetime as dt
import math
import os
import re
import tomllib

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
FP_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
RENAMED = {"owner": 'owner is now owners, a list: owners = ["..."]',
           "data_root": 'data_root is now data_roots, a list: data_roots = ["..."]'}   # a key of before -> what to write
PLATFORMS = ("ground", "aircraft", "balloon", "satellite")

# key -> (type, required); a table is free: its content is shown as written
CATALOG_KEYS = {"title": (str, True), "data_roots": (list, True), "cache": (str, False), "summary": (str, False), "url": (str, False),
                "publish_annotators": (bool, False), "accounts": (dict, False),   # accounts: catalog/accounts.py
                "map": (dict, False)}   # the tiles of the map of the places (check_map)
DATASET_KEYS = {"title": (str, True), "format": (str, True), "path": (str, True), "summary": (str, False),
                "event": (str, False), "campaign": (str, False), "platform": (str, False), "license": (str, False),
                "doi": (str, False), "cite": (str, False), "owners": (list, False), "visibility": ((str, list), False),
                "sensor": (dict, False), "optics": (dict, False), "settings": (dict, False), "position": (dict, False),
                "sessions": (list, True), "former_ids": (list, False), "versions": (list, False)}
VERSION_KEYS = {"version": (int, True), "date": ((dt.date, str), True), "note": (str, False), "sessions": (dict, True)}
SESSION_KEYS = {"id": (str, True), "path": (str, True), "title": (str, False)}
EVENT_KEYS = {"title": (str, True), "summary": (str, False), "start": ((dt.date, str), False), "end": ((dt.date, str), False),
              "kind": (str, False)}
CAMPAIGN_KEYS = {"title": (str, True), "summary": (str, False), "start": ((dt.date, str), False), "end": ((dt.date, str), False),
                 "place": (str, False), "team": (list, False), "publications": (list, False),
                 "latitude": ((float, int), False), "longitude": ((float, int), False)}   # where: degrees, WGS84 (the map of the places)
MAP_KEYS = {"tiles": (str, True), "attribution": (str, True), "max_zoom": (int, False)}
TILES_RE = re.compile(r"https://[a-z0-9]([a-z0-9.-]{0,200}[a-z0-9])?(:\d{1,5})?/[A-Za-z0-9._~/{}@-]{0,300}")


def check_map(m, where):
    """[map] of catalog.toml: tiles (an https address with {z}, {x} and {y}, e.g. those of OpenStreetMap, whose terms
    the site must follow), attribution (shown on the map, as the provider asks), max_zoom. Returns the origin of the
    tiles (the only other address the pages may load images from)."""
    _check(m, MAP_KEYS, where + " [map]")
    t = m["tiles"]
    if not TILES_RE.fullmatch(t) or not all(k in t for k in ("{z}", "{x}", "{y}")) or "{" in re.sub(r"\{[zxy]\}", "", t):
        raise DescriptionError("%s [map]: tiles must be an https address with {z}, {x} and {y} (and no other {...})" % where)
    if not 0 < m.get("max_zoom", 19) <= 22:
        raise DescriptionError("%s [map]: max_zoom must be between 1 and 22" % where)
    if len(m["attribution"]) > 300 or any(ord(c) < 32 for c in m["attribution"]):
        raise DescriptionError("%s [map]: attribution: one line of 300 characters at most" % where)
    return re.match(r"https://[^/]+", t).group(0)


def coordinates(o, where):
    """latitude and longitude of a campaign (or of the position table of a dataset): both or neither, in range.
    Returns (lat, lon) or None."""
    la, lo = o.get("latitude"), o.get("longitude")
    if la is None and lo is None:
        return None
    ok = lambda v, m: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and -m <= v <= m
    if not (ok(la, 90) and ok(lo, 180)):
        raise DescriptionError("%s: latitude (-90 to 90) and longitude (-180 to 180) go together, in degrees" % where)
    return float(la), float(lo)


class DescriptionError(ValueError):
    """A description file is wrong. The message names the file and the key."""


def _load(path):
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except OSError as e:
        raise DescriptionError("%s: cannot be read: %s" % (path, e.strerror or e))
    except tomllib.TOMLDecodeError as e:
        raise DescriptionError("%s: not valid TOML: %s" % (path, e))


def _check(doc, keys, where):
    for k in doc:
        if k not in keys:
            raise DescriptionError("%s: unknown key %r (%s)" % (where, k, RENAMED.get(k) or "known: " + ", ".join(sorted(keys))))
    for k, (typ, required) in keys.items():
        if k not in doc:
            if required:
                raise DescriptionError("%s: %r is required" % (where, k))
            continue
        if isinstance(doc[k], bool) and typ is not bool or not isinstance(doc[k], typ):
            names = " or ".join(t.__name__ for t in (typ if isinstance(typ, tuple) else (typ,)))
            raise DescriptionError("%s: %r must be a %s" % (where, k, names))
        if isinstance(doc[k], str) and not doc[k].strip() and required:
            raise DescriptionError("%s: %r is empty" % (where, k))


def _plain(v):
    """TOML values as JSON can carry them (dates become text)."""
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, float) and not math.isfinite(v):
        raise DescriptionError("nan and inf cannot be shown: write a number or a text")
    return v


def inside(root, rel, where):
    """Real path of rel under root; refused when it leaves root (.., absolute path, link pointing elsewhere)."""
    if "\x00" in rel or "\n" in rel:
        raise DescriptionError("%s: path %r holds a character that no path may hold" % (where, rel))
    if os.path.isabs(rel):
        raise DescriptionError("%s: path %r must be relative" % (where, rel))
    root = os.path.realpath(root)
    p = os.path.realpath(os.path.join(root, rel))
    if p != root and not p.startswith(root + os.sep):
        raise DescriptionError("%s: path %r leaves %s" % (where, rel, root))
    return p


def under(path, roots):
    """The real path given is one of these folders, or inside one."""
    return any(path == r or path.startswith(r + os.sep) for r in roots)


def named_roots(catalog, cat, where):
    """The folders data_roots names, there or not (a disk that is not mounted now)."""
    given = cat.get("data_roots")
    if not isinstance(given, list) or not given or not all(isinstance(r, str) and r.strip() for r in given):
        raise DescriptionError("%s: %s" % (where, RENAMED["data_root"] if "data_root" in cat else "data_roots is a list of folders, one at least"))
    return [os.path.realpath(os.path.join(catalog, os.path.expanduser(r))) for r in given]


def data_roots(catalog, cat, where):
    """The real folders of data_roots, checked: each a folder, none the whole machine nor inside another one."""
    roots = named_roots(catalog, cat, where)
    for i, r in enumerate(roots):
        if not os.path.isdir(r):
            raise DescriptionError("%s: data_roots: %s is not a folder" % (where, r))
        if r == os.sep:
            raise DescriptionError("%s: data_roots cannot hold the whole machine" % where)
        if under(r, roots[:i] + roots[i + 1:]):
            raise DescriptionError("%s: data_roots: %s is given twice, or is inside another one" % (where, r))
    return roots


def in_roots(roots, path, where):
    """The folder a dataset names: relative to one of the data roots, or absolute and inside one. A relative path
    that exists under several is refused: nobody could say which recordings are published."""
    if os.path.isabs(path):
        p = os.path.realpath(path)
        for r in roots:
            if under(p, [r]):
                return inside(r, os.path.relpath(p, r), where)
        raise DescriptionError("%s: path %r is in none of data_roots" % (where, path))
    all_ = [inside(r, path, where) for r in roots]
    found = [p for p in all_ if os.path.isdir(p)]
    if len(found) > 1:
        raise DescriptionError("%s: path %r exists in several of data_roots (%s): write the whole path" % (where, path, ", ".join(found)))
    return found[0] if found else all_[0]


def strangers(folder, depth=2):
    """Links found in a session folder (its files, and those of its sub-folders down to depth) that lead outside it:
    such a file would be served as if it were part of the session. [] when there is none."""
    root, out = os.path.realpath(folder), []

    def walk(d, left):
        try:
            entries = list(os.scandir(d))
        except OSError:
            return
        for e in entries:
            if e.is_symlink():
                rp = os.path.realpath(e.path)
                if rp != root and not rp.startswith(root + os.sep):
                    out.append(os.path.relpath(e.path, root))
            elif left and e.is_dir(follow_symlinks=False):
                walk(e.path, left - 1)
    walk(root, depth)
    return sorted(out)


def _folder(catalog, sub, keys):
    out = {}
    d = os.path.join(catalog, sub)
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if name.startswith(".") or not name.endswith(".toml"):
            continue
        oid, path = name[:-5], os.path.join(d, name)
        if not ID_RE.fullmatch(oid):
            raise DescriptionError("%s: the name of the file is the id: lower-case letters, digits and '-', 64 at most" % path)
        doc = _load(path)
        _check(doc, keys, path)
        for k in ("start", "end"):   # the timelines place them: a date, not a free text
            if k in doc and not _is_date(str(doc[k])):
                raise DescriptionError("%s: %s: a date, such as 2026-12-13 (without quotes)" % (path, k))
        if "start" in doc and "end" in doc and str(doc["end"]) < str(doc["start"]):
            raise DescriptionError("%s: end comes before start" % path)
        try:
            out[oid] = dict(_plain(doc), id=oid)
        except DescriptionError as e:
            raise DescriptionError("%s: %s" % (path, e))
    return out


def _is_date(text):
    try:
        return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", text)) and dt.date.fromisoformat(text) is not None
    except ValueError:
        return False


def _versions(d, where):
    """[[versions]]: numbered 1, 2, 3... in order, dated, each with the fingerprints of its sessions."""
    vs = d.setdefault("versions", [])
    last = ""
    for i, v in enumerate(vs, 1):
        w = "%s [[versions]] #%d" % (where, i)
        if not isinstance(v, dict):
            raise DescriptionError("%s: versions must be written [[versions]]" % where)
        _check(v, VERSION_KEYS, w)
        if v["version"] != i:
            raise DescriptionError("%s: version %r: the versions are numbered 1, 2, 3... in order" % (w, v["version"]))
        if not _is_date(str(v["date"])) or str(v["date"]) < last:
            raise DescriptionError("%s: date %r: YYYY-MM-DD, not before the date of the version before" % (w, v["date"]))
        last = str(v["date"])
        if not v["sessions"]:
            raise DescriptionError("%s: sessions: the fingerprint of at least one session" % w)
        for sid, fp in v["sessions"].items():
            if not ID_RE.fullmatch(sid) or not isinstance(fp, str) or not FP_RE.fullmatch(fp):
                raise DescriptionError('%s: sessions: %s = "sha256:<64 hex>" expected (catalog.py check prints them)' % (w, sid))


def check_catalog(catalog, cat, cpath):
    """The content of catalog.toml, checked; returns it with its real data roots and cache."""
    _check(cat, CATALOG_KEYS, cpath)
    roots = data_roots(catalog, cat, cpath)
    if under(os.path.realpath(catalog), roots):   # the site writes in the catalog folder (thumbnails, logs...)
        raise DescriptionError("%s: the catalog folder is inside data_roots: the site writes in it, and nothing is ever written in the data" % cpath)
    cat = dict(_plain(cat), data_roots=roots,
               cache=os.path.realpath(os.path.join(catalog, os.path.expanduser(cat.get("cache", "cache")))))
    if under(cat["cache"], roots):
        raise DescriptionError("%s: the cache %s is inside the data: nothing is ever written there" % (cpath, cat["cache"]))
    if "map" in cat:
        check_map(cat["map"], cpath)
    return cat


def load(catalog, extra=None):
    """Read and check every description of the catalog folder. extra: {id: content of a description} not written yet,
    checked with the others (manage.py).
    Returns {'catalog': ..., 'datasets': {id: ...}, 'events': {id: ...}, 'campaigns': {id: ...}}; each session of a
    dataset has 'folder', its real path on this machine (never sent to a visitor). Raises DescriptionError."""
    cpath = os.path.join(catalog, "catalog.toml")
    cat = check_catalog(catalog, _load(cpath), cpath)
    roots = cat["data_roots"]
    events, campaigns = _folder(catalog, "events", EVENT_KEYS), _folder(catalog, "campaigns", CAMPAIGN_KEYS)
    for oid, c in campaigns.items():
        coordinates(c, os.path.join(catalog, "campaigns", oid + ".toml"))
    datasets = _folder(catalog, "datasets", DATASET_KEYS)
    for oid, doc in (extra or {}).items():
        where = os.path.join(catalog, "datasets", oid + ".toml")
        if oid in datasets or not ID_RE.fullmatch(oid):
            raise DescriptionError("the id %r is taken, or is not lower-case letters, digits and '-' (64 at most)" % oid)
        _check(doc, DATASET_KEYS, where)
        datasets[oid] = dict(_plain(doc), id=oid)
    for oid, d in datasets.items():
        where = os.path.join(catalog, "datasets", oid + ".toml")
        for key, known in (("event", events), ("campaign", campaigns)):
            if key in d and d[key] not in known:
                raise DescriptionError("%s: %s %r has no file %ss/%s.toml" % (where, key, d[key], key, d[key]))
        if "platform" in d and d["platform"] not in PLATFORMS:
            raise DescriptionError("%s: platform must be one of: %s" % (where, ", ".join(PLATFORMS)))
        if not all(isinstance(x, str) and x.strip() for x in d.get("owners", [])):
            raise DescriptionError("%s: owners is a list of names" % where)
        vis = d.setdefault("visibility", "public")
        if not (vis == "public" or (isinstance(vis, list) and vis and all(isinstance(g, str) and g for g in vis))):
            raise DescriptionError('%s: visibility is "public" or a list of groups' % where)
        base = in_roots(roots, d["path"], where)
        seen = set()
        if not d["sessions"]:
            raise DescriptionError("%s: at least one [[sessions]] is required" % where)
        for s in d["sessions"]:
            if not isinstance(s, dict):
                raise DescriptionError("%s: sessions must be written [[sessions]]" % where)
            _check(s, SESSION_KEYS, where + " [[sessions]]")
            if not ID_RE.fullmatch(s["id"]) or re.fullmatch(r"v\d+", s["id"]):
                raise DescriptionError("%s: session id %r: lower-case letters, digits and '-', and not v1, v2... (the "
                                       "addresses of the versions)" % (where, s["id"]))
            if s["id"] in seen:
                raise DescriptionError("%s: session id %r is used twice" % (where, s["id"]))
            seen.add(s["id"])
            s["folder"] = inside(base, s["path"], where + " session " + s["id"])
    names = {}   # every id, present or former, belongs to one dataset for ever
    for oid, d in datasets.items():
        where = os.path.join(catalog, "datasets", oid + ".toml")
        for n in [oid] + list(d.get("former_ids", [])):
            if not isinstance(n, str) or not ID_RE.fullmatch(n):
                raise DescriptionError("%s: former_ids: %r is not an id (lower-case letters, digits and '-')" % (where, n))
            if n in names:
                raise DescriptionError("%s: the id %r is already %s: an id is never given to two datasets, even after "
                                       "a renaming" % (where, n, "its own" if names[n] == oid else "used by datasets/%s.toml" % names[n]))
            names[n] = oid
        _versions(d, where)
    # One folder belongs to one session: two datasets on the same folder, or one inside the other, would let the
    # public one show what the other keeps for its groups.
    owners = sorted((s["folder"], oid + "/" + s["id"]) for oid, d in datasets.items() for s in d["sessions"])
    for (a, na), (b, nb) in zip(owners, owners[1:]):
        if a == b or b.startswith(a + os.sep):
            raise DescriptionError("the sessions %s and %s share a folder (%s): one folder belongs to one session" % (na, nb, a))
    return {"catalog": cat, "datasets": datasets, "events": events, "campaigns": campaigns}
