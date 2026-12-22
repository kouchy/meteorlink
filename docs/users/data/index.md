# Data on disk

What a night leaves on the disk, and how to read it without MeteorLink running. A night recorded by Campaign is a
folder with one folder per camera; in it, the raw frames (`.bin`, or `.binz` compressed without loss), the times
of the frames, what [FMDT](https://github.com/alsoc/fmdt) found (`.logz` and its tracks), the clips of the meteors and the ground truth. The formats
are open and documented, so that a recording can be read in twenty years, by any program.

| To | Read |
|---|---|
| find a file of a night: what each folder holds, and who writes it | [The folder of a night](../night-layout.md#the-tree) |
| move a night recorded by an older version into the current layout, and back | [Moving an older night](../night-layout.md#moving-an-older-night-into-layout-3) |
| know which formats MeteorLink reads (its own segments, RMS, videos) and how a folder is recognised | [Recording formats](../formats.md) |
| write a reader of the raw segments in another language | [Raw segments (.bin, .binz)](../../segment-format.md) |
| read or write the per-frame logs of FMDT packed in one file | [FMDT per-frame logs (.logz)](../../fmdt-log-format.md) |
| open a session in Python: frames, tracks, ground truth, command line tools | [The Python package](../python.md) |
| publish recorded nights as datasets | [MeteorLink Catalog](../catalog/index.md) |
