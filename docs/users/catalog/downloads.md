# Download

A night weighs from hundreds of gigabytes to a few terabytes. Most of the time you want one meteor: the **Download**
menu of the viewer, at the top right of a session, is made for that. No account is needed.

## What to choose

The menu has four parts. Take the one that fits what you want to do:

| You want to | Part of the menu | You get |
|---|---|---|
| measure a meteor | **Frames** | a ZIP of the frames, exact, with their times and labels |
| show a meteor | **Video** | an MP4, with the labels and the time drawn if you wish |
| have it all | **The whole session** | every file, with a tool that can resume |
| study the detections | **Detections and labels** | small files: CSV and JSON |

## Frames: an extract

1. Select an object in the viewer: the extract takes it with one second before and after. Without an object, it takes
   two seconds around the frame shown. Or put [two marks](../viewer.md#choose-the-passage) in the timeline before you open the menu, or type the first and the last frame in **From** and **to**.
2. Choose the format:

    | Button | For | What is in the ZIP |
    |---|---|---|
    | **Raw .bin** | Python, your own tools | the frames as the camera gave them, their times, the labels and the detections |
    | **Compressed .binz** | the same, lighter | the same frames, compressed without loss |
    | **FITS cube** | astropy, ds9 | one cube, 16 bits a pixel, and the time of each frame |
    | **RMS** | the tools of the Global Meteor Network | FF files and an FTPdetectinfo of the published meteors |

3. The menu says what the extract weighs. Click **Download the extract**.

Every extract comes with [`metadata.json`](../../metadata-format.md) (the times, the camera, the objects labelled and detected), a README that says how to read it, its licence and how to cite it, and the SHA-256 of each
file.

!!! tip "Read an extract in Python"
    ```python
    from meteorlink.recording import formats
    s = formats.open_session("the_unzipped_folder")
    print(s.frames, s.width, s.height)
    pixels = s.pixels(0)      # the first frame
    ```
    More: [Read the data in Python](../python.md).

A session whose frames were [kept in a video](../../video-format.md) gives them decoded, on 8, 10 or 12 bits: the menu says so, and the
README what it means for a measure. The **RMS** format needs the frames of the camera: it is refused there.

Recordings of RMS and video files have no extract: their frames are their own files, taken with **The whole session**.

## Video

The same frames as the viewer shows them, with the gain and the levels you set in **Image**: to look at and to show, not
to measure.

1. Choose **Whole image** or **Around the object**, and a speed: ×1, ×½ or ×¼.
2. Under **Drawn over the frames**, choose what is drawn: **Labels**, **FMDT**, **UTC time**. Nothing is
   drawn otherwise.
3. Click **Make the video**. Videos are made one after the other: the menu says whether the server is free or how many
   wait before yours. When it is ready, its link appears in the menu; it is kept one hour.

**Metadata (.json)**, beside it, gives what is known of the same frames, in a small file, at once: their times, the camera, the
objects and where they are ([what it holds](../../metadata-format.md)).

## The whole session

Click **Copy the wget command** (**Copy the curl command** on Windows) and paste it in a terminal. It takes every
file, and goes on where it stopped if you run it again:

=== "Linux"

    ```bash
    wget -x -nH --cut-dirs=1 -c \
      -i "https://SITE/api/manifest?d=DATASET&s=SESSION"
    ```

=== "macOS"

    A Mac has `curl`, not `wget`:

    ```bash
    curl -s "https://SITE/api/manifest?d=DATASET&s=SESSION&fmt=curl" \
      | curl -K -
    ```

    To have it ready to copy, choose **curl** under **Download** on the page of the dataset: from then on the menu of the
    viewer gives the curl command too.

=== "Windows"

    The menu gives a command for `curl.exe`, which comes with Windows 10 and 11. It works in PowerShell and in the
    command prompt.

**Manifest** and **Manifest (JSON)** are the list of the addresses of the files, for another download tool.

The page of a dataset, under **Download**, gives the command for all its sessions at once: choose **wget**, **curl** or
**Windows**.

## Detections and labels

| Link | What |
|---|---|
| **FMDT detections (CSV)** | every track found during the night: kind, frames, positions |
| **Ground truth (JSON)** | the published labels, in frames of the session |
| **fmdt-check file** | the same labels, as the tools of FMDT read them |

## Limits

They keep the site usable by everyone; the administrator may change them
([Settings](administration.md#settings)). These are the defaults:

| What | Limit |
|---|---|
| What a visitor downloads in a day | 20 GB. The menu shows what is left; the count starts again at 00:00 UTC |
| What an account downloads in a day | no limit |
| One extract | 2 GB of frames |
| One video | 1500 frames: a minute at 25 frames a second |
| Videos in a day | 10 for a visitor, 50 for an account |
| Extracts in ten minutes | 20 from one address |

When the site is busy or a limit is reached, the page says when to try again. A download tool stopped that way loses
nothing: run the same command again later, it goes on where it stopped.

The content of each file and the exact limits: [Inside the Catalog](../../dev/catalog-internals.md#downloads).
