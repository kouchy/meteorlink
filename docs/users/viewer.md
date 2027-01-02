# The viewer

The viewer plays a recorded night frame by frame. It is the same in both applications: the **Viewer** tab of MeteorLink
Campaign, and the page of a session in MeteorLink Catalog.

![The viewer with six numbered marks: the source, the image menus, the playback bar, the timeline, the list of the objects and the ground truth](../assets/screens/viewer-numbered.webp){ width="100%" }

1. **Source**: the night shown (Campaign only; in the Catalog, the page is that of one session).
2. How the image is shown, and what is drawn over it: **Image ▾**, **Draw ▾**, **Hide**.
3. The playback bar: play, one frame at a time, the previous and the next object.
4. The timeline of the night.
5. The list of the objects of the timeline. The legend above it gives their colours.
6. The ground truth: the labels, the proposals. In Campaign, what you [download](#download) has a block of its own, between 4 and 6.

## Find a meteor

1. Press ++n++: the viewer goes to the next meteor. ++p++ goes back.
2. Press ++space++ to play. ++arrow-left++ and ++arrow-right++ move one frame at a time.
3. Slow it down with **Speed**, down to ×0.25.

**Objects list** holds every meteor: click a line to go to it. **Show ▾** chooses the kinds of
objects listed, **Columns ▾** the columns.

!!! tip "The keys do nothing?"
    The keys of the viewer do not work while the cursor is in a text field, nor just after you tick a box or move a
    slider: click the image to give them back. After a choice made with the mouse in a list (Source, Speed, refresh…),
    they go to the viewer again at once. All the keys: ++question++ in the page, or
    [Keyboard shortcuts](shortcuts.md).

## The timeline

The timeline (4) shows the whole night, then as little of it as you wish. It is a block of its own, under the
image or [beside it](#move-the-panels), with its buttons beside its title. A click on the title **folds a block** to one line, which says in a few words what it holds, and another one unfolds it:
the timeline, **Download**, **Ground truth** and **Objects list**, and on a phone the preview. The chevron at the end of the line does the same, and your browser
remembers.

The buttons of the timeline:

| Button | What it does |
|---|---|
| **↕ Low** | a lower timeline, to leave room for the rest; again: as high as before |
| **Details** | shows or hides what is under the timeline: its legend, and the line that describes the image shown (time, segment, frame, levels). Shown under the image of a computer, hidden beside it and on a phone, until you choose; your browser remembers |
| **Wheel zoom** | switches the zoom of the timeline with the wheel off, when it zooms while you scroll the page |
| **⟦ Start**, **End ⟧** | choose the [passage to download](#choose-the-passage) |

| To | Do |
|---|---|
| go to a moment | click, or drag along the night |
| go to an object, or select it | click its marker: what a click would take is lit under the pointer |
| zoom | the wheel, or ++shift+arrow-up++ / ++shift+arrow-down++. After a click in the Timeline block, ++arrow-up++ / ++arrow-down++ alone zoom too: its frame is lit while they do |
| move along a zoomed timeline | drag the frame of the strip under it, which shows the whole night; a click on the strip goes there. The playhead stays where it is |
| see the whole night again | double-click, or ++d++ |

It has two lanes. The legend under the timeline gives the colours.

- Above, what **FMDT detected**: the meteors are orange, with a strip in the colour of their label once somebody has
  labelled them. A reviewed night looks green, as in the picture.
- Below, the **ground truth**: the labels made by people, each class in its colour.

The background is striped: one stripe per file of the recording (two minutes each, unless you changed it), with the UTC
time of its start. The timeline counts frames: a moment that was not recorded takes no room on it, the times under the
stripes jump.

Such a moment is a **hole**, and it is shown: a vertical cut with a small arrow at its top, where the frames stop and
start again. The line is solid when the recording was stopped and started again, dashed when frames were lost while it
ran (one second or more missing between two frames). Leave the pointer on a cut to read how long nothing was recorded; click it to go to the first frame after it, where a line over the image says it too (an object right under the pointer comes first, but on the arrow).
When the playback or a step goes through a hole, a line over the image says so for a few seconds, with the time
missing. The durations (of an object in the list and in its card, of the zoom, of the night, *behind live*) count the
holes: they are real times, not a number of frames divided by the rate of the camera.

A hatched part of the timeline named **not kept** holds frames whose images are no longer on the disk: their numbers and
their times are known, the image shown in their place says *not kept*, and a step goes over them, saying so.
**Play** goes through them at the speed chosen: the picture counts their frames, the playhead moves along the
timeline, and the images come back at the next frame that was kept. Inside such a part, the frames that were kept as
an event (around a meteor, or a passage somebody labelled) are not hatched: they are shown as any other
frame, and the line under the image names the event they come from.

## The image

| Control | What it does |
|---|---|
| **Image ▾** | how the image is shown (below). It changes what you see, never the data |
| **Draw ▾** | what is drawn over the image, and how strongly: the tracks of FMDT, the labels, their names. **Frames before it** sets how many frames before an object the Viewer lands when you go to it (previous, next, the list, the timeline): 0 to 50, 5 at first |
| **Hide** (++h++) | hides everything drawn over the image, to see the object itself |
| **⛶** | the image in full screen. The tools of the playback and of the display (previous and next meteor, step, play, speed, refresh, **Image ▾**, **Draw ▾**, **Hide**) are then on one line at the bottom of the image; **▾** beside **⛶ exit** hides that line, **▴ tools** shows it again On a phone, a finger on the image plays or pauses (on an object, it selects it) |

The choices of **Image ▾**, here opened over the live view of a simulated night on a small ARM machine. The mark beside the
images per second is yellow: at that moment the rate asked (every frame) was not quite held.

![The Image menu open in the Viewer: Resolution, Gain, Curve, Auto levels and Transfer compress](../assets/screens/campaign-image-menu.webp){ width="100%" }

| Choice | Values | Use it to |
|---|---|---|
| **Resolution** | 1/1, 1/2, 1/4 | see every pixel (1/1, to focus), or get lighter and faster images (1/2, 1/4) |
| **Gain**, **Curve**, **Auto levels** | ×1 to ×16; linear, sqrt, log | brighten a dark sky |
| **Transfer compress** | none, deflate, zstd (js), zstd (wasm) | send smaller images on a slow link |

With **Transfer compress**, the machine sends the image in a compact form that the page puts back together: the same
image, in fewer bytes.

| Transfer compress | What is sent |
|---|---|
| *none* | a PNG image |
| *deflate* | the compact form, about 1.5 times smaller than the PNG |
| *zstd (js)* | the same form, 10 to 25 % smaller again, and quicker to make on the machine |
| *zstd (wasm)* | as *zstd (js)*, unpacked faster by the page. It is the choice by default |

Your browser remembers the choice. The line under the timeline gives, for each image, its size, the form it really
came in and the time it took. A machine that cannot make the form asked sends a PNG; a browser that cannot use the
WebAssembly module unpacks in JavaScript.

## Images per second

**A night kept as a video** ([Codec](campaign/start.md#codec-raw-files-or-videos)) is decoded by blocks of about a second. When you stop
on a frame, what follows is made ready at once, and a thin bar at the foot of **Play** fills meanwhile. Play can be pressed
before it is full: it starts when it is ready, and skips nothing (after 4 seconds it starts anyway, and may then skip frames). The details under the timeline are greyed while another
image is on its way. While a night is recorded nothing is made ready, the recording comes first: the playback of a
video may then skip frames.

The playback bar (3) holds the **refresh** list, and beside it the images per second your browser really shows.

**refresh** says how often a new image is shown.

| You are | refresh means | It starts at |
|---|---|---|
| following a running night, or a camera preview | the newest frame, that often | 1 s |
| playing a recorded night | one frame every that long, at the **Speed** chosen; the frames in between are skipped | *native* |

*native* is the frame rate of the camera: every frame. *half native* is one frame out of two. The two choices are
remembered apart.

The **number** beside it is what is really shown, with a mark:

| Mark | The images shown are | Meaning |
|---|---|---|
| green check | 90 % or more of what is asked | the rate asked is held |
| yellow triangle | 60 to 90 % | at the limit |
| red exclamation mark | under 60 % | far from the rate asked |

Just after a change, a dot and "–" say that the page is still counting.

A live view cannot show more new images than the camera makes: asked faster, it is held at the rate of the camera. The
rate asked is in the tooltip of the number.

### Where the time goes

Click the number: a bubble lists the steps of one refresh, with the milliseconds of each, on average over the last
images.

![The bubble of the images per second: the steps of the machine, of the network and of the page, with their milliseconds and a bar for each](../assets/screens/campaign-rate.webp){ width="100%" }

In this picture a small ARM machine records the demo camera (2048 × 1536 pixels, 25 frames per second) and detects while it
serves the image, and every frame is asked (*native*). Look for the longest bars, then at the last lines: the rate asked
and the rate shown. The numbers change from one moment to the next. A step that was not done is not listed.

One line is not a step of the image: **wait in the browser**. It is the time a request spent in your browser before
it left for the machine, and the time its answer waited there before the page took it. A browser holds a request when
it has no connection free, or when the computer is busy with something else. This time is yours, not the network's:
the line **latency** counts only from the moment the request really left.

The picture below gives the same steps in the order an image goes through them. Read the bubble with it: the longest
bar is the step to act on.

![The way of a frame: six steps on the field machine, two on the network, three in the page of the browser](../assets/diagrams/campaign-frame-path.svg){ width="100%" }

| The slow part is | What to do |
|---|---|
| **machine**: read, decompress | build the C module (below); choose the *Performance* mode of the [processor](campaign/prepare.md#the-processor) |
| **machine**: image, bit planes, compress | a smaller **Resolution** |
| **network**: download | a smaller **Resolution**, another **Transfer compress**; a 5 GHz access point |
| **network**: latency | come closer to the machine; fewer people asking a fast refresh |
| **this page**: wait in the browser | a slower **refresh**; keep the page in front and close what loads the computer; another browser |
| **this page**: decompress, image, draw | *zstd (wasm)*; a smaller **Resolution**; another browser or computer |
| nothing stands out | a slower **refresh** |

With *Transfer compress* on *none*, the steps 5 and 6 are one, *make the PNG*, and the page decodes the PNG instead of
the steps 9 and 10.

The C module is a small optional part of the installer that does the slow steps of the machine. On a small ARM machine it
decompressed and checked a frame of the demo camera in about 5 ms instead of 17 (measured in December 2026). The time
varies with what else the machine does: the bubble above shows more. To build it (it needs the C compiler of the step
`build-tools`):

```bash
install/install.sh --profile campaign --only decoder
```

Then restart the dashboard: the installer gives the command.

Under the table of the bubble: what the images take of the network, and the rate asked against the rate shown. The
images are asked ahead, a few at once, so one image may take longer than the period and the rate still be held.

## Move the panels

The panels, the timeline included, can be moved on a computer: drag their grip ⠿ to the left or to the right of the image, or use the buttons ◧ ⬓ ◨ of
their title. Drag a bar between two panels to resize them. Your browser remembers the layout.

Under the image, the blocks are one above the other:

- **Their order**: drag the grip of a block before or after another one. A line shows where it goes; the page scrolls when you come near its top or its bottom.
- **Their height**: drag the small bar under a block. A double-click gives back the usual height.

## Play a clip

In Campaign, **▶ clip** in the list of the objects (5), and the list of the last meteors in
[Monitor](campaign/watch.md#change-the-end-or-the-detection), play a small video of an object, in a loop: its frames, with a second
before and after. You need ffmpeg on the machine, as for the videos.

- The clip is made when you open it, which takes a few seconds the first time. It is kept apart, never in the folder of the night, so a
  night that is read only has its clips too. The 400 played last are kept.
- It shows the whole image, reduced, with nothing drawn. Tick **around the meteor** to see that part at full size, or **labels**,
  **FMDT**, **UTC time** to draw them.
- **Speed** slows it down to ×0.1, **◀ clip** and **clip ▶** go through the list, **Viewer** shows the object there, and **⬇ clip** saves
  the clip.
- A clip stops where the recording stopped or where the frames were not kept. An object that was not kept has no clip.

In a night recorded by an older version, **⬇ FMDT's** gives the clip FMDT made at the time. To show or to keep a passage at its best, make
a video instead, as below.

## Choose the passage

What you download (a video, the frames, their metadata) is a passage of the night. Choose it with two marks in the timeline:

1. Go to the first frame you want and click **⟦ Start** (or ++i++).
2. Go to the last one and click **End ⟧** (or ++o++). Both frames are in the passage.

The passage is coloured in the timeline, and its frames and its duration are written beside the buttons. Drag a flag, at the
bottom of a mark, to move it: the frame under it is shown meanwhile. **✕** removes the two marks. They go too when you open
another night.

The passage turns to the colour of the warnings when it is plain that something cannot be made of it, and the line says what: in
Campaign, no video goes through a stop of the recording; where videos are limited, they have 1500 frames at most; and a ZIP of frames 2 GB. What is
checked when you download says the rest.

Without marks, the passage is the object selected with a second before and after, or else two seconds around the frame shown.

In the Catalog, the **Download** menu takes the passage chosen so, and the rest of this page says what you get.

## Download

In Campaign, the **Download** block is under the timeline, folded to one line that says what is selected. It unfolds with a click on its title, and by itself when
you put the two marks. Like the other blocks, it can be [moved](#move-the-panels) beside the image. In the Standard mode it shows less: the video,
the labels and the metadata, with their main settings.

**Selected**, at its top, is what you will get, with its frames, its duration and its time:

- **the object** selected, with some seconds before and after: one, unless you type another number in *Margin* (0: the object alone);
- **between Start and End**, the two marks of the timeline;
- **around the frame shown**, with as many seconds on each side.

The last one you chose counts: select an object and it is the object, move a mark and it is the passage. The list takes another one. You may
also type the first and the last frame: this puts the two marks.

Then choose what you want of it:

| | What you get | For |
|---|---|---|
| **Video** | an MP4 of the frames as they are shown | looking and showing |
| **Frames** | the frames themselves, in a ZIP | measuring and keeping |
| **Labels** | the ground truth, in JSON: that of the passage or of the whole night; or the file of the whole night for fmdt-check | knowing what each object is |
| **Metadata** | the time of each frame, the camera, the objects, in JSON ([what it holds](../metadata-format.md)) | computing |

Under them, a line says what it will be: how many frames, about how large, how long it takes to make. When it cannot be made, the line says why.

A video and a ZIP are made by the machine first: a bar shows how far it is, with **Stop**, and the download starts by itself. Meanwhile the button waits for that very file; change something and you may ask for another one, which is made next. You may go on
with the Viewer meanwhile, ask another one, or look at another tab: a bubble at the top right then shows the bar. You may even close the page: the
same browser finds it again when you open it, for a day, unless Campaign was started again meanwhile.

**With the position of the camera**: tick it to write where the camera was in the metadata, for a triangulation. It is private, never ticked
beforehand, and only there when the night has a GPS log. Nothing else you download says where the camera was, unless a label or the name of
the camera does.

## Make a video

Choose the whole image or the part around the object, the speed (that of the night, or slowed ×½, ×¼), and what is drawn over it: nothing,
unless you tick the labels, the detections of FMDT or the UTC time. What is drawn hides the pixels under it.

**Margin** (Campaign), beside *around the object*: how many pixels are kept on each of its four sides, from where it begins to where it ends; the part is 32 pixels wide and high at
least, and stops at the edges of the image. Empty,
the page chooses: 80 pixels, made wider to a 4:3 image. The clips have the same field, and the same value.

- **How long**: in Campaign, an operator (everybody in open mode) may take as much as the disks of the machine have room for
  ([where it is made](#where-a-download-is-made)). An observer, and a
  visitor of the Catalog, have 1500 frames at most (one minute at 25 images per second).
- **How large**: on a Raspberry Pi 5, one second of a 1920×1200 camera takes two to three seconds to make and weighs about 5 MB. An hour is more
  than two hours of work and 17 GB: take **around the object**, or a shorter passage, when that is too much.
- **Codec**: *H.264* plays everywhere. *H.265* is about 3 times smaller and takes 4 times as long to make; the faintest meteors lose up to a quarter of
  their light in it, and some browsers and players do not read it.
- **No hole**: a video plays its frames at a steady rate, so it never goes through a hole of one second or more, nor over frames that were not
  kept. A passage across one is refused, with the time missing.

!!! note "A video is to be shown, not measured"
    Its image is adjusted and compressed. To measure, take the frames themselves, as below.

## Take the frames

The frames of the passage, as they were recorded, in a ZIP. An operator may take as many as the disks of the machine have room for; an observer 2 GB
at most, and a visitor of the Catalog what the site allows.

| Format | What is in the ZIP |
|---|---|
| **Raw (.bin)** | a small night: the frames one after the other, the time of each one, the size and the pixel format. [Python](python.md) reads it as any night |
| **Compressed (.binz)** | the same, compressed without loss |
| **FITS cube** | one cube for astropy or ds9, and the time of each frame |
| **Video (.mkv)** | a small night too, its frames encoded in gray: their own values, not the image the page shows |

**Video (.mkv)** offers the choices of the [codec of a night](campaign/start.md#codec-raw-files-or-videos): H.264, H.265 or FFV1, the 8, 10 or 12 high bits of each
pixel, lossless or high quality. **Effort** is the time taken for each frame. The table there tells how large and how long: several of them are much slower than the
camera. Each video is compared with its frames, one by one, before it goes in the ZIP. The README says how to read the values with ffmpeg.

Each ZIP also holds [`metadata.json`](../metadata-format.md) (the camera, the objects labelled and detected), a README and the
SHA-256 of every file.

## Where a download is made

Campaign makes a video or a ZIP in full, then your browser downloads it. It makes it in the **default** folder of the nights (Machine > Disks and folders),
hidden (`.meteorlink-making`), and removes it afterwards: an hour after it was downloaded, a
day when nobody came for it. 50 GB of that disk are left free.

- **A folder that is read only is never used**: a night it holds can be downloaded, its file is made elsewhere.
- **A camera goes first**: nothing is made on a disk where a night records. A night that begins there ends what was being made, and removes what waited there: ask it again.
- **No default folder, or no room in it**: it is made on the disk of the system.
- **While it is made**, its folder cannot be marked read only, nor its disk unmounted: stop it, or wait.

**A night kept in videos** ([Codec](campaign/start.md#codec-raw-files-or-videos)) gives its frames decoded, on the 8, 10 or 12 bits its
videos hold. The line above the button says so before you download, and the README says by how much to multiply the values to come back to
those of the camera, and whether the video changed them. Frames kept in two ways (raw ones and a video) are taken apart, and
frames that were not kept are refused.

## What differs between the two applications

| | Campaign | Catalog |
|---|---|---|
| What you open | your nights, the night being recorded, the camera preview | the published sessions |
| Labels | the ground truth, changed by the operators (shown, not changed, in a [folder that is read only](campaign/prepare.md#a-folder-that-is-read-only)) | the published ones, read only; or **Mine**, your own, in your browser |
| More | [the live view](campaign/watch.md#see-the-sky-live), [labelling](campaign/review.md) | [downloads](catalog/downloads.md), a link to the frame shown, [proposing your labels](catalog/proposals.md) |

All the keys: ++question++ in the page, or [Keyboard shortcuts](shortcuts.md).
