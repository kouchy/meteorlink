# Start a night

The **Start** tab, from top to bottom. For a usual night, most fields already hold the right value: check the line above
the button, and start.

## The five sections

| Section | What you choose |
|---|---|
| 1 Destination | the night (named after the date of its evening) and how much space to **keep free on the disk** |
| 2 Duration | **Stop at**, in UTC or in local time, or a duration in minutes. Both empty: until you stop it |
| 3 Camera | the camera, its name, its preset or its settings, its folder of the nights, the compression |
| 4 Detection | the FMDT preset made for your camera and lens, or **No detection** |
| 5 Options | the **Time log** (keep it ticked), and **Restart acquisition automatically after reboot** |

Above the button, one line per camera says what will start and where it will write: **REAL NIGHT**, or **SIMULATED
NIGHT** when no real camera is involved. **▶ Start** runs the checks, shows what failed and asks you to confirm. The
page then goes to [Monitor](watch.md).

## Choose the camera

The list holds the cameras seen now; **Look again** after plugging one in. The fields under it are those of that kind of
camera: a field left empty takes the default written in grey. Your values are kept in your browser, camera by camera.

The line under the fields says how much this camera writes per hour, how many hours the disk holds and how much the night
needs.

**Folder of the nights.** The one marked ★ in [Machine](prepare.md#disks-and-folders), unless you choose another one
here. Your choice holds for this camera until you choose the ★ again.

!!! warning "Use a USB 3 port and cable"
    A Basler camera on USB 2 cannot carry its frames: Start refuses it.

### Compression

*zstd*, the default when the camera driver has it, writes smaller files **without losing anything**: every frame is
given back bit for bit. *lz4* is lighter for the processor and larger on the disk; *none* writes the raw frames. The
gain depends on your sky: **Measure the compression** tries it on the frames of the camera and says how many hours the
disk would then hold.

### Black level

For a Basler camera. Too low, the camera cuts the dark half of the noise of the sky, and faint meteors with it. In the
dark (night sky, or the cap on), click **Calibrate the black level**: it takes about 30 s. In Monitor, *Pixels at 0*
should then read 0 %.

??? note "Segment length, RAM frame pool"
    Leave them empty unless you have a reason. The recording is cut in files of 120 s; the pool holds the frames in
    memory while the disk is slow for a moment. The note beside it says how many seconds it holds. On a small machine
    (a Raspberry Pi), take less: Start refuses a pool that leaves too little memory to the rest.

## Choose the detection

A preset of [FMDT](https://github.com/alsoc/fmdt) holds every setting of the detection for one sensor and one lens; its
name says which. The list offers first those made for your camera. **See / edit** shows all its values and saves your
changes as a preset of your own.

On a machine where FMDT is not installed, **No detection** is ticked and cannot be unticked.

The recording does not depend on the detection: with **No detection**, or if FMDT fails, all the frames are kept and
the detection can be run later.

## Several cameras

**+ Add a camera** adds a tab, with its own camera, settings, folder, compression and preset. **Start** launches every
tab at once, and each camera is then recorded on its own: one can be stopped while the others go on. Two cameras may
write on two disks.

To add a camera to those that already record, start it alone, in a tab of its own.

## If the machine restarts

With **Restart acquisition automatically after reboot**, a night cut by a power failure starts again by itself, in the
same folder, until its planned end. It first waits for the disk, the camera and the clock; Monitor says for what.
Without the option the night ends there, and a notification says so.

## Without a camera

- **The demo camera** plays videos as if a camera gave them, through the whole chain: raw files, detection, clips. Choose
  it in the camera list. Its playlist is a small file you write
  ([Cameras and dependencies](../cameras.md)); `drivers/demo/example-playlist.toml` is an example. On an installed
  machine, put it in `~/.config/meteorlink/drivers/demo/` and click **Look again**; the videos need ffmpeg (installer
  step `more-packages`).
- **The pylon camera emulator** gives a test pattern, when the Basler driver is built.

Such a night is marked *simulated* everywhere.
