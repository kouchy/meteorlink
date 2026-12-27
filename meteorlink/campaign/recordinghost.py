"""What MeteorLink Campaign answers to recording/ (see recording/host.py): the nights are on the disks, one may be running."""

import os

from meteorlink.core import STATE_DIR
from meteorlink.recording import host
from meteorlink.recording import replay

from meteorlink.campaign.disks import MarksHost, disk_of, night_bases
from meteorlink.campaign.night import recording_outs

TRAJ_CACHE = os.path.join(STATE_DIR, "traj_cache")   # the trajectories of the runs of a folder that is read only


class CampaignHost(MarksHost):   # (read_only: the folders of the nights marked so in Machine > Disks and folders)
    def announce(self, path):
        """Nothing: this process lives as long as Campaign, and would say for ever that it writes. Its own writes
        in a night are short, and made under writing()."""
        return False

    def night_roots(self):
        return [(b, "night") for b in night_bases()]

    def running_night(self):
        """{running, out, outs}: the folders of the cameras that record now (review.running_outs)."""
        outs = recording_outs()
        return {"running": bool(outs), "out": outs[0] if outs else None, "outs": outs}

    def disk_of(self, folder):
        return disk_of(folder)


def install():
    host.set_host(CampaignHost())
    # trajectories kept next to each run, as always; those of a run in a folder that is read only, on this machine
    replay.set_traj_dir(replay.TRAJ_IN_RUN, TRAJ_CACHE)
    replay.set_follow(True)                   # the per-frame logs of FMDT are read, those of the running night too
