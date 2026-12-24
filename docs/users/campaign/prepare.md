# Prepare the machine

Before the night, in the light: where to record, what the clock follows, and a camera in focus.

## Check the machine

Open **Machine → Pre-flight checks**. Each line says what was looked at: the folder of the nights and the hours it
holds, the clock and the GPS, each camera, the detection program. ✔ is good, ⚠ is worth a look, ✖ must be mended. The
same checks run again when you click Start.

The rest of the tab, from top to bottom:

| Block | Use it to |
|---|---|
| Disks and folders | choose where the nights go ([below](#disks-and-folders)) |
| Processor | choose the speed of the processor, and keep cores for the acquisitions ([below](#the-processor)) |
| Chrony | choose what the clock follows: **GPS** in the field, or **Internet** ([Time in MeteorLink](../time.md#the-clock-of-the-machine)) |
| Audio output, Bluetooth, Sounds | hear a sound at each meteor, error or warning, from the machine or from your browser. A machine without a graphical interface shows the first two after the installer steps `audio` and `bluetooth`; Bluetooth also pairs a keyboard or a mouse |
| File indexer | keep it off during a night: it is costly |
| Network | see and change what each interface does ([below](#the-network)) |
| Remote desktop, Configuration | read how the machine is set; nothing is changed there |

## Disks and folders

A night is recorded in a **folder of the nights**, on an internal or an external disk. In **Machine → Disks and
folders**:

1. Plug the disk in, and **Mount** it if it is not. Tick *automatic* to have it mounted by itself from now on.
2. **Add a folder…** and choose (or make) the folder.
3. Click ☆ on the one Start should use. It becomes **★**, and every camera records there unless you chose another folder
   for it in Start.

The Viewer reads the nights of every folder of the list; Start writes only in those ticked *write*. Taking a folder out
of the list deletes nothing.

Before unplugging a disk, click **Unmount**. A disk is recognised by its identity, not by its name or the port: you may
plug it in elsewhere. When the disk of a folder is not there, Start refuses the night rather than fill the disk of the
system.

!!! warning "A disk that was not properly unmounted"
    When an exFAT or FAT disk was unplugged, or lost its power, while it was written, Campaign mounts it **read-only**
    and an alert says so: its nights can be read, Start does not record on it. Copy what exists nowhere else first, then
    check the disk (`sudo fsck.exfat -n /dev/…`, disk unmounted: `-n` repairs nothing). **Allow writing…** mounts it
    again for writing. A disk already mounted for writing, by the desktop of the machine for example, gives the alert too:
    **Unmount**, then **Mount** protects it.

**Time zone of the site.** A night is named after the date of its evening where you observe. Choose the time zone there
if it is not the one of the machine ([The name of a night](../time.md#the-name-of-a-night)).

## Focus and frame: the camera preview

In the **Viewer** tab, set **Source** to *Camera preview*, choose the camera in **Camera ▾**, then **▶ Start preview**.
Nothing is recorded, and the preview stops by itself after the minutes chosen (10 by default).

1. **Focus** on a bright star or a far light, at resolution 1/1 (**Image ▾**).
2. **Set the exposure and the gain** in the *Camera settings* panel, then **↻ Restart the preview** to see them.
   **Apply & read back** writes them into the camera and shows the values it took.
3. **Name the camera** (*Name of this camera*): East, Zenith, Roof webcam… The name is that of its folder in every
   night, so give it before its first night.
4. **Save the preset** to find these settings again in Start.

Several cameras can be previewed at once. A camera that records a night has no preview: watch it in *Current night*,
with **● Live**.

??? note "A Basler camera and its `.pfs`"
    **Apply & save** also saves the whole configuration of the camera in a new `.pfs` file. The field **Camera file
    (.pfs)** then offers it, here and in Start. A camera preset holds the fields of the page, the `.pfs` among them.

## The processor

**Machine → Processor** shows the frequency and the temperature of the processor.

- **Automatic**: it slows down when there is little to do. This is what the system does by itself.
- **Performance**: it stays at its highest frequency. The Viewer and the detection answer faster on a small machine (a
  Raspberry Pi); the machine heats more and uses more power.
- **Performance during nights**: Performance from just before a night starts to its end, Automatic the rest of the
  time (it comes back within a few seconds after the night). For a machine that stays on between the nights.
- **Highest frequency**: a limit, for a machine that gets too hot or runs on a battery. Try it on a short night first: a
  slower processor may lose frames.

The choice is kept when the machine restarts. During a night, only the full speed can be chosen. With *Performance during
nights*, the limit only holds between the nights: a night always runs at full speed.

### When several people look at the page

During a night, the images and the videos asked by the people connected are decoded at a low priority, a few at a time.
With many people, their images come more slowly; the recording does not wait for them. There is nothing to choose.

**Cores of the cameras** goes further: a core of the processor only takes the frames of a camera, one core per camera.
The detection, the compression and the page stay on the other cores.

- **None**: the default.
- **Automatic**: MeteorLink takes the best cores, never the first one, and leaves two to the rest.
- **Chosen**: you choose the cores; the first one goes to the first camera started.

The choice is for the nights started after it. In our trial on a Raspberry Pi 5 the low priority was enough, and a dedicated
core brought nothing more: try it on a short night before you rely on it. It does not help when the memory or the disk
is what slows the machine down. The other programs of the machine may still use the core.

## The network

**Machine → Network** shows each interface, what it is for (it serves a network, or joins one), the devices connected
and which one brings Internet. **Change…** lets you make the Wi-Fi an access point or join a network, and choose the
role of an Ethernet port. **Where Internet comes from** sets the order of the sources: when one is lost, the next one
takes over.

The access point is on the **2.4 GHz** band by default: it reaches further and every device knows it. **5 GHz** is
faster and less crowded, over a shorter distance (on a Raspberry Pi 5: a link of up to 433 Mbit/s at 80 MHz, against
72 Mbit/s on 2.4 GHz at 20 MHz). Every 5 GHz channel is listed. Those the card does not allow in the country of its radio, and those shared with the
radars (52 to 144), are marked: the page warns you and asks you to **force** the change, which the card may still
refuse. As any change of the network, it is undone by itself when it does not work or is not kept. Set the country of the radio first, so that it
uses the channels and the power your country allows; some cards refuse 5 GHz without it:
`install/install.sh --optional --only wifi-country`, then restart the machine (a Raspberry Pi lists the channels of
the new country only after a restart). For a width of 40 or 80 MHz, choose the lower channel of a pair (36, 44, 52...):
the page refuses the upper one, which would give a 20 MHz network.

!!! tip "You cannot lock yourself out"
    A change is undone by itself after 2 minutes unless you click to keep it. And the *way back in* chosen at the
    installation is never changed.

The machine cannot be an access point and join a Wi-Fi at the same time: when a known network is in reach it is joined,
else the access point comes back.
