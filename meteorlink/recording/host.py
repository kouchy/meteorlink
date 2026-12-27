"""What recording/ asks of the application that embeds it.

recording/ reads recorded nights: segments, frames, detections, ground truth. It does not know where the nights are,
nor whether one is being written: the application says so by giving a Host. MeteorLink
Campaign gives one that looks at the disks and at the running acquisition (campaign/recordinghost.py); a catalog
gives one that reads its index. Without a host, recording/ sees no night at all.
"""

import contextlib


class Host:
    """The answers of an application that has nothing: no night, nothing running. An application overrides what it has."""

    def night_roots(self):
        """[(folder holding night folders, kind)], kind: 'night'. A night is readable only under one."""
        return []

    def running_night(self):
        """The night of the application: {'out': its folder, 'running': it is being written}.
        Empty when the application runs no night."""
        return {"running": False}

    def disk_of(self, folder):
        """Mount point of the disk that holds the folder, None when unknown."""
        return None

    def ext_margin(self):
        """Frames kept before and after a detection in its clip (ext_margin of the FMDT preset of the night)."""
        return 15

    def read_only(self, path, tree=False):
        """None, or why nothing is to be written at `path` (a few words, said after "... is read only"): it is in a
        folder the operator marked read only. recording/ asks before each write (the labels of a night, the
        trajectories of its runs, what its tools make, move or remove) and then writes nothing, creates nothing and
        removes nothing there. Never kept: the mark may change at any time. tree: asked by what changes everything
        under `path` (a night moved to another layout): also when such a folder is inside it."""
        return None

    def announce(self, path):
        """A program that is about to write at `path` for a while says so (see announce() below). True: said."""
        return False

    def writing(self, path):
        """A context that keeps the answer of read_only(path) true until the write that follows is done."""
        return contextlib.nullcontext()


HOST = [Host()]   # one place, so that every module of recording/ sees the host given later


def host():
    return HOST[0]


def read_only(path, tree=False):
    """None, or why nothing is to be written at `path`: the answer of the host (Host.read_only)."""
    return (HOST[0].read_only(path, True) if tree else HOST[0].read_only(path)) or None


def announce(path):
    """Before asking read_only() for a place a program is about to write in for a while: says so to the
    application, which then does not mark the folder read only under it (a tool started by hand; nothing by default)."""
    return HOST[0].announce(path)


def writing(path):
    """`with host.writing(path):` around "ask read_only(), then write" in the process of the application: the mark
    is not set between the two."""
    return HOST[0].writing(path)


def refusal(path, tree=False):
    """None, or the sentence that says that nothing is written at `path`, and why."""
    why = read_only(path, tree)
    return "%s is read only, nothing is written there: %s" % (path, why) if why else None


def set_host(h):
    HOST[0] = h
