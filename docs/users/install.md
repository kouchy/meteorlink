---
title: Installation
---

# Installation

MeteorLink runs on **Ubuntu 26.04** with Python 3.11 or newer. The installation scripts are in the folder
`install/` of the repository. One of them, `install.sh`, sets up a machine: it shows what it will do before it does it, asks before changing anything that exists, and can be run again at any
time to see where the machine stands.

## Which installation?

<div class="grid cards" markdown>

-   :lucide-telescope: **The machine with the camera(s)**

    ---

    MeteorLink Campaign, the camera drivers, real-time detection ([FMDT](https://github.com/alsoc/fmdt)), the GPS clock, a Wi-Fi network of
    its own.

    [:lucide-arrow-right: Install the field machine](install-campaign.md)

-   :lucide-server: **A server that publishes the nights**

    ---

    MeteorLink Catalog alone: no camera, no GPS. Then the description of your datasets.

    [:lucide-arrow-right: Install a Catalog server](install-catalog.md)

-   :lucide-laptop: **Just read the data**

    ---

    The Python package that reads the segments, the logs and the ground truth, on any computer (Linux, macOS,
    Windows), without the web applications.

    [:lucide-arrow-right: The Python package](python.md)

-   :lucide-wrench: **Reference of the scripts**

    ---

    Every step of `install.sh`, every option, what is recorded, how to undo it.

    [:lucide-arrow-right: Installer reference](install-reference.md)

</div>

```mermaid
flowchart LR
    Q{What is the machine for?}
    Q -->|records with cameras| C["install.sh --profile campaign"]
    Q -->|publishes recorded nights| K["install.sh --profile catalog"]
    Q -->|reads the files| P["pip install -r requirements.txt"]
    C --> CK["install.sh --check: every line 'installed'"]
    K --> KK["catalog.py check, index, serve"]
```

## What every installation has in common

- **A user with `sudo` rights.** Run the script as this user, not as root and not with `sudo`: it refuses. The steps
  that change the system call `sudo` themselves, on one precise command at a time, printed first (`#` with sudo, `$` as the user).
- **Look before you leap.** `install.sh --check` changes nothing and prints one line per step with its state;
  `--dry-run` prints every command a run would make, and runs none.
- **Nothing is replaced without a question.** A file that exists and differs is shown as a diff; the default answer
  keeps it; when you replace it, a backup is made next to it first.
- **Everything can be undone.** What the script put in place is listed in a manifest; `uninstall.sh` follows
  it, asks before each removal, and never touches the recorded nights.

## Desktop or Server edition

Both editions of Ubuntu 26.04 are supported, on a PC (x86 64 bit) or an ARM 64 bit machine. The installer sees which one it is on and leaves out
what only a desktop needs (remote desktop, the GNOME indexer); Bluetooth and the sound come to a server with
the optional steps `bluetooth` and `audio`. On a server, the network has to be
handed over to NetworkManager first: [On Ubuntu Server](install-campaign.md#on-ubuntu-server-raspberry-pi-5).

!!! info "Raspberry Pi 5"
    Campaign is installed and used on a Raspberry Pi 5 with Ubuntu Server (8 GB): nights of a demo camera and of a
    Basler camera, FMDT at 25 frames/s on 2048 x 1536 frames.

## Python packages only

On the field machine, `install.sh` installs the packages from Ubuntu (`python3-numpy`, ...). Anywhere else, in a
virtual environment of its own:

```bash
python3 -m venv ~/.venvs/meteorlink
~/.venvs/meteorlink/bin/pip install -r requirements.txt
```

`requirements.txt` says what each package is for: [Cameras and dependencies](cameras.md#python-packages). Python
3.14 or newer reads the compressed segments without any extra package.
