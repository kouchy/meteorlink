# Prepare the machine

Before the night, in the light: where to record, what the clock follows, and a camera in focus.

| | Do | Where |
|---|---|---|
| 1 | plug the disk in, choose the folder of the nights | [Machine → Disks and folders](#disks-and-folders) |
| 2 | choose what the clock follows: the GPS in the field | [Machine → Time](#the-clock) |
| 3 | choose the time zone of the site if it is not the one of the machine | [Machine → Site](#the-site) |
| 4 | focus and frame each camera | [Viewer → Camera preview](#focus-and-frame-the-camera-preview) |
| 5 | read the checks: nothing in red | [Machine → Pre-flight checks](#check-the-machine) |

The **Machine** tab is the last one of the page. All this needs an operator: if the header reads *observer*, click it and
log in first. An observer sees the state of the machine, without its settings
([Several people at once](../multi-user.md)).

## Check the machine

Open **Machine → Pre-flight checks** and click **Refresh**. Each line says what was looked at: the folder of the nights
and the hours it holds, the clock and the GPS, the camera chosen in Start, the detection program.

| Mark | Meaning |
|---|---|
| ✔ | good |
| ⚠ | worth a look: the night can start |
| ✖ | to mend before the night |

The same checks run again when you click Start, and are shown before you confirm.

The sections of the tab, in the order of the bar at its top:

| Section | Use it to |
|---|---|
| Pre-flight checks | see whether a night can start |
| Disks and folders | choose where the nights go ([below](#disks-and-folders)) |
| Processor | choose the speed of the processor, and keep cores for the cameras ([below](#the-processor)) |
| Site | say where the machine is: its position, for the scheduled nights, and its time zone, for the names of the nights ([below](#the-site)) |
| Time | choose what the clock follows: **GPS** in the field, or **Internet**; with neither, **Manual**, and set the clock yourself ([below](#the-clock)) |
| Audio output, Bluetooth | choose the speaker of the machine; pair a speaker, a keyboard or a mouse |
| Sounds | choose a sound for each meteor, error or warning, played by the machine or by your browser |
| File indexer | keep it off during a night: it is costly |
| Network | see and change what each interface does ([below](#the-network)) |
| Remote desktop | read how the remote desktop is set |
| Configuration | read what the installation put in place, and what is missing ([below](#what-the-installer-set)) |

A section is shown only where it makes sense: *Audio output* and *Bluetooth* after the installer steps `audio` and
`bluetooth`, *File indexer* and *Remote desktop* on a machine with a graphical desktop.

## Disks and folders

A night is recorded in a **folder of the nights**, on an internal or an external disk.

![Machine, Disks and folders: the folders of the nights with their star, the external disks](../../assets/screens/campaign-machine.webp){ width="100%" }

In **Machine → Disks and folders**:

1. Plug the disk in. Under **External disks**, click **Mount** if it is not mounted. Tick *automatic* to have it mounted
   by itself from now on.
2. Click **Add a folder…** and choose (or make) the folder.
3. Click the star (☆) of the folder Start should use: it turns green. Every camera records there unless you choose
   another folder for it in Start. No star on the line? Tick *write* first. The first folder you add has the green star
   already.

| In the list of the folders | Meaning |
|---|---|
| green star | the folder Start records in |
| *write* ticked | Start may record in it. Unticked, the folder is [read only](#a-folder-that-is-read-only) |
| ✕ | takes the folder out of the list. Nothing is deleted on the disk |

The Viewer reads the nights of every folder of the list.

When a disk that holds a folder with *write* ticked is mounted, Campaign measures once how fast it reads and writes:
Monitor shows it in [Disk free](watch.md#disk-free-the-speeds-and-the-hours). **Measure the speeds again**, for an
operator, does it on demand.

### A folder that is read only

A folder whose *write* is not ticked is **read only**: MeteorLink writes nothing in it, makes nothing in it and removes
nothing from it. Its nights are kept as they are. It is the mark for the nights that exist nowhere else.

| What | In a folder that is read only |
|---|---|
| The Viewer | shows the nights. Their labels are listed, not changed: the panel says why, and its buttons that change them are off |
| Start | records no night there, and a night that was started there is not resumed |
| **Add a folder…** | makes no new folder there |
| The command line tools (`tools/`) | refuse what would write there: compressing or decompressing segments, packing logs, moving a night to another layout |

To change something there, tick *write* again. *write* cannot be unticked while a night records in the folder, nor
while a program writes in it (the few minutes after a night when its logs are being packed, a tool of `tools/` at
work): the page says which.

A folder of the list that is inside another one follows its own mark: one folder for the nights to keep, read only,
and another one next to it or inside it for the tests.

!!! note "What the mark does not do"
    The mark is a rule followed by Campaign, by what it starts, and by the tools of `tools/` run from the account of
    Campaign. It is not a lock on the disk: the disk stays mounted for writing. A program that is not MeteorLink, a
    command typed by hand, or a camera driver started by hand with this folder as its output, can still change it.

If the file of the folders (`campaign.toml`) cannot be read, for example after it was edited by hand, Campaign does not
know which folders are read only: it writes in none, records no night, and changes nothing in **Disks and folders**
until the file is corrected or removed. The page shows the error.

Before unplugging a disk, click **Unmount**. A disk is recognised by its identity, not by its name or the port: you may
plug it in elsewhere. When the disk of a folder is not there, Start refuses the night rather than fill the disk of the
system.

!!! warning "A disk that was not properly unmounted"
    When an exFAT or FAT disk was unplugged, or lost its power, while it was written, Campaign mounts it **read-only**
    and an alert says so: its nights can be read, Start does not record on it. Copy what exists nowhere else first, then
    check the disk (`sudo fsck.exfat -n /dev/…`, disk unmounted: `-n` repairs nothing). **Allow writing…** mounts it
    again for writing. A disk already mounted for writing, by the desktop of the machine for example, gives the alert too:
    **Unmount**, then **Mount** protects it.

    To end the alert: **Unmount** the disk, repair it (`sudo fsck.exfat -y /dev/…`), then **Mount**. Campaign mounts
    the disk, the system has nothing to say of it any more, and Campaign remembers it until the machine restarts. **Allow writing…** does not end it: the alert is back when Campaign restarts.

## The clock

Every frame is dated by the clock of the machine. The program *chrony* keeps it right, by following one source.

![Machine, Time: the sources available with the one chosen, the buttons GPS and Internet, the Internet servers, then what chrony says of each source](../../assets/screens/campaign-chrony.webp){ width="100%" }

1. In **Machine → Time**, beside **Time source**, click **GPS** in the field, or **Internet** where there is a connection,
   and confirm. The choice cannot change during a night.
2. Read **Available sources**: the source marked *chosen* must also be *followed now*. In the picture, Internet is; the
   GPS has no reception, which does not matter there.
3. In Monitor, the tile *Clock* must say *sync* before you start a night.

A machine with neither GPS nor network: click **Manual**, then set the clock in the same section, to the time of your
phone or of a watch ([The clock set by hand](../time.md#the-clock-set-by-hand)). The tile *Clock* then says *set by
hand*. The picture was taken before this third button was added, when the section was still named *Chrony*.

More, such as the offset of a GPS receiver to measure once: [Time in MeteorLink](../time.md#the-clock-of-the-machine).

## The site

**Machine**, **Site** says where the machine is: its position and its time zone.

**Position.** Only the [scheduled nights](start.md#multiple-nights) use it: dusk and dawn are computed from it.

- The **GPS** says it when it has a fix: nothing to do.
- Without a GPS, or when it has no fix, type the latitude and the longitude in degrees (north and east positive), then
  **Save**. **Copy from the GPS** fills the fields with what the GPS says now.
- **Use it even when the GPS has a fix** forces the position typed: a GPS that is wrong, or nights planned for a site
  before going there.
- With neither, the last fix the GPS gave is used, and the page says so.

**Time zone.** A night is named after the date of its evening where you observe. Choose the time zone there if it is
not the one of the machine, then **Save** ([The name of a night](../time.md#the-name-of-a-night)).

## Focus and frame: the camera preview

In the **Viewer** tab, set **Source** to *Camera preview*, choose the camera in the list **Camera: … ▾** above
the image, then click **▶ Start preview**. Nothing is recorded, and the preview stops by itself after the minutes chosen
(10 by default).

1. **Focus** on a bright star or a far light, at resolution 1/1 (**Image ▾**).
2. **Set the exposure and the gain** in the *Camera settings* panel, then **↻ Restart the preview** to see them.
   Repeat until the image is right.
3. **Name the camera** (*Name of this camera*, then **Save the name**): East, Zenith, Roof webcam… The name is that of
   its folder in every night, so give it before its first night.
4. **Save the preset** to find these settings again in Start.
5. Click **■ Stop preview**, or let it stop by itself.

Three buttons of the *Camera settings* are grey while the preview of the camera runs. Stop it to use them:

| Button | What it does |
|---|---|
| **Apply & read back** | writes the settings into the camera and shows the values it took |
| **↺ Reset** | puts the settings back to their defaults, in the camera too |
| **Apply & save** | writes them too, then saves the whole configuration of the camera in a file whose name you give (only for a camera whose driver has such files: Basler, below) |

Several cameras can be previewed at once. A camera that records a night has no preview: watch it in *Current night*,
with **● Live** ([Watch a night](watch.md#see-the-sky-live)).

??? note "A Basler camera and its `.pfs`"
    A `.pfs` is the file in which the software of Basler (pylon) keeps every setting of a camera. **Apply & save**,
    preview stopped, writes a new one under the name you give. The field **Camera file (.pfs)** then offers it, here and
    in Start. A camera preset holds the fields of the page, the `.pfs` among them.

## The processor

**Machine → Processor** shows the model of the processor, its frequency now and its temperature. Under them, you choose
its **mode**.

![Machine, Processor: the three modes, the highest frequency, and the cores of the cameras](../../assets/screens/campaign-processor.webp){ width="100%" }

| Mode | The processor | For |
|---|---|---|
| **Automatic** | slows down when there is little to do. This is what the system does by itself | a machine on a battery |
| **Performance** | stays at its highest frequency. The machine heats more and uses more power | a small machine (a Raspberry Pi) whose Viewer or detection is slow |
| **Performance during nights** | is in Performance from just before a night starts to its end, in Automatic the rest of the time | a machine that stays on between the nights |

- The choice is kept when the machine restarts.
- After a night, *Performance during nights* comes back to Automatic within a few seconds.
- **Highest frequency** is a limit, for a machine that gets too hot or runs on a battery. The page asks you to confirm:
  a slower processor may lose frames. Try it on a short night first.
- During a night, only the full speed can be chosen: *Automatic* and the limit are grey. With *Performance during
  nights*, the limit only holds between the nights: a night always runs at full speed.

The modes need the installer step `cpu`. Without it the section still shows the processor, and says what is missing.
They work the same on Intel, AMD and ARM processors.

### When several people look at the page

During a night, the images and the videos asked by the people connected are decoded at a low priority, a few at a time.
With many people, their images come more slowly; the recording does not wait for them. There is nothing to choose.

**Cores of the cameras** goes further: a core of the processor only takes the frames of a camera, one core per camera.
The detection, the compression and the page stay on the other cores.

| Dedicated cores | Meaning |
|---|---|
| **None** | the default |
| **Automatic** | MeteorLink takes the best cores, never the first one, and leaves two to the rest |
| **Chosen** | you choose the cores; the first one goes to the first camera started |

The choice is for the nights started after it, and the camera driver must know how to use a core (the Basler driver
does). In a short trial on a Raspberry Pi 5 with a simulated camera, the low priority was enough and a dedicated core brought
nothing more: try it on a short night with your camera before you rely on it. It does not help when the memory or the disk is what slows the machine down. The
other programs of the machine may still use the core.

## The network

**Machine → Network** shows each interface, what it is for (it serves a network, or joins one), the devices connected
and which one brings Internet.

![Machine, Network: what brings Internet, how this page is reached, then one line per interface with its role, its address and its link](../../assets/screens/campaign-network.webp){ width="100%" }

In the picture (a Raspberry Pi 5), the Ethernet port joins a network and brings Internet, and the Wi-Fi is the access
point. The line marked *you* is the one your page comes through: a change there may cut you off for a moment.

| In the section | What it does |
|---|---|
| **Change…** | makes the Wi-Fi an access point or joins a network; sets the role of an Ethernet port |
| **Details** | on the line of the Wi-Fi: its settings and the devices connected to it |
| **Order of the Internet sources** | when several interfaces bring Internet: which one is used first. When it is lost, the next one takes over |

!!! tip "You cannot lock yourself out"
    A change is undone by itself after 2 minutes unless you click to keep it. And the *way back in* chosen at the
    installation is never changed: its line has a lock in place of **Change…**
    ([to change it all the same](#change-the-way-back-in)).

The machine cannot be an access point and join a Wi-Fi at the same time: when a known network is in reach it is joined,
else the access point comes back.

### Change the way back in

With the answers the installer proposes, the way back in is often the Wi-Fi access point. Its line then reads *way back
in*, with a lock and no **Change…** button. To change it from the page, take the protection away first. In a terminal on
the machine, in the folder of MeteorLink:

```bash
install/install.sh --profile campaign --only net-roles
```

1. *Install it again?*: answer `y`, then type the word `yes`.
2. Role of each interface: type `keep`, and it stays as it is now. (++enter++ would take your last answer to the
   installer, which undoes a change made since from the page. With another answer than `keep`, the step also asks
   whether to start the connection now: that cuts a session that goes through it.)
3. *Interface kept as the way back in*: type `none`, or the name of another interface that serves a network.

In **Machine → Network**, click **Refresh**: the button **Change…** is there. With `none`, only the 2 minutes protect
you. Run the step again to choose a way back in once the change is made.

### 2.4 GHz or 5 GHz

The access point is on the **2.4 GHz** band by default: it reaches further and every device knows it. **5 GHz** is
faster and less crowded, over a shorter distance (on a Raspberry Pi 5: a link of up to 433 Mbit/s at 80 MHz, against
72 Mbit/s on 2.4 GHz at 20 MHz). A faster link helps the [live view](watch.md#see-the-sky-live).

1. Set the country of the radio first, so that it uses the channels and the power your country allows; some cards
   refuse 5 GHz without it: `install/install.sh --optional --only wifi-country`. Then restart the machine: a Raspberry
   Pi lists the channels of the new country only after a restart.
2. On the line of the Wi-Fi, click **Change…** (a lock instead? [The way back in](#change-the-way-back-in)), then choose
   the band and a channel. Every 5 GHz channel is listed. Those the card does not allow in the
   country of its radio, and those shared with the radars (52 to 144), are marked: the page warns you and asks you to
   **force** the change, which the card may still refuse.
3. For a width of 40 or 80 MHz, choose the lower channel of a pair (36, 44, 52...): the page refuses the upper one,
   which would give a 20 MHz network.

As any change of the network, it is undone by itself when it does not work or is not kept.

## What the installer set

**Machine → Configuration** lists the settings the installation puts in place, each with its state. The dashboard never
changes them: what is not as expected is given as a command of the installer, to run yourself in a terminal on the
machine. Under each command, two buttons:

| Button | Copies |
|---|---|
| **Copy the check (changes nothing)** | the command that only looks at this setting and prints its state |
| **Copy the install command** | the command shown, which puts the setting in place. It says what it will do and asks before each change |

Paste it in a terminal on the machine (over SSH, for example). The same buttons are under the commands of the
*Remote desktop* section and of the window of the Wi-Fi (**Details**).

Next: [Start a night](start.md).
