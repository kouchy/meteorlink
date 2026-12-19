# MeteorLink

**Record meteor cameras through the night, review what was detected, and publish the recordings as citable
datasets.**

![The Monitor tab of MeteorLink Campaign during a night](docs/assets/screens/campaign-monitor.webp)

MeteorLink is two web applications that share one Python package and one interface:

| | Where it runs | What it does |
|---|---|---|
| **MeteorLink Campaign** | the machine at the telescope | starts, watches and stops a whole night of acquisition with real-time meteor detection ([FMDT](https://github.com/alsoc/fmdt)), then replays the night and labels what was detected, several people at once, from any phone or laptop on the Wi-Fi of the machine |
| **MeteorLink Catalog** | a server | publishes the recorded nights as datasets: a timeline and a map, a viewer in the browser, downloads, labels proposed by visitors, and a version and a fingerprint to cite each dataset |

Python 3.11 or newer, the standard library and numpy; the page of Campaign needs no Internet. The field machine
runs Ubuntu 26.04 with a Basler camera (Pylon SDK). MeteorLink is in **beta**: it recorded its first campaign in
December 2026.

**Documentation: <https://kouchy.github.io/meteorlink/>** (the sources are in [`docs/`](docs/)).

## Try it without a camera

```bash
git clone https://github.com/kouchy/meteorlink && cd meteorlink
dev/run.sh                          # MeteorLink Campaign with a simulated night: http://127.0.0.1:8765/
dev/run.sh --scenario running       # also: finished, idle, problems
```

The page is the real one; the night, its meteors and its labels are simulated. Nothing is installed.

## Install

`install/install.sh` sets up a machine step by step, asks before each change, and `install/uninstall.sh` removes
what it put in place. It runs as your user; `sudo` is called on commands it prints first.

```bash
install/install.sh --check                     # where the machine stands; changes nothing
install/install.sh --profile campaign          # the field machine: camera, GPS clock, Wi-Fi access point, dashboard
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

The recordings are documented formats, and `meteorlink.review` reads them without the rest of MeteorLink:

```python
from meteorlink.review import formats

s = formats.open_session("/data/nights/2026-12-13")      # the format is recognised from the files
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
segz.py logz.py  the command lines of the compressed segments and of the FMDT per-frame logs
night.py         the folder of a night: night.py migrate moves a night of layout 1 into layout 2
nightrun.py      the night runner: records a night (driver, FMDT, GPS), started by Campaign in its own systemd unit
meteorlink/      the Python package: campaign/, review/ (reads recorded nights), catalog/, machine/
static/          the pages: HTML, styles, ES modules
drivers/         camera drivers, separate programs: basler (formerly basleracq), demo (videos as a camera), v4l2 (webcams)
presets/fmdt/    the FMDT presets shipped with MeteorLink (Start offers them, and those made by the user)
install/         install.sh, uninstall.sh and their steps
system/          systemd units, polkit rules, the example of a front server
scripts/         start_dashboard.sh
dev/             local demos, tests, static checks, the regression bench of the interface
docs/            the documentation (Zensical)
deploy.sh        sends a development copy to the field machine
```

How it is built and why: [the developer guide](https://kouchy.github.io/meteorlink/dev/).

## Contributing and licence

See [CONTRIBUTING.md](CONTRIBUTING.md). Code under the [MIT licence](LICENSE); documentation under CC-BY-4.0.
