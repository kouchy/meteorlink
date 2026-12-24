# Publish a dataset

From a folder of recordings to a page anyone can cite, in four steps. You need the server
([Install a Catalog server](../install-catalog.md)). The recordings are only read: you write descriptions, in the
**catalog folder**, apart from them.

Two ways lead to the same files. Take the one you like, or mix them:

| Step | In a terminal on the server | On the site |
|---|---|---|
| 1. Where the recordings are | write `catalog.toml` | the page of the first installation |
| 2. Describe the dataset | write `datasets/<id>.toml` | **Administration → Add and remove** (admin) |
| 3. Check and index | `./catalog.py check`, `index` | done by the site when it adds a dataset |
| 4. Complete the description | edit the file | the pencils of the page of the dataset (validator) |

Apart from the first installation, the site column needs accounts ([Accounts](accounts.md)): without them the pages
change no description, and steps 2 to 4 are done in the terminal. What follows is the way of the terminal; the way of
the site is in [Add and remove datasets](administration.md#add-and-remove-datasets).

## 1. Say where the recordings are

`catalog.toml`, at the root of the catalog folder, once for the whole site:

```toml
title = "Meteor datasets"
summary = "One line shown above the list."
# where the recordings are: one folder or several
data_roots = ["/mnt/raid1/meteors"]
# the public address of the site
url = "https://meteors.example.org"
```

The site reads nothing outside `data_roots`. With several disks, name them all:
`["/mnt/raid1/meteors", "/mnt/usb2/nights"]`. Every path of a dataset is relative to one of them. A path is looked for
under each; if it exists under several, the check refuses it: write the whole path of the one you mean.

!!! note "A new server writes this file for you"
    While the catalog folder has no `catalog.toml`, the site shows one page only: it asks for **The code of this
    machine**, printed in the journal of the service, then for the title, the folders of the recordings and, if people
    sign in, the login of the first admin. **Set up the catalog** writes `catalog.toml`.
    [Install a Catalog server](../install-catalog.md) shows it step by step.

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
# says what is wrong, and where; writes nothing
./catalog.py check CATALOG
# reads the recordings; the site shows the result by itself
./catalog.py index CATALOG
```

`CATALOG` is the catalog folder. **The dataset is now online**, for everyone unless its file says otherwise
(`visibility`, [below](#a-dataset-all-its-keys)).

Run `index` again each time you add recordings or change a file by hand: the site reads
the new index without a restart.

| `check` says | What to do |
|---|---|
| `owner is now owners, a list` | the key was renamed: `owners = ["..."]` |
| `data_root is now data_roots, a list` | the key was renamed: `data_roots = ["..."]` |
| a path that exists under several data roots | write the whole path of the one you mean |
| `fingerprint not known yet` | nothing is wrong: it is needed only for a [version](versions.md) |

## 4. Complete it on the page

Open the page of the dataset, signed in as a validator or an admin: a pencil stands beside what you can change. The site
updates your file and keeps its comments. Without accounts, write the same things in the file
([all its keys](#a-dataset-all-its-keys)), then run `index`.

1. **Title and summary**: the pencils at the top of the page.
2. **The licence**, in **Identifiers**: the dialog *Licence of this dataset* explains each one (CC-BY-4.0, CC0-1.0,
   ODbL-1.0…), or takes *Another licence*.
3. **How to cite**, the **DOI** and the **owners**: their pencils.
4. **Instrument and context**: the panels *Sensor*, *Optics*, *Settings* and *Position* are fields. Change a value, or
   write a new key and click **Add**. **Preview** shows the panels as a visitor sees them; the button then reads
   **Edit**, and comes back to the fields. A latitude and a longitude in *Position* put the dataset on the map.
5. **Event** and **Campaign**, in the same section: *Event of this dataset* and *Campaign of this dataset* choose among those of the catalog, or *none*. To make a new one, write its file in `events/` or `campaigns/`
   ([below](#a-campaign-an-event)), then run `./catalog.py index CATALOG`.

**The thumbnail.** The site picks the first labelled meteor, with its whole trail; without any, the middle frame of the
first session. To choose it yourself:

1. On the page of the dataset, under **Thumbnail**, click **Choose it in the viewer**, and go to a fine meteor.
2. In the panel **Thumbnail of the dataset**, click **Here** beside *From* on its first frame and beside *To* on its last
   (++shift+bracket-left++ and ++shift+bracket-right++ do the same).
3. **Draw** a crop on the image (4:3), or keep **Whole**.
4. Choose a look: **Max** (every pixel at its brightest), **Trail** (the sky stays dark, the trail stands out) or
   **Time colours** (blue first, red last: it shows the direction).
5. **Preview**, then **Use as thumbnail**. **Back to the default**, on the page of the dataset, forgets the choice.

To let publications cite the dataset for good, [declare a version](versions.md).

## Reference

### The catalog folder

Everything the site knows and writes is here, apart from the recordings.

| You write | What |
|---|---|
| `catalog.toml` | the site: its title, where the data are, the accounts |
| `datasets/<id>.toml` | one per dataset |
| `campaigns/<id>.toml` | optional: who observed, where and when |
| `events/<id>.toml` | optional: what was observed (a shower and its year, a fireball) |

| The site writes | What |
|---|---|
| `settings.toml`, `roles.toml` | the limits of the site, who is validator or admin: changed from the administration pages |
| `people.json` | the name each account chose for its labels |
| `thumbnails/`, `proposals/`, `requests/` | the thumbnails chosen, the labels proposed, the detections asked |
| `runs/` | the results of the detections run again (written by [the runner](runner.md)) |
| `removed/` | the descriptions of the datasets taken off the site, to put them back |
| `logs/` | [who changed what, what was downloaded](../catalog-logs.md) |
| `cache/` | made by the commands and the site: the index, the fingerprints, the counts of the day |

!!! warning "Deleting `cache/` costs a long computation"
    Nothing is lost for good, but the fingerprints go with it, and without them the site no longer recognises the versions.
    Stop the site, delete the folder, run `./catalog.py fingerprint CATALOG` (long: it reads every recording again), then
    `./catalog.py index CATALOG`, and start the site.

An id is made of lower-case letters, digits and `-`, 64 characters at most, and starts with a letter or a digit. To
rename a dataset, rename its file and add the old name to `former_ids`: the old address goes on working. A key that is
not known is an error, so that a typing mistake cannot silently drop a licence.

`catalog.toml` takes two more keys: `cache` (another place for the cache folder, never inside the data) and
`publish_annotators = true` (show who made each label; the [setting](administration.md#settings) of the same name
replaces it).

### A dataset, all its keys

`datasets/gem26-b12.toml`
```toml
title = "Geminids 2026, ground, Basler acA1920-40um, 12 mm"
summary = "Two nights at the maximum."
format = "meteorlink-segments"       # meteorlink-segments, rms-ff or video
path = "station-b/2026-12"
event = "geminids-2026"              # optional: events/geminids-2026.toml
campaign = "geminids-2026-ground"    # optional: campaigns/<the same>.toml
platform = "ground"                  # ground | aircraft | balloon | satellite
license = "CC-BY-4.0"
doi = "10.xxxx/xxxxx"
cite = "How to cite this dataset."
owners = ["Jane Doe", "John Smith"]  # who answers for these recordings
visibility = "public"                # or a list of groups: see below
former_ids = ["geminids-2026-ground-basler-12mm"]   # optional

[sensor]                             # sensor, optics, settings, position:
model = "Basler acA1920-40um"        # any key you like, shown as written
[optics]
focal_mm = 12
[position]                           # latitude and longitude (degrees, WGS84)
latitude = 43.5                      # put the dataset on the map
longitude = 0.0                      # (invented values)

[[sessions]]                         # one recording: a night, a flight
id = "12"
path = "2026-12-12/East"             # relative to the path of the dataset
title = "Night of 12 December"       # optional
[[sessions]]
id = "13"
path = "2026-12-13/East"

[[versions]]                         # optional: see Versions
version = 1
date = 2026-12-20
note = "First release: the two nights."
sessions = { "12" = "sha256:0141…", "13" = "sha256:77e0…" }
```

- `visibility`: `"public"` (the default), or a list of groups of the directory. The dataset then exists only for the
  accounts of these groups and for the admins ([Roles](roles.md)).
- A session id cannot be `v1`, `v2`…: those are the addresses of the versions.
- The path of a session of a night of Campaign is the folder of the camera: `"2026-12-12/East"`.

### A campaign, an event

`campaigns/geminids-2026-ground.toml`
```toml
title = "Geminids 2026, ground campaign"
summary = "The field machine and its Basler cameras, under a new Moon."
start = 2026-12-11
end = 2026-12-15
place = "Somewhere dark"
latitude = 45.0                      # optional, both or neither: the campaign
longitude = 5.0                      # on the map (WGS84; invented values)
team = ["A", "B"]
publications = ["..."]
```

`events/geminids-2026.toml`
```toml
title = "Geminids 2026"
summary = "The shower of December, at its maximum on the 14th."
start = 2026-12-04
end = 2026-12-17
kind = "shower"                      # free text, shown beside the word Event
```

Only `title` is required in both.

### The map

Without anything, the places are shown on the coasts of the world, under a grid: enough to see where they are. For a
real map, give a provider of tiles in `catalog.toml`, and follow its terms:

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
| `check CATALOG` | reads the descriptions, says what is wrong and which version is served; writes nothing |
| `index CATALOG` | reads the recordings, updates the site |
| `fingerprint CATALOG` | prepares a [version](versions.md); long, can be stopped and started again (`--jobs N`: processes) |
| `serve CATALOG` | the site, on `http://127.0.0.1:8080/` (`--port`, `--bind` to change; `-v`: a line per request) |
| `run-requests CATALOG --fmdt FMDT` | the program that [runs the detection again](runner.md) |

Next: [declare a version](versions.md), so that publications can cite the dataset.
