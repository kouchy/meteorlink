# The HTTP API of Campaign

The page of MeteorLink Campaign talks to `campaign.py serve` in JSON over HTTP. This page lists every route of
`meteorlink/web.py`; the routes of the Catalog are in [The HTTP API of the Catalog](catalog-api.md).

The API is the one the page uses: it has no version number and may change with the page. The code is the
reference: the table `Handler.GET` and the table `routes` of `do_POST` in `meteorlink/web.py`, and the three routes
of `roles.AUTH_POST`. It is the same on every machine Campaign runs on, x86-64 or ARM.

## Try it

```bash
curl -s http://localhost:8765/api/status | python3 -m json.tool | head -30
curl -s 'http://localhost:8765/api/log?which=console&n=20'
curl -s -X POST -H 'Content-Type: application/json' -d '{"options": "--trk-angle 12"}' \
     http://localhost:8765/api/start/check
```

Use the port given to `--port` (8765 unless changed). The first two only read. The third is one of the few `POST`
open to everyone: it checks FMDT options and changes nothing. To try a route that acts, use the local demo, which
answers the same routes with a simulated machine (`dev/run.sh`, see [Tests and local demos](testing.md)).

## Rules common to every route

- **`GET` reads and is open to everyone** who reaches the page (observers included). A few `GET` do some work to
  answer: `/api/clip` converts a clip once for the browser, `/api/replay/clip.mp4` and `/api/replay/video.mp4` make a video,
  `/api/black/measure` and `/api/compress/estimate` measure the frames being acquired,
  `/api/machine/net/scan?rescan=1` asks the Wi-Fi card to look around.
- **`POST` is for operators**, except the three routes of `roles.OPEN_POST`: `/api/auth/login`, `/api/auth/logout`
  and `/api/start/check`. Without an operator password (open mode) everybody is an operator. See
  [Several people at once](../users/multi-user.md).
- A `POST` carries a JSON object and is checked before its route runs, in the order of the picture below.
- An error is answered as `{"error": "..."}` with a status that fits; the page shows it. A refused action changes
  nothing.
- When several cameras record, `runner` (the id of the night runner of a camera, as `/api/status` gives it) says
  which one a route is about. Without it a `GET` takes the first camera that records; a `POST` is refused (400)
  when several cameras record, since it cannot know which one is meant.

Read the picture from top to bottom: each row is one check, and the box at its right is what a request that fails
it gets.

![What a POST goes through before its route: the content type, the Origin and the Host, the size and the JSON of the body, the role, then the table of the routes](../assets/diagrams/dev-campaign-post.svg){ width="100%" }

| Status | Means |
|---|---|
| 400 | a bad request: a missing or wrong parameter, bad JSON |
| 403 | refused: `{"error": "operator only", "need": "operator"}` to an observer, a request from another site, a wrong password |
| 404 | not there: an unknown route, a folder that is not a night, no acquisition running |
| 409 | not now: a night is running, a camera is busy, a change already waits |
| 413, 415 | a body over 25 MB; a body that is not `application/json` |
| 429 | too often: wrong passwords, two changes of the time source within 10 s |
| 500 | an exception, or a tool of the machine that failed (`udisksctl`, `pkexec`...) |
| 502 | NetworkManager does not answer, or a change of the network failed |
| 503 | busy: during a night too many requests decode images at once, or another video is being made. Also the login, when the password file cannot be read |

A browser keeps its connections open (HTTP/1.1). The server closes one after 60 s of silence, after a `POST`
refused before its body was read (415, the 403 of another site, 413), after an exception in a `GET`, and after a
request it served at a low priority during a night
([the gate](modules/machine.md#cores-the-acquisition-out-of-the-way-of-the-rest)).

## The page itself

| Route | What |
|---|---|
| `GET /`, `/index.html` | the page (`static/index.html`) |
| `GET /ui/...`, `/app/...` | the files of `static/ui` and `static/app`, known types only (`.css`, `.js`, `.svg`, `.json`, `.png`, `.wasm`); anything else is a 404 |

## The night

| Route | Parameters | What |
|---|---|---|
| `GET /api/status` | `every` | everything Monitor shows, and the heartbeat of the page: [below](#get-apistatus) |
| `GET /api/defaults` | | what the Start form begins with: the night, its end, the folders, the cameras and their drivers, the FMDT presets, the choices of the last night |
| `GET /api/cameras` | `fresh=1`: ask the drivers again | `cameras`, the cameras the drivers see; `drivers`, their manifests; `broken`, the drivers whose manifest cannot be read |
| `GET /api/preflight` | `camera` (`driver:id`), `settings` (JSON), `hours`, `folder`, `night`, `keep_gb`, `out`, `schedule=1` (a schedule is being made: what the folder of its first evening holds is a warning, not an error); for **Meteors only**: `keep=meteors`, `keep_margin_s`, `keep_buffer_min`, `segment_s`, `fmdt_preset`, `fmdt_off=1` (the room is then the one of the buffer and of the events, and a check **Keep: Meteors only** says whether the mode can be used); `codec`, `codec_speed` (the checks **Codec** say whether it can be used, and whether this machine is fast enough) | the pre-flight checks: `{"checks": [{"name", "level", "detail"}]}`, `level` being `ok`, `warn` or `error`. A check of a folder that already holds a recording also carries `appends`, its path. A bad `hours` or `settings` is ignored, not refused |
| `GET /api/clock` | | chrony: the source followed, the offset, the source chosen in Machine |
| `POST /api/start` | [below](#post-apistart) | start the night of one or several cameras |
| `POST /api/start/check` | `options` or `fmdt_live`; `more` | check FMDT options typed by hand: `{"issues": [...]}`. Changes nothing (open to observers) |
| `POST /api/stop` | `runner`, or `runners: [...]`, or `all: true`; `escalate` | stop a night; `escalate`: **Force the stop** of a night that is stopping. Answers `{"ok", "signalled", "runners"}`; 409 when no night runs |
| `POST /api/night/end` | `runner`; `until` or `reset: true` | move the end of a night, earlier or later (at least 30 s away, 48 h at most), or back to the planned end. `until` is UTC, written `2026-12-21T05:45:00` |
| `GET /api/ageing` | | the [ageing](modules/campaign.md#ageing-the-old-events-of-the-nights-that-asked-for-it): `{paused, total: {done, raw_bytes, bytes}, waiting, looking, t, clock, folders, raw, raw_bytes, todo: {events, age, room, bytes, gain}, first, left, left_count, took_s, work}`. `total`: what Campaign did since ever on this machine; `waiting`: why there is no newer look, else null (before the first look there is little else); `looking`: since when a look goes on, else null; `clock`: why no event may be said old, else null; `first`: the first 50 events to encode (`folder`, `event`, `why`, `days`, `bytes`, `gain`, `quality`); `left`: the folders left alone, with why; `work`: the last turn of the program (`since`, `until`, `busy`, `folder`, `done`, `failed`, `kept` (left raw: their videos make no room), `raw_bytes`, `bytes`, `last_failure`, `ended`: why it ended early) `trial_day_s` is there only during a [trial with short days](testing.md#a-trial-of-the-ageing-with-short-days) |
| `POST /api/ageing` | `{"paused": true}` or `false` | pauses the ageing, or lets it go on: what is being encoded stops, its raw file stays. Answers as `GET` |
| `GET /api/schedule` | | the schedules of the cameras: `{"schedules": [{runner, camera_name, first, last, twilight, margin_s, active, stopped, scheduler_alive, linger, clock, night_waits, night_clock_wrong, status, waiting, error, next, date, history}]}`. `linger`: the services of the user start with the machine (`null` without systemd); `clock`: `{synchronized, at, wrong, long, sid, why}`, what the scheduler last noted of the clock (`synchronized` `null`: nothing can tell; a clock set by hand that can be trusted counts as synchronized; `why`: with the manual time source, why the clock set by hand cannot be trusted; `at`: the last time it was, to within 10 minutes; `wrong`: not synchronized, and seen more than 2 minutes before that time, or said behind by the runner of its night (only where chrony is installed, or with the manual time source); `long`: still not synchronized although the machine has been up for 10 minutes, at once with the manual time source when the clock set by hand cannot be trusted (no source will ever set it); `sid`: the schedule that noted it); `night_waits`: its night, going on, waits before it records (a resume: the disk, the camera, the clock), `night_clock_wrong`: for a clock that went back in time; `status`: `waiting`, `recording`, `ended`, `stopped`; `next`: the night to come (`date`, `start_iso`, `end_iso`, `site`); `history`: the last 60 evenings, each with `outcome` (`finished`, `failed`, `refused`, `interrupted`, `skipped`) and `detail` |
| `POST /api/schedule` | what `/api/start` takes for one camera, without `night`, `until` and `out`; `schedule: {first, last, twilight, margin_min}` | a night every evening, started at dusk and ended at dawn by the scheduler of the camera. `first`, `last`: dates of evenings (`2026-12-13`); none: from this evening, without end. `twilight`: `civil`, `nautical` (default) or `astronomical`. `margin_min`: minutes after the dusk and before the dawn, -360 to 360. Checked as a start is, for the first night; 400 without a position (`/api/machine/site`). Sent again for the same camera, it replaces the schedule from the next night |
| `POST /api/schedule/stop` | `runner` | no more nights for this camera. The night going on is not stopped: `/api/stop` does it |
| `POST /api/schedule/remove` | `runner` | a schedule that is stopped or past its last evening leaves the list; 409 while it goes on |
| `GET /api/schedule/preview` | `first`, `last`, `twilight`, `margin_min`, `camera` (its evenings already recorded are left out) | the next three nights such a schedule would record from here: `{"site", "why_none", "nights": [{date, start, end, start_iso, end_iso, now}], "no_night": [evenings without night], "error"}` |
| `GET /api/paths` | `folder` | the rows of **Files & folders** for an acquisition recorded before: `{"write": [{"what", "path", "info"}], "read": [], "past": true, "planned": false, "folder", "night"}`; 400 for a folder that the Viewer may not read |
| `GET /api/log` | `which`, `n`, `run`, `runner`, `camera`, `unit` | the Logs tab. `which`: `acq`, `console`, `encoder` (the journal of the encoder of the videos, in words), `preview`, `fmdt`, `fmdt_err`, `fmdt_out`, `schedule` (the console of a scheduler without systemd) or `unit` (the journal of the systemd service `unit`, one of `/api/units`); `runner`: whose night it is, as `/api/units` names it (default: the one that records, else the last one); `n`: lines (200, 5000 at most); `run`: an FMDT run; `camera`: the camera of a preview. For `acq`, `summary` (`path`, `text`) once the night is over: the final summary of its driver |
| `GET /api/units` | | the systemd units of the campaign: `{"systemd", "units": [{"unit", "user", "what", "active", "sub", "result", "enabled", "restarts", "since", "level", "journal", "cpu", "mem"}]}`: the dashboard, the night and the scheduler of each camera, the system services MeteorLink installs, gpsd, chrony, NetworkManager. `cpu`: percent of one core since the request before (`null` for the first one); `mem`: bytes of its processes, without the file cache; both for every process of the service (its control group), `null` for a service that does not run. A night that runs also has `procs`: its programs, `[{"pid", "what", "log", "since", "cpu", "mem"}]`, the runner first. Which log a line opens: `log` (a `which` of `/api/log`, `null` for none) with its `runner`, and `logs`: those of the programs of the last night of a camera, kept after its end, and of the previews (`[{"log", "what", "camera"}]`, on the dashboard); `last`: a camera of the last night. What systemd does not know (a machine without it) has `"systemd": false`. The works a night leaves behind (units `meteorlink-keep-…`, `meteorlink-encode-…`, `meteorlink-pack-…`, `meteorlink-keepleft-…`) are listed while they run |
| `POST /api/sounds/ack` | | acknowledge the alerts: a night that stopped by itself is no longer an error |

### `GET /api/status`

`every` is how often the page asks, in seconds. The machine is measured every 5 s, or as often as the fastest page
asks (0.5 s at least) for as long as it goes on asking (`SysMonitor`, see
[status](modules/campaign.md#status-what-the-monitor-tab-shows)).

| Key | Holds |
|---|---|
| `cameras` | a block per camera Monitor shows: `runner`, `name`, `night`, `acq`, `fmdt`, `meteors`, `disk`, `encoder` (null for a night of raw files; `codec.info`)... The keys of the first one (the one that records, else the newest) are also at the top |
| `recording` | how many cameras record |
| `ageing` | the old events of the nights that asked for their compression: as `GET /api/ageing` with 10 events of `first` and 5 folders of `left` at most; null when no night asked for it, nothing was done, nothing is paused and no trial is set. `nights` (50 at most, `ruled` in all): the folders whose launches asked for it, `{folder, rules: [{days, free_gb, quality}], videos, raw, may, undated, raw_bytes, left, now, gain, next_t}`, `raw` events still raw of which `may` can be encoded, `now` events to encode now and `next_t` when the first of the others is old enough |
| `keep_left` | the nights that kept the meteors only and still hold what was left of their buffer (the nights shown, and the last 20 noted in `keep_left.json`): `[{out, launch, segments, why, busy, read_only}]`; `why`: what the last keeper asked to remove it said when it could not; see `POST /api/keeper/drain` |
| `schedules` | the scheduled nights, a block per camera that has a schedule, as `GET /api/schedule` gives them (the last 14 evenings of `history`) |
| `alerts` | `[{"level", "msg", "key"}]`; `key` stays the same while the numbers of the message change |
| `sys` | the machine: `cpu_pct`, `cpu_max_pct`, `cpu_max_core`, `cpu_window_s`, `iowait_pct` (means of the last 10 s), `load`, `temp_c`, `speed`, `power`, the memory; `history`, its curves; `power_hour`, the power of the last hour (`t0`, `step` in seconds, `watts`: one mean per step up to now, `null` for a step without a measure), `null` when nothing measured it in that hour |
| `clock`, `gps` | chrony and the GPS; `gps.here` is false on a machine without a GPS. `clock.good`: the clock can be trusted (`null`: nothing can tell), `clock.by`: `chrony`, `manual` (set by hand, manual time source), `system` (no chrony, systemd says so) or `null`, `clock.why`: what is wrong. `clock.manual`, with the manual time source: the clock set by hand (`valid`, `why`, `set`, `age_s`, `old`: set more than 7 days ago, `watched`: the best source chrony only watches, `{name, kind, offset_s, error_s}`, `far`: it sees the clock more than 1 s away, `rtc`, `rtc_ok`, `battery`: the hardware clock, whether it was set from the clock, whether it has a battery) |
| `preview`, `procs` | the camera previews; the processes of the nights |
| `paths_machine` | the first table of **Files & folders** |
| `presence` | `{"mode": "open" or "roles", "count", "operators": [{"name", "since"}], "observers", "me": {"role", "name"}}` |

### `POST /api/start`

```json
{
  "night": "2026-12-20",
  "until": "2026-12-21T05:45:00",
  "time_log": true,
  "restart_after_reboot": true,
  "min_free_gb": 20,
  "cameras": [
    {"camera": "basler:40000000", "folder": "/media/observer/FIELD-SSD/nights",
     "settings": {"pixel_format": "Mono12p", "fps": 25}, "compress": "zstd",
     "fmdt_preset": "fmdt_sen_acA1920-40um_lens_12_5mm_1_4f"},
    {"camera": "demo:east", "compress": "none", "fmdt_off": true}
  ]
}
```

| Key | Holds |
|---|---|
| `night` | the name of the night, `YYYY-MM-DD` (the date of its evening) |
| `out` | in place of `night`: a folder of its own for one camera (refused with `cameras`). A name inside the folder of the nights of the camera (`folder`), which it cannot leave; a path that begins with `/` or `~/` is refused |
| `until` or `duration_min` | when the night stops, UTC, written `YYYY-MM-DDTHH:MM:SS` without a `Z`; or how many minutes it lasts. Neither: until it is stopped |
| `time_log` | the clock every minute and the GPS in `time/` (default: true; `gps_log`, its name before, is still read) |
| `restart_after_reboot`, `force` | the options of section 6 of Start: resume after a reboot; start even if the clock is not synchronized |
| `camera` | the key of the camera, `driver:id` |
| `settings`, `compress` | the settings of its driver; the codec (`none`, `zstd`, `lz4`: one the driver writes) |
| `folder` | its folder of the nights (the path as `/api/defaults` lists it); absent: the default one |
| `campaign` | the name of the campaign the night is part of (a line of 80 characters at most; optional): kept in the plan, written in `night.json` of a night of layout 3, told by `night.campaign` of `/api/status` |
| `segment_s`, `ram_mb`, `min_free_gb` | the length of a segment (10 to 3600 s), the RAM frame pool (64 MB to 80 % of the memory, 1.5 GB left), the free space to keep on the disk; absent: the driver's |
| `disk_full` | under `min_free_gb`: `pause` (default: the recording waits for room) or `stop` (the night ends once the recording was paused for 10 minutes without a break, and the buffer more with `keep` = `meteors`; `ended_by: disk` in `run.json`). For every camera of the start; anything else is refused (400) |
| `fmdt_preset` or `fmdt_off` | its FMDT preset, or no detection |
| `codec`, `codec_speed` | `raw` (default) or the name of a quality, those of [`encode.QUALITIES`](../video-format.md#3-the-file) (`lossless`, `high`, `h264_10_high`, `ffv1_10`...): a checked video takes the place of each raw file, which is removed ([codec](modules/campaign.md#codec-videos-in-the-place-of-the-raw-files)); `ultrafast`, `superfast` (default), `veryfast` or `fast` (nothing to choose for FFV1). Refused (400, with why) without ffmpeg, for a pixel format that is not gray, for more bits than the camera gives, for an encoder this ffmpeg has not, or, in a full recording, for a driver that does not announce its segments; an evening of a schedule is then recorded raw. A machine too slow for the camera is not refused |
| `keep`, `keep_margin_s`, `keep_buffer_min` | what stays on the disk, for every camera of the start: `full` (default) or `meteors` (**Meteors only**: a keeper writes the meteors as events and removes the images that hold nothing to keep, `campaign/keepmode.py`); the seconds kept around a meteor (0 to 60, default 2); the minutes of raw frames kept before anything goes (5 to 1440, default 60). `meteors` is refused (400, with why) without detection, with a preset without `--trk-all`, a segment over 300 s, a buffer under 3 segments, a driver that does not announce its segments, or a folder that holds a full recording. `/api/schedule` refuses for the same conditions but not for what the folder holds: an evening of a schedule that cannot keep only its meteors is recorded in full instead |
| `age_days`, `age_free_gb`, `age_codec`, `age_speed` | what is to become of the events later, only with `keep` = `meteors` and no `codec`: their age in days (1 to 3650), or the free space of the disk in GB (more than what the camera needs to record, `min_free_gb` and a tenth, 1 GB at least), from which they are to be encoded; the codec (default `h264_10_high`) and its speed. Refused (400, with why) for more bits than the camera gives, and on a disk without a UUID. Written in the record of the launch. **The raw file of an event is removed** once its video was compared with it. Start sets the first three (**3 Keep**, *Compress the events later*); no field sets `age_speed` |
| `compress_level` | optional, 1 to 19: the level of zstd or the acceleration of lz4, given to the driver (`--compress-level`); 1 when absent. No field of Start sets it |
| `cameras` | several cameras at once: one object per camera with the keys from `camera` to `compress_level`, on top of the common ones; or a bare key, `"driver:id"` (see below) |

A bare key in `cameras` takes the settings and the FMDT preset of the last night of that camera; everything else
(compression, segment length, RAM pool, folder) comes from the common keys, but for `codec`: its files stay raw, unless it is the `camera` of the form. A camera that never recorded gets the defaults
of its driver and the preset made for its model (else the common one). The bare key of the top-level `camera` takes
the common `settings` and `fmdt_preset`.

For one camera the answer is `{"ok", "out", "runner", "camera_name", "status", "waiting", "fmdt", "fmdt_why_off",
"console_log"}`. With `cameras` it is `{"ok", "started", "results": [{"camera", "code", "out" or "error", ...}],
"out", "error"}`: each camera says whether it started, and the status is 200 as soon as one did.

| Refusal | When |
|---|---|
| 409 | a start is already in progress; the camera records already; a camera is being configured; the folder is being recorded by another camera |
| 400 | the plan cannot be built, or the night runner refused (`"refused": true`) |
| 500 | the runner could not be started (its unit cannot be written, systemd refuses) |

With `cameras`, the status is 400 when none started, whatever the reasons: the code of each camera is in `results`
(only a start already in progress is a 409 for all).
What is checked, and where: [Inside Campaign](campaign-internals.md#what-a-start-goes-through).

## Cameras, preview, FMDT

| Route | Parameters | What |
|---|---|---|
| `POST /api/configure` | `camera`, `settings`; `save_name`, `reset` | write the settings into the camera and read them back (**Apply & read back**); `save_name`: also save what the camera took in a file of the driver (**Apply & save**); `reset`: its controls back to their defaults first (a driver with `reset = true`) |
| `POST /api/camera/name` | `key`, `name` | the name of a camera on this machine (`""`: its own name) |
| `GET /api/camera/presets` | | the camera presets of every driver |
| `POST /api/camera/preset` | `driver`, `name`, `settings`, `model`, `overwrite` | save a camera preset |
| `POST /api/camera/preset/delete` | `driver`, `name` | delete one |
| `POST /api/preview/start` | `camera`, `settings`, `minutes`, `compress` | the preview of a camera (one per camera, several at once); `minutes`: 0.2 to 30, 10 when absent |
| `POST /api/preview/stop` | `camera`, or `{}` for all | stop it |
| `GET /api/frame.png` | `runner` or `camera`; the [display settings](#frames-png-or-packed) | the latest frame of a night (`runner`) or of a preview (`camera`); neither: of the preview, else of the night that records. 404 when nothing runs |
| `GET /api/black/measure` | `camera` | the dark end of the frames being acquired, to choose the black level; 409 when nothing is acquired |
| `GET /api/compress/estimate` | `camera` | the ratio and the speed of the lossless codecs on the frames being acquired; 409 when nothing is acquired |
| `POST /api/codec/measure` | `camera`, `quality` | measures how fast this machine encodes the frames the preview of this camera gives, at each speed. 200 once the frames are taken; 409 with `idle` (no preview), `wait` (not enough frames yet), or while a camera records or another measure runs |
| `GET /api/codec/measure` | | that measure (`busy`, `step`, `error`), and in `known`, by camera, what was measured |
| `GET /api/clip` | `path`, `fmt=web` or `orig` | a meteor clip made by FMDT (nights of the versions before), converted for the browser (`web`, the default) or as FMDT wrote it; only under the folders of the nights (403) |
| `GET /api/fmdt/presets` | | every FMDT preset, their folders, the bounds of the fields |
| `POST /api/fmdt/preset` | `preset`, `overwrite` | save a preset of the user |
| `POST /api/fmdt/preset/delete` | `name` | delete one |
| `POST /api/fmdt/apply` | `runner`, `values`, `opts`, `preset` | new values for FMDT during the night: FMDT alone restarts |
| `POST /api/fmdt/pause` | `runner`, `paused` | stop FMDT, or start it again; the recording goes on |
| `POST /api/fmdt/retry` | `runner` | try FMDT again after it was given up |
| `POST /api/keeper/drain` | `out` | remove what is left of the buffer of a night that kept the meteors only and did not reach its end (one of `keep_left` of `/api/status`); 409 when it records, its camera driver may still run, a keeper works in it, it is read only, or it has nothing left |

## The Viewer and the ground truth

`folder` is the folder of a camera in a night (or a night of an older layout), as `/api/replay/sources` lists it.

| Route | Parameters | What |
|---|---|---|
| `GET /api/replay/sources` | | the nights that can be replayed, recorded or running: `{"running", "running_all", "nights": [...]}` |
| `GET /api/replay/info` | `folder`, `all=1`, `since`, `gen` | the timeline of a night: frames, segments, what FMDT detected (the meteors; `all=1`: every track); 404 for a folder that is not a night. With `since` (the `stamp` of the answer held, or `0`): [only the tracks that changed](#the-detections-of-a-night-being-followed). `gen` in the answer names the state of the night its frame numbers belong to; with the `gen` held in the request, `moved: true` says that [frames changed their numbers](#the-numbers-of-the-frames) since. `bands`: one `[first frame, frames, UTC]` per segment, with a fourth item `1` when the images of the segment were not kept |
| `GET /api/replay/progress` | `folder` | how far the opening of a night is, while `info` is awaited |
| `GET /api/replay/frame.png` | `folder`, `g`, `gen`, `play`; the [display settings](#frames-png-or-packed) | frame `g` of the timeline; negative: the newest one (live). `play=1`: asked by a playback, the frames that follow are made ready when they are in a video (not while a night runs). Its facts (`X-Frame-Meta`) carry `gen`, the state it has its number in, and `moved: true` when the `gen` of the request does not stand in it. 404 `{error, not_kept: true}` for a frame whose image was removed (its segment is in `events/removed.jsonl`) |
| `GET /api/replay/ready` | `folder`, `g` | `{ready}`, 0 to 1: how far the frames a playback from `g` needs first are. Those of a video are decoded meanwhile: asked again until it is 1. Always 1 for frames read as they are, and while a night runs |
| `GET /api/replay/video.mp4` | `folder`, `a`, `b`, `gen`; the display settings, `x y w h`, `speed`, `ov`; `check=1` | a video of frames `a` to `b` (1500 at most; a longer one: `make`), as an attachment, sent once it is made. `scale` is 1 when absent. `x y w h`: a crop (all four); `speed`: 0.05 to 1; `ov`: what is drawn over it, among `gt,fmdt,time`. `check=1`: what it would be, with `bytes` and `seconds`, about its size and the time to make it, and `room`, whether the disk has the room, or why it cannot be made (among which: the `gen` given does not stand any more). One video at a time (503); refused from another site |
| `GET /api/replay/video.json` | the query of the video; `place=1` | its [metadata](../metadata-format.md), as an attachment of the same name; `place=1`: with the position of the camera. 400 when the video would be refused |
| `GET /api/replay/clip.mp4` | `folder`, `g0`, `g1`, `gen`; `part=object` with `box=x0,y0,x1,y1` and `margin` (pixels on each side, 0 to 2000; absent: 80, made 4:3); `ov`; `dl=1` | the [clip](../users/viewer.md#play-a-clip) of an object of frames `g0` to `g1`, with a second on each side, made once then kept in the state folder (`recording/clips.py`). `box`: its first and last points; `ov` as for a video; `dl=1`: as an attachment. 400 with why when there is none to show, 503 with `busy` when four are already waiting, 503 without it when it failed |
| `GET /api/replay/latest` | `folder`, `n` (12 when absent, 50 at most), `gen` | `{folder, gen, fps, clips_dir, meteors, moved}` (`moved`: the `gen` given does not stand any more): the last meteors FMDT found in a night, the newest first (`launch`, `run`, `tid`, `gbeg`, `gend`, their points, `approx`, `clip`, `utc`) |
| `GET /api/replay/passage.json` | the query of a video; `place=1`; `check=1` | the [metadata](../metadata-format.md) of a passage by itself: as `video.json` when a video can be made of it, else without what a video shows. `check=1`: `{name}`, or why it cannot be given |
| `GET /api/replay/labels.json` | `folder`; `a`, `b`, `gen` | the [labels](../metadata-format.md#the-labels-alone) of a passage, or of the whole night without `a` nor `b` |
| `GET /api/replay/make` | `kind` = `video` or `zip`, and the query of `video.mp4` or `extract.zip` | begins to make the file (`campaign/making.py`) and answers `{id}` at once: what the Viewer uses. No limit for an operator (everybody in open mode); an observer has 1500 frames of a video, 2 GB of a ZIP. 400 with why, 503 when 12 are asked already, 4 by the observers, 507 without the room for it, neither on the disks of the nights nor in the state folder; 403 without the header `X-MeteorLink` (any value), which a page of another site cannot add |
| `GET /api/replay/making` | `id` | how far it is: `{state, kind, done, total, left_s, name, bytes, error}`. `state`: `waiting` (for its turn: one long video, one short one, one ZIP and one that takes more than ten minutes at a time), `making`, `made`, `failed` with `error`, `stopped`, `unknown` (of nobody, or of before a restart of Campaign); `done`, `total`: frames |
| `GET /api/replay/made` | `id` | the file, as an attachment: kept 24 hours, one hour once it was sent. 404 when it is not there |
| `GET /api/replay/unmake` | `id` | stops it, or lets go of the file |
| `GET /api/replay/place` | `folder` | `{known}`: whether the night holds the position of its camera (never the position) |
| `GET /api/replay/extract.zip` | `folder`, `a`, `b`, `gen`; `fmt` = `bin`, `binz`, `fits`, or `mkv` with `quality` (a name of `encode.QUALITIES`) and `speed`, by `make` only; `place=1`; `check=1` | the frames `a` to `b` in a ZIP (2 GB of frames at most; more, for an operator: `make`, which `check=1` answers for), with their times, their [metadata](../metadata-format.md) (`place=1`: with the position of the camera) and a README (`recording/extract.py`). `check=1`: `{first, last, frames, bytes, packed, max_bytes, kept, busy}`; `packed` (`binz`, `mkv`): about, once compressed; `seconds` (`mkv`): about, to make it; `busy`: another one is being made; `kept`: what the video they are decoded from is, null for frames as the camera gave them. 400 with why when it cannot be made, 503 while another one is made, 507 without room for it in the state folder |
| `GET /api/gt` | `folder`, `gen` | the ground truth: the labels, their history, whether undo and redo are possible; `gen` and `moved` as `/api/replay/info` gives them (the labels are placed in the state `gen` names). A label whose last frame is not in the folder is shown on its first frame, with `end_absent: true`. `readonly: true` and `note` (why) when the night is in a [folder that is read only](campaign-internals.md#a-folder-that-is-read-only): the four routes that change the labels then answer 403 `{error, readonly: true}` |
| `GET /api/gt/export` | `folder` | the same as a file for `fmdt-check` (`--gt-path`), as an attachment |
| `POST /api/gt/save` | `folder`, `entry`, `gen` | add or change a label. `entry`: `{id?, class, gbeg, gend, xbeg, ybeg, xend, yend, note, links, unlinks, origin, fmdt}`, frames of the timeline. `gen` (required): the `gen` of the answers these frames were read in, one or a list. 409 `{error, moved: true}` when one of them [does not stand any more](#the-numbers-of-the-frames). 409 too for a label whose first frame is not in the folder (any change), for a change of the frames of a label whose last frame is not in the folder, and for a label sent with `end_absent` whose last frame is in the folder again, unless it is sent as it was shown (first frame = last frame). Nothing is written then |
| `POST /api/gt/delete` | `folder`, `id` | delete a label |
| `POST /api/gt/undo`, `/api/gt/redo` | `folder`, `seq` | undo or redo one change; `seq` (optional): the change the page means |
| `POST /api/gt/proposal` | `folder`, `file` | compare a file of labels with a night: `{rows: [{index, status, entry, id, num, changes, was, decision}], missing, count, skipped, about}`, `status` being `new`, `changed` or `same`, and `gen`, the state the frames of the rows are numbered in. Writes nothing |

The author of a change of the ground truth is set by the server from the session of the operator; the name a
page sends counts only in open mode.

### The numbers of the frames

A frame of a night is named by its number on the timeline (`g`, `gbeg`, `gend`): the frames of every segment, end
to end. The segments a launch is proven to have written ([its record](camera-drivers.md#the-log)) come launch after
launch, in the order of their `Frame_Index`; the others in the order of their names. A number is therefore true for
one state of the folder. It stays true while segments only come after the others and the last one grows. It does
not when a segment comes before others (a night being copied, a clock that was put back in a night without
records), when one goes away, or when one loses frames.

- Each answer that carries numbers says which state they belong to: `gen` in `/api/replay/info` (the timeline, the
  tracks), in `/api/gt` (the labels), in `/api/gt/proposal` (its rows) and in the facts of a frame. It is text to
  give back as it is.
- A request that gives back the `gen` it holds is told `moved: true` when its numbers do not stand any more. The
  page then lets go of what it holds (labels, selection, frames kept) and reads the night again.
- `/api/gt/save` writes a label by segment, frame and time, from the numbers the page sends. It asks for the `gen`
  of every answer these numbers come from, and writes nothing (409, `moved: true`) when one does not stand: the
  same numbers would name other frames. A frame numbered at or after the total of every state named is refused the
  same way: nothing says it is still that frame (the page gives the `gen` of the frame it shows with those of the timeline and of the labels). What is already
  written for an end of a label the page did not move is kept as it is.
- The page counts the times it was told `moved`, and the times a source was opened (`R.era`): a frame on its way, a label held by a field or a row of
  a proposal read before are not taken afterwards.

`gen` is made from the folder alone (how many segments, a digest of their names and first numbers, how many
frames): it stands across a restart of the server, and from one server to another that reads the same folder.

A segment whose images were removed keeps its place and its numbers when the register of the night names it
(`events/removed.jsonl`, `meteorlink/recording/removed.py`); nothing writes that register yet.

### The detections of a night being followed

While a night runs, the page asks `/api/replay/info` every few seconds, and the list of the tracks grows with the
night. A page that sends `since` is told what changed instead of being sent the whole list again:

```text
GET /api/replay/info?folder=...&all=1&since=0
    {"total": 14007, "live": true, ..., "stamp": "5f0c1a2b.1.1",
     "detected": [{"tid": 1, ...}, {"tid": 2, ...}], "uids": [1, 2]}

GET /api/replay/info?folder=...&all=1&since=5f0c1a2b.1.1
    {"total": 14132, "live": true, ..., "stamp": "5f0c1a2b.2.1", "delta": true,
     "detected": [{"tid": 3, ...}], "uids": [3], "gone": [1]}
```

- `uids` goes with `detected`, one number per track: the name of a track for this exchange, kept as long as the
  track (its launch, run, id and type) is in the list.
- `stamp` names the list the answer describes; the next request gives it back in `since` (`0`: nothing held).
- With `delta`, `detected` holds only the tracks that came or changed since that stamp (a track that changed keeps
  its uid), and `gone` the uids of those that left. The page replaces, adds, removes, then sorts by `gbeg`, then
  by uid: the order of the whole list.
- Without `delta` the answer is the whole list: the stamp was not one of this list (the dashboard was started
  again, `all` changed, the list was forgotten), or the night is of a kind that is read once (RMS, videos), which
  has no `stamp`.
- Everything else in the answer (`total`, `bands`, `live`...) is always whole.
- Without `since`, the answer is the whole list with no `stamp` and no `uids`, as before.

**The holes of a night.** The timeline is linear in frames, so the answer names the moments with no frame, from the
real times of the frames (their `.csv`): `holes` is a list of `[g, seconds, new]` in the order of the frames. `g` is
the first frame after the hole, `seconds` the time missing before it beyond one period of the camera, and `new` is 1
when another launch starts at `g`. A hole is listed from one second missing (`replay.HOLE_S`); a new launch is always
listed, whatever the time (negative when the clock was put back). A segment whose images were not kept is no hole:
its item in `bands` has a fourth value, 1, and its frames answer 404 with `not_kept: true`. The page counts the holes
in every duration it shows (`rDurOf`, `rSecs` in `replay/source.js`). `GET /api/replay/video.mp4` refuses frames that
span a hole or that were not kept (400, with the time missing). MeteorLink Catalog does not send `holes` yet.

### Frames: PNG or packed

The two frame routes take the same display settings and answer the same way.

| Parameter | What | Default |
|---|---|---|
| `scale` | the image is reduced by this factor, 1 to 8 | 2 |
| `gain` | digital gain, a power of two, 0 to 4 | 0 |
| `auto` | `1`: levels chosen from the frame | 1 |
| `black`, `white` | the levels, 0 to 255, when `auto=0` | 0, 255 |
| `stretch` | the curve: `linear`, `sqrt` or `log` | `linear` |
| `pack` | `deflate` or `zstd`: the compact form | a PNG |

Without `pack` the answer is a PNG. With `pack=deflate` or `pack=zstd` it is the pixels as bit planes compressed
that way (`application/octet-stream`), which the page decodes itself (**Image ▾ → Transfer**; zstd through the
WebAssembly decoder of `static/app/vendor/`). The compact forms need numpy on the server, and `zstd` needs a Python
that has it (3.14 or newer): when one is missing the answer is a PNG, and the page reads which one it got in the
header.

The facts of the frame come in the header `X-Frame-Meta`, a JSON object: its size and format, its UTC time, the
levels used, `total` (frames of the night), `pack`, `dw` and `dh` (the size of a packed image), and `srv`, the
milliseconds each step took on the machine (`read`, `disk`, `image`, `pack`).

## Machine

### Disks and folders

| Route | Parameters | What |
|---|---|---|
| `GET /api/storage` | | the folders of the nights, the external disks, the time zone of the site, the path of `campaign.toml` |
| `POST /api/storage/folder` | `action`, then `path` or `key`, `value` | `action=add` with `path` (absolute): one more folder of the nights. `remove`, `write` (with `value`, true or false) or `default`, with the `key` of the folder. `write` false and `remove` are refused (409) while a night records in the folder, the preview of a camera is kept in it, or a program that said so writes in it (the packing of the logs, a tool of `tools/`); done to every line of the file for the same place. Every change of `campaign.toml` (this route, `disk`, `timezone`) is refused (409) while the file cannot be read |
| `POST /api/storage/browse` | `path` | the folder browser: the sub-folders of `path`; none: the places to start from. A `POST` so that only operators walk the disk |
| `POST /api/storage/mkdir` | `path`, `name` | make a folder; refused (403) in a folder of the nights that is read only |
| `POST /api/storage/mount` | `uuid`, `write` | mount an external disk; `write`: for writing even when it was not properly unmounted |
| `POST /api/storage/unmount` | `uuid` | unmount it; refused (409) while a night records on it |
| `POST /api/disks/speed` | `mount` (optional) | measure again how fast the disks of Disk free read and write (one of them with `mount`), as Campaign does by itself when a disk is mounted: a file of 256 MB written, read again and removed in a folder of the nights of each that is open for writing (the internal disk without one: in the state folder). Refused (409) while a night records or while a measure runs, stopped when a night starts; never in a folder that is read only, nor on a disk found not properly unmounted or whose state is not known yet (said in the `error` of that disk). Answers `disks`: `mount`, `name`, and `speed` (`write_mbs`, `read_mbs`, `bytes`, `when`) or `error` for each |
| `POST /api/storage/disk` | `uuid`, `automount`; or `uuid`, `forget` | a known disk: mounted by itself, or forgotten |
| `POST /api/storage/timezone` | `tz` | the time zone of the site, for the names of the nights (`""`: the one of the machine) |
| `POST /api/mount` | | mount every known disk that is plugged in and not mounted |

### The machine, its processor, its clock

| Route | Parameters | What |
|---|---|---|
| `GET /api/machine` | | the blocks of the Machine tab: file indexer, audio outputs, Bluetooth, preferences |
| `GET /api/machine/checks` | | the configuration of the machine, checked read only: `{"checks": [...]}` |
| `GET /api/machine/cpu` | | the mode and the frequencies of the processor, what can be chosen, `nights` (the mode *Performance during nights* is chosen) |
| `POST /api/machine/cpu` | `mode`, `max_khz` | `mode`: `automatic`, `performance` or `nights`; `max_khz`: one of `freqs`, or `null` for the full speed. During a night `automatic` and any limit of frequency are refused (409) |
| `GET /api/machine/cores` | | the cores, the choice, those the next nights would take, those in use |
| `POST /api/machine/cores` | `mode`, `cores` | `mode`: `off`, `automatic` or `manual`; `cores`: ids, for `manual`. For the nights started after it |
| `GET /api/machine/site` | | the position of the site: `typed` (`lat`, `lon`, `alt`, `force`), `gps` (its fix, or null), `used` (the one a schedule would use now, with its `source`: `gps`, `typed`, `typed (forced)`, `last gps fix`), `why_none` |
| `POST /api/machine/site` | `lat`, `lon`, `alt`, `force`; or `clear: true` | the position typed, in degrees (north and east positive) and metres. Used when the GPS has no fix, or always with `force` |
| `GET /api/machine/timesource` | | the time source chosen and what chrony sees; `clock`: what a clock set by hand is worth (`manual`, `valid`, `why`, `set`: the last setting, `history`: the last 20, `rtc`, `rtc_set`, `battery`: the hardware clock that keeps it, how its last setting went, whether it has a battery, `null` when it does not tell; `watched`: what the best source that is only watched says of a clock set by hand, `{name, kind, offset_s, error_s}` with `offset_s` positive when the clock is ahead of the source, `null` when none answers or outside the manual mode; `far`: it sees the clock further than `far_s` seconds from its time), `can_set`, `why_not_set` |
| `POST /api/machine/timesource` | `mode`, `servers` | `mode`: `gps`, `internet` or `manual` (no source is followed, the clock is set by hand); `servers`: `null` (those of Ubuntu) or 1 to 8 addresses. Refused during a night (409) |
| `GET /api/machine/clock` | | `utc`: the clock of the machine now, in seconds; `token`: to send back with the setting. A page asks it a few times to measure how far the clock of its device is |
| `POST /api/machine/clock` | `offset_s`, `uncertainty_s`, `by`, `token` | moves the clock by `offset_s` seconds (what the device, or a watch, says minus what the machine says), in manual mode only. `uncertainty_s`: how sure the measure is (0 to 60); `by`: `device` or `typed`; `token`: the one of the measure. Refused (409) when the measure is older than 5 min, was made before the last setting of the clock or change of the source, or by another run of the dashboard; and during a night |
| `POST /api/machine/indexer` | `enable`, `force` | the file indexer of GNOME, on or off |
| `POST /api/machine/indexer/flush` | `force` | empty its cache |

`force` answers a 409 that carries `"need_force": true`: the action could disturb the night that runs, and the page
asks before it sends it again.

### Network

| Route | Parameters | What |
|---|---|---|
| `GET /api/machine/net` | | the interfaces (`net`: `ifaces`, `internet`, `mdns`, `you`), the Wi-Fi and the remote desktop, cached 5 s; `rows`: the lines of the page; `change`: [below](#the-change-that-waits) |
| `GET /api/machine/net/scan` | `iface`, `rescan=1` | the Wi-Fi networks in reach: `{"networks": [...]}` |
| `POST /api/machine/net/apply` | `iface`, `role`, and the keys below | change the role of an interface; undone by NetworkManager after 2 minutes unless confirmed |
| `POST /api/machine/net/confirm` | `id` | keep the change that waits |
| `POST /api/machine/net/undo` | `id` | undo it now |
| `POST /api/machine/net/known` | `connection`; `priority` or `delete` | a known Wi-Fi network: its priority (1 to 999), or its removal |
| `POST /api/machine/net/order` | `order` | the order of the sources of Internet: interface names, `usb` for a phone |

| `role` of `apply` | Its other keys |
|---|---|
| `server` (Ethernet) | `address` (as `10.43.0.1/24`, the default) |
| `client` (Ethernet) | `method`: `dhcp` (the default), or `manual`: a fixed address, with `address`, `gateway`, `dns` |
| `ap` (Wi-Fi) | `ssid`, `psk`, `band` (`bg`: 2.4 GHz, `a`: 5 GHz), `channel`, `width` (`auto`, `20`, `40`, `80`), `address` (`10.42.0.1/24` by default); `force`: a 5 GHz channel the radio forbids |
| `client` (Wi-Fi) | `ssid`, `security` (`psk`: WPA2, `sae`: WPA3 only, `open`), `psk`, `hidden`; `known`: a network already known |

#### The change that waits

`change` of `GET /api/machine/net` is `{"pending", "last", "rescue", "rollback_s", "known", "ap", "radio", "order",
"inet"}`: `pending` is the change waiting for its confirmation, with its `id` and `remaining_s` (or `busy` while it
is being made); `last`, the one before and its outcome; `rescue`, the way back in, which no route changes. How it
works: [netconf](modules/machine.md#netconf-the-role-of-an-interface-undone-by-itself-unless-it-is-kept).

### Sound

| Route | Parameters | What |
|---|---|---|
| `POST /api/machine/audio` | `action`, and the keys below | the audio output of the machine |
| `POST /api/machine/bt` | `mac`, `action` | a Bluetooth device: `pair`, `connect`, `disconnect`, `remove` or `prefer` |
| `POST /api/machine/bt/scan` | `seconds`, `force` | look for Bluetooth devices, 5 to 30 s (15) |
| `GET /api/sounds` | | the mixer, the bank of sounds, the player, the recent events |
| `POST /api/sounds` | `master`, `rows` | change the mixer (a partial update) |
| `POST /api/sounds/test` | `sound`, `volume` | play a sound on the machine now |
| `GET /api/sounds/<name>.wav` | | a sound of the bank, the file the machine plays |

| `action` of `audio` | Its other keys |
|---|---|
| `default`, `test` | `id`: the output |
| `volume` | `id`, `volume` (0 to 1) |
| `order` | `order` (among `bluetooth`, `jack`, `hdmi`), `auto_output` |
| `auto_reconnect` | `on` |
| `keep_awake` | `on`, `minutes` (0.5 to 60) |

A slow Bluetooth action runs in the background, one at a time (409 `busy`); its result comes with the next
`GET /api/machine`.

## Roles

| Route | Parameters | What |
|---|---|---|
| `POST /api/auth/login` | `password`, `name` | become operator: 403 wrong password, 409 name already used, 429 too many attempts, 400 in open mode |
| `POST /api/auth/logout` | | back to observer |
| `POST /api/auth/password` | `password` | change the operator password (`""` removes it). The first one is set on the machine only (`campaign.py set-operator-password`): 403 `{"need": "machine"}` |

The session is the cookie `meteorlink_sid`. Its token changes at every login and logout, and for the operator who
changes the password: the other operators log in again.

## Adding a route

One line in a table of `meteorlink/web.py` and a function in the package that owns the work:
[the shared core](modules/core.md#web-the-routes-of-campaign). The same route goes into `dev/mock_server.py`, with
the same JSON shape, so that the local demo and the regression bench know it, and into this page.
