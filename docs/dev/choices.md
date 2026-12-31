# Technical choices

MeteorLink runs a whole night unattended on a small computer in a field, then serves years of recordings to the
public. Every choice below follows from three constraints: **it must not fail during a night**, **it must work
without the Internet**, and **it must stay small enough for one person, or one agent, to read entirely**.

Each table gives the choice, then its reason; where a choice was made for speed, its measure is beside it.

## The machine: x86-64 and ARM

MeteorLink Campaign is the same code on x86-64 and on 64-bit ARM, and supports Ubuntu 26.04, Desktop and Server
([what was tested](../users/install.md#which-machine)). It was used during the Geminids 2026 on an x86-64 mini PC with a
Basler camera.

Most measures of this documentation were made on **the ARM test machine**: a small board with 4 Cortex-A76 cores (ARMv8), 8 GB of
memory, Ubuntu Server 26.04 and Python 3.14 (a Raspberry Pi 5), which shows what the software asks of a computer. They compare
two ways of doing the same work there, they do not promise a speed elsewhere.

| Choice | Why |
|---|---|
| Nothing built for one processor | Python; the C and C++ parts (the module of the decoding, the Basler driver) are compiled on the machine by its own compiler, the first one without `-march=native`; the page is plain JavaScript and one WebAssembly module |
| What a machine lacks is left out, and said | Campaign runs with Python alone: no detection without FMDT, no Basler camera without pylon, the clock on the Internet without a GPS, no sound without numpy (`dev/test_bare.py`) |
| The slow steps are measured where they hurt | the Viewer shows the time of each step of an image, on the machine, on the network and in the page: a click on its images per second |

## Python, the standard library, and numpy

| Choice | Why |
|---|---|
| Python 3.11+, servers on `http.server` (`ThreadingHTTPServer`) | in every Ubuntu; no framework to install, upgrade or learn; a route is a method that reads a request and writes an answer |
| numpy as the only required package of the Catalog; Campaign runs with Python alone and uses numpy when it is there | fast frame reading and images; packaged by Ubuntu (`python3-numpy`), so the field machine needs no `pip` |
| one optional C file (`recording/fastpix.c`), called through ctypes | measured on the ARM test machine: a compressed `Mono8` frame is decompressed and checked in 5 ms instead of 17 during a night, a whole 1920 × 1200 image is ready in 15 ms instead of 24, and in 10 ms instead of 35 when the page asks four at once. Each image is written once in memory, and the other threads run meanwhile. Plain C, vectorized by the compiler; built by the installer (step `decoder`), tried when it is loaded, and Python and numpy do the same work without it. [How it is used](modules/recording.md#a-frame-from-the-disk-to-the-bytes-sent) |
| Every other package optional, and said in `requirements.txt` | `zstandard` before Python 3.14 (zstd is in the standard library from 3.14), `lz4`, `ldap3` for the accounts of the Catalog: a feature that lacks its package says so, the rest works |
| Processes and files, not a database | a night is a folder that can be copied and read without MeteorLink; the state of a server is in JSON files written atomically (temporary file, then rename) |
| TOML for every file a person edits | the standard library reads it (`tomllib`); what the site changes is changed in the text of the file (`catalog/tomledit.py`), so that the comments an admin wrote stay |

## The browser side: no build step

| Choice | Why |
|---|---|
| Plain JavaScript modules (`<script type="module">`), no bundler, no npm | what is in the repository is what runs: nothing to build, nothing to install, a change is seen after a reload |
| No resource from another site (no CDN, no web font); the little third-party code is kept in the repository (below) | the field machine has no Internet; the Catalog sends nothing about its visitors to a third party |
| One stylesheet of **design tokens** (`static/ui/tokens.css`) | every colour and size is a variable; themes are sets of values: *outdoor* (nearly black, for the eyes at night), *indoor*, *light* |
| Every length in `rem` | "Interface size" scales the whole interface at once |
| Icons inlined from Lucide (ISC) | one file, no request, the colour of the text |
| WebGL for the globe, Canvas 2D for the frames | no library; the server makes an 8-bit image of a frame (gain, resolution); its levels and curve are in the pixels of a PNG, and in a table the page applies for the compact form (below) |

## The path of an image, from the disk to the screen

The Viewer shows a night at the frame rate of the camera, live too, from a small machine over Wi-Fi. Each step of
that path was measured, then changed. The whole path, with its pictures:
[on the machine](modules/recording.md#a-frame-from-the-disk-to-the-bytes-sent),
[in the page](modules/front.md#a-frame-from-the-answer-to-the-canvas); the times of every step together, during a night:
[the bubble of the images per second](modules/front.md#where-the-time-of-an-image-goes).

| Choice | Why | Measure |
|---|---|---|
| A frame stored as it is (`Mono8`, `Mono12`, `Mono16`) is decompressed and checked in C, straight into the array the image is made from (`fastpix_frame`) | no copy of the frame, and one call for the two steps | measured on the ARM test machine during a night: 5 ms instead of 17 |
| A `Mono12p` frame is stored split (`split12p`), and only its planes are decompressed for display (`fastpix_planes`) | the plane of the high bits is the image shown; the frame is rebuilt by small pieces only to check its CRC | not measured alone |
| The image is sent as **bit planes** with its table of levels, compressed, instead of a PNG | a dark sky uses few values, so few planes; the planes are made in C in one pass | about 1.5 times fewer bytes than the PNG with deflate; measured on the ARM test machine, a 1920 × 1200 image is ready in 15 ms with the planes made in C, 24 without |
| **zstd** level 1 for that transfer, offered when Python has it (3.14) | smaller and quicker to make than deflate | measured on the frames of the Geminids 2026: 10 to 25 % smaller, 4 to 10 times faster to make |
| The page decompresses zstd in **WebAssembly** (`zstd.wasm`), and the same module rebuilds the pixels (`zd_image`); JavaScript does the same when the module cannot be used | the planes are already in the memory of the module | measured in Chrome on a laptop, 1920 × 1200: from 11.9 to about 5.3 ms per image in the page |
| **No `ImageBitmap`** of such an image: its pixels go straight to the canvas (`putImageData`) | a bitmap is one more copy by the browser | that copy took 4 ms for 1920 × 1200 (`overlays.js`, `rUnpack`) |
| The page does not ask the browser for the size of the image at every frame | the question made the browser lay out the whole page, list of the night included | measured in Chrome on a laptop, 1920 × 1200, with the line above: a frame drawn in 1 ms instead of 5.5 |
| The dashboard keeps the connections of a browser open (HTTP/1.1) | no handshake and no slow start of TCP for each image | measured on a Wi-Fi link: from 38 to 28 ms per image |
| Images are asked ahead: 4 at once in a playback, 3 for the live image | the machine makes one while another travels | measured with the ARM test machine and a Wi-Fi link: a playback showed 15 images per second of 24.8 when one was asked at a time |
| A compressed segment is **flushed after every frame** by its writer (`segz.Writer`) | the buffer of Python has the size of a block of the file system, 1 MB on an exFAT disk: frames of 35 kB reached the file 30 at a time | the live image followed a camera at 25 images per second at one image per second |
| The labels of a night are asked every 2 s at most, and found by the name of their segment | each answer kept the machine busy, with no image leaving it meanwhile | measured on the ARM test machine, 335 segments and 269 labels: 0.2 s per answer before, five times faster now |

## A night comes before the page

Nothing a person does in the page may cost a frame of the camera.

| Choice | Why |
|---|---|
| The night runs in its own systemd unit, apart from the dashboard | the page, or the dashboard itself, may stop: the night goes on ([Inside Campaign](campaign-internals.md#a-night-does-not-depend-on-the-page)) |
| During a night, the images and videos the page asks are made at a low priority: the images one at a time for four processors (`machine/cores.py`), the videos one at a time (`VIDEO_LOCK` of `web.py`) | many people connected do not delay the frames of the camera |
| FMDT is never asked for the clip of a meteor | measured on the ARM test machine, FMDT waited 2 to 5 s for each clip and read no frame meanwhile; encoded aside, the encoder still took 64 % of a core and FMDT missed frames. A frame FMDT did not look at is a frame nothing is known about; the Viewer shows every meteor from the recorded frames |
| The mode **Performance during nights** of the processor is kept by the dashboard (`machine/cpu.py`), not by the root program | the root program of the install step `cpu` knows two modes and is used as it is: the dashboard asks it for Performance when a night starts and for Automatic when it ends. No new install step, nothing more runs as root |
| A core may be kept for each camera (Machine, Processor; off by default) | a frame that nobody takes is lost: the part of the driver that takes the frames has a physical core of its own, and FMDT, the packing and Campaign stay on the others |

## Third-party code in the repository

No package manager runs for the browser, so the little third-party code the pages need is kept in the repository,
as published, each with its licence:

| What | Where | Version, licence | Why |
|---|---|---|---|
| fzstd | `static/app/vendor/fzstd.js`, `fzstd.LICENSE` | 0.1.1, MIT | a zstd decoder in JavaScript, for the frames the viewer asks packed with zstd (Image ▾ Transfer compress: zstd (js)) |
| zstd | `static/app/vendor/zstd.wasm`, `zstd.LICENSE` | 1.5.7, BSD; the decoder only, built by `dev/zstd_wasm/build.sh` from the published sources, with our `zd_image` (the image of a frame from its bit planes, `dev/zstd_wasm/zstd_wasm.c`) | the same in WebAssembly (zstd (wasm)) |
| Lucide | `static/ui/icons.js` (a subset, notice in the file) | 1.92.0, ISC | the icons |
| Natural Earth | `static/catalog/world.js` (land 1:110m, made by `dev/world_map.py`) | 4.1.0, public domain | the map of the Catalog without a tile server |
| A duck | in `static/app/sounds.js`, read by `meteorlink/machine/sounds.py` | freesound 418509, CC0 | one of the alert sounds |

The Python side has none: numpy and the optional packages are installed, not copied.
[FMDT](https://github.com/alsoc/fmdt) and the pylon SDK are separate programs, built or installed on the machine.

## Data formats of our own, documented

The raw frames are kept **without any loss**, each frame compressed on its own (zstd or lz4) with an index, so that
any frame is read at once from a file of a gigabyte: [raw segments](../segment-format.md). FMDT writes one small
file per frame (a million a night), which some file systems cannot hold: they are packed the same way,
[per-frame logs](../fmdt-log-format.md). Each format has a specification, a reference reader and writer, a
command line tool and tests; the specification, not the code, is the reference.

## Two applications, one package

Campaign and the Catalog share the readers of the formats, the replay and the labelling (`meteorlink.recording`),
and the interface (`static/ui`, `static/app/base`, `static/app/replay`). A night is therefore shown the same way in
both, and a fix to a reader fixes both. The layers are checked: see [Structure](structure.md#layers).

## Tests without a framework

The tests are Python scripts with a small `check(name, condition, detail)`: run one, read its output, no plugin
or fixture system to learn. Static checks read the code without running it (names used but defined nowhere,
imports against the layers, page scripts). The interface is compared with a reference commit by a regression
bench. See [Tests and local demos](testing.md).

## Documentation

Zensical builds this site from Markdown in `docs/`; the reference of the modules is read from their docstrings
(mkdocstrings, static analysis: nothing is imported). The same theme as the Catalog, light and dark. The diagrams
are SVG files written by hand (`docs/assets/diagrams/`), which follow the light or dark preference of the reader.
