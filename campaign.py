#!/usr/bin/env python3
"""MeteorLink Campaign · night control and review: web dashboard of the whole-night meteor acquisition.

    python3 campaign.py serve [--port 8765] [--bind 0.0.0.0] [--config FILE] ...   the dashboard (what the service runs)
    python3 campaign.py set-operator-password                                       define it, or remove it (empty)

Python 3.11 or newer and numpy. Serves a single page (static/index.html) and a small JSON API:
  - pre-flight checks (disks, clock/chrony, GPS, camera, Pylon Viewer, binaries, usbfs)
  - start a night: run_night.sh is launched inside a dedicated tmux server (`tmux -L meteorlink`), so closing the
    dashboard, the browser, the RDP or SSH link never stops the acquisition; the dashboard is stateless and
    re-attaches to a running night by scanning /proc
  - monitor: parses acquisition.log status lines, FMDT runs, meteor clips, disk autonomy, clock and GPS
  - stop: SIGTERM to run_night.sh (clean shutdown), then shows the final summary
  - camera: `basler_meteor_night --configure-only`, and a live view (latest frame of the raw segment being written,
    or a short RAM preview acquisition when no night is running)

As catalog.py, one command with sub-commands (it was server.py, with --set-operator-password as an option).
"""

import argparse
import os
import threading
from http.server import ThreadingHTTPServer

from meteorlink.campaign import demo
from meteorlink.campaign import reviewhost
from meteorlink.machine import machine
from meteorlink.machine import sounds
from meteorlink.review import replay
from meteorlink import roles

from meteorlink.core import CFG, DEMO, HERE, SHARE_DIR, STATE_DIR, first_install, hold_lock
from meteorlink.campaign.disks import automount_loop, load as config_error, night_bases
from meteorlink.campaign.launch import end_watch
from meteorlink.campaign.procs import scan_procs
from meteorlink.campaign.status import SYSMON, build_status
from meteorlink.web import Handler, ROLES


def main(argv=None):
    top = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = top.add_subparsers(dest="cmd", required=True)
    sub.add_parser("set-operator-password", help="define the operator password (asked on the terminal, or read from the "
                   "standard input; empty: remove it). Without a password everybody who opens the page can do everything")
    ap = sub.add_parser("serve", help="start the dashboard")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--config", default=None,
                    help="the folders of the nights and the disks, chosen in the Machine tab (default: ~/.config/meteorlink/campaign.toml)")
    ap.add_argument("--base", default=None, help="a folder of the nights for this run only, written first by Start (not saved)")
    ap.add_argument("--acq-dir", default=os.path.join(HERE, "drivers", "basler"),
                    help="folder of run_night.sh and basler_meteor_night (default: drivers/basler of this folder)")
    ap.add_argument("--fmdt-bin", default=os.path.join(os.path.dirname(HERE), "fmdt", "build", "bin", "fmdt-detect-opt-no-fail"),
                    help="the FMDT program (default: ../fmdt/build/bin/fmdt-detect-opt-no-fail)")
    ap.add_argument("--preview-root", default="/dev/shm/meteor_preview")
    ap.add_argument("--demo-videos", default=first_install("~/Videos/meteorlink-demo", "~/Videos/meteors/basler_acA2040-55um"),
                    help="folder of the demo videos (uncompressed gray8 AVI); default ~/Videos/meteorlink-demo "
                         "(on a machine installed by the first versions: the folder they used, when it is there)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = top.parse_args(argv)
    if a.cmd == "set-operator-password":
        raise SystemExit(roles.set_password_cli(ROLES.path))
    CFG.update(config=a.config and os.path.abspath(a.config), base=a.base and os.path.abspath(a.base),
               acq_dir=os.path.abspath(a.acq_dir), preview_root=a.preview_root, verbose=a.verbose,
               fmdt_bin=os.path.abspath(a.fmdt_bin))
    os.makedirs(STATE_DIR, exist_ok=True)
    lock = hold_lock(os.path.join(STATE_DIR, "campaign.lock"))   # one Campaign per user, held until the process ends
    reviewhost.install()   # review/ asks the campaign where the nights are and which one is running
    lib = demo.Library(a.demo_videos)
    DEMO.update(lib=lib, analyzer=demo.Analyzer(lib, os.path.join(STATE_DIR, "demo", "fmdt")),
                prep=demo.FramePrep(lib, os.path.join(SHARE_DIR, "demo_frames"),
                                    os.path.join(STATE_DIR, "demo", "demo_emulator.pfs")),
                fp=replay.DemoFingerprints(lib, os.path.join(STATE_DIR, "demo", "fingerprints.json")),
                logs_root=os.path.join(STATE_DIR, "demo", "demo_night_logs"))
    os.makedirs(os.path.join(STATE_DIR, "demo"), exist_ok=True)
    threading.Thread(target=SYSMON.loop, daemon=True).start()
    threading.Thread(target=end_watch, daemon=True).start()
    machine.night_running = lambda: bool(scan_procs()["acq"])
    machine.start()
    sounds.status_fn = build_status
    sounds.keep_awake_period, sounds.keep_awake_wanted = machine.keep_awake_period, machine.battery_output
    machine.keep_awake_state = lambda: dict(sounds.KEEP_AWAKE)
    sounds.start()
    threading.Thread(target=automount_loop, daemon=True).start()   # at boot no desktop session mounts the disks
    srv = ThreadingHTTPServer((a.bind, a.port), Handler)
    srv.daemon_threads = True
    _, err = config_error()
    print("MeteorLink Campaign on http://%s:%d/  (acq dir %s, folders of the nights: %s)" % (
        a.bind, a.port, CFG["acq_dir"], ", ".join(night_bases()) or "none yet, choose them in Machine > Disks and folders"), flush=True)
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
