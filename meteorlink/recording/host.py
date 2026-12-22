"""What recording/ asks of the application that embeds it.

recording/ reads recorded nights: segments, frames, detections, ground truth. It does not know where the nights are,
nor whether one is being written: the application says so by giving a Host. MeteorLink
Campaign gives one that looks at the disks and at the running acquisition (campaign/recordinghost.py); a catalog
gives one that reads its index. Without a host, recording/ sees no night at all.
"""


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


HOST = [Host()]   # one place, so that every module of recording/ sees the host given later


def host():
    return HOST[0]


def set_host(h):
    HOST[0] = h
