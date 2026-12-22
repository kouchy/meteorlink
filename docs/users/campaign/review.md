# Review a night

Replay what was recorded, and say what each detection really is. It can be done the next day, or while the night still
records.

## Replay

Open the **Viewer** tab and choose a night in **Source**: *Current night* while one records, a night of any folder
of the nights, or the camera preview. The rest is in [The viewer](../viewer.md): the timeline, the playback, the image,
the videos.

During a night, a meteor appears on the timeline 4 to 8 s after it was seen.

## Label the ground truth

FMDT proposes; a person decides. The labels made by people are the **ground truth** of a night: they tell how well the
detection works, and they are what is published. They never change what FMDT wrote.

A label is a first and a last frame, a point on each, and a class: `meteor`, `false positive`, `plane`, `satellite`,
`star` or `other`.

### Go through the detections

1. Press ++u++: the viewer goes to the next detection nobody has judged.
2. Watch it (++space++), then press its class: ++1++ meteor, ++2++ false positive, ++3++ plane, ++4++ satellite,
   ++5++ star, ++6++ other.
3. With *auto-advance*, the next one comes by itself.

### Add a meteor FMDT missed

1. Go to its first frame and press ++a++, then click the meteor in the image.
2. Go to its last frame and click it again.

### Correct a label

| To | Do |
|---|---|
| change its first or last frame | go to the frame, then ++"["++ or ++"]"++; or drag its ends in the timeline |
| move its ends in the image | drag the square (start) or the round (end) handle |
| say that several FMDT tracks are one object | ++k++, click them, then ++q++ |
| delete it | ++del++ |
| undo, redo | ++ctrl+z++, ++ctrl+shift+z++ (your last 10 changes) |

Every change is saved at once. Several people may label the same night:
[Labelling a night together](../multi-user.md#labelling-a-night-together).

### Compare FMDT with the labels

**Stats ▾**, above the list of the objects, gives the precision and the recall of the detection. A detection and a label
are the same object when they overlap in time and are close in the image. Where one meteor was cut in several tracks,
link them (++k++): they then count as one. The exact rule: [how detections and labels are paired](../../dev/modules/recording.md#how-detections-and-labels-are-paired).

**⤓ fmdt-check file** saves the labels for the tools of FMDT.

## Labels made elsewhere

**Proposal…** compares a file of labels, such as one [proposed from the Catalog](../catalog/proposals.md), with the ground
truth of this night. You accept or refuse its objects one by one; nothing is written before.

## After the review

The files of the night, labels included, are described in [The folder of a night](../night-layout.md). To publish it, see
[Publish a dataset](../catalog/describe.md).
