# Installing MeteorLink and the observing chain

This folder sets up, on **Ubuntu 26.04** (Desktop or Server, x86-64 or 64-bit ARM), what was configured by hand on the first machine: MeteorLink itself, and for
the machine with the camera(s) the camera drivers, FMDT, the GPS clock, the Wi-Fi access point, the remote desktop
and the settings that keep a night alive.

| File | Role |
|---|---|
| `install.sh` | installs, step by step; also checks the state of every step without changing anything |
| `uninstall.sh` | removes what `install.sh` put in place, and only that |
| `steps.sh` | the steps themselves (one table, and for each step: check, install, remove); used by the two scripts |

Run them from the folder of MeteorLink (`~/software/meteorlink`), as a user with `sudo` rights, **not as
root** (they refuse). The steps that need root call `sudo` on precise commands, each printed before it runs
(`#` = with sudo, `$` = as the user); the steps that will use sudo are listed at the start of a run.

## Quick start

**Everything, interactively** (the usual way, on a new machine): every step is checked, then you choose for each one
to install it, install it again, or skip it.

```bash
install/install.sh --check --profile campaign     # changes NOTHING: the table of the steps and their state
install/install.sh --profile campaign             # interactive: for each step its state, then install / reinstall / skip
install/install.sh --dry-run --profile campaign   # prints every command that would run, runs none
install/install.sh --yes --profile catalog        # no question: every answer is the default one, which is the safe one
```

**One step, or a few** (the ids are the first column of `--check`, or of the table below):

```bash
install/install.sh --check --only timesource      # the state of this step only
install/install.sh --only timesource              # install this step only (it asks first)
install/install.sh --only gps,chrony-gps          # several steps, in the order of the table
install/uninstall.sh --list                       # what install.sh put in place, step by step
install/uninstall.sh --only timesource            # remove what this step put in place (it asks before each removal)
```

`--dry-run` works with `--only` too: `install.sh --dry-run --only timesource` shows exactly what the step
would do. Nothing is ever replaced or removed without a question, and the default answer is always the one that
keeps what exists.

## Profiles

- **`campaign`**: the machine with the camera(s). Camera drivers (for a Basler: the Pylon SDK), FMDT in real time, GPS and chrony,
  Wi-Fi access point, remote desktop, data disks, no sleep, MeteorLink as a service.
- **`catalog`**: a server that only browses recorded nights. MeteorLink alone: no Pylon, no camera, no GPS, no access
  point. FMDT is optional there (it is only needed to analyse again from the page).

The profile decides which steps are proposed and which ones are required. It is remembered for the next run.

## The steps

`req` = required: MeteorLink does not run without it. `rec` = recommended: proposed with *yes* as the default answer and
installed by `--yes`; without it MeteorLink runs and adapts (the table below says what is then left out). `opt` =
optional: proposed with *no*, unless the machine shows that it is of use (a Basler camera plugged in, a serial device
that may be a GPS receiver). `-` = not proposed for this profile. `root` = uses sudo. The second column gives the
profile `campaign`, then `catalog`.

For Campaign only three steps are required: `packages` (python3), `linger` and `service`. Without FMDT a night is
recorded without detection; without pylon the Basler cameras are not listed; without a GPS the clock follows Internet
servers; `dev/test_bare.py` runs Campaign, and a night, on a machine that has Python alone.

| Step | Campaign / Catalog | What it does, and why |
|---|---|---|
| `packages` | req / req, root | campaign: `python3`, all that Campaign needs to run. catalog: `python3 python3-numpy python3-zstandard python3-lz4 ffmpeg git python3-ldap3` (ldap3: the accounts). |
| `more-packages` | rec / -, root | `python3-numpy python3-zstandard python3-lz4 ffmpeg git udisks2 usbutils v4l-utils iw iproute2 dnsmasq-base`. Without numpy: no sound, images decoded more slowly. Without zstandard: no zstd segment before Python 3.14 (Ubuntu 26.04 has 3.14, zstd is built in). Without lz4: no lz4 segment written; they are still read, slowly. Without ffmpeg: no video, no clip converted, no demo camera, no webcam through ffmpeg. Without git: FMDT is not cloned. Without udisks2: the external disks are not mounted from the page. Without v4l-utils: the controls of a webcam are not set. Without iw, iproute2, dnsmasq-base: the Machine tab reads and changes less of the network. |
| `build-tools` | rec / opt, root | `build-essential cmake libopencv-dev libzstd-dev zlib1g-dev`, to build the Basler driver and FMDT (OpenCV draws the text in the clips; libzstd: the zstd segments of the Basler driver). |
| `decoder` | opt / opt | `cc -O3` of `meteorlink/recording/fastpix.c`: the slow steps of the decoding of a recorded frame and of its sending to the Viewer, in C, with the zstd library when it is there (`libzstd-dev`, step `build-tools`) (proposed by default, and done by `--yes`, when there is a compiler). Without it, or when it does not load, Python does the same work: the same images, more slowly. Run it again after an update that changed `fastpix.c` (`--check` says when the module is older than its source). |
| `pylon` | opt / - | Basler cameras only; proposed by default (and by `--yes`) when one is plugged in. **Checks only** that the Basler Pylon SDK is there (`/opt/pylon/bin/pylon-config`, or `pylon-config` in the PATH; `PYLON_ROOT` for another place). It is under a Basler licence and is never downloaded: the step explains how to get it. |
| `basler-build` | opt / - | Basler cameras only; proposed by default (and done by `--yes`) when the Pylon SDK is there. `make basler_meteor_night` in `drivers/basler/` of MeteorLink, where `campaign.py` looks for it (needs Pylon). |
| `fmdt-src` | rec / opt | `git clone --recurse-submodules` of FMDT (`../fmdt`), branch `develop`. |
| `fmdt-build` | rec / opt | `cmake` with the options of the FMDT README, then `make`: `build/bin/fmdt-detect-opt-no-fail`. |
| `usbfs` | opt / -, root | `usbfs-memory.service`: 1000 MB of usbfs memory at every boot (the 16 MB default cannot stream the USB3 camera). |
| `video-group` | rec / -, root | Adds the user to group `video`: the service of the dashboard opens USB webcams (V4L2 driver) even when nobody is logged in to the desktop. Needs a reboot. |
| `gps` | opt / -, root | `gpsd gpsd-clients`, `/etc/default/gpsd` with the device of the receiver, gpsd enabled. The receiver and its speed are found by listening to the serial devices (`gps_detect.py`, run as root, gpsd stopped meanwhile; nothing is sent to them) and proposed as the answers. |
| `chrony-gps` | opt / -, root | **Dangerous.** `/etc/chrony/conf.d/gps.conf` (GPS through gpsd's shared memory) and `noselect` on the NTP pools: the clock follows the GPS only, as it must in the field, where there is no Internet. The offset of the receiver is `0.0` until it is measured ([how](https://kouchy.github.io/meteorlink/users/install-campaign/#measure-the-offset-of-the-gps)). |
| `timesource` | rec / -, root | The time source (GPS, NTP servers, or none: the clock is then set by hand) chosen from the Machine tab: a program owned by root that this user alone may run, and nothing else. Installing it changes no time source ([detail](#four-steps-in-detail)). |
| `cpu` | rec / -, root | `/usr/local/sbin/meteorlink-cpu` (from `system/`, owned by root), `/etc/polkit-1/rules.d/50-meteorlink-cpu.rules` (this user, and nobody else, may run it through `pkexec`) and `meteorlink-cpu.service`, which sets the choice again at boot. It is how the Machine tab chooses the mode of the processor and its highest frequency. Installing it changes nothing. |
| `power` | opt / -, root | `/usr/local/sbin/meteorlink-power` (from `system/`, owned by root) and `meteorlink-power.service`: measures the power of an Intel or AMD processor (RAPL), of an NVIDIA Jetson or of a Raspberry Pi 5 (its board) every 5 s, or as often as an open page asks (0.5 s at least), for the tile *Power* of Monitor. Linux keeps these measures for root. It changes nothing; the group of the user may only tell it how often to measure. |
| `linger` | req / req | `loginctl enable-linger`: the user's services start at boot and survive the end of every session (else a night can die when the last session closes). |
| `service` | req / req | The service of the profile, a systemd user unit from `system/` with `ExecStart` following where this copy is. Campaign: `meteorlink-campaign.service` (`campaign.py serve`), enabled and started. Catalog: `meteorlink-catalog.service` (`catalog.py serve` on the catalog folder asked for, `~/catalog` by default), enabled and started; without a `catalog.toml` yet, it shows the page of the first installation. |
| `polkit-disks` | rec / opt, root | `/etc/polkit-1/rules.d/50-meteor-disks.rules`: lets this user mount any external disk (never an internal one) without a desktop session: at boot, from SSH, from the Machine tab. |
| `network-manager` | rec / -, root | **Dangerous.** Ubuntu Server only (a desktop has it already): `network-manager`, and `/etc/netplan/90-meteorlink.yaml` (`renderer: NetworkManager`), which takes every interface from `systemd-networkd`. The networks of the other files of netplan are kept. Checked with `netplan get`, never applied: the change is made by the next boot. `wifi-ap` and `net-roles` refuse to run before. |
| `polkit-net` | rec / -, root | `/etc/polkit-1/rules.d/50-meteorlink-network.rules`: lets this user change the network through NetworkManager without a password, also without a desktop session (from SSH, from the service of Campaign): `network-control`, `settings.modify.system` / `.own`, `enable-disable-network` / `-wifi`, `wifi.scan`, `wifi.share.protected` / `.open`, `checkpoint-rollback` (a change undone by itself unless it is confirmed). Never `settings.modify.hostname`. It is what the Machine tab needs to change the role of an interface. Test: `nmcli general permissions`. |
| `sleep-off` | rec / opt, root | Masks `sleep`, `suspend`, `hibernate`, `hybrid-sleep`: nothing inhibits sleep during a night. |
| `power-key` | rec / -, root | A short press of the power button does nothing, in the system, on the login screen and in the desktop sessions. Needs a reboot ([detail](#four-steps-in-detail)). |
| `hostname` | rec / -, root | **Dangerous.** The name of the machine (proposed: `meteorlink`; lower case letters, digits, dashes), set with `hostnamectl` and given to `127.0.1.1` in `/etc/hosts`. It is how a computer or a phone on its networks reaches it: `http://NAME.local` for the dashboard, `ssh USER@NAME.local`; the Wi-Fi network of `wifi-ap` takes this name by default. An existing Wi-Fi network is not renamed: the step prints the `nmcli` command that does it. Uninstalling gives the former name back. Where `cloud-init` is (Ubuntu Server), it is switched off (`/etc/cloud/cloud-init.disabled`): it could give the former name back at a next boot. |
| `ssh` | rec / opt, root | `openssh-server`, enabled. |
| `rdp` | opt / -, root | Only on a machine with a graphical interface (`gnome-shell` or `gdm3` installed): left out elsewhere. GNOME Remote Desktop in system mode (RDP; GNOME is Wayland only, so no VNC / xrdp). Asks for the RDP user name and password. |
| `wifi-country` | opt / -, root | The country the Wi-Fi radio is used in, set at every boot: its channels, its power, the 5 GHz band for the access point. Restart the machine afterwards ([detail](#four-steps-in-detail)). |
| `wifi-ap` | opt / - | **Dangerous.** A NetworkManager connection in access point mode, started at boot: the machine is reached in the field through its own Wi-Fi network. Asks for the interface, the name of the connection, the SSID, the address and the passphrase. Through SSH it needs `polkit-net` first. A network served needs `dnsmasq` (`dnsmasq-base`), which comes with `more-packages`: the step says so when it is missing. |
| `net-roles` | opt / - | **Dangerous.** The role of each network interface (it serves a network or is a client of one), and the way back in, an interface the Machine tab never changes ([detail](#four-steps-in-detail)). |
| `mdns` | rec / -, root | `avahi-daemon`, on every network of the machine (the Wi-Fi, the cables, a phone shared by USB), in IPv4 (`use-ipv6=no`, `publish-aaaa-on-ipv4=no` in `/etc/avahi/avahi-daemon.conf`; the file of the package is kept aside). The `allow-interfaces` line of a former version (Wi-Fi only) is removed. |
| `http-port` | rec / -, root | `/etc/meteorlink/http-redirect.nft` loaded at boot by `meteorlink-http.service`: port 80 of this machine, from every network, is sent to the port of the dashboard (nftables, a table of its own; the web sites the devices of a network it serves open through it are not touched; the dashboard keeps its port and needs no right). `http://NAME.local` then works without `:8765`. |
| `firewall` | opt / opt, root | **Dangerous.** Only when `ufw` is active: offers to open, one by one, the ports of the dashboard, SSH and RDP (Catalog: 80 and 443, those of the front server). Nothing to do on a default Ubuntu (ufw inactive). |
| `bluetooth` | opt / -, root | Only on a machine **without** a graphical interface (a desktop has all of it). Package `bluez`, `bluetooth.service` enabled: the section Bluetooth of the Machine tab appears, to search and pair a keyboard, a mouse or a speaker. |
| `audio` | opt / -, root | Only on a machine **without** a graphical interface. Packages `pipewire pipewire-bin wireplumber libspa-0.2-bluetooth`, the PipeWire and WirePlumber services of the user started, and the file of `bt-audio-user`: the machine plays the alerts. A Bluetooth speaker also needs the step `bluetooth`; the HDMI output or a USB sound card also need `audio-group` and a reboot. |
| `rfkill-udev` | opt / -, root | This step, `audio-greeter` and `indexer-off`: only on a machine with a graphical interface; `bt-audio-user` and `audio-group`: with one, or after the step `audio`. `/etc/udev/rules.d/71-rfkill-plugdev.rules`: `/dev/rfkill` to group `plugdev`, so that the Bluetooth panel works in a remote session. |
| `bt-audio-user` | opt / - | `~/.config/wireplumber/.../51-bluez-no-seat.conf`: Bluetooth audio for a session without a local seat. |
| `audio-greeter` | opt / -, root | WirePlumber of the login screen: no Bluetooth, no sound card, so that the user's remote session gets them. |
| `audio-group` | opt / -, root | Adds the user to group `audio` (jack / HDMI outputs in a remote session). Needs a reboot. |
| `indexer-off` | opt / opt | Masks the GNOME file indexer (`localsearch-3`), as the switch of the Machine tab does. |

### Four steps in detail

**`timesource`** puts in place, from `system/`:

- `/usr/local/sbin/meteorlink-timesource`, owned by root, and the package `pkexec`;
- `/etc/polkit-1/rules.d/50-meteorlink-timesource.rules`: this user, and nobody else, may run that program through
  `pkexec` without a password, as root and as nobody else (the rule checks the target user too). The program accepts
  nothing but the choice of the time source and, when that choice is *manual* (no source is followed), a number of
  seconds to move the clock by: whoever may use the Machine tab may then set the clock of the machine;
- `/etc/NetworkManager/dispatcher.d/20-chrony-dhcp`: the NTP servers a network gives through DHCP are written
  `noselect`, only watched.

Installing it changes no time source and no clock. Test: `pkexec /usr/local/sbin/meteorlink-timesource check`. Removing it offers to
put chrony back on the GPS with the servers of Ubuntu.

**`power-key`**: in the field the button is pressed by mistake, and GNOME switches the machine off 60 s later. The step
tells three programs to do nothing:

- logind: `/etc/systemd/logind.conf.d/50-meteorlink-power-key.conf`;
- the desktop sessions: `/etc/dconf/db/local.d/50-meteorlink-power-key`, with `/etc/dconf/profile/user` reading
  `system-db:local`;
- the login screen: `/usr/share/gdm/dconf/95-meteorlink-power-key`, compiled by gdm3.

It needs a reboot: the login screen running since the boot keeps its settings, and it is the one that answers the
button, even under an open desktop session. Switch off from the menu or with `systemctl poweroff`.

**`wifi-country`** asks for two letters (`METEORLINK_WIFI_COUNTRY`). A unit runs `iw reg set` at every boot, before
NetworkManager. The radio then uses the channels and the power of that country, and the Machine tab offers the 5 GHz
band for the access point when the card allows it.

- It installs the package `wireless-regdb`; `iw` comes with `more-packages`.
- The country proposed is the one of the radio now, else the one of the time zone of the machine; the step is left out
  with `--yes` when there is none.
- Restart the machine afterwards: some radios list the channels of the new country only then.
- A card that takes its rules from the networks around (Intel) does not follow it.

**`net-roles`** asks for the role of each interface, then for the way back in.

| Interface | Role | Means |
|---|---|---|
| Ethernet | `server` | it serves a network: DHCP and NAT (NetworkManager method `shared`); `10.43.0.1/24` proposed for the first port, `10.44.0.1/24` for the second |
| Ethernet | `client` | its address is given by the network, or is a fixed one with its router and name servers |
| Wi-Fi | `ap` | the access point of `wifi-ap` |
| Wi-Fi | `client` | a network chosen among those seen (WPA2 / WPA3 passphrase asked twice, never shown nor stored); the access point takes over when that network is out of reach |
| both | `keep` | left as it is |

- Every question is asked and checked first, and only then are the connections made: an answer refused or a passphrase
  typed wrong leaves nothing changed. An address has its prefix and is apart from the networks the machine is on; a
  network served is private, /16 to /30, as on the Machine tab; `none` drops a router or name servers saved by an
  earlier run.
- A command that fails says what is already in place, and offers to delete what the run made.
- The connections are `meteorlink-<interface>`, started at boot before those of the system (priority 100). Each is
  started now only after the word `yes`.
- Through SSH the step needs `polkit-net` first (NetworkManager cannot ask for a password there), and says so before any
  question.
- A phone shared by USB is not asked about: it is always a client.
- **The way back in** is an interface the Machine tab will never change, so that the machine stays reachable whatever is
  changed there. On a first run the port that serves is proposed, else the access point, else `none`; later the one
  saved, unless it is not an interface any more. It is written to `~/.config/meteorlink/network.toml`, without a second
  question. `--check` says `differs` when the interface saved is gone.

Everything can be changed later from the Machine tab.

Not handled, on purpose: the keyboard layout of the remote session (it depends on the client), the optional nftables
rules that stop the clients of the access point from using the cable of the machine (not persistent by nature), the
RDP client on the other computer.

## Reaching the machine by its name

With the steps `hostname`, `wifi-ap`, `mdns` and `http-port`, a computer or a phone on a network of the machine
(its Wi-Fi, a cable) reaches it by its name: `http://NAME.local` (the dashboard), `ssh USER@NAME.local`. The address
(`http://10.42.0.1:8765`) keeps working, and stays the way in when a device does not resolve the name.

Why mDNS (the `.local` names) and not a DNS server: a device asks a `.local` name to the machines of the network it is
on, by multicast, and only the machine that has the name answers. Nothing is asked to the DNS server of another
network, so a laptop also on a cable, or a phone that keeps its mobile data because the Wi-Fi has no Internet, gets
no conflict and no wrong answer. Apple devices only ever ask `.local` names that way. The name is published on
every network of the machine: its Wi-Fi, an Ethernet port that serves, and also the network of a box or of a lab it is
a client of.

To try once installed, from each kind of device on the Wi-Fi of the machine:

| Device | Try | If it fails |
|---|---|---|
| Mac | `ping NAME.local`, then `http://NAME.local` and `ssh USER@NAME.local` | `dns-sd -G v4 NAME.local` says whether the name is seen |
| iPhone / iPad | `http://NAME.local` in Safari | the address `http://10.42.0.1` |
| Android | `http://NAME.local` in Chrome | depends on the version of Android: the address `http://10.42.0.1` |
| Windows 10 / 11 | `ping NAME.local`, then `http://NAME.local`, `ssh USER@NAME.local` | the address; `Resolve-DnsName NAME.local` |
| Linux | `ping NAME.local` (needs `libnss-mdns`, there by default on Ubuntu) | the address |

On the machine: `avahi-browse -art` (package `avahi-utils`) lists what is published, and
`sudo nft list table ip meteorlink` shows the redirection of port 80.

## How a run behaves

- **Each step is checked first** (`installed`, `missing`, `differs`, or `unknown` when a file cannot be read without
  root), then: *missing* → "Install it?" (default yes for a required or recommended step, no for an optional one); *installed* →
  "Install it again?" (default no); *differs* → the difference is shown, "Reconfigure it?" (default no).
- **Nothing that exists is replaced without a confirmation.** A file that differs from what the script writes is shown
  as a diff, the default answer keeps it, and when it is replaced a backup is made next to it first
  (`<file>.meteorlink-bak-<date>-<time>`). This includes the files that a package brings: on a fresh system
  `/etc/default/gpsd` exists with no device, so `gps` cannot be completed by `--yes`; run it interactively. The same
  for `mdns` (`/etc/avahi/avahi-daemon.conf` of the package).
- **`--yes`** answers every question with its default: installs what is required or recommended and missing, keeps whatever exists,
  skips the optional steps but those of use on this machine (Basler, `gps`, usbfs, `decoder`; `--optional` installs them all but the dangerous ones). It never runs a dangerous step and never gives a secret.
- **Dangerous steps** (`chrony-gps`, `network-manager`, `hostname`, `wifi-ap`, `net-roles`, `firewall`) print a warning and want the word `yes`.
- **Cloned folders** are never cloned again or reset. When the folder exists: keep / pull (fast-forward only) / skip.
  The address is a parameter: `--fmdt-repo` (or `FMDT_REPO`), branch `FMDT_REF` (default `develop`, the branch
  that builds `fmdt-detect-opt-no-fail`). A `git@`
  address needs an SSH key of the machine registered on that server.
- **Secrets** (Wi-Fi passphrase, RDP password) are typed without echo, twice, and are never printed, logged or stored.
  The Wi-Fi passphrase is given to `nmcli` without sudo (the arguments of a sudo command go to the system journal);
  the RDP password is given to `grdctl` on its standard input.
- **Answers that are not secret** (device of the GPS, interface, SSID...) are saved in
  `~/.local/state/meteorlink/install-answers` and proposed again. They can be given in advance:
  `METEORLINK_GPS_DEVICE`, `METEORLINK_GPS_OPTIONS`, `METEORLINK_GPS_OFFSET`,
  `METEORLINK_SERVER_ARGS`, `METEORLINK_AP_IFACE`, `METEORLINK_AP_SSID`, `METEORLINK_AP_NAME`, `METEORLINK_AP_ADDRESS`,
  `METEORLINK_RDP_USER`, `METEORLINK_GREETER_CONFIG`, and for `net-roles`, with the interface name as the system
  writes it, every character that is not a letter or a digit replaced by `_` (`METEORLINK_NET_ROLE_enp86s0`):
  `METEORLINK_NET_ROLE_<iface>`, `METEORLINK_NET_ADDR_<iface>` (a port that serves), `METEORLINK_NET_CLIENT_<iface>`
  (`dhcp` or a fixed address), `METEORLINK_NET_GW_<iface>`, `METEORLINK_NET_DNS_<iface>`, `METEORLINK_NET_SSID_<iface>`,
  `METEORLINK_NET_RESCUE`. Also `METEORLINK_PROFILE`, `METEORLINK_MACHINE_NAME` (`hostname`), `METEORLINK_WIFI_COUNTRY` (`wifi-country`), `METEORLINK_CATALOG_DIR`
  and `METEORLINK_CATALOG_ARGS` (the service of the Catalog), `METEORLINK_WORKSPACE` (where FMDT is cloned). No machine, user, disk, network or interface name is built in.
- **What was put in place is recorded** in `~/.local/state/meteorlink/install-manifest` (one line per file,
  enabled unit, package, clone...). Something that was already there is not recorded.
- The end of a run lists what was done, skipped, failed, left to do by hand, and what to do next (reboot, log out...).
  Exit code: 0 done, 1 a step failed, 3 a required step is still not installed, 2 refused. A recommended step that is
  not installed is listed in the summary and changes no exit code.

## Checking only

`install.sh --check [--profile campaign|catalog]` prints one line per step (step, required / recommended / optional, state, detail) and exits
with 1 when a required step is missing or differs (the recommended ones are counted in a line of their own). It is read-only by construction: every command that changes
something goes through one function, which refuses to run in this mode; it writes no file, not even a temporary one,
and never calls sudo. What it runs: `dpkg-query -W`, `systemctl is-enabled` / `is-active` (system and `--user`),
`nmcli ... connection show` and `device` (no secret is asked for), `chronyc -n tracking`, `ss -tln`,
`git rev-parse` / `git remote get-url` in the clone of FMDT, `pylon-config --version`, `python3 -B -c 'import numpy'`
(only when the package `python3-numpy` is not installed), `id`, `ls -l /dev/rfkill`, and it reads configuration files.

Two folders cannot be read by a user (`/etc/polkit-1/rules.d`, the configuration of the login screen): their steps
are `unknown`. `install.sh --check --sudo` reads them with `sudo cat` / `sudo test` (printed; still read-only).

The Machine tab of the dashboard checks some of the same settings with the same criteria (sleep targets masked, linger
file, service enabled, group of `/dev/rfkill`, group `audio`, indexer masked, user WirePlumber file). Two differ on
purpose: for the clock the tab looks at what chrony follows *now*, this script at the configuration (the current
reference is in the detail); for the login screen the tab looks for the conflict in the journal, this script at the file.

## Uninstalling

`uninstall.sh` follows the manifest, last installed first, and asks before **each** removal (default: keep; there is
no `--yes`; `--dry-run` shows what would be asked). A file created by `install.sh` is deleted; a file it replaced is put back from its backup; units it
enabled are disabled; packages it installed can be removed (their configuration stays); linger, the masked targets,
the access point, the group membership are undone; the unit of the night runners (`meteorlink-night@.service`,
written by Campaign) is offered too. Deleting a clone, the access point, a connection of `net-roles`, a firewall
rule, the time sources or the file of `network-manager`, and putting the former name of the machine back, want the word
`yes`. The packages of `network-manager` are never removed: the script names the command to type once the machine has
rebooted without them.

Never removed: anything that is not in the manifest (installed by hand, or already there), the Pylon SDK, the backups,
and the **data**: the nights and their `ground_truth.json` on the disks are never touched by
either script. MeteorLink's own state (`~/.local/state/meteorlink`: copies of the ground truth, presets, logs)
is kept too, unless `--purge-data` is given: then each item is offered separately and wants the word `yes`.

## What was tested

`dev/test_install.sh` runs the two scripts in a temporary fake root (`METEORLINK_ROOT`), with a fake home and stub
commands (`apt-get`, `systemctl`, `nmcli`, `git`, `sudo`...): `--check` and `--dry-run` on an empty system leave it
byte-identical; `--yes` for each profile; a second run changes nothing; a file edited by hand is kept; the secrets
appear nowhere; `uninstall.sh` removes the manifest entries and keeps the data and what was there before.
This tests the logic of the scripts, **not** the real commands. Those of the profile `campaign` have run on an ARM
machine with Ubuntu Server 26.04. The steps that need a graphical interface (`rdp`, `rfkill-udev`, `audio-greeter`,
`indexer-off`) could not be tried there: they come from the notes taken when the first machine was configured by hand.
Start with `install.sh --check`, then `--dry-run`.
The scripts need bash only (they also run with the bash 3.2 of macOS, which is how the tests run).
