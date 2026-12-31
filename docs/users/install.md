---
title: Installation
---

# Installation

MeteorLink supports **Ubuntu 26.04**, in its **Desktop** and **Server** editions, on **x86-64** and on **64-bit ARM**
machines.

!!! warning "Tested on Ubuntu 26.04 only, for now"
    The installer, `install/install.sh`, is written for Ubuntu 26.04: the names of the packages and of the services, and
    the settings it changes, are those of this version. Nothing ties MeteorLink itself to it, and it may well work on
    another version of Ubuntu or another Linux, but nobody has tried: there the installer says that it does not know the
    system, some of its steps may fail, and you may have to do them by hand. MeteorLink needs Python 3.11 or newer
    (Ubuntu 26.04 brings 3.14).

## Which page is for you?

| You have | You want to | Follow |
|---|---|---|
| a machine with **Ubuntu 26.04**, Desktop or Server | record cameras | [Install the field machine](install-campaign.md) |
| an **Ubuntu 26.04 server** that can read the recordings (a lab server, a NAS) | publish the nights as datasets | [Install a Catalog server](install-catalog.md) |
| a **Raspberry Pi 5** and its card, still empty | record cameras, from the very first step | the tutorial [Raspberry Pi 5, step by step](install-rpi5.md) |
| any computer (Linux, macOS, Windows) | read the files yourself, without the web applications | [The Python package](python.md) |
| a machine already installed | look up a step, an option, or undo | [Installer reference](install-reference.md) |

These installations use the same script, `install/install.sh`, with a **profile**: `--profile campaign` for the machine
with the camera(s), `--profile catalog` for a server of the Catalog.

## Which machine

MeteorLink Campaign is the same program on every processor. Python does most of the work, and what is compiled (FMDT, the
Basler driver, the small C module of the Viewer) is built on the machine itself by the installer. It was tested on:

| Processor | Examples | What to know |
|---|---|---|
| **x86-64** | an Intel mini PC | recorded the Geminids 2026 with a Basler camera |
| **64-bit ARM** (ARMv8, ARMv9) | a small board, such as a Raspberry Pi 5 | the nights recorded so far are those of the demo camera (2048 × 1536 at 25 frames/s, with the detection, nothing dropped): no real camera has recorded a whole night on ARM yet |

What a machine needs to record a camera all night:

- **USB 3**, fast enough for the camera and for the disk of the nights;
- **4 cores** quick enough to detect the meteors as they come ([FMDT](https://github.com/alsoc/fmdt)) and to compress the
  frames on the fly, both at the rate of the camera;
- a **Wi-Fi card that can be an access point**, to follow the night from a phone in the field;
- an **Ethernet** port (1 Gbit/s), for the installation and to copy the nights.

A **Raspberry Pi 5** with 8 GB of memory is a typical ARM machine that is powerful enough: it has all of the above, for a
small price. It has [a tutorial of its own](install-rpi5.md); the other pages are the same for
every machine.

Two things depend on the machine:

- a Basler camera needs the pylon SDK of its processor, **x86 64 bit** or **ARM 64 bit**; the installer says which one;
- the USB ports of a small board may give too little current for a disk and a camera together: use a **USB hub with its
  own power supply**.

## Desktop or Server edition

Both editions of Ubuntu 26.04 are supported, with the same features for the nights. The installer sees which one it is on
and leaves out the steps that make no sense there.

| | Ubuntu Desktop | Ubuntu Server |
|---|---|---|
| Installation | one run of the installer, then a reboot | **two runs, with a reboot between them**, then a reboot ([how](install-campaign.md#on-ubuntu-server)) |
| Network | NetworkManager is there already | the network is handed over to NetworkManager by the step `network-manager`: the access point and the Machine tab need it |
| Access to the machine | screen and keyboard, SSH, or its remote desktop (optional step `rdp`) | screen and keyboard, or SSH |
| Sound of the machine | there already | with the optional step `audio`; else your browser plays the alerts |
| Bluetooth | there already | with the optional step `bluetooth` |
| File indexer | GNOME has one, which reads the disks during a night: the optional step `indexer-off` stops it | none |
| Resources | the graphical interface takes some memory and processor | more is left for the night: the better choice for a small machine |

The installer itself was run on Ubuntu Server. The first machine, on Ubuntu Desktop, was set up by hand before the
installer existed: the steps for the graphical interface come from it and have not been run by the installer on a real
machine yet. `--check` and `--dry-run` show what they would do.

In both cases the dashboard is a web page: it is used from the browser of a phone or of another computer, and the machine
needs no screen.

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
