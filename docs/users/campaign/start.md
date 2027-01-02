# Start a night

The **Start** tab, from top to bottom. For a usual night, most fields already hold the right value: read the line above
the button, and start.

No **Start** tab? Only operators see it: click *observer* in the header and log in
([Several people at once](../multi-user.md)).

![The Start tab: the sections Duration, Destination and Camera, numbered by the form itself](../../assets/screens/campaign-start.webp){ width="100%" }

## The six sections

The form numbers its sections itself. In the [Standard mode](index.md#standard-and-advanced) it has five of them, with fewer
fields: **Keep** is not there, and the others move up by one.

| Section | What you choose |
|---|---|
| **1 Duration** | **Single night** (**Stop at**, in UTC or in local time, or a duration in minutes; both empty: until you stop it) or [**Multiple nights**](#multiple-nights) |
| **2 Destination** | the night (named after the date of its evening), the name of its **campaign** and how much space to **keep free on the disk** |
| **3 Keep** | **Full recording**, or [**Meteors only**](#keep-the-full-recording-or-the-meteors-only): what stays on the disk |
| **4 Camera** | the camera, its name, its preset or its settings, its folder of the nights, the compression, the [codec](#codec-raw-files-or-videos) |
| **5 Detection** | the FMDT preset made for your camera and lens, or **No detection** (not with **Meteors only**) |
| **6 Options** | the **Time log** (keep it ticked), and **Restart acquisition automatically after reboot** |

Above the button, one line per camera says what will start and where it will write: **REAL NIGHT**, or **SIMULATED
NIGHT** when no real camera is involved. When the button is grey, the line beside it says why: *Cannot start: …*.

## From the click to a running night

The picture shows what happens after the click, and the three titles the confirmation may have.

![From the button Start the night to Monitor: the pre-flight checks, then a confirmation whose title tells the case](../../assets/diagrams/campaign-start-flow.svg){ width="100%" }

1. Click **▶ Start the REAL night** (or **▶ Start the SIMULATED night**). Nothing starts yet.
2. Wait a few seconds: the [pre-flight checks](prepare.md#check-the-machine) run again, for each camera.
3. Read the confirmation. At the top, **REAL NIGHT** or **SIMULATED NIGHT**, then the checks that failed (✖) and the
   warnings (⚠), or *All pre-flight checks passed*. Under them, what will be recorded: when the night stops, the
   folder, the camera and its settings, the compression, the detection.
4. Confirm, or **Cancel**: cancelling starts nothing and leaves the form as it was.
5. The page goes to [Monitor](watch.md), and a notification gives the folder of the night.

In the picture below, a night of the demo camera on a small ARM machine: four warnings and no failed check, so the title is the
plain *Start the night?*. The clock on Internet, the GPS without a fix and the simulated camera are normal for such a
try. The first warning says that the disk would not hold the whole night if nothing were compressed.

![The confirmation of Start: SIMULATED NIGHT, four warnings, then the table of what will be recorded, Cancel and Start the SIMULATED night](../../assets/screens/campaign-start-confirm.webp){ width="100%" }

| Title of the confirmation | Why | Button that starts |
|---|---|---|
| **Start the night?** (several cameras: *Start 2 cameras?*) | every check passed, or there are only warnings | the same words as the Start button |
| **Add to a folder that exists already?** | no check failed, and the folder already holds a recording ([below](#a-folder-that-exists-already)) | **Add to the existing recording** |
| **Start anyway?** | at least one check failed, whatever the folder holds | **Start despite the failed checks** |

After *Start anyway?*, the night may still be refused: with a clock that is not synchronized, for example, a real
camera does not start (see [Options](#options)). A notification says why.

## Destination

**Night (folder).** A night is named after the date of its evening, in the time zone of the site: until 08:00 it is
still the night of the evening before. The list proposes tonight and the nights that exist already. Each camera
records in `<folder of the nights>/<night>/<name of the camera>`.

**Campaign name.** Optional: a name of your own for what the nights are part of (*Geminids 2026*, *tests of the new
lens*), 80 characters at most. It is written in [`night.json`](../night-layout.md#nightjson), the file at the root of
each night, and Monitor shows it while the night runs. The field keeps it from one start to the next, and every night
of a schedule carries the one typed when the schedule was made.

**Keep free on the disk (GB).** Under this free space (20 GB when the field is empty), the cameras stop writing their
frames; the detection goes on, and the recording starts again by itself when room is made.

**When the disk is full.** What the night does under that free space:

- **pause the recording** (the default): as above, until room is made or the night ends;
- **stop the night**: the night ends once the recording was paused for 10 minutes without a break. The camera and the
  detection stop, the files written stay, and Monitor raises **THE NIGHT STOPPED**. The night does not start again by
  itself, even if room is made. With **Multiple nights** the next evening is tried: make room before it, or it stops too.
  With [Meteors only](#keep-the-full-recording-or-the-meteors-only) the wait is the buffer and 10 minutes, as the images
  that get old make room by themselves; the night then keeps its buffer, as after a Stop, until the next start of this camera.

The night reads its own log to know that it is paused, on that same disk: with 0 GB to keep free and nothing left at all, it may wait instead of stopping.

Neither choice deletes anything to make room. The old events chosen in *3 Keep* are compressed between the nights only.

**Custom output folder.** For a try, or a recording that is not a night. It replaces the night: while it holds
something, the **Night** list is grey. With **Multiple nights** it is grey itself: a schedule records each night in the
folder of its evening. It is for one camera only: with several camera tabs, Start asks you to clear it.

| You type | The camera records in |
|---|---|
| a name: `focus-test` | `<folder of the nights>/focus-test`, inside the folder of the nights chosen for the camera |
| a path that begins with `/` or `~/` | nowhere: Start refuses it |

It is always a name, never a path: Campaign writes only in the folders of the nights chosen in
[Machine, Disks and folders](prepare.md#disks-and-folders), and only in those open for writing. To record
somewhere else, add that folder there first. A name never leaves the folder of the nights, and cannot be the name of
a night (a date such as `2026-12-13`): choose that night in the list instead. The Viewer lists the folder with the
other nights.

### A folder that exists already

When the folder chosen (the night of this camera, or the custom output folder) already holds a recording, the top of
the confirmation names it and its title becomes **Add to a folder that exists already?**. If a check failed too, the
title is **Start anyway?**: read the line at the top, which still names the folder.

- **Add to the existing recording**: the new acquisition is added to it. Nothing is erased, and the Viewer shows both
  one after the other, as one night. This is what you want after a night that stopped by itself, or to go on after a
  pause.
- **Cancel**, then another night or another name: for a recording of its own.

## Choose the camera

The list holds the cameras seen now; **Look again** after plugging one in. The fields under it are those of that kind of
camera: a field left empty takes the default written in grey. Your values are kept in your browser, camera by camera.

**Name (its folder in the night).** A name of your own for the camera: East, Zenith… Give it before its first night: a
new name is a new folder.

The line under the fields says how much this camera writes per hour, how many hours the disk holds and how much the night
needs.

**Folder of the nights.** The one with the green star in [Machine](prepare.md#disks-and-folders), unless you choose
another one here. Your choice holds for this camera until you choose the one with the star again.

!!! warning "Use a USB 3 port and cable"
    A Basler camera on USB 2 cannot carry its frames: Start refuses it.

!!! warning "On a small board, mind the power of the USB ports"
    Where Campaign knows what the USB ports give (the Raspberry Pi 4 and 5 for now), the check *USB power* adds up what the
    camera and the disks may ask. When it is more, it warns that the camera or the disk may be cut during the night: put one of them on a USB 3 hub with its own power
    supply.

### Compression

| Choice | Files | Use it when |
|---|---|---|
| *zstd* | the smallest | the default, when the camera driver has it |
| *lz4* | larger than zstd | the processor is too busy: it is lighter |
| *none* | the raw frames | you want no compression at all |

*zstd* and *lz4* lose nothing: every frame is given back bit for bit. The gain depends on your sky: **Measure the
compression** tries it on the frames of the camera and says how many hours the disk would then hold.

### Codec: raw files, or videos

The compression above loses nothing. The **Codec**, in the Advanced mode, goes further: once a raw file is closed, a program
encodes it in a video, compares the video with it image by image, then **removes the raw file**. It works with **Full
recording** (each segment) and with **Meteors only** (each event).

*Raw* keeps the files of the camera. Else three choices make the video, which fit your camera, your disk and your machine:

- **Codec**: *H.264* is the quickest for its size. *H.265* is slower, and smaller in high quality. *FFV1* never loses anything and
  shows any image at once in the Viewer.
- **Bits**: how many of the bits of each pixel are kept, the high ones. *8* makes the smallest files, and FMDT works on 8
  bits. *10* keeps more of the faint trail of a meteor.
- **Quality**: *lossless* gives these bits back exactly; *high quality* is a few gray levels away at most, and smaller.

| | Size of an image | Images per second | Meteors FMDT finds again |
|---|---|---|---|
| *Raw*, with *zstd*, 12 bits | 915 kB | | all |
| H.264, 8 bits, lossless | 64 kB | 25 | all |
| H.264, 8 bits, high quality | 19 kB | 22 | 37 of 38 |
| H.264, 10 bits, lossless | 592 kB | 6 | all |
| H.264, 10 bits, high quality | 120 kB | 9 | 19 of 20 |
| H.265, 8 bits, lossless | 70 kB | 3.5 | all |
| H.265, 8 bits, high quality | 9 kB | 4 | 19 of 20 |
| H.265, 10 and 12 bits, high quality | 105 and 104 kB | 1.6 and 1.4 | 19 of 20 |
| H.265, 10 and 12 bits, lossless | 663 and 1299 kB | 1.4 and 1.3 | all |
| FFV1, 8 bits | 106 kB | 49 | all |
| FFV1, 10 and 12 bits | 726 and 1181 kB | 13 and 8 | all |

Measured on real nights, 1920 × 1200 on 12 bits. The images per second are those encoded **and compared** by a Raspberry Pi 5
that did nothing else, at the speed *superfast* where there is a choice: *ultrafast* does about twice as many on 10 bits. The meteors
are labelled ones the detection had found: a difference of one or two says little.

- **Without loss, 10 and 12 bits are large**: most of what they keep is the noise of the sky. On 12 bits a video is larger than the raw files
  compressed with *zstd*; its use is to be read by other programs.
- What your camera cannot give (10 bits of an 8-bit one) or your ffmpeg cannot make is greyed, with the reason.

!!! danger "There is no way back"
    A 12-bit camera kept on 8 bits loses its 4 low bits for good, and with them the finest shades of the sky. The
    detection does not need them; a precise measure of brightness does. When in doubt, keep *Raw*. The codec goes back to
    *Raw* each time the page is opened, after each start, and when another camera is chosen in the tab.

**Speed** is the time the encoder takes for each image: *ultrafast* makes the largest files, *fast* the smallest (some choices have one speed only). With **Full
recording** the encoder has to follow the camera. **Measure the encoder** says whether it does: it takes real
images from the preview of the camera, encodes them at each speed in about half a minute (longer for H.265), and shows how many images
per second this machine does. It does nothing while a camera records.

A machine that is **too slow loses nothing** while the disk has room: the raw files wait on the disk, take their room, and are encoded after the
night. Start warns you, with how long that takes and how much room it needs, and lets you go on. It warns too when the videos
measured are larger than the raw files.

The detection and the camera take their part of the processor during a night, and the encoder then does about half of what was
measured: only a speed that does twice the rate of the camera follows it. Any other falls behind, and the raw files that wait
take room until the encoder is done after the night: Start counts them in what the disk holds. In the
Viewer nothing changes, but the line of the image says *10 bits (H.264)*. With **Multiple nights**, an evening that cannot be
encoded is recorded raw, and so is one asked for the meteors only that has to be recorded in full. ffmpeg is needed; without it only *Raw* can be chosen.

### Black level

For a Basler camera. Too low, the camera cuts the dark half of the noise of the sky, and faint meteors with it. In the
dark (night sky, or the cap on), click **Calibrate the black level**: it takes about 30 s. In Monitor, *Pixels at 0*
should then read 0 %.

??? note "Segment length, RAM frame pool"
    Leave them empty unless you have a reason. The recording is cut in files, the segments, of 120 s (10 to 3600 s).
    The RAM frame pool holds the frames in memory while the disk is slow for a moment. The note beside it
    says how many seconds it holds. On a machine with little memory, take less: Start refuses a pool that leaves too
    little memory to the rest.

## Choose the detection

A preset of [FMDT](https://github.com/alsoc/fmdt) holds every setting of the detection for one sensor and one lens; its
name says which. The list offers first those made for your camera. **See / edit** shows all its values and saves your
changes as a preset of your own.

**Restart FMDT every (h)**, in the preset, starts FMDT again by itself after that many hours, the recording going on.
FMDT slows down as its run gets long; over nights of twelve hours and more, a restart every few hours keeps it up with
the camera. Empty: never. At each restart a few frames are not seen by the detection (they are recorded all the same).

On a machine where FMDT is not installed, **No detection** is ticked and cannot be unticked.

The recording does not depend on the detection: with **No detection**, or if FMDT fails, all the frames are kept and
the detection can be run later.

FMDT is not asked for a video clip of each meteor: while it encoded one it read no frame, and missed what crossed the
sky meanwhile. Campaign makes [the clip](../viewer.md#play-a-clip) of a meteor when you open it, from the recorded frames.

## Keep: the full recording, or the meteors only

**Full recording**, the choice the form opens with: every raw segment of the night stays on the disk. A night of a
camera of a few megapixels takes hundreds of gigabytes.

**Meteors only** is for nights that follow one another for weeks on one disk. It is made of what FMDT finds: once it
is chosen, **No detection** is unticked and cannot be ticked, for every camera of the start. The night is recorded as
always, and while it records:

- each meteor FMDT finds is copied aside, in `events/` of the night, with the **Margin** before and after it (2 s
  when the field is empty);
- the raw frames stay on the disk for the time of the **Buffer** (60 min when the field is empty; 5 min at least, and
  three segments). This is the time left to FMDT to look at them, and to you: a passage you label in the Viewer while
  it is still in the buffer is kept too, whatever its class;
- past the buffer, **the images of a segment that holds nothing more to keep are removed**, and cannot be brought
  back. The `.csv` of every segment stays: the time and the number of each frame of the night are kept.

!!! warning "What FMDT does not find is lost"

    With **Meteors only**, a meteor the detection misses is removed with the rest once the buffer is past. Use it with
    a preset you have checked on full nights of the same camera and lens.

What is kept besides the meteors: the moments FMDT did not look at, when they last 30 s or less (a restart of FMDT).

**When FMDT was away for longer** (it failed, or you stopped it), the images of that time are read again from the
buffer and given to a **second look of FMDT**, slowly, beside the one that follows the camera. What it finds is kept as
any meteor. The tile **Keeper** of Monitor says when one runs.

- **FMDT stopped from Monitor** (**Stop FMDT**): nothing it has not looked at is removed meanwhile, however long, so
  the disk fills at the rate of the camera; an alert says how long the disk holds at that rate. Once FMDT runs again,
  those images get their second look.
- **FMDT that failed and stays away** (given up after five quick failures, until **Try FMDT again**): the second
  looks go on with the images of the buffer, ten minutes at a time. On a small machine they are slower than the
  camera.
- **Images that leave the buffer without any look of FMDT are removed**: when FMDT stayed away longer than the buffer
  holds and the second looks did not keep up, or when no second look could read them. While the night records, Monitor raises an
  alert (**removed without analysis**); afterwards the Keeper tile of the night shown counts them. The journal of
  the keeper (`events/keeper.jsonl`) always names the frames. The images
  recorded while FMDT was stopped from Monitor are never removed so while the night records: they wait. Once the
  night is over, those no second look could read (two tries failed, or none can be started) are removed too.

When the night **reaches its end**, what is left of the buffer is emptied in the same way, a few minutes after the
end. A night that ends otherwise (stopped by hand, a camera that failed, a disk that stayed full, the machine shut down) **keeps its
buffer**. Monitor then lists it under **Buffer left**, with the button **Remove what is left**
([Watch the night](watch.md)); the log of the night also gives the command that empties it (not after a power cut,
where nothing could be written), and a night started again in the same folder that reaches its end empties it too.
**The next start of the same camera in another folder empties it without asking**, whatever its mode, once that
camera records (a keeper still at work in the old night, or a disk that does not answer, is asked again for about
25 minutes): a camera does not pile up buffers night after night. Look at a buffer left, or copy it,
before that camera is started again.

The mode is refused, and the line beside the button says why, when:

- a camera of the start cannot have the detection (its driver does not feed FMDT, or FMDT is not installed), or its
  preset lacks the FMDT option `--trk-all` (the presets shipped
  have it);
- a segment is longer than 300 s, or the buffer shorter than three segments;
- the driver of the camera does not announce its segments (a driver written before this mode: the two shipped do);
- the folder of the night already holds a full recording of that camera. A folder keeps one mode: choose another
  night, or a custom output folder. The other way round, a full recording is refused in a folder that keeps only
  its meteors.

### Compress the old events later

With **Meteors only**, tick **Compress the old events of these nights** to have the raw file of each event replaced, later, by a video several times
smaller. The box is never ticked beforehand.

- **Older than (days)**: an event goes once it was recorded that long ago (30 to begin with).
- **Or under, free on the disk (GB)**: the oldest events go as long as the disk has less free space than this. Give it well above *Keep free on the
  disk*, under which the camera stops writing. Empty: never for want of room. The two may be given together.
- **Codec, Bits, Quality**: the choices of the [codec of a night](#codec-raw-files-or-videos). To begin with: H.264, 10 bits, high quality, about 8
  times smaller.

It is done between the nights, when no camera records, one event at a time, from the oldest: the video is compared with the raw file image by image, and
**the raw file is then removed**, which cannot be undone. An event that does not pass keeps its raw file, and so does one whose video
would not be at least a fifth smaller: a very clean or simulated image can weigh less raw. Monitor says how far it is, and has a
button that [pauses it](watch.md#change-the-end-or-the-detection).

Only the nights started with this box are concerned: never a night recorded before, a full recording, a copy of a night on another disk, a folder of a night
that was moved or renamed since, nor a folder that is read only. Nothing goes by its age while the clock of the machine is not trusted; and the events of a night
that began while it was not are never compressed by their age, only for want of room, last. A camera whose *Codec* is not *Raw* writes videos from the start: nothing
changes for it.

On a machine without FMDT, **Meteors only** is greyed out and the form says why: nothing would find the meteors to keep
(install steps `fmdt-src` and `fmdt-build`).

The choice is the same for every camera of the start. The form never opens on **Meteors only**: it is chosen again at
each start, and the confirmation says it in capitals. Its margin and its buffer are kept from one start to the next.
A [schedule](#multiple-nights) keeps the choice for all its nights; an evening that cannot keep only its meteors (its
folder holds a full recording made that day, for instance) is recorded in full, and Monitor says why.

How much room it takes: the buffer (its minutes at the rate of the camera, said under the fields), then the events.
On two real nights of the Geminids the events were 2 to 5 % of the raw data; the pre-flight checks and Monitor count
5 %, which is an estimate.

## Several cameras

**+ Add a camera** adds a tab, with its own camera, settings, folder, compression and preset. **Start** launches every
tab at once, and each camera is then recorded on its own: one can be stopped while the others go on. Two cameras may
write on two disks.

To add a camera while others already record:

1. Click **+ Add a camera** and choose the new one.
2. Remove the tabs of the cameras that record (**×** on the tab): Start is refused while one of them is there. This does
   not stop their night.
3. Start.

## Options

| Option | Ticked |
|---|---|
| **Time log** | the clock of the machine, and the GPS when there is one, are noted through the night next to the frames. Keep it ticked |
| **Restart acquisition automatically after reboot** | a night cut by a restart of the machine starts again by itself ([below](#if-the-machine-restarts)) |
| **Start even if the clock is not synchronized** (*Advanced settings*) | a real camera starts with a clock that is not synchronized, or, with the manual time source, with a clock set by hand that cannot be trusted. The times of the frames may be wrong |

## Multiple nights

In **Duration**, **Schedule** chooses between **Single night**, started now, and **Multiple nights**: the camera of each
tab then records every evening by itself, from dusk to dawn, until the schedule is cancelled.

- **First evening**, **Last evening**: dates of evenings, in the time of the site. Empty: from this evening, without
  end. *From the 12th to the 14th* makes three nights, the last one ending on the 15th in the morning.
- **Night between**: the civil, nautical or astronomical twilights (the Sun 6, 12 or 18 degrees under the horizon).
  **Margin**: minutes after the evening twilight and before the morning one.
- The form shows the next nights, with their times, and the position they are computed from: the GPS, or the position
  typed in [Machine, Site](prepare.md#the-site). Without any position the schedule cannot be made.
- The button reads **Schedule the nights**. The checks are those of the first night; they are made again each evening.
  When it is night already, the first night starts at once.

Each night is an ordinary night, in the folder of its evening. The nights go on when the page is closed, when the
dashboard stops, after an update of MeteorLink and after a restart of the machine. An evening whose night cannot
start (no camera, no disk) is tried again until dawn, then said in Monitor; the next evening starts all the same.
A night that ends before dawn without being stopped (a camera that plays a file to its end) is started again the same
way.

The nights of a schedule start by the same rule as a night started by hand: a real camera does not start while the
clock is not synchronized, unless the schedule was made with **Start even if the clock is not synchronized** ticked.
The schedule waits for the clock, and Monitor says so ([Scheduled nights](watch.md#scheduled-nights)). On a machine
that has no GPS fix and no Internet on the field, choose **Manual** as the time source and set the clock before you
leave ([The clock set by hand](../time.md#the-clock-set-by-hand)), or tick the box: otherwise no night will be
recorded.

Starting a night by hand is refused for a camera that has a schedule. Making a schedule again for the same camera
replaces the first one, from the next night.

To see the schedules and to end them: [Monitor](watch.md#scheduled-nights).

## If the machine restarts

With **Restart acquisition automatically after reboot**, a night cut by a power failure starts again by itself, in the
same folder, until its planned end. It first waits for the disk, the camera and the clock; Monitor says for what.
Without the option the night ends there, and a notification says so.

## Without a camera

- **The demo camera** plays videos as if a camera gave them, through the whole chain: raw files, detection. Choose
  it in the camera list. Its playlist is a small file you write
  ([Cameras and dependencies](../cameras.md)); `drivers/demo/example-playlist.toml` is an example. On an installed
  machine, put it in `~/.config/meteorlink/drivers/demo/` and click **Look again**; the videos need ffmpeg (installer
  step `more-packages`).
- **The pylon camera emulator** gives a test pattern, when the Basler driver is built.

Such a night is marked *simulated* everywhere. It is the way to try MeteorLink Campaign on any
machine, before a camera is there.

Next: [Watch the night](watch.md).
