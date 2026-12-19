"""What MeteorLink Campaign answers to review/ (see review/host.py): the nights are on the disks, one may be running."""

from meteorlink.review import host
from meteorlink.review import replay

from meteorlink.campaign.disks import disk_of, night_bases
from meteorlink.campaign.night import current_night


class CampaignHost(host.Host):
    def night_roots(self):
        return [(b, "night") for b in night_bases()]

    def running_night(self):
        return current_night()[0]

    def disk_of(self, folder):
        return disk_of(folder)


def install():
    host.set_host(CampaignHost())
    replay.set_traj_dir(replay.TRAJ_IN_RUN)   # trajectories kept next to each run, as always
    replay.set_follow(True)                   # the per-frame logs of FMDT are read, those of the running night too
