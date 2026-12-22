---
title: Glossary
---

# Glossary

The words these pages use, in a sentence each, with where to read more.

## Recording

Night
:   What one or several cameras record from an evening to the morning, and the folder that holds it, named after the
    date of its evening (`2026-12-13`). The folder holds `night.json` and one folder per camera. See
    [The folder of a night](night-layout.md).

Camera folder
:   The folder of one camera in a night (`<night>/<camera name>/`): its segments, its logs, its time records, what
    FMDT found, its labels. It is what the replay, the readers and the Catalog open.

Acquisition
:   One camera recording: started in the Start tab, alone or with others, each with its own settings. Monitor shows
    one line per acquisition.

Night runner
:   The program that records the night of one camera, apart from the page of Campaign: it starts the camera driver
    and FMDT, restarts FMDT when it ends, and keeps the time log. Campaign can be closed or restarted meanwhile.

Launch
:   One start of the night runner, named by its time (`20261213_173002`). A night resumed after a power cut has
    two launches in the same folder; many file names carry the launch.

Camera driver
:   The program through which Campaign talks to one kind of camera: `basler`, `v4l2` (webcams), `demo` (videos).
    See [Cameras and dependencies](cameras.md).

Camera preset, FMDT preset
:   A named set of settings: of a camera (exposure, gain, format…), or of the detection for one sensor and one
    lens. Chosen in the Start tab.

Preview
:   The live view of a camera before a night, to focus and frame. It records nothing in a night. See
    [the camera preview](campaign/night.md#focus-and-frame-the-camera-preview).

Frame
:   One image of the camera, with its UTC time. A night at 25 frames a second holds about a million frames.

Raw segment (`.bin`, `.binz`)
:   A file of frames back to back, as the camera gave them, with the time of each frame in a `.csv` beside it.
    `.binz` is the same, compressed without any loss. See [Raw segments](../segment-format.md).

Pixel format (Mono8, Mono12, Mono12p)
:   How the camera writes a pixel: 8 bits, 12 bits in two bytes, or 12 bits packed (two pixels in three bytes).
    MeteorLink keeps what the camera gave.

Black level
:   The value of a pixel that saw no light. Subtracted before the frames are reduced to 8 bits for FMDT.

Time source, time log
:   The time source is what the clock of the machine follows, chosen in the Machine tab: a GPS receiver or
    Internet servers. The time log is what a night keeps of it in `time/`: the state of the clock every minute and
    what the GPS said. See [the time log](night-layout.md#the-time-log).

Shift
:   How many bits a 12-bit value is shifted right to make the 8-bit frame FMDT reads. Written in the session file
    (`fmdt_shift`).

Simulated night
:   A night recorded by a simulated camera, without a real sky: the demo camera (videos played as a camera) or the
    pylon camera emulator. It goes through the whole chain like any night, marked `simulated`. See
    [Without a camera](campaign/night.md#without-a-camera).

Pre-flight checks
:   What MeteorLink Campaign checks before a night starts: the folders of the nights and the hours they hold,
    the camera, the clock and the GPS, the programs. In the Machine tab, and again when Start is clicked. See [Check the machine](campaign/night.md#check-the-machine).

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
:   A short video of a meteor, written by FMDT during the night. The Monitor tab plays them, and so does the list of
    objects of Camera / Replay.

Label
:   An object marked by a person: a first and a last frame, two points, and a class (`meteor`, `false positive`,
    `plane`, `satellite`, `star`, `other`).

Ground truth
:   The labels of a night, as reviewed by people: what FMDT is compared with. Never changed by FMDT. See
    [Label the ground truth](campaign/night.md#label-the-ground-truth).

Proposal
:   Labels a visitor of the Catalog sends to its validators. They accept or refuse each object; nothing is published
    by itself. See [Proposals of labels](catalog/proposals.md).

## People

Way back in
:   The one network interface, chosen at the installation, that the Machine tab never changes: whatever is tried on
    the others, the machine can still be reached through it. See [Install the field machine](install-campaign.md).

Operator, observer
:   In MeteorLink Campaign, an operator may start and stop a night, change the settings and save labels; an
    observer may look at everything but modify nothing. See [Several people at once](multi-user.md#meteorlink-campaign-operators-and-observers).

Visitor, annotator, validator, admin
:   The roles of the Catalog, from the least to the most rights: read and download; propose under one's login; edit
    descriptions and decide proposals; settings, roles and versions. See [Accounts](catalog/accounts.md).

## Publishing

Catalog folder
:   The folder an administrator writes for the Catalog: `catalog.toml` and the descriptions of the datasets, apart
    from the data. See [Describe the datasets](catalog/describe.md#the-catalog-folder).

Data root
:   The folder of the recordings the Catalog serves (`data_root`). Every path of a description is relative to it and
    cannot leave it.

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
    compressed, only when the recordings change. See [Fingerprints and versions](catalog/describe.md#fingerprints-and-versions).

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

Linger
:   A setting of systemd that starts the services of a user at boot, without anyone logged in, and keeps them
    running after the last log out.
