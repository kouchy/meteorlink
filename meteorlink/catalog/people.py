"""The names the accounts give themselves: the LDAP of the laboratory gives a login, not the name a person wants to be
known by on the labels. An account may write its first and last name, or a pseudonym (the menu of its account); it is
then the name written with the labels it proposes that the team accepts ("(proposed by NAME)" in their note), else
its login. Kept in people.json of the catalog folder (people.dev.json with serve --dev-roles, where anyone may be
anyone), written atomically, one change at a time.
"""

import json
import os
import tempfile
import threading
import time

from meteorlink.catalog import proposals

FILE, DEV_FILE = "people.json", "people.dev.json"
FILE_MAX = 2 * 2 ** 20
PEOPLE_MAX = 5000
_LOCK = threading.Lock()
_CACHE = {}   # path -> (signature, names)


def name_key(name):
    """A name as it is compared with others: cleaned as a visitor's (proposals.clean_name: NFKC, invisible characters
    out; as it is written), spaces collapsed, case folded."""
    try:
        name = proposals.clean_name(name)
    except ValueError:
        pass
    return " ".join(str(name or "").split()).casefold()


def _path(folder, dev):
    return os.path.join(folder, DEV_FILE if dev else FILE)


def names(folder, dev=False):
    """{login: name} (read again when the file changes; {} when there is none or it cannot be read)."""
    p = _path(folder, dev)
    try:
        st = os.stat(p)
        sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return {}
    hit = _CACHE.get(p)
    if hit and hit[0] == sig:
        return hit[1]
    out = {}
    if sig[1] <= FILE_MAX:
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
            if isinstance(j, dict):
                out = {k: v["name"] for k, v in j.items() if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("name"), str)}
        except (OSError, ValueError):
            out = {}
    _CACHE[p] = (sig, out)
    return out


def name_of(folder, login, dev=False):
    return names(folder, dev).get(login) if login else None


def set_name(folder, login, name, dev=False, taken=()):
    """Write the name of login (None or "": no name, its login is used). The name is cleaned as a visitor's
    (proposals.clean_name); it may not be the login or the name of someone else (taken: name_key forms). Returns
    (before, after)."""
    if name is not None and not isinstance(name, str):
        raise ValueError("a name: a text")
    name = proposals.clean_name(name) if name and name.strip() else None
    if name and name_key(name) != login.casefold() and name_key(name) in taken:
        raise ValueError("this name is that of someone else (a login or a name of the team): choose another")
    p = _path(folder, dev)
    with _LOCK:
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
            if not isinstance(j, dict):
                j = {}
        except FileNotFoundError:
            j = {}
        except (OSError, ValueError):
            raise ValueError("%s cannot be read: it is not changed" % os.path.basename(p))
        before = (j.get(login) or {}).get("name") if isinstance(j.get(login), dict) else None
        if name:
            if login not in j and len(j) >= PEOPLE_MAX:
                raise ValueError("too many names kept")
            j[login] = {"name": name, "utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        else:
            j.pop(login, None)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".people.", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(j, f, ensure_ascii=False, indent=1)
            os.chmod(tmp, 0o640)
            os.replace(tmp, p)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    return before, name
