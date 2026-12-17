"""What MeteorLink Campaign answers to review/ (see review/host.py): the nights are on the disks, one may be running."""

from meteorlink.campaign import demo
from meteorlink.review import host
from meteorlink.review import replay

from meteorlink.campaign.demomode import demo_fmdt_cmd
from meteorlink.campaign.disks import demo_roots, disk_of, is_demo_folder, night_bases
from meteorlink.campaign.fmdt import DEMO_PRESET, preset_values
from meteorlink.campaign.night import current_night
from meteorlink.campaign.runnight import expand_rn, run_night_defaults
from meteorlink.core import DEMO


class CampaignHost(host.Host):
    demo_fps = demo.FPS

    def night_roots(self):
        return [(b, "night") for b in night_bases()] + [(r, "demo night") for r in demo_roots()]

    def running_night(self):
        return current_night()[0]

    def disk_of(self, folder):
        return disk_of(folder)

    def is_demo_folder(self, folder):
        return is_demo_folder(folder)

    def ext_margin(self):
        return int(expand_rn(run_night_defaults().get("FMDT_EXT_MARGIN", "15")) or 15)

    def demo_tracks(self):
        return DEMO["analyzer"].tracks(demo_fmdt_cmd(preset_values(DEMO_PRESET)))


def install():
    host.set_host(CampaignHost())
    replay.set_traj_dir(replay.TRAJ_IN_RUN)   # trajectories kept next to each run, as always
    replay.set_follow(True)                   # the per-frame logs of FMDT are read, those of the running night too
