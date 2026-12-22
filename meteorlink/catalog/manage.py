"""Datasets added to the site and removed from it by an admin (docs/users/catalog/administration.md).

- **browse**: the sub-folders of the data roots and what each holds, to choose the recordings of a new dataset. Only
  what is under `data_roots` is listed, and no link is followed;
- **add**: writes datasets/<id>.toml, once the whole catalog has been checked with it and every session has been
  opened; the index gets the dataset at once;
- **remove**: moves datasets/<id>.toml to removed/, takes the dataset out of the index. **restore** puts it back.

The recordings are never touched: a dataset is a description, and removing it removes nothing else. `data_roots` itself
can be changed on the machine only.
"""

import os
import re
import threading
import time
import tomllib

from meteorlink.catalog import accounts, admin
from meteorlink.catalog import fingerprint
from meteorlink.catalog import index as cindex
from meteorlink.catalog import model, tomledit
from meteorlink.recording import formats

FOLDERS_MAX = 500       # sub-folders listed at once
PROBES_MAX = 2000       # folders looked into for one listing
SESSIONS_MAX = 200      # sessions of a dataset added from the site
REMOVED_RE = re.compile(r"([a-z0-9][a-z0-9-]{0,63})\.\d{8}T\d{6}Z\.toml")
BUSY = threading.Lock()   # one at a time: every session is opened, which reads the disks


def _roots(folder):
    cpath = os.path.join(folder, "catalog.toml")
    return model.named_roots(folder, model._load(cpath), cpath)


def _format(path):
    try:
        return formats.probe(path)
    except (OSError, ValueError):
        return None


def _subs(path):
    """The names of the sub-folders: no link, nothing hidden."""
    try:
        with os.scandir(path) as it:
            return sorted(e.name for e in it if not e.name.startswith(".") and e.is_dir(follow_symlinks=False))
    except OSError:
        return []


def browse(folder, root="", path=""):
    """{"roots": [{path, there}]}, and with a root: path, parent, format (of the folder itself), and folders:
    [{name, path (from the root), format, dataset (the one that has it), below: the same for its own recordings}]."""
    roots = _roots(folder)
    out = {"roots": [{"path": r, "there": os.path.isdir(r)} for r in roots]}
    if not root:
        return out
    if root not in roots:
        raise ValueError("this folder is not one of data_roots")
    here = model.inside(root, path or ".", "folder")
    if not os.path.isdir(here):
        raise ValueError("no such folder")
    try:
        used = {s["folder"]: i for i, d in cindex.read(folder)[0]["datasets"].items() for s in d["sessions"]}
    except (model.DescriptionError, OSError, ValueError, KeyError):
        used = {}
    probes = [0]

    def entry(p):
        probes[0] += 1
        return {"name": os.path.basename(p), "path": os.path.relpath(p, root), "format": _format(p), "dataset": used.get(p)}

    names, folders = _subs(here), []
    for n in names[:FOLDERS_MAX]:
        e = entry(os.path.join(here, n))
        below = _subs(os.path.join(here, n)) if not e["format"] else []   # a night of Campaign: one folder per camera
        e["folders"] = len(below)
        e["below"] = [b for b in (entry(os.path.join(here, n, x)) for x in below if probes[0] < PROBES_MAX) if b["format"]]
        folders.append(e)
    rel = os.path.relpath(here, root)
    return dict(out, root=root, path="" if rel == "." else rel, itself=entry(here), folders=folders, more=max(0, len(names) - FOLDERS_MAX))


def _description(folder, body, who):
    """(id, text of the description) of what the page asks. ValueError: what is wrong in it."""
    did, root, ss = body.get("id"), body.get("root"), body.get("sessions")
    if not isinstance(did, str) or not model.ID_RE.fullmatch(did):
        raise ValueError("id: lower-case letters, digits and '-', 64 at most")
    roots = _roots(folder)
    if root not in roots:
        raise ValueError("this folder is not one of data_roots")
    if not isinstance(ss, list) or not 0 < len(ss) <= SESSIONS_MAX or not all(isinstance(x, dict) and isinstance(x.get("path"), str) for x in ss):
        raise ValueError("choose 1 to %d recordings" % SESSIONS_MAX)
    vis = body.get("visibility")   # said by the admin each time: nothing becomes public by omission
    if vis != "public" and not (isinstance(vis, list) and 0 < len(vis) <= 50 and all(isinstance(g, str) and accounts.GROUP_RE.fullmatch(g) for g in vis)):
        raise ValueError("visibility: for everyone, or a list of groups")
    places = [model.inside(root, x["path"], "session") for x in ss]
    kinds = {_format(p) for p in places}
    if None in kinds:
        raise ValueError("no recording is recognised in %s" % next(x["path"] for x, p in zip(ss, places) if not _format(p)))
    if len(kinds) > 1:
        raise ValueError("one format per dataset: these recordings are of several (%s)" % ", ".join(sorted(kinds)))
    base = os.path.commonpath([os.path.dirname(p) if p != root else p for p in places])
    rel = os.path.relpath(base, root)
    if sum(os.path.isdir(os.path.join(r, rel)) for r in roots) > 1:   # under several roots: the whole path says which
        rel = base
    doc = [("title", admin.check_field("title", body.get("title"))), ("format", kinds.pop()), ("path", rel), ("visibility", vis)]
    for k in ("summary", "license"):
        doc.append((k, admin.check_field(k, body.get(k) or "")))
    lines = ["# Added from the site on %s by %s." % (time.strftime("%Y-%m-%d", time.gmtime()), " ".join(str(who).split()))]
    lines += ["%s = %s" % (k, tomledit.value(v)) for k, v in doc if v is not None]
    for x, p in zip(ss, places):
        t = admin.check_field("title", x["title"]) if x.get("title") else None
        lines += ["", "[[sessions]]", "id = %s" % tomledit.value(str(x.get("id") or "")), "path = %s" % tomledit.value(os.path.relpath(p, base))]
        lines += ["title = %s" % tomledit.value(t)] if t else []
    return did, "\n".join(lines) + "\n"


def _opened(folder, did, text):
    """The dataset of this text as the index has it, checked with the whole catalog, every session opened."""
    m = model.load(folder, extra={did: tomllib.loads(text)})
    d = m["datasets"][did]
    cindex.open_sessions(did, d, fingerprint.load_cache(m["catalog"]["cache"]))
    bad = [s for s in d["sessions"] if s.get("error")]
    if bad:
        raise ValueError("session %s cannot be read: %s" % (bad[0]["id"], bad[0]["error"]))
    return d


def _show(folder, did, d, put, undo):
    """The description put in place (put) and the index with it; when the index cannot be written, undo."""
    with admin.LOCK:
        idx, _ = cindex.read(folder)
        put()
        try:
            if d is None:
                idx["datasets"].pop(did, None)
            else:
                idx["datasets"][did] = d
            cindex.write(idx)
        except BaseException:
            undo()
            raise


def _alone():
    if not BUSY.acquire(blocking=False):
        raise ValueError("another dataset is being added or removed: try again in a minute")


def add(folder, body, who):
    """A new dataset, from recordings chosen under one data root. Returns its id."""
    _alone()
    try:
        did, text = _description(folder, body, who)
        old = next((x for x in removed(folder) if x["id"] == did), None)
        if old:   # an address that was published never leads to something else
            raise ValueError("%s was removed from this site on %s: restore it, or take another id" % (did, old["utc"][:10]))
        d = _opened(folder, did, text)
        path = os.path.join(folder, "datasets", did + ".toml")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            _show(folder, did, d, lambda: tomledit.create(path, text), lambda: os.remove(path))
        except FileExistsError:
            raise ValueError("datasets/%s.toml is there already" % did)
    finally:
        BUSY.release()
    admin.audit(folder, who, "dataset.add", dataset=did, sessions=len(d["sessions"]), visibility=d["visibility"])
    return did


def remove(folder, did, confirm, who):
    """The dataset leaves the site: its description goes to removed/, its recordings stay where they are. Returns the
    name of the file kept."""
    if not isinstance(did, str) or not model.ID_RE.fullmatch(did):
        raise ValueError("bad dataset id")
    if confirm != did:
        raise ValueError("write the id of the dataset to remove it")
    _alone()
    try:
        path = os.path.join(folder, "datasets", did + ".toml")
        name = "%s.%s.toml" % (did, time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
        kept = os.path.join(folder, "removed", name)
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        if os.path.exists(kept):
            raise ValueError("removed a moment ago: try again")
        _show(folder, did, None, lambda: os.rename(path, kept), lambda: os.rename(kept, path))
    finally:
        BUSY.release()
    admin.audit(folder, who, "dataset.remove", dataset=did, kept="removed/" + name)
    return name


def removed(folder):
    """The datasets removed and not restored, the last first: [{name, id, utc, title}]."""
    try:
        names = os.listdir(os.path.join(folder, "removed"))
    except OSError:
        return []
    out = []
    for n in names:
        m = REMOVED_RE.fullmatch(n)
        if not m:
            continue
        t = n[len(m.group(1)) + 1:-5]
        try:
            title = str(model._load(os.path.join(folder, "removed", n)).get("title", ""))
        except model.DescriptionError:
            title = ""
        out.append({"name": n, "id": m.group(1), "title": title,
                    "utc": "%s-%s-%sT%s:%s:%sZ" % (t[:4], t[4:6], t[6:8], t[9:11], t[11:13], t[13:15])})
    return sorted(out, key=lambda x: x["utc"], reverse=True)


def restore(folder, name, who):
    """A removed dataset back on the site, as it was. Returns its id."""
    m = REMOVED_RE.fullmatch(name) if isinstance(name, str) else None
    if not m:
        raise ValueError("bad name")
    did, kept, path = m.group(1), os.path.join(folder, "removed", name), os.path.join(folder, "datasets", m.group(1) + ".toml")
    _alone()
    try:
        try:
            with open(kept, encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            raise KeyError("no such removed dataset")
        d = _opened(folder, did, text)

        def put():
            if os.path.lexists(path):
                raise ValueError("datasets/%s.toml is there already" % did)
            os.rename(kept, path)
        _show(folder, did, d, put, lambda: os.rename(path, kept))
    finally:
        BUSY.release()
    admin.audit(folder, who, "dataset.restore", dataset=did)
    return did
