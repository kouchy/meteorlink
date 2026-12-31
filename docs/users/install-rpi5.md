---
title: Raspberry Pi 5, step by step
---

# MeteorLink Campaign on a Raspberry Pi 5, step by step

This page takes an empty Raspberry Pi 5 to a first night seen in your browser, with the **demo camera** (videos played
as a camera): no real camera is needed to get there. Every step says what to type, what you should see, and how to
check that it worked. Nothing here asks you to know Linux; if you do, the shorter page
[Install the field machine](install-campaign.md) says the same for any machine.

The Raspberry Pi 5 is one example of a small ARM machine that is enough for MeteorLink Campaign: two USB 3 ports for the
disk and the camera, a Wi-Fi that can be an access point, Gigabit Ethernet, and four cores that detect and compress
at the rate of the demo camera. Another machine, of any kind: [which machine](install.md#which-machine).

!!! info "What was tried, and what was not"
    **Tried**: a Raspberry Pi 5 with 8 GB of memory, Ubuntu Server 26.04 LTS (64-bit), Campaign installed with
    `install/install.sh --profile campaign`, FMDT built by the installer, nights of the demo camera (2048 × 1536,
    25 frames/s, compressed with zstd) recorded on an external USB SSD (exFAT), and the Viewer following the running
    night at the rate of the camera through Wi-Fi, with a compact transfer of the images. The camera and the disk
    held 25 frames/s with the detection running (without the clips of the meteors), nothing was dropped, and the
    processor was about half busy. The videos compress far better than a real sky: do not read these numbers as a
    promise for a real camera.

    **Not tried**: a night of a real camera on the Pi. No Basler camera has recorded on it together with the USB SSD.
    An earlier trial ended with a power problem on the USB ports: hence the [powered hub](#what-you-need) below,
    recommended for a disk and a camera together. Only this configuration was tried: this page says nothing of another
    board, nor of the Desktop edition of Ubuntu on a Pi.

The ten steps, in one picture: the first row prepares the Pi, the second installs MeteorLink and uses it. The blue
boxes are runs of the installer.

![The ten steps: write the card, first boot, update, get MeteorLink, hand the network to NetworkManager and reboot; then install, reboot and check, open the dashboard, choose the folder of the nights on the SSD, first night with the demo camera](../assets/diagrams/install-rpi5-route.svg){ width="100%" }

## What you need

| Item | Why |
|---|---|
| **Raspberry Pi 5, 8 GB** | the board that was tried |
| **Its official power supply** (USB-C, 5 V, 5 A) | for all the USB ports together, Campaign counts 1.6 A with a supply that announces 5 A, and 0.6 A with another one |
| **A cooler with a fan** | the detection and the compression keep the processor busy all night |
| **A microSD card** | the system, MeteorLink and FMDT. Not the nights |
| **An external USB SSD** | the nights. A camera writes hundreds of GB per night ([data rates](cameras.md#basler-cameras)); the SSD tried is formatted in exFAT |
| **A powered USB hub** (one with its own power supply) | recommended as soon as a disk **and** a camera are plugged in: together they may ask more current than the ports of the Pi give |
| **An Ethernet cable to your Internet box** | Internet during the installation. The Wi-Fi of the Pi will become its own network |
| A computer with a card reader | to write the card, then to type the commands through SSH |
| *Optional*: a USB GPS receiver | the time, on a site without Internet ([Time in MeteorLink](time.md)) |
| *Optional*: a camera | none is needed for this page; then see [Cameras and dependencies](cameras.md) |

How it all plugs together. Look at the right: the disk and the camera go through the hub, which has its own power
supply; the phone or the laptop reaches the Pi through the Wi-Fi network the Pi makes.

![The Raspberry Pi 5 in the middle; on its left its power supply, the microSD card, a cable to the Internet box for the installation and an optional USB GPS receiver; on its right a powered USB hub with the USB SSD of the nights and the camera; below, a phone or a laptop on the Wi-Fi access point of the Pi](../assets/diagrams/install-rpi5-hardware.svg){ width="100%" }

## 1. Write the system on the card

On your computer, install **Raspberry Pi Imager** (from the Raspberry Pi web site) and put the microSD card in the
reader. The screens below are those of the Imager, not ours: their names may change from one version to the next.

1. **Device**: Raspberry Pi 5.
2. **Operating system**: *Other general-purpose OS* → *Ubuntu* → **Ubuntu Server 26.04 LTS (64-bit)**.
3. **Storage**: the microSD card.
4. When the Imager offers to **customise the system**, accept and set:
    - a **user name** and a **password**. Remember them: you log in with them, and `sudo` asks for the password;
    - **SSH** enabled, with the password;
    - the Wi-Fi: **leave it empty** and use the Ethernet cable. A Wi-Fi network set here works at first, but step 6
      turns the Wi-Fi of the Pi into an access point, and a connection through it is then cut;
    - the name of the machine: any. The installer proposes `meteorlink` at step 6.
5. Write the card.

**Check**: the Imager says the card was written. Put it in the Pi.

## 2. First boot, first connection

1. Plug the Ethernet cable between the Pi and your box, then the power supply. Nothing else yet: no disk, no camera.
2. Wait a few minutes: the first boot is longer, the system sets itself up.
3. Find the address of the Pi: in the page of your box (the list of the devices), or with a screen and a keyboard on
   the Pi (log in, then `ip -br addr`).
4. From your computer, with your user name and that address:

    ```bash
    ssh USER@ADDRESS
    ```

    The first time, `ssh` asks *Are you sure you want to continue connecting*: type `yes`. Then type the password of
    step 1: **nothing shows while you type it**, this is normal. `sudo` does the same below.

**Check**: you get a prompt on the Pi, and these two commands answer `aarch64` and `Ubuntu 26.04` (with or without
a third number):

```bash
uname -m
grep PRETTY_NAME /etc/os-release
```

**If not**: `ssh` does not answer in the first minutes, wait and try again. *Permission denied*: the user name or the
password is not the one given to the Imager; when in doubt, write the card again.

## 3. Update the system

```bash
sudo apt update
sudo apt full-upgrade
sudo apt install git
sudo reboot
```

If `apt` says that another process holds its lock, the system is updating itself: wait a few minutes and try again.
The connection is cut by the reboot: connect again with `ssh` a minute later.

**Check**: `git --version` prints a version.

## 4. Get MeteorLink and look at the machine

```bash
mkdir -p ~/software && cd ~/software
git clone https://github.com/kouchy/meteorlink
cd meteorlink
install/install.sh --check --profile campaign
```

Keep this place: the installer puts FMDT next to it (`~/software/fmdt`), where MeteorLink looks for it. Every command
below is typed in `~/software/meteorlink`, unless a step starts with another `cd`.

`--check` changes **nothing** and never calls `sudo`. It prints one line per step of the installation: its name,
whether it is required, recommended or optional, its state and a detail.

**Check**: the first line names your user and `Ubuntu 26.04`; most steps say `missing`, which is expected on a new
system.

## 5. First run: hand the network to NetworkManager

Ubuntu Server gives the network to `systemd-networkd`. The access point of the Pi, the roles of its interfaces and the
Machine tab of Campaign need NetworkManager. One step makes the change, and the change needs a reboot: this is why the
installation is done in **two runs**.

```bash
install/install.sh --profile campaign --only network-manager
```

This is what a step of the installer looks like: its name and title, its state, then a question.

```text
[network-manager] NetworkManager in charge (…) (recommended, dangerous)
    missing: package network-manager missing (…)
    DANGER: at the next boot the network of this machine is run by
    NetworkManager instead of systemd-networkd. […]
    Install it? Type yes to go on:
```

1. Type `yes` in full (the step is one of the *dangerous* ones: ++enter++ alone refuses it).
2. `sudo` asks for your password. Every command is printed before it runs: `#` with sudo, `$` as your user.
3. Read the summary. It says that the state of the step *is now 'differs'*, and lists it among the steps *that are not
   installed*. **This is expected**: the change waits for the reboot.
4. Reboot:

    ```bash
    sudo reboot
    ```

Nothing changes before the reboot. After it, the box may give the Pi **another address**: look it up again as in
step 2, and connect with `ssh`.

**Check**: this line says `installed`, with *NetworkManager is in charge of the Ethernet and Wi-Fi interfaces*:

```bash
cd ~/software/meteorlink
install/install.sh --check --profile campaign --only network-manager
```

**If not**: `differs` means that the Pi has not rebooted since. `missing` means that the step was refused: run it again,
and type the whole word `yes`. No address to be found: a screen and a keyboard on the Pi, then `ip -br addr`.

## 6. Second run: install

A GPS receiver, if you have one, is plugged in **now**: the installer proposes its two steps when it sees it. Then:

```bash
install/install.sh --profile campaign
```

The installer goes through its steps in order. For each one it shows the state, then asks. Three kinds of answers:

| You see | Answer | Means |
|---|---|---|
| `[Y/n]` or `[y/N]` | ++enter++ takes the capital letter; or `y`, `n` | the default is *yes* for a missing step that is required, recommended, or of use on this machine (a GPS receiver is seen); *no* for the others and for what is already there |
| `Type yes to go on:` | the whole word `yes`, or ++enter++ to refuse | a dangerous step: it says first what may be cut |
| a question with `[a value]` | ++enter++ takes the value shown; or type yours | a name, an address, a device |

When a file of the system exists and differs from what the step writes, the difference is shown and the installer asks
*Replace it (a backup is made next to it first)?* with **no** as the default. Answer `y`. It happens for `/etc/hosts`
(step `hostname`), for the configuration of Avahi (step `mdns`) and, with a GPS, for `/etc/default/gpsd` (step `gps`) and
the servers of chrony (step `chrony-gps`).

What to answer on the Pi, step by step:

| Step | Answer | What it brings |
|---|---|---|
| `packages`, `more-packages`, `build-tools` | ++enter++ | Python, numpy, ffmpeg (the demo camera needs it), the compilers |
| `decoder` | ++enter++ | a small C module that prepares the images of the Viewer: on this Pi a frame of 2048 × 1536 is decompressed and checked in about 5 ms, against 17 ms without it |
| `pylon`, `basler-build`, `usbfs` | ++enter++ (*no*) | Basler cameras only: see [Going further](#going-further) |
| `fmdt-src`, `fmdt-build` | ++enter++ | FMDT, the detection. The build is long on a Pi. Come back to it: the next steps ask questions, and `sudo` may want your password again |
| `video-group` | ++enter++ | USB webcams opened by the service |
| `gps`, `chrony-gps` | ++enter++ (*no*) without a receiver | the clock then follows Internet servers. With a receiver: ++enter++ for `gps`, the word `yes` for `chrony-gps`, then [the questions](install-campaign.md#4-install) |
| `timesource`, `cpu` | ++enter++ | the time source and the speed of the processor, chosen from the Machine tab |
| `power` | **`y`** | the watts of the board in the *Power* tile of Monitor. Optional, so its default is *no* |
| `linger`, `service` | ++enter++; extra arguments: ++enter++ (none) | the dashboard starts at boot, and a night survives the end of your SSH session |
| `polkit-disks`, `polkit-net`, `sleep-off`, `power-key` | ++enter++ | the SSD mounted and the network changed from the page; no sleep; a short press of the power button does nothing |
| `network-manager` | ++enter++ (*no*: it is installed) | done at step 5 |
| `hostname` | `yes`, then ++enter++ for `meteorlink`, then `y` for `/etc/hosts` | the name of the Pi: `http://meteorlink.local` |
| `ssh` | ++enter++ | the SSH server you already use |
| `wifi-country` | **`y`**, then the two letters of your country | the channels and the power your country allows; needed by some cards for a 5 GHz access point |
| `wifi-ap` | `yes`, then the questions below | the Wi-Fi network of the Pi |
| `net-roles` | `yes`, then the questions below | what each interface does, and the way back in |
| `mdns` | ++enter++, then `y` to replace the file | the name `meteorlink.local` answered on every network of the Pi |
| `http-port` | ++enter++ | `http://meteorlink.local` without `:8765` |
| `firewall` | ++enter++ | nothing to do: the firewall of Ubuntu (`ufw`) is not active |
| `bluetooth`, `audio` | ++enter++ (*no*), or `y` | a Bluetooth keyboard or speaker; the sounds played by the Pi itself. Without `audio`, your browser plays the alerts |

**The questions of `wifi-ap`.** ++enter++ takes each proposed value: the Wi-Fi interface (`wlan0`), the name of the
network (the name of the machine), the name of the connection (`meteorlink-ap`), the address of the Pi on that network
(`10.42.0.1/24`). Then choose a **passphrase** of 8 to 63 characters, typed twice and never shown: you will type it
on your phone. Last, *Start the access point now?* wants the word `yes`; ++enter++ leaves it for the next boot.

*The two entries differ* or *it must have 8 to 63 characters*: the step says FAILED and the run goes on. Let it finish,
then do the two steps again: `install/install.sh --profile campaign --only wifi-ap,net-roles`.

**The questions of `net-roles`.**

1. *Ethernet eth0 … Role (server/client/keep)*: ++enter++ (`keep`). The cable stays a client of your box.
2. *Wi-Fi wlan0 … Role (ap/client/keep)*: type `ap`. The access point is the one `wifi-ap` just made.
3. *Interface kept as the way back in*: ++enter++ takes the access point. The Machine tab will then never change the
   Wi-Fi of the Pi, so that you can always come back through it. Type `none` instead if you want to change the access
   point from the page later (its band, its channel): a change made there is undone by itself after 2 minutes unless
   you keep it. You can also change your mind later
   ([Change the way back in](campaign/prepare.md#change-the-way-back-in)).

The run ends with a **Summary**: what was done, skipped or failed, then **What to do next**. Read it: it lists the
reboot, and the test of each thing installed.

!!! tip "You can stop and come back"
    Answering *no* skips a step and changes nothing. Run `install/install.sh --profile campaign` again at any time: the
    steps in place are left alone (*Already installed. Install it again?* defaults to *no*), and your answers that are
    not secret are proposed again. One step alone: `install/install.sh --profile campaign --only power`.

## 7. Reboot and check

```bash
sudo reboot
```

Connect again, by the name this time (the address still works):

```bash
ssh USER@meteorlink.local
cd ~/software/meteorlink
install/install.sh --check --sudo --profile campaign
```

`ssh` asks its *yes/no* question again, because the name is new to your computer: type `yes`.

`--sudo` lets the check **read** four rules a user cannot read (it still changes nothing); without it the steps
`polkit-disks`, `polkit-net`, `timesource` and `cpu` say `unknown`.

**Check**: the last line is *every required step that could be checked is installed*, and the steps you accepted say
`installed`:

??? example "What the check prints on the Pi (shortened)"

    ```text
    STEP        NEEDED      STATE     DETAIL
    packages    required    installed packages python3
    decoder     optional    installed …/fastpix.so
    fmdt-build  recommended installed …/fmdt-detect-opt-no-fail
    power       optional    installed meteorlink-power.service (…)
    linger      required    installed …/linger/USER
    service     required    installed … enabled, active
    hostname    recommended installed meteorlink: dashboard …
    wifi-ap     optional    installed connection 'meteorlink-ap': …
    mdns        recommended installed meteorlink.local answered …
    http-port   recommended installed port 80 sent to 8765, …
    firewall    optional    installed ufw is not active: …

    every required step that could be checked is installed
    ```

What you refused stays `missing`; a recommended or optional step that is missing stops nothing. A step that says
`missing` or `differs` against your wish: run it alone (`--only THAT-STEP`) and read what it says.

## 8. Open the dashboard

The dashboard started by itself at boot.

| You are | Open |
|---|---|
| on the Wi-Fi of the Pi (network `meteorlink`, your passphrase) | `http://meteorlink.local/` |
| the same, on a device that does not know `.local` names (some Android versions) | `http://10.42.0.1:8765/` |
| at home, on the network of your box, with the Pi on its cable | `http://meteorlink.local/` |

A device on the Wi-Fi of the Pi also reaches Internet through the cable of the Pi, as long as the cable is plugged in.

**Check**: the page shows five tabs: Monitor, Start, Viewer, Logs, Machine. On a phone they are a bar at the bottom of
the screen:

![MeteorLink Campaign on a phone: the Monitor tab, the tabs as a bar at the bottom](../assets/screens/campaign-phone.webp){ width="320" }

**If not**: try `http://ADDRESS:8765/`, with the address you use for `ssh`. It opens: only the name fails on this device,
keep the address. It does not: on the Pi, `systemctl --user status meteorlink-campaign` says why.

**Then protect it.** Until an operator password is set, everyone who opens the page can start and stop a night. On the
Pi:

```bash
python3 campaign.py set-operator-password
```

**And log in**, because the page now takes everyone for an *observer*, you included: the Start tab is hidden and the
Machine tab has no settings. Steps 9 and 10 need an operator:

1. In the header of the page, click the button that reads *observer* (on a phone, only its icon and a number show), then
   **Log in as operator…**.
2. Type the **Operator password** and **Your name** (any; it signs your labels), then click **Log in**.

**Check**: the button reads your name, and the Start tab is there. Log in again after each restart of the dashboard or
of the Pi ([operators and observers](multi-user.md#operators-and-observers)).

## 9. Choose where the nights go

Plug the SSD into a **blue** (USB 3) port of the Pi, or into the powered hub. In the dashboard, open
**Machine → Disks and folders**:

1. Under **External disks**, click **Mount** on the line of the SSD, and tick **automatic** (column *mount by
   itself*): it will be mounted at every boot and whenever it is plugged in.
2. Under **Folders of the nights**, click **Add a folder…**. In the window, go to the SSD, type a name for a new
   folder, **Make it here**, then **Use this folder**.
3. Nothing more: the first folder added is the one Start records in. A **green star** at the start of its line says so.
   If you add others later, click the star button of the one you want (it needs *write* ticked).
4. In the section **Site**, further down the tab, choose the **Time zone** of where you observe and click
   **Save**. A night is named after the date of its evening there; without a choice the zone of the Pi counts (often
   UTC): the note beside the field says which one is used.

The picture shows a Pi with two folders. The second one has the green star; the first has no star, because *write* is
not ticked: the Viewer reads it, Start never records in it. The disk is mounted, so its button is **Unmount**.

![Machine, Disks and folders: two folders of the nights, the one Start uses with a green star; the external disk, mounted, with automatic ticked and the button Unmount](../assets/screens/campaign-machine.webp){ width="100%" }

Campaign mounts the disk under `/run/media/USER/<label of the disk>`. It knows the disk by its identity, not by the
port: plug it in elsewhere, the folder is found again.

**Check**: the line of the folder says `ok` with its free space, and **Machine → Pre-flight checks** shows the folder
of the nights writable, with the hours it holds.

**If not**: no **Mount** nor **Add a folder…** button, you are an observer: log in (step 8). The disk is not in the list:
unplug it, plug it into another port, and click **Refresh**. *NotAuthorized*:
`install/install.sh --profile campaign --only polkit-disks`.

!!! warning "Unmount before you unplug"
    Click **Unmount** before unplugging the SSD, and do not cut the power of the Pi while it records. An exFAT disk
    that was not properly unmounted is mounted **read-only** the next time, and an alert says so: Start does not
    record on it until you allow writing again, after a check of the disk
    ([Disks and folders](campaign/prepare.md#disks-and-folders)).

## 10. A first night with the demo camera

The demo camera plays videos as if a camera gave them, through the whole chain: raw segments on the SSD, detection,
Monitor, Viewer. A camera of the demo driver is a **playlist**: a small text file that lists videos.

**Make a video and its playlist**, on the Pi. Without a video of meteors at hand, ffmpeg draws a test pattern of one
minute:

```bash
mkdir -p ~/.config/meteorlink/drivers/demo
cd ~/.config/meteorlink/drivers/demo
ffmpeg -f lavfi -i testsrc2=size=1280x720:rate=25 \
    -t 60 -pix_fmt gray -c:v ffv1 pattern.mkv
cat > pattern.toml << 'EOF'
[[camera]]
name = "Pattern"

[[camera.video]]
path = "pattern.mkv"
EOF
```

The playlist says: one camera named *Pattern*, one video, next to the file. It is played in a loop, at its own rate
(25 frames/s). `drivers/demo/example-playlist.toml` shows every key: several videos, a whole folder, several cameras.

**Check**: this prints the camera *Pattern*, with no line `"problem"`:

```bash
cd ~/software/meteorlink
drivers/demo/meteorlink-demo probe \
    --search ~/.config/meteorlink/drivers/demo
```

**Start the night**, in the **Start** tab (log in first if you do not see it: step 8). The form numbers its sections
itself; the camera of the picture is another playlist, *Demo videos*:

![The Start tab: Destination (1), Duration (2) and Camera (3), then the line Mode: SIMULATED NIGHT and the Start button](../assets/screens/campaign-start.webp){ width="100%" }

1. In **4 Camera**, click **Look again**, and choose *Pattern* in the list **Camera**.
2. In **2 Duration**, type `5` in *or duration (min, in place of the stop time)*.
3. Leave the rest. The line above the button reads *Mode: SIMULATED NIGHT · … · no real camera · data in …*, with the
   folder on your SSD.
4. Click **▶ Start the SIMULATED night**. A window shows the pre-flight checks and what will be recorded.
   Warnings are normal here: *SIMULATED, not an observation* is always there, and the clock on Internet or a GPS without
   a fix may add theirs. Click **Start the SIMULATED night** again to confirm. A red error, on the other hand, says what
   to put right first.

The page goes to **Monitor**. This is a Raspberry Pi 5 during a night of the demo camera, with videos of meteors:

![Monitor on a Raspberry Pi 5 during a simulated night, with six numbered marks: the header, Stop night, the tiles of the acquisition, of the detection and of the machine, the curves of the last hours](../assets/screens/campaign-monitor-numbered.webp){ width="100%" }

What you should see:

- the header (1) says **RUNNING**, with the time left; **Stop night** (2) ends it before;
- *Camera* and *Disk write* (3) give the same rate, 25 here: every frame is on the disk;
- *FMDT* (4) is *on*, and *dropped* stays at 0;
- *CPU* (5) is under 90 %: 47 % here, without the clips of the meteors. *GPS* may say *no fix*, or not be there: the
  clock follows Internet.

Your test pattern holds no meteor: whatever *Meteors* counts is not one. Every tile is explained in
[Watch a night](campaign/watch.md).

**Watch it live**, in the **Viewer** tab:

![The Viewer following the running night: the source, the Live button, the refresh and the images per second](../assets/screens/campaign-live-numbered.webp){ width="100%" }

1. **Source** (1): the running night, under *Current night (running now)*.
2. **● Live** (2) follows the newest frame.
3. The refresh (3) is how often a new image is asked.
4. The images per second (4), with a mark: a green check when the rate asked is held. The picture asks for every
   frame of the camera (*native*, 25 per second). Click the number to see
   [where the time of one image goes](viewer.md#where-the-time-goes).

**Check**: after 5 minutes the header no longer says that a night runs, and the Viewer lists the night under
*Simulated nights (demo camera, emulator)*: you can replay it ([The viewer](viewer.md)).

**If not**: *Pattern* is not in the list of the cameras, click **Look again** and read what is written under the list. The
night stops at once: the **Logs** tab says why. No detection: `install/install.sh --check --only fmdt-build`.

Campaign has no button that deletes a night. A trial takes room on the SSD: delete its folder yourself
(`<folder of the nights>/<night>/<camera>`) when you no longer want it.

## Going further

| You want | Do |
|---|---|
| **A real camera** | Not tried yet for a night on the Pi: you would be among the first. [Cameras and dependencies](cameras.md). Plug the camera **and** the SSD into the powered hub. For a Basler camera: install the pylon SDK for **ARM 64 bit** ([how](install-campaign.md#2-install-the-sdk-of-the-camera-if-it-needs-one)), then `install/install.sh --profile campaign --only pylon,basler-build,usbfs`. Start with a short night and watch the frame rate in Monitor |
| **To know what the USB ports carry** | the *Power* tile of Monitor adds up what the USB devices may ask; when it turns orange, or when Start warns about it, use the hub ([Read Monitor](campaign/watch.md#read-monitor)) |
| **The time in the field** | a USB GPS receiver, the steps `gps` and `chrony-gps`, then **Machine → Time** ([Time in MeteorLink](time.md#the-clock-of-the-machine)) |
| **The time without GPS nor network** | **Machine → Time**, **Manual**: you set the clock from your phone or a watch ([The clock set by hand](time.md#the-clock-set-by-hand)). The clock of the Pi 5 keeps the time through a restart, not through a power cut unless its optional clock battery is plugged in (the connector marked BAT, beside the power socket): the section says whether it sees one |
| **A faster Pi during the nights** | **Machine → Processor**, mode **Performance during nights**: full speed from the start of a night to its end, Automatic the rest of the time ([The processor](campaign/prepare.md#the-processor)) |
| **A faster Wi-Fi** | the access point on the 5 GHz band ([2.4 GHz or 5 GHz](campaign/prepare.md#24-ghz-or-5-ghz)). If it is the way back in, the answer ++enter++ of step 6, [free it first](campaign/prepare.md#change-the-way-back-in) |
| **To switch the Pi off** | `sudo systemctl poweroff`, then unplug it. After the step `power-key`, a short press of the button does nothing |
| **To update MeteorLink** | [Update](install-campaign.md#update) |
| **To undo the installation** | `install/uninstall.sh` asks before each removal and never touches the nights ([Installer reference](install-reference.md)) |

When a step does not go as written here: [When something goes wrong](install-campaign.md#when-something-goes-wrong).
