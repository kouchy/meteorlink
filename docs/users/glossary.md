---
title: Glossary
---

# Glossary

The words these pages and the interface use, in a sentence each, with where to read more. A word written in **bold**
with capitals is written that way in the page of MeteorLink Campaign.

## The page of Campaign

Monitor, Start, Viewer, Logs, Machine
:   The five tabs of MeteorLink Campaign, in this order. **Monitor**: the night as it runs. **Start**: the settings of
    a night and the button that starts it. **Viewer**: the running night, a recorded one, or the camera preview, and
    the labels. **Logs**: what the programs write. **Machine**: the checks, the disks, the processor, the clock, the
    network, the sounds. See [MeteorLink Campaign](campaign/index.md#find-your-way-in-the-page).

Source
:   What the Viewer shows, chosen in its first list: the *Current night (running now)*, a recorded night, a simulated
    night, or the *Camera preview*.

Live
:   The button **● Live** of the Viewer: it follows the newest frame of the running night. The **refresh** beside it is
    how often a new image is asked, and the images per second say whether that rate is held. See
    [The viewer](viewer.md).

Transfer compress
:   How the machine sends an image to the Viewer (**Image ▾**): `none` is a PNG; `deflate`, `zstd (js)` and
    `zstd (wasm)` are a compact form of the same image that the page unpacks, with fewer bytes on the network, which
    counts on Wi-Fi. Nothing changes in the recording.

Outdoor, Indoor, Light
:   The three themes of Campaign, chosen in ⚙. *Outdoor*, nearly black, is made for the observing site; *Indoor* is
    dark with more contrast, for a lit room; *Light* is a light page, as in the Catalog.

## Recording

Night
:   What one or several cameras record from an evening to the morning, and the folder that holds it, named after the
    date of its evening (`2026-12-13`). The folder holds `night.json` and one folder per camera. See
    [The folder of a night](night-layout.md).

Camera folder
:   The folder of one camera in a night (`<night>/<camera name>/`): its segments, its logs, its time records, what
    FMDT found, its labels. It is what the replay, the readers and the Catalog open.

Acquisition
:   One camera recording: started in the Start tab, alone or with others, each with its own settings. Start shows
    one line per acquisition above its button; Monitor shows one at a time.

Folder of the nights
:   A folder you choose, on an internal or an external disk, in which the nights are recorded and read:
    `<folder of the nights>/<night>/<camera>`. There may be several; the one with a green star in **Machine → Disks and
    folders** is where Start records, unless another one is chosen for a camera. See
    [Disks and folders](campaign/prepare.md#disks-and-folders).

Custom output folder
:   A field of Start (*1 Destination*) that replaces the night for one camera: the folder of the camera itself, for a
    try or a recording apart. It is a name inside the folder of the nights of the camera, never a path: Campaign
    writes only in the folders chosen in Machine.

Keep free on the disk
:   A field of Start: the cameras stop writing their raw segments when the disk has less free space than this (20 GB
    when left empty). The detection goes on, and the recording starts again when room is made.

Night runner
:   The program that records the night of one camera, apart from the page of Campaign: it starts the camera driver
    and FMDT, restarts FMDT when it ends, and keeps the time log. Campaign can be closed or restarted meanwhile.

Launch
:   One start of the night runner, named by its time (`20261213_173002`). A night resumed after a power cut has
    two launches in the same folder; many file names carry the launch.

Camera driver
:   The program through which Campaign talks to one kind of camera: `basler`, `v4l2` (webcams), `demo` (videos).
    See [Cameras and dependencies](cameras.md).

pylon, `.pfs`
:   *pylon* is the software of Basler that its cameras need, downloaded from the Basler web site. A `.pfs` file holds the
    settings of a Basler camera. See [Basler cameras](cameras.md#basler-cameras).

RAM frame pool
:   The memory where the frames of a camera wait when the disk is slow for a moment (tile *RAM pool free* of Monitor).

Demo camera, playlist
:   The demo camera plays videos as if a camera gave them (driver `demo`). Each one is a playlist: a small TOML file
    that lists its videos. See [The demo camera](cameras.md#the-demo-camera).

Camera preset, FMDT preset
:   A named set of settings: of a camera (exposure, gain, format…), or of the detection for one sensor and one
    lens. Chosen in the Start tab.

Preview
:   The live view of a camera before a night, to focus and frame. It records nothing in a night. See
    [the camera preview](campaign/prepare.md#focus-and-frame-the-camera-preview).

Frame
:   One image of the camera, with its UTC time. A night at 25 frames a second holds about a million frames.

Raw segment (`.bin`, `.binz`)
:   A file of frames back to back, as the camera gave them, with the time of each frame in a `.csv` beside it.
    `.binz` is the same, compressed without any loss. See [Raw segments](../segment-format.md).

Compression (zstd, lz4, none)
:   A setting of each camera in Start: how its segments are written. *zstd* and *lz4* lose nothing, every frame is
    given back bit for bit; *none* writes the raw frames. See [Compression](campaign/start.md#compression).

Pixel format (Mono8, Mono12, Mono12p, Mono16)
:   How the camera writes a pixel: 8 bits, 12 or 16 bits in two bytes, or 12 bits packed (two pixels in three bytes).
    MeteorLink keeps what the camera gave.

Black level
:   The value of a pixel that saw no light. Subtracted before the frames are reduced to 8 bits for FMDT.

Time source, time log
:   The time source is what the clock of the machine follows, chosen in **Machine → Time**: the **GPS**,
    **Internet** servers, or nothing (**Manual**: the clock is [set by hand](time.md#the-clock-set-by-hand)). The time
    log is what a night keeps of it in `time/`: the state of the clock every minute and what the GPS said. See
    [the time log](night-layout.md#the-time-log).

chrony, gpsd
:   Two programs of Linux. *chrony* keeps the clock of the machine on its time source; *gpsd* reads the GPS receiver
    and gives its time to chrony.

Shift
:   How many bits a 12-bit value is shifted right to make the 8-bit frame FMDT reads. Written in the session file
    (`fmdt_shift`).

Simulated night
:   A night recorded by a simulated camera, without a real sky: the demo camera (videos played as a camera) or the
    pylon camera emulator. It goes through the whole chain like any night, marked `simulated`. Start says **SIMULATED
    NIGHT** or **REAL NIGHT** above its button. See [Without a camera](campaign/start.md#without-a-camera).

Pre-flight checks
:   What MeteorLink Campaign checks before a night starts: the folders of the nights and the hours they hold,
    the camera, the clock and the GPS, the programs. In the Machine tab, and again when Start is clicked. See
    [Check the machine](campaign/prepare.md#check-the-machine).

## Detection and labels

FMDT
:   [*Fast Meteor Detection Toolbox*](https://github.com/alsoc/fmdt): the program that finds meteors in the frames, during the night (live) or again
    later with other settings. A separate project, run by MeteorLink.

Track
:   What FMDT found: an object followed from frame to frame, with its first and last frame and its class (meteor,
    noise…). Written in `tracks.txt`.

Per-frame log (`.logz`)
:   The details FMDT writes for each frame (regions, matches, tracks), packed into one compressed file.
    See [FMDT per-frame logs](../fmdt-log-format.md).

Clip
:   A short video of a meteor, which FMDT wrote during the nights recorded by the versions before. The Monitor tab
    plays them, and so does the list of objects of Viewer. FMDT is not asked for clips any more.

Label
:   An object marked by a person: a first and a last frame, two points, and a class (`meteor`, `false positive`,
    `plane`, `satellite`, `star`, `other`).

Ground truth
:   The labels of a night, as reviewed by people: what FMDT is compared with. Never changed by FMDT. See
    [Label the ground truth](campaign/review.md#label-the-ground-truth).

Proposal
:   Labels a visitor of the Catalog sends to its validators. They accept or refuse each object; nothing is published
    by itself. See [Proposals of labels](catalog/proposals.md).

## The machine

Field machine
:   The computer with the camera(s), which runs MeteorLink Campaign: a PC (x86-64) or an ARM64 board, such as an Intel
    mini PC or a Raspberry Pi 5, with Ubuntu 26.04. See [Installation](install.md).

Access point
:   The Wi-Fi network the machine makes itself, so that a phone or a laptop next to the camera reaches the dashboard
    without any other network. Made by the installer step `wifi-ap`, changed in **Machine → Network**.

Role of a network interface
:   What an interface does: it *serves* a network (the access point, an Ethernet port that gives the addresses) or it
    is a *client* of one (a box, a known Wi-Fi, a phone shared by USB). See
    [The network](campaign/prepare.md#the-network).

NetworkManager
:   The program of Linux that runs the network: the access point, the roles, the Machine tab go through it. Ubuntu
    Server uses another one until the installer step `network-manager`.

Way back in
:   The one network interface, chosen at the installation, that the Machine tab never changes: whatever is tried on
    the others, the machine can still be reached through it. See
    [Change the way back in](campaign/prepare.md#change-the-way-back-in).

Automatic, Performance, Performance during nights
:   The three modes of **Machine → Processor**. *Automatic*: the processor slows down when there is little to do.
    *Performance*: it stays at its highest frequency. *Performance during nights*: Performance from the start of a
    night to its end, Automatic the rest of the time. See [The processor](campaign/prepare.md#the-processor).

Dedicated core
:   A core of the processor that only takes the frames of one camera, while the detection, the compression and the
    page stay on the others (**Machine → Processor**, *Cores of the cameras*: *None*, *Automatic* or *Chosen*). Off
    by default.

## People

Operator, observer
:   In MeteorLink Campaign, an operator may start and stop a night, change the settings and save labels; an
    observer looks at the night, the recordings and the state of the machine, and changes nothing: no Start tab, no
    settings in Machine. Once a password is set, everyone is an observer until they log in. See
    [Several people at once](multi-user.md#operators-and-observers).

Visitor, reader, annotator, validator, admin
:   The roles of the Catalog, from the least to the most rights. A visitor has no account; a reader has one, and also
    sees the datasets reserved to their groups; an annotator proposes labels under their account; a validator edits the
    descriptions and decides the proposals; an admin has the settings, the roles and the versions. See
    [Roles](catalog/roles.md).

## Publishing

Catalog folder
:   The folder an administrator writes for the Catalog: `catalog.toml` and the descriptions of the datasets, apart
    from the data. See [Describe the datasets](catalog/describe.md#the-catalog-folder).

Data root
:   A folder of the recordings the Catalog serves (`data_roots`, one or several). Every path of a description is under
    one of them and cannot leave it.

Dataset
:   The recordings of one camera published together, with one format, one licence and one address
    (`/d/<id>`): what a publication cites.

Session
:   One continuous recording inside a dataset: a night, a flight. Its address is `/d/<dataset>/<session>`.

Campaign
:   In the Catalog, who observed, where and when, and the datasets they made (`campaigns/<id>.toml`). Not to be
    mixed up with MeteorLink Campaign, the application on the machine with the camera(s).

Event
:   What was observed: a meteor shower and its year, a fireball (`events/<id>.toml`).

Fingerprint
:   A SHA-256 of the frames of a session and of their times. It does not change when the files are copied or
    compressed, only when the recordings change. See [Fingerprints and versions](catalog/versions.md).

Version
:   A state of a dataset declared to be cited: a number, a date, a note and the fingerprint of each session.

Index
:   What `catalog.py index` reads once from every session (frames, times, labels), so that the site never reads a
    whole night to answer.

Extract
:   A piece of a session to download: the frames around an object, as a folder MeteorLink reads like the original,
    as a FITS cube, or as RMS files. See [Downloads](catalog/downloads.md).

Request, run, runner
:   A request asks to run FMDT again on a session with other settings; the runner, a program apart from the site,
    takes the requests one at a time; a run is what one request left. See [The runner](catalog/runner.md).

RMS, FF file
:   RMS is the software of the Global Meteor Network. An FF file sums up 256 frames in four 8-bit images. The
    Catalog reads RMS nights, and writes extracts for RMS. See [Recording formats](formats.md#rms-ff-files-rms-ff).

Visibility
:   Who sees a dataset: everyone (`public`), or the accounts of the groups listed, and the admins.

## Installation

Profile
:   What `install.sh` sets up: `campaign`, the field machine, or `catalog`, a server of the Catalog.
    See [Installation](install.md).

Step
:   One thing the installer checks, then puts in place after a *yes*: `packages`, `service`, `wifi-ap`… Each is
    **required** (three of them), **recommended** or **optional**, and a few are **dangerous**: they want the word
    `yes` typed in full. See the [Installer reference](install-reference.md).

Manifest
:   The list of what the installer put in place on a machine. `uninstall.sh` removes what is in it, and only that.

Decoder (the C module)
:   A small program in C, built on the machine by the installer step `decoder`, that prepares the images of the
    Viewer faster than Python does. Optional: without it the images are the same, and slower to come.

systemd, service
:   *systemd* is the program of Ubuntu that starts the others. A *service* is a program it starts at boot and starts
    again after a crash, such as the dashboard.

polkit
:   The part of Ubuntu that decides who may do what without the password of root. The installer writes a few narrow
    rules for it, so that the page can mount a disk or change the network.

Linger
:   A setting of systemd that starts the services of a user at boot, without anyone logged in, and keeps them
    running after the last log out.
