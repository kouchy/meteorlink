"""What MeteorLink Campaign answers to recording/ (see recording/host.py): the nights are on the disks, one may be running."""

from meteorlink.recording import host
from meteorlink.recording import replay

from meteorlink.campaign.disks import disk_of, night_bases
from meteorlink.campaign.night import current_nights


class CampaignHost(host.Host):
    def night_roots(self):
        return [(b, "night") for b in night_bases()]

    def running_night(self):
        """{running, out, outs}: the folders of the cameras that record now (review.running_outs)."""
        outs = [n["out"] for n, _, _ in current_nights() if n.get("running") and n.get("out")]
        return {"running": bool(outs), "out": outs[0] if outs else None, "outs": outs}

    def disk_of(self, folder):
        return disk_of(folder)


def install():
    host.set_host(CampaignHost())
    replay.set_traj_dir(replay.TRAJ_IN_RUN)   # trajectories kept next to each run, as always
    replay.set_follow(True)                   # the per-frame logs of FMDT are read, those of the running night too
