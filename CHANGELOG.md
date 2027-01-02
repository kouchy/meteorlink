# Changelog

What changed for someone who uses MeteorLink or writes a camera driver for it. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). There is no numbered release yet: everything is under
"Unreleased", and the history of the repository holds the detail.

## Unreleased

### Added

- **Monitor, Old events**: *Which nights, and what comes next* names the nights that asked for the compression of
  their events, each with its rule, how far it is, and when its next event is old enough; then the next events, in
  order. The rule of a night is also said in its line of *Files & folders* and under the source in the Viewer, and
  the block is shown as soon as one night asked for it, even with nothing to do.
- **For a trial of the ageing**, `METEORLINK_AGEING_DAY_S` in the environment of Campaign shortens the days its rules count
  (a developer setting, `docs/dev/testing.md`); Monitor says **TRIAL** in *Old events* while it is set.
- **FMDT log** (Monitor, at the right of the title of the *Detection* tiles): opens the console of FMDT in Logs, for
  the camera shown in Monitor, as **Camera log** does for the camera driver.
- **When the disk is full** (Start, 2 Destination): the recording waits for room, as before, or the night stops after 10 minutes without room (*Meteors only*: the buffer and 10 minutes). Monitor then says
  why it stopped, and a schedule goes on with its next evening. Nothing is deleted to make room.
- **The old events can be compressed later** (Start, 3 Keep, with *Meteors only*): once they have the age you give, or when the disk is short of room, their raw files are
  replaced between the nights by videos compared with them image by image. Never ticked beforehand, and only for the nights started with it. Monitor says what
  waits, what was done and the room given back, and pauses it.
- **Viewer of Campaign: a Download block**, under the timeline. It says what is selected, the object, the passage between the two marks or
  the frame shown, and gives a video, the frames, the labels or the metadata of it. It takes the place of the button of the video in the
  ground truth.
- **Viewer: a click on the title of a block folds it**, on a computer as on a phone: the timeline, Download, Ground truth, Objects list, wherever they are. The
  line that stays says what the block holds. A chevron at its end takes the place of the small arrow before the title.
- **Download: the codec is chosen**. A video is in H.264 or in H.265, smaller. The frames can be taken in videos (`.mkv`) too, H.264, H.265 or FFV1, on 8, 10 or 12 bits,
  lossless or not, as the codec of a night: what is downloaded is read as a night.
- **The blocks under the image are put in the order you wish**, by dragging their grip, and each has the height you give it, by dragging the space under it.
- **The timeline can be moved** to the left or the right of the image, as the other blocks: its grip, or the three buttons of its title.
- **Objects list**: *Show*, *Columns* and *Stats* stay together, on the line of the title or all on the next one.
- **The Download block is laid out as a form**: names at the left, what sets them at the right; under the timeline, what is selected beside what is taken of it.
- **Videos and ZIPs are made in the default folder of the nights**, on a large and fast disk, and no more on the one of the system, when no night
  records there. The size of a compressed ZIP is told from the files of the night.
- **A video or a ZIP of frames as long as you wish**, for an operator or in open mode (an observer: one minute, 2 GB). The block says
  about how large it will be and how long it takes, then shows how far it is; you may go on, or close the page, meanwhile.
- **The clips of the meteors are back, made by MeteorLink**: a click on a meteor in Monitor or in the list of the Viewer plays it, with a
  second before and after. They are made from the frames when you open them, so the detection never waits for them, and nothing
  is written in the night. Around the meteor, labels and time at will.
- **Monitor lists the last meteors again**, with the way to each in the Viewer.
- **Viewer: two marks in the timeline choose what you download**: **Start** and **End** (keys `i` and `o`), dragged to adjust them.
  The video, the frames and the metadata are of that passage, and the timeline warns of a passage too long, or cut by a stop.
- **Around the object: the margin is yours**, in pixels on the four sides, for a video (Download) and for the clips of Monitor and of the Viewer.
- **Viewer: the same file is not asked twice**: the button of Download waits while that very file is being made, and another one may be asked. The bar that says how far it
  is takes the whole line, its words under it.
- **Viewer: Download is greyed while another night is opened**, as the other blocks: it could still be clicked with the selection of the night before.
- **Metadata and labels: each object has both numberings**: its number in the passage (`index`) beside its name in the night and its `id`, and its frames in the night
  (`night_first`, `night_last`) beside those counted from the start of the passage.
- **A metadata file for what you take from the Viewer** ([its form](docs/metadata-format.md)): the UTC time of each frame, the camera,
  how the frames were kept, the objects labelled and detected and where they are. By itself, or `metadata.json`
  in the ZIP of the frames, in the place of `labels.json`. The position of the camera is in it only when you tick it, in Campaign.
- **Viewer of Campaign: the frames of a passage in a ZIP**, to measure: raw, compressed or as a FITS cube, with their times and labels. Until now only the Catalog did it.
- **The frames of a night kept in videos can be taken too**, in Campaign and in the Catalog: decoded, on 8, 10 or 12 bits, with a
  README that says what they are. The Catalog refused them.
- **Viewer: the timeline lights what a click would take**: a meteor, a label, a plane, a star, a cut, or the end of the
  selected label that would be moved.
- **Viewer: a click on a cut of the timeline goes to the first frame after it**, where the recording starts again.
- **Viewer: how many frames before a meteor the previous and next buttons land** is now yours to choose, 0 to 50 (it was 5):
  a slider in **Draw ▾**, kept by the browser. It counts for a click in the list and on the timeline too.
- **Codec: H.264, H.265 or FFV1, on 8, 10 or 12 bits, lossless or of high quality** (Start, 4 Camera, in the Advanced
  mode). Three lists take the place of the two 8-bit choices, which are still there. H.264 on 10 bits of high quality is the
  new middle way: 7 times smaller than the raw files on real nights, and 19 of the 20 meteors tried found again by the
  detection. What a machine or a camera cannot do is greyed, with why, and Start warns when the videos are larger than the raw files.
- **A Standard mode, for a first night, and an Advanced one, with everything** (⚙, Mode). The page now opens in
  Standard: fewer tiles in Monitor, fewer fields in Start, a simpler Viewer, three logs, six sections in Machine. It hides
  and changes nothing: a night is recorded the same way, what warns is always shown, and so is a setting that is not at its
  default. **Who used the page before finds everything again with Advanced**, asked once at the top of the page.
- **Logs: a log is chosen in the table of the services**, and the **Log** list is gone from the Advanced mode. A click on a night
  opens the log of its night runner (**This night**) or the journal of its service (**All nights**); the lines under it, kept
  after the night, open those of the camera driver, of FMDT and of the encoder. Each camera has its own: the list showed the
  one of Monitor without saying it. The separate stdout and stderr of FMDT are no longer shown: its console holds both.
- **Logs: the journals and the logs are laid out, a line per entry**: the time, the program in its colour, the
  message with its paths, values and numbers marked; warnings in yellow, errors in red. **Find** and **problems only**
  leave out the rest, a line repeated is counted, the trace of an error of Python folds into one entry. **raw text**
  gives the log as it is written.
- **Start: Meteors only is greyed out on a machine without FMDT**, and the form says why: without the detection nothing
  tells which images hold a meteor.
- **Monitor, tile Power: the NVIDIA Jetson too** (Xavier, Orin, Thor), by the power monitors of the module and of its
  board. A machine that has the install step `power` already takes the new program when the step is run again. Written
  after the guides of NVIDIA and tested on simulated files, not on a Jetson yet.
- **Monitor, Disk free: the size and the speeds of each disk, and the hours left only while a night records.** The
  tile gives the free space, the size, and the reading and writing speeds of each disk, measured once when the
  disk is mounted (a file of 256 MB written, read again and removed; never while a night records, never in a
  folder that is read only); Machine → Disks and folders has **Measure the speeds again**, for an operator. The
  hours left were shown at all times, computed without a night for a
  camera recording without compression: they are now shown only while a camera records, at the rate measured.
- **Campaign has the light theme of the Catalog.** ⚙ offers **Outdoor**, **Indoor** and **Light**; the images of the
  sky stay on black, and the red light and the dimming stay for Outdoor only.
- **Start: Keep is section 3, before the camera and the detection, and Meteors only rules out “No detection”.** What
  stays on the disk decides whether FMDT is needed: with **Meteors only**, **No detection** is unticked and greyed,
  with the reason, for every camera of the start. Camera is now section 4, Detection section 5.
- **Viewer, labels at a side: the first and the last frame of a label side by side** when the panel is wide
  enough for them, each with its buttons under it: the card is two lines shorter.
- **Viewer, Objects list: Show, Columns and Stats are at the right of the title**, before the buttons that move the
  panel, as in the panel of the labels; at a side they no longer take a line of their own when the panel is wide
  enough.
- **Viewer: the Source list is the sheet of cards on a computer too.** The button of two lines that says the source
  shown, and its sheet with a card per source (name, where and when, what it holds), were for a phone only. They
  now stand for the list of the browser on every screen; on a computer the sheet opens under the button, and the
  arrows, Home, End and Escape work in it.
- **Viewer on a phone held on its side: the same edges and the same space between the blocks.** The tab had half
  the side margin of the other tabs, and twice the space between two blocks in places (one column, blocks folded).
- **Viewer on a phone held on its side: the width of the image is yours, and one column if you like.** A grip
  between the image and the rest is dragged to give the image 30 to 75 % of the width (two taps: the usual width);
  a pair of buttons in the bar of the image picks two columns or one, as upright. Both are kept in the browser.
- **The minutes FMDT was away are given to FMDT again.** In a night that has a keeper, the keeper gives
  each long hole FMDT did not look at (it crashed, it was stopped, it could not follow) to a second look of FMDT
  (`tools/catchup.py`): the frames are read again from the segments, converted to 8 bits as the camera driver did,
  one passage at a time, 10 minutes of frames at most each, only when nothing else wants a processor (the idle
  class of the scheduler) and on one processor. What it finds is kept as
  what the first look finds, and only then may the images of those segments go (but for what is given up, below). At the end of a launch the last
  turn of the keeper waits for the passages.
  The folder of a camera gets `fmdt/catchup/`, and each run of FMDT an `args.json` (FMDT and its options, as a list).
- **Meteors only: the next start of a camera empties the buffer its earlier night left.** A night that did not
  reach its end keeps its buffer; once the same camera records again in another folder (any mode) the keeper is run once
  more on that night, as the button **Remove what is left** of Monitor does, with the same refusals. A night that keeps the meteors only is noted as soon as it
  records: after a power cut too, the next start knows it.
- **Meteors only: what leaves the buffer without any look of FMDT is removed, and said.** Images of a long hole
  that no second look could read, or that left the buffer before one reached them (FMDT away longer than the buffer
  holds), no longer hold their segments for ever: they go, with a line `unanalysed` in the journal of the keeper and,
  while the night records, an alert of Monitor. What is recorded while FMDT is stopped from Monitor is never removed so while the night goes on: it waits for
  its second look, and the alert of the stop says how long the disk holds at the rate of the camera. The tile of the
  keeper shows the second looks, the stop and what was removed without analysis.
- **Monitor, once a night of meteors only is over: what the last turn of its keeper left.** The tile of the keeper
  says *done* and how many segments had their images removed, or that the buffer is kept, and warns of images not
  written, of segments not read or not removed.
- **Logs, systemd services: the programs of a night, one by one.** FMDT, the camera driver and the keeper are not
  services of their own; the line of a night that runs now unfolds (a triangle before its name) into a line per
  program, with how long it has run, its CPU and its memory. The works of the end of a night (last pass of the
  keeper, packing of the logs of FMDT, a buffer removed) have a line while they run.
- **The page of Campaign can be added to the home screen of a phone** (manifest and icons): opened from there it has
  no bar of the browser, where the browser allows it (Safari; Chrome from an `https` or `localhost` address).
- **Viewer: a strip of the whole night under a zoomed timeline.** It shows the meteors of the night, the playhead
  and a frame around the part the timeline shows: drag the frame, with the mouse or a finger, to move along the
  night without changing the zoom nor the playhead; a click on the strip goes there.
- **Monitor: Buffer left.** A night that keeps the meteors only and does not reach its end (stopped by hand, a
  driver that failed, the machine shut down) keeps what is left of its buffer. Monitor now lists these nights, the
  one shown and the last 20 of before, each with **Remove what is left**: the keeper writes the last events, then
  removes the images that hold nothing to keep, with the widest margin the night was followed with. Refused in a
  folder that is read only, and while the night records or its camera driver may still run.
- **Viewer: the tools in full screen.** With the image in full screen (**⛶**), the playback (previous and next
  meteor, step, play, speed, refresh) and the display (**Image**, **Draw**, **Hide**) are on one line at the bottom
  of the image, which a button hides. A phone that cannot put an element in full screen shows the image over the
  whole page instead.
- **Viewer: the timeline is a block of its own**, always under the image, with its buttons: **↕ Low** (a lower
  timeline, on a computer too), **Details** (its legend and the line that describes the image shown; hidden on a
  phone until asked) and **Wheel zoom**. Folding the preview on a phone no longer hides that line, and a folded
  block keeps the corners and the colour it has unfolded.
- **Viewer: the holes of a recording are shown.** A moment with no frame (the recording stopped and started again,
  or a second or more of frames lost) took no room on the timeline and nothing said it. It is now a cut drawn on the
  timeline, with the time missing under the pointer; the playback and a step say when they go through one; and the
  durations (objects, zoom, night, *behind live*) are real times that count it, no longer frames divided by the rate
  of the camera. A video is refused across a hole. Frames whose images are no longer on the disk are hatched and
  named *not kept*, with a picture of their own in place of the image.
- **A folder of the nights that is read only is never written.** In Machine, Disks and folders, a folder whose
  *write* is not ticked was only kept out of Start: the Viewer still wrote the labels of its nights, and the
  positions of the tracks, into them. Now MeteorLink writes nothing in such a folder, makes nothing in it and removes
  nothing from it: it is the mark for the nights that exist nowhere else.
    - The Viewer shows the labels of such a night and says why they cannot be changed; its buttons and keys that
      change a label are off until *write* is ticked again. The positions of the tracks are kept on the machine
      instead of next to the run.
    - No night is recorded there, a night started there is not resumed, **Add a folder…** makes no folder there, and
      `tools/segz.py`, `tools/logz.py` and `tools/night.py` refuse what would write there (reading, and `--dry-run`,
      are never refused).
    - *write* cannot be unticked while a night records in the folder, nor while a tool or the packing of its logs
      writes in it.
    - A folder of the list inside another one follows its own mark. When `campaign.toml` cannot be read, nothing is
      written anywhere until it can: which folder is read only is not known. The page no longer writes a new file
      over one it cannot read (it kept it as `.bak`): correct the file, or remove it.
    - A folder is known for what it is, not for how its path is written: through a link, in another case on a disk
      that ignores it, or when `lsblk` does not answer.
    - The mark is a rule the programs of MeteorLink follow, not a lock: the disk stays mounted for writing.
      [Prepare the machine](docs/users/campaign/prepare.md#a-folder-that-is-read-only).
- **Each start of the camera driver leaves its record in the night**: `acquisition/launch_<n>.json`, written by
  the night runner before the driver starts, and completed with the runs of FMDT and the end of the launch. The
  line of the runner that opens the part of the driver in `acquisition.log` now names the launch
  (`(II) night runner: launch <n> <name> full: <command>`). With the segment lines of the drivers, they tell which
  start wrote which segment, whatever the clock said when a night was resumed. A line of that log that a power cut
  left without end is now ended with ` [cut short]` before the next start. Nothing changes for a driver, and the
  nights recorded before are read as before. [Night layout](docs/users/night-layout.md).
- **Camera drivers** (for who writes one): the program that records says in its log each segment it opens,
  `(II) segment <file> first=<Frame_Index>`, and says what it does beyond the files of the contract: `features` in
  the answer of `check`, `driver_features` in `session_*.json` (`fmdt_run`, `segment_lines`). Nothing in Campaign
  asks for a feature yet. The two programs of MeteorLink do both. [The contract](docs/dev/camera-drivers.md).
- **Machine, Time**: a third time source, **Manual**, for a machine with neither GPS nor network. chrony follows
  no source (the GPS and the servers are only watched) and the clock is set by hand in the section: to the time of
  the device that shows the page (the page measures how far the two clocks are and moves the clock of the machine by
  that much), or to a time typed from a watch, with a click when the watch shows it. The section shows the two
  clocks, what the clock is worth (set when, how, to within how much) and the last settings. MeteorLink keeps its
  own note of the setting and says when the clock is to be set again: after a restart of a machine that has no
  hardware clock, after a power cut without a battery for that clock (the clock went back in time), when a source
  was chosen since. The hardware clock is set from the clock at every setting, then every hour. Run
  `install/install.sh --only timesource` again after the update: the root program of the step changed.
- **The nights go by a clock set by hand.** With the manual time source, a clock set by hand that can be trusted is
  a good clock for Start, the night runner and the schedules, as a synchronized one is. One that cannot (never set,
  lost in a power cut) is refused as a clock that is not synchronized, with what to do, and nothing is waited for:
  no source will ever set it. *Start even if the clock is not synchronized* still starts the night.
    - After a power cut on a machine without a clock battery, a night that would resume ends in error at once, and
      the clock is free to be set (it is not set while a night runs). Once it is, a schedule starts the night of
      the evening again by itself: a setting of the clock opens again the evenings the clock of before gave for
      done, when their night is not over. A schedule whose last night was stopped waits for the end of that night
      before it ends, so that the setting finds it.
    - A night that resumes and finds the clock before the last time it wrote, although the clock passed for good,
      ends in error and says the clock lost: no other night is recorded by it until it is set again. A clock that
      was set by hand since is the right one, and the night goes on.
    - The checks before a night have a line **Clock (set by hand)**: when and how the clock was set; a warning when
      it was set more than 7 days ago, when a source chrony only watches sees it more than 1 s away, or when the
      machine has a GPS.
    - Monitor: the tile **Clock** says *set by hand*, since when, how far a watched source sees the clock, and
      whether the hardware clock has no battery; *NOT SET*, in red, when the clock cannot be trusted. The same
      three cases are alerts, and so is a hardware clock that could not be set from the clock. The section
      **Time** of the Machine tab says when the hardware clock has no battery.
    - `run.json` of a night says what made its clock good (`clock_by`: `chrony` or `manual`, and `clock_set`), and
      `time/chrony_start_<launch>.txt` says when and how the clock was set.
    - The time log (`time/chrony_<launch>.csv`) has three more columns, 19 in all: the best source that chrony only
      watches, how far it sees the clock and how sure it is (`watched_source`, `watched_offset_s`,
      `watched_error_s`). `source_chosen` may be `manual`.
- Monitor, and `install/install.sh --check` for the step `chrony-gps`, say it when chrony does not set the hardware
  clock of the machine (no `rtcsync` in its configuration): after a restart the machine may start from a wrong time.
- **Logs**, systemd services: a box per state shows or hides the services in it (running, exited, inactive,
  failed...), and the head of a column sorts by it (**Sort by** on a phone). The browser remembers both.
- **Start**: a **Campaign name**, optional, written in `night.json` of the night and shown in Monitor; every night
  of a schedule carries it.
- **FMDT preset**: *Restart FMDT every (h)* starts a new run of FMDT by itself during the night (FMDT slows down as
  its run gets long); off by default.
- **Logs**: the journal of each systemd service of the campaign (the dashboard, the night runners, the schedulers):
  click a service of the table.
- **Logs**: the processor and the memory each systemd service takes, every process it started included, and the
  system services MeteorLink installs (power meter, speed of the processor, port 80, country of the Wi-Fi).
- **Scheduled nights** (Start, *Schedule: Multiple nights*): a night every evening for a camera, started at dusk and
  ended at dawn by a scheduler in its own systemd unit, between two dates or without end. Monitor lists the schedules
  with their next night and their last evenings, and cancels them; **Machine, Site** holds the position typed. The night is computed from
  the position of the site (the GPS, or a position typed: `POST /api/machine/site`) for the civil, the nautical or the
  astronomical twilight, with a margin. An evening without night, or whose night could not start, is skipped and said.
- Machine > Processor: a third mode, **Performance during nights**: the processor is set to Performance at full
  speed just before a night starts and back to Automatic when it ends (within a few seconds). No new install step:
  the root program of the step `cpu` is used as it is.
- Machine: two buttons under each command of the installer to run by hand (Machine configuration, network, RDP):
  one copies the command that only looks at the setting (`--check`, it changes nothing), the other the command
  that puts it in place. What was written around a command ("then reboot the machine") is now beside it,
  not in it.
- Campaign: in the notification center, a button next to each message (active alert or history) copies its text.
- **MeteorLink Campaign**: several cameras in one night, each with its own tab in Start (driver, settings,
  compression, folder of the nights, FMDT preset), one line per acquisition above the Start button.
- Camera drivers as separate programs with a manifest: `basler` (pylon), `v4l2` (USB webcams on Linux) and `demo`
  (videos played as a camera, from a list or from a folder). [Writing one](docs/dev/camera-drivers.md).
- Night layout 3: `<night>/<camera>/`, with `night.py migrate` from layouts 1 and 2, and back.
- Compressed segments (`.binz`: zstd or lz4, lossless) and compressed FMDT logs (`.logz`); lossless zstd is the
  compression chosen by default.
- The end of a night can be moved later as well as earlier while it runs (Monitor); the night runner applies it, even
  when the dashboard is down.
- Start: the stop time typed in UTC or in local time. Refresh period of the page (1, 2, 5 or 10 s) in ⚙. Logs: the
  state of the systemd services of the campaign.
- Stopping several cameras: a night already stopping is listed apart, and forced only when it is ticked there.
- A night is refused when the disk of its folder is not mounted; the option "Allow the internal disk" is gone, an
  internal folder is accepted as any other.
- Time log: the clock of the machine noted through the night, whatever the time source (GPS, Internet, a server of
  the network).
- Machine tab, section Processor: automatic or performance, and the highest frequency, on Intel, AMD and ARM; kept when
  the machine restarts (install step `cpu`).
- **Start, Keep: Meteors only.** A night can keep only its meteors, for nights that follow one another for weeks on
  one disk: each meteor FMDT finds is copied aside with a margin (`events/` of the night), the raw frames stay for
  the time of a buffer (60 min by default), then the images that hold nothing to keep are removed while the night
  records, and what is left when the night reaches its end. The time and the number of every frame stay. Refused
  without detection or where it cannot be done safely; **Full recording** stays the choice the form opens with.
- **FMDT writes no clip of the meteors any more.** While it encoded one FMDT read no frame (2 to 5 s on a Raspberry
  Pi 5), and encoding aside still took most of a core: frames were missed. No night asks for clips now, whatever
  its preset says; the Viewer shows every meteor from the recorded frames, Monitor and the chime count them from
  what FMDT says. The clips of the nights recorded before are still played.
- Machine, Network: the access point of the machine can be put on the 5 GHz band, up to 80 MHz wide. A channel its
  Wi-Fi card forbids, or one shared with the radars, is said and has to be forced. The new installer step
  `wifi-country` sets the country of the radio, which some cards need for it.
- Installer: two optional steps for a machine without a graphical interface (Ubuntu Server, a Raspberry Pi):
  `bluetooth` (BlueZ: a keyboard, a mouse, a speaker, paired from the Machine tab) and `audio` (PipeWire, WirePlumber:
  the sound of the machine). The Machine tab shows Bluetooth and Sound when each is there, one without the other.
- Monitor, tile CPU: the use shown is the mean of the last 10 s instead of the last measure alone, and the busiest
  core is given beside the mean of all the cores.
- An observer no longer sees the Start tab, and Machine shows him the state of the machine without its settings.
- Campaign on a phone (a screen under 700 px; a wider one is unchanged): nothing is wider than the screen, the header
  is one line, the tabs are a bar at the bottom, tables are shown as cards, menus open as sheets, controls are sized
  for a finger. A long press shows the explanation of what is pressed; on the timeline of the Viewer one finger moves,
  two fingers zoom, two taps show everything.
- Campaign runs with Python alone and adapts to the machine: no detection without FMDT (Start says so), no Basler
  camera without pylon, the clock on Internet without a GPS, no sound without numpy. The installer requires three
  steps (`packages`, `linger`, `service`); the others are recommended or optional (`install.sh --check` says which).
- During a night, the images and videos asked by the page are decoded at a low priority, a few at a time: many people
  connected no longer delay the frames of the camera.
- Machine tab, section Processor: a core dedicated to each camera (off by default; the Basler driver has to be built again).
- Monitor, tile Power: the watts measured and what they cover (Raspberry Pi 5, Intel and AMD through RAPL, a battery in
  use), and what the USB devices of a Raspberry Pi may ask, device by device in a bubble (install step `power`).
- *Refresh every* (⚙) is followed by the machine: processor, memory, temperature and power are measured as often as the
  pages open ask, 0.5 s at least (a new choice, for Monitor), and every 5 s when nobody asks. The curves and the alerts keep means over 5 s.
- Monitor, tile CPU: the frequency now and the mode of the processor.
- Machine tab, section Time: what the signs and the columns of the sources mean.
- Machine tab: disks and folders of the nights, time source, time zone, the role of each network interface (client,
  access point, served network), Wi-Fi, the sound mixer.
- Monitor: "Files & folders" tells the paths of the machine from those of one acquisition, running or past.
- **MeteorLink Catalog**: the public site of recorded nights (sessions, viewer, extracts, videos made in a queue,
  proposals of labels, accounts and roles).
- Catalog: the first installation is done from the browser, with a code printed on the machine; an admin adds datasets from
  the data folders, removes them from the site and puts them back (Administration, *Add and remove*). The recordings are
  never touched. The title, the summary and the address of the site are changed in *Settings*.
- Catalog: `data_roots`, a list, takes the place of `data_root`: the recordings may be on several disks.
- An installer for Ubuntu 26.04 (`install/install.sh`), with a dry run, a manifest of what it did and its removal.
  It finds the GPS receiver and its speed, proposes the Basler steps only with such a camera or its SDK, and the remote
  desktop only on a machine with a graphical interface.
- Installation of Campaign on Ubuntu Server 26.04, on a PC or an ARM machine (tried on a Raspberry Pi 5): the step `network-manager`, and nothing asked about a desktop where there is none. The Machine tab
  hides what needs a desktop or its sound.
- Tests on GitHub for each push and pull request; issue and pull request templates; `SECURITY.md`,
  `CODE_OF_CONDUCT.md`, `CITATION.cff`. Code and documentation are under the MIT licence.

### Changed

- **Monitor, Events** (a night that keeps its meteors only): the list is folded, and each event is a line one can
  read: its time, duration, frames, size, raw or video, and a *Viewer* button that opens the night on it.
- **Monitor**: *Old events* is beside *Meteors* when the window is wide enough (Advanced), under it otherwise.
- **Viewer, Objects list**: a blue border, as around the timeline, while the ↑ ↓ keys go from one row to the next (after
  a click on a row).
- **Viewer, the buttons that move a block** (left, under, right) are smaller and in the middle of its title line: a block
  folded to one line has the same room above them and under.
- **Viewer, Download in the Standard mode**: it shows the video, the labels and the metadata. The *Frames* tab, the
  numbers of the first and the last frame and the file of fmdt-check are of Advanced. So are the codec and the speed of
  the video, the margin in pixels and the position, which stay shown in Standard when they are not at their default.
- **Viewer, Play over the frames that were not kept** (a *Meteors only* night): the playback no longer stops on them.
  It goes on at the speed chosen, the *not kept* picture counting the frames and the playhead moving along the
  timeline, and the images come back at the next frame that was kept.
- **Viewer, zoom of the timeline with the keys**: Shift + ↑ / ↓ zooms from everywhere; ↑ / ↓ alone zoom only after a
  click in the Timeline block, whose frame is then lit. Elsewhere they scroll the page again, as in any page; after a
  click on a row of the list they still go to the row above / below.
- **The messages of the camera and its final summary are read in Logs**, no longer at the bottom of Monitor, where they
  were a second copy of the log of the camera driver. **Camera log**, at the right of the title of the *Acquisition*
  tiles, opens that log; once the night is over, its *Final summary* is above it.
- **Nothing is drawn over a video unless you tick it**: the labels and the time were drawn by default.
- **Viewer: the playback of a night kept as a video starts smoothly.** What follows the frame shown is decoded as soon as
  you stop on it, a thin bar at the foot of **Play** says how far it is, and the playback waits for it, 4 seconds at
  most, instead of skipping the first frames. The frames are also decoded faster: more at once, and from the key frame itself.
- **Viewer: a playback no longer skips frames it has.** Started from a meteor, it took the time the frames around it
  had needed to come for a delay, and skipped several in the first second. It also keeps a few more frames ready.
- **Viewer: the details of the image are greyed while another one is on its way**, with a mark that turns over the image:
  they were those of the frame before.
- **The acquisition program of the Basler driver is called `basler_acquire`** (it was `basler_meteor_night`). After an
  update, build it with `install/install.sh --profile campaign --only basler-build`, and run the step `timesource` again
  so that the program that changes the time source knows it. Until it is built, the former one is used: a camera is never
  left without its program.
- **Viewer on a phone: the block of the image says Preview** at its top left, as the other blocks say their name,
  folded or not. The button that hides the drawings says *Hide* there, without its key.
- **Viewer under a finger: a tap on the image plays or pauses outside the full screen too**, and the tab has an
  introduction of its own on a phone (the gestures instead of the keys). The button that shows the tools of the full
  screen is named **toolbar**.
- **Viewer on a phone: the Source list is a sheet of cards.** The list of the browser wrapped each source as one
  long line. A button of two lines now says the source shown, and opens a sheet with a card per source: its name,
  where and when it was recorded, then what it holds. On a computer the list is unchanged.
- **Start, Multiple nights: the first and the last evening are picked in the calendar of the page**, the one of
  the end of a single night, without its time: it follows the theme and the red light, where the calendar of the
  browser does not. The day can still be typed, `YYYY-mm-dd`.
- **Header: the `?` button is a line of the settings** (the gear, *Introductions*: show or hide), on a phone too,
  where it was not shown.
- **Viewer on a touch screen: a finger across the image goes to the next meteor (to the left) or to the one before
  (to the right).**
- **Viewer in full screen on a phone: a finger on the image plays, or pauses.** On an object drawn over the image
  it selects it, as before.
- **The header has fewer buttons: the notifications, your role and the settings.** The number of people connected is
  on the button of your role, and its bubble holds both: who you are (log in, log out, the password) and who is
  connected. The full screen of the page is a line of the settings (⚙), on a phone too where the browser allows it.
  On a phone the clock shows the hour without the date.
- **Viewer on a phone: the rows of the list of objects are lower**, so that more of them fit on the screen; the list
  is titled *Objects list*. The four blocks of the page are the same distance apart,
  and the bubble of **Stats ▾** is as wide as the others.
- **Logs: the states of the services shown are in a menu, Show**, as the lists of the Viewer, in place of a row of
  boxes above the table. Its button is in the top right corner of the section.
- **Logs on a phone: the table of the services and the log scroll sideways.** The services were shown as cards and
  the lines of a log were folded to the width of the screen, which made both hard to read. The table stays a table
  and a log keeps its lines; each one scrolls in its own frame.
- **Viewer on a phone**: a layout of its own, upright and on its side. Upright, the image and the playback bar
  stay at the top of the screen while the timeline, the labels and the list scroll under them; each bar is one
  line, and the card of a label is one column. On its side, the image is on the left, as high as the screen, and
  the rest scrolls on the right. The panels are under the timeline there, whatever place they have on a computer,
  which keeps its own. Each of the three blocks (preview, ground truth, list) folds to one line with the arrow
  before its title, to leave the screen to the others, and the **↕** button beside the source makes the timeline
  lower. Nothing changes on a wide screen.
- **Viewer**: the *refresh* list is as wide as the choice shown, and no longer as its longest choice.
- **Machine, Site**: the time zone of the site is chosen there, under the position, and no longer in *Disks and
  folders*. The setting is the same, kept in the same file. The section has two parts, *Position* and *Time zone*.
- **Machine, Time**: *How to read the sources* is folded until it is clicked.
- **Machine**: the section *Chrony* is now named **Time**. It chooses what the clock follows and, with the manual
  source, sets the clock; *chrony* is the program underneath. The messages that sent the reader to *Machine tab,
  Chrony* now say *Machine tab, Time*.
- **Machine, Time**: when chrony follows no source although it hears the chosen one, the section no longer says that
  it is only a matter of a minute. It says that this is normal for up to a minute after a change or a start of the
  machine, and where to look when it lasts.
- **A clock that is wrong and no source of time**: the alerts of Monitor and of the schedules now say to stop the
  night that waits, choose **Manual** as the time source and set the time, instead of making the night or the
  schedule again with *Start even if the clock is not synchronized*. With the manual time source Monitor no longer
  says that the clock is not synchronized, that chrony does not answer, or that the GPS has no fix: none of them
  sets that clock.
- **Notification center**: while it is open, a new message no longer shows over it at the top right: it comes in
  the history, lit for a few seconds, then it fades (a new alert is framed). The history alone scrolls; the title
  and the alerts of now stay in place.
- **FMDT restarted during a night** (new values, periodic restart): the night runner tells the camera driver which
  run of FMDT starts (`<fifo>.run`), and the two drivers of MeteorLink wait for it instead of a fixed 1.5 s, and
  number their session after it. An FMDT slow to end, or a run that ended before it read anything, no longer shifts
  the detections of the runs after it in the Viewer. An FMDT still there ten minutes after its end was asked, and
  idle, is ended by the night runner. The Basler program must be built again (`make -C drivers/basler`).
- **Start**: **Duration** is the first section and **Destination** the second: what Destination offers depends on
  the schedule chosen.
- **Stop** (header): with several cameras or a schedule, one window lists the nights that record and the schedules;
  tick what to stop, its button says what it will do. One night and no schedule: this night is ticked already.
- The per-frame logs of FMDT are removed from the internal disk once the night runner has packed them into
  `frame_logs.logz` and verified it against them, byte for byte (they were left in place: about a million files per
  night). By hand: `tools/logz.py pack-night NIGHT --remove-logs`; without the option nothing is removed.
- Viewer and Monitor: the list of the nights no longer takes longer with each night recorded.
- Monitor: a curve **Power W (last hour)** replaces the curve *External disk free GB*, which said no more than the
  tile *Disk free*. One point every 15 s, the mean of what was measured meanwhile; no curve on a machine whose power
  is not measured.
- Start: a **custom output folder** is always a name inside the folder of the nights of the camera. A path that
  begins with `/` or `~/` is refused (it was taken as it is): Campaign writes only in the folders chosen in Machine,
  Disks and folders, and only in those open for writing. A name that leaves the folder through a link is refused too.
  To record somewhere else, add the folder in Machine first.
- Viewer, the bubble of the images per second: a new line **wait in the browser** (the time a request was held by the
  browser before it left, and its answer before the page took it), measured with the Resource Timing of the browser.
  The line **latency** no longer counts it: a browser that holds requests back was read as a slow network.
- Start again in the folder of a night: the per-frame logs of FMDT its earlier launches left unpacked (a night ended
  by a shutdown) are packed during the new night, as a resume did. `tools/logz.py pack-night` by hand is only needed for
  a night that is not started again. A run another packing holds (`frame_logs.logz.part`) is left alone, and said.
- Viewer: a gain (×2 to ×16) costs the machine three times less per image: it is applied to the pixels shown, not to
  the whole frame first (on a Raspberry Pi 5, 2048 × 1536 at resolution 1/2: 18 ms down to 6). The image is the same.
- Catalog: the line of a video in `logs/downloads.jsonl` names its dataset, its session and its frames, as the line of
  an extract does; the tab **Downloads** counts it with its dataset (it was on a row `?`).
- Start: a folder that already holds a recording is said at the top of the confirmation, which then asks *Add to a
  folder that exists already?* (button *Add to the existing recording*). A custom output folder is checked too; only
  the folder of a night was, as one warning among the others.
- Viewer: the images per second are more compact (no frame, smaller), to stay on the line of Live and refresh.
- Viewer: the images per second keep the same place whatever their value (one decimal, 999.9 at most), after a mark:
  a green check when the rate asked is held (90 % or more), a yellow triangle at the limit (60 %), a red exclamation
  mark below. A live view asked faster than the camera is held at the rate of the camera. The rate asked is in the
  tooltip and in the bubble, no longer after the number.
- Viewer: a compressed frame stored as it is (`Mono8`, `Mono12`, `Mono16`) is decompressed and checked by the C
  module, straight into the array the image is made from, with no copy: on a Raspberry Pi 5 during a night, 5 ms
  instead of 17 (*decompress it, check it* in the times of the Viewer). Only `Mono12p` frames went that way. The
  module must be built again: `install/install.sh --profile campaign --only decoder` (no root); until then nothing
  changes.
- Start: a custom output folder that begins with neither / nor ~/ is a name inside the folder of the nights chosen
  for the camera (it was relative to the folder the service runs in); it never leaves that folder and cannot be the
  name of a night. The list "Night" is greyed while a custom output folder is typed, since it replaces the night.
- Campaign: the Machine tab comes last, after Logs (Monitor, Start, Viewer, Logs, Machine).
- Viewer: a frame is drawn in 1 ms instead of 5.5 (1920 x 1200, Chrome on a laptop): its pixels go straight to the
  canvas shown, and the page no longer asks the browser for the size of the image at every frame, which made it lay
  out the whole page, list of the night included.
- Viewer: the aiming cursor of the ground truth is a square for the start of an object and a ring for its end, the
  shapes the two points have on the image; the start once clicked, the square turns into the ring.
- Viewer: with the transfer "zstd (wasm)", the image is rebuilt from its bit planes by the WebAssembly module that
  already decompressed it, no longer in JavaScript, and the pixels of a compact form (deflate, zstd) are drawn without
  the browser making a bitmap of them first: 11.9 to about 5.3 ms per image of 1920 x 1200 in the page (Chrome on a
  laptop: decompress 1.6 to 0.9, image 10.3 to 3.3, drawing 1 ms more). A browser where the module cannot be used (no WebAssembly, the file refused) unpacks in JavaScript as
  before, and says so in its console.
- Campaign: a browser keeps its connections to the dashboard open (HTTP/1.1) instead of opening one for each request.
  An image of the Viewer no longer pays a handshake and the slow start of TCP each time: 10 ms less per image measured on a
  Wi-Fi link (38 to 28 ms), and fewer long waits. A connection silent for 60 s is closed.
- Viewer: the frames of a compressed `Mono12p` night are prepared faster, most of all on a Raspberry Pi 5, with a small C
  module built by the installer (step `decoder`, optional; to add it: `install/install.sh --only decoder`, then restart
  the service). The bubble of the frame rate tells the disk from the decoding.
- Viewer: the bit planes of an image are made in C too (same module). On a Raspberry Pi 5, a full 1920x1200 image
  is ready in 15 ms instead of 24, and in 10 ms instead of 35 when the page asks four at once. After an update:
  `install/install.sh --only decoder`, then restart the service.
- The names of the first version are gone: the service is `meteorlink-campaign.service`, the state is in
  `~/.local/state/meteorlink` and `~/.local/share/meteorlink`. A folder named `meteor_dashboard` is not read any more:
  rename it, with the service stopped.
- The tab Camera / Replay of Campaign is called **Viewer**; the old addresses (`#camera`, `#replay`) still lead to it.
- Start: a camera records in the folder marked with a star, unless another one was chosen for it on that page.
- The Python package `meteorlink.review` is called `meteorlink.recording`: it reads the recorded nights, for both
  applications. A script that imported it changes that name only.
- The installer: the step `dashboard-service` is called `service` (`--only service`).
- The Catalog: `owner` of a dataset is now `owners`, a list of names (`owners = ["Jane Doe", "John Smith"]`);
  `catalog.py check` says so for a file of before.
- The Catalog: `roles.yaml` and `settings.yaml` are now `roles.toml` and `settings.toml`, as every other file; a `.yaml`
  left alone is said on the administration pages. `ruamel.yaml` is not needed any more.
- The user documentation follows the steps of a night (prepare, start, watch, review) and, for the Catalog, what you come
  to do (visit, publish, administer); the viewer and time each have a page. How things work inside, the HTTP API of the
  Catalog and its security are in the developer guide.
- The pages say "the machine" instead of the name of one machine.
- The installer also puts `python3-zstandard`, `python3-lz4`, `dnsmasq-base` (addresses of a served network) and
  `libzstd-dev` (zstd segments of the Basler driver); it no longer installs `tmux`, which nothing uses.
- `/api/start` accepts `compress_level` (1 to 19).
- The example of a front server (`system/nginx-catalog.conf`) gives the long, unbuffered answers to
  `/api/extract` and `/api/video/file`.

### Fixed

- **Files & folders, the list of the acquisitions**: what a night holds is a line of its own under its name. Beside
  the name, a long one (segments without images, the name of the disk) hid the name of the camera and was drawn over
  the line of the night.
- **The journal of the dashboard is no longer filled by the browsers that go away.** Each phone put to sleep in the
  middle of an answer wrote 25 lines of an error that is none.
- **Viewer: while another night is being opened, the timeline, the ground truth and the list of objects are greyed**
  and say that they load. They went on showing the night of before, or went and came back.
- **Monitor on a phone: the curves of the last hours no longer go past the right edge of the screen**, which made the
  whole page wider than the phone. The cards of the Catalog had the same fault on very narrow screens.
- **A disk checked after it was not properly unmounted is no longer marked again when Campaign restarts.** Campaign
  remembers when it mounted the disk and saw it clean: older messages of the kernel do not count any more.
- **A disk not properly unmounted could be mounted for writing on a machine up for days.** What the kernel says at
  the mount was looked for by the clock of the program, which drifts from the one of the kernel log (2.5 s after
  three days on a Raspberry Pi 5): the message could be taken for an old one. The place where the log ended before
  the mount is now what tells them apart.
- **Nights started without systemd: the console of the night runners no longer grows for ever.**
  `runner_console.log` got a few lines at each start and was never cut; a start now keeps its last half once it is
  past 1 MB.
- **Viewer on a phone held on its side: the sheet of the sources takes the screen.** It opened under its button,
  where a low screen has no room: most of it was below the edge.
- **The bell keeps its colour when the notification center is open**: red with an error active, yellow with a
  warning, instead of the blue of an open bubble.
- **A phone on its side: the bubbles of the header scroll.** Settings and the people of the page were taller than
  the screen there, and what was below its edge could not be reached.
- **Viewer: going to another object no more flashes the one being left.** The image still showed the frame being
  left when the selection changed, and was drawn again at once: the object left appeared for an instant in the
  colour of its class, before the new frame came.
- **Viewer on a phone: its introduction is shown when Introductions is on** (⚙). It was always hidden there,
  whatever the setting said.
- **Viewer on a touch screen: a tap right after a swipe starts the playback.** In full screen, a finger across the
  image then a quick tap went to the next meteor and did not play it: a browser gives no press for a touch that
  follows another so closely. The tap is now read from the touch itself.
- **Monitor, buffer left by a night of meteors only: a removal that was refused a segment** (its labels changed
  during the turn), or that was stopped before it removed everything, was told as done, and the line left Monitor
  while images were still there. The line now stays and says why.
- **On a phone, a part that folds** (*How to read the sources*, *Advanced settings*...) had lost the triangle that
  says so.
- **Viewer in full screen**: Play and Pause have one width, the line of the tools no longer moves.
- **On a phone, the bubbles with a table no longer jump**: the timings of an image (the *fps* button of the
  Viewer) and what the USB devices may ask (*Power*, Monitor) were shown as cards, one cell per line, and went back
  and forth between two shapes each time they were written again. They are tables again. The tables of the page
  that are shown as cards (services, networks) no longer lose the titles of their cells for an instant at each
  refresh.
- **Viewer: a label is never written on other frames than the ones shown.** The page names a frame by its number
  on the timeline, and the numbers of a night changed when a segment came before others or went away (a night being
  copied, files moved by hand, a clock put back between two starts): a page opened before then wrote a label on
  other frames, without an error. The page now says which state of the night it read, the change is refused when
  frames changed their numbers since, and the page reads the night again (*The frames of this night were numbered
  again*). Two more cases wrote something wrong and no longer do: a label whose last frame is not in the folder
  had it replaced by its first frame at the next change of its class; and a change of class or note wrote the
  position again from the numbers, where it now leaves what is written. A label made or moved "at this frame" is
  on the frame of the image shown, also while another frame is on its way. A label that names a segment which is
  not in the folder, or which has fewer frames than the label says, is no longer shown at the same time of
  another segment: it is counted among the labels that cannot be shown, and stays in the file. With the
  [records of the launches](docs/users/night-layout.md), the segments are in the order they were written, launch
  after launch, whatever the clock said: a segment named with an older time after a restart no longer moves the
  others. The nights recorded before are read as before. For who writes a client of the API:
  `/api/gt/save` asks for `gen` ([The numbers of the frames](docs/dev/api.md#the-numbers-of-the-frames)).
- **Monitor, Disk free: the internal disk is no longer shown twice.** With a folder of the nights on the internal
  disk, the tile had a line named after its mount point (`/`) and the line *Internal*, for the same disk and the same
  free space. There is now one line, *Internal*, with the hours of recording left; the alerts name this disk the same
  way (*disk Internal: about … of recording left*). The line *Internal* stays apart when no folder of the nights that
  can be written is on the internal disk. The alert said when none of these folders can be used now names them, with
  what is wrong (*ExtremePro/meteors (not plugged in)*), where it named the disk of the last night.
- **An FMDT that stops reading without ending no longer stops the recording** (Basler driver). The frames that
  waited for FMDT held places of the RAM queue of the disk: with a detection that was stuck, the queue was empty in
  under a minute, the raw frames were lost (`overflow`), the status line stopped and the program could not be
  stopped. The driver no longer waits for such a reader: the recording goes on, the log says `FMDT has taken no
  frame for 30 s (stuck?)`, and a restart of FMDT or the end of the night are obeyed. The demo and V4L2 drivers
  lost no frame, but did not see a restart of FMDT while it was stuck and took 10 s to stop. The Basler program
  must be built again (`make -C drivers/basler`).
- **Basler driver**: the rows of the `.csv` of a segment and of `fmdt_index.csv` are written as soon as their frame
  is, as the contract asks (they waited in a buffer: a night being recorded was read without its last rows, and a
  program that was killed lost them). The status line is written also while every frame overflows.
- **Viewer**: a night being recorded, or a preview, no longer answers an error when the `.csv` of a segment goes
  away while it is read.
- **Machine, Time, clock set by hand**: the section said *The clock can be trusted … to within 3 ms* after a setting
  from a device whose own clock was 2 s late, while Monitor warned that a watched source saw the clock 2 s away.
  It now says how far the best source that is only watched sees the clock, and turns orange beyond 1 second (*The
  clock is set, but a source says another time*). Beside *This device* it says the same of the clock of the device,
  and *Set to the time of this device* asks before it copies a clock that such a source contradicts. How sure a
  setting is reads *to within 3 ms of that device* (or *of that watch*), in the section, the checks before a night
  and the log of the night: it is how well the clock was copied, not how right the device was.
- **Machine, Time**: the question of a time typed from a watch gives the time of the machine to the hundredth when
  the move is under a minute (*10:04:59.94*, not *10:04:59* for a move of 2.06 s); the field of the watch is greyed
  with its button during a night; right after a setting, the line *Internet* says that chrony measures the servers
  again instead of *no server answers (no Internet?)*.
- **Machine, Machine configuration**: with the manual time source, the line *Clock on the chosen source* was a
  warning that asked to choose a source. It is good while chrony follows nothing, and says *chrony still goes by …*
  when it does not. With *Internet* chosen, the line is no longer good when chrony follows nothing at all.
- **Machine, Machine configuration and Remote desktop**: their tables no longer go past the right edge of their
  section in a window of medium width. When room is short, the name of a check goes to several lines and the
  command to copy is written on several lines instead of one.
- **On a phone**:
  - **Machine, Sounds**: an event is a card, its sound beside its name, then a line for the machine and one for
    this browser (box, volume, button to hear it); the table was twice as wide as the screen. What an event is
    stays in the title of its name.
  - **Notification center**: it may take the height of the screen, between the header and the tabs. The alerts under
    *Active now* are shown whole, without a frame that scrolls for them; the history scrolls in what is left, and
    the whole center scrolls when the alerts alone fill the screen. It was see-through and kept to 60 % of the
    screen.
  - **Monitor, Meteor clips**: a clip is one line (time, end of its name, size) instead of six; the start of the
    name, which the clips of a night share, is a *…*.
  - **Start**: in the bubble of the Start button, the line that says what the start will do is cut to two lines
    instead of scrolling in a frame (a tap shows it whole, another one cuts it again).
  - **Date fields** (Start, *Stop at*; Monitor, *New end time*): the calendar is a sheet above the tabs, the width of the
    screen, the time under the month; it was wider than the screen.
- **Machine, Network**: the table of the interfaces no longer goes past the right edge of its section in a window
  of medium width. When room is short, the marks *Internet* and *you* go under the name of the interface and the
  buttons one under the other; an address is no longer cut in the middle (`10.42.` above `0.1/24`). With a large
  interface size in a small window, the table scrolls sideways in its section.
- **Logs**: what is written right of *live* (the service whose journal is shown, or whether the FMDT run is over)
  is on the line of the fields beside it, no longer a little under.
- **Start, Duration**: the section is as high with *Multiple nights* as with *Single night*. The row of *Multiple
  nights* kept a gap under it, because the hidden row of *Single night* follows it.
- **Start, Camera**: no gap under the section when the camera has no black level to find (a simulated camera): its
  last row, hidden then, left the margin of the row above it.
- **Multiple nights**, four cases of a schedule left alone for long:
    - a camera driver that ended by itself with status 0 in the middle of the night (the end of its input) closed the
      evening: the night is now started again until dawn, as one that failed. `run.json` says how a night finished
      (`ended_by`: `stop`, `time`, `driver`). **Stop night** asked while a night ends by itself is kept: the evening
      is not started again;
    - a clock that is not synchronized: ten minutes after a start of the machine the schedule started nights that
      their runner refused, again and again until dawn. It now waits for the clock, and Monitor says what to do, as
      an error once the machine has been up for ten minutes. A schedule made with **Start even if the clock is not
      synchronized** records then, a warning says so as long as it lasts, and each night keeps it
      (`clock_synchronized` in `config/schedule.json`);
    - a clock that is not synchronized and says a time before the last one it was synchronized at (no clock battery,
      a power cut) is wrong for sure, and the end of a night means nothing by it. No night starts then, whatever the
      schedule, and a night that was interrupted is not resumed (it waited ten minutes, then recorded day and night),
      until a GPS fix or Internet sets the clock. The alert is an error, ten minutes after the machine started. The
      wait of a resumed night for its disk is no longer cut short when chrony steps the clock;
    - linger off was said by the checks of a start only: an alert says it as long as a schedule goes on (its
      scheduler would stop with the last session and not start with the machine).
- A night resumed on a machine that started from an old date (no clock battery, a power cut) kept that date as the
  name of its launch, though its frames were dated once the clock was set: its files were named by the old date,
  and Monitor showed the runs of FMDT of a launch before. The launch is named again when the clock is set while
  the night waits to resume, before anything is recorded. What the runner says while it waits for the disk of the
  night is now in `night_runner.log` too.
- A night runner that ended without cleaning up (a crash, a kill) left the FIFO of its launch in the runtime folder
  until the machine restarted: the runner that resumes the night removes it.
- **Start**: a folder of the nights with a long path no longer makes its list wider than the page; the same for
  any list (its text is cut, the open list shows it whole).
- **New FMDT values, or FMDT stopped, just after a run started**: the request reached the driver before FMDT was
  connected and was lost, so FMDT went on with the old values, or in spite of the stop. The night runner asks again
  as long as the same run is there, and says so when a run still works ten minutes after its end was asked.
- **Viewer**: after a launch whose camera never opened, the detections of the launches after it in the same night
  were placed with the frames of another launch, or not at all. The rows of `fmdt_index.csv` of a launch are now
  found by their time, and a header that follows half a row (a power cut) is seen.
- Notification center: copying a message no longer closes it, over plain http (the dashboard on the local network).
  The same for the list of the Viewer (*Columns*: all, default; *Show*: meteors only) and for the copy of the
  `wget` command in the download panel of the Catalog.
- Viewer following a night: the live view no longer stalls every 5 s, more and more as the night goes on. The page
  asks for the detections of the running night every 5 s, and the machine placed every point of every track on the
  timeline again each time: 150 ms after 15 minutes on a Raspberry Pi 5, growing with the night, during which the
  images waited. A track that has ended is now placed once (30 ms, the same whatever the length of the night).
- Campaign and Catalog: a request no longer waits one second now and then on a busy machine. The server kept only 5
  connections waiting to be taken (the default of Python), while a page opens 6 at once and, while a night was
  recorded, the live view one per image: the system dropped the next ones, and the browser asked again one second
  later (22 times in a day on a Raspberry Pi 5). 128 wait now.
- Viewer following a night: the detections no longer weigh more and more as the night goes on. Every 5 s, each
  screen that follows the night was sent the whole list of what FMDT detected, which grows with the night (870 kB
  after one hour on a Raspberry Pi 5, 13 kB more each minute, 0.1 s of the machine each time). The page now says
  which list it holds, and the machine sends only the tracks that came or changed since: 0.5 to 5 kB, whatever the
  length of the night. A page that opens the night, or comes back after the dashboard was started again, gets the
  whole list once.
- Viewer following a night: the machine no longer makes the whole list of the detections again every 5 s. It keeps
  what the list is made of from one request to the next, and looks only at the tracks FMDT saw in the last seconds
  and at the clips that came: 3 ms of processor instead of 37 ms after 48 minutes of a simulated night on a Raspberry
  Pi 5 (800 tracks), where the cost grew with each track. In a night of more than 40 FMDT runs, the tracks of
  every run that had ended were also read again from their files at each request; they are read once.
- Viewer following a night: the request that asks the detections every 5 s lists each folder of the night once (the
  sessions, the segments, the FMDT runs, the clips) instead of 10 listings, and one more for each launch after the
  first. A small gain: 1.4 ms instead of 2.8 ms spent in listings, and a request of 78 ms instead of 86 ms, on a
  Raspberry Pi 5 loaded by a simulated night with clips. A folder of the nights whose path holds `[`, `*` or `?`
  is now read (its runs and its clips were not found).
- Viewer following a night: a request of the page no longer looks at every process of the machine to know which
  night is being recorded (17 ms of processor on a Raspberry Pi 5: the plans of the cameras say it), and no longer
  waits for the list of the disks while the page keeps asking (the check that the folder is one of the nights is
  made again in the background before its answer, kept 2 s, ends). And the night is no longer looked at whole each
  time: while the dates of its two folders say that nothing was added to them, only its last two segments are (the
  whole look listed the two folders, read every session file and asked the size of every segment: 30 ms for a night
  of 350 segments, and the live view asked it one to four times a second). On a Raspberry Pi 5 loaded by a
  simulated night, the request that follows the night takes 30 ms less (66 ms instead of 97 ms, of which 20 ms of
  processor instead of 38 ms), on a short night as on one of 350 segments (36 ms instead of 66 ms, 9 ms of processor
  instead of 29 ms). The live image gains little: about 1 ms an image on a long night, and half as many images late
  by more than 40 ms. A page that only asks the detections every 5 s still waits for the list of the disks (30 ms).
- When the clock of the machine stepped back, a night was not looked at again until the clock had caught up: its
  new frames and segments were not seen meanwhile. The same for the times of the frames of the segment being
  written, for the tracks of FMDT, and for an RMS night that could not be read.
- Viewer following a night: the images of the live view keep one connection to the dashboard instead of opening a new
  one for each image. During a night an image is made at a low priority, so that the night comes first; that
  priority was given to the thread of the connection, which then had to be closed. The image is now made by another
  thread, and the connection goes on: 400 images took 400 connections on a Raspberry Pi 5, and take 1; an image is
  1.5 ms shorter on the machine itself (17 to 15.5 ms), and no longer pays the handshake of a new connection, about
  7 ms on a Wi-Fi link.
- Viewer following a night, on a small machine: an image is made a fifth faster (15.8 to 12.8 ms on a Raspberry
  Pi 5). For each image, the machine walked again through the folders of the nights and their disks to
  check that the folder may be read (a yes is now kept 2 s), and read again the whole file of the times of the
  segment being written, once a second (only its new lines now).
- The status of the page costs a third less of the processor while a night runs, at one refresh a second on a
  Raspberry Pi 5, and so do the logs and the list of the nights: the command line of every program of the machine
  was read for each of them (now every 2 s at most, and at once before a camera is used), and the manifests of the
  camera drivers were read and checked again each time (now when their file changes).
- Monitor during a night: the status no longer waits for the camera driver to look for its cameras (every 10 s it
  made the page wait as long as the probe took: 2 to 4 s with the demo driver on a Raspberry Pi 5, where each video of
  the playlist is asked about). The look is made in the background, and no more often than ten times what it takes.
- Monitor: **Set the end** and **Back to the planned end** are dimmed for an observer, as the other actions (the
  machine already refused them).
- Viewer: Esc with the *Image* or *Draw* panel, the *Show*, *Columns* or *Stats* list or the list of the cameras open
  closes it and no longer unselects the object as well. The keys of the Viewer work again right after a box is ticked
  (*auto-advance*, *Auto levels*): it keeps Space and Enter only.
- Catalog: the frame read to plan a video counts among the frames decoded at once (four), and a video file whose
  decoder gives nothing more is given up at its 60 s (the wait was checked between two frames only).
- Catalog: the viewer of a session no longer shows "Unexpected error in the page" when it opens and when a playback
  starts (the images per second of the Viewer asked for the list of cameras of Campaign, which the Catalog has not).
- Documentation: every page read again against the code, with diagrams of the design choices and algorithms, numbered
  screenshots of Campaign taken on a Raspberry Pi 5, and a page that takes a Raspberry Pi 5 from the Ubuntu Server
  image to a first night (`docs/users/install-rpi5.md`). Texts of the pages and of the installer that no longer
  matched the code are corrected (the names of the dangerous steps, "connected = seen in the last 25 s").
- Viewer: a night started again in the folder of the night shown (the same name) is followed live at once; the
  Live button only came back after another source was chosen.
- Viewer: the live image of a night written compressed by the demo or the V4L2 driver follows the camera again. On
  a disk with large blocks (exFAT: 1 MB), frames that compress well reached the file 30 at a time, and the live
  image showed one image per second ("0.8 fps of 25"); every frame is now written at once.
- Viewer: another source chosen while a night was playing no longer shows "Unexpected error in the page: … info is
  null"; the playback that was waiting for a frame looked at the night it had just lost.
- Viewer: after a choice made with the mouse in a list of the tab (source, speed, resolution, transfer…), the
  shortcuts (space, n, arrows…) go to the viewer again; the list kept the keyboard.
- Viewer: the images of a recorded night no longer wait behind the labels. With the tab open on a night that has
  labels, the page asked for the whole ground truth at every refresh, and each answer kept the machine busy (0.2 s on
  a Raspberry Pi 5 for 335 segments and 269 labels) with no image leaving it meanwhile: at a refresh of 0.5 s the
  playback lost a third of its time, shown as a slow "decompress" step. The answer is five times faster, and the page
  asks every 2 s at most.
- Viewer: a night is played at its frame rate when an image takes longer to come than the time between two (a
  Raspberry Pi, a Wi-Fi link). The page asked each image too late, so that only one was on its way at a time: 15
  images per second shown of 24.8, whatever the machine could do.
- 5 GHz access point: 40 or 80 MHz asked on the upper channel of a pair (40, 48, 56...) is refused with the channel
  to choose instead (36, 44, 52...). NetworkManager started such a network 20 MHz wide without a word. The installer
  step `wifi-country` asks for a restart: the radio of a Raspberry Pi lists the channels of the new country only
  after it.
- Pairing a Bluetooth device from the Machine tab works with bluez 5.85 (Ubuntu 26.04, Raspberry Pi): it ended with
  "Device not available", the device being forgotten between the pairing and the next step. Connect and Disconnect
  answer at once instead of after their whole delay, and the buttons of the devices are greyed while an action runs.
- A disk that was not properly unmounted (exFAT, FAT: unplugged or cut while it was written) is mounted read-only by
  Campaign, and an alert says so; the page asks before it writes on it. It was mounted for writing without a word.
- The page no longer waits some seconds for the GPS three times a minute.
- The SD card a Raspberry Pi runs on was listed among the external disks, with a button to unmount it.
- Start warns when the camera and the disks may ask more current than the USB ports of a Raspberry Pi give.
- Without `pw-cat` the machine tried to play its sounds every second, with a line in the log each time.
- Monitor: a last night whose folder was deleted is not shown any more.
- Replay: the "clip" link of a meteor opened a path of layout 1; it now uses the folder of the clips of the night.
- `night.py migrate` from layout 1 also moves the `chrony_*.csv` of the time log into `time/`.
- The disk plan uses the frame size and rate a camera says it has.
- Installer: a GPS receiver that talks in SiRF binary is recognized, with its speed.
- The "duck" sound is made again on a new machine.
- Monitor: the state of a disk ("not mounted") no longer runs over the next tile, and a machine where no folder of the
  nights is chosen yet says so.
