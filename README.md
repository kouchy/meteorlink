# MeteorLink

**Record meteor cameras through the night, review what was detected, and publish the recordings as citable
datasets.**

![The Monitor tab of MeteorLink Campaign during a night](docs/assets/screens/campaign-monitor.webp)

MeteorLink is two web applications that share one Python package and one interface:

| | Where it runs | What it does |
|---|---|---|
| **MeteorLink Campaign** | the machine with the camera(s) | starts, watches and stops a whole night of acquisition with real-time meteor detection ([FMDT](https://github.com/alsoc/fmdt)), then replays the night and labels what was detected, several people at once, from any phone or laptop on the Wi-Fi of the machine |
| **MeteorLink Catalog** | a server | publishes the recorded nights as datasets: a timeline and a map, a viewer in the browser, downloads, labels proposed by visitors, and a version and a fingerprint to cite each dataset |

**Who it is for.** People who observe meteors with video cameras and want to keep every frame: a research team on
a campaign, an observatory, an amateur with a webcam. And people who want to read such recordings: the formats are
documented and a small Python package reads them.

**State of the project.** MeteorLink is in **beta**: it recorded its first campaign in December 2026, and its
formats and its HTTP API may still change. It supports **Ubuntu 26.04**, Desktop and Server, the only system it
was tested on so far, on x86-64 and on 64-bit ARM (ARMv8, ARMv9) machines; a Raspberry Pi 5 is an example of an ARM machine
that is enough for Campaign ([which machine](https://kouchy.github.io/meteorlink/users/install/#which-machine)).
MeteorLink is not tied to one kind of camera: each is driven by a separate program that follows one
[driver contract](https://kouchy.github.io/meteorlink/dev/camera-drivers/). Three drivers are shipped: Basler cameras
(pylon SDK, used for the first campaign), USB webcams (V4L2) and videos played as a camera; others can be added.
The tests and the demos also run on macOS.

**Built with** Python 3.11 or newer, its standard library and numpy; plain JavaScript modules in the browser, no
build step. The page of Campaign needs no Internet.

**Documentation: <https://kouchy.github.io/meteorlink/>** (the sources are in [`docs/`](docs/)).

## Try it without a camera

**The interface, on simulated data.** Python 3.11 or newer is all it needs; nothing is installed and nothing is
written outside a temporary folder:

```bash
git clone https://github.com/kouchy/meteorlink && cd meteorlink
dev/run.sh                          # MeteorLink Campaign with a simulated night: http://127.0.0.1:8765/
dev/run.sh --scenario running       # also: finished, idle, problems
```

The page is the real one; the night, its meteors and its labels are simulated.

**A real night, from videos.** The `demo` camera driver plays your own videos as if a camera gave them: Campaign
records, replays and labels them as any night (marked *simulated*). On Linux or macOS, with ffmpeg:

```bash
mkdir -p ~/meteorlink-demo/nights
cp drivers/demo/example-playlist.toml ~/meteorlink-demo/sky.toml     # then edit it: the paths of your videos
python3 campaign.py serve --bind 127.0.0.1 --base ~/meteorlink-demo/nights --demo-playlists ~/meteorlink-demo
```

Open <http://127.0.0.1:8765/>, choose the demo camera in **Start** and start a short night. Detection during the
night needs [FMDT](https://github.com/alsoc/fmdt) built (`--fmdt-bin`); without it, turn the detection off in
Start. Campaign keeps its state in `~/.local/state/meteorlink` and its settings in `~/.config/meteorlink`.

## Install

The installation scripts are in `install/`: `install.sh` sets up a machine step by step, asks before each change,
and `uninstall.sh` removes what it put in place. It runs as your user; `sudo` is called on commands it prints first.

```bash
install/install.sh --check                     # where the machine stands; changes nothing
install/install.sh --profile campaign          # the field machine: camera(s), GPS clock, Wi-Fi access point, dashboard
install/install.sh --profile catalog           # a server of the Catalog
```

Step by step, with what you will see: [Install the field machine](https://kouchy.github.io/meteorlink/users/install-campaign/),
[Install a Catalog server](https://kouchy.github.io/meteorlink/users/install-catalog/). Every step and option:
[install/README.md](install/README.md).

## Python packages

On the field machine `install.sh` installs them from Ubuntu. Anywhere else (a laptop, the server of the Catalog, the
tests), in a virtual environment of its own, which changes nothing in the Python of the system:

```bash
python3 -m venv ~/.venvs/meteorlink                       # once
~/.venvs/meteorlink/bin/pip install -r requirements.txt   # once, and again when requirements.txt changes
~/.venvs/meteorlink/bin/python dev/test_catalog.py        # then run everything with this Python
```

What each package is for: [Cameras and dependencies](https://kouchy.github.io/meteorlink/users/cameras/).

## Read the data yourself

The recordings are documented formats, and `meteorlink.recording` reads them without the rest of MeteorLink:

```python
from meteorlink.recording import formats

s = formats.open_session("/data/nights/2026-12-13/East")   # the folder of a camera in a night
print(s.frames, s.width, s.height, s.fps, s.pixel_format)
pix = s.pixels(0)                    # the first frame as 16-bit values
t = s.time_of(1000)                  # UTC time of frame 1000, in seconds since 1970
```

[The folder of a night](https://kouchy.github.io/meteorlink/users/night-layout/),
[Raw segments](https://kouchy.github.io/meteorlink/segment-format/),
[The Python package](https://kouchy.github.io/meteorlink/users/python/).

## The repository

```
campaign.py      MeteorLink Campaign: the dashboard (serve) and its operator password
catalog.py       MeteorLink Catalog: check, fingerprint, index, serve, run-requests
tools/           command line tools: segz.py (compressed segments), logz.py (FMDT per-frame logs), night.py (the folder of a night)
nightrun.py      the night runner: records a night (driver, FMDT, GPS), started by Campaign in its own systemd unit
meteorlink/      the Python package: campaign/, recording/ (reads recorded nights), catalog/, machine/
static/          the pages: HTML, styles, ES modules
drivers/         camera drivers, separate programs: basler (pylon), v4l2 (webcams), demo (videos as a camera)
presets/fmdt/    the FMDT presets shipped with MeteorLink (Start offers them, and those made by the user)
install/         install.sh, uninstall.sh and their steps
system/          systemd units, the root helper of the time source, the example of a front server
scripts/         start_dashboard.sh
dev/             local demos, tests, static checks, the regression bench of the interface
docs/            the documentation (Zensical)
.github/         the workflows (tests, documentation), the issue and pull request templates
```

How it is built and why, how to test a change, how to write a camera driver:
[the developer guide](https://kouchy.github.io/meteorlink/dev/).

## Contributing and licence

See [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md); coding agents read
[AGENTS.md](AGENTS.md) first. A vulnerability is reported in private: [SECURITY.md](SECURITY.md). What changed:
[CHANGELOG.md](CHANGELOG.md). To cite MeteorLink: [CITATION.cff](CITATION.cff).

Code and documentation under the [MIT licence](LICENSE).

Third-party code kept in the repository, each under its own licence: the zstd decoders of the browser
(`static/app/vendor/`: fzstd, MIT; a WebAssembly build of zstd, BSD), a subset of the Lucide icons
(`static/ui/icons.js`, ISC) the land of the map from Natural Earth (`static/catalog/world.js`, public domain) and one recorded sound
(a duck, CC0). The list, with versions: [Technical choices](https://kouchy.github.io/meteorlink/dev/choices/#third-party-code-in-the-repository).
MeteorLink runs [FMDT](https://github.com/alsoc/fmdt) and the pylon SDK of Basler as separate programs; neither is
part of this repository. The acquisition program of the Basler driver started from a first version by Jérémie
Vaubaillon ([drivers/basler](drivers/basler/README.md)).
