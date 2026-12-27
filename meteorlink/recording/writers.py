"""Who writes in a night apart from its runner, for who must not mark its folder read only under it.

The runner of a night is known to the application that started it. Any other program that writes in the folder of a
night (the packing of the per-frame logs of FMDT, handed over at the end of the night; a tool of tools/ started by
hand) says so itself, for as long as it lives: it holds a lock on a file of its own in STATE_DIR/writers/, and the
file names the folder and the program. The lock goes with the process, however it ends: a file whose lock can be taken is of a program
that is gone, and is removed by who finds it (a program that ends removes its own).

The order makes it safe without a lock shared by all: a writer says that it writes, THEN asks whether its folder is
read only; who marks a folder read only writes the mark, THEN looks for writers (and takes the mark back when there
is one). Whatever the order of the two, one of them sees the other.
"""

import atexit
import hashlib
import os
import sys

from meteorlink.core import STATE_DIR

DIR = os.path.join(STATE_DIR, "writers")
HELD = {}   # {file held by this process, open until it ends: the folder it names}


def _under(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def announce(folder, what=None):
    """Says that this process writes in `folder` (or in the file `folder`), until it ends; `what`: the name shown to
    who is refused the mark (default: the command). False when it cannot be said (no file locks on this system, the
    state folder cannot be written): the caller goes on as before, and only its own look at the mark protects the
    folder. Said once: a path already said, or under a folder already said, holds nothing more."""
    try:
        import fcntl
    except ImportError:
        return False
    where = os.path.realpath(folder)
    if any(_under(where, w) for w in HELD.values()):
        return True
    if what is None:
        what = " ".join([os.path.basename(sys.argv[0] or "a program")] + [a for a in sys.argv[1:2] if not a.startswith("-")])
    path = os.path.join(DIR, "%d-%s.lock" % (os.getpid(), hashlib.sha1(where.encode()).hexdigest()[:12]))
    fd = None
    try:
        os.makedirs(DIR, exist_ok=True)
        while True:
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                same = os.fstat(fd).st_ino == os.stat(path).st_ino
            except OSError:
                same = False
            if same:
                break
            os.close(fd)   # removed by who found it before its lock was taken: made again
            fd = None
        os.ftruncate(fd, 0)
        os.write(fd, ("%s\n%s\n" % (where, " ".join(str(what).split())[:80])).encode())
    except OSError:   # (a disk that is full, a folder that cannot be written)
        if fd is not None:
            try:
                os.close(fd)   # the lock goes with it: kept, this very program would wait for it for ever the next time
            except OSError:
                pass
        return False
    HELD[fd] = where
    atexit.register(_gone, fd, path, os.getpid())
    living()   # (the files of the programs that were killed are removed on the way: they never pile up)
    return True


def _gone(fd, path, pid):
    """At the end of the program that announced: its file is removed (its lock goes with the process anyway)."""
    if os.getpid() != pid:
        return   # a child that got a copy of the file: the file is its parent's
    try:
        if os.fstat(fd).st_ino == os.stat(path).st_ino:
            os.remove(path)
    except OSError:
        pass


def writers_in(folder):
    """The folders living programs said they write in, inside `folder` (links resolved). A program that holds its
    file and has not written its folder in it yet counts for every folder ("?")."""
    root = os.path.realpath(folder)
    return [w for w, _ in living() if w == "?" or _under(w, root)]


def living():
    """[(folder, what)] of every program that says it writes now ("?": it has not written where yet). The files
    of the programs that are gone are removed on the way."""
    try:
        import fcntl
        names = sorted(os.listdir(DIR))
    except (ImportError, OSError):
        return []
    found = []
    for name in names:
        if not name.endswith(".lock"):
            continue
        path = os.path.join(DIR, name)
        try:
            fd = os.open(path, os.O_RDWR)
        except OSError:
            continue
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:   # held: its program lives
                said = os.read(fd, 8192).decode(errors="replace").split("\n")
                found.append((said[0] or "?", said[1] if len(said) > 1 and said[1] else "a program of MeteorLink"))
                continue
            try:   # nobody holds it: of a program that is gone (the file is ours, in the state folder)
                if os.fstat(fd).st_ino == os.stat(path).st_ino:
                    os.remove(path)
            except OSError:
                pass
        finally:
            os.close(fd)
    return found
