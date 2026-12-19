# meteorlink.campaign: driving a night

What starts, watches and stops a night of observation on the machine at the telescope: the camera, FMDT, the checks before the start, the status, the logs, the demo mode.

| Module | Role |
|---|---|
| [`meteorlink.campaign.acqlog`](#meteorlink.campaign.acqlog) | Incremental reading of acquisition.log: status lines and messages of the acquisition program. |
| [`meteorlink.campaign.camera`](#meteorlink.campaign.camera) | Camera: configuration (--configure-only), .pfs files and black level, preview acquisition when no night runs. |
| [`meteorlink.campaign.checks`](#meteorlink.campaign.checks) | Checks of the machine before a night: clock, GPS, camera on USB, and the pre-flight list. |
| [`meteorlink.campaign.demo`](#meteorlink.campaign.demo) | Demo mode of the meteor dashboard: replay recorded meteor videos (uncompressed AVI, gray8). |
| [`meteorlink.campaign.demomode`](#meteorlink.campaign.demomode) | Demo mode: the demo videos played by the camera emulator, their analysis and their preparation. |
| [`meteorlink.campaign.disks`](#meteorlink.campaign.disks) | External disks and night folders: where the nights are recorded, on whichever disk is mounted. |
| [`meteorlink.campaign.fmdt`](#meteorlink.campaign.fmdt) | FMDT: detection settings and presets, live wrapper, pause, command and terminal output of each run. |
| [`meteorlink.campaign.launch`](#meteorlink.campaign.launch) | Start and stop of a night, its end time, and the default values of the Start form. |
| [`meteorlink.campaign.live`](#meteorlink.campaign.live) | The frames being acquired (night or camera preview): latest image, pixels at 0, black level, compression estimate. |
| [`meteorlink.campaign.logs`](#meteorlink.campaign.logs) | Log view of the Logs tab: acquisition, console, preview and FMDT runs. |
| [`meteorlink.campaign.night`](#meteorlink.campaign.night) | State of the current night: session, running processes, meteors found, history of the counters. |
| [`meteorlink.campaign.options`](#meteorlink.campaign.options) | Options typed by hand in the Start form: which ones the script sets itself, typos, missing values. |
| [`meteorlink.campaign.procs`](#meteorlink.campaign.procs) | Processes of the night, read from /proc (works whoever started the night), and the tmux session. |
| [`meteorlink.campaign.reviewhost`](#meteorlink.campaign.reviewhost) | What MeteorLink Campaign answers to review/ (see review/host.py): the nights are on the disks, one may be running. |
| [`meteorlink.campaign.runnight`](#meteorlink.campaign.runnight) | What run_night.sh and the acquisition program accept: defaults of the script, its variables, emulator, codecs. |
| [`meteorlink.campaign.status`](#meteorlink.campaign.status) | Status of the night for the Monitor tab: machine load, paths, alerts, everything /api/status returns. |

!!! todo "To be written"
    For each module: its role in a few lines, a diagram where it helps, and an example of use; then the
    reference below, read from the docstrings.

## Reference

::: meteorlink.campaign.acqlog
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.camera
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.checks
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.demo
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.demomode
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.disks
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.fmdt
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.launch
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.live
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.logs
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.night
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.options
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.procs
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.reviewhost
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.runnight
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.status
    options:
      show_root_heading: true
      heading_level: 3
