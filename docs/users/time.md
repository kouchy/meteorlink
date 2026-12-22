# Time in MeteorLink

To compute the path of a meteor from two stations, both must agree on the time to a fraction of a second. Here is which
time is written where, and what to do to trust it.

!!! abstract "In short"
    - **Every recorded time is in UTC**, in the names of the files and inside them.
    - **Only the name of the folder of a night follows the local time**: it is the date of its evening.
    - The time of the frames is as good as the clock of the machine: synchronize it, by GPS in the field.

## One night, two clocks

![A night in France in winter: the local time, the UTC time, and the folder that holds it](../assets/diagrams/utc-local.svg){ width="100%" }

UTC is the same everywhere and never jumps to summer time, so the nights of two sites compare directly. In France, the
local time is UTC + 1 h in winter and UTC + 2 h in summer.

| Where you see a time | It is in |
|---|---|
| the names of the files (`seg_20261213_173000.123456.binz`) | UTC |
| the time of each frame, the detections, the labels, the logs of the night | UTC |
| the header of the page of Campaign | both, each named |
| **Stop at**, in Start and in Monitor | UTC or local, as you choose beside the field |
| the folder of a night (`2026-12-13/`) | the date of the evening, local time of the site |

!!! warning "`Local_UT` is in UTC"
    The `.csv` beside each segment gives the time of every frame in a column named `Local_UT`. In spite of its name, it
    holds UTC. The name is kept so that the tools go on reading the recordings already made.

### The name of a night

A night begins on one day and ends on the next. It bears the date of its **evening**, and until 08:00 in the morning you
are still in the night of the day before. A meteor seen on 14 December at 01:12 is thus in the folder `2026-12-13/`.

The site may be in another time zone than the machine: choose it in **Machine → Disks and folders**. Nothing else depends
on it.

## The clock of the machine

The time of a frame comes from the clock of the machine, kept right by *chrony*, which follows one source. Choose it in
**Machine → Chrony**:

| Source | When |
|---|---|
| **GPS** | in the field, without Internet; the receiver needs a clear view of the sky, and its [offset](#the-offset-of-the-gps) must be measured |
| **Internet** | at home, at the laboratory |

After the machine starts, wait until Monitor says that the clock is synchronized before you start a night. Start checks it
too.

![The time sources of the machine, and what a night keeps of them](../assets/diagrams/time-sources.svg){ width="100%" }

### The offset of the GPS

A USB receiver gives its time a little late, always by the same amount: up to a few tenths of a second. Measure it once
for your receiver, by comparing it with Internet:
[Measure the offset of the GPS](install-campaign.md#measure-the-offset-of-the-gps).

## Can the time of a night be trusted?

Keep **Time log** ticked in Start. The night then keeps, minute by minute, how far the clock was from its source and what
the GPS said. Months later, that is what tells how far the time of a frame can be trusted.

The time of a frame is read when it reaches the machine, so it also includes the short delay of the camera and its cable.

The files are in `time/`, in the folder of the camera: [The time log](night-layout.md#the-time-log).
