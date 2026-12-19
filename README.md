# MeteorLink Campaign · night control and review

Web dashboard to start, monitor, control and stop the whole-night acquisition on `meteor`
(`../basleracq/run_night.sh`: Basler camera → raw segments on the SSD + real-time FMDT).
Python 3.11 or newer with numpy (the only package beyond the standard library: [requirements.txt](requirements.txt)),
one page, no external resources.

## Install on a new machine

`install/install.sh` sets up MeteorLink and the chain around it on Ubuntu 26.04, step by step, and `install/uninstall.sh` removes what
it put in place. Details, the list of the steps and what is required for each profile: [install/README.md](install/README.md).

```bash
install/install.sh --check                  # changes nothing: state of every step (read-only, no sudo)
install/install.sh --profile campaign        # the machine at the telescope: asks before each step
install/install.sh --profile catalog        # a server that only browses recorded nights: MeteorLink alone
install/install.sh --dry-run --profile campaign    # prints the commands, runs none
install/uninstall.sh --list                 # what was installed; install/uninstall.sh asks before each removal, keeps the data
```

Run as the normal user (sudo is called on precise, printed commands). Nothing that exists is replaced without a
confirmation; the Pylon SDK is only checked (Basler licence); FMDT and basleracq are cloned from addresses given by
`--fmdt-repo` / `--basleracq-repo`. Tests without root or Ubuntu: `dev/test_install.sh`.

## Python packages

On the field machine `install/install.sh` installs them from Ubuntu (`python3-numpy`). Anywhere else (a laptop for the
tests, the server of the Catalog), in a virtual environment of its own, which changes nothing in the Python of the system:

```bash
python3 -m venv ~/.venvs/meteorlink                       # once
~/.venvs/meteorlink/bin/pip install -r requirements.txt   # once, and again when requirements.txt changes
~/.venvs/meteorlink/bin/python dev/test_catalog.py        # then run everything with this Python
```

or `source ~/.venvs/meteorlink/bin/activate` to have `python3` be that one in the shell. Without numpy the Campaign
dashboard does not start (sounds), and the Catalog shows plain frames instead of composite thumbnails.

## Update the machine

From the development copy, one command copies the files, restarts the dashboard and checks that it answers:

```bash
./deploy.sh -n      # dry run: lists what would be copied, changes nothing
./deploy.sh         # refuses while an acquisition is running (--force to go on: a restart never stops a night)
```

`HOST`, `DEST` and `URL` can be given in the environment (`./deploy.sh --help`).

## Run it

On meteor the dashboard is a systemd **user** service started at boot (linger is enabled):

```bash
cd ~/workspace/meteorlink
scripts/start_dashboard.sh install     # once: install + enable meteor-dashboard.service (done on 2026-12-10)
scripts/start_dashboard.sh             # restart it (e.g. after an update); never stops a running night
scripts/start_dashboard.sh stop        # stop the dashboard only
scripts/start_dashboard.sh status      # or: journalctl --user -u meteor-dashboard -f
scripts/start_dashboard.sh uninstall   # back to manual mode (then scripts/start_dashboard.sh runs it in tmux)
```

Open `http://NAME.local/` from a device on the Wi-Fi of the machine (install steps `hostname`, `mdns`, `http-port`; see
`install/README.md`), or its address `http://10.42.0.1:8765/`, or `http://localhost:8765/` in the RDP session.
Over SSH only: `ssh -L 8765:localhost:8765 meteor`, then `http://localhost:8765/`.
Who can do what is set by the roles below (`--bind 127.0.0.1` restricts the dashboard to meteor itself).

Options of `campaign.py serve`: `--port`, `--bind`, `--config` (the folders of the nights and the disks, chosen in Machine >
Disks and folders; default `~/.config/meteorlink/campaign.toml`), `--base` (one more folder of the nights, for this run only),
`--acq-dir` (default `../basleracq`), `--fmdt-bin`, `--preview-root` (default `/dev/shm/meteor_preview`).
`campaign.py set-operator-password` defines the operator password (see below).

### Several people at once: operators and observers

Module `meteorlink/roles.py`. Two roles: **operator** (everything) and **observer** (read only: Monitor, Camera / Replay, logs,
frames, clips, downloads). Everybody who opens the page is an observer; one becomes operator with the **operator
password** and a **name** (role button of the header, next to the notifications). Several operators at the same time
are allowed; two connected operators cannot have the same name (case and spaces ignored). The name signs the ground
truth labels. The header also shows the number of people connected (page open during the last 15 s); its bubble
lists the operators by name and counts the observers.

- **No password defined = open mode**: everybody can do everything, as before the roles existed; the role button
  says `open`. The first password is defined on the machine, never from the page (anybody on the Wi-Fi could
  otherwise set one and lock the others out during a night):
  ```bash
  python3 campaign.py set-operator-password      # asked twice on the terminal; or one line on the standard input
  ```
  An empty password removes it (back to open mode). A running dashboard takes the change at once and its operators
  log in again. From the page, changing or removing the password is for operators.
- The password is stored as a salted hash (scrypt) in `~/.local/state/meteor_dashboard/operator_password.json`,
  mode 0600; it is never logged nor returned. **It travels unencrypted** (plain HTTP on the WPA2 hotspot): this is
  the field mode, do not reuse a password of yours.
- A browser is known by a random token in an `HttpOnly`, `SameSite=Strict` cookie; the sessions live in the memory
  of the dashboard: after a restart the operators are observers again and log in again (the page says so). An
  operator not seen for 24 h logs in again. Five wrong passwords from one address, sent one after the other or all at once: 60 s of pause.
- The server enforces it, not the page: **every `POST` is for operators** and answers `403 {"error": "operator
  only", "need": "operator"}` to an observer, except the short list `roles.OPEN_POST` (`/api/auth/login`,
  `/api/auth/logout`, `/api/start/check` which only checks options). A route added later is protected by default.
  The `GET` routes only read and stay open. The page shows one dialog with "Log in as operator" when an action is
  refused, and dims the main action buttons (`data-op`) for an observer.

### After a reboot

- Back automatically: linger, gpsd, chrony, usbfs (1000 MB), the dashboard. Wait for the GPS fix / chrony sync.
- **Not** back: a night that was running (restart it from the dashboard: same night folder, new launch id).
- **The external disks**: GNOME mounts them only when a desktop session is opened (RDP). The dashboard mounts the
  known disks marked *automatic* (Machine > Disks and folders) at start and whenever they are plugged in, with
  `udisksctl mount`, which polkit refuses without a desktop session unless the rule of the install step
  `polkit-disks` is there (`install/install.sh --only polkit-disks`): it lets the user of the dashboard mount any
  external disk, at the usual `/run/media/<user>/<label>`.

## Why the acquisition survives the dashboard

- `run_night.sh` is started inside a dedicated tmux server (`tmux -L geminids`, session `night`), in its own
  systemd scope (`geminids-night-<launch>.scope`), not as a child of the web server; the service also uses
  `KillMode=process`. Closing the browser, stopping/restarting the dashboard, or losing the RDP/SSH link does not stop it.
  Console: `tmux -L geminids attach -t night` (detach with Ctrl+b d). Its output is also logged in
  `~/.local/state/meteor_dashboard/run_night_<UTC>.log`.
- The dashboard keeps no state of its own: it finds the running night by scanning `/proc` (`run_night.sh`,
  `basler_meteor_night`, `fmdt-detect*`), so it also monitors a night started by hand from a terminal.
- Linger is enabled for the user of the dashboard (`loginctl enable-linger $USER`, install step `linger`): its processes
  survive even if every RDP/SSH session is logged out. The Pre-flight tab warns if it is ever off again.

## Tabs

- **Monitor** (refreshed every 5 s): state, elapsed time and countdown to `--until`, camera fps, gaps / grab errors /
  RAM pool overflows (total and last 5 min), disk write rate, free space and estimated hours left (from the real
  data rate), RAM pool, pixels at 0 (a black level that clips the sky: warning above 1 %), FMDT on/off, sent/dropped/queue, FMDT restarts, meteor clips (count, latest, playable/
  downloadable), clock (chrony) and GPS, charts of the night, acquisition messages, final summary, console,
  and a **Files & folders** table: where the night writes (raw segments, clips, FMDT tracks, FMDT per-frame logs on
  the internal disk, logs, summaries) and what it reads (.pfs, programs, FIFO); before a start, the planned paths.
  The sky background level used as FMDT black (`black=N(auto)` of the status line) and, in auto mode, the background
  noise (`noise=X.X`, robust std in raw units) are shown in the FMDT tile and charted. Machine load (sampled every 5 s): **CPU** of the whole machine (%, 22 cores, load, temperature) and of the
  acquisition and FMDT (% of one core), **RAM** used/total and available, RSS of the acquisition (its 4 GB frame
  pool) and FMDT, swap, with 6-hour charts. Alerts: RAM available < 2 GB (error < 1 GB), swapping activity
  (> 200 pages/s; old pages sitting in swap are not an alert), CPU > 90 % for a minute, CPU > 90 °C.
  Alerts in red/orange: gaps, overflow, raw recording disabled, FMDT off or dropping frames, FMDT restarted,
  stale status line, disk almost full or full before the planned end, SSD not mounted, chrony not synchronized
  or not locked on GPS, GPS without fix, camera missing on USB.
- **Start**: night folder (12 / 13, or a custom output folder, with the resulting paths shown), `--until` UTC
  (default: next day 05:45 UTC) or a duration, **raw format** 12-bit (Mono12p, ~311 GB/h, default) or 8-bit (Mono8,
  ~207 GB/h) passed as `PIXEL_FORMAT` (with the SSD autonomy for the chosen format; demo and emulator nights are
  always Mono8, the emulator has no Mono12p; a `--pixel-format` in the camera options wins), camera `.pfs` (`CAM_PFS`), `CAM_OPTS`, `FMDT_OPTS`, `FMDT_EXTRA`,
  `FMDT_SHIFT` (`auto` = from the raw format, default), `FMDT_BLACK` (black level subtracted before the shift: `auto` = sky background measured every second,
  the run_night.sh default (median + an adaptive noise margin; tuning options `--fmdt-black-period`, `--fmdt-black-offset`,
  `--fmdt-black-sigma`, `--fmdt-black-noise-free` go in the extra arguments field), or a fixed level in raw units; acquisition setting, not changeable live; a demo night uses
  the run_night.sh default), extra `basler_meteor_night` arguments, GPS log, `FORCE=1`, camera emulator. The fields are prefilled
  with the defaults read from `run_night.sh` (the script stays the reference) and a variable is passed only when its
  value is changed. The everyday fields are on top; `FMDT_OPTS`, `FMDT_SHIFT`, `FMDT_BLACK`, `FMDT_EXTRA`, the extra
  arguments, `FORCE=1` and the camera emulator are in a closed **Advanced settings** box that names what was changed.
  The pre-flight checks run when Start is clicked; the confirmation dialog lists the failed checks and the warnings.
  The demo tools (Prepare, Delete demo night data) appear when "Demo night" is ticked.
  A banner always says what the button will start: **REAL NIGHT** (orange, real camera), **DEMO NIGHT** or
  **TEST NIGHT** (blue, camera not used), and the button is named accordingly. Coming from the demo videos or a demo night in Camera / Replay (or with a demo
  preview open) ticks "Demo night" automatically; starting a real night right after using the demo asks a warning
  question first.
- **Pre-flight**: SSD mounted and autonomy, existing data in the night folders, chrony (`chronyc tracking` /
  `sources`), GPS fix (`gpspipe -w`), camera on USB (`2676:ba02`), Pylon Viewer not running, camera not in use,
  binaries, usbfs memory, tmux, linger.
  In the same tab (named **Machine**), two read-only blocks describe how the machine is reached. **Wi-Fi**: interface,
  mode (access point / client / off), SSID, security, band and actual channel (`iw`: NetworkManager only says
  "automatic"), address, whether the connection comes back at boot (warning if not: nobody could reach the dashboard
  after a reboot), and the devices connected (signal, bitrate, time), the one that displays the page being marked
  (address of the request → MAC through `ip neigh`). **Remote desktop (RDP)**: GNOME Remote Desktop installed or
  not, the system service (remote login) and the user-level session sharing told apart, whether the port really
  listens (`ss`), the address to give to an RDP client, the TLS fingerprint. Nothing is changed from there and no
  secret is read: `nmcli` is asked for named fields only (never the key), `grdctl status` is never given
  `--show-credentials` and only "set / not set" is kept. What needs rights (`grdctl --system status`,
  `grdctl … rdp set-credentials`, `nmcli connection modify`) is shown as a command to run by hand. The Wi-Fi
  interface and its connection are found by type, never by name; a missing tool (`nmcli`, `iw`, `ip`, `grdctl`,
  `ss`) is one line of the block. Parsers tested on recorded outputs: `python3 dev/test_machine_net.py`.
- **Camera / Replay**: one player for everything the camera sees (see "Replay" below for the sources, timeline and
  markers, with a colour legend under the timeline). Source **Camera preview** (only when no night runs): a short
  `basler_meteor_night` acquisition into RAM (`/dev/shm`, 2-s segments, only the 2 newest kept, `--min-free-gb` guard,
  stops by itself after N minutes, folder deleted at the end), shown every "Live refresh" seconds, for focusing and
  framing; a banner says whether it is the REAL CAMERA (orange) or the emulator (blue). Below the player, only with
  this source, the **Camera settings** panel: settings used by the preview, and **Apply & read back** (`basler_meteor_night --configure-only`,
  values read back from the camera, optional `.pfs` saved in `~/.local/state/meteor_dashboard/pfs/`). Old URLs
  `#replay` and `#demo` lead to this tab (`#camera`).
- **Logs**: `acquisition.log`, `run_night.sh` console, preview log, and for FMDT (run selectable, newest by default):
  the console as in a terminal (stdout header, progress line from stderr, then the tracks table and statistics of
  stdout, which FMDT writes when the run ends), stderr only, or stdout (`tracks.txt`) only. Carriage returns are
  handled like a terminal: the text after a `\r` replaces the line (FMDT rewrites its progress line every frame).
- **Meteor clips** (Monitor and Replay lists) open in a player inside the page: loop, slow motion (×0.1 to ×1),
  previous/next clip (←/→), full screen (f, keeps the night filter), Esc to close, download of the original file.
  FMDT writes H.264 4:4:4 (yuv444p), which browsers cannot decode: the dashboard re-encodes each clip once to
  H.264 4:2:0 with ffmpeg (~0.2 s) into `~/.local/state/meteor_dashboard/clip_cache/` (400 newest kept); the original
  is untouched. Video is served with HTTP Range support (needed by Safari).
- Tabs are kept in the URL (`#monitor`, `#start`, `#preflight`, `#camera`, `#logs`).

**Stop night** (header button) sends SIGTERM to `run_night.sh`, which stops the acquisition cleanly (FMDT gets EOF
and writes its tracks); the summary then appears in Monitor. Pressing it again while stopping also sends SIGTERM
directly to `basler_meteor_night`.

**Feedback** (same rules in every tab):
- a button whose action is not possible now is disabled and its tooltip says why (night already running, SSD not
  mounted, demo night not prepared, stop time in the past, nothing to undo...); for Start the reason is also written
  next to the button;
- every action answers with a notification at the bottom right: info (blue), success (green), warning (orange),
  error (red, stays 20 s); click to close;
- confirmations are dialogs inside the page (dark, red filter kept), never system dialogs; `Esc` cancels;
- if the page gets no answer from the dashboard, an **OFFLINE** badge appears in the header, the actions are
  disabled and the last data stays on screen with its time; it recovers by itself. A running night is not affected.

Night mode: very dark theme, red filter on by default and a brightness slider in the header (stored per browser).

### Meteor sound (tab Monitor)

The **Meteor sound** button (top right of Monitor, off by default, remembered by the browser) plays a short rising
chime (660 Hz then 880 Hz, Web Audio, no file) in the browser that shows the dashboard, once for each new meteor clip
of the running night (the clips counted by the Meteors tile, seen at the 5 s refresh; several new clips play several
chimes 0.4 s apart). Clips that already exist when the page is opened, or when another night folder appears, make no
sound. Turning it on plays one test chime. Browsers only allow audio after a click or a key on the page: if the
sound was left on, click anywhere on the page once after opening it. Demo nights chime too.

## Compression estimate (Start)

*Measure the compression* (Start, Camera) asks the server what the lossless codecs of `segz.py` do on the frames
being acquired by a camera preview or a night (`GET /api/compress/estimate`): ratio, GB/h, hours the chosen disk would
hold, and the speed of this machine against the camera rate. Nothing is written. The speeds are those of Python on one
core, a native writer is faster. The acquisition program does not write compressed segments yet: a night is converted
afterwards (`python3 segz.py compress`, see Compressed segments).

## Black level of the camera

A sensor whose black level is 0 cuts the dark half of the sky noise: the background can no longer be measured and the
photometry of faint objects is biased (this happened to the Geminids 2026 nights: 53 % of the pixels at exactly 0).

- **Monitor**, tile *Pixels at 0*: share of the pixels at exactly 0 in the latest frame, measured while a night or a
  camera preview runs; a warning is raised above 1 % for a real camera.
- **Start** (and the camera settings of Camera / Replay), field *Black level*: grey levels of the sensor (12-bit: 0 to
  4095), empty = the value of the `.pfs`. The acquisition program has no option for it, so the dashboard loads a copy of
  the chosen `.pfs` with its `BlackLevel` lines replaced (`~/.local/state/meteor_dashboard/pfs_black/`); the original
  file is never modified. The value is kept in the browser.
- To set it: start a camera preview, raise the value until the tile reads 0 %. Aim for about 5 to 8 times the noise
  (measured on the acA1920-40um at gain 24 dB: noise 7.3 levels; 32 leaves 0.01 % of the pixels at 0, 64 none).

**Calibrate** (next to the field) finds the level by itself, in the dark only (night sky or cap on), with the `.pfs` and
the camera options of the form: a preview of a few seconds with a level of 128 shows where the darkest pixels sit
(`GET /api/black/measure`: 0.05 % quantile, median, pixels at 0, in 12-bit levels), the level that brings them just
above 0 is set in the form, and a second preview checks it. About 30 s; refused when the scene is not dark.

## FMDT detection presets

Only 4 FMDT settings can be changed from the dashboard: `--ccl-hyst-lo`, `--ccl-hyst-hi`, `--knn-d`, `--trk-ddev`
(the rest stays in `run_night.sh`). There is one preset per camera, stored on meteor in
`~/.local/state/meteor_dashboard/fmdt_presets.json` (not overwritten when the dashboard is redeployed):

- **acA1920-40um · campaign · 1920×1200**: follows the values of `run_night.sh` until values are saved from the
  dashboard ("Reset preset" makes it follow `run_night.sh` again). Used by default for a real night.
- **acA2040-55um · demo · 2048×1536**: the values calibrated on the demo videos (12 / 22 / 40 / 7: 8/8 meteors,
  30 / 50 found only 4). Used by default for a demo night and for the offline analysis of the "Demo videos" source.

The 4 fields are in Start (applied to the night: passed to `run_night.sh` as `FMDT_HYST_LO`, `FMDT_HYST_HI`,
`FMDT_KNN_D`, `FMDT_TRK_DDEV` when they differ from its defaults) and in Demo (the markers are recomputed with them in
~15 s; results are cached per set of values, so switching back is instant). Edited values are used as they are;
"Save to preset" stores them. The values used by a night are shown in Monitor → Files & folders and written by FMDT
at the top of each `tracks.txt` (and `fmdt/<launch>_run_N/fmdt_params.txt`).

**Changing them during a night** (Monitor → "FMDT detection settings · live" → **Apply now**): the dashboard writes
`~/.local/state/meteor_dashboard/fmdt_live.env` and sends SIGUSR1 to `basler_meteor_night` (pid read from
`$XDG_RUNTIME_DIR/meteor_acq.pid` and checked). The acquisition closes the FIFO, FMDT ends cleanly (its tracks are
written), and `run_night.sh` starts a new FMDT run with the new values ~3 s later. The acquisition and the raw
recording are not interrupted; only those ~3 s are not analyzed by FMDT ("offline" frames). `fmdt_live.env` is
deleted when a night starts and whenever no night is running, so it never leaks into a later night.

## Replay (tab Camera / Replay)

Move through what was recorded, frame by frame. Source (list at the top):

- **Running night** (real or demo, selected automatically): the timeline grows live; **● Live** (key `l`) follows
  the newest frame every "Live refresh" seconds (1 s by default, like Camera / Live), any move goes back in time
  ("… behind live").
- **Recorded nights**: every folder with raw segments under the night base folder and `<SSD>/dashboard_demo/`.
- **Demo videos (offline)**: the 15 original AVI of `~/Videos/meteors/basler_acA2040-55um` (`--demo-videos`), with
  the FMDT tuning box (4 settings + Analyze, ~15 s, results cached per set of values).

Frames are read from the raw segments (`seg_*.bin`, any pixel format; `seg_*.binz` when compressed, see
"Compressed segments") or from the AVI files (`review/replay.py`, `campaign/demo.py`).
Timeline: click/drag to move, mouse wheel to zoom, double-click to see everything; ←/→ (Shift = 25 frames),
space = play/pause, n/p = next/previous meteor. Markers (also listed below the image, clickable, with their clip):

- **orange**: meteors detected by FMDT during the night, placed through `fmdt_index.csv` (FMDT frame ->
  `Frame_Index`) and the segment CSVs. During a run they come from the **per-frame FMDT logs** (`--log-path`, read in
  a background thread, only complete files): a track is shown only once **finished** — a meteor when its clip exists
  (FMDT writes it at the end of a track classified meteor, so the classification is final), a star/noise track when
  not seen for 3 s — with its exact first/last frame (the start is found by walking back the RoI associations, as
  FMDT gives an id to a track a few frames after it starts) and its trajectory. Measured on demo nights: exact
  4-8 s after the meteor, identical to `tracks.txt`. Outlined (approximate, from the clip file time) for the few
  seconds before the logs are read, or if there are no per-frame logs. When the run ends, `tracks.txt` is used.
- The offline FMDT analysis of the demo videos is no longer drawn next to a demo night (it was the blue lane): the
  ground truth is the reference, and the labels of the demo videos are shown at every pass of the emulator loop
  (loop position found by fingerprinting the first frame of each launch). The offline analysis remains the orange
  lane of the "Demo videos" source.

Demo night administration is in **Start**, next to "Demo night": **Prepare demo night** extracts the videos to PNG
(`~/.local/share/meteor_dashboard/demo_frames`, ~300 MB) and writes the emulator `.pfs`
(`~/.local/state/meteor_dashboard/demo/demo_emulator.pfs`); a demo night replays them in a loop at 25 fps through the
real chain into `<SSD>/dashboard_demo/<UTC>/` (~80 MB/s, 5 min by default, 30 min max, `--until` ignored), FMDT
per-frame logs in `~/.local/state/meteor_dashboard/demo/demo_night_logs/`. **Delete demo night data** removes these
two folders only. The demo videos come from the acA2040-55um (2048x1536 Mono8), not the campaign camera.

## Compressed segments

A raw segment can be stored without loss as `seg_<UTC>.binz` (same name, same `.csv`): every frame compressed on its
own, so any frame is still read directly. The format is specified in [`docs/segment-format.md`](docs/segment-format.md)
(header, one record per frame with the CRC-32 of the original frame, index and footer written at close; a file being
written or cut by a crash is read by walking its records), precisely enough to write a reader or a writer in another
language; `segz.py` is the reference implementation (standard library only) and the command line:

```bash
python3 segz.py compress /path/to/night --codec zstd --jobs 8     # seg_*.bin -> seg_*.binz next to them
python3 segz.py verify /path/to/night --against /path/to/night    # every frame decoded, CRC checked, compared with the .bin
python3 segz.py decompress seg_X.binz --out /somewhere            # the original .bin, byte for byte
python3 segz.py info seg_X.binz                                   # header, frames, closed or not, ratio
python3 segz.py recover seg_X.binz --out /somewhere               # closed copy of a segment cut by a crash
python3 segz.py bench                                             # speed of this implementation on this machine
```

- It **never deletes and never overwrites**: an existing destination is refused, the result is written as `.part`
  and renamed at the end. Removing the raw files once `verify --against` has passed is done by hand.
- Two codecs: `zstd` ("lossless (zstd)": the 12-bit pixels split into a plane of the 8 high bits and a plane of the
  4 low bits, then zstd level 1) and `lz4` ("fast (lz4)": the same split, then the bit planes, then an LZ4 block).
  zstd comes from the standard library of Python >= 3.14 (`compression.zstd`), else from the `zstandard` package.
  Compressing with lz4 needs the `lz4` package (`python3-lz4`); reading lz4 works without it, through a slow built-in
  decoder (enough to show a frame).
- The dashboard reads `.binz` wherever it reads `.bin` (Replay, live view of the newest segment, list of nights,
  Files & folders, pre-flight, labels of the ground truth, which follow a segment from `.bin` to `.binz`). A night
  may mix both; when `seg_X.bin` and `seg_X.binz` both exist the raw one is read and the frames are counted once.
  The list of nights shows the size really used on disk, with the ratio of the compressed segments.
- The acquisition program does not write `.binz` yet: today the files come from `segz.py compress`.
- Tests: `python3 dev/test_segz.py`.

## Per-frame logs of FMDT in one file

FMDT writes one text file per frame (a million files a night), which a removable disk in exFAT cannot hold: they
stay on the internal disk, away from the night. `logz.py` puts them, without loss, in one file per run inside the
night (`fmdt/<run>/frame_logs.logz`, blocks of 250 frames compressed with zstd, about 0.5 GB a night, any frame read
in a millisecond). The format is specified in [`docs/fmdt-log-format.md`](docs/fmdt-log-format.md):

```bash
python3 logz.py pack-night /path/to/night --jobs 8     # every run: its log folder -> fmdt/<run>/frame_logs.logz, verified
python3 logz.py verify FILE.logz --against LOG_FOLDER  # byte for byte
python3 logz.py unpack FILE.logz --out NEW_FOLDER      # the NNNNN.txt files back
```

- Nothing is deleted nor overwritten; the log folders are only read.
- Today the files are made after the night; the Replay does not read them yet (it still follows `log_path.txt`).
- Tests: `python3 dev/test_logz.py`.

## Ground truth (tab Camera / Replay)

The **Source** list groups the running night ("Current night"), the recorded nights, the recorded demo
nights and the demo videos; any of them can be replayed and labelled. The bottom lane of the timeline is the
**ground truth**: labels made by a person, each one a time window (first and last frame), two points (where the
object is on the first and on the last frame) and a class: `meteor`, `false positive`, `plane`, `satellite`, `other`.
Nothing written by FMDT is modified.

- **Verdict on a detection**: click an orange marker, then a class button (keys `1`-`5`). The label takes
  the window and the two points of the FMDT track; what FMDT said is kept in the entry (`fmdt`, `origin`).
- **Object FMDT missed**: go to its first frame, **＋ Add object here** (`a`), click it in the image; go to its last
  frame, click it again.
- **Adjust**: drag the ends of the selected label in the bottom lane (zoom in first), `[` / `]` = starts / ends at
  the current frame, drag the square (start) and round (end) handles in the image, **⌖ start point** (`s`) /
  **⌖ end point** (`e`) = frame and point in one click. `Delete` removes, `Esc` unselects, **↶ Undo** reverses the
  last change (any number of times).
- **Statistics**: FMDT meteors that are true / false / not reviewed, meteors missed by FMDT, precision and recall. 
  Detections and labels are paired one to one, closest pair first, so that objects seen at the same time (two
  meteors, a meteor and a plane) stay apart: a label made from a detection of the night stays tied to it (launch,
  run, track number); else both must overlap in time (5 frames of margin) and be less than 100 px apart at the same
  frames (`GT_PX` in `index.html`); without their two points they can only be paired by time, after all the others.
  Markers that overlap in time are stacked in their lane; clicking an object in the image selects it.
- **⤓ fmdt-check file**: the labels as an `fmdt-check` / `fmdt-visu` `--gt-path` file
  (`{otype} {fbeg} {xbeg} {ybeg} {fend} {xend} {yend}`; every class but `meteor` is written as `noise`; labels
  without their two points are left out). A night: frames of the night timeline (0 = first stored frame). The demo
  videos: the video under the playhead, frames of that video.
- **Proposal…**: a file of labels made by somebody else, compared with the ground truth of a recorded night: the
  labels a visitor of MeteorLink Catalog exported from *My labels* (`meteorlink-catalog-labels`), or a ground truth of
  another machine. Its objects are placed on this night by their segment and frame, else by their time, which must
  fall on a frame of this night (never by the frame numbers of the file). An object whose start or end is not in the
  night, and the second of two identical objects, are left out and counted; a file most of whose objects are not in
  this night (another recording of the same hours) is refused. Each object is paired with at most one label: first
  those that both have their two points, overlapping in time (one frame of margin) and less than 100 px apart, the
  closest first; then, when one has no points, those that share at least half of their frames. It is listed as
  **new** or **changed** (what changes: class, note, start, end, points; a frame of rounding and two pixels are not a
  change); those already in the ground truth are only counted. The objects are drawn dashed on the timeline and in
  the image; click the frames of a line to go there. **Accept** saves the object through the usual save (signed, in
  the history, undoable) and changes only what the line says; **Refuse** leaves the ground truth as it is; **Accept
  the N left** does all the others after a confirmation. After each accept the file is compared again, so that an
  object never goes in twice (↻ compares again after an undo). A proposal never removes a label and never writes by
  itself: the comparison (`POST /api/gt/proposal`, `meteorlink/review/proposal.py`) only reads. Tests:
  `python3 dev/test_proposal.py`.
- **Video…**: an MP4 of frames of a recorded night as they are shown (gain, levels and curve of *Image*; the levels
  taken once, on the middle frame, so that the sky does not flicker): the object selected with a second before and
  after, else two seconds around the frame shown, the whole image or the part around the object, at the speed of the
  night or slowed ×½, ×¼, at most a minute. Made by ffmpeg (H.264) on the machine, one at a time; to look at and to
  show, never to measure. The module is shared with MeteorLink Catalog (`meteorlink/review/video.py`,
  `static/app/replay/video.js`). Tests: `python3 dev/test_video.py`.

Files (module `meteorlink/review/groundtruth.py`), written atomically at every change:

| Source | File | Frames stored as |
|---|---|---|
| a night | `<night folder>/ground_truth.json` + `ground_truth.history.jsonl`, copy in `~/.local/state/meteor_dashboard/ground_truth/night_<name>.json` | raw segment + frame in segment + UTC |
| demo videos and demo nights | `~/.local/state/meteor_dashboard/ground_truth/demo_videos.json` (+ `.history.jsonl`) | video file name + frame in video |

The labels of the demo videos are shared: labelled once (in the demo videos or in any demo night), they are shown at
every pass of the emulator loop and in every demo night. "Delete demo night data" does not touch them.

Who made a label: with an operator password defined, only operators edit the labels, and every change is signed with
the operator's name: `author` (who saved the label last) and `created_by` in the label, `author` in every line of the
history (undo and redo included). The list has a "by" column, the label card shows "by <name>". In open mode a change
is signed only if a name was typed in the role button of the header (kept in the browser), else it has no author.
Labels made before the names existed have none and stay valid.

## Testing with the Pylon emulator

Tick "Pylon camera emulator": the dashboard sets `PYLON_CAMEMU=1` **and** `--serial 0815-0000`. Without the serial,
Pylon opens the real camera, which is listed first. The emulator does not accept the real camera's `.pfs`: create
one in Camera → Configuration (emulator ticked, options `--fps 25 --pixel-format Mono12`, save as `emu_test`),
then use it as the `.pfs` in Start, with a custom output folder (e.g. `/run/media/<user>/<disk>/dashboard_test`)
and `FORCE=1` if needed. `POST /api/start` also accepts `"fifo": "/run/user/1000/other.fifo"` to run a test next to
another acquisition.

## API (JSON)

`GET /api/status`, `/api/defaults`, `/api/preflight?pixfmt=Mono12p&hours=11`, `/api/clock`,
`/api/log?which=acq|console|fmdt|preview&n=300`, `/api/frame.png?scale=2&gain=0&auto=1&stretch=linear`,
`/api/clip?path=...`; `POST /api/start`, `/api/stop` (`{"escalate": true}`), `/api/configure`,
`/api/preview/start`, `/api/preview/stop`.

Machine: `GET /api/machine/net` → `{"t", "wifi": {iface, mode, ssid, security, band, channel, freq_mhz, address,
prefix, autoconnect, connection, uuid, stations: [{mac, ip, signal_dbm, tx_mbps, rx_mbps, connected_s, inactive_ms,
you}], you: {address, local, via_wifi, mac}, tools, rows}, "rdp": {installed, version, enabled, port, view_only,
auth, credentials_set, user_unit, headless_unit, system_unit, system_enabled, listening, listeners, connect,
tls_fingerprint, summary: {level, text}, tools, rows}}`; `rows` are the lines of the page (`{key, name, level:
ok|warn|error|info, value, detail, cmd}`). Read-only, cached 5 s.

Roles: `GET /api/status` carries `presence`: `{"mode": "open"|"roles", "count", "operators": [{"name", "since"}],
"observers", "me": {"role": "operator"|"observer", "name"}}` (it is also the heartbeat of the page: a client is
counted once it sends back the cookie it was given). `POST /api/auth/login` (`{"password", "name"}`: 403 wrong
password, 409 name already used, 429 too many attempts), `/api/auth/logout`, `/api/auth/password` (operators only:
`{"password"}`, `"password": ""` removes it; 403 in open mode, the first password is set on the machine). Every other `POST` answers 403
`{"need": "operator"}` to an observer.

Ground truth: `GET /api/gt?folder=<night>` or `?src=demo`, `GET /api/gt/export?folder=<night>` or
`?src=demo&video=<file>`; `POST /api/gt/save` (`{"folder"|"src", "entry": {id?, class, gbeg, gend, xbeg, ybeg, xend,
yend, note}}`, frames of the timeline), `/api/gt/delete` (`{"id"}`), `/api/gt/undo`, `/api/gt/proposal`
(`{"folder", "file": <the parsed JSON of a file of labels>}` → `{rows: [{status: new|changed|same, entry, id, num,
changes, was}], missing, count, skipped, about}`, writes nothing). `GET /api/replay/video.mp4?folder=<night>&a=&b=`
with the display settings (`gain`, `stretch`, `auto`, `black`, `white`, `scale`, `x y w h`, `speed`): the video;
`&check=1`: what it would be (frames, size), or why it cannot be made.

## Options typed by hand (tab Start)

The free-text fields (Camera options, FMDT options, FMDT_EXTRA, extra `basler_meteor_night` arguments) are checked
while typing (`POST /api/start/check`) and again by `/api/start`:

- **errors** (Start is disabled, the reason is shown): an option that does not exist (the names come from each
  program's own `--help`; FMDT silently ignores unknown options, so a typo would go unnoticed), a missing or
  unexpected value, the four preset settings (`--ccl-hyst-lo/hi`, `--knn-d`, `--trk-ddev`), what `run_night.sh` sets
  itself (FMDT input, logs, clips; `--out-dir`, `--fmdt-fifo`, `--segment-s`) and what has its own field
  (`--pixel-format`, `--config`, `--until`, `--duration-min`, `--fmdt-shift`, `--fmdt-black`);
- **warnings** (listed above the Start button and in the confirmation dialog): a default FMDT option removed, an
  option given twice, risky options (`--no-raw`, `--vid-out-path`, `--vid-in-skip`, ...).

### Labels and FMDT tracks: same object

Each label is shown with a short number that follows the time (`G1` is the first object of the timeline, `G2` the next one...; `G3.2` is `G3` at the second pass of a demo loop). The number is computed when the labels are listed, so it shifts when an earlier object is added or deleted; the fixed reference is the `id` of the label (shown when hovering the number). The `num` stored in the file is only the order of creation. A label
and an FMDT track are "the same object" either automatically (one track per label: same origin, or overlap in time
and less than 100 px apart) or **by hand**: select the label, `⚭ link FMDT tracks` (key `k`), click the markers on the
timeline or the objects in the image, `Esc` to finish. Several tracks may belong to one label (a meteor FMDT cut in
pieces, a plane seen as a string of stars); a track belongs to one label only. Hand links are stored in the label
(`links`, `unlinks`: `n:<launch>:<run>:<tid>` for a track of a night, `v:<video>:<tid>` for a demo video track) and
always win over the automatic pairing. Linking extends the time window of the label to cover the track.
In the statistics the pieces of one meteor count as one true positive. `fmdt-check` does its own matching and ignores
these links.

## Code layout

```
campaign.py          starts the dashboard (`serve`, what the systemd unit runs) and sets the operator password
segz.py              the command line of the compressed segments (the code is in meteorlink/review/segz.py)
logz.py              the command line of the per-frame logs of FMDT in one file (meteorlink/review/logz.py)
catalog.py           MeteorLink Catalog: the read-only site of the recorded datasets (docs/users/catalog/)
deploy.sh            sends the working tree to the machine
install/             sets up a machine: install.sh, uninstall.sh, steps.sh (the steps), README.md (how to use them)
meteorlink/          the Python code
  campaign/           what drives a night: start and stop, camera, FMDT, checks, status
  review/            what reads a recorded night: segments, frames, replay, ground truth
  catalog/           MeteorLink Catalog: descriptions, index, read-only HTTP
  machine/           the computer itself: audio, Bluetooth, network, sounds
static/              the page: index.html, ui/ (styles, icons, settings), app/ (its script: ES modules, see static/app/README.md)
system/              the systemd unit, the polkit rules, meteorlink-timesource (the root program of the time source)
scripts/             start_dashboard.sh
dev/                 local demo server, static checks, snapshot of the answers, regression bench, tests
docs/                formats of the compressed segments and of the FMDT logs, the catalog
```

A module imports with its full name (`from meteorlink.campaign.night import current_night`). In each table a file
imports only the ones above it (checked by `python3 dev/check_names.py`, which also reports an import cycle);
`review/` imports only itself and `core.py` (also checked): it reads recorded nights and works without the rest.
What it needs from the application (where the nights are, which one is being written, what a demo night is) comes
through `review/host.py`; MeteorLink Campaign gives its answers in `campaign/reviewhost.py`, installed by
`campaign.py`.

`meteorlink/`

| file | what |
|---|---|
| `core.py` | shared state (`CFG`, state folder) and small helpers |
| `roles.py` | operators and observers, login, people connected |
| `web.py` | HTTP: who sends a request, the table of routes, the answers |

`meteorlink/campaign/`

| file | what |
|---|---|
| `acqlog.py`, `procs.py` | reading of `acquisition.log`; processes of the night (`/proc`) and tmux session |
| `runnight.py` | what `run_night.sh` and the acquisition program accept (defaults, variables, emulator, codecs) |
| `disks.py` | external disks and night folders |
| `checks.py` | clock, GPS, camera on USB, pre-flight list |
| `night.py` | state of the current night |
| `camera.py` | camera configuration, `.pfs` files and black level, preview |
| `options.py` | check of the options typed by hand in Start |
| `fmdt.py` | FMDT settings and presets, live wrapper, pause, runs |
| `demo.py`, `demomode.py` | demo videos, and how the camera emulator plays them |
| `live.py` | the frames being acquired: latest image, pixels at 0, black level, compression estimate |
| `reviewhost.py` | what the campaign answers to `review/` (nights on the disks, running night) |
| `launch.py` | start and stop of a night, end time, defaults of the Start form |
| `logs.py` | Logs tab |
| `status.py` | everything `/api/status` returns: machine load, paths, alerts |

`meteorlink/review/`

| file | what |
|---|---|
| `segz.py` | compressed segments: reader, writer, command line (standard library only) |
| `logz.py` | per-frame logs of FMDT in one compressed file: reader, writer, command line |
| `replay.py` | index of a night, frames, detections |
| `groundtruth.py` | store of the labels, undo and redo, backups |
| `frames.py` | pixel formats, display image, PNG, latest frame of a folder |
| `host.py` | what `review/` asks of the application that embeds it |
| `review.py` | replay of a night and ground truth over HTTP |
| `formats/` | one reader per recording format, same small interface (`segments.py`: the MeteorLink segments) |

`meteorlink/catalog/` (imports only itself, `review/` and `core.py`; never `campaign/` nor `machine/`)

| file | what |
|---|---|
| `model.py` | the description files: what they may hold, how they are checked |
| `index.py` | the index: descriptions plus what the readers find in the files |
| `web.py` | the routes of the site: GET and HEAD only, ids only, public datasets only |

`meteorlink/machine/`

| file | what |
|---|---|
| `machine.py` | Machine tab: audio, Bluetooth, network, file indexer |
| `sounds.py` | the sounds of the page (the only file that needs numpy) |
