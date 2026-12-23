# Watch a night

Once started, a night needs nobody. The **Monitor** tab tells you at a glance that all is well, and the notification
centre (🔔) calls you when it is not.

![The Monitor tab: the tiles, then the curves of the last hours](../../assets/screens/campaign-monitor-numbered.webp){ width="100%" }

1. The state of the night, always in the header, with the time left.
2. **Stop night**.
3. The camera and what is written to the disk.
4. The detection: FMDT, and the meteors found so far.
5. The machine: disk, clock, GPS, processor, memory.
6. The curves of the last hours.

## Read Monitor

When several cameras record, choose the one shown with the buttons above the tiles.

| Tiles | All is well when |
|---|---|
| Acquisition | the frame rate is the one asked; no gap nor error in the last 5 minutes; *Pixels at 0* under 1 % |
| Detection | FMDT drops no frame and is not restarted; the meteors found are listed |
| Machine | the hours left on the disk go beyond the end of the night; the clock is synchronized; memory is available |

The **CPU** tile gives the mean of all the cores over the last 10 seconds, then the **busiest core**: one core at
100 % is only 25 % of a machine with four, and it is the busiest core that tells whether an acquisition has room.
`htop` shows each core apart and the last instant, so its numbers move more. *iowait* is the time spent waiting for
a disk, not working.


*Power* says how many watts are measured and what they cover: the board of a Raspberry Pi 5 without its USB ports, the
processor of an Intel or AMD machine, or a whole laptop on its battery. Except on a battery, it needs the optional
install step `power`; without a sensor the tile says *Not detected*. On a Raspberry Pi 4 or 5 it also adds up what the
USB devices may ask, which is not a measure (click the value for the detail of each device): when it turns orange, plug
the disk or the camera into a hub that has its own power supply.

Under the tiles: the curves of the last hours, the messages of the acquisition, and **Files & folders**, which says
where each file is, for the camera that records or for a night recorded before.

## When something goes wrong

The bell flashes, and an alert says what and for which camera. When a night stops by itself, the sound repeats until
someone opens the bell. Turn the sounds on in ⚙ → Sounds; a browser plays them only once you clicked in the page.

| Alert | What happened | What to do |
|---|---|---|
| **THE NIGHT STOPPED** | the camera or its disk failed; the recording ended and is not started again by itself | read the message, check the cable and the disk, start again: the night goes on in the same folder |
| FMDT given up | the detection ended five times in a row; the recording goes on | **↻ Try FMDT again**, or leave it: the frames are kept |
| Disk full before the end | the free space will not last | end earlier, or stop a camera that shares the disk |
| Clock not locked on the GPS | no fix: the frames are recorded, their time is less sure | give the receiver a clear view of the sky |
| Frames lost | the machine or the USB link does not follow | close what runs beside; check the port is USB 3 |

## Change the end, or the detection

- **End of the night** moves the stop time, earlier or later, as many times as you wish.
- **FMDT detection settings · live** changes the settings of the detection: **Apply now** restarts FMDT alone (about
  3 s of sky not analysed), the recording goes on.
- **Meteor clips**: click one to play it, slower if you wish, and to download it. The clips are an option of the FMDT
  preset (**See / edit**, *Clip of each meteor*): without them the night is lighter for a small machine, Monitor still
  counts the meteors and the Viewer shows each of them.

## Stop

**Stop night**, in the header, ends the night cleanly: the last file is closed, the detection writes its results, and the
summary appears in Monitor. With several cameras, tick those to stop. It may take a few minutes; **(force)** cuts it
short and may lose the last file.

## Logs

The **Logs** tab shows what each program writes, and the state of the services the night relies on. A night that is over
is *inactive*, which is normal; *failed* is not. Attach them when you
[report a problem](https://github.com/kouchy/meteorlink/issues).
