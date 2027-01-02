# Keyboard shortcuts

The viewer of a night is the same in MeteorLink Campaign (tab **Viewer**) and in MeteorLink Catalog (the viewer of a
session), so its keys are the same in both. The page lists them itself: the key ++question++, or the keyboard button
next to the **Source** list, opens the sheet. This page follows that sheet, and adds what it leaves out.

The five keys to know first:

| Keys | What |
|---|---|
| ++space++ | play / pause |
| ++arrow-left++ / ++arrow-right++ | one frame back / forward |
| ++n++ / ++p++ | next / previous meteor |
| ++h++ | hide / show what is drawn over the image |
| ++question++ | every shortcut, in the page |

!!! info "macOS"
    Where a table says ++ctrl++, the ++cmd++ key works too. The other keys are the same.

!!! tip "When the keys do nothing"
    The keys of the viewer do nothing while the cursor is in a text field or a drop-down list, nor just after you move
    a slider: click the image to give them back. A box you just ticked (*auto-advance*, *Auto levels*…) keeps only
    ++space++ and ++enter++, which tick it again. With ++ctrl++, ++cmd++ or ++alt++ held, only undo and redo work.

    A list in which you chose with the mouse (Source, Speed,
    refresh, Resolution…) gives the keyboard back at once. A list reached with ++tab++ and changed with its own arrows
    keeps the keyboard, to go on choosing: click the image to leave it.

## Viewer of a night

### Playback

| Keys | What |
|---|---|
| ++space++ | play / pause |
| ++arrow-left++ / ++arrow-right++ | one step back / forward (1 frame at ×1, 2 at ×2, 10 at ×10: the *Speed* list) |
| ++shift+arrow-left++ / ++shift+arrow-right++ | 25 steps |
| ++n++ / ++p++ | next / previous meteor |
| ++b++ | begin: back to the first frame |
| ++l++ | back to live (a recorded night: its last frame) |

### Timeline

| Keys or mouse | What |
|---|---|
| ++shift+arrow-up++ / ++shift+arrow-down++ | zoom in / out, from everywhere |
| ++arrow-up++ / ++arrow-down++ | after a click in the Timeline block (its frame is lit): zoom in / out; after a click on a row of the list of objects: the row above / below; elsewhere: the page scrolls, as in any page |
| ++d++, or double-click | the whole timeline |
| wheel | zoom at the pointer, unless **Wheel zoom** is off (then the wheel scrolls the page) |
| left click | go to this frame; on a marker: select the object |
| left click + drag | travel along the night |
| ++i++ / ++o++ | start / end of the [passage to download](viewer.md#choose-the-passage) = this frame |
| drag the flag of a mark, at the bottom of the timeline | move the start or the end of the passage |
| drag the frame of the strip under a zoomed timeline | move the part shown along the night (a click on the strip: go there) |

### Objects and ground truth

| Keys or mouse | What |
|---|---|
| ++u++ | next FMDT meteor to review (without a verdict) |
| ++shift+u++ | previous one to review |
| ++1++ … ++6++ | class of the selected object: meteor, false positive, plane, satellite, star, other (on a detection without a label: the verdict) |
| ++a++ | add an object at this frame |
| left click in the image | on an object: select it; while aiming (++s++, ++e++, ++k++): place the point, or pick the track |
| ++"["++ / ++"]"++ | first / last frame of the selected label = this frame |
| ++s++ / ++e++, then a click in the image | place the start / end point (the cursor is a square / a circle). The label then starts / ends at the frame shown: go to that frame first |
| ++k++ | link FMDT tracks to the selected label (then click the markers) |
| ++del++ | delete the selected label |
| ++q++ / ++esc++ | unselect, or leave the aim (in full screen ++esc++ leaves the full screen first: use ++q++) |
| ++ctrl+z++ | undo (the last 10 changes made in this page) |
| ++ctrl+shift+z++ | redo |

### Display

| Keys | What |
|---|---|
| ++h++ | hide / show what is drawn over the image |
| ++question++ | the sheet of the shortcuts |

### Also handled, not on the sheet

| Keys or mouse | What |
|---|---|
| ++backspace++ | same as ++del++ |
| ++ctrl+y++ | redo, same as ++ctrl+shift+z++ |
| drag a handle of the selected label in the image | the square (start) or round (end) point slides along the line of the object; the label then starts or ends at the frame shown |
| ++shift++ + drag a handle | moves the point freely (position only) |
| ++shift++ + click on ‹ or › of the playback bar | 25 steps, as ++shift+arrow-left++ / ++shift+arrow-right++ |
| drag an end of the selected label in the ground truth lane | its first or last frame |
| ++esc++ | closes the *Image* and *Draw* panels, the *Show*, *Columns*, *Stats* lists and the bubble of the images per second when one is open; in Campaign also the list of the cameras (**Camera: … ▾**, above the image of a preview). With none of them open, it unselects the object or leaves the aim |
| a click on the images per second | opens its bubble: where the time of a refresh goes; a click elsewhere closes it |
| a click elsewhere | closes the list of the cameras |

### Panels of the viewer (mouse)

| Mouse | What |
|---|---|
| drag the grip ⠿ of a panel | puts the panel at the left or the right of the image, or back under the timeline |
| drag the grip ⠿ of the playback bar | puts it above the image, or back under it |
| drag a bar between panels | width or height of the panels; double-click: back to the default size |
| drag the title of the *Draw* panel | moves it; its bottom-right corner resizes it; ⟲ puts it back |
| ⛶ on the image | the image in full screen, its tools on one line at the bottom; the keys above still work |

## Viewer of the Catalog

In the Catalog the labels shown are either the **Published** ground truth (read only) or **Mine** (kept in this
browser). With *Mine*, every key above works. With *Published*, nothing changes the labels and the sheet lists,
instead of *Objects and ground truth*:

| Keys or mouse | What |
|---|---|
| ++u++ | next FMDT meteor without a label |
| left click in the image | on an object: select it (what it is: the ground truth panel) |
| ++q++ / ++esc++ | unselect (++esc++ leaves the full screen first) |

Keys of the Catalog viewer only, for signed-in users:

| Keys | When | What |
|---|---|---|
| ++y++ | a proposal of labels is open (validators) | accept this object, then the next one |
| ++x++ | a proposal of labels is open (validators) | refuse this object, then the next one |
| ++shift+"["++ / ++shift+"]"++ (the keys that type `{` / `}`) | the *Thumbnail* panel is shown | start / end of the thumbnail = the frame shown |

++"["++ and ++"]"++ alone keep their meaning: the ends of a label.

## Meteor clip player

The player of the [clips](viewer.md#play-a-clip) of MeteorLink Campaign (lists of Monitor and of Viewer). While it is open its
keys win over those of the tab.

| Keys or mouse | What |
|---|---|
| ++space++ | play / pause |
| ++arrow-left++ / ++arrow-right++ | previous / next clip |
| ++f++ | full screen, and back |
| ++x++ | close |
| ++esc++ | close (in full screen ++esc++ leaves the full screen first: use ++x++) |
| click outside the player | close |

## On a touch screen

MeteorLink Campaign on a screen under 700 px wide (a phone):

| Finger | What |
|---|---|
| a long press on a button or a value | its explanation (what a mouse shows by hovering); a short tap does it too on what is not a control |
| one finger on the timeline of the Viewer | go to this frame, travel along the night |
| two fingers on the timeline, spread or pinched | zoom in / out, unless **Wheel zoom** is off |
| two quick taps on the timeline | the whole timeline |
| one finger on the strip under a zoomed timeline | move the part shown along the night |
| one finger across the image of the Viewer | to the left: the next meteor; to the right: the one before. A tap right after it plays that meteor |
| a tap on the image | play, or pause (on an object: select it) |
| a tap on the line above the Start button | the whole line (what the start will do, cut to two lines); another tap cuts it again |

The Viewer has its own layout on a phone. Held upright, the image stays at the top of the screen with the playback
bar, and the timeline, the labels and the list of objects scroll under it. Held on its side, the image is on the
left, as high as the screen, and the rest scrolls on the right: drag the grip between the two to give the image more
or less of the width (two taps on it: the usual width), or pick one column, as upright, with the
pair of buttons in the bar of the image (one frame, or a frame cut in two). Both are kept on the phone. The panels are always under the timeline there:
the places chosen on a computer (a panel beside the image, the height of the image) are kept for the computer.
**Wheel zoom** is shown only when it is off, to turn it on again.

Each block of the Viewer (the preview, the timeline, **Download**, the ground truth, the list of objects) folds to one line with a tap on its
title, and unfolds with another one, to leave the screen to the others. Fold the preview to read the
list, or the list and the ground truth to see the timeline under the image. What is folded stays so in this
browser. In the block of the timeline, **↕ Low** makes the timeline lower, without the lane of the stars and of the
noise, and gives it its height back; **Details** shows its legend and the line that describes the image shown, which
a phone hides until asked. In full screen (**⛶**) the tools are on one line at the bottom of the image, which
scrolls sideways when the screen is narrow. The card of a label is denser too: the first and the last frame side by side, each with its three
buttons under it.

## Other parts of MeteorLink Campaign

| Where | Keys or mouse | What |
|---|---|---|
| any dialog | ++esc++ | cancel |
| any dialog | ++tab++, ++enter++, ++space++ | move between and press its buttons; the other keys of the page are blocked while a dialog is open |
| login and password dialogs | ++enter++ in a field | the main button |
| notifications, role, settings (⚙) | ++esc++ or a click elsewhere | close the bubble |
| date and time picker (Start: stop time; Monitor: end of the night) | ++esc++ or a click elsewhere | close it |
| date and time picker | ++enter++ in a field | take the value typed |
| date and time picker | wheel over a column | step the hours, minutes or seconds |
| Machine → Time | ++enter++ in the server field | add the server |
| Machine | wheel over the bar of the sections | scrolls the bar sideways while it can, then the page |
| Machine → Wi-Fi of the machine (its window) | ++esc++ | close it (a question asked over it is answered first) |
| a field with its list (Machine: time zone; Start: a setting that names a file) | ++arrow-down++ / ++arrow-up++ | open the list, then move in it |
| a field with its list | ++enter++ / ++esc++ | take the line marked / close the list |
| a field with its list | typing | filters the list; any value may be typed |
| Start → name of the night, name of a camera | ++enter++ in the field | *Save the name* |
| Start → camera presets | ++enter++ in the name field | save the preset |
| Monitor → Files & folders, list of the acquisitions | ++arrow-down++ / ++arrow-up++ | open the list, then move in it |
| Monitor → Files & folders, list of the acquisitions | ++enter++ / ++esc++, or a click elsewhere | take the acquisition marked / close the list |
| Monitor → tile Power, bubble of the USB devices | ++esc++ or a click elsewhere | close the bubble |
| ⚙, **Full screen** | ++esc++ | leave the full screen (the browser) |

## Pages of MeteorLink Catalog

| Where | Keys or mouse | What |
|---|---|---|
| timelines (home page, page of a campaign) | ++ctrl++ + wheel, or a pinch of the trackpad | zoom at the pointer (the wheel alone scrolls the page) |
| timelines | pointer over an item, or ++tab++ to it | its bubble |
| timeline of the home page | click on a dataset or a campaign | keeps its bubble open with its links; click again to close |
| timelines | ++esc++ | close the bubble |
| timelines, touch screen | first touch / second touch | the bubble / open the item |
| map | drag | move the map; on the 3D globe: turn it |
| map | ++ctrl++ + wheel, or a pinch of the trackpad | zoom at the pointer |
| map, once clicked or reached with ++tab++ | ++"+"++ or ++"="++ / ++"-"++ or ++"_"++ | zoom in / out |
| map, once clicked or reached with ++tab++ | ++arrow-left++ ++arrow-right++ ++arrow-up++ ++arrow-down++ | move the map (turn the globe) |
| map | click on a pin of several places | the list of these places |
| bar under the map | drag, or ++arrow-up++ / ++arrow-down++ once focused | height of the map |
| bar under the map | double-click | back to its usual height |
| any menu or bubble opened by a button | ++esc++ or a click elsewhere | close it |
| links of the site | ++ctrl++, ++shift++ or ++alt++ + click | left to the browser (a new tab, for example); a plain click changes the page without reloading it |
