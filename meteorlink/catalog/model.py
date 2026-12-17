"""The description files of a catalogue: what they may hold, and how they are checked.

A catalogue is a folder, apart from the data (the data are never written, this folder is what an administrator edits):

    catalog.toml            title, where the data are, where the cache goes
    datasets/<id>.toml      one per dataset: THE object of the catalogue (one camera, one format, one licence, one DOI)
    events/<id>.toml        optional: what was observed (a shower and its year, a cluster, a fireball)
    campaigns/<id>.toml     optional: who observed and how; several datasets share its description

The id of an object is the name of its file. It is its address on the site and never changes once published.
A dataset names its event and its campaign when it has them; nothing is deduced from where its files are.
A key that is not listed here is an error: a typing mistake must not silently drop a licence or a visibility.
"""

import datetime as dt
import math
import os
import re
import tomllib

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PLATFORMS = ("ground", "aircraft", "balloon", "satellite")

# key -> (type, required); a table is free: its content is shown as written
CATALOG_KEYS = {"title": (str, True), "data_root": (str, True), "cache": (str, False), "summary": (str, False),
                "publish_annotators": (bool, False)}
DATASET_KEYS = {"title": (str, True), "format": (str, True), "path": (str, True), "summary": (str, False),
                "event": (str, False), "campaign": (str, False), "platform": (str, False), "license": (str, False),
                "doi": (str, False), "cite": (str, False), "owner": (str, False), "visibility": ((str, list), False),
                "sensor": (dict, False), "optics": (dict, False), "settings": (dict, False), "position": (dict, False),
                "sessions": (list, True)}
SESSION_KEYS = {"id": (str, True), "path": (str, True), "title": (str, False)}
EVENT_KEYS = {"title": (str, True), "summary": (str, False), "start": ((dt.date, str), False), "end": ((dt.date, str), False),
              "kind": (str, False)}
CAMPAIGN_KEYS = {"title": (str, True), "summary": (str, False), "start": ((dt.date, str), False), "end": ((dt.date, str), False),
                 "place": (str, False), "team": (list, False), "publications": (list, False)}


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
            raise DescriptionError("%s: unknown key %r (known: %s)" % (where, k, ", ".join(sorted(keys))))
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
        try:
            out[oid] = dict(_plain(doc), id=oid)
        except DescriptionError as e:
            raise DescriptionError("%s: %s" % (path, e))
    return out


def load(catalog):
    """Read and check every description of the catalogue folder.
    Returns {'catalog': ..., 'datasets': {id: ...}, 'events': {id: ...}, 'campaigns': {id: ...}}; each session of a
    dataset has 'folder', its real path on this machine (never sent to a visitor). Raises DescriptionError."""
    cpath = os.path.join(catalog, "catalog.toml")
    cat = _load(cpath)
    _check(cat, CATALOG_KEYS, cpath)
    data_root = os.path.realpath(os.path.join(catalog, os.path.expanduser(cat["data_root"])))
    if not os.path.isdir(data_root):
        raise DescriptionError("%s: data_root %s is not a folder" % (cpath, data_root))
    if data_root == os.sep:
        raise DescriptionError("%s: data_root cannot be the whole machine" % cpath)
    cat = dict(_plain(cat), data_root=data_root,
               cache=os.path.realpath(os.path.join(catalog, os.path.expanduser(cat.get("cache", "cache")))))
    if cat["cache"] == data_root or cat["cache"].startswith(data_root + os.sep):
        raise DescriptionError("%s: the cache %s is inside the data: nothing is ever written there" % (cpath, cat["cache"]))
    events, campaigns = _folder(catalog, "events", EVENT_KEYS), _folder(catalog, "campaigns", CAMPAIGN_KEYS)
    datasets = _folder(catalog, "datasets", DATASET_KEYS)
    for oid, d in datasets.items():
        where = os.path.join(catalog, "datasets", oid + ".toml")
        for key, known in (("event", events), ("campaign", campaigns)):
            if key in d and d[key] not in known:
                raise DescriptionError("%s: %s %r has no file %ss/%s.toml" % (where, key, d[key], key, d[key]))
        if "platform" in d and d["platform"] not in PLATFORMS:
            raise DescriptionError("%s: platform must be one of: %s" % (where, ", ".join(PLATFORMS)))
        vis = d.setdefault("visibility", "public")
        if not (vis == "public" or (isinstance(vis, list) and vis and all(isinstance(g, str) and g for g in vis))):
            raise DescriptionError('%s: visibility is "public" or a list of groups' % where)
        base = inside(data_root, d["path"], where)
        seen = set()
        if not d["sessions"]:
            raise DescriptionError("%s: at least one [[sessions]] is required" % where)
        for s in d["sessions"]:
            if not isinstance(s, dict):
                raise DescriptionError("%s: sessions must be written [[sessions]]" % where)
            _check(s, SESSION_KEYS, where + " [[sessions]]")
            if not ID_RE.fullmatch(s["id"]):
                raise DescriptionError("%s: session id %r: lower-case letters, digits and '-'" % (where, s["id"]))
            if s["id"] in seen:
                raise DescriptionError("%s: session id %r is used twice" % (where, s["id"]))
            seen.add(s["id"])
            s["folder"] = inside(base, s["path"], where + " session " + s["id"])
    # One folder belongs to one session: two datasets on the same folder, or one inside the other, would let the
    # public one show what the other keeps for its groups.
    owners = sorted((s["folder"], oid + "/" + s["id"]) for oid, d in datasets.items() for s in d["sessions"])
    for (a, na), (b, nb) in zip(owners, owners[1:]):
        if a == b or b.startswith(a + os.sep):
            raise DescriptionError("the sessions %s and %s share a folder (%s): one folder belongs to one session" % (na, nb, a))
    return {"catalog": cat, "datasets": datasets, "events": events, "campaigns": campaigns}
