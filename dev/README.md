# dev: local demo server of MeteorLink Campaign

`mock_server.py` serves `../static/` exactly like `campaign.py serve` (`/` → `static/index.html`, the other static files
next to it) and answers every `/api/*` endpoint of the page with **simulated data of the same JSON shape** as the
real server. It is meant for UI / ergonomics work when the acquisition machine is not reachable.

- Python 3.11 or newer, standard library only (with numpy: the real sounds and the packed transfer of the frames),
  runs on macOS / Linux, no network access.
- Nothing touches the real system: no camera, no disk, no driver run. The only programs started are a Python that
  renders the sounds once and, when a video is asked, ffmpeg. The only files written are the ground truth files
  and the sounds of the demo, in a temporary folder removed when the server stops.
- Deterministic (seeded): the demo looks the same at each start.

## Run

    ./dev/run.sh                      # http://127.0.0.1:8765/
    ./dev/run.sh --port 8791 --scenario running
    python3 dev/mock_server.py -v     # print every request

Options: `--port` (8765), `--bind` (127.0.0.1), `--scenario` (finished), `--operator-password` (none), `-v`.

Roles (`../meteorlink/roles.py`, the real module): without `--operator-password` the demo is in open mode (everybody can do
everything, as the real server with no password); with it, the page starts as observer and the login is the real
one. The password lives in memory only. Other people are faked per scenario so that the people counter of the
header has something to show: `running` / `problems`: operators Alice and Bob + 2 observers, `finished`: Alice +
1 observer, `idle`: nobody else ("Alice" and "Bob" are then names already taken at the login). With a password,
switching the scenario and the power cut below are for operators too (the only `GET` routes that change something).

## Scenarios

| name       | what the page shows                                                                             |
|------------|-------------------------------------------------------------------------------------------------|
| `finished` | default: night 13 is over (summary, 405 meteors), everything green, one warning                  |
| `idle`     | nothing ran since the dashboard started (the recorded nights are still listed in Replay)        |
| `running`  | a night started 2 h 10 ago: counters, charts and the live replay grow with the clock (~25 frames/s), a new meteor every 20-40 s |
| `problems` | the same running night with an error, warnings, dropped frames, disk nearly full, GPS lost, chrony not on GPS |

Switch while it runs (then reload the page, or wait for its next refresh):

    curl 'http://127.0.0.1:8765/api/_demo/scenario?name=problems'     # GET or POST
    curl  http://127.0.0.1:8765/api/_demo/scenarios                   # list

A scenario switch resets the simulated night and the preview; the labels, the sound settings, the FMDT presets made in
Start and the Machine tab settings are kept until the server stops.

The clock set by hand (Machine > Time, **Manual**): the demo machine has a clock of its own for that section only,
which the page measures and sets; everything else in the demo runs on the real time. A power cut of a machine without
a battery for its clock, to see the clock found wrong and set it again:

    curl http://127.0.0.1:8765/api/_demo/powercut      # the clock of the demo machine goes back by 2 h 17 min 05 s

## What is simulated

- **Nights**: `13` (1 120 914 frames, 379 segments, 405 FMDT meteors, 1500 stars, 2300 noise tracks), `12`
  (older, on the second disk, almost not reviewed), and one small simulated night of the demo camera (`2026-12-11`).
- **Cameras**: an acA1920-40um, the pylon emulator and the demo camera, with the real manifests of `drivers/` (their
  settings, rates, codecs); no driver is run. The FMDT presets are the shipped ones of `presets/fmdt/`, those made in
  Start stay in memory.
- **Frames** (`/api/replay/frame.png`, `/api/frame.png`): a dark sky with a fixed star
  field; every meteor / star / noise track active at the frame is drawn where its `pts` say, so the overlays of
  the page line up with the image. Satellites, planes and faint meteors that FMDT "missed" are drawn too (they
  carry hand-made labels). `scale`, `gain`, `auto`, `black`, `white`, `stretch`, `g` and `g=-1` are honoured.
- **Ground truth**: the real `groundtruth.Store` (imported from the parent folder), so save / delete / undo /
  redo behave as in production. Night 13 is seeded with ~370 labels (meteors, false positives, satellites,
  planes, 3 meteors cut in two FMDT tracks and linked by hand, ~50 detections left to review); the first third has
  no author (labels from before the names), the rest is signed Alice or Bob.
- **Actions**: Start / Stop / change the end, preview, configure, presets, Apply now, Stop FMDT, sounds, Machine
  tab (outputs, Bluetooth, indexer) all answer in the real shape and change
  the in-memory state (Start → `running`, Stop → `stopping` for 4 s then `finished`...).
- **Wi-Fi and remote desktop** (Machine tab, `/api/machine/net`): the outputs of `nmcli`, `iw`, `ip`, `grdctl`,
  `systemctl` and `ss` recorded in `net_samples.py` go through the real parsers of `meteorlink/machine/machine.py`. `finished` /
  `running`: the access point with 3 devices (the second one is "you"), remote login up; `problems`: the access
  point does not come back at boot and nothing listens on the RDP port; `idle`: GNOME Remote Desktop not installed.
  `python3 dev/test_machine_net.py` runs the tests of these parsers.
- **Not simulated**: the clips FMDT made (`/api/clip` answers 404; those of MeteorLink are made, always of the whole
  image, with numpy and ffmpeg), sounds are simple sine tunes, option checks of the Start form use a fixed list of known options.

An unknown `/api/...` path answers 404 `{"error": ...}` and prints a line `UNKNOWN API ...` on stdout: this is how
an endpoint added to the page but missing here is spotted.

The other files of this folder (tests, static checks, tools, the regression bench) are described in
`../docs/dev/testing.md`.
