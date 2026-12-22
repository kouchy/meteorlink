# The viewer

The viewer plays a recorded night frame by frame. It is the same in both applications: the **Viewer** tab of MeteorLink
Campaign, and the page of a session in MeteorLink Catalog.

![The viewer: the image, the playback bar, the timeline and the list of the objects](../assets/screens/viewer-numbered.webp){ width="100%" }

1. **Source**: the night shown (Campaign only; in the Catalog, the page is that of one session).
2. How the image is shown, and what is drawn over it.
3. Play, one frame at a time, the previous and the next object.
4. The timeline of the night.
5. The objects of the timeline.
6. The labels, the video, the proposals.

## Find a meteor

1. Press ++n++: the viewer goes to the next meteor. ++p++ goes back.
2. Press ++space++ to play. ++arrow-left++ and ++arrow-right++ move one frame at a time.
3. Slow it down with **Speed**, down to ×0.25.

The list **Objects on this timeline** holds every meteor: click a line to go to it.

## The timeline

The timeline shows the whole night, then as little of it as you wish.

| To | Do |
|---|---|
| go to a moment | click, or drag along the night |
| zoom | the wheel, or ++arrow-up++ / ++arrow-down++ |
| see the whole night again | double-click, or ++d++ |

It has two lanes: what **FMDT detected** (meteors in orange), and the **ground truth**, the labels made by people. A
break in the bar is a moment that was not recorded.

## The image

- **Image ▾** brightens a dark sky: gain, curve, levels. It changes what you see, never the data. Resolution 1/2 or 1/4
  is lighter on a slow link.
- **Draw ▾** chooses what is drawn over the image, and how strongly. ++h++ hides it all.
- **⛶** shows the image alone, in full screen.
- **Refresh** says how often a new image is asked. When the number beside it turns into a warning, click it: it says
  what is slow, the machine, the network or your browser.

The panels can be moved: drag their grip ⠿ to the left or to the right of the image.

## Make a video

**Video…** makes an MP4 of the object selected, or of the frames shown: the whole image or a part around the object, at the
speed of the night or slowed down, with or without the labels, the detections and the time. One minute at most.

!!! note "A video is to be shown, not measured"
    Its image is adjusted and compressed. To measure, take the frames themselves: an
    [extract](catalog/downloads.md) from the Catalog, or the files of the night with [Python](python.md).

## What differs between the two applications

| | Campaign | Catalog |
|---|---|---|
| What you open | your nights, the night being recorded, the camera preview | the published sessions |
| Labels | the ground truth, changed by the operators | the published ones, read only; or **Mine**, your own, in your browser |
| More | [labelling](campaign/review.md) | [downloads](catalog/downloads.md), a link to the frame shown, [proposing your labels](catalog/proposals.md) |

All the keys: ++question++ in the page, or [Keyboard shortcuts](shortcuts.md).
