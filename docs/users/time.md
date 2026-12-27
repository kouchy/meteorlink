# Time in MeteorLink

To compute the path of a meteor from two stations, both must agree on the time to a fraction of a second. Here is which
time is written where, and what to do to trust it.

!!! abstract "In short"
    - **Every recorded time is in UTC**, in the names of the files and inside them.
    - **Only the name of the folder of a night follows the local time**: it is the date of its evening.
    - The time of the frames is as good as the clock of the machine: synchronize it, by GPS in the field.

| You want to | Read |
|---|---|
| know in which time a date on the screen or in a file is | [One night, two clocks](#one-night-two-clocks) |
| know where the time of each frame comes from | [The time of a frame](#the-time-of-a-frame) |
| set the clock before a night | [The clock of the machine](#the-clock-of-the-machine) |
| check, later, how right the clock was | [Can the time of a night be trusted?](#can-the-time-of-a-night-be-trusted) |

## One night, two clocks

The diagram follows one night in France in winter. Read the two scales, local time and UTC, then the folder under
them: the meteor of 01:12 local time is in the folder of the evening before.

![A night in France in winter: the local time, the UTC time, and the folder that holds it](../assets/diagrams/utc-local.svg){ width="100%" }

UTC is the same everywhere and never jumps to summer time, so the nights of two sites compare directly. In France, the
local time is UTC + 1 h in winter and UTC + 2 h in summer.

| Where you see a time | It is in |
|---|---|
| the names of the files (`seg_20261213_173000.123456.binz`) | UTC |
| the time of each frame, the detections, the labels, the logs of the night | UTC |
| the header of the page of Campaign | both, each named |
| **Stop at** in Start, **New end time** in Monitor | UTC or local, as you choose beside the field |
| the folder of a night (`2026-12-13/`) | the date of the evening, local time of the site |

!!! warning "`Local_UT` is in UTC"
    The `.csv` beside each segment gives the time of every frame in a column named `Local_UT`. In spite of its name, it
    holds UTC. The name is kept so that the tools go on reading the recordings already made.

### The name of a night

A night begins on one day and ends on the next. It bears the date of its **evening**, and until 08:00 in the morning you
are still in the night of the day before. A meteor seen on 14 December at 01:12 is thus in the folder `2026-12-13/`.

The name is the one proposed by Start when you start the night. A night that is still recording after 08:00 stays in
its folder.

The site may be in another time zone than the machine: choose it in **Machine → Disks and folders**. Nothing else
depends on it.

## The time of a frame

The camera does not know the time of the day. The time of a frame is read **on the clock of the machine, when the frame
reaches the camera driver**. In the diagram, follow a frame from the camera (left) to its row in the `.csv` (right); the
clock of the machine comes in from below.

![The camera sends a frame to its driver on the machine; the driver reads the clock of the machine, kept on UTC by chrony, and writes one row per frame in the csv of the segment: Local_UT, Hardware_BlockID, Status, Frame_Index, Camera_Timestamp](../assets/diagrams/data-frame-time.svg){ width="100%" }

Each segment has a `.csv` beside it, in `recording/`, with one row per frame:

```text
Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp
20261213_173000.123456,0,OK,0,1528375020
20261213_173000.163461,1,OK,1,1568380010
```

| Column | What it holds |
|---|---|
| `Local_UT` | the UTC time of the frame on the clock of the machine, to the microsecond: `YYYYmmdd_HHMMSS.uuuuuu`. **The time every reader uses** |
| `Hardware_BlockID` | the number the camera gives the frame. A jump is a frame that was lost before it reached the machine. With V4L2 through ffmpeg it is the count of the driver itself: a loss does not show |
| `Status` | `OK` |
| `Frame_Index` | the number of the frame since the driver started |
| `Camera_Timestamp` | the clock of the camera itself, which starts from any value: good to measure the time between two frames, not to date them |

Two things follow:

- **`Local_UT` is a little late**, by the delay of the camera, of its cable and of the program that receives the frame.
  This delay is not measured and may vary a little: for the time *between* two frames, prefer `Camera_Timestamp`.
- **It is as right as the clock of the machine was at that moment.** This is why the clock must be synchronized before
  the night, and why the night keeps a record of it.

What `Camera_Timestamp` counts depends on the driver; `timestamp_source` and `timestamp_tick_frequency` of
`acquisition/session_<time>.json` say it:

| Driver | `Camera_Timestamp` |
|---|---|
| Basler | the clock of the camera (`camera`). The driver also writes `time/clock_sync.csv`: the clock of the camera read between two readings of the clock of the machine, at the start and at least every minute |
| V4L2, reader `direct` | when the kernel took the frame (`kernel-monotonic`); `Local_UT` is that moment too |
| V4L2 with ffmpeg, other cameras | the clock of the machine since its start (`host-monotonic`) |
| demo camera | a simulated clock (`simulated`): frame k at k / frame rate |

From Python, `session.time_of(i)` gives the time of frame `i` in seconds since 1970, UTC
([From Python](python.md#read-a-session-whatever-its-format)).

## The clock of the machine

The clock of the machine is kept right by *chrony*, which follows one source. Choose it in **Machine → Time**, with
the buttons **GPS**, **Internet** and **Manual**:

| Source | When |
|---|---|
| **GPS** | in the field, without Internet; the receiver needs a clear view of the sky, and its [offset](#the-offset-of-the-gps) must be measured |
| **Internet** | at home, at the laboratory: the servers of Ubuntu, or yours (**Internet servers**) |
| **Manual** | a machine with neither GPS nor network: chrony follows nothing, and you set the clock yourself ([The clock set by hand](#the-clock-set-by-hand)) |

- The choice is yours: Campaign never changes the source by itself. A change restarts chrony, and is refused during a
  night.
- A machine without GPS follows Internet servers: the **GPS** button cannot be used there.
- After the machine starts, wait until the tile **Clock** of Monitor says `sync` (`set by hand` with the manual
  source) before you start a night. Start checks it too. A night with a real camera is refused when chrony does not
  say the clock is synchronized, unless you tick **Start even if the clock is not synchronized** (the times of the
  frames may then be wrong).
- A night that starts again by itself after a restart of the machine waits for the clock, 10 minutes at most, then
  records anyway and says so in its log. It never does when the clock said a time well before the last one the
  night wrote (more than 2 minutes; 6 hours when that night ran by a clock that was not synchronized), as a machine
  without a clock battery does after a power cut: the clock is then wrong for sure, and the night
  waits until it is synchronized, or stopped. Monitor says it as an error after these 10 minutes. With no source of
  time, stop the night, choose **Manual** and set the time ([The clock set by hand](#the-clock-set-by-hand)), then
  start the night again (a night of a schedule is started again by its schedule).
- The nights of a schedule (*Multiple nights*) follow the same rule each evening:
  [Scheduled nights](campaign/watch.md#scheduled-nights).
- On a machine without chrony, the tile says `not checked`: Campaign records, and nothing tells how right the clock
  was.

This is the same on every machine Campaign runs on, an x86-64 PC or an ARM64 board such as a Raspberry Pi 5.

The diagram shows the two sources and, on the right, the files a night keeps of them:

![The time sources of the machine, and what a night keeps of them](../assets/diagrams/time-sources.svg){ width="100%" }

### The offset of the GPS

A USB receiver gives its time a little late, by an amount that depends on the receiver. Measure it once for yours, by
comparing it with Internet:
[Measure the offset of the GPS](install-campaign.md#measure-the-offset-of-the-gps).

### The clock set by hand

With neither a GPS nor a network, choose **Manual** in **Machine → Time** and confirm. chrony then follows nothing: a
GPS or servers that still answer are only watched. Under **Clock set by hand**, the section shows the clock of the
machine beside the clock of the device that shows the page, and how far apart they are. Set the clock in one of two
ways:

- **Set to the time of this device**: the page measures the difference between the two clocks and moves the clock of
  the machine by that much. A phone or a laptop that was on a network a moment ago is usually right to well under a
  second, but not always: a laptop two seconds late sets the clock two seconds late.
- **or to the time of a watch (UTC)**: type a time the watch is about to show, and click **Set when the watch shows
  it** at that moment.

The section then says what the clock is worth: when it was set, how, and how well it was copied (*to within 3 ms of
that device*: this says nothing of the device itself). **Last settings** lists the settings made before. Chosen while
chrony is synchronized, **Manual** keeps the clock as chrony left it: nothing is to be set.

When a GPS or a server still answers, it is only watched, and the section uses it as a witness:

- it says how far that source sees the clock of the machine, and turns orange beyond 1 second: set the clock again;
- beside **This device**, it says how far that source sees the clock of the device. Beyond 1 second the device seems
  wrong: the section says so, and **Set to the time of this device** asks before it copies that clock.

In the field, with no source at all, nothing checks the device or the watch: make sure of them before leaving.

What to know:

- The clock is not set, and the source is not changed, during a night: stop the night first.
- A clock set by hand is good to about a second, and it drifts, since nothing corrects it. Set it again before each
  campaign: Monitor asks for it after 7 days. To compare the times of meteors with another station, use a GPS.
- When a GPS or a server answers, the tile **Clock** of Monitor says how far the clock is from it, and warns beyond
  1 second. That source is only watched: it does not move the clock.
- Campaign sets the hardware clock of the machine from its clock at each setting, then every hour, so that the time
  comes through a restart. It does not come through a **power cut** when that clock has no battery (a Raspberry Pi 5
  without its clock battery), nor through any restart on a machine without a hardware clock. The section says which
  machine yours is.
- When the time was lost, Campaign sees it (the clock says a time before the last one it noted, or before the last
  one the night wrote) and says so as an error. **No night starts until the clock is set again**: Start refuses the
  night, and a schedule waits. A night that was recording when the power was cut is not resumed: it ends in error.
  Once the clock is set, the schedule starts the night of the evening again by itself.
- A night of a schedule that you stop to set the clock is started again by its schedule once the clock is set, as
  long as that night is not over. The schedule waits for it, also when it was its last evening: it then ends at the
  end of that night. A clock set to a time after the last night of a schedule ends the schedule: once the clock
  is right, start the night of this evening from Start, and make the schedule again for the evenings to come. A
  night that you started yourself is started again from Start.
- **Start even if the clock is not synchronized** still starts a night by a clock that cannot be trusted.

## Can the time of a night be trusted?

Keep **Time log** ticked in Start (section 5, Options). The night then keeps, minute by minute, how far the clock was
from its source and, with a GPS, what the GPS said. Months later, that is what tells how far the time of a frame can be
trusted.

To check a night:

1. Open `time/chrony_start_<launch>.txt`, in the folder of the camera: it is what chrony said when the night started.
   The line `Leap status` says `Normal` when the clock was synchronized; `Reference ID` names the source.
2. Open `time/chrony_<launch>.csv` in a spreadsheet and look at the column `system_offset_s`: how far the clock was
   from its source, in seconds, minute by minute. `ref_name` says which source was followed at each minute.
3. A night resumed after a power cut has one such pair of files per launch: look at each.

A night recorded by a clock set by hand reads differently. `chrony_start_<launch>.txt` says `Not synchronised`, since
chrony followed nothing, and ends with a line of MeteorLink that says when and how the clock was set. In the CSV,
`source_chosen` is `manual`, and `watched_offset_s` says how far the clock was from a source that chrony only watched,
when one answered: it is the only measure of that clock, and it is empty on a machine with neither GPS nor network.

Every file of `time/` is described in [The time log](night-layout.md#the-time-log).
