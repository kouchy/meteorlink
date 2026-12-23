---
title: Install the field machine
---

# Install the field machine (Campaign)

This page takes a fresh Ubuntu machine to a working MeteorLink Campaign, one step at a time. Each step says what to
type, what you should see, and what to do when it does not go as planned. The [reference of the
scripts](install-reference.md) has every detail; you should not need it to get through.

## What you are building

```mermaid
flowchart LR
    CAM["Camera(s)<br/>(Basler, webcam...)"] -->|frames| PC
    GPS["GPS receiver<br/>(USB)"] -->|time| PC
    PC["Field machine<br/>Ubuntu 26.04<br/>MeteorLink Campaign"] -->|raw segments| SSD[("Disk<br/>(internal or external)")]
    PC -.->|its own Wi-Fi AP| PHONE["Phone, laptop<br/>http://NAME.local"]
```

The machine records one or several cameras all night onto a disk, internal or external, and detects the meteors as
they come ([FMDT](https://github.com/alsoc/fmdt)). It keeps its clock on the GPS if there is no Internet in the field, on Internet servers (NTP)
otherwise. It serves the dashboard on a Wi-Fi network of its own (an access point, AP), so that a phone or a laptop
next to the camera can watch and drive it.

Every network interface of the machine gets a role, at the installation (step `net-roles`) and later from the
Machine tab:

![The roles of the network interfaces: the Wi-Fi access point and an Ethernet port serve a network; an Ethernet port, the Wi-Fi or a phone shared by USB are clients of one and may bring Internet](../assets/diagrams/network-roles.svg){ width="100%" }

## Before you start

- [ ] A machine with **Ubuntu 26.04** installed (desktop or [server](#on-ubuntu-server-raspberry-pi-5) edition), a port for each camera (USB 3 for a
      Basler), and a user account with `sudo` rights.
- [ ] **Internet through a cable** for the installation: packages, the two source repositories, the SDK of the
      camera if it needs one.
      Keep the cable: the Wi-Fi card will become an access point (step 4) and leave any Wi-Fi network it is on.
- [ ] A keyboard and a screen on the machine, or SSH **through the cable** (not through Wi-Fi, for the same reason).
- [ ] **`git`** and **Python 3.11 or newer**. Ubuntu 26.04 comes with Python; install `git` if it is missing:
      `sudo apt install git`. The installer brings the rest, compilers included (GCC, make, cmake).
- [ ] Enough room for the nights, on an internal or an external disk: a Basler acA1920-40um in 12 bits writes about
      311 GB per hour before compression ([data rates](cameras.md#basler-cameras)).
- [ ] If you need to connect a Basler camera, an account on the Basler web site to download the camera SDK (free,
      under the Basler licence).

!!! tip "Not sure? Nothing below changes anything until you answer *yes*"
    `--check` and `--dry-run` are read-only. Every change asks first, and the default answer is always the one that
    keeps what is there.

## On Ubuntu Server (Raspberry Pi 5)

Skip this on the desktop edition. Ubuntu Server gives the network to `systemd-networkd`; the access point, the roles of the
interfaces and the Machine tab need NetworkManager. So the installation is done in **two runs with a reboot between
them**:

1. Do steps 1 to 3 below, then hand the network over:

    ```bash
    install/install.sh --profile campaign --only network-manager
    sudo reboot
    ```

    Nothing changes before the reboot. The networks set when the SD card was written (cable, Wi-Fi and its
    passphrase) are kept, but the box may give the machine **another address**: look it up on the page of the box, or
    with a screen and a keyboard (`ip -br addr`).

2. Go on with step 4: `install/install.sh --profile campaign`. The step `network-manager` must now say `installed`.

What is different from a desktop:

- no remote desktop;
- no Bluetooth until the optional step `bluetooth` is installed (`install/install.sh --optional --only bluetooth`):
  it brings BlueZ, and the section Bluetooth of the Machine tab appears, to search and pair a keyboard, a mouse or a
  speaker (a keyboard that asks for a code to be typed is paired with `bluetoothctl` in a terminal);
- no sound on the machine until the optional step `audio` is installed (`--only audio`): it brings PipeWire and
  WirePlumber, and the section Sound of the Machine tab appears. A Bluetooth speaker needs both steps; the HDMI output
  or a USB sound card also need the step `audio-group` and a reboot. Without `audio` the alerts are played by your
  browser only;
- a short press of the power button does nothing; switch the machine off with `sudo systemctl poweroff`;
- the step `hostname` switches off `cloud-init`, which could give the machine its first name back at a next boot;
- FMDT is built by as many compilers as the memory allows (1.5 GB each): count on a longer build.

## 1. Get MeteorLink

```bash
mkdir -p ~/software && cd ~/software
git clone https://github.com/kouchy/meteorlink
cd meteorlink
```

Keep this place: the installer puts FMDT next to it (`~/software/fmdt`), where MeteorLink looks for it. The camera
drivers are part of MeteorLink (`drivers/`), and the one that has to be compiled (Basler) is built there. Every
command below runs from `~/software/meteorlink`; the installation scripts are in its folder `install/`.

## 2. Install the SDK of the camera, if it needs one

A webcam (V4L2) and the demo camera need none: go to step 3.

**Basler cameras.** The pylon SDK cannot be downloaded by a script (its licence asks you to accept it):

1. On the Basler web site, download the **pylon Software Suite for Linux x86 64 bit** (the Debian package), or **ARM 64 bit** for a
   Raspberry Pi.
2. Install it as its `INSTALL` file says. It goes to `/opt/pylon`.
3. Log out and in again (or unplug and replug the camera) so that the rule that gives the camera to your user applies.

Check: `/opt/pylon/bin/pylon-config --version` prints a version. Installed elsewhere? Give its place to the
installer: `PYLON_ROOT=/path`, before the command.

!!! note "No Basler camera?"
    The steps `pylon` and `basler-build` are for Basler cameras only, and optional. The installer proposes them by
    default only when a Basler camera is plugged in (`pylon`) or its SDK is installed (`basler-build`): otherwise
    press ++enter++, the answer is *no*. Campaign then lists no Basler camera, and says nothing about it.

### What is required, and what is not

Three steps are **required**: `packages` (Python), `linger` and `service`. Everything else can be refused, and Campaign
adapts to what the machine has:

| Not installed | What Campaign does |
|---|---|
| FMDT (`fmdt-src`, `fmdt-build`) | the nights are recorded without detection: **No detection** is ticked in Start and cannot be unticked |
| pylon, the Basler driver | no Basler camera is listed; webcams and the demo camera work as usual |
| a GPS (`gps`, `chrony-gps`) | the clock follows Internet servers; the GPS is neither shown nor checked |
| chrony | the clock is not checked: a warning before a night, never a refusal |
| `more-packages` | no sound without numpy, no compressed segment without zstandard or lz4, no video, clip nor demo camera without ffmpeg, no disk mounted from the page without udisks2 |
| `wifi-country` | the Wi-Fi radio follows the rules common to every country, not those of yours; some cards then refuse an access point on the 5 GHz band |
| `audio` (a machine without a graphical interface) | the machine plays no sound: the alerts are played by the browsers |
| `bluetooth` (a machine without a graphical interface) | no Bluetooth keyboard, mouse nor speaker; the section Bluetooth of the Machine tab is not shown |
| `timesource`, `cpu`, `power`, `polkit-disks`, `polkit-net` | their section of the Machine tab only shows, and says which step lets it change things |

The installer marks a step **recommended** when a machine in the field is better with it (the default answer is *yes*),
and **optional** otherwise. The steps of the GPS and of the Basler cameras are optional, and proposed with *yes* when the
machine shows a serial device or a Basler camera.

## 3. See where the machine stands

```bash
install/install.sh --check --profile campaign
```

This changes **nothing**. It prints one line per step: its name, whether it is required, recommended or optional,
its state, and a detail. On a fresh machine almost everything is `missing`:

??? example "What a fresh machine looks like"

    ```text
    MeteorLink install: profile campaign, user observer, system Ubuntu 26.04 LTS, dashboard in /home/observer/software/meteorlink
    STEP               NEEDED      STATE      DETAIL
    packages           required    missing    packages to install: python3
    more-packages      recommended missing    packages to install: python3-numpy python3-zstandard python3-lz4 ffmpeg git udisks2 usbutils v4l-utils iw iproute2 dnsmasq-base
    build-tools        recommended missing    packages to install: build-essential cmake libopencv-dev libzstd-dev zlib1g-dev
    pylon              optional    installed  /opt/pylon/bin/pylon-config, version …
    basler-build       optional    missing    no /home/observer/software/meteorlink/drivers/basler/basler_meteor_night
    fmdt-src           recommended missing    no /home/observer/software/fmdt (would be cloned from https://github.com/alsoc/fmdt.git, branch develop)
    gps                optional    missing    packages missing: gpsd gpsd-clients
    ...
    linger             required    missing    linger is off for observer: the service would not start at boot, and logging out of every session could kill a night
    ...
    wifi-ap            optional    missing    no NetworkManager connection in access point mode
    firewall           optional    installed  ufw is not active: no port to open
    ...
    N recommended step(s) missing or different: MeteorLink runs without them and says what it then leaves out
    N required step(s) missing or different: install/install.sh --profile campaign (interactive; nothing is replaced without a confirmation)
    ```

| State | Means | What the installation will do |
|---|---|---|
| `installed` | the step is in place | ask whether to install it again (default: no) |
| `missing` | not there yet | ask whether to install it (default: yes if required or recommended) |
| `differs` | something is there, but not what the script would write | show the difference, ask whether to replace it (default: no) |
| `unknown` | a file only root can read (the polkit rules of `polkit-disks`, `polkit-net`, `timesource` and `cpu`) | `--check --sudo` reads it (still read-only) |

## 4. Install

```bash
install/install.sh --profile campaign
```

For each step in turn, the script shows its state and asks. Answer with ++enter++ to take the default. When a step
needs root, `sudo` asks for your password once, and every command it runs is printed before it runs.

You will be asked:

| Question | Example answer | Where it comes from |
|---|---|---|
| Device of the GPS receiver | `/dev/serial/by-id/usb-…-if00-port0` | found by listening to the serial devices plugged in; the `by-id` name stays the same from one boot to the next |
| Options of gpsd | `-n -s 9600` | `-s` is the speed found on the receiver; when it was not found, `-n` alone: gpsd looks for the speed itself |
| Offset of the GPS time | `0.0` | the constant error of the receiver, in seconds, a few tenths at most: `0.0` until it is [measured](#measure-the-offset-of-the-gps) |
| Name of this machine | `meteorlink` | how phones and laptops will reach it: `http://meteorlink.local` |
| Extra arguments of `campaign.py serve` | empty | the options of the service ([the list](campaign/index.md#open-the-page)) |
| RDP user and password (optional step, only with a graphical interface) | your user | to open the desktop of the machine from a laptop |
| Wi-Fi interface, network name, address, passphrase | `wlp2s0`, `meteorlink`, `10.42.0.1/24`, 8 to 63 characters | the Wi-Fi network the machine creates for the field |
| Role of each Ethernet port and of the Wi-Fi | `server`, `client` or `keep`; `ap`, `client` or `keep` | what each interface does (the figure above); a port that serves proposes `10.43.0.1/24` |
| The way back in | the port that serves, else the access point | one interface the Machine tab will never change, so that the machine stays reachable |

Answers that are not secret are remembered and proposed again next time. Passwords and passphrases are typed twice,
never shown, never written anywhere.

!!! warning "Five steps want the word `yes`"
    `chrony-gps` (the clock will follow the GPS only), `hostname` (the machine is renamed), `wifi-ap` (the Wi-Fi card
    becomes an access point and **leaves the Wi-Fi network it is on**: an SSH session through Wi-Fi is cut),
    `net-roles` (each connection it makes is started only after it) and `firewall`. Do them from the console or
    through the cable.

??? example "What a step looks like (the GPS)"

    ```text
    [gps] GPS receiver served by gpsd (optional)
        missing: /etc/default/gpsd names no device (DEVICES is empty)
        Install it? [Y/n]
        looking for a GPS receiver on the 1 serial device(s), up to 15 s each (nothing is sent to them)
      # sudo systemctl stop gpsd.socket gpsd.service
        GPS receiver(s) found (device, speed, protocol):
          /dev/serial/by-id/usb-Some_GPS-if00-port0 9600 NMEA
        Device of the GPS receiver (a /dev/serial/by-id/ name stays the same from one boot to the next) [/dev/serial/by-id/usb-Some_GPS-if00-port0]:
        Options of gpsd (-n is needed by chrony; -s SPEED = fixed speed of the receiver, without it gpsd looks for it) [-n -s 9600]:
        /etc/default/gpsd exists and differs from what this script writes (- existing, + new):
          -DEVICES=""
          +DEVICES="/dev/serial/by-id/usb-Some_GPS-if00-port0"
          +GPSD_OPTIONS="-n -s 9600"
        Replace it (a backup is made next to it first)? [y/N] y
      # sudo cp -p /etc/default/gpsd /etc/default/gpsd.meteorlink-bak-20261219-173522
      # sudo install -m 644 /tmp/meteorlink.vsl4FD/gpsd /etc/default/gpsd
      # sudo systemctl enable gpsd.socket gpsd.service
      # sudo systemctl restart gpsd
    ```

The run ends with a summary: what was done, skipped or failed, and **what to do next** (reboot, check the GPS fix,
log out and in...). Do those, then go on.

!!! tip "Prefer to see everything first?"
    `install.sh --dry-run --profile campaign` prints every command the installation would run and runs none.
    One step at a time: `install.sh --only gps`.

## 5. Reboot and check again

```bash
sudo reboot
# then, back in ~/software/meteorlink:
install/install.sh --check --sudo --profile campaign
```

Every required line should now say `installed`, and the last line *every required step that could be checked is
installed*. What you refused stays `missing`: recommended and optional steps are not counted (without a Basler camera,
`pylon` and `basler-build`; without a GPS receiver, `gps` and `chrony-gps`).
`--sudo` lets the check read the polkit rules, which a user cannot read: without it their three steps stay
`unknown`. Another line still `missing` or `differs`: run `install.sh --only THAT-STEP` and read what it says.

### Measure the offset of the GPS

A receiver without a pulse per second gives the time with a constant error of its own (its serial output comes late,
and gpsd corrects some models). It is measured once per receiver, with Internet:

1. In **Machine → Chrony**, choose **Internet** as the time source, and wait 10 minutes with a GPS fix.
2. Read the line `GPS` of `chronyc sources`: the number before the brackets is the error left, for example `+142ms`.
3. Add it, with its sign, to the present offset (here `0.0` + `0.142` = `0.142`): `install/install.sh --only
   chrony-gps`, then type the sum.
4. Choose **GPS** again as the time source.

## 6. Open the dashboard

| From | Address |
|---|---|
| the machine itself | `http://localhost:8765/` |
| a phone or laptop on the Wi-Fi of the machine | `http://meteorlink.local/` (the name you chose) |
| the same, when the name does not resolve | `http://10.42.0.1:8765/` |

The dashboard starts by itself at boot (step `service`). Then protect it: until an operator password is
set, everyone who opens the page can start and stop a night.

```bash
python3 campaign.py set-operator-password
```

See [operators and observers](multi-user.md#operators-and-observers).

## 7. Prepare the first night

In the dashboard, tab **Machine**:

1. **[Disks and folders](campaign/prepare.md#disks-and-folders)**: choose the folder where the nights will be recorded, on an
   internal or an external disk (plug an external one in and mount it first).
2. **Pre-flight checks**: everything green, or each line says what is missing (GPS fix under an open sky, camera
   seen, free space for the night).

Then tab **Start**: [the night itself](campaign/index.md).

## Update

```bash
cd ~/software/meteorlink
git pull
scripts/start_dashboard.sh       # restarts the dashboard; never stops a running night
install/install.sh --check       # a new version may bring a new step
```

## When something goes wrong

| What you see | Why | What to do |
|---|---|---|
| *run this script as the normal user of the machine, not as root and not with sudo* | the script is run with `sudo` | run it as your user: it calls `sudo` itself where needed |
| `basler-build` is left to do by hand: *the Pylon SDK is missing* | step 2 not done, or the SDK is elsewhere | install the SDK, `PYLON_ROOT=/path` if it is not in `/opt/pylon` |
| `gps` or `mdns` cannot be completed by `--yes` | the package brought a file (`/etc/default/gpsd`, `/etc/avahi/avahi-daemon.conf`) that differs, and `--yes` never replaces a file | run it interactively: `install.sh --only gps` (or `mdns`) |
| `cgps -s` shows no fix | the receiver needs an open sky, a few minutes the first time | wait outside; `chronyc sources` must then show `#* GPS` |
| the SSH session froze during `wifi-ap` | the Wi-Fi card became the access point | expected: reconnect through the cable, or join the new Wi-Fi network |
| `http://NAME.local` does not open | the device does not resolve `.local` names (some Android versions), or it is not on the machine's Wi-Fi | use `http://10.42.0.1:8765/` |
| mounting a disk says *NotAuthorized* | no desktop session, and the polkit rule is missing | `install.sh --only polkit-disks` |
| the dashboard does not answer after a reboot | the user service is off | `install.sh --check --only linger,service`, then `systemctl --user status meteorlink-campaign` |

## Undo

`uninstall.sh --list` shows what the installer put in place; `uninstall.sh` removes it, asking before
each removal. It never touches the recorded nights, nor anything that was there before the installation.
