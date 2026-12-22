# A night with MeteorLink Campaign

MeteorLink Campaign is the dashboard of the night. It runs on the machine with the camera(s) and serves one web page
from which an observer starts, watches and stops the whole-night acquisition (a camera, through its driver of
`drivers/` → raw segments on a disk + real-time detection by [FMDT](https://github.com/alsoc/fmdt)), then replays and labels what was
recorded. The page needs no external resource: it works on the Wi-Fi of the machine, without Internet.

![The field machine: a night runner per camera starts the camera driver, FMDT and the time log; Campaign starts and watches the runners; the Catalog publishes copies of the nights](../../assets/diagrams/overview.svg){ width="100%" }

To install it, see [Installation](../install.md); for the cameras and programs it drives,
[Cameras and dependencies](../cameras.md). New words are in the [Glossary](../glossary.md).

## Open the page

On the field machine the dashboard is a systemd **user** service, started at boot:

```bash
install/install.sh --only dashboard-service   # once: writes and enables meteorlink-campaign.service
scripts/start_dashboard.sh             # restarts it (after an update); never stops a running night
scripts/start_dashboard.sh stop        # stops the dashboard only
scripts/start_dashboard.sh status      # or: journalctl --user -u meteorlink-campaign -f
```

Anywhere else, start it by hand: `python3 campaign.py serve`. One runs per user: a second one is refused, and names
the process of the first (stop the service first, `systemctl --user stop meteorlink-campaign`). Then open it from a browser:

| From | Address |
|---|---|
| a device on the Wi-Fi of the machine | `http://NAME.local/` (install steps `hostname`, `mdns`, `http-port`) or `http://10.42.0.1:8765/` (the address of the access point the installer proposes) |
| the remote desktop (RDP) of the machine | `http://localhost:8765/` |
| SSH only | `ssh -L 8765:localhost:8765 USER@NAME.local`, then `http://localhost:8765/` |

| Option of `campaign.py serve` | What | Default |
|---|---|---|
| `--port` | port of the page | `8765` |
| `--bind` | address listened on (`127.0.0.1`: the machine itself only) | `0.0.0.0` |
| `--config` | the folders of the nights and the disks, chosen in **Machine → Disks and folders** | `~/.config/meteorlink/campaign.toml` |
| `--base` | one more folder of the nights, for this run only (written first by Start, never saved) | none |
| `--drivers-dir` | the camera drivers, one folder each with its `driver.toml` | `drivers/` of MeteorLink |
| `--fmdt-bin` | the FMDT program | `../fmdt/build/bin/fmdt-detect-opt-no-fail`, next to the folder of MeteorLink |
| `--preview-root` | where the camera preview writes | `/dev/shm/meteor_preview` |
| `--demo-playlists` | a folder of playlists of the demo cameras (driver `demo`); those of `~/.config/meteorlink/drivers/demo/` are read too | the folder named by the environment variable `METEORLINK_DEMO_DIR` when it is set, else `drivers/demo/playlists` |
| `-v` | one line per request | off |

Everybody who opens the page is an **observer** (read only). With an operator password defined
(`python3 campaign.py set-operator-password`, on the machine), one becomes **operator** from the role button of
the header. Without a password everybody can do everything (open mode). See [Several people at once](../multi-user.md).

### After a reboot

- Back by themselves: the dashboard, gpsd, chrony, the USB memory setting. Wait for the GPS fix and the clock sync.
- A night that was running comes back only if it was started with **Restart acquisition automatically after
  reboot** (Start, section 5): the night runner starts again at boot, in the same night folder (a new launch). It
  waits for the disk of the night to be mounted (up to 15 min: the dashboard mounts it when it starts), then for the
  camera to be seen by its driver (up to 5 min), then for the clock (up to 10 min), and goes on until the planned end;
  Monitor says what it waits for. If the disk or the camera does not come, the night stops with an error in the
  notification centre. Without the option the night ends, with an error in the notification centre: start it again
  from Start.
- An external disk is mounted by GNOME only when a desktop session is open. The dashboard mounts the known disks
  marked *automatic* at start and whenever they are plugged in (**Machine → Disks and folders**); without a desktop
  session this needs the polkit rule of the install step `polkit-disks`.

!!! info "The night does not depend on the page"
    A start writes the plan of the night of a camera (`~/.local/state/meteorlink/nights/<runner>/plan.json`, the
    runner being named after the camera: `east`, `geminids-west`) and starts its **night runner** (`nightrun.py`) in
    its own systemd user unit, `meteorlink-night@<runner>.service` (the template `meteorlink-night@.service` is
    written by Campaign). **One runner per camera**: several cameras record at the same time, each in its folder of
    the night, and each can be stopped alone. A runner starts the camera driver, FMDT, the time log (the clock every minute, the GPS) and the clock
    records, restarts FMDT when it ends, and writes what it does in `nights/<runner>/run.json` and in
    `acquisition/night_runner.log` of the folder of its camera. Closing the browser, restarting or a crash of
    the dashboard, or losing the RDP / SSH link does not stop it: the dashboard only reads `run.json`. A crash of the
    runner itself is restarted by systemd and the night goes on in the same folder. Linger keeps the services of the
    user alive when every RDP or SSH session is closed (the pre-flight checks warn if it is off). Their console:
    `journalctl --user -u 'meteorlink-night@*' -f`. The unit of before (`meteorlink-night.service`, one camera) is
    disabled at the first start of a runner.

![The cycle of a night: Start, the pre-flight checks and the plan start a night runner, which goes from starting to running, stopping and finished, or to refused, failed or interrupted](../../assets/diagrams/night-cycle.svg){ width="100%" }

The state of a night is the one its runner writes: *starting*, *running*, *stopping*, then *finished* (its end, or
stopped), *refused* (a check or the driver refused to start: nothing recorded), *failed* (the driver stopped while
recording, or the machine restarted and the night was not to be resumed) or *interrupted* (a shutdown: resumed at
the next start when the night is to be resumed).

## The page

| Tab | Address | For |
|---|---|---|
| **Monitor** | `#monitor` | the night as it runs: rates, losses, disk, FMDT, clips, clock, GPS, machine load |
| **Start** | `#start` | the settings of a night, and the button that starts it |
| **Machine** | `#machine` | pre-flight checks, disks and folders, clock source, audio, Bluetooth, sounds, file indexer, network, remote desktop, configuration |
| **Camera / Replay** | `#camera` | the camera preview, the replay of a night, the labelling of the ground truth |
| **Logs** | `#logs` | the raw logs of the acquisition, of the night runner and of FMDT |

The header shows the state of the night (**RUNNING ×2**: two cameras record), the UTC time of the machine with the
local time, **Stop night** while a night runs (**Stop nights…** when several cameras record), the notifications (🔔), the people connected, the role button, the settings (⚙) and full screen.

- A button that cannot act now is disabled; its tooltip says why.
- Every action answers with a notification at the top right; errors stay 20 s. Alerts and their history are in
  the notification center (🔔).
- Confirmations are dialogs inside the page; ++esc++ cancels.
- If the dashboard stops answering, an **OFFLINE** badge appears, actions are disabled and the last data stay on
  screen. It recovers by itself; a running night is not affected.
- The **?** button of the header hides or shows the short introduction at the top of every tab.
- **Settings** (⚙): theme *Outdoor* (nearly black, for the site) or *Indoor*, interface size, and in the Outdoor
  theme the brightness and the **red light** (on by default); and which sounds this browser and the machine play.
  All are kept in the browser.

## Before the night

### Check the machine

Open **Machine → Pre-flight checks** (they also run when Start is clicked): the folders of the nights and the hours
they hold at the data rate of the camera, data already in the night folder, chrony and GPS fix (warnings only for a
simulated camera), the camera through the checks of its driver, the camera free, FMDT, the night runner (systemd,
linger). The other blocks of the tab:

| Block | What |
|---|---|
| Disks and folders | where the nights are recorded and read, and the external disks; see below |
| Chrony | the one time source the clock follows: **GPS** (in the field) or **Internet** servers (those of Ubuntu, or up to 8 of your own); a change restarts chrony and is refused during a night. It needs the install step `timesource`. What a night keeps of the clock: [the time log](../night-layout.md#the-time-log) |
| Audio output, Bluetooth | the speaker of the machine; search and pair a Bluetooth speaker |
| Sounds | the mixer: one sound per event (meteor, error, warning, reminder), played by the machine and/or by this browser |
| File indexer | GNOME localsearch: costly, keep it off during a night |
| Network | every interface (Ethernet, Wi-Fi, a phone by USB) and its role (serves a network or is a client of one), its address and link, the devices it serves, which one brings Internet, which one this page comes through, where the name of the machine (`NAME.local`) answers. **Change…** sets the role of an Ethernet port (serves a network: DHCP and Internet shared; or client: DHCP or a fixed address) or of the Wi-Fi (access point: name, passphrase, channel, width; or client of a network seen or typed, the known networks with their priority). Every change is **undone by itself after 2 minutes** unless it is kept from the page (NetworkManager does it, even if Campaign stops); the way back in chosen at the installation (step `net-roles`) is never changed. The changes need the install step `polkit-net`. While the machine is the access point its card does not look around: type the name of the network to join. The access point and a client connection at once are not offered: a known network in reach wins, the access point comes back when none is. **Where Internet comes from**: the sources in order (Ethernet ports, the Wi-Fi as client, a phone shared by USB); the first one connected is used, the next ones take over in that order; an alert when Internet is lost, and for 10 minutes when a source further in the list takes over. |
| Remote desktop | read only: how the machine is reached; what needs rights is shown as a command to type. The Wi-Fi in detail (its settings, the devices connected) is under **Details**, on the line of the Wi-Fi in Network |
| Configuration | the settings of the machine, checked read only |

### Disks and folders

The nights can be recorded on an internal or an external disk. The folders and the disks are chosen in
**Machine → Disks and folders** and kept in `~/.config/meteorlink/campaign.toml` (`--config`), so they are the same at the next start.

- **Folders of the nights.** Each one holds night folders (`<folder>/<night>/<camera>`, a night being named after the
  date of its evening, `2026-12-13`, and holding a folder per camera, named after it: [The folder of a
  night](../night-layout.md)). Replay reads them all; Start records
  in the one marked ★ unless another one is chosen in its list, and only in those ticked *write*. **Add a folder…**
  opens a folder browser (the home folder, each external disk, the whole machine), where a new folder can also be
  made. A folder on an external disk is kept as the UUID of the disk plus the path inside it: it is found again
  wherever the disk is mounted next time (another label, a second disk of the same name). Taking a folder out of
  the list deletes nothing; it is refused while the night records in it. A folder on the disk of the system is
  accepted as any other (the check says *internal disk, shared with the system*); a folder whose own disk is not
  mounted is refused, so that a night never fills the disk of the system by mistake.
- **Time zone of the site.** The nights are named after the date of their evening, local time of the site: until
  08:00 a night is still the one of the evening before. It is chosen in a list of the time zones, each with its
  offset, filtered by what is typed, then **Save**; the note says the zone used and the name tonight's night would
  take. Only the name of the folder follows the local time: every time recorded in it is in UTC, the names of the files
  included. *(this machine)*, the first line: the time zone of the machine. It is kept in
  `campaign.toml` (`site_time_zone`); the clock and the time zone of the system are not changed.
- **External disks.** The disks plugged in (USB, Thunderbolt...: removable or hot-plugged; never an internal one),
  and the known ones that are not. **Mount** / **Unmount** (before unplugging; refused while the night records on
  it); *automatic*: mounted at start and whenever it is plugged in. A disk unmounted from the page is not mounted
  again until it is unplugged. A disk is known by the UUID of its file system, not by its label; **Forget** takes a
  known disk that is not plugged in out of the list.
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

**Camera / Replay → Source: Camera preview** shows a camera for focusing and framing, without recording a night: a
short acquisition into RAM (the `preview` command of its driver), nothing kept, that stops by itself after the
minutes chosen (10 by default, 30 at most).

- **A preview per camera, several at once.** The **Camera ▾** menu of the toolbar, next to **Image ▾**, lists the
  cameras with what each one does (recording a night, preview, idle) and whether it is simulated; the one chosen is
  the camera of the **Camera settings** panel, and its image is the one shown.
- **The commands are in the playback bar**, in the place of Play: **▶ Start preview**, **■ Stop preview**,
  **■ Stop all** (when two or more run), and how many minutes a preview lasts. Like the playback bar of a night, its
  grip ⠿ moves it above the image or back under it.
- **A camera that records a night has no preview**: watch it in **Source: Current night**, with **● Live**. Starting
  the night of a camera stops its preview only.
- **The Camera settings panel** shows the settings of the driver of the camera chosen, with the values of Start for
  that camera. **↻ Restart the preview** opens the camera again with them. **Apply & read back** writes them into
  the camera (the `configure` command of the driver) and shows the values it took. **↺ Reset** puts them back to
  their defaults and applies them (a webcam also gets its factory controls back). The panel docks at the left, under
  or at the right of the image (◧ ⬓ ◨).
- **A driver that keeps its settings in a file of its own** (a `.pfs` for a Basler camera): **Apply & save** also
  saves the configuration the camera took in a new file, in `~/.config/meteorlink/drivers/<driver>/`. The field of
  that file (**Camera file (.pfs)**) then lists it, with the files of the driver, here and in Start; any path can
  still be typed.

**Camera preset** (same panel, and in each tab of Start): a named set of settings of a driver, saved on this machine
in `~/.config/meteorlink/camera_presets/<driver>/`, for every driver (a Basler camera, a webcam, a demo camera). Choose
one: its values fill the fields (a setting it does not hold takes its default). **Save the preset** saves the fields
as they are under the name typed (a preset of that name is overwritten after a question); **Delete** removes the
one chosen. The list shows the preset whose values are those of the fields, and none as soon as a field differs.
For a Basler camera, a `.pfs` (Apply & save) is the configuration written into the camera; a camera preset is the
fields of the page, the `.pfs` among them.

**Name of this camera** (same panel): a name of your own for the camera chosen, on this machine (East, Zenith, Roof
webcam…), saved in `~/.config/meteorlink/camera_names.json`. It is shown in the camera lists and in Monitor and written
in the night (`config/camera.json`). It names the folder of the camera in each night (`<night>/<name>/`): give it
before the first night of the camera, so that all its nights use the same folder. Unique on the machine (case
ignored); letters, digits, space `_ . -`, 40 at most. Empty: the camera's own name (a demo camera of a playlist, the
user-defined name of a Basler camera, set in pylon Viewer), else a name made of its model and serial number.

### Set the night: the Start tab

The form has five sections. Sections 3 and 4 are inside a bar of tabs, **a tab per camera** to start (see
[Several cameras](#several-cameras)); the other sections are common to all the cameras.

| Section | Fields |
|---|---|
| 1 Destination | night folder (`YYYY-MM-DD`, the date of its evening), or a custom output folder (one camera); the line above the Start button gives the folder of each camera; **Keep free on the disk**, shared by the cameras that write on it. The folder of the nights is chosen per camera, in section 3 |
| 2 Duration | **Stop at**, in UTC or in local time, chosen beside (default: the next morning, 05:45 UTC), or a duration in minutes. A duration typed takes the place of the stop time, whose field is greyed. The note gives when the night stops, in UTC and in local time; both empty, the night runs until it is stopped |
| 3 Camera | the camera (every camera a driver of `drivers/` sees: for Basler, the cameras pylon lists, by their serial number, then the pylon camera emulator for a try without a camera; **Look again** asks them again), its **Name** (the name of its folder in the night, as in Camera / Replay), a **camera preset**, the settings of its driver, its **folder of the nights**, the compression and its measure, the segment length, the RAM frame pool, the black level calibration |
| 4 Detection | the FMDT preset (**See / edit** shows all of it), or **No detection** |
| 5 Options | **Time log** (the clock of the machine every minute in `time/chrony_<launch>.csv`, whatever the time source, and the GPS when there is one), **Restart acquisition automatically after reboot**, and the closed **Advanced settings** box (start even if the clock is not synchronized) |

**Camera and its settings.** The list holds the cameras the drivers see now, as `driver:camera`
([Cameras and dependencies](../cameras.md)); a simulated camera (the demo videos, the pylon emulator) is marked
*SIMULATED*: it records a night like a camera, without a sky. The fields under it come from the manifest of its
driver (`driver.toml`: for a Basler, the `.pfs`, the pixel format, the frame rate, the exposure, the gain, the gamma
and the black level); a field left empty keeps the default shown in grey, and a range is the one the camera
itself gives. The values are kept in the browser, **per camera**: a black level or a camera file does not go to
another camera of the same driver. Camera / Replay shows the same values for the same camera. The line under them gives the raw data rate of these
settings (from the manifest), how many hours the chosen folder holds and how much the night needs until its stop
time.

**Compression.** `none` writes `seg_*.bin`; `zstd` or `lz4` ask the driver to write lossless `seg_*.binz`
([format](../../segment-format.md)); the list holds the codecs the driver can write, and starts on `zstd` when the
driver has it and no choice was made in this browser. **Measure the compression** reads
the frames of the camera of the tab and reports the ratio, the GB per hour, the hours the disk would hold and the
speed of this machine; nothing is written, and the result stays in the tab of that camera. The frames: those of its night when it records (the camera is not
disturbed), else of its preview when it runs (with the settings of that preview), else of a preview of about 20 s
opened for the measure with the settings of the tab, then closed. That last one asks first when the camera is real, or
when other cameras record or are previewed (the preview and the measure may slow them down).

**Segment length, RAM frame pool** (under the compression) and **Keep free on the disk** (section 1); empty: the
driver's, kept from one night to the next. The segment length is the time of one raw file (120 s; 10 to 3600). Below the free space to keep
(20 GB) the driver stops writing segments, FMDT goes on. The RAM frame pool holds the frames while the disk is slow
for a moment (Basler: 4096 MB, about 50 s at 311 GB/h); the note says how many seconds it holds and how much of the
memory of the machine it takes: on a small machine (a Raspberry Pi) take less. Start refuses a pool above 80 % of the
memory or that leaves less than 1.5 GB to the rest, the driver's included.

**A camera on USB 2** (a Basler camera on a USB 2 port, or a USB 3 camera that came back at USB 2 speed after a bad
contact) cannot carry its frames: Start refuses it, even forced, and the notification center shows an error that
says to plug it into a USB 3 port (blue inside), on a USB 3 cable. During a night, the same error for its camera:
frames may be lost.

**Black level** (a driver with a `black_level` setting: Basler). At 0 the camera cuts the dark half of the sky noise.
Start a camera preview and raise the value until the Monitor tile *Pixels at 0* reads 0 %; aim for 5 to 8 times the
noise. **Calibrate the black level** finds it by itself, in the dark only (night sky or cap on), in about 30 s, and
writes it in the setting. -1: the value of the `.pfs`. The original `.pfs` is never changed. One calibration is
kept per camera: the note next to the button says whether the level of the field is the calibrated one, and the
confirmation of Start warns when a real camera starts with another one.

**FMDT presets.** A preset is a file that holds every setting of FMDT for a camera and a lens: the 4 detection
settings (`--ccl-hyst-lo`, `--ccl-hyst-hi`, `--knn-d`, `--trk-ddev`), the other numeric ones (`--trk-angle`,
`--mrp-s-min`, ...), any other option of `fmdt-detect`, the frames kept around a meteor in its clip, the conversion
to 8 bits (shift, black level: `auto` or a value) and the noise margin of the automatic black level. Its name says
what it is for, e.g. `fmdt_sen_acA1920-40um_lens_12_5mm_1_4f` (sensor, lens). The list offers first the presets
made for the model of the camera. Those shipped with MeteorLink are in `presets/fmdt/`; **See / edit** shows every
value of the one chosen and saves the values changed as a preset of yours, in `~/.config/meteorlink/fmdt_presets/`
(a shipped preset keeps its values: save it under another name). The other options are checked while typing against
the `--help` of FMDT: an unknown option, a missing value, or one the night sets itself (input, output, logs) refuses
the save. The preset used is copied into the night (`config/fmdt_preset.json`). A camera whose driver cannot feed
FMDT (`fmdt = false` in its manifest) records without detection: Start says so, and a warning stays in the
notification centre during the night.

**Restart after reboot.** Ticked, a night interrupted by a reboot or a power cut starts again by itself at boot,
until its planned end (see [After a reboot](#after-a-reboot)).

<a id="several-cameras"></a>**Several cameras.** Each camera records its own night, in its folder
`<night>/<its name>/`, with its own runner. Above the sections Camera and Detection, a tab per camera to start, and
**+ Add a camera** last: it adds a tab with the first camera that is free (in no other tab, not recording). Each tab
holds the choices of its camera: the camera, the settings of its driver, its **folder of the nights** (two cameras
may record on two disks: each then has its own `<folder>/<night>/`), the compression, the segment length, the RAM
pool, the black level, the FMDT preset or **No detection**; **×** removes a tab. A camera in a tab cannot be chosen in
another one. A custom output folder is for one tab only. The tabs and their choices are kept in the browser. **Start** launches every tab at once, after the
pre-flight checks of each camera: the confirmation says once what is common to all (the disk, the GPS, the clock, the
stop time) and then each camera with its own checks and choices; each one then says whether it started. To add a
camera to the ones that record, start it alone later (a tab with it only): Start refuses only a camera that records
already, and names the tab that does. A camera preview or configuration is refused only on a camera that records.

Above the button, one line per camera of the tabs says what will start and in which folder: **REAL NIGHT** (a real
camera) or **SIMULATED NIGHT** (no real camera). The button says the same, and how many cameras: **▶ Start the
REAL night (2 cameras)**. Clicking it runs the pre-flight checks; the confirmation lists the failed checks and
the warnings. Once started, the page goes to Monitor.

## During the night

### Monitor

Refreshed every 5 s (1, 2, 5 or 10 s: ⚙ → **Refresh every**, for all the tabs of this browser). When several cameras record (or recorded the last night), a row of buttons above the tiles
chooses the camera shown, with its state; everything below (tiles, charts, messages, summary, the blocks of the
night, the Logs tab) is about that camera. The free space of a disk is shared: its hours left count every camera
that writes on it. An alert says its camera when several are shown.

The state of the night, the time elapsed and the time left are in the header. The tiles, in three groups:

| Group | Tiles |
|---|---|
| Acquisition | camera frame rate; gaps, grab errors and pool overflows (total and last 5 min); disk write rate; RAM pool free; *Pixels at 0* (warning at 1 % or more) |
| Detection | FMDT (frames sent, dropped, restarts, sky background used as black, noise); meteors and their clips |
| Machine | free space and hours left, per disk; clock and GPS; CPU, RAM; the previews that run |

Below: charts of the last hours, acquisition messages, the final summary, and **Files & folders**.

**Files & folders** lists the paths in two parts. **This machine**: what does not depend on the acquisition (the
programs, the configuration, the state of the dashboard). **One acquisition**: what the night of one camera writes
and reads, chosen in a list of its own: the cameras **recording now**, **the last night**, and the acquisitions
**recorded before** (camera, night, state, size and disk). The choice does not change the camera Monitor shows. For
an acquisition that is over, what it holds none of (raw segments of a night recorded compressed, clips, runs) is
not listed.

Alerts (gaps, FMDT off or dropping frames, disk full before the planned end, clock not locked on the GPS, GPS without
fix, camera missing, memory short, ...) go to the notification center: the bell flashes and the alert shows a few
seconds. The load of the machine raises one when less than 2 GB of memory is available (an error under 1 GB), when
memory is under pressure (pages read back from the swap, more than 100 a second for 30 s, or programs stalled
by the kernel for memory), when the CPU stays above 90 % for a minute, or above 90 °C.

**When the night stops by itself.** If the camera driver fails (camera unplugged, program crash, disk error), the
night runner stops the night, without starting it again: **THE NIGHT STOPPED** is raised as an error in the
notification centre, with what the driver said, and its sound repeats until someone acknowledges it (opening the
bell, or the button of the mixer). Not acknowledged, it is raised again when Campaign starts again; acknowledged, it
stays as a warning until the next night. FMDT is restarted when it ends; when it ends after less than a minute five
times in a row (a crash loop), the runner gives it up (the same error) and the raw recording goes on:
**↻ Try FMDT again** in Monitor tries again.

While a night runs, Monitor also offers:

| Block | What |
|---|---|
| End of the night | moves the stop time, **earlier or later** (typed in UTC or local time), as many times as needed while the night runs; *Back to the planned end* undoes it. The page warns when the disk would be full before |
| FMDT detection settings · live | the 4 preset settings and other FMDT options, **Take the values of** fills them from a preset; **Apply now**: FMDT alone restarts with them (about 3 s not analysed); the raw recording goes on. **Stop FMDT** ends FMDT cleanly (its tracks are written), or starts it again |
| Meteor clips | the clips of the night; a click opens the player |

**Stop night** (header) ends the night cleanly: the driver closes its segments, FMDT writes its tracks and the summary
appears in Monitor. When several cameras record, **Stop nights…** asks which ones (the one shown in Monitor is
ticked), or all of them; the others go on. While it stops, the button becomes **■ Stopping… (force)**; clicking it offers to **force the stop**: the camera driver is killed at once (the
segment being written may be cut). A driver that has not ended 4 min after the stop is killed by the night runner
anyway. The end of the night works in the same way: the runner stops the driver cleanly at the time set.

**Clip player.** Loop, speed ×0.1 to ×1, previous / next clip, full screen, download of the original file. FMDT writes
H.264 4:4:4, which browsers cannot play: the dashboard converts each clip once for the browser; the original is not
changed. Keys: [shortcuts](../shortcuts.md#meteor-clip-player).

**Sounds.** The machine and the browser can play a sound for each new meteor clip and for errors: tick them in ⚙ →
Sounds (or Machine → Sounds). A browser plays sound only after a click or a key on the page: click once after
opening it.

### Logs

`acquisition.log`, the log of the night runner (`night_runner.log`), the log of the preview, and for FMDT (the run is chosen, the newest
by default) the console as in a terminal, stderr alone (the progress line) or stdout alone (`tracks.txt`). The preview log is the one of the camera chosen in Camera / Replay. With
*live* ticked, the FMDT views are refreshed every second and the others at the period chosen in ⚙.

**systemd services**, above the text, gives the state of what the campaign relies on: the dashboard, the night runner
of each camera, gpsd, chrony and NetworkManager: running or not, since when, restarted how many times, started at boot
or not. A night that is over is *inactive*, which is normal; *failed* is not. The command that reads the journal of a
unit shows when the mouse is on its name.

## After the night: replay and labelling

### Replay

**Camera / Replay** shows any recording frame by frame. The **Source** list holds the running night ("Current
night", which grows live), the recorded nights, the simulated nights (recorded by the demo camera or the emulator),
and the camera preview.

- **Timeline**: click or drag to move; wheel or ++arrow-up++ / ++arrow-down++ to zoom; double-click or ++d++ for the
  whole night. Its lanes: the detections of FMDT (orange: meteors), the ground truth, and, with *Stars & noise*
  (Draw ▾), the other tracks of FMDT.
- **Transport**: play / pause, one step back or forward (1 frame at ×1, 2 at ×2, 10 at ×10; ++shift++: 25 steps),
  previous / next meteor, speed ×0.25 to ×10, **● Live** to follow the newest frame of a running night.
- **Refresh**: how often a new image is shown, from *native* (every frame of the camera) to one every 5 s; a
  running night followed live starts at 1 s (each image is made by the machine that records), the playback of a
  night at native. The number beside it is the rate the page really shows: it turns into a warning when the rate
  asked is not held, and a click on it says where the time goes, step by step (the machine: read, image,
  compression; the network: latency, download; this page: decompression, drawing).
- **Image ▾**: resolution (1/1, 1/2, 1/4), gain, curve and levels, for display only; **Transfer compress**: how the
  image travels from the machine, as a PNG (*none*) or packed (*deflate*, *zstd*): the same image in fewer bytes,
  which matters on Wi-Fi. *zstd (wasm)* is chosen when the browser can.
- **Draw ▾**: what is drawn over the image, by type of object, with its opacity: a slider per type (0 %: hidden),
  one for the object selected, and **Global opacity**, which sets them all (5 % at least); the marker (line or
  box), the size of the text, the names; **Hide false positives** takes them out of the timeline and of the
  previous / next keys. ++h++ hides every drawing.
- **Objects on this timeline**: the list of the detections and labels, with **Show ▾**, **Columns ▾** and **Stats ▾**
  (precision, recall, number of objects of each kind). The panels can be dragged to the left or the right of the
  image.

Every key and mouse gesture: [Keyboard shortcuts](../shortcuts.md), or the key ++question++ in the page.

During a night, a meteor is placed on the timeline once its track is finished (from the per-frame logs of FMDT,
4 to 8 s after the meteor); before that it is outlined, from the time of its clip. When the run ends, `tracks.txt`
is used. The positions of each track are kept in `trajectories.json` of the run; when that file is missing for a
finished run (a night copied without it), Replay builds it again from the packed per-frame logs
(`frame_logs.logz`).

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
| tie FMDT tracks to a label | **Link tracks** (++k++), click the markers that are this same object, ++q++ to finish |
| delete, unselect | **Delete label** (++del++); ++q++ or ++esc++ |
| undo, redo | ++ctrl+z++, ++ctrl+shift+z++: the last 10 changes made in this page |

Each label gets a short name that follows the time (`G1`, `G2`, ...): it shifts when an earlier object is added or
deleted. The fixed reference is the `id` shown on hover.

**How detections and labels are paired** (the statistics, the colours of the list). One to one, the closest pair
first, so that two objects seen at once (two meteors, a meteor and a plane) stay apart. A label made from a
detection stays tied to it; otherwise both must overlap in time (5 frames of margin) and be less than 100 px apart
at the same frames. Tracks linked by hand (**Link tracks**) always win over this pairing, and the pieces of one
meteor that FMDT cut count as one true positive. `fmdt-check` does its own matching and ignores the links.

With an operator password defined, only operators change labels, and each change is signed with the operator's
name. Every change is written at once, with its history, so several people can label the same night:
see [Several people at once](../multi-user.md).

| Source | File |
|---|---|
| a night | `<night>/<camera>/ground_truth/ground_truth.json` and `ground_truth.history.jsonl` beside it; a copy in `~/.local/state/meteorlink/ground_truth/` |

Other buttons of the Ground truth panel:

- **⤓ fmdt-check file**: the labels as a `--gt-path` file of `fmdt-check` / `fmdt-visu` (`meteor` and `star` are
  kept; every other class is written as `noise`).
- **Proposal…**: compares a file of labels made elsewhere (the export of the labels made under *Mine* in the Catalog, or another
  ground truth) with this night. Each object is listed as new or changed, then **Accept**ed or **Refuse**d one by
  one, or all those left at once; a proposal never removes a label and never writes by itself.
- **Video…**: an MP4 of the object selected (or of the frames shown), the whole image or around the object, as
  displayed, with or without the labels, the FMDT tracks and the UTC time, at the speed of the night or slowed
  down (×½, ×¼); at most a minute. To look at, not to measure.

Where the files of a night are: [The folder of a night](../night-layout.md). The compressed segments, and how to make
them after a night with `tools/segz.py compress`: [Raw segments](../../segment-format.md) and
[Command line tools](../python.md#command-line-tools).

## Without a camera

Everything can be tried without a camera and without a sky.

- **The demo camera** (driver `demo`): videos listed in a playlist, played as a camera gives its frames, through the
  whole chain (raw segments, FMDT, clips) into the folder of the night chosen, like any night; the night is marked
  *simulated*, and its ground truth is its own. Choose it in the camera list of Start. One playlist file may hold
  several cameras (`[[camera]]`, each its name and its videos, which may be anywhere: a list of files, or a
  `folder` whose videos are played sorted by name, with an optional `pattern`); the files are read in
  `drivers/demo/` of the configuration folder (`~/.config/meteorlink/drivers/demo/`), in `drivers/demo/playlists/` of MeteorLink when it exists (or `--demo-playlists`). Example:
  `drivers/demo/example-playlist.toml`. See [Cameras and dependencies](../cameras.md).
- **Pylon camera emulator** (driver `basler`, built with pylon): a test pattern instead of the real camera, listed as
  a simulated camera.
- **The page without the machine**: `dev/run.sh` serves the real page with simulated data, for development; a *demo*
  badge then shows in the header. See [Tests and local demos](../../dev/testing.md#local-demos).

## The API

The page talks to the dashboard in JSON over HTTP. Every `GET` only reads and is open to everyone; every `POST` is
for operators (403 `{"need": "operator"}` to an observer), except logging in and out and `/api/start/check`.
Every route, with its parameters: [The HTTP API of Campaign](../../dev/api.md).
