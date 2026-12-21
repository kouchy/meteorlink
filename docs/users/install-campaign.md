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
    CAM["Camera<br/>(Basler, USB3)"] -->|frames| PC
    GPS["GPS receiver<br/>(USB)"] -->|time| PC
    PC["Field machine<br/>Ubuntu 26.04<br/>MeteorLink Campaign"] -->|raw segments| SSD[("External disk")]
    PC -.->|its own Wi-Fi| PHONE["Phone, laptop<br/>http://NAME.local"]
```

The machine records the camera all night onto an external disk, detects the meteors as they come (FMDT), keeps its
clock on the GPS (no Internet in the field), and serves the dashboard on a Wi-Fi network of its own, so that a phone
or a laptop next to the telescope can watch and drive it.

Every network interface of the machine gets a role, at the installation (step `net-roles`) and later from the
Machine tab:

![The roles of the network interfaces: the Wi-Fi access point and an Ethernet port serve a network; an Ethernet port, the Wi-Fi or a phone shared by USB are clients of one and may bring Internet](../assets/diagrams/network-roles.svg){ width="100%" }

## Before you start

- [ ] A machine with **Ubuntu 26.04** installed (desktop edition), a USB3 port for the camera, and your normal user
      account (with `sudo`).
- [ ] **Internet through a cable** for the installation: packages, the two source repositories, the camera SDK.
      Keep the cable: the Wi-Fi card will become an access point (step 4) and leave any Wi-Fi network it is on.
- [ ] A keyboard and a screen on the machine, or SSH **through the cable** (not through Wi-Fi, for the same reason).
- [ ] An account on the Basler web site to download the camera SDK (free, under the Basler licence).
- [ ] About an hour. Most of it is waiting for FMDT and the acquisition program to build.

!!! tip "Not sure? Nothing below changes anything until you answer *yes*"
    `--check` and `--dry-run` are read-only. Every change asks first, and the default answer is always the one that
    keeps what is there.

## 1. Get MeteorLink

```bash
mkdir -p ~/workspace && cd ~/workspace
git clone https://github.com/kouchy/meteorlink
cd meteorlink
```

Keep this place: the installer puts FMDT next to it (`~/workspace/fmdt`), where MeteorLink looks for it; the
acquisition program of the Basler camera is part of MeteorLink (`drivers/basler/`) and is built where it is. Every command below runs from `~/workspace/meteorlink`.

## 2. Install the camera SDK (by hand)

The Basler pylon SDK cannot be downloaded by a script (its licence asks you to accept it):

1. On the Basler web site, download the **pylon Software Suite for Linux x86 64 bit** (the Debian package).
2. Install it as its `INSTALL` file says. It goes to `/opt/pylon`.
3. Log out and in again (or unplug and replug the camera) so that the rule that gives the camera to your user applies.

Check: `/opt/pylon/bin/pylon-config --version` prints a version. Installed elsewhere? Give its place to the
installer with `PYLON_ROOT=/path install/install.sh ...`.

## 3. See where the machine stands

```bash
install/install.sh --check --profile campaign
```

This changes **nothing**. It prints one line per step: its name, whether the profile requires it, its state, and a
detail. On a fresh machine almost everything is `missing`:

??? example "What a fresh machine looks like"

    ```text
    MeteorLink install: profile campaign, user observer, system Ubuntu 26.04 LTS, dashboard in /home/observer/workspace/meteorlink
    STEP               REQUIRED  STATE      DETAIL
    packages           required  missing    packages to install: python3 python3-numpy ffmpeg git tmux udisks2 usbutils v4l-utils iw iproute2
    build-tools        required  missing    packages to install: build-essential cmake libopencv-dev
    pylon              required  installed  /opt/pylon/bin/pylon-config, version …
    basler-build       required  missing    no /home/observer/workspace/meteorlink/drivers/basler/basler_meteor_night
    fmdt-src           required  missing    no /home/observer/workspace/fmdt (would be cloned from https://github.com/alsoc/fmdt.git, branch develop)
    gps                required  missing    packages missing: gpsd gpsd-clients
    ...
    linger             required  missing    linger is off for observer: the service would not start at boot, and logging out of every session could kill a night
    ...
    wifi-ap            required  missing    no NetworkManager connection in access point mode
    firewall           optional  installed  ufw is not active: no port to open
    ...
    N required step(s) missing or different: install/install.sh --profile campaign (interactive; nothing is replaced without a confirmation)
    ```

| State | Means | What the installation will do |
|---|---|---|
| `installed` | the step is in place | ask whether to install it again (default: no) |
| `missing` | not there yet | ask whether to install it (default: yes if required) |
| `differs` | something is there, but not what the script would write | show the difference, ask whether to replace it (default: no) |
| `unknown` | a file only root can read (the polkit rules of `polkit-disks`, `polkit-net` and `timesource`) | `--check --sudo` reads it (still read-only) |

## 4. Install

```bash
install/install.sh --profile campaign
```

For each step in turn, the script shows its state and asks. Answer with ++enter++ to take the default. When a step
needs root, `sudo` asks for your password once, and every command it runs is printed before it runs.

You will be asked:

| Question | Example answer | Where it comes from |
|---|---|---|
| Device of the GPS receiver | `/dev/serial/by-id/usb-…-if00-port0` | proposed from what is plugged in; the `by-id` name stays the same from one boot to the next |
| Options of gpsd | `-n -s 4800` | the speed of your receiver (the default, 4800 baud, is the one of the receiver of the first machine) |
| Offset of the GPS time | `-0.25` | the delay of the receiver's serial output, in seconds; the default was measured for that same receiver: another one needs its own value |
| Name of this machine | `meteorlink` | how phones and laptops will reach it: `http://meteorlink.local` |
| Extra arguments of `campaign.py serve` | empty | the options of the service ([the list](campaign.md#open-the-page)) |
| RDP user and password (optional step) | your user | to open the desktop of the machine from a laptop |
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

!!! note "A network served needs dnsmasq"
    NetworkManager gives the addresses of a network it serves (the access point, a port that serves) through
    `dnsmasq`. No step installs it: when it is missing the installer says so, with the command
    (`sudo apt install dnsmasq-base`).

??? example "What a step looks like (the GPS)"

    ```text
    [gps] GPS receiver served by gpsd (required)
        missing: /etc/default/gpsd names no device (DEVICES is empty)
        Install it? [Y/n]
        Device of the GPS receiver (a /dev/serial/by-id/ name stays the same from one boot to the next) [/dev/serial/by-id/usb-Some_GPS-if00-port0]:
        Options of gpsd (-n is needed by chrony; -s 4800 = fixed speed of a 4800 baud NMEA receiver) [-n -s 4800]:
        /etc/default/gpsd exists and differs from what this script writes (- existing, + new):
          -DEVICES=""
          +DEVICES="/dev/serial/by-id/usb-Some_GPS-if00-port0"
          +GPSD_OPTIONS="-n -s 4800"
        Replace it (a backup is made next to it first)? [y/N] y
      # sudo cp -p /etc/default/gpsd /etc/default/gpsd.meteorlink-bak-20261219-173522
      # sudo install -m 644 /tmp/meteorlink.vsl4FD/gpsd /etc/default/gpsd
      # sudo systemctl enable gpsd.socket gpsd.service
      # sudo systemctl restart gpsd
    ```

The run ends with a summary: what was done, skipped or failed, and **what to do next** (reboot, check the GPS fix,
log out and in...). Do those, then go on.

!!! tip "Prefer to see everything first?"
    `install/install.sh --dry-run --profile campaign` prints every command the installation would run and runs none.
    One step at a time: `install/install.sh --only gps`.

## 5. Reboot and check again

```bash
sudo reboot
# then, back in ~/workspace/meteorlink:
install/install.sh --check --sudo --profile campaign
```

Every required line should now say `installed`, and the last line *every required step that could be checked is
installed*. `--sudo` lets the check read the polkit rules, which a user cannot read: without it their three steps
stay `unknown`. A line still `missing` or `differs`: run `install/install.sh --only THAT-STEP` and read what it says.

## 6. Open the dashboard

| From | Address |
|---|---|
| the machine itself | `http://localhost:8765/` |
| a phone or laptop on the Wi-Fi of the machine | `http://meteorlink.local/` (the name you chose) |
| the same, when the name does not resolve | `http://10.42.0.1:8765/` |

The dashboard starts by itself at boot (step `dashboard-service`). Then protect it: until an operator password is
set, everyone who opens the page can start and stop a night.

```bash
python3 campaign.py set-operator-password
```

See [operators and observers](multi-user.md#meteorlink-campaign-operators-and-observers).

## 7. Prepare the first night

In the dashboard, tab **Machine**:

1. **[Disks and folders](campaign.md#disks-and-folders)**: plug the external disk in, mount it, and choose the folder where the nights will be
   recorded.
2. **Pre-flight checks**: everything green, or each line says what is missing (GPS fix under an open sky, camera on
   USB, free space for the night).

Then tab **Start**: [the night itself](campaign.md).

## Update

```bash
cd ~/workspace/meteorlink
git pull
scripts/start_dashboard.sh       # restarts the dashboard; never stops a running night
install/install.sh --check       # a new version may bring a new step
```

From a development copy on another computer, `./deploy.sh` sends the working tree to the machine over SSH, restarts
the dashboard and checks that it answers; `./deploy.sh -n` lists what it would send. It refuses while a night runs
(`--force`: a restart never stops a night). The machine (`meteorlink.local` by default), its folder and the address
of the dashboard are given by `HOST`, `DEST` and `URL`, in the environment or in a file `deploy.local` next to the
script, which git ignores (`./deploy.sh --help`). Without `URL` the page is checked at the address the SSH
connection reached, port 8765, whichever network your computer is on; when it does not answer within 40 s the script
says that the page was not checked (the files are copied and the dashboard restarted all the same).

## When something goes wrong

| What you see | Why | What to do |
|---|---|---|
| *run this script as the normal user of the machine, not as root and not with sudo* | the script is run with `sudo` | run it as your user: it calls `sudo` itself where needed |
| `basler-build` is left to do by hand: *the Pylon SDK is missing* | step 2 not done, or the SDK is elsewhere | install the SDK; `PYLON_ROOT=/path` if it is not in `/opt/pylon` |
| `gps` or `mdns` cannot be completed by `--yes` | the package brought a file (`/etc/default/gpsd`, `/etc/avahi/avahi-daemon.conf`) that differs, and `--yes` never replaces a file | run it interactively: `install/install.sh --only gps` (or `mdns`) |
| `cgps -s` shows no fix | the receiver needs an open sky, a few minutes the first time | wait outside; `chronyc sources` must then show `#* GPS` |
| the SSH session froze during `wifi-ap` | the Wi-Fi card became the access point | expected: reconnect through the cable, or join the new Wi-Fi network |
| `http://NAME.local` does not open | the device does not resolve `.local` names (some Android versions), or it is not on the machine's Wi-Fi | use `http://10.42.0.1:8765/` |
| mounting a disk says *NotAuthorized* | no desktop session, and the polkit rule is missing | `install/install.sh --only polkit-disks` |
| the dashboard does not answer after a reboot | the user service is off | `install/install.sh --check --only linger,dashboard-service`, then `systemctl --user status meteorlink-campaign` |

## Undo

`install/uninstall.sh --list` shows what the installer put in place; `install/uninstall.sh` removes it, asking before
each removal. It never touches the recorded nights, nor anything that was there before the installation.
