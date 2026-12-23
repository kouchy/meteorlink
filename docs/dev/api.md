# The HTTP API of Campaign

The page of MeteorLink Campaign talks to `campaign.py serve` in JSON over HTTP. This page lists every route of
`meteorlink/web.py`; the routes of the Catalog are in [The HTTP API of the Catalog](catalog-api.md).

The API is the one the page uses: it has no version number and may change with the page. The code is the
reference: the table `Handler.GET` and the table `routes` of `do_POST` in `meteorlink/web.py`.

## Rules common to every route

- **`GET` reads and is open to everyone** who reaches the page (observers included). A few `GET` do some work to
  answer: `/api/clip` converts a clip once for the browser, `/api/replay/video.mp4` makes a video,
  `/api/machine/net/scan?rescan=1` asks the Wi-Fi card to look around.
- **`POST` is for operators** (403 `{"need": "operator"}` to an observer), except the three routes of
  `roles.OPEN_POST`: `/api/auth/login`, `/api/auth/logout` and `/api/start/check`. Without an operator password
  (open mode) everybody is an operator. See [Several people at once](../users/multi-user.md).
- A `POST` carries a JSON object (`Content-Type: application/json`, else 415), from a page of this site (`Origin`,
  else 403), to a `Host` that names this machine (else 403), of a bounded size (else 413).
- An error is answered as `{"error": "..."}` with a status that fits (400 a bad request, 403 refused, 404 not there,
  409 not now, 500 an exception); the page shows it. A refused action changes nothing.
- When several cameras record, `runner` (the id of the night runner of a camera, as `/api/status` gives it) says
  which one a route is about; without it, the first camera that records.

## The night

| Route | Parameters | What |
|---|---|---|
| `GET /api/status` | `every` (how often the page asks, in s: the machine is measured as often) | everything Monitor shows, and the heartbeat of the page: `cameras`, a block per camera (`runner`, `name`, `night`, `acq`, `fmdt`, `meteors`, `disk`, `phase`...), the first one that records also at the top; `recording`, how many cameras record; `sys`, the machine (`cpu_pct`, `cpu_max_pct`, `cpu_max_core`, `cpu_window_s`, `iowait_pct`: means of the last 10 s; `load`, `temp_c`, `speed`, `power`, memory) and `sys_history`, its curves; `presence`: `{"mode": "open"\|"roles", "count", "operators": [{"name", "since"}], "observers", "me": {"role", "name"}}` |
| `GET /api/defaults` | | what the Start form begins with |
| `GET /api/cameras` | `fresh=1`: ask the drivers again | the cameras the drivers see, the manifests of the drivers |
| `GET /api/preflight` | `camera=<driver:id>`, `settings=<JSON>`, `hours`, `folder`, `night`, `keep_gb` | the pre-flight checks: `{"checks": [{"name", "level": "ok"\|"warn"\|"error", "detail"}]}` |
| `GET /api/clock` | | chrony and the GPS |
| `POST /api/start` | see [below](#post-apistart) | start the night of one or several cameras |
| `POST /api/start/check` | `options` or `fmdt_live`, `more` | check FMDT options typed by hand; changes nothing (open to observers) |
| `POST /api/stop` | `runner`, or `runners: [...]`, or `all: true`; `escalate` | stop a night; `escalate`: **Force the stop** of a night that is stopping |
| `POST /api/night/end` | `runner`; `until` (UTC) or `reset: true` | move the end of a night, earlier or later, or back to the planned end |
| `GET /api/paths` | `folder` (a folder that Replay may read) | the rows of **Files & folders** for an acquisition recorded before: `{"write": [{"what", "path", "info"}], "read": [], "past": true, "planned": false, "folder", "night"}`; 400 for a folder that is not one of the nights |
| `GET /api/log` | `which=acq\|console\|preview\|fmdt\|fmdt_err\|fmdt_out`, `n` (lines, 5000 at most), `run` (an FMDT run), `runner`, `camera` (of a preview) | the Logs tab |
| `GET /api/units` | | the systemd units of the campaign (`systemd`: false without systemd; `units`: `unit`, `user`, `what`, `active`, `sub`, `result`, `enabled`, `restarts`, `since`, `level`): the dashboard, the night of each camera, gpsd, chrony, NetworkManager |
| `POST /api/sounds/ack` | | acknowledge the alerts (a night that stopped by itself) |

### `POST /api/start`

```json
{
  "night": "2026-12-20",
  "until": "2026-12-21T05:45:00Z",
  "time_log": true,
  "restart_after_reboot": true,
  "min_free_gb": 20,
  "cameras": [
    {"camera": "basler:40000000", "folder": "/media/observer/FIELD-SSD/nights",
     "settings": {"pixel_format": "Mono12p", "fps": 25}, "compress": "zstd", "fmdt_preset": "fmdt_sen_acA1920-40um_lens_12_5mm_1_4f"},
    {"camera": "demo:east", "compress": "none", "fmdt_off": true}
  ]
}
```

| Key | Holds |
|---|---|
| `night` | the name of the night (`YYYY-MM-DD`); or `out`, a folder of its own for one camera (refused with `cameras`) |
| `until` or `duration_min` | when the night stops (UTC), or how long it lasts |
| `time_log` | the clock every minute and the GPS in `time/` (default: true; `gps_log`, its name before, is still read) |
| `restart_after_reboot`, `force` | the options of section 5 of Start |
| `camera`, `settings`, `compress`, `folder`, `segment_s`, `ram_mb`, `fmdt_preset` or `fmdt_off` | the choices of one camera: its key `driver:id`, the settings of its driver, the codec, its folder of the nights, the length of a segment, the RAM frame pool, its FMDT preset or no detection |
| `min_free_gb` | the free space to keep on the disk |
| `compress_level` | optional, 1 to 19: the level of zstd or the acceleration of lz4, given to the driver (`--compress-level`); 1 when absent. No field of Start sets it |
| `cameras` | several cameras at once: one object per camera with the keys of the line above, on top of the common ones; a bare key (`"driver:id"`) takes the choices of the last night of that camera |

With `cameras` the answer is `{"ok", "started", "results": [{"camera", "code", "out" or "error", ...}], "out",
"error"}`: each camera says whether it started, and the status is 200 as soon as one did.

## Cameras, preview, FMDT

| Route | Parameters | What |
|---|---|---|
| `POST /api/configure` | `camera`, `settings`; `save_name`, `reset` | write the settings into the camera and read them back (**Apply & read back**); `save_name`: also save what the camera took in a file of the driver (**Apply & save**) |
| `POST /api/camera/name` | `key`, `name` | the name of a camera on this machine (`""`: its own name) |
| `GET /api/camera/presets`, `POST /api/camera/preset`, `/api/camera/preset/delete` | `driver`, `name`, `settings`, `model`, `overwrite`; `driver`, `name` | the camera presets |
| `POST /api/preview/start` | `camera`, `settings`, `minutes`, `compress` | the preview of a camera (one per camera, several at once) |
| `POST /api/preview/stop` | `camera`, or `{}` for all | stop it |
| `GET /api/frame.png` | `runner` or `camera`; `scale`, `gain`, `auto`, `black`, `white`, `stretch`; `pack` | the latest frame of a night or of a preview; `pack`: see [Frames](#frames-png-or-packed) |
| `GET /api/black/measure`, `/api/compress/estimate` | `camera` | the black level of the frames being acquired; the measure of the compression |
| `GET /api/clip` | `path`, `fmt=web\|orig` | a meteor clip, converted for the browser or as FMDT wrote it |
| `GET /api/fmdt/presets`, `POST /api/fmdt/preset`, `/api/fmdt/preset/delete` | `preset`, `overwrite`; `name` | the FMDT presets; save or delete one of the user |
| `POST /api/fmdt/apply` | `runner`, `values`, `opts`, `preset` | new values for FMDT during the night: FMDT alone restarts |
| `POST /api/fmdt/pause` | `runner`, `paused` | stop FMDT, or start it again |
| `POST /api/fmdt/retry` | `runner` | try FMDT again after it was given up |

## Replay and ground truth

`folder` is the folder of a camera in a night (or a night of an older layout), as `/api/replay/sources` lists it.

| Route | Parameters | What |
|---|---|---|
| `GET /api/replay/sources` | | the nights that can be replayed, recorded or running |
| `GET /api/replay/info` | `folder`, `all=1` | the timeline of a night: frames, segments, FMDT tracks |
| `GET /api/replay/progress` | `folder` | how far the opening of a night is, while `info` is awaited |
| `GET /api/replay/frame.png` | `folder`, `g` (the frame; negative: the newest); `scale`, `gain`, `auto`, `black`, `white`, `stretch`; `pack` | a frame |
| `GET /api/replay/video.mp4` | `folder`, `a`, `b`; the display settings, `x y w h`, `speed`, `ov=gt,fmdt,time`; `check=1` | a video of frames `a` to `b`; `check=1`: what it would be, or why it cannot be made |
| `GET /api/gt`, `/api/gt/export` | `folder` | the ground truth; the same as an `fmdt-check` file |
| `POST /api/gt/save` | `folder`, `entry`: `{id?, class, gbeg, gend, xbeg, ybeg, xend, yend, note, links, unlinks, origin, fmdt}` | add or change a label (frames of the timeline) |
| `POST /api/gt/delete` | `folder`, `id` | delete a label |
| `POST /api/gt/undo`, `/api/gt/redo` | `folder`, `seq` (optional: the change the page means) | undo or redo one change |
| `POST /api/gt/proposal` | `folder`, `file` | compare a file of labels with a night: `{rows: [{status: new\|changed\|same, entry, id, num, changes, was}], missing, count, skipped, about}`; writes nothing |

The author of a change of the ground truth is set by the server from the session of the operator; the name a
page sends counts only in open mode.

### Frames: PNG or packed

Without `pack` a frame route answers a PNG. With `pack=deflate` or `pack=zstd` it answers the pixels compressed
that way (`application/octet-stream`), which the page decodes itself (**Image ▾ → Transfer**; zstd through the
WebAssembly decoder of `static/app/vendor/`). `zstd` exists only when the Python of the server has it; Campaign
then falls back to a PNG.

## Machine

| Route | Parameters | What |
|---|---|---|
| `GET /api/machine`, `/api/machine/checks` | | the blocks of the Machine tab; the configuration of the machine, checked read only |
| `GET /api/storage` | | the folders of the nights, the external disks, the time zone of the site |
| `POST /api/storage/folder` | `action=add`, `path`; or `action=remove\|write\|default`, `key`, `value` | the folders of the nights |
| `POST /api/storage/browse`, `/api/storage/mkdir` | `path`; `path`, `name` | the folder browser; make a folder |
| `POST /api/storage/mount`, `/api/storage/unmount` | `uuid`; mount: `write` | mount or unmount an external disk; `write`: for writing even when it was not properly unmounted |
| `POST /api/storage/disk` | `uuid`, `automount`; or `uuid`, `forget` | a known disk: mounted by itself, or forgotten |
| `POST /api/storage/timezone` | `tz` (`""`: the one of the machine) | the time zone of the site, for the names of the nights |
| `POST /api/mount` | | mount the known disks marked *automatic* |
| `GET /api/machine/cpu`, `POST /api/machine/cpu` | `mode=automatic\|performance`, `max_khz` (`null`: full speed) | the mode of the processor and its highest frequency |
| `GET /api/machine/cores`, `POST /api/machine/cores` | `mode=off\|automatic\|manual`, `cores` (ids, for `manual`) | the cores dedicated to the cameras: the choice (for the nights started after it), those in use |
| `GET /api/machine/timesource`, `POST /api/machine/timesource` | `mode=gps\|internet`, `servers` | the time source chrony follows |
| `GET /api/machine/net` | | the interfaces (`net`: `ifaces`, `internet`, `mdns`, `you`), Wi-Fi and remote desktop, cached 5 s; `change`: the change of the network waiting for its confirmation (`pending`, with `remaining_s`) and the last one; `rows`: the lines of the page |
| `GET /api/machine/net/scan` | `iface`, `rescan=1` | the Wi-Fi networks in reach |
| `POST /api/machine/net/apply` | `iface`, `role`; `address`, `method`, `gateway`, `dns` (Ethernet); `ssid`, `security`, `psk`, `hidden`, `known`, `band` (`bg`: 2.4 GHz, `a`: 5 GHz), `channel`, `width`, `force` (a 5 GHz channel the radio forbids) (Wi-Fi) | change the role of an interface; undone by NetworkManager after 2 minutes unless confirmed |
| `POST /api/machine/net/confirm`, `/api/machine/net/undo` | `id` | keep the change that waits, or undo it now |
| `POST /api/machine/net/known` | `connection`; `priority` (1 to 999) or `delete` | a known Wi-Fi network |
| `POST /api/machine/net/order` | `order` | the order of the sources of Internet |
| `POST /api/machine/audio`, `/api/machine/bt`, `/api/machine/bt/scan` | `action`...; `mac`, `action`; `seconds` | the audio output; a Bluetooth device (speaker, keyboard, mouse) |
| `POST /api/machine/indexer`, `/api/machine/indexer/flush` | `enable`, `force` | the file indexer of GNOME |
| `GET /api/sounds`, `POST /api/sounds`, `/api/sounds/test` | `master`, `rows`; `sound`, `volume` | the mixer of the sounds |
| `GET /api/sounds/<name>.wav` | | a sound of the bank |

## Roles

| Route | Parameters | What |
|---|---|---|
| `POST /api/auth/login` | `password`, `name` | become operator: 403 wrong password, 409 name already used, 429 too many attempts |
| `POST /api/auth/logout` | | back to observer |
| `POST /api/auth/password` | `password` | change the operator password (`""` removes it); the first one is set on the machine only (`campaign.py set-operator-password`) |

## Adding a route

One line in a table of `meteorlink/web.py` and a function in the package that owns the work:
[the shared core](modules/core.md#web-the-routes-of-campaign). The same route goes into `dev/mock_server.py`, with
the same JSON shape, so that the local demo and the regression bench know it, and into this page.
