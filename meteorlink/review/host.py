"""What review/ asks of the application that embeds it.

review/ reads recorded nights: segments, frames, detections, ground truth. It does not know where the nights are,
nor whether one is being written, nor what a demo night is: the application says so by giving a Host. MeteorLink
Campaign gives one that looks at the disks and at the running acquisition (campaign/reviewhost.py); a catalogue
gives one that reads its index. Without a host, review/ sees no night at all.
"""


class Host:
    """The answers of an application that has nothing: no night, nothing running. An application overrides what it has."""

    demo_fps = 25.0   # frame rate of the demo videos

    def night_roots(self):
        """[(folder holding night folders, kind)], kind: 'night' or 'demo night'. A night is readable only under one."""
        return []

    def running_night(self):
        """The night of the application: {'out': its folder, 'running': it is being written, 'demo': a demo night}.
        Empty when the application runs no night."""
        return {"running": False}

    def disk_of(self, folder):
        """Mount point of the disk that holds the folder, None when unknown."""
        return None

    def is_demo_folder(self, folder):
        """True for a night made by playing the demo videos: its ground truth is the one of the videos."""
        return False

    def ext_margin(self):
        """Frames kept before and after a detection in its clip (FMDT_EXT_MARGIN of the night script)."""
        return 15

    def demo_tracks(self):
        """Tracks FMDT finds in the demo videos with the demo settings, [] when they were not analyzed."""
        return []


HOST = [Host()]   # one place, so that every module of review/ sees the host given later


def host():
    return HOST[0]


def set_host(h):
    HOST[0] = h
