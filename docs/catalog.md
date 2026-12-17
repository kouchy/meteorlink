# MeteorLink Catalog

A site to browse, replay and (later) download recorded datasets. It only reads: there is no route that writes, a
request never carries a path, and the data folders can be mounted read-only. The design, the decisions and what
is still to do are in the design document of the project; this page says how to run what exists.

## The catalogue folder

Apart from the data. This is what an administrator edits; the data are never touched.

```
catalog.toml            title, where the data are, where the cache goes
datasets/<id>.toml      one per dataset: one camera, one format, one licence, one DOI
events/<id>.toml        optional: what was observed (a shower and its year, a cluster, a fireball)
campaigns/<id>.toml     optional: who observed and how
cache/                  made by the commands; can be deleted, `index` makes it again
```

The id of an object is the name of its file: lower-case letters, digits and `-`. It is its address on the site.

`catalog.toml`
```toml
title = "Meteor datasets"
summary = "One line shown above the list."
data_root = "/mnt/raid1/meteors"     # every path below is relative to it and cannot leave it
cache = "cache"                      # optional; never inside data_root
publish_annotators = false           # optional: show who made each label
```

`datasets/geminids-2026-ground-basler-12mm.toml`
```toml
title = "Geminids 2026, ground, Basler acA1920-40um, 12 mm"
summary = "Two nights at the maximum."
format = "meteorlink-segments"       # the reader (meteorlink/review/formats)
path = "2026_12_12_geminids/ground/basler_1920_12mm"
event = "geminids-2026"              # optional: events/geminids-2026.toml
campaign = "geminids-2026-ground"    # optional: campaigns/geminids-2026-ground.toml
platform = "ground"                  # ground | aircraft | balloon | satellite
license = "CC-BY-4.0"
doi = "10.xxxx/xxxxx"
cite = "How to cite this dataset."
owner = "Who to ask."
visibility = "public"                # "public" (default) or a list of groups: then it does not exist for a visitor

[sensor]                             # sensor, optics, settings, position: free tables, shown as written
model = "Basler acA1920-40um"
[optics]
focal_mm = 12

[[sessions]]                         # one continuous recording: a night, a flight
id = "12"
path = "12"                          # relative to the path of the dataset
title = "Night of 12 December"       # optional
[[sessions]]
id = "13"
path = "13"
```

A key that is not known is an error, so that a typing mistake cannot silently drop a licence or a visibility.

## Commands

```bash
./catalog.py check  CATALOG     # reads the descriptions, says what is wrong; writes nothing
./catalog.py index  CATALOG     # opens every session (read-only), writes CATALOG/cache/index.json
./catalog.py serve  CATALOG     # http://127.0.0.1:8780/ ; --bind and --port to change
```

Run `index` again when data are added or a description changes: the running site takes the new index by itself.
The site listens on this machine only by default: it is meant to sit behind a front server that carries HTTPS.

## What is served

| address | what |
|---|---|
| `/` | the page (`static/catalog.html`, `static/catalog/`) |
| `/api/catalog` | the public datasets, their events and campaigns |
| `/api/dataset?id=` | one dataset: description, sessions, how to read its files |
| `/api/session?d=&s=` | one session: frames, recording bands, ground truth, FMDT detections |
| `/api/frame.png?d=&s=&g=` | one frame as a PNG (`gain`, `scale`, `black`, `white`, `auto`, `stretch`) |

Only `GET` and `HEAD`. A dataset that is not public is in none of these answers and its address answers 404.
The names of the annotators are sent only with `publish_annotators = true`.

## Reading the files yourself

The readers of the site are a Python package of their own (`meteorlink/review/formats`), with no other need than
Python 3.11 (numpy is used when it is installed):

```python
from meteorlink.review import formats

s = formats.open_session("/data/2026_12_12_geminids/ground/basler_1920_12mm/12")
print(s.frames, s.width, s.height, s.pixel_format, s.fps)
pixels = s.pixels(0)                 # first frame: one value per pixel
utc = s.time_of(0)                   # its UTC time, seconds since 1970
i = s.index_at(utc + 60)             # the frame recorded one minute later
```

A new format is a module of that folder with the same `Reader` and `Session` (see its `__init__.py`), added to
`NAMES`. The format of the compressed segments is described in `segment-format.md`.

## Tests

`python3 dev/test_catalog.py` builds a small catalogue, indexes and serves it, and checks the descriptions, what
the site shows, what it refuses, and that the data folder is byte-identical (names, sizes, dates, contents) after
the index and a walk through every address, with the data made read-only for the walk.
