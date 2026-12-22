# Download

A night weighs hundreds of gigabytes. Most of the time you want one meteor: the *Download* menu of the viewer is
made for that.

## What to choose

| You want to | Take | You get |
|---|---|---|
| show a meteor | **Video** | an MP4, with the labels and the time drawn if you wish |
| measure a meteor, in Python | **Extract** | a ZIP of the frames, exact, with their times and labels |
| measure it with astropy or ds9 | **FITS extract** | one FITS cube, 16 bits, and the time of each frame |
| use the tools of the Global Meteor Network | **RMS extract** | FF files and an FTPdetectinfo |
| study the detections | **The small files** | the detections (CSV) and the ground truth (JSON) |
| have it all | **The whole session** | every file, with a tool that can resume |

An extract holds the object selected with one second before and after, or the range you type. It comes with a README that
says how to read it, its licence and how to cite it. Each choice shows its weight before you start.

!!! tip "Read an extract in Python"
    ```python
    from meteorlink.recording import formats
    s = formats.open_session("the_unzipped_folder")
    print(s.frames, s.width, s.height)
    pixels = s.pixels(0)      # the first frame
    ```
    More: [Read the data in Python](../python.md).

## A whole session

Copy the command shown in the menu. It takes every file, and goes on where it stopped if you run it again:

=== "Linux, macOS"

    ```bash
    wget -x -nH --cut-dirs=1 -c -i "https://SITE/api/manifest?d=DATASET&s=SESSION"
    ```

=== "Windows"

    The page gives a command for `curl.exe`, which comes with Windows 10 and 11.

The page of a dataset gives the command for all its sessions at once.

## Limits

They keep the site usable by everyone; the administrator may change them.

- A visitor may download 20 GB a day. The menu shows what is left; the count starts again at 00:00 UTC. An account has
  limits of its own.
- An extract holds 2 GB of frames at most, a video one minute.
- Videos are made one after the other: the menu says how many wait before yours.

When the site is busy it says when to try again.

The content of each file and the exact limits: [Inside the Catalog](../../dev/catalog-internals.md#downloads).
