# Publish a dataset

From a folder of recordings to a page anyone can cite, in four steps. You need the server
([Install a Catalog server](../install-catalog.md)) and a terminal on it. The recordings are only read: you write
descriptions, in the **catalog folder**, apart from them.

!!! tip "Without a terminal"
    An admin can do steps 2 and 3 on the site: [Add and remove datasets](administration.md#add-and-remove-datasets).

## 1. Say where the recordings are

`catalog.toml`, at the root of the catalog folder, once for the whole site:

```toml
title = "Meteor datasets"
summary = "One line shown above the list."
data_roots = ["/mnt/raid1/meteors"]   # one folder or several; every path below is relative to one of them
url = "https://meteors.example.org"  # the public address of the site
```

The site reads nothing outside `data_roots`. With several disks, name them all: `["/mnt/raid1/meteors", "/mnt/usb2/nights"]`.
A path is looked for under each; if it exists under several, the check refuses it: write the whole path of the one you mean.

## 2. Describe the dataset

One file per dataset, in `datasets/`. A dataset is **one camera, one format, one licence**. The smallest one:

`datasets/gem26-b12.toml`
```toml
title = "Geminids 2026, ground, Basler acA1920-40um, 12 mm"
format = "meteorlink-segments"
path = "station-b/2026-12"

[[sessions]]                         # one per night
id = "12"
path = "2026-12-12/East"             # the folder of the CAMERA in the night
```

The name of the file is the address of the dataset, the one publications cite: `https://SITE/d/gem26-b12`. Choose it short
and readable.

!!! warning "A session is the folder of a camera, not of the night"
    A night recorded by Campaign holds one folder per camera: `2026-12-12/East`, not `2026-12-12`.

## 3. Check, then index

```bash
./catalog.py check  CATALOG     # says what is wrong, and where; writes nothing
./catalog.py index  CATALOG     # reads the recordings once; the site shows the result by itself
```

Run `index` again each time you add recordings or change a file by hand.

## 4. Complete it on the page

Open the page of the dataset, signed in as a validator: a pencil stands beside what you can change. Fill in the licence
(each one is explained), how to cite, the sensor, the optics, the position (it puts the dataset on the map), the campaign
and the event. The site updates your file and keeps its comments.

**The thumbnail.** The site picks the first labelled meteor. To choose yourself, open the viewer on a fine meteor, and in
the panel *Thumbnail* set its first and last frames, draw the crop, choose a look (*Trail* keeps the sky dark, *Time
colours* shows the direction) and click **Use as thumbnail**.

The dataset is now online. To let publications cite it, [declare a version](versions.md).

## Reference

### The catalog folder

```
catalog.toml            the site: its title, where the data are
datasets/<id>.toml      one per dataset
campaigns/<id>.toml     optional: who observed, where and when
events/<id>.toml        optional: what was observed (a shower and its year, a fireball)
settings.toml           the limits of the site          } changed from the administration pages
roles.toml              who is validator, admin...      }
cache/                  made by the commands; can be deleted, then run `index` again
thumbnails/  proposals/  requests/  runs/  logs/        written by the site
```

An id is made of lower-case letters, digits and `-`. To rename a dataset, rename its file and add the old name to
`former_ids`: the old address goes on working. A key that is not known is an error, so that a typing mistake cannot
silently drop a licence.

### A dataset, all its keys

`datasets/gem26-b12.toml`
```toml
title = "Geminids 2026, ground, Basler acA1920-40um, 12 mm"
summary = "Two nights at the maximum."
format = "meteorlink-segments"       # the reader (meteorlink/recording/formats): meteorlink-segments, rms-ff or video
path = "station-b/2026-12"
event = "geminids-2026"              # optional: events/geminids-2026.toml
campaign = "geminids-2026-ground"    # optional: campaigns/geminids-2026-ground.toml
platform = "ground"                  # ground | aircraft | balloon | satellite
license = "CC-BY-4.0"
doi = "10.xxxx/xxxxx"
cite = "How to cite this dataset."
owners = ["Jane Doe", "John Smith"]  # who answers for these recordings
visibility = "public"                # "public" (default) or a list of groups of the LDAP: then it exists only for their accounts and the admins
former_ids = ["geminids-2026-ground-basler-12mm"]   # optional: its former names, which lead to it

[sensor]                             # sensor, optics, settings, position: any key you like, shown as written
model = "Basler acA1920-40um"
[optics]
focal_mm = 12
[position]                           # latitude and longitude (degrees, WGS84), when given, put the dataset on the map
latitude = 43.74
longitude = -0.30

[[sessions]]                         # one continuous recording: a night, a flight
id = "12"
path = "12"                          # relative to the path of the dataset; a night of Campaign: "2026-12-12/East"
title = "Night of 12 December"       # optional
[[sessions]]
id = "13"
path = "13"

[[versions]]                         # optional, declared by hand: see below
version = 1
date = 2026-12-20
note = "First release: the two nights."
sessions = { "12" = "sha256:0141…", "13" = "sha256:77e0…" }
```

`campaigns/geminids-2026-ground.toml`
```toml
title = "Geminids 2026, ground campaign"
summary = "The field machine and its Basler cameras, under a new Moon."
start = 2026-12-11
end = 2026-12-15
place = "Somewhere dark"
latitude = 44.64                     # optional, both or neither (degrees, WGS84): the campaign on the map of the places
longitude = 5.90
team = ["A", "B"]
publications = ["..."]
```

A session id cannot be `v1`, `v2`…: those are the addresses of the versions.

### The map

Without anything, the places are shown on a plain grid. For a real map, give a provider of tiles in `catalog.toml`, and
follow its terms:

```toml
[map]
tiles = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
attribution = "© OpenStreetMap contributors"
max_zoom = 19                        # optional
```

### The formats

| `format` | Recordings | On the site |
|---|---|---|
| `meteorlink-segments` | the nights of MeteorLink Campaign | everything |
| `rms-ff` | the nights of RMS, the software of the Global Meteor Network | viewer, videos, files; no extract, no new detection |
| `video` | video files (MP4, MKV, AVI, MOV…); the server needs `ffmpeg` | viewer, videos, files; no extract, no detection |

What each holds: [Recording formats](../formats.md).

### Commands

| `./catalog.py …` | What |
|---|---|
| `check CATALOG` | reads the descriptions, says what is wrong and which version is served |
| `index CATALOG` | reads the recordings, updates the site |
| `fingerprint CATALOG` | prepares a [version](versions.md); long, can be stopped and started again |
| `serve CATALOG` | the site, on `http://127.0.0.1:8080/` (`--port`, `--bind` to change) |
| `run-requests CATALOG --fmdt FMDT` | the program that [runs the detection again](runner.md) |
