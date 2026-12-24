# Technical choices

MeteorLink runs a whole night unattended on a small computer in a field, then serves years of recordings to the
public. Every choice below follows from three constraints: **it must not fail during a night**, **it must work
without the Internet**, and **it must stay small enough for one person, or one agent, to read entirely**.

## Python, the standard library, and numpy

| Choice | Why |
|---|---|
| Python 3.11+, servers on `http.server` (`ThreadingHTTPServer`) | in every Ubuntu; no framework to install, upgrade or learn; a route is a method that reads a request and writes an answer |
| numpy as the only required package of the Catalog; Campaign runs with Python alone and uses numpy when it is there | fast frame reading and images; packaged by Ubuntu (`python3-numpy`), so the field machine needs no `pip` |
| one optional C file (`recording/fastpix.c`), called through ctypes | on a Raspberry Pi 5, a compressed `Mono12p` frame is decompressed and checked for display in 5 ms instead of about 20 (a `Mono8` frame, during a night: 5 ms instead of 17), its bit planes for the page are made in 4 ms instead of 14, and the other threads run meanwhile. There the memory limits the images per second, not the processor: four images made at once took 35 ms each with numpy, 10 ms with this file, which reads and writes each image once. Plain C, vectorized by the compiler; built by the installer, tried when it is loaded, and Python and numpy do the same work without it |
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
| WebGL for the globe, Canvas 2D for the frames | no library; the frames are drawn from the 16-bit values sent by the server |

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

The Python side has none: numpy and the optional packages are installed, not copied. [FMDT](https://github.com/alsoc/fmdt) and the pylon SDK are
separate programs, built or installed on the machine.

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
