# Watch a night

Once started, a night needs nobody. The **Monitor** tab tells you at a glance that all is well, and the notification
centre (🔔) calls you when it is not.

![The Monitor tab with six numbered marks: the header, then the tiles, then the curves of the last hours](../../assets/screens/campaign-monitor-numbered.webp){ width="100%" }

1. The state of the night, always in the header, with the time left.
2. **Stop night**.
3. **Acquisition**: the camera and what is written to the disk.
4. **Detection**: FMDT, and the meteors found so far.
5. **Machine**: disk, clock, GPS, processor, power, memory.
6. The curves of the last hours.

## Read Monitor

A tile that has something to judge has a mark beside its name: a check when all is well, a triangle for a warning, an
octagon for an error. The marks say the same as the colours, which look alike under a red light.

When several cameras record, choose the one shown with the buttons above the tiles. The tiles of the machine are the
same for every camera.

!!! example "Reading the picture above"
    It was taken on a small ARM machine that records the demo camera (2048 × 1536 pixels, 25 frames per second).
    *Camera* and *Disk write* give the same rate, *Gaps* are at 0 and *FMDT* dropped nothing: every frame is on the
    disk, and every frame was analysed. Three tiles have no mark, because there is nothing to judge: *Meteors*; *Pixels at 0*, as the
    camera is simulated; *GPS*, which has no fix, but the clock follows Internet here.

    The demo videos compress about 90 times. The frames of a real sky compress far less: the disk and the processor then
    have more to do.

### Acquisition

The camera and the disk: mark 3 of the picture.

| Tile | All is well when |
|---|---|
| **Camera** | the frame rate is the one asked. The tile warns under 20 frames per second |
| **Gaps / err / overflow** | all three are at 0 since the start. An octagon: a gap or an overflow in the last 5 minutes. A triangle: an error, or an older loss. A gap is a frame the camera did not give; an overflow is a frame lost because the disk did not follow |
| **Disk write** | it follows the rate of the camera. The tile also gives the gigabytes written per hour, and the gain of the compression |
| **RAM pool free** | more than half of the pool is free. The pool holds the frames while the disk is slow for a moment |
| **Pixels at 0** | under 1 %. Above, the camera cuts the dark half of the noise of the sky: [calibrate the black level](start.md#black-level) |

### Detection

Mark 4 of the picture.

| Tile | All is well when |
|---|---|
| **FMDT** | it drops no frame, and is not restarted |
| **Meteors** | nothing to check: the meteors found since this start (*this launch*), in the whole folder, in the last hour and in the last 10 minutes |

### Machine

Mark 5 of the picture.

| Tile | All is well when |
|---|---|
| **Disk free** | while a night records: the hours left on its disk go beyond the end of the night (an octagon: less than 1 h left). Without a night: the disk of the nights has 20 GB or more. Always: the internal disk has 10 GB or more. One line per mounted disk that holds a folder of the nights open for writing, the disk of the night first: its free space, its size, and how fast it reads and writes. *Internal* is the disk of the machine: a line of its own unless such a folder is on it. See [the speeds and the hours](#disk-free-the-speeds-and-the-hours) |
| **Clock** | it says *sync*, on the source chosen in Machine → Time. With the manual source: *set by hand*, set less than 7 days ago, and no more than 1 s from a source that is only watched. *NOT SET*: [set the time](../time.md#the-clock-set-by-hand) |
| **GPS** | it has a 3D fix: it knows its position and the time. Without a fix, it is an error only when the clock follows the GPS. No receiver: no tile |
| **CPU** | under 90 %, and not too hot |
| **Power** | the supply is good, and the USB devices ask no more than the ports give |
| **RAM used** | 2 GB or more are available |

#### Disk free: the speeds and the hours

For each disk the tile gives its free space, its size (in TB as soon as one disk is that large, else in GB), and how
fast it **reads** and **writes** a large file from its start to its end, in MB/s: the way a night is recorded and the
Viewer reads it.

The speeds are measured **once, when the disk is mounted** (also when it gets its first folder open for writing, and
when Campaign starts for a disk never measured), and kept: the line of a disk says when, under the pointer. The
measure writes a file of 256 MB in a folder of the nights of the disk that is open for writing, reads it again and
removes it; a slow disk is measured on what it did in 10 s each way. A night comes first: nothing is measured while a
camera records (a disk mounted meanwhile is measured once the night is over), and a measure stops when a night starts.
Nothing is ever written in a folder that is read only: a disk whose folders are all read only is not measured. Neither
is a disk found [not properly unmounted](prepare.md#disks-and-folders), until it is checked or you allow writing on it
(it is then measured by itself). While a disk is measured (20 s at most) it cannot be unmounted from the page. An
operator can measure again from [Machine → Disks and folders](prepare.md#disks-and-folders), **Measure the speeds
again**.

A dash stands for what was not measured; where the system cannot forget the file before reading it (not Linux), no
reading speed is given. The internal disk, when no folder of the nights is on it, is measured in the folder of the
files of the dashboard. If Campaign is stopped in the middle of a measure, its file (`.meteorlink-speed-….tmp`)
stays until the next measure in that folder.

As a guide, a camera of 1920 × 1200 in Mono12p at 25 frames per second writes 86 MB/s without compression, about a
quarter of it with.

The column **left h**, the hours of recording left, is there only while a night records (on a phone it then takes
the place of the size): it divides the free space by what the cameras really write on the disk now. Without a night
nothing says how fast the disk would fill (the camera, the compression and what is kept all change it): the tile
then only warns under 20 GB free, and Start gives the estimate for the settings chosen there.

The **CPU** tile gives the mean of all the cores over the last 10 seconds, then the **busiest core**: one core at
100 % is only 25 % of a machine with four, and it is the busiest core that tells whether an acquisition has room.
`htop` shows each core apart and the last instant, so its numbers move more. The tile also gives the frequency of the
processor and its [mode](prepare.md#the-processor). *iowait* is the time spent waiting for a disk, not working.

The **Power** tile says how many watts are measured and what they cover: the processor of an Intel or AMD machine (and its
memory on some), an NVIDIA Jetson, the board of a Raspberry Pi 5 without its USB ports, or a whole laptop on its battery. Except on a battery, it needs the
optional install step `power`; without a sensor the tile says *Not detected*. When the power is measured, the
curve **Power W (last hour)** under the tiles shows how it moved.

!!! warning "A small board, a disk and a camera on its USB ports"
    Where Campaign knows what the USB ports give (the Raspberry Pi 4 and 5 for now), the tile also adds up what the USB
    devices may ask, which is not a measure: click the value for the detail of each device. When it turns into a warning, plug the disk or the camera into a hub that has its own
    power supply. On any small board, use such a hub as soon as a disk and a camera are plugged in together.

A **Preview** tile joins them while a camera preview runs, with the time it has left.

Under the tiles: the curves of the last hours (6), the end of the night, the settings of the detection, the
meteors, and **Files & folders**, which says where each file is, for the camera that
records or for a night recorded before.

## See the sky live

Monitor shows numbers. To see the image of a camera that records, open the **Viewer** tab.

![The Viewer following the running night, with four numbered marks on the Source list and on the playback bar](../../assets/screens/campaign-live-numbered.webp){ width="100%" }

1. In **Source** (1), choose the night under *Current night (running now)*: one line per camera that records. The
   first time you open the tab during a night, it is already chosen.
2. **● Live** (2) is lit: the image shown is the newest frame. A click on the timeline leaves the live view, to look
   at a meteor for example; click **● Live** again, or press ++l++, to come back.
3. **refresh** (3) says how often a new image is asked: every second at first. Choose *native* to see every frame of
   the camera.
4. The **images per second** (4) are what your browser really shows. The mark before the number tells whether the
   refresh asked is held.

| Mark | The images shown are | What to do |
|---|---|---|
| green check | 90 % or more of what is asked | nothing |
| yellow triangle | 60 to 90 % | look at it if it lasts |
| red exclamation mark | under 60 % | click the number: it says where the time goes |

A faster refresh is more work for the machine that records, and more traffic on its Wi-Fi: each image is made for you.
When the mark is not green, choose a slower refresh, a smaller **Resolution** or another
**Transfer compress** in **Image ▾**. The steps of an image and the bubble of the number are explained in
[The viewer](../viewer.md#images-per-second).

A night started again in the folder of the night shown is followed live at once: nothing to choose again.

During a night, a meteor appears on the timeline 4 to 8 s after it was seen.

## When something goes wrong

The bell flashes, and an alert says what and for which camera. When a night stops by itself, the sound repeats until
someone opens the bell. Turn the sounds on in ⚙ → Sounds; a browser plays them only once you clicked in the page.

Click the bell to open it. At the top, *Active now*: the alerts of this moment. Under it, the history, with the time of
each message in UTC: the history alone scrolls, the alerts of now stay in view (many alerts scroll in a frame of
their own). The button at the right of a message copies its text. While the bell is open, a new message does not
show at the top right of the page: it comes at the top of the history, lit for a few seconds (a new alert, framed).

![The notification centre open over Monitor: one alert under Active now, then the history with its times, and a copy button beside each message](../../assets/screens/campaign-notifications.webp){ width="100%" }

Not every alert is a fault. The one in the picture recalls that the clock follows Internet and not the GPS: normal at
home, to change before a night in the field. These ask you to act:

| The alert says | What happened | What to do |
|---|---|---|
| **THE NIGHT STOPPED: …** | the camera or its disk failed, or the disk stayed full and [Start asked to stop then](start.md#destination); the recording ended and is not started again by itself | read the message, check the cable and the disk, then [start again](start.md#a-folder-that-exists-already): the night goes on in the same folder |
| *FMDT ended … given up at 5*, then an error | the detection ended five times in a row, each time in less than a minute; the recording goes on | **↻ Try FMDT again** in Monitor, or leave it: the frames are kept |
| *disk …: about … of recording left … BEFORE the planned end* | the free space will not last until the end | end earlier, or stop a camera that shares the disk |
| *RAW RECORDING PAUSED* | the disk is full: the frames are not recorded for now, the detection alone goes on; the recording starts again by itself when there is room. When Start asked to stop the night, the alert says at what time | free some space on that disk |
| *RAW RECORDING DISABLED* | the disk refuses the writes: the frames are no longer recorded, the detection alone goes on | stop and start again, on another disk if this one is at fault |
| *DISK LOST*, *DISK READ-ONLY* | the disk is no longer mounted, or no longer written: nothing is recorded | check its cable and its power supply |
| *clock NOT synchronized* | the clock lost its source: the frames are recorded, their time is less sure | clock on the GPS: give the receiver a clear view of the sky. On Internet: check the connection of the machine |
| *GPS LOST* | no fix any more: the clock goes on alone and drifts slowly | give the receiver a clear view of the sky |
| *chrony does not set the clock the machine keeps while it is off* | the line `rtcsync` is missing from the configuration of chrony: after a restart the machine may start from a wrong time, and a night that resumes may wait for the clock | add a line `rtcsync` to `/etc/chrony/chrony.conf`, then restart chrony (`sudo systemctl restart chrony`), not during a night |
| *camera frame gaps*, *RAM pool overflow* | frames are lost: the machine, the USB link or the disk does not follow | close what runs beside; check the port is USB 3 |
| *FMDT too slow: … frames dropped* | the detection misses frames; they are all recorded | a faster [processor mode](prepare.md#the-processor), or leave it |

## Change the end, or the detection

- **End of the night** moves the stop time, earlier or later, as many times as you wish. **Back to the planned end**
  forgets the change.
- **FMDT detection settings · live** changes the settings of the detection: **Apply now** restarts FMDT alone (about
  3 s of sky not analysed), the recording goes on. **⏸ Stop FMDT** stops the detection until you start it again.
- **Meteors**: the last twelve FMDT found, the newest first, with their time, their duration and their length in the image. One that
  FMDT takes back (it turned out to be noise) leaves the list. **Viewer** opens the Viewer just before the meteor; a click on the
  rest plays [its clip](../viewer.md#play-a-clip).
- **Events**, for a night that keeps [the meteors only](start.md#keep-the-full-recording-or-the-meteors-only): how many
  pieces of the recording were kept, and a reminder of what is removed. The list unfolds to the last thirty, each with its time, its duration, its frames,
  its size, whether it is still raw or was [compressed since](start.md#compress-the-old-events-later) (*video*), and **Viewer**, which opens the night there.
  An event is a meteor with its margins, or several close ones: there are fewer events than meteors. The **Keeper** tile says **REMOVES** while the program that removes the images runs, how many
  segments went, and how far behind the camera it is. An alert says so when nothing is removed although it was asked
  (the keeper stopped, a condition of the mode that no longer holds): the night is then recorded in full, and the
  disk fills at the rate of the camera. With this mode the hours left on the disk are an estimate. Once the night
  is over, the tile says what the last turn of the keeper left: **done** when what was left of the buffer is
  removed, how many segments had their images removed, *the buffer is kept* for a night that did not reach its end,
  and a warning for images not written, segments not read, or segments that could not be removed.
- **Encoder**, a tile for a night kept in [videos](start.md#codec-raw-files-or-videos): how many images per second it
  encodes, how many files wait and since when, how many are done and the room saved. *Up to date*: nothing waits.
  An encoder slower than the camera falls behind: a warning says how many segments wait and for how long. **Nothing is lost**:
  the raw files wait on the disk, and are encoded after the night (*finishing*, then *done*). Other warnings: a file that did
  not pass its comparison (its raw file stays), no room or no ffmpeg, an encoder that stopped. The hours left on the disk count
  what the videos save, once a first segment was encoded: an estimate.
- **Old events**, once a night asked for [their compression](start.md#compress-the-old-events-later): how many wait to be compressed now and how many are
  not yet to be (too recent), what was done on this machine and the room given back. *Waiting*: a camera records, or a file is being made for a download. **Pause** stops it, and
  **Go on** lets it work again between the nights; what was being compressed keeps its raw file. An event that could not be compressed is named with why: it is
  tried again another day, three days in all. **Which nights, and what comes next** unfolds the nights that asked for it (fifty at most), each with its rule, how many of
  its events are compressed, and what comes next: how many are compressed now, or when the first of those that wait is old enough; then the next ten
  events, in order. The same rule is said in the line of each night in **Files & folders**, and under the source in the Viewer. These counts are those of the last look at the
  nights: none is taken while a camera records, so a night being recorded is named only once it is over.
- **Buffer left**, when a night that keeps the meteors only did not reach its end (stopped by hand, a camera that
  failed, the machine shut down): such a night keeps what was left of its buffer. A night that reached its end may be
  listed too, when its last turn could not remove a segment (its labels changed meanwhile). Each night in that case is listed
  with how many segments still hold their images: the one shown, and the last 20 nights of that kind
  that Campaign saw start. The next start of the same camera in another folder empties it
  without asking ([Start](start.md#keep-the-full-recording-or-the-meteors-only)). **Remove what is left** (operator) has the keeper write the last events of the night, then remove the
  images that hold nothing to keep, with the widest margin the night was followed with. The meteors and the labels
  stay, so some segments may keep their images. What FMDT did not look at gets a second look first; the images no
  second look could read are removed too, and the journal of the keeper names them. The line goes when the keeper has ended;
  when it says it could not finish, the line says why and offers **Try again**. Nothing is removed from a folder that is
  read only, nor while the camera driver of that night may still run.

## Scheduled nights

A camera that records every night by itself ([Multiple nights](start.md#multiple-nights)) is listed at the top of Monitor,
under **Scheduled nights**: its period, what it does now (the night to come and when it starts, the night it
records, what it waits for), and its last evenings: ● recorded, – not recorded (no night for the twilight chosen, no
camera, no disk), ✕ not recorded to its end. Point at a mark to read why.

- When nothing records, the header reads **SCHEDULED** and says when the next night starts (**FAILED** stays, after
  a night that failed).
- **Cancel the schedule** ends it: no more nights start by themselves. The window offers to stop the night that
  records too.
- A schedule cancelled, or past its last evening, stays in the list until **Remove from the list**. Its nights stay
  where they are.
- The notification center says when a night did not start or ended before dawn (it is tried again every few minutes
  until dawn), when the last evening was not recorded, and when a schedule waits for a position or for the clock.
  Between two tries there is no night to stop: **Cancel the schedule** is what ends them.
- It also says what would make the nights wrong or missing, as long as it lasts:
    - **the clock is not synchronized** (no GPS fix, no Internet). The schedule waits for it, and ten minutes after
      the machine started this is an error: no night starts until the clock is synchronized. With no source of
      time, choose **Manual** in Machine → Time and set the time: the nights start again by themselves. To record
      by a clock that is not checked, make the schedule again with **Start even if the clock is not synchronized**
      ticked. A schedule made so records after these ten minutes, by a clock that may be wrong, and so are the
      times it writes: a warning says it;
    - **the clock is to be set** (an error at once, with the manual time source): it was never set, or its time was
      lost in a power cut. No night starts until you [set the time](../time.md#the-clock-set-by-hand); the nights
      then start again by themselves, the one of this evening included;
    - **the clock is wrong** (an error, ten minutes after the machine started): it is not synchronized and said a
      time before the last one it was synchronized at, or before the last one the night wrote, as a machine without
      a clock battery does after a power cut. No night starts, whatever the schedule, and a night that was
      interrupted is not resumed, until a GPS fix or Internet sets the clock. With no source of time, stop the
      night that waits, choose **Manual** in Machine → Time and set the time: the schedule starts the night of
      this evening again;
    - **linger is off**: the scheduler would stop with your last session and not start with the machine
      (`loginctl enable-linger`, the `linger` step of `install.sh`).

## Stop

**Stop night**, in the header, ends the night cleanly after a confirmation: the last file is closed, the detection
writes its results, and the camera driver writes its final summary: **Camera log and final summary**, at the right of
the title of the *Acquisition* tiles, opens it in Logs.

- With several cameras, or a camera that has a schedule, the button reads **Stop…** (**Schedules…** when nothing
  records) and opens one window: the
  nights that record now, and the schedules. Tick what to stop; the button of the window says what it will do
  (*Stop 1 night, cancel 1 schedule*). **Everything** ticks it all. With a schedule, nothing is ticked beforehand.
- Stopping the night of a scheduled camera ends this night only: the next one starts the evening after. Cancelling a
  schedule starts no more nights, and leaves the night that records go on to its end, unless it is ticked too.
- It may take a few minutes. Meanwhile the window lists the night under **Already stopping**: ticking it there forces
  the stop, which cuts it short and may lose the file being written.

## Logs

The **Logs** tab shows what each program writes, and the state of the services the night relies on.

![The Logs tab: the state of the systemd services, then the text of a log](../../assets/screens/campaign-logs.webp){ width="100%" }

**Click a line of the table to read its log** under it; the title above the text says which one is shown.

| The line | What it opens |
|---|---|
| **night of** a camera | the log of its night runner: what was started, what ended, why. **This night** is its last night, with the works that follow its end; **All nights** is the journal of its service, where a night that could not start says why |
| under it: **camera driver** | the log of the acquisition: a status every 10 s, the messages of the camera. Once the night is over, its **Final summary** is above the log: the duration, the frames grabbed, written and not written, the gaps. **Camera log**, in Monitor at the right of the title of the *Acquisition* tiles, opens this log |
| under it: **FMDT** | its console, as in a terminal. A night has several runs of FMDT: choose one in **FMDT run**, the newest first. **FMDT log**, in Monitor at the right of the title of the *Detection* tiles, opens this log |
| under it: **encoder** | file by file, what was encoded in a video, in how much time and how much smaller; only for a night that has one |
| **schedule of** a camera | the journal of the scheduler of its nights |
| **dashboard** | its journal. While a camera preview runs, a line under it opens the log of the preview |
| the other services | their journal. Not that of the network, which names the Wi-Fi networks around |

With *live* ticked, the log follows what is written. In the **Standard** mode the table is not shown, unless a service failed: the **Log** list gives three
logs, the night, the camera (those of the camera shown in Monitor) and the dashboard. The console of FMDT is opened
from Monitor, with **FMDT log**.

The journals of the services, the log of the night runner, that of the acquisition and that of the encoder are **laid out**: a line per
entry, with its time (UTC), the program that wrote it and its message; the date is written once, above its lines. Rest the
pointer on a time to read the line as it is in the log.

- **Warnings are yellow, errors are red**, from what the program says of the line or from its words (*failed*, *timeout*…). **problems
  only** leaves out the rest; the number beside it says how many there are.
- **Find** keeps the entries that hold all the words typed. A click on the name of a program keeps its lines alone, a
  second click brings the others back.
- The same line written several times in a row is shown once, with the number of times (*×3*). The long trace of an error of Python is
  one entry, its last line: click *n lines* to read the rest.
- **raw text** shows the log as it is written: take that one to copy it in a report. The console of FMDT is always
  shown so, as in a terminal.

At the top, **systemd services** (a section that folds, and stays as you left it) lists the dashboard, the night runner of each camera, the scheduler of each camera that
has a [schedule](#scheduled-nights), the services MeteorLink installs for the machine (power meter, speed of the
processor, port 80, country of the Wi-Fi), and the services of the clock, the GPS and the network. A night that is over is
*inactive*, which is normal; *failed* is not. **CPU** and **memory** say what each running service takes, every
process it started included: the line of a night counts its driver and FMDT. The CPU is in
percent of one core since the refresh before (100 %: a core kept busy), the memory is that of the processes, without
the files the system keeps in memory. A memory that grows night after night is worth
[reporting](https://github.com/kouchy/meteorlink/issues).

FMDT, the camera driver, the keeper and the encoder are not services of their own: the night starts them, so they live inside the
service of the night. The line of a night has a **triangle** before its name, which shows or hides its programs, a
line each: while it runs, all of them (night runner, camera driver, FMDT with the number of its run, GPS log, keeper, encoder), with how long each has
run, its CPU and its memory; once it is over, those that wrote a log. The programs of the last night are shown until you close
them, and the browser keeps that choice. The works a night leaves behind when it ends (the
last pass of the keeper, the end of the encoder, the packing of the logs of FMDT, a buffer removed from Monitor) are services of a moment:
each has a line while it runs, and leaves the table when it is done. What they say is in the log of the night runner, but for the encoder, which has its own.

On a machine without systemd, the table lists the nights, their programs, the schedules and the previews: their logs are read the same way.

In the top right corner of the section, **Show** opens a menu with a box per state (*active (running)*,
*active (exited)*, *inactive (dead)*, *failed*...), which shows or hides the services in it, with their number (the last night is always listed); the title of the
section says how many are not shown, and still counts
the failed ones. **Click the head of a column** to sort by it: once one way, once more the other way, a third time
the order of the list again. Sorted by CPU or memory, the lines stay where they are
while the pointer is on them. The browser remembers both choices. On a phone the table scrolls sideways in its own frame.

Attach the logs when
you [report a problem](https://github.com/kouchy/meteorlink/issues).

Next, the night over: [Review it](review.md).
