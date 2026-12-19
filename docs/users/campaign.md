# MeteorLink Campaign

MeteorLink Campaign is the dashboard of the night. It runs on the machine at the telescope and serves one web page
from which an observer starts, watches and stops the whole-night acquisition (`drivers/basler/run_night.sh`: Basler
camera → raw segments on the external disk + real-time detection by FMDT), then replays and labels what was
recorded. The page needs no external resource: it works on the Wi-Fi of the machine, without Internet.

To install it, see [Installation](install.md); for the cameras and programs it drives,
[Cameras and dependencies](cameras.md).

## Open the page

On the field machine the dashboard is a systemd **user** service, started at boot:

```bash
scripts/start_dashboard.sh install     # once: installs and enables meteorlink-campaign.service
scripts/start_dashboard.sh             # restarts it (after an update); never stops a running night
scripts/start_dashboard.sh stop        # stops the dashboard only
scripts/start_dashboard.sh status      # or: journalctl --user -u meteorlink-campaign -f
```

Anywhere else, start it by hand: `python3 campaign.py serve`. One runs per user: a second one is refused, and names
the process of the first (stop the service first, `systemctl --user stop meteorlink-campaign`). Then open it from a browser:

| From | Address |
|---|---|
| a device on the Wi-Fi of the machine | `http://NAME.local/` (install steps `hostname`, `mdns`, `http-port`) or `http://10.42.0.1:8765/` |
| the remote desktop (RDP) of the machine | `http://localhost:8765/` |
| SSH only | `ssh -L 8765:localhost:8765 USER@NAME.local`, then `http://localhost:8765/` |

| Option of `campaign.py serve` | What | Default |
|---|---|---|
| `--port` | port of the page | `8765` |
| `--bind` | address listened on (`127.0.0.1`: the machine itself only) | `0.0.0.0` |
| `--config` | the folders of the nights and the disks, chosen in **Machine → Disks and folders** | `~/.config/meteorlink/campaign.toml` |
| `--base` | one more folder of the nights, for this run only (written first by Start, never saved) | none |
| `--acq-dir` | folder of the acquisition program (`run_night.sh`, `basler_meteor_night`, the `.pfs` files) | `drivers/basler` of MeteorLink |
| `--fmdt-bin` | the FMDT program | `../fmdt/build/bin/fmdt-detect-opt-no-fail`, next to the folder of MeteorLink |
| `--preview-root` | where the camera preview writes | `/dev/shm/meteor_preview` |
| `--demo-videos` | the videos of the demo mode | `~/Videos/meteorlink-demo` |
| `-v` | one line per request | off |

Everybody who opens the page is an **observer** (read only). With an operator password defined
(`python3 campaign.py set-operator-password`, on the machine), one becomes **operator** from the role button of
the header. Without a password everybody can do everything (open mode). See [Several people at once](multi-user.md).

!!! note "Machines installed in 2026"
    On a machine installed by the first versions (2026), the older names stay: `meteor-dashboard.service`, `~/.local/state/meteor_dashboard`, the tmux server `geminids`. Nothing is renamed or moved.

### After a reboot

- Back by themselves: the dashboard, gpsd, chrony, the USB memory setting. Wait for the GPS fix and the clock sync.
- **Not** back: a night that was running. Start it again from Start: same night folder, new launch.
- An external disk is mounted by GNOME only when a desktop session is open. The dashboard mounts the known disks
  marked *automatic* at start and whenever they are plugged in (**Machine → Disks and folders**); without a desktop
  session this needs the polkit rule of the install step `polkit-disks`.

!!! info "The night does not depend on the page"
    `run_night.sh` runs in its own tmux server (`tmux -L meteorlink`, session `night`) and its own systemd scope, not
    as a child of the web server. Closing the browser, restarting the dashboard or losing the RDP / SSH link does
    not stop it. The dashboard keeps no state of its own: it finds the night by scanning the processes, so it also
    shows a night started by hand. The service stops only the web server (`KillMode=process`), and linger keeps
    the processes of the user alive when every RDP or SSH session is closed (the pre-flight checks warn if it is
    off). Console of the night: `tmux -L meteorlink attach -t night` (detach with ++ctrl+b++ then ++d++); its output is
    also in `~/.local/state/meteorlink/run_night_<UTC>.log`.

## The page

| Tab | Address | For |
|---|---|---|
| **Monitor** | `#monitor` | the night as it runs: rates, losses, disk, FMDT, clips, clock, GPS, machine load |
| **Start** | `#start` | the settings of a night, and the button that starts it |
| **Machine** | `#machine` | pre-flight checks, clock source, audio, Bluetooth, sounds, Wi-Fi, remote desktop, configuration |
| **Camera / Replay** | `#camera` | the camera preview, the replay of a night, the labelling of the ground truth |
| **Logs** | `#logs` | the raw logs of the acquisition, of `run_night.sh` and of FMDT |

The header shows the state of the night, the UTC time of the machine with the local time, **Stop night** while a
night runs, the notifications (🔔), the people connected, the role button, the settings (⚙) and full screen.

- A button that cannot act now is disabled; its tooltip says why.
- Every action answers with a notification at the top right; errors stay 20 s. Alerts and their history are in
  the notification center (🔔).
- Confirmations are dialogs inside the page; ++esc++ cancels.
- If the dashboard stops answering, an **OFFLINE** badge appears, actions are disabled and the last data stay on
  screen. It recovers by itself; a running night is not affected.
- The **?** button of the header hides or shows the short introduction at the top of every tab.
- **Settings** (⚙): theme *Outdoor* (nearly black, for the site) or *Indoor*, interface size, and in the Outdoor
  theme the brightness and the **red light** (on by default). All are kept in the browser.

## Before the night

### Check the machine

Open **Machine → Pre-flight checks** (they also run when Start is clicked): the folders of the nights and the hours
they hold, data already in the night folder, chrony and GPS fix, camera on USB and free (Pylon Viewer not running), programs,
USB memory, tmux, linger. The other blocks of the tab:

| Block | What |
|---|---|
| Disks and folders | where the nights are recorded and read, and the external disks; see below |
| Chrony | the one time source the clock follows: **GPS** (in the field) or **Internet** servers; a change restarts chrony and is refused during a night |
| Audio output, Bluetooth | the speaker of the machine; search and pair a Bluetooth speaker |
| Sounds | the mixer: one sound per event (meteor, error, warning, reminder), played by the machine and/or by this browser |
| File indexer | GNOME localsearch: costly, keep it off during a night |
| Wi-Fi, Remote desktop | read only: how the machine is reached; what needs rights is shown as a command to type |
| Configuration | the settings of the machine, checked read only |

### Disks and folders

Nothing about the disks or the folders is written in the code: they are chosen in **Machine → Disks and folders**
and kept in `~/.config/meteorlink/campaign.toml` (`--config`), so they are the same at the next start.

- **Folders of the nights.** Each one holds night folders (`<folder>/<night>`, a night being named after the date of
  its evening: `2026-12-13`, [The folder of a night](night-layout.md)). Replay reads them all; Start records
  in the one marked ★ unless another one is chosen in its list, and only in those ticked *write*. **Add a folder…**
  opens a folder browser (the home folder, each external disk, the whole machine), where a new folder can also be
  made. A folder on an external disk is kept as the UUID of the disk plus the path inside it: it is found again
  wherever the disk is mounted next time (another label, a second disk of the same name). Taking a folder out of
  the list deletes nothing; it is refused while the night records in it.
- **Time zone of the site.** The nights are named after the date of their evening, local time of the site: until
  08:00 a night is still the one of the evening before. Empty: the time zone of the machine. It is kept in
  `campaign.toml` (`site_time_zone`); the clock and the time zone of the system are not changed.
- **External disks.** The disks plugged in (USB, Thunderbolt...: removable or hot-plugged; never an internal one),
  and the known ones that are not. **Mount** / **Unmount** (before unplugging; refused while the night records on
  it); *automatic*: mounted at start and whenever it is plugged in. A disk unmounted from the page is not mounted
  again until it is unplugged. A disk is known by the UUID of its file system, not by its label.
- Without a desktop session (at boot, over SSH) udisks needs the polkit rule of the install step `polkit-disks`,
  which lets the user of the dashboard mount any external disk.

```toml
# ~/.config/meteorlink/campaign.toml (written by the page; edit it by hand only while Campaign is stopped)
[[folders]]
disk = "5E2C-91A0"                # on this external disk (UUID); path is inside it ("" for its root)
path = "meteors/2026/cam1"
write = true                      # Start may record in it
default = true                    # the one Start offers first

[[folders]]
path = "/data/archive/nights"     # no disk: an absolute path
write = false                     # Replay only

[[disks]]
uuid = "5E2C-91A0"
label = "FIELD-SSD"               # as it was when added
automount = true
```

### Focus and frame: the camera preview

With no night running, **Camera / Replay → Source: Camera preview** shows the camera for focusing and framing: a
short acquisition into RAM, nothing kept, that stops by itself after the minutes chosen. A banner says whether it
is the REAL CAMERA or the emulator. The **Camera settings** panel next to it sets the `.pfs`, the camera options and
the black level; **Apply & read back** writes them into the camera and shows the values it took, and can save the
result as a new `.pfs`.

### Set the night: the Start tab

The form has five sections. The fields are prefilled with the defaults of `run_night.sh`, which stays the
reference: a setting is passed to the script only when it is changed.

| Section | Fields |
|---|---|
| 1 Destination | folder of the nights, night folder (`YYYY-MM-DD`, the date of its evening), or a custom output folder (the resulting paths are shown) |
| 2 Duration | stop time in UTC (`--until`, default: next day 05:45 UTC), or a duration in minutes |
| 3 Camera | `.pfs`, raw format, compression, black level, camera options (`CAM_OPTS`) |
| 4 Detection | the 4 FMDT preset settings, `FMDT_OPTS`, `FMDT_SHIFT`, `FMDT_BLACK`, `FMDT_EXTRA` |
| 5 Options | GPS log, demo night, and the closed **Advanced settings** box (extra `basler_meteor_night` arguments, `FORCE=1`, camera emulator, table of the `run_night.sh` defaults) |

**Raw format.** 12-bit `Mono12p` (about 311 GB/h, the default) or 8-bit `Mono8` (about 207 GB/h). The line under it
says how many hours the chosen folder holds and how much the night needs until its stop time. Demo and emulator nights
are always 8-bit; a `--pixel-format` in the camera options wins over the field.

**Compression.** `none` writes `seg_*.bin`; `zstd` or `lz4` ask the acquisition program to write lossless
`seg_*.binz` ([format](../segment-format.md)). The dashboard refuses a codec the acquisition program of the machine
was not built with. **Measure the compression** reads the frames of a running preview or night and reports the
ratio, the GB per hour, the hours the disk would hold and the speed of this machine; nothing is written.

**Black level.** At 0 the camera cuts the dark half of the sky noise. Start a camera preview and raise the value until
the Monitor tile *Pixels at 0* reads 0 %; aim for 5 to 8 times the noise. **Calibrate** finds it by itself, in the
dark only (night sky or cap on), in about 30 s. Empty: the value of the `.pfs`. The original `.pfs` is never changed.

**FMDT presets.** Four settings can be changed from the page (`--ccl-hyst-lo`, `--ccl-hyst-hi`, `--knn-d`,
`--trk-ddev`); there is one preset per camera, kept on the machine. "Save to preset" stores the values, "Reset preset"
follows `run_night.sh` again.

**Options typed by hand.** The free-text fields are checked while typing, against the options each program lists in
its `--help`:

- *errors* disable Start: an unknown option (FMDT would silently ignore it), a missing value, a preset setting, an
  option that `run_night.sh` sets itself or that has its own field;
- *warnings* are listed above the button and in the confirmation: an option given twice, a default FMDT option
  removed, a risky option (`--no-raw`, ...).

A banner always says what the button will start: **REAL NIGHT** (orange, real camera), **DEMO NIGHT** or
**TEST NIGHT** (blue, the camera is not used). Clicking it runs the pre-flight checks; the confirmation lists the
failed checks and the warnings.

## During the night

### Monitor

Refreshed every 5 s. Tiles: state, elapsed time and time left, camera fps, gaps, grab errors and pool overflows
(total and last 5 min), disk write rate, free space and hours left, *Pixels at 0* (warning at 1 % or more), FMDT (frames
sent, dropped, restarts, sky background used as black, noise), meteor clips, clock and GPS, machine load (CPU, RAM,
swap, temperature). Below: charts of the last hours, acquisition messages, the final summary, and **Files & folders**,
where the night writes and what it reads.

Alerts (gaps, FMDT off or dropping frames, disk full before the planned end, clock not locked on the GPS, GPS without
fix, camera missing, memory short, ...) go to the notification center: the bell flashes and the alert shows a few
seconds. The load of the machine raises one when less than 2 GB of memory is available (an error under 1 GB), when
it swaps (more than 200 pages a second), when the CPU stays above 90 % for a minute, or above 90 °C.

While a night runs, Monitor also offers:

| Block | What |
|---|---|
| End of the night | moves the stop time **earlier** (typed in UTC or local time); *Back to the planned end* undoes it |
| FMDT detection settings · live | the 4 preset settings and other FMDT options, **Apply now**: FMDT alone restarts with them (about 3 s not analysed); the raw recording goes on. **Stop FMDT** ends FMDT cleanly (its tracks are written), or starts it again |
| Meteor clips | the clips of the night; a click opens the player |

**Stop night** (header) ends the night cleanly: FMDT writes its tracks and the summary appears in Monitor. Pressed
again while stopping, it also stops the acquisition program directly.

**Clip player.** Loop, speed ×0.1 to ×1, previous / next clip, full screen, download of the original file. FMDT writes
H.264 4:4:4, which browsers cannot play: the dashboard converts each clip once for the browser; the original is not
changed. Keys: [shortcuts](shortcuts.md#meteor-clip-player).

**Sounds.** The machine and the browser can play a sound for each new meteor clip and for errors: tick them in ⚙ →
Sounds (or Machine → Sounds). A browser plays sound only after a click or a key on the page: click once after
opening it.

### Logs

`acquisition.log`, the console of `run_night.sh`, the log of the preview, and for FMDT (the run is chosen, the newest
by default) the console as in a terminal, stderr alone (the progress line) or stdout alone (`tracks.txt`). With
*live* ticked, the FMDT views are refreshed every second and the others every 5 s.

## After the night: replay and labelling

### Replay

**Camera / Replay** shows any recording frame by frame. The **Source** list holds the running night ("Current
night", which grows live), the recorded nights, the demo nights, the demo videos, and the camera preview.

- **Timeline**: click or drag to move; wheel or ++arrow-up++ / ++arrow-down++ to zoom; double-click or ++d++ for the
  whole night. Its lanes: the detections of FMDT (orange: meteors), the ground truth, and, with *Stars & noise*
  (Draw ▾), the other tracks of FMDT.
- **Transport**: play / pause, one step back or forward (1 frame at ×1, 2 at ×2, 10 at ×10; ++shift++: 25 steps),
  previous / next meteor, speed ×0.25 to ×10, **● Live** to follow the newest frame of a running night.
- **Image ▾**: resolution, gain, curve and levels, for display only. **Draw ▾**: what is drawn over the image and its
  opacity, by type of object. ++h++ hides every drawing.
- **Objects on this timeline**: the list of the detections and labels, with **Show ▾**, **Columns ▾** and **Stats ▾**
  (precision, recall, number of objects of each kind). The panels can be dragged to the left or the right of the
  image.

Every key and mouse gesture: [Keyboard shortcuts](shortcuts.md), or the key ++question++ in the page.

During a night, a meteor is placed on the timeline once its track is finished (from the per-frame logs of FMDT,
4 to 8 s after the meteor); before that it is outlined, from the time of its clip. When the run ends, `tracks.txt`
is used.

### Label the ground truth

The lane under the detections is the **ground truth**: labels made by a person. A label is a time window (first and last frame),
two points (where the object is on its first and on its last frame) and a class: `meteor`, `false positive`,
`plane`, `satellite`, `star`, `other`. Nothing written by FMDT is changed.

| To | Do |
|---|---|
| give a verdict on a detection | click its marker (timeline or image), then a class button, or ++1++ … ++6++; it takes the window and the points of the FMDT track |
| review every detection in turn | **Next to review** (++u++), with *auto-advance* to jump to the next one after each verdict |
| add an object FMDT missed | go to its first frame, **＋ Add object here** (++a++), click it in the image; go to its last frame, click it again |
| adjust a label | drag its ends in the ground truth lane (zoom in first); **Set here** (++"["++ / ++"]"++); **Point** (++s++ / ++e++) then a click in the image; or drag the square (start) and round (end) handles in the image |
| tie FMDT tracks to a label | **Link track** (++k++), click the markers that are this same object, ++q++ to finish |
| delete, unselect | **Delete label** (++del++); ++q++ or ++esc++ |
| undo, redo | ++ctrl+z++, ++ctrl+shift+z++: the last 10 changes made in this page |

Each label gets a short name that follows the time (`G1`, `G2`, ...; `G3.2` is `G3` at the second pass of a demo
loop): it shifts when an earlier object is added or deleted. The fixed reference is the `id` shown on hover.

**How detections and labels are paired** (the statistics, the colours of the list). One to one, the closest pair
first, so that two objects seen at once (two meteors, a meteor and a plane) stay apart. A label made from a
detection stays tied to it; otherwise both must overlap in time (5 frames of margin) and be less than 100 px apart
at the same frames. Tracks linked by hand (**Link track**) always win over this pairing, and the pieces of one
meteor that FMDT cut count as one true positive. `fmdt-check` does its own matching and ignores the links.

With an operator password defined, only operators change labels, and each change is signed with the operator's
name. Every change is written at once, with its history, so several people can label the same night:
see [Several people at once](multi-user.md).

| Source | File |
|---|---|
| a night | `<night>/ground_truth.json` and `ground_truth.history.jsonl`; a copy in `~/.local/state/meteorlink/ground_truth/` |
| the demo videos and the demo nights | `~/.local/state/meteorlink/ground_truth/demo_videos.json`: shared by every demo night |

Other buttons of the Ground truth panel:

- **⤓ fmdt-check file**: the labels as a `--gt-path` file of `fmdt-check` / `fmdt-visu` (`meteor` and `star` are
  kept; every other class is written as `noise`).
- **Proposal…**: compares a file of labels made elsewhere (the *My labels* export of the Catalog, or another
  ground truth) with this night. Each object is listed as new or changed, then **Accept**ed or **Refuse**d one by
  one; a proposal never removes a label and never writes by itself.
- **Video…**: an MP4 of the object selected (or of the frames shown), as displayed, at the speed of the night or
  slowed down; at most a minute. To look at, not to measure.

Where the files of a night are: [The folder of a night](night-layout.md). The compressed segments, and how to make
them after a night with `segz.py compress`: [Raw segments](../segment-format.md) and
[Command line tools](python.md#command-line-tools).

## The demo mode

Everything can be tried without a camera and without a sky.

- **Demo night** (Start, section 5): the demo videos are played in a loop at 25 fps through the camera emulator and
  the whole chain (raw segments, FMDT, clips) into `<disk>/dashboard_demo/<UTC>/`. 5 min by default, 30 min at most;
  the stop time is ignored. **Prepare demo night** extracts the frames once (about 300 MB); **Delete demo night data**
  removes what demo nights wrote (the demo folders only), never the labels. The demo videos come from an acA2040-55um
  (2048 × 1536, `Mono8`), not the campaign camera.
- **Demo videos** (Camera / Replay source): the original videos, with the **FMDT tuning** box: the 4 preset settings
  and **Analyze the videos with FMDT** (about 15 s, results kept per set of values).
- **Pylon camera emulator** (Start, Advanced settings): a test pattern instead of the real camera, for a test night.
  The dashboard also gives the serial of the emulator, else Pylon would open the real camera, listed first. The
  emulator does not take the `.pfs` of the real camera: make one in the Camera settings with the emulator ticked
  (options `--fps 25 --pixel-format Mono12`, saved as `emu_test`), choose it in Start, with a custom output folder
  and `FORCE=1` if needed.
- **The page without the machine**: `dev/run.sh` serves the real page with simulated data, for development; a *demo*
  badge then shows in the header. See [Tests and local demos](../dev/testing.md#local-demos).

## The API

The page talks to the dashboard in JSON over HTTP. Every `GET` only reads and is open to everyone; every `POST` is
for operators (403 `{"need": "operator"}` to an observer), except logging in and out and `/api/start/check`.

| Routes | What |
|---|---|
| `GET /api/status` | everything Monitor shows; also `presence`: `{"mode": "open"\|"roles", "count", "operators": [{"name", "since"}], "observers", "me": {"role", "name"}}`. It is the heartbeat of the page |
| `GET /api/defaults`, `/api/preflight?pixfmt=Mono12p&hours=11`, `/api/clock` | the defaults of Start, the pre-flight checks, the clock |
| `GET /api/log?which=acq\|console\|fmdt\|preview&n=300` | the Logs tab |
| `GET /api/frame.png?scale=2&gain=0&auto=1&stretch=linear`, `/api/clip?path=` | the latest frame, a meteor clip |
| `POST /api/start`, `/api/stop` (`{"escalate": true}`), `/api/start/check` | start (`"fifo"` runs a test next to another acquisition), stop, check the options typed by hand |
| `POST /api/configure`, `/api/preview/start`, `/api/preview/stop` | the camera settings, the camera preview |
| `POST /api/auth/login` (`{"password", "name"}`), `/api/auth/logout`, `/api/auth/password` | the roles: 403 wrong password, 409 name already used, 429 too many attempts; `"password": ""` removes it |
| `GET /api/machine/net` | Wi-Fi and remote desktop, read only, cached 5 s; `rows` are the lines of the page (`{key, name, level, value, detail, cmd}`) |
| `GET /api/gt?folder=<night>` or `?src=demo`, `/api/gt/export` | the ground truth, and as an `fmdt-check` file |
| `POST /api/gt/save` (`{"folder"\|"src", "entry": {id?, class, gbeg, gend, xbeg, ybeg, xend, yend, note}}`), `/api/gt/delete` (`{"id"}`), `/api/gt/undo` | change the ground truth; frames of the timeline |
| `POST /api/gt/proposal` (`{"folder", "file"}`) | compare a file of labels with a night: `{rows: [{status: new\|changed\|same, entry, id, num, changes, was}], missing, count, skipped, about}`; writes nothing |
| `GET /api/replay/video.mp4?folder=<night>&a=&b=` | a video of frames `a` to `b`, with the display settings; `&check=1`: what it would be, or why it cannot be made |

The code of each route: [meteorlink.campaign](../dev/modules/campaign.md).
