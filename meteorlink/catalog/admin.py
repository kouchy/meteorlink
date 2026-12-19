"""What an admin of the catalog does from the site (design, section 14), with the development roles until LDAP exists:

- the **audit log**: who did what and when, one JSON line per action, appended only (logs/audit.jsonl in the catalog
  folder). The admin pages read it; nothing rewrites it;
- the **description of a dataset**: the fields a person writes (title, summary, licence, DOI, citation, owner),
  changed in its datasets/<id>.toml without touching the rest of the file (its comments, its tables, the order of
  its keys). The file read back must be the old one with that field only changed, else nothing is written. The
  index is changed the same way at once (`catalog.py index` would give the same);
- the **requests of computation** (14.4): a dataset, a session and the four settings of FMDT, checked against their
  bounds, put in a queue (requests/ in the catalog folder) for a separate runner (runner.py, `catalog.py
  run-requests`). The site itself never runs a command.
"""

import contextlib
import fcntl
import json
import os
import re
import secrets
import stat
import tempfile
import threading
import time
import tomllib

from meteorlink.catalog import index as cindex
from meteorlink.catalog import model
from meteorlink.review.fmdtparams import FMDT_PARAMS, check_fmdt_params

LOCK = threading.Lock()
# field -> (longest, what it is): a string written by a person; empty removes an optional field
FIELDS = {"title": (200, "the title, on the cards and the page"), "summary": (2000, "a paragraph that says what these recordings are"),
          "license": (100, "the licence, e.g. CC-BY-4.0"), "doi": (250, "the DOI, once one is given (10.xxxx/...)"),
          "cite": (1000, "how to cite, as the owner writes it (else one is made from the description)"),
          "owner": (200, "who answers for these recordings")}
REQUIRED = ("title",)
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>]{1,200}")
QUEUE_MAX = 50          # requests waiting at most
AUDIT_READ = 500        # lines shown


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ---- the audit log ----
def audit(folder, who, action, **what):
    """Append one action, once done. Raises OSError when it cannot be written: the admin sees an error."""
    os.makedirs(os.path.join(folder, "logs"), exist_ok=True)
    line = json.dumps(dict(utc=_now(), who=who, action=action, **what), ensure_ascii=False, separators=(",", ":"))
    with LOCK, open(os.path.join(folder, "logs", "audit.jsonl"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def read_log(folder, name, n=AUDIT_READ, ext=".jsonl"):
    """The last n lines of logs/<name>.jsonl, newest first (a damaged line is skipped)."""
    try:   # only the end of the file is read, however long the log grew (downloads.jsonl and its .1 are bounded, the audit is not)
        with open(os.path.join(folder, "logs", name + ext), "rb") as f:
            f.seek(0, os.SEEK_END)
            at = f.tell()
            f.seek(max(0, at - n * 4096))   # lines of up to 4 KB on average (a summary before and after: more)
            lines = f.read().decode("utf-8", "replace").split("\n")
            if at > n * 4096:
                lines = lines[1:]   # the first one is cut
            lines = [x for x in lines if x.strip()][-n:]
    except OSError:
        return []
    out = []
    for x in reversed(lines):
        try:
            j = json.loads(x)
        except ValueError:
            continue
        if isinstance(j, dict):   # a damaged line is skipped
            out.append(j)
    return out


# ---- a field of a description file, changed in place ----
def _toml_string(v):
    """A TOML basic string: JSON's escapes are TOML's (\\n, \\", \\\\, \\uXXXX)."""
    return json.dumps(v, ensure_ascii=False)


def toml_set(text, key, value):
    """The text of a TOML file with the top-level key set to the string value (None: removed), the rest as it was.
    Raises ValueError when the key cannot be found or changed safely (a value over several lines that is not a
    plain multi-line string)."""
    lines = text.split("\n")
    first_table = next((i for i, x in enumerate(lines) if re.match(r"\s*\[", x)), len(lines))
    at = next((i for i in range(first_table) if re.match(r"\s*%s\s*=" % re.escape(key), lines[i])), None)
    new = None if value is None else "%s = %s" % (key, _toml_string(value))
    if at is None:
        if new is None:
            return text
        # after the last top-level line that is not blank (before the first table and its blank lines)
        j = first_table
        while j > 0 and not lines[j - 1].strip():
            j -= 1
        lines.insert(j, new)
        return "\n".join(lines)
    end = at
    rest = lines[at].split("=", 1)[1].lstrip()
    for q in ('"""', "'''"):
        if rest.startswith(q) and rest.count(q) < 2:   # a multi-line string: up to its closing quotes
            end = next((i for i in range(at + 1, first_table) if q in lines[i]), None)
            if end is None:
                raise ValueError("%s: a multi-line value without its end" % key)
    lines[at:end + 1] = [] if new is None else [new]
    return "\n".join(lines)


def check_field(key, value):
    """The value to write (None: remove), or ValueError."""
    if key not in FIELDS:
        raise ValueError("this field cannot be changed here: %s" % key)
    if not isinstance(value, str):
        raise ValueError("%s: text expected" % key)
    value = value.strip().replace("\r\n", "\n")
    if len(value) > FIELDS[key][0]:
        raise ValueError("%s: %d characters at most" % (key, FIELDS[key][0]))
    if key != "summary" and key != "cite" and "\n" in value:
        raise ValueError("%s: one line only" % key)
    if any(ord(c) < 32 and c != "\n" for c in value):
        raise ValueError("%s: no control character" % key)
    if not value:
        if key in REQUIRED:
            raise ValueError("%s cannot be empty" % key)
        return None
    if key == "doi" and not DOI_RE.fullmatch(value):
        raise ValueError("doi: a DOI looks like 10.1234/abc (without https://doi.org/)")
    return value


def set_field(folder, did, key, value, who):
    """Change one field of datasets/<did>.toml and of the index. Returns (before, after)."""
    if not model.ID_RE.match(did or ""):
        raise ValueError("bad dataset id")
    value = check_field(key, value)
    path = os.path.join(folder, "datasets", did + ".toml")
    with LOCK:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        old = tomllib.loads(text)
        new_text = toml_set(text, key, value)
        try:
            new = tomllib.loads(new_text)
        except tomllib.TOMLDecodeError as e:
            raise ValueError("the file would not be valid: %s" % e)
        want = dict(old)
        if value is None:
            want.pop(key, None)
        else:
            want[key] = value
        if new != want:   # anything else changed: nothing is written
            raise ValueError("the file could not be changed safely: edit datasets/%s.toml by hand" % did)
        before = old.get(key)
        if before == value:
            return before, value
        try:   # the index first: when it cannot be read (not made yet, of another version), nothing is written
            idx, _ = cindex.read(folder)
        except (model.DescriptionError, OSError, ValueError):
            raise ValueError("the index of the catalog cannot be read: run catalog.py index, then try again")
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix="." + did + ".", suffix=".toml")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(new_text)
            os.chmod(tmp, os.stat(path).st_mode & 0o777)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        stale = False
        try:   # the index again, as it is now (a catalog.py index may have written it since), changed the same way
            idx, _ = cindex.read(folder)
            d = idx["datasets"].get(did)
            if d is not None:
                if value is None:
                    d.pop(key, None)
                else:
                    d[key] = value
                cindex.write(idx)
        except (model.DescriptionError, OSError, ValueError):
            stale = True
    audit(folder, who, "dataset.%s" % key, dataset=did, before=before, after=value, **({"index": "not updated"} if stale else {}))
    if stale:
        raise ValueError("the description is changed, not the index: run catalog.py index to show it")
    return before, value


# ---- the requests of computation ----
RID_RE = re.compile(r"r\d{8}T\d{6}Z-[0-9a-f]{8}")


def _qdir(folder):
    return os.path.join(folder, "requests")


@contextlib.contextmanager
def queue_lock(folder):
    """The queue is changed by the site (add, cancel) and by the runner (claim, progress, end), two programs: one
    change at a time, through a lock file, and between the threads of the site."""
    q = _qdir(folder)
    if not os.path.isdir(q):   # shared by two accounts on a public site: writable by their group (docs/catalog.md)
        os.makedirs(q, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(q, 0o2775)
    with LOCK:
        fd = lock_file(os.path.join(q, ".lock"), 0o664)   # read only: either account may lock it
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)   # releases the lock


_LOCKS = {}   # path of a lock file -> the lock of the threads of this program


@contextlib.contextmanager
def locked(path):
    """One change at a time, between the threads of this program (a lock per file) and between programs (flock)."""
    with LOCK:
        tl = _LOCKS.setdefault(path, threading.Lock())
    with tl:
        fd = lock_file(path, 0o664)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def lock_file(path, mode):
    """A file to lock, opened read only (flock needs no more), never through a link; given its mode whatever the
    umask, so that the other account can open it too."""
    fd = os.open(path, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, mode)
    if not stat.S_ISREG(os.fstat(fd).st_mode):   # a named pipe put there would block every lock
        os.close(fd)
        raise OSError("%s: not a plain file" % path)
    with contextlib.suppress(OSError):
        if stat.S_IMODE(os.fstat(fd).st_mode) != mode:
            os.fchmod(fd, mode)
    return fd


REQUEST_MAX = 65536   # bytes: a request is a few hundred


def read_request(path, most=None):
    """One request of the queue as a dict, None when it is not one: never through a link, never a file that is not a
    plain file (a named pipe would block), never more than REQUEST_MAX bytes, never JSON too deep to read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        most = most or REQUEST_MAX
        if not stat.S_ISREG(st.st_mode) or st.st_size > most:
            return None
        data = os.read(fd, most + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    try:
        r = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):   # UnicodeDecodeError is a ValueError
        return None
    return r if isinstance(r, dict) else None


def write_json(dirpath, name, obj, indent=1):
    """Write a small JSON file at once (a reader never sees half of it), readable by another program (another
    account): the requests of computation, the proposals of labels."""
    fd, tmp = tempfile.mkstemp(dir=dirpath, prefix=".", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=indent)
        os.chmod(tmp, 0o644)
        os.replace(tmp, os.path.join(dirpath, name))
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def write_bytes(dirpath, name, data, mode=0o644):
    """Write a small file at once, with this mode (a key: 0o600)."""
    fd, tmp = tempfile.mkstemp(dir=dirpath, prefix=".")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, os.path.join(dirpath, name))
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def write_request(folder, r):
    """Write one request at once (a reader never sees half of it), readable by the other program (another account)."""
    if not RID_RE.fullmatch(str(r.get("id", ""))):
        raise ValueError("bad request id")
    write_json(_qdir(folder), r["id"] + ".json", r)


def requests(folder):
    out = []
    try:
        names = sorted(os.listdir(_qdir(folder)), reverse=True)
    except OSError:
        return out
    for n in names:
        if not n.endswith(".json") or not RID_RE.fullmatch(n[:-5]):
            continue
        r = read_request(os.path.join(_qdir(folder), n))
        if r is not None:
            out.append(r)
    return out


def add_request(folder, d, sid, params, note, who):
    """Put a request in the queue: the dataset and the session (ids from the index), the four settings checked."""
    if not any(s["id"] == sid for s in d["sessions"]):
        raise ValueError("no such session")
    if d.get("format", "meteorlink-segments") != "meteorlink-segments":   # FMDT runs on the frames of the segments
        raise ValueError("FMDT runs on the sessions of MeteorLink, not on those of %s" % d.get("format"))
    vals, err = check_fmdt_params(params if isinstance(params, dict) else {})
    if err:
        raise ValueError(err)
    note = (note or "").strip() if isinstance(note, str) else ""
    if len(note) > 300 or any(ord(c) < 32 for c in note):
        raise ValueError("note: one line of 300 characters at most")
    with queue_lock(folder):
        if sum(r.get("state") == "waiting" for r in requests(folder)) >= QUEUE_MAX:
            raise ValueError("%d requests are waiting already: cancel some first" % QUEUE_MAX)
        rid = "r%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), secrets.token_hex(4))
        if os.path.exists(os.path.join(_qdir(folder), rid + ".json")):
            raise ValueError("try again")   # the same second and the same 32 random bits: never overwritten
        r = {"id": rid, "utc": _now(), "created_ns": time.time_ns(), "who": who, "dataset": d["id"], "session": sid, "fmdt": vals, "note": note,
             "state": "waiting", "options": " ".join("%s %s" % (opt, vals[k]) for k, _, opt, _, _ in FMDT_PARAMS)}
        write_request(folder, r)
    audit(folder, who, "request.add", request=rid, dataset=d["id"], session=sid, fmdt=vals)
    return r


def cancel_request(folder, rid, who):
    if not RID_RE.fullmatch(rid if isinstance(rid, str) else ""):
        raise ValueError("bad request id")
    path = os.path.join(_qdir(folder), rid + ".json")
    with queue_lock(folder):
        try:
            with open(path, encoding="utf-8") as f:
                r = json.load(f)
        except (OSError, ValueError):
            raise KeyError("no such request")
        if r.get("state") != "waiting":
            raise ValueError("only a waiting request can be cancelled (this one is %s)" % r.get("state"))
        r.update(state="cancelled", cancelled_utc=_now(), cancelled_by=who)
        write_request(folder, r)
    audit(folder, who, "request.cancel", request=rid)
    return r


def downloads(folder):
    """What was taken away, summed per dataset: extracts (frames or videos), files, bytes (logs/downloads.jsonl and the one before it,
    downloads.jsonl.1: about the last 20 MB of downloads)."""
    out = {}
    for x in read_log(folder, "downloads", 100000, ".jsonl.1") + read_log(folder, "downloads", 100000):
        o = out.setdefault(x.get("dataset", "?"), {"dataset": x.get("dataset"), "extracts": 0, "files": 0, "bytes": 0, "last": None})
        o["extracts" if x.get("what") in ("extract", "video") else "files"] += 1   # a video is an extract too
        o["bytes"] += int(x.get("bytes") or 0)
        o["last"] = max(o["last"] or "", x.get("utc") or "")
    return sorted(out.values(), key=lambda o: -o["bytes"])
