---
title: Installer reference
---

# Installer reference

The scripts of `install/`, in full: every step, every option, what a run records and how to undo it. To install a
machine, start with the guides: [the field machine](install-campaign.md) or [a Catalog server](install-catalog.md). The
scripts are written for **Ubuntu 26.04**, Desktop and Server, on x86-64 and 64-bit ARM; elsewhere they warn that the names of
the packages and of the services may differ ([tested systems](install.md)).

## At a glance

The options of `install/install.sh`:

| Option | What it does |
|---|---|
| `--profile campaign` or `catalog` | which machine is installed: the one with the camera(s), or a server of the Catalog. Remembered for the next run |
| `--check` | changes **nothing**, never calls sudo: one line per step with its state. Exit code 1 when a required step is missing or differs |
| `--check --sudo` | the same, and reads with sudo the few files a user cannot read (still read-only) |
| `--only id1,id2` | these steps only, in the order of the table below |
| `--dry-run` (`-n`) | prints every command a run would make, runs none, writes nothing |
| `--yes` (`-y`) | no question: every answer is its default. On a first run it needs `--profile`. Never runs a dangerous step, never gives a secret |
| `--optional` | proposes the optional steps with *yes* as the default; with `--yes`, installs those that are missing |
| `--fmdt-repo URL` | where FMDT is cloned from (default: `https://github.com/alsoc/fmdt.git`, branch `develop`) |
| `-h`, `--help` | the list of the options |

Run it as your user, never as root nor with `sudo`: it refuses. The steps that need root call `sudo` themselves.

What to remember of the table of the steps, further down:

| | Steps |
|---|---|
| **Required**, both profiles | `packages`, `linger`, `service` |
| **Dangerous**: they print a warning, want the word `yes`, and are never run by `--yes` | `chrony-gps`, `network-manager`, `hostname`, `wifi-ap`, `net-roles`, `firewall` |
| **To run again after an update** that changed their source (`--check` then says `differs`) | without root: `decoder`, `basler-build`; with root: `timesource`, `cpu`, `power` |
| **Without root**: the step never calls sudo | `decoder`, `pylon`, `basler-build`, `fmdt-src`, `fmdt-build`, `linger`, `service`, `wifi-ap`, `net-roles`, `bt-audio-user`, `indexer-off` |
| Only with a **graphical interface** | `rdp`, `rfkill-udev`, `audio-greeter`, `indexer-off` |
| Only **without** a graphical interface | `bluetooth`, `audio` |
| With a graphical interface, or after the step `audio` | `bt-audio-user`, `audio-group` |
| Only once NetworkManager sees a **Wi-Fi card** | `wifi-country` |

A step left out of a whole run can still be asked for by its name (`--only`).

A step to run again asks *Reconfigure it?*, and *Replace it?* for each file copied to the system: both default to *no*,
answer `y`. The C module of the Viewer is the usual case. After an update that changed
`meteorlink/recording/fastpix.c`:

```bash
install/install.sh --profile campaign --only decoder
systemctl --user restart meteorlink-campaign.service
```

Until then nothing breaks: the Viewer shows the same images, and Python does what a module that is missing or too old
cannot, more slowly.

## The scripts, in full

What follows is `install/README.md` of the repository, so that the two never disagree.

--8<-- "install/README.md:3:"
