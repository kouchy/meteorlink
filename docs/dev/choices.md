# Technical choices

MeteorLink runs a whole night unattended on a small computer in a field, then serves years of recordings to the
public. Every choice below follows from three constraints: **it must not fail during a night**, **it must work
without the Internet**, and **it must stay small enough for one person, or one agent, to read entirely**.

## Python, the standard library, and numpy

| Choice | Why |
|---|---|
| Python 3.11+, servers on `http.server` (`ThreadingHTTPServer`) | in every Ubuntu; no framework to install, upgrade or learn; a route is a method that reads a request and writes an answer |
| numpy as the only required package | fast frame reading and images; packaged by Ubuntu (`python3-numpy`), so the field machine needs no `pip` |
| Every other package optional, and said in `requirements.txt` | `zstandard` before Python 3.14, `lz4`, `ldap3` and `ruamel.yaml` for the accounts of the Catalog: a feature that lacks its package says so, the rest works |
| Processes and files, not a database | a night is a folder that can be copied and read without MeteorLink; the state of a server is in JSON files written atomically (temporary file, then rename) |
| `tomllib` for the descriptions, YAML for the roles | TOML is read by the standard library and edited by hand; `ruamel.yaml` keeps the comments an admin wrote |

## The browser side: no build step

| Choice | Why |
|---|---|
| Plain JavaScript modules (`<script type="module">`), no bundler, no npm | what is in the repository is what runs: nothing to build, nothing to install, a change is seen after a reload |
| No resource from another site (no CDN, no web font) | the field machine has no Internet; the Catalog sends nothing about its visitors to a third party |
| One stylesheet of **design tokens** (`static/ui/tokens.css`) | every colour and size is a variable; themes are sets of values: *outdoor* (nearly black, for the eyes at night), *indoor*, *light* |
| Every length in `rem` | "Interface size" scales the whole interface at once |
| Icons inlined from Lucide (ISC) | one file, no request, the colour of the text |
| WebGL for the globe, Canvas 2D for the frames | no library; the frames are drawn from the 16-bit values sent by the server |

## Data formats of our own, documented

The raw frames are kept **without any loss**, each frame compressed on its own (zstd or lz4) with an index, so that
any frame is read at once from a file of a gigabyte: [raw segments](../segment-format.md). FMDT writes one small
file per frame (a million a night), which some file systems cannot hold: they are packed the same way,
[per-frame logs](../fmdt-log-format.md). Each format has a specification, a reference reader and writer, a
command line tool and tests; the specification, not the code, is the reference.

## Two applications, one package

Campaign and the Catalog share the readers of the formats, the replay and the labelling (`meteorlink.review`),
and the interface (`static/ui`, `static/app/base`, `static/app/replay`). A night is therefore shown the same way in
both, and a fix to a reader fixes both. The layers are checked: see [Structure](structure.md#layers).

## Tests without a framework

The tests are Python scripts with a small `check(name, condition, detail)`: run one, read its output, no plugin
or fixture system to learn. Static checks read the code without running it (names used but defined nowhere,
imports against the layers, page scripts). The interface is compared with a reference commit by a regression
bench. See [Tests and local demos](testing.md).

## Documentation

Zensical builds this site from Markdown in `docs/`; the reference of the modules is read from their docstrings
(mkdocstrings, static analysis: nothing is imported). The same theme as the Catalog, light and dark.
