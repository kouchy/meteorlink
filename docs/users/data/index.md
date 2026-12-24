# Data on disk

What a night leaves on the disk, and how to read it without MeteorLink running. A night recorded by Campaign is a
folder with one folder per camera; in it, the raw frames (`.bin`, or `.binz` compressed without loss), the times
of the frames, what [FMDT](https://github.com/alsoc/fmdt) found (`.logz` and its tracks), the clips of the meteors and
the ground truth. The formats are open and documented, so that a recording can be read in twenty years, by any
program.

```text
2026-12-13/            a night: the date of its evening
  night.json
  East/                one folder per camera
    recording/         the frames (.binz or .bin) and their times (.csv)
    acquisition/       how it was recorded
    config/            with which settings
    time/              how right the clock was
    fmdt/              what FMDT detected
    ground_truth/      what you labelled
```

| To | Read |
|---|---|
| find a file of a night: what each folder holds, and who writes it | [The folder of a night](../night-layout.md#the-tree) |
| know where Campaign writes, record in a folder of your own, or add to a folder that exists | [Where Campaign writes a night](../night-layout.md#where-campaign-writes-a-night) |
| copy a night to another computer or a server, and check the copy | [Take a night to another computer](../night-layout.md#take-a-night-to-another-computer) |
| know in which time the files are, and how far to trust it | [Time](../time.md) |
| move a night recorded by an older version into the current layout, and back | [Moving an older night](../night-layout.md#moving-an-older-night-into-layout-3) |
| know which formats MeteorLink reads (its own segments, RMS, videos) and how a folder is recognised | [Recording formats](../formats.md) |
| write a reader of the raw segments in another language | [Raw segments (.bin, .binz)](../../segment-format.md) |
| read or write the per-frame logs of FMDT packed in one file | [FMDT per-frame logs (.logz)](../../fmdt-log-format.md) |
| open a session (the folder of one camera) in Python: frames, tracks, ground truth, command line tools | [The Python package](../python.md) |
| publish recorded nights as datasets | [MeteorLink Catalog](../catalog/index.md) |

Three things hold for every file of a night:

- **Nothing is lost.** A compressed segment gives back the bytes the camera sent, and each frame carries a checksum
  that proves it. The packed logs of FMDT give back the text files, byte for byte.
- **A night is readable while it is recorded, and after a crash.** A segment is valid at each moment: when a program
  crashes, only the frame being written is lost. A **power cut** can cost more: the last frames of the current segment,
  which the system had not yet put on the disk. The segments closed before were forced to the disk.
- **The files do not depend on the machine.** Campaign runs on x86-64 PCs and on ARM64 boards (it was tried on a
  Raspberry Pi 5); a night recorded on one is [copied to the other](../night-layout.md#take-a-night-to-another-computer)
  and read there as it is, by MeteorLink or by the Python package alone.
