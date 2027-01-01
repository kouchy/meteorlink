# Review a night

Replay what was recorded, and say what each detection really is. It can be done the next day, or while the night still
records.

## Replay

Open the **Viewer** tab and choose a night in **Source**:

| Group of the list | Holds |
|---|---|
| *Current night (running now)* | the cameras that record, to follow them [live](watch.md#see-the-sky-live) or to go back in the night |
| *Recorded nights* | the nights of every folder of the nights, one line per camera |
| *Simulated nights* | the nights of the demo camera and of the emulator |
| *Camera* | the [camera preview](prepare.md#focus-and-frame-the-camera-preview) |

The rest is in [The viewer](../viewer.md): the timeline, the playback, the image, the videos.

![The Viewer on a recorded night: a meteor selected in the image, the timeline, the list of the objects](../../assets/screens/campaign-viewer.webp){ width="100%" }

## Label the ground truth

FMDT proposes; a person decides. The labels made by people are the **ground truth** of a night: they tell how well the
detection works, and they are what is published. They never change what FMDT wrote.

A label is a first and a last frame, a point on each, and a class: `meteor`, `false positive`, `plane`, `satellite`,
`star` or `other`. The labels of a night are kept in the night itself: a night in a
[folder that is read only](prepare.md#a-folder-that-is-read-only) shows its labels, and they cannot be changed until
*write* is ticked for that folder. Two ways lead to a label:

![Labelling: a detection of FMDT is watched then given a class; a meteor FMDT missed is added with two clicks; both give a label, saved in the ground truth file](../../assets/diagrams/campaign-labelling.svg){ width="100%" }

Labelling changes the night: it is for the operators, with a mouse. If the header reads *observer*, click it and log in
([Several people at once](../multi-user.md)).

Everything is around the image, in the **Ground truth** panel and in the list of the objects:

![The Viewer on a reviewed night, a labelled meteor selected, with six numbered marks on the list of the objects and on the Ground truth panel](../../assets/screens/campaign-groundtruth-numbered.webp){ width="100%" }

1. The list of the objects: click a line to select one.
2. The class of the object selected, with its key.
3. **Add object here**: for a meteor FMDT missed.
4. A video of the object: since this picture, it is asked in the **Download** block, above this one ([Download](../viewer.md#download)).
5. **Proposal…**: labels made elsewhere ([below](#labels-made-elsewhere)).
6. Where the panel sits: left of the image, under it, or right.

### Go through the detections

1. Press ++u++: the viewer goes to the next detection nobody has judged, a little before it starts.
2. Watch it (++space++), then press its class: ++1++ meteor, ++2++ false positive, ++3++ plane, ++4++ satellite,
   ++5++ star, ++6++ other. The label takes the frames and the two points of the detection.
3. Press ++u++ again. With *auto-advance* ticked, the next one comes by itself.

The bar of the **Ground truth** panel says how far you are: *12 / 40 reviewed*. In the picture, the night is *all done*.

### Add a meteor FMDT missed

1. Go to its first frame and press ++a++ (or **＋ Add object here**). The cursor over the image becomes a **square**.
2. Click the meteor in the image: this is its first position. The cursor becomes a **circle**.
3. Go to its last frame (++arrow-right++) and click the meteor again: this is its last position.
4. It is a meteor by default: press another class if it is not.

The two shapes are those of the two points of a label on the image: a square where the object starts, a circle where
it ends.

### Correct a label

Select it first: click it in the image, on the timeline or in the list.

| To | Do |
|---|---|
| change its class | ++1++ … ++6++ |
| change its first or last frame | go to the frame, then ++"["++ or ++"]"++; or drag its ends in the timeline |
| place a point again | go to the first frame of the object, press ++s++, click it in the image; for the end: its last frame, ++e++, click. The label then starts or ends at the frame shown |
| move a point | drag the square (start) or the round (end) handle: it slides along the line of the object, and the label then starts or ends at the frame shown. With ++shift++, the point moves freely and the frames do not change |
| say that several FMDT tracks are one object | ++k++, click them, then ++q++. Tick *Stars & noise* in **Draw ▾** to see them all |
| add a remark | the **Note** field |
| delete it | ++del++ |
| undo, redo | ++ctrl+z++, ++ctrl+shift+z++ (your last 10 changes) |

Every change is saved at once, in the folder of the night (`ground_truth/ground_truth.json`, with its history beside
it). Several people may label the same night:
[Labelling a night together](../multi-user.md#labelling-a-night-together).

A label is written by segment, frame and time, so it keeps naming the same frames whatever happens to the folder.
The page, on its side, works with the numbers of the frames on the timeline, and those change when a segment comes
before others or goes away (a night being copied, files moved by hand). The page then says *The frames of this
night were numbered again*, reads the night and its labels again, and a change made on the numbers of before is
refused: nothing wrong is written. Place the label again.

### Compare FMDT with the labels

**Stats ▾**, above the list of the objects, gives the precision and the recall of the detection. A detection and a label
are the same object when they overlap in time and are close in the image. Where one meteor was cut in several tracks,
link them (++k++): they then count as one. The exact rule:
[how detections and labels are paired](../../dev/modules/recording.md#how-detections-and-labels-are-paired).

**⤓ fmdt-check file** saves the labels for the tools of FMDT.

## Labels made elsewhere

**Proposal…** compares a file of labels, such as one [proposed from the Catalog](../catalog/proposals.md), with the ground
truth of this night. You accept or refuse its objects one by one, or accept all those left at once (**Accept the …
left**); nothing is written before.

## After the review

| You want to | Read |
|---|---|
| copy the night to another computer or a server | [Take a night to another computer](../night-layout.md#take-a-night-to-another-computer) |
| know its files, labels included | [The folder of a night](../night-layout.md) |
| publish it | [Publish a dataset](../catalog/describe.md) |
