---
title: Installation
---

# Installation

MeteorLink runs on **Ubuntu 26.04**, with the Python that comes with it (3.11 or newer is needed; Ubuntu 26.04 brings
3.14). MeteorLink Campaign runs on **x86-64** and on **ARM64**: it is used on an Intel mini PC and on a Raspberry Pi 5.

## Which page is for you?

| You have | You want to | Follow |
|---|---|---|
| a **Raspberry Pi 5** and its card, still empty | record cameras, from the very first step | [Raspberry Pi 5, step by step](install-rpi5.md) |
| a **PC** with Ubuntu 26.04 (a mini PC, a laptop), or any machine you know your way on | record cameras | [Install the field machine](install-campaign.md) |
| an Ubuntu **server** that can read the recordings (a lab server, a NAS) | publish the nights as datasets | [Install a Catalog server](install-catalog.md) |
| any computer (Linux, macOS, Windows) | read the files yourself, without the web applications | [The Python package](python.md) |
| a machine already installed | look up a step, an option, or undo | [Installer reference](install-reference.md) |

The first three use the same script, `install/install.sh`, with a **profile**: `--profile campaign` for the machine
with the camera(s), `--profile catalog` for a server of the Catalog.

## x86-64 and ARM64

Campaign is the same program on both. Python does most of the work, and what is compiled (FMDT, the Basler driver, the
small C module of the Viewer) is built on the machine itself by the installer.

| Machine | Processor | What it did |
|---|---|---|
| an Intel mini PC | x86-64 | recorded the Geminids 2026 with a Basler camera |
| a Raspberry Pi 5 (8 GB, Ubuntu Server) | ARM64 | the small, cheap demonstrator: nights of the demo camera (2048 × 1536 at 25 frames/s) recorded on a USB SSD with the detection running, nothing dropped, and followed live in the Viewer over Wi-Fi. No real camera has recorded a night on it yet |

What changes on a Raspberry Pi:

- Ubuntu **Server** is the edition tried there: the installation takes two runs with a reboot between them
  ([why](install-campaign.md#on-ubuntu-server-raspberry-pi-5)).
- Its USB ports give little current. A disk and a camera together go through a **powered USB hub**
  ([what was tried](install-rpi5.md)).
- A Basler camera needs the pylon SDK for **ARM 64 bit** instead of x86 64 bit; the installer says which one.

## What every installation has in common

- **A user with `sudo` rights.** Run the script as this user, not as root and not with `sudo`: it refuses. The steps
  that change the system call `sudo` themselves, on one precise command at a time, printed first (`#` with sudo,
  `$` as the user).
- **Look before you leap.** `install.sh --check` changes nothing and prints one line per step with its state;
  `--dry-run` prints every command a run would make, and runs none.
- **Nothing is replaced without a question.** A file that exists and differs is shown as a diff; the default answer
  keeps it; when you replace it, a backup is made next to it first.
- **Everything can be undone.** What the script put in place is listed in a manifest; `uninstall.sh` follows
  it, asks before each removal, and never touches the recorded nights.

The installer treats every step the same way. Follow one step from left to right: it is checked, the check gives one of
four states, each state has its question and its default answer, and the step runs only after a *yes*.

![A step is checked, which only reads; installed, missing, differs or unknown each lead to a question with its default answer; when the answer is yes the step runs, every command printed first, and what it puts in place goes to the manifest](../assets/diagrams/install-step.svg){ width="100%" }

Only three steps are **required** (`packages`, `linger`, `service`). The others are **recommended** (the default
answer is *yes*) or **optional** (*no*, unless the machine shows that the step is of use: a GPS receiver or a Basler
camera plugged in, a compiler for `decoder`). MeteorLink runs without them and says what it then leaves out.

## Desktop or Server edition

Both editions of Ubuntu 26.04 are supported, on a PC (x86 64 bit) or an ARM 64 bit machine. The installer sees which
one it is on and leaves out what only a desktop needs (the remote desktop, the GNOME indexer). On a server:

- the network has to be handed over to NetworkManager first, with the step `network-manager` and a reboot:
  [On Ubuntu Server](install-campaign.md#on-ubuntu-server-raspberry-pi-5);
- Bluetooth and the sound of the machine come with the optional steps `bluetooth` and `audio`.

## Python packages only

On the field machine, `install.sh` installs the packages from Ubuntu (`python3-numpy`, ...). Anywhere else, get
MeteorLink, then install them in a virtual environment of its own:

```bash
git clone https://github.com/kouchy/meteorlink
cd meteorlink
python3 -m venv ~/.venvs/meteorlink
~/.venvs/meteorlink/bin/pip install -r requirements.txt
```

`requirements.txt` says what each package is for: [Cameras and dependencies](cameras.md#python-packages). Python
3.14 or newer reads the compressed segments without any extra package.
