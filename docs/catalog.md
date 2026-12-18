# MeteorLink Catalog

A site to browse, replay and (later) download recorded datasets. It only reads: there is no route that writes, a
request never carries a path, and the data folders can be mounted read-only. The design, the decisions and what
is still to do are in the design document of the project; this page says how to run what exists.

## The catalog folder

Apart from the data. This is what an administrator edits; the data are never touched.

```
catalog.toml            title, where the data are, where the cache goes
datasets/<id>.toml      one per dataset: one camera, one format, one licence, one DOI
events/<id>.toml        optional: what was observed (a shower and its year, a cluster, a fireball)
campaigns/<id>.toml     optional: who observed and how
cache/                  made by the commands; can be deleted, `index` makes it again
thumbnails/<id>.json    written by the site: the thumbnail an admin chose for a dataset (delete it: the default again)
```

The id of an object is the name of its file: lower-case letters, digits and `-`. It is its address on the site.
For a dataset, choose a short readable name, such as `gem26-b12`: it is what a publication cites
(`https://SITE/d/gem26-b12`). It can be changed later: rename the file and keep the old name in `former_ids`; the old
address then leads to the new one for good. An id is never given to two datasets, even after a renaming: `check`
refuses it.

`catalog.toml`
```toml
title = "Meteor datasets"
summary = "One line shown above the list."
data_root = "/mnt/raid1/meteors"     # every path below is relative to it and cannot leave it
cache = "cache"                      # optional; never inside data_root
publish_annotators = false           # optional: show who made each label
```

`datasets/gem26-b12.toml`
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
former_ids = ["geminids-2026-ground-basler-12mm"]   # optional: its former names, which lead to it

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

[[versions]]                         # optional, declared by hand: see below
version = 1
date = 2026-12-20
note = "First release: the two nights."
sessions = { "12" = "sha256:0141…", "13" = "sha256:77e0…" }
```

A key that is not known is an error, so that a typing mistake cannot silently drop a licence or a visibility.
A session id cannot be `v1`, `v2`…: those are the addresses of the versions.

## Fingerprints and versions

The **fingerprint** of a session is a SHA-256 of its frames as the camera gave them (decoded: the same for a raw
`.bin` and for its lossless `.binz`) and of the time of each frame. It does not change as long as the recordings do
not change, whatever is done to the files (compressed, copied, moved). The fingerprint of a dataset, or of a
version, combines those of its sessions, sorted: a session added, removed or changed gives another one.

    session  = sha256("meteorlink-fingerprint 1\n<width> <height> <pixel format> <frames>\n"
                      + for each segment, in order: hex(sha256(for each frame: int64 LE of round(utc * 1e6) + its bytes)) + "\n")
    set      = sha256(the session fingerprints, sorted, one per line + "\n")

Computing them reads everything once (about an hour per night on 8 cores). `catalog.py fingerprint` does it and keeps
the result per segment in `cache/fingerprints.json`, with the size and date of each file: a segment that did not
change is not read again. It can be stopped and started again; it never writes in the data.

A **version** is declared by hand, in the description, when the recordings are ready to be cited: its number, its
date, a note, and the fingerprint of each of its sessions. `catalog.py check` says where each dataset stands: the
recordings served are version N, or they changed since the last one, and then it gives the `[[versions]]` block to
paste to declare the next one. A version stays in the description for good, even when its recordings are no longer
served: its page says what changed since.

## Commands

```bash
./catalog.py check  CATALOG     # reads the descriptions, says what is wrong and where each version stands; writes nothing
./catalog.py fingerprint CATALOG [--jobs N]   # computes the fingerprints (long), writes CATALOG/cache/fingerprints.json
./catalog.py index  CATALOG     # opens every session (read-only), writes CATALOG/cache/index.json
./catalog.py serve  CATALOG     # http://127.0.0.1:8080/ ; --bind and --port to change
./catalog.py serve  CATALOG --dev-roles   # development: the header of the page chooses Visitor or Admin
```

Run `index` again when data are added or a description changes: the running site takes the new index by itself.
The site listens on this machine only by default: it is meant to sit behind a front server that carries HTTPS.
To try it on the field machine next to MeteorLink Campaign: `./catalog.py serve CATALOG --bind 0.0.0.0`, then
`http://NAME.local:8080/` from its Wi-Fi (Campaign keeps port 80 and 8765). Port 443 stays for the HTTPS of the
real site, which will ask for LDAP passwords.

## Timelines

The home page shows the datasets in time, over whole years: a campaign is a band of its colour, from its `start` to
its `end` stretched to its recordings (the same period on its page), holding its datasets; a dataset of no campaign stands alone, in
orange; the events (showers) are shaded behind, from their `start` to their `end`. The pointer or the focus on one of
them shows a bubble (the thumbnail and the figures of a dataset; the place, the team and the datasets of a campaign;
the dates of an event); a click opens the page of the dataset or of the campaign, a click on an event shows its
datasets in the list. On a touch screen, a first touch shows the bubble (never over the item) and a second one opens.
The `start` and `end` of an event or a campaign are dates (`2026-12-13`, without quotes): `check` refuses others. The filters of the
list fade what they leave out. Zoom with the buttons or ⌘/Ctrl + wheel, from the whole period to the hours of a night.

The page of a campaign has its own timeline: one line per dataset, its nights on it, a click opening the viewer of
that night. A campaign is shown only if one of its datasets is public.

## Thumbnails

The card and the page of a dataset show its thumbnail, by order of preference:

1. **the one an admin chose**, in the viewer of a session (panel *Thumbnail*): a stretch of frames (*From* and *To*:
   the frame shown, or the keys `[` and `]`), a crop drawn on the image (4:3), and a composite image of these frames:
   - *Max*: every pixel at its brightest over the frames, the classic stack (the trail and the stars);
   - *Trail*: the sky (median of frames around the stretch) with what got brighter on top: the trail stands out,
     the sky is not veiled by the noise of the stack;
   - *Time colours*: as *Trail*, the colour telling when each pixel was at its brightest (blue first, red last): the
     direction and the speed of the meteor.

   All of them remove the hot pixels (found in the median sky, where a meteor never is), reduce the image by
   averaging (a thin trail by its maximum, so that it is not lost) and stretch it softly (asinh) from a black level
   of the image itself. *Preview* shows it, *Use as thumbnail* keeps it in `CATALOG/thumbnails/<id>.json`;
2. else **the first meteor labelled** in the ground truth of the dataset: its frames and three more on each side,
   cropped around its trail, in *Trail*;
3. else the middle frame of the first session.

Composite images need numpy (`requirements.txt`). Without it the site works, every thumbnail being the middle frame.
A composite reads at most 1500 frames (one minute at 25 fps); a thumbnail is made once and kept until the recordings
or the choice change (the default one also until a new index: the labels may have changed).

**Roles.** Choosing is for an admin. Until the LDAP login exists, `serve --dev-roles` lets the header of the page
say *Visitor* or *Admin*: anyone may then be admin, for development only, never on an open site (the server says
so when it starts). Without `--dev-roles`, no route of an admin exists.

## What is served

| address | what |
|---|---|
| `/` | the page (`static/catalog.html`, `static/catalog/`): the timeline and the list of the datasets |
| `/c/<campaign>` | the page of a campaign: its description, its nights dataset by dataset, its datasets |
| `/d/<dataset>` | the page of a dataset: the address to cite. A former id leads to the present one (301) |
| `/d/<dataset>/v<n>` | one of its versions: date, note, fingerprints, what changed since |
| `/d/<dataset>/<session>?g=<frame>` | the viewer of a session |
| `/h/<fingerprint>` | leads (302) to what has this fingerprint: a session, a dataset, a version; 12 hex characters at least |
| `/api/catalog` | the public datasets, their events and campaigns |
| `/api/dataset?id=` | one dataset: description, sessions, how to read its files |
| `/api/campaign?id=` | one campaign: description, its public datasets and the times of their sessions, their events |
| `/api/session?d=&s=` | one session: frames, recording bands, ground truth, FMDT detections |
| `/api/thumb.png?d=` | the thumbnail of a dataset (see *Thumbnails*), made once, checked again by the browser (`ETag`) |
| `/api/frame.png?d=&s=&g=` | one frame as a PNG (`gain`, `scale`, `black`, `white`, `auto`, `stretch`) |

Only `GET` and `HEAD`. A dataset that is not public is in none of these answers and its address answers 404.

With `--dev-roles`, for an admin (header `X-Catalog-Role: admin`, sent by the page) and nobody else:

| address | what |
|---|---|
| `/api/composite.png?d=&s=&a=&b=&m=` | the preview of a composite: frames `a` to `b`, mode `max`, `trail` or `time`, crop `x y w h` |
| `POST /api/thumbnail` | JSON `{"d", "session", "first", "last", "crop", "mode"}` keeps a choice; `{"d", "reset": true}` forgets it. JSON only, from the site itself |
| `/api/dataset?id=` | also gives the choice kept, as `thumbnail` |
The names of the annotators are sent only with `publish_annotators = true`.

## What protects the data and the site

- **Nothing is written in the data.** The readers open files for reading only and compute nothing into the nights;
  the tracks shown are those the recording left (`tracks.txt`, saved trajectories). The only folder written is the
  cache of the catalog (`index.json`) and the thumbnails chosen (`thumbnails/`), both refused inside the data.
- **A request names ids, never a path.** The ids are looked up in the index. A session whose folder was replaced by
  a link since the index was built is not served; a session holding a link that leads out of its folder is refused
  by `index`. One folder belongs to one session.
- **What is not public does not exist** for a visitor: no list, no address, no error tells it apart from nothing.
- **Bounded work**: four frames decoded and two sessions read at a time, the answer of a session is made once and
  kept, the caches are bounded. An image is kept by the browser only (ten minutes).

What the Python server does not do, and **the front server must**: HTTPS, a limit of connections and of requests
per address, a time limit to receive a request (a slow client otherwise keeps a thread), buffering of the
requests. Without a front server, listen on this machine only (the default).

Known limits, to settle before the site is opened: the free text of a label (`note`) is published as written;
`groundtruth.STORES` keeps one small object per session visited; the first visit of a session reads the `.csv` of
every segment of the night (seconds on a NAS) while the other first visits wait.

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

`python3 dev/test_catalog.py` (in the virtual environment of the README, for the composite images) builds a small catalog, indexes and serves it, and checks the descriptions, what
the site shows, what it refuses, and that the data folder is byte-identical (names, sizes, dates, contents) after
the index and a walk through every address, with the data made read-only for the walk.
