#!/usr/bin/env python3
"""MeteorLink Campaign · night control and review: web dashboard of the whole-night meteor acquisition.

    python3 campaign.py serve [--port 8765] [--bind 0.0.0.0] [--config FILE] ...   the dashboard (what the service runs)
    python3 campaign.py set-operator-password                                       define it, or remove it (empty)
    python3 campaign.py schedule --runner ID                                        the scheduler of the nights of a camera (its unit runs it)

Python 3.11 or newer and numpy. Serves a single page (static/index.html) and a small JSON API:
  - pre-flight checks (disks, clock/chrony, GPS, the camera through its driver, FMDT, systemd)
  - start a night: the plan of the night is written and the night runner (nightrun.py) records it in its own
    systemd user unit, meteorlink-night@<camera>.service (one per camera that records): closing the dashboard, the browser, the RDP or SSH link, or a crash
    of the dashboard never stops the acquisition; the dashboard reads what the runner says (run.json)
  - monitor: parses acquisition.log status lines, FMDT runs, meteor clips, disk autonomy, clock and GPS
  - stop: asks the runner to stop (the driver closes its segments, FMDT writes its tracks), then shows the summary
  - camera: the camera drivers of drivers/ (docs/dev/camera-drivers.md): configure, and a live view (latest frame of
    the segment being written, or a short preview in RAM for a camera that does not record)

As catalog.py, one command with sub-commands (it was server.py, with --set-operator-password as an option).
"""

import argparse
import os
import threading

from meteorlink.campaign import nightctl
from meteorlink.campaign import recordinghost
from meteorlink.campaign import ageing, codec, diskspeed, making
from meteorlink.machine import cpu
from meteorlink.machine import machine
from meteorlink.machine import netconf
from meteorlink.machine import sounds
from meteorlink.machine import timesource
from meteorlink import roles

from meteorlink.core import CFG, HERE, STATE_DIR, Server, hold_lock
from meteorlink.campaign.disks import automount_loop, load as config_error, night_bases
from meteorlink.campaign.status import SYSMON, build_status
from meteorlink.web import Handler, ROLES, sweep_extracts


def main(argv=None):
    top = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="cmd", required=True)
    sub.add_parser("set-operator-password", help="define the operator password (asked on the terminal, or read from the "
                   "standard input; empty: remove it). Without a password everybody who opens the page can do everything")
    sp = sub.add_parser("schedule", help="the scheduler of the nights of one camera: started by Campaign in its own unit "
                                         "(meteorlink-schedule@<runner>), not by hand")
    sp.add_argument("--runner", required=True, help="the id of the camera of the schedule (STATE_DIR/nights/<id>/schedule.json)")
    ap = sub.add_parser("serve", help="start the dashboard")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--config", default=None,
                    help="the folders of the nights and the disks, chosen in the Machine tab (default: ~/.config/meteorlink/campaign.toml)")
    ap.add_argument("--base", default=None, help="a folder of the nights for this run only, written first by Start (not saved)")
    ap.add_argument("--drivers-dir", default=os.path.join(HERE, "drivers"),
                    help="folder of the camera drivers, one sub-folder each with its driver.toml (default: drivers/)")
    ap.add_argument("--fmdt-bin", default=os.path.join(os.path.dirname(HERE), "fmdt", "build", "bin", "fmdt-detect-opt-no-fail"),
                    help="the FMDT program (default: ../fmdt/build/bin/fmdt-detect-opt-no-fail)")
    ap.add_argument("--preview-root", default="/dev/shm/meteor_preview")
    ap.add_argument("--demo-playlists", default=None,
                    help="folder of the playlists of the demo cameras (drivers/demo); default: drivers/demo/playlists, "
                         "or $METEORLINK_DEMO_DIR; those of ~/.config/meteorlink/drivers/demo/ are listed too")
    ap.add_argument("--no-net-watch", action="store_true",
                    help="do not watch nor settle the network connections (a test server beside an installed Campaign: dev/soak.py)")
    ap.add_argument("-v", "--verbose", action="store_true")
    for old in ("--acq-dir", "--demo-videos"):   # of the versions before the drivers: accepted, unused (a unit may give them)
        ap.add_argument(old, help=argparse.SUPPRESS)
    a = top.parse_args(argv)
    if a.cmd == "set-operator-password":
        raise SystemExit(roles.set_password_cli(ROLES.path))
    if a.cmd == "schedule":
        from meteorlink.campaign import schedule
        raise SystemExit(schedule.main(a.runner))
    CFG.update(config=a.config and os.path.abspath(a.config), base=a.base and os.path.abspath(a.base),
               drivers_dir=os.path.abspath(a.drivers_dir), preview_root=a.preview_root, verbose=a.verbose,
               fmdt_bin=os.path.abspath(a.fmdt_bin), demo_playlists=a.demo_playlists and os.path.abspath(a.demo_playlists))
    os.makedirs(STATE_DIR, exist_ok=True)
    lock = hold_lock(os.path.join(STATE_DIR, "campaign.lock"))   # one Campaign per user, held until the process ends
    recordinghost.install()   # recording/ asks the campaign where the nights are and which one is running
    threading.Thread(target=SYSMON.loop, daemon=True).start()
    machine.night_running = lambda: nightctl.running()
    machine.start()
    if not a.no_net_watch:
        netconf.start()   # the order of the Internet sources, the watch on the one in use
    sounds.status_fn = build_status
    sounds.keep_awake_period, sounds.keep_awake_wanted = machine.keep_awake_period, machine.battery_output
    machine.keep_awake_state = lambda: dict(sounds.KEEP_AWAKE)
    sounds.start()
    cpu.start()   # the choice "performance during the nights" follows the nights
    timesource.start()   # a clock set by hand: the time seen is noted, the hardware clock is set from it
    threading.Thread(target=automount_loop, daemon=True).start()   # at boot no desktop session mounts the disks
    codec.sweep()   # (what a measure of the encoder left in RAM when Campaign was stopped under it)
    making.on_nights()   # (they may be made on the disks of the nights)
    making.sweep()    # (the videos and the ZIPs that were being made)
    threading.Thread(target=making.loop, daemon=True, name="making-prune").start()
    sweep_extracts()   # (an extract of frames that was being made or sent then)
    threading.Thread(target=ageing.loop, daemon=True, name="ageing").start()   # the old events of the nights that asked for it, encoded between the nights
    threading.Thread(target=diskspeed.watch_loop, daemon=True).start()   # a disk just mounted: its speeds are measured, once
    srv = Server((a.bind, a.port), Handler)
    _, err = config_error()
    print("MeteorLink Campaign on http://%s:%d/  (drivers %s, folders of the nights: %s)" % (
        a.bind, a.port, CFG["drivers_dir"], ", ".join(night_bases()) or "none yet, choose them in Machine > Disks and folders"), flush=True)
    if err:
        print("WARNING: " + err, flush=True)
    print("roles: %s" % ("operator password defined, the others only read" if ROLES.enabled() else
                         "OPEN MODE, no operator password: everybody can do everything (page: header, or campaign.py set-operator-password)"), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        os.close(lock)


if __name__ == "__main__":
    main()
