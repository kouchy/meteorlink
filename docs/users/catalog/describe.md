# Describe the datasets

What an administrator writes so that recordings become datasets on the site: the catalog folder, the versions that make them citable, and the commands that check and index them. The data themselves are never touched.

## The catalog folder

Apart from the data. This is what an administrator edits; the data are never touched.

```
catalog.toml            title, where the data are, where the cache goes
datasets/<id>.toml      one per dataset: one camera, one format, one licence, one DOI
events/<id>.toml        optional: what was observed (a shower and its year, a cluster, a fireball)
campaigns/<id>.toml     optional: who observed and how
cache/                  made by the commands; can be deleted, `index` makes it again
settings.yaml           the limits of the site (downloads, proposals): changed on /admin/settings or by hand (see Settings)
roles.yaml              the roles of the logins and the groups (see Accounts): changed on /admin/roles or by hand
thumbnails/<id>.json    written by the site: the thumbnail an admin chose for a dataset (delete it: the default again)
requests/r<time>-<x>.json  written by the site: a request of computation of a validator (see Administration)
runs/<request id>/      written by the runner: what FMDT found again (see The runner of the requests)
proposals/              written by the site: the labels the visitors propose (see Proposals of labels)
cache/quota.json        written by the site: what each place downloaded and proposed today (keyed hashes, no address)
logs/audit.jsonl        written by the site: every action of an admin, appended only
logs/downloads.jsonl    written by the site: every download (what, how many bytes; no address, no name)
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
url = "https://meteors.example.org"  # optional: the public address of the site, for the links of the manifests
publish_annotators = false           # optional: show who made each label

[map]                                # optional: the tiles of the map of the places (without it: a grid of latitudes and longitudes)
tiles = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"   # https, {z} {x} {y}: follow the terms of the provider
attribution = "© OpenStreetMap contributors"               # shown on the map, as the provider asks
max_zoom = 19                        # optional
```

The origin of the tiles is the only address besides the site that the pages may load images from (the
Content-Security-Policy is made from it). Without `[map]` the pages load nothing from anywhere else.

`datasets/gem26-b12.toml`
```toml
title = "Geminids 2026, ground, Basler acA1920-40um, 12 mm"
summary = "Two nights at the maximum."
format = "meteorlink-segments"       # the reader (meteorlink/review/formats): meteorlink-segments, rms-ff or video
path = "station-b/2026-12"
event = "geminids-2026"              # optional: events/geminids-2026.toml
campaign = "geminids-2026-ground"    # optional: campaigns/geminids-2026-ground.toml
platform = "ground"                  # ground | aircraft | balloon | satellite
license = "CC-BY-4.0"
doi = "10.xxxx/xxxxx"
cite = "How to cite this dataset."
owner = "Who to ask."
visibility = "public"                # "public" (default) or a list of groups of the LDAP: then it exists only for their accounts and the admins
former_ids = ["geminids-2026-ground-basler-12mm"]   # optional: its former names, which lead to it

[sensor]                             # sensor, optics, settings, position: free tables, shown as written. On the
                                     # page of the dataset a validator fills them: the usual keys of each table are
                                     # offered first (admin.TABLE_KEYS: unit, example), any other may be added;
                                     # "Preview" beside the heading shows them as a visitor sees them.
                                     # The licence (license = "CC-BY-4.0") is chosen among the usual ones of open
                                     # data, each explained (main.js LICENCES), or written; a visitor reads what it allows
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
paste to declare the next one. An admin may also declare it from the page of the dataset (*Declare a version*, role
`version`): the same block, dated today (UTC), with a note, added at the end of `datasets/<id>.toml` (the rest of the
file as written; the file read back must be the old one with this version only, else nothing is written), refused
while a fingerprint is not known, when the recordings already are a version, or when they changed since the page
was shown; in the audit log (`POST /api/admin/version`). A version stays in the description for good, even when its
recordings are no longer served: its page says what changed since.

## Commands

```bash
./catalog.py check  CATALOG     # reads the descriptions, says what is wrong and where each version stands; writes nothing
./catalog.py fingerprint CATALOG [--jobs N]   # computes the fingerprints (long), writes CATALOG/cache/fingerprints.json
./catalog.py index  CATALOG     # opens every session (read-only), writes CATALOG/cache/index.json
./catalog.py serve  CATALOG     # http://127.0.0.1:8080/ ; --bind and --port to change
./catalog.py serve  CATALOG --dev-roles   # development: the header of the page chooses the role (visitor, annotator, validator, admin)
./catalog.py run-requests CATALOG --fmdt /path/to/fmdt-detect-opt-no-fail [--once]   # the runner of the requests
```

Run `index` again when data are added or a description changes: the running site takes the new index by itself.
The site listens on this machine only by default: it is meant to sit behind a front server that carries HTTPS.
To try it on the field machine next to MeteorLink Campaign: `./catalog.py serve CATALOG --bind 0.0.0.0`, then
`http://NAME.local:8080/` from its Wi-Fi (Campaign keeps port 80 and 8765); not with `--dev-roles`, which answers
this machine only. Port 443 stays for the HTTPS of the real site, where the accounts log in.
