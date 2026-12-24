"""The fingerprint of a recording: a SHA-256 of what was recorded (every frame as the camera gave it, and its UTC
time), not of the files that hold it. Raw segments (.bin) and the same compressed without loss (.binz) have the same
fingerprint; a recompression does not change it; a frame or a time that changes does. Metadata, ground truth and the
results of FMDT are not part of it.

Format, version 1 (docs/dev/catalog-internals.md says the same):

    piece    SHA-256 over every frame of the piece, in order: 8 bytes = round(UTC * 1e6) as a little-endian signed
             integer, then the bytes of the frame. A piece is what the reader gives as one (a segment).
    session  "sha256:" + SHA-256 of  "meteorlink-fingerprint 1\\n<width> <height> <pixel format> <frames>\\n"
             followed by the hex SHA-256 of every piece, one per line, in order, then one line "skipped <name>" per
             file of the session its reader set aside (damaged), if any.
    a set    (a dataset, one of its versions): "sha256:" + SHA-256 of the fingerprints of its sessions, sorted, one per
             line. It depends on the recordings only: not on the names of the sessions nor on their order.

Computing it reads and decodes everything once (about an hour per night of a 1920 x 1200 camera on 8 cores). The
pieces already done are kept in the cache of the catalog (fingerprints.json), with the size and date of their files:
only a piece whose files changed is read again. Nothing is ever written in the data.
"""

import concurrent.futures as cf
import hashlib
import json
import os
import re
import struct
import time

from meteorlink.recording import formats

VERSION = 1
CACHE_FILE = "fingerprints.json"
FP_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
SHORT = 12   # hex characters shown, and the shortest prefix an address may give: 48 bits


def combine(fps):
    """Fingerprint of a set of sessions (a dataset, a version): from theirs, sorted."""
    h = hashlib.sha256()
    for fp in sorted(fps):
        h.update((fp + "\n").encode())
    return "sha256:" + h.hexdigest()


def short(fp):
    return fp[len("sha256:"):len("sha256:") + SHORT] if fp else ""


def _chunks(s):
    """[(name, first, frames, [paths])] of a session, one piece for a reader that cannot cut its recording."""
    if hasattr(s, "chunks"):
        return s.chunks()
    return [("all", 0, s.frames, [os.path.join(s.path, n) for n, _ in s.files()])]


def _frames(s, name):
    if hasattr(s, "chunk_frames"):
        return s.chunk_frames(name)
    return ((s.time_of(i), s.frame(i)) for i in range(s.frames))


def _stat(paths):
    out = []
    for p in paths:
        st = os.stat(p)
        out.append([os.path.basename(p), st.st_size, st.st_mtime_ns])
    return out


_OPEN = {}   # folder -> session, in a worker process


SETTLED_S = 300   # a file changed less than this ago may still be written: its piece is not kept


def hash_piece(folder, fmt, name, settled=SETTLED_S):
    """(stat of its files, frames read, hex SHA-256) of one piece, run in a worker process. Reads only. Raises when
    its files change during the read or changed too recently: a fingerprint kept must be that of finished files."""
    s = _OPEN.get((folder, fmt))
    if s is None:
        s = _OPEN[(folder, fmt)] = formats.open_session(folder, fmt)
    paths = next(p for nm, _, _, p in _chunks(s) if nm == name)
    before = _stat(paths)
    if any(time.time() - m / 1e9 < settled for _, _, m in before):
        raise ValueError("changed less than %d min ago: may still be written, read later" % max(1, settled // 60))
    h, n = hashlib.sha256(), 0
    pack = struct.Struct("<q").pack
    for utc, data in _frames(s, name):
        h.update(pack(round(utc * 1e6)))
        h.update(data)
        n += 1
    if _stat(paths) != before:
        raise ValueError("its files changed during the read: read later")
    return before, n, h.hexdigest()


def session_fp(s, piece_hashes):
    h = hashlib.sha256(("meteorlink-fingerprint %d\n%d %d %s %d\n" % (VERSION, s.width, s.height, s.pixel_format, s.frames)).encode())
    for x in piece_hashes:
        h.update((x + "\n").encode())
    for name, _ in getattr(s, "skipped", None) or []:   # files of the session its reader set aside (damaged): named
        h.update(("skipped %s\n" % name).encode())
    return "sha256:" + h.hexdigest()


def load_cache(cache):
    try:
        with open(os.path.join(cache, CACHE_FILE)) as f:
            c = json.load(f)
        if c.get("version") == VERSION and isinstance(c.get("pieces"), dict):
            return c
    except (OSError, ValueError):
        pass
    return {"version": VERSION, "pieces": {}}


def save_cache(cache, c):
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, CACHE_FILE)
    tmp = "%s.%d.tmp" % (path, os.getpid())   # two runs at once: the last one wins, neither file is torn
    with open(tmp, "w") as f:
        json.dump(c, f, sort_keys=True)
    os.replace(tmp, path)


def _key(folder, name):
    return os.path.join(folder, name)


def known(s, folder, c):
    """(fingerprint or None, pieces still to compute [(name, frames)]) of an open session, from the cache only."""
    hashes, todo = [], []
    for name, _, n, paths in _chunks(s):
        try:
            st = _stat(paths)
        except OSError:
            return None, [(name, n)]
        e = c["pieces"].get(_key(folder, name))
        if e and e.get("stat") == st and e.get("frames") == n:
            hashes.append(e["sha"])
        else:
            todo.append((name, n))
    return (session_fp(s, hashes) if not todo else None), todo


def compute(sessions, cache, jobs=None, say=lambda msg: None, settled=SETTLED_S):
    """sessions: [(label, folder, format)]. Computes the pieces the cache does not have (in `jobs` processes), keeps
    them in the cache as they come (an interrupted run loses at most a minute). Returns ({folder: fingerprint},
    [labels of the sessions that could not be read whole])."""
    c = load_cache(cache)
    opened, work = {}, []
    bad = []
    for label, folder, fmt in sessions:
        try:
            s = opened[folder] = formats.open_session(folder, fmt)
        except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error, OverflowError) as e:
            say("%s: cannot be read: %s: %s" % (label, type(e).__name__, e))
            continue
        fp, todo = known(s, folder, c)
        for name, why in getattr(s, "skipped", None) or []:
            say("%s: %s set aside: %s" % (label, name, why))
        if fp:
            say("%s: %s (already known)" % (label, short(fp)))
        for name, n in todo:
            work.append((label, folder, fmt, name, n))
    if work:
        total = sum(w[4] for w in work)
        say("%d piece(s) to read, %d frames, in %d process(es)" % (len(work), total, jobs or os.cpu_count() or 1))
        done, t0, saved = 0, time.time(), time.time()
        with cf.ProcessPoolExecutor(max_workers=jobs) as ex:
            futs = {ex.submit(hash_piece, folder, fmt, name, settled): (label, folder, fmt, name, n) for label, folder, fmt, name, n in work}
            for f in cf.as_completed(futs):
                label, folder, fmt, name, n = futs[f]
                done += n
                try:
                    st, got, sha = f.result()
                    if got != n:
                        raise ValueError("%d frames read, %d expected: read later" % (got, n))
                    c["pieces"][_key(folder, name)] = {"stat": st, "frames": n, "sha": sha}
                except Exception as e:   # a damaged frame (CRC), a file gone: said, the others go on
                    bad.append(label)
                    say("%s, %s: cannot be read: %s: %s" % (label, name, type(e).__name__, e))
                if time.time() - saved > 60:
                    save_cache(cache, c)
                    saved = time.time()
                    el = time.time() - t0
                    say("  %d / %d frames (%.0f %%), about %.0f min left" % (done, total, 100 * done / total, el / done * (total - done) / 60))
    current = {_key(folder, nm) for folder, s in opened.items() for nm, _, _, _ in _chunks(s)}
    for k in [k for k in c["pieces"] if os.path.dirname(k) in opened and k not in current]:
        del c["pieces"][k]   # a piece that is no more (a segment compressed since: it has another name)
    save_cache(cache, c)
    out = {}
    for label, folder, fmt in sessions:
        if folder not in opened:
            bad.append(label)
            continue
        fp, todo = known(opened[folder], folder, c)
        out[folder] = fp
        if work and fp:
            say("%s: %s" % (label, short(fp)))
    return out, sorted(set(bad))
