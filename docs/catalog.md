# MeteorLink Catalog

A site to browse, replay and download recorded datasets. It never writes in the data: what the site writes (the
labels proposed, the descriptions, the thumbnails, the settings, the videos made on request) goes in the catalog
folder or its cache, a request never carries a path, and the data folders can be mounted read-only. This page says
how to run it.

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
requests/r<time>-<x>.json  written by the site: a request of computation of the team (see Administration)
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
path = "2026_12_12_geminids/ground/basler_1920_12mm"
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
                                     # page of the dataset the team fills them: the usual keys of each table are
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

**The map of the places** (`static/catalog/map.js`), on the home page and on the page of a campaign or an event:
the campaigns that say where they were, and the datasets whose `[position]` says it (on the home page, those whose
campaign has no coordinates; on the page of a campaign, its datasets: the stations of a triangulation). Places
closer than a few pixels at the zoom shown are one pin, which lists them. Dragged with the mouse or a finger, zoomed
with its buttons, Ctrl / ⌘ + wheel or + and − (the wheel alone scrolls the page). With the tiles of `[map]` it is a
map; without, a grid of latitudes and longitudes in the same projection (Mercator). *Places* frames the map on the
places, *World* shows the whole world, *3D* the Earth as a globe (WebGL, drawn by the page: `globe.js`), turned with
the mouse, the places on the side seen; the choice is kept for the next pages. The bar under the map sets its
height (dragged, or ↑ / ↓; a double-click: its usual height), kept for each map. On the home page the map shows the places of the period
the timeline above shows (zoomed or scrolled; *All*: every place), and says how many of them it shows. When none
is in that period it says so on the map. A click on a dataset or a campaign of the timeline opens its bubble and
keeps it, with its links: its page, its campaign, and *Show on the map*, which centres the map on its place (that of
its campaign when the dataset has none of its own) and marks it a while. Escape or a click elsewhere closes it. Without tiles, the land under the grid
and on the globe is Natural Earth 1:110m (public domain, `static/catalog/world.js`, made by `dev/world_map.py`).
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
./catalog.py serve  CATALOG --dev-roles   # development: the header of the page chooses Visitor or Admin
./catalog.py run-requests CATALOG --fmdt /path/to/fmdt-detect-opt-no-fail [--once]   # the runner of the requests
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

## The viewer of a session

The viewer is the one of MeteorLink Campaign (Camera / Replay): the same image and its settings, the same timeline,
the same list of objects and statistics, the same ground truth panel, the same keys (`?` lists them). The files are
shared, not copied: `static/app/base/` and `static/app/replay/` serve both pages, the markup of the viewer is in
`static/app/replay/markup.js`, and `static/catalog/viewer.js` mounts it in the Catalog. What differs:

- the source is named by ids, `{kind: 'catalog', d, s}`, and the server finds the folder: the viewer asks
  `/api/replay/info`, `/api/replay/frame.png`, `/api/replay/progress` and `/api/gt` with `d=` and `s=` where
  MeteorLink Campaign sends `folder=`;
- the ground truth is **read only**: no button that changes it, no key, no drag of a label; a click selects. Its panel
  shows what the label is, where it starts and ends, and which FMDT tracks are the same object;
- the address follows the frame shown (`?g=`), so that a publication can cite it;
- *Labels: Published | Mine*: with *Mine* the visitor labels the session with every tool of MeteorLink Campaign, and
  the labels stay in the browser (`static/catalog/layer.js`, IndexedDB, answering the requests of the ground truth
  through the hook `gtApi`). **Export** writes them as a `meteorlink-catalog-labels` file, with the time of each
  first and last frame. Sent to the team, this file is what MeteorLink Campaign takes as a **proposal** (Camera /
  Replay, *Proposal…*): compared with the ground truth of the night, every object accepted or refused by an operator,
  never written by itself. Where admins exist (roles), **Propose…** sends them to the team under a name or pseudonym
  the visitor types (kept in their browser for the next time): see *Proposals of labels* below;
- *Tracks* (an admin, when the session has runs of the runner): the tracks drawn, listed and paired with the labels
  are those of a run instead of the night's, to see what other settings of FMDT find. FMDT's frames are the
  session's, so a run needs no index; only the begin and end of each track are known (`tracks.txt`), and a run whose
  tracks changed since it ended (sha256 of `run.json`), or of a session whose frames changed since, is not shown. A
  label made from a track of a run says so (`origin.kind` `catalog-run`). The legend of the timeline names the run;
- two hooks of `static/app/base/hooks.js` let a page draw over the image and the timeline (`imageOver`,
  `timelineOver`): in the Catalog the crop and the frames of the thumbnail being chosen, in MeteorLink Campaign the
  objects of a proposal. Two more are the Catalog's: `headers` (the role the page says, on every request of the
  viewer) and `infoQuery` (the run whose tracks are shown).

`dev/check_page.py` checks the modules of both pages: a hook that only the Catalog gives, an export that only it
imports, are known to it (`static/catalog/viewer.js`).

## Downloads

A night weighs terabytes: nothing makes it into an archive on demand. The *Download* menu of the viewer offers:

- **an extract**: the frames of the object selected with a second on each side (or two seconds around the frame
  shown, or the range typed), at most 2 GB of frames (`downloads.extract_max_gb` of the settings). It is a ZIP holding a session
  folder that `formats.open_session` reads like the original: the segments, raw (`.bin`) or compressed without loss
  (`.binz`), their times (`.csv`), a `session_*.json` with the image size and format only (frames recorded with two
  settings of the camera, across a restart of the acquisition, are extracted apart), the labels of these frames
  (`labels.json`, frames counted from the first frame of the extract, negative when a label starts before it), a
  `README.txt` (licence, citation, how to read) and `SHA256SUMS`. Its weight is asked first (`&check=1`), and the
  server refuses (413) what is too heavy. Two extracts are made at a time and four made or being sent, one per address
  at a time and twenty per address in ten minutes (`downloads.extracts_per_10min`). An extract waits in `cache/tmp/` (never in the data, nor in a
  `/tmp` held in memory) until it is sent;
- **an extract as a FITS cube**, for the tools of astronomy (astropy, ds9): `frames.fits` (width × height × frames,
  16-bit integers, the values MeteorLink reads, rows counted upwards as FITS does; `DATE-OBS`, `EXPTIME`, the pixel
  format and the frame rate in its header), `frames.csv` (the UTC time of every frame: they are not evenly spaced
  when the camera lost some), the labels, a README and the sums. Same limits; 16 bits a pixel weigh more than the
  12 of the camera;
- **an extract for RMS** (the Global Meteor Network): FF files of 256 frames (the last one
  fewer), each the four 8-bit images RMS makes (the largest value of each pixel, the frame where it came, the mean
  and the standard deviation of the others), of the 8-bit frames FMDT got during the night (the black level and the
  shift of the acquisition: `runner.frame8`, the same as the runner of requests); an FTPdetectinfo of the meteors of
  the published ground truth (one per FF file they cross, their points along the line from the first to the last,
  uncalibrated); the times, the labels, a README and the sums. The tools of RMS open it as it is, and so does the
  reader `rms-ff` (`dev/test_catalog.py` reads it back). The station code of the names comes from the id of the
  dataset (not an RMS station). Needs numpy on the server (`meteorlink/review/formats/rms_write.py`, shared);
- **a video** (MP4, H.264 when ffmpeg has it, else MPEG-4), when the server has `ffmpeg` (a program apart, on the
  PATH; without it the menu offers none): the same frames as the viewer shows them, 8 bits with the gain, the curve
  and the automatic levels of *Image* (taken once, on the middle frame, so that the sky does not flicker), the whole
  image (reduced as little as needed to fit 1920×1200 pixels) or the part around the object selected (4:3, with a
  margin, 320 pixels wide at least), at the
  speed of the night or slowed ×½, ×¼. At most a minute of frames. Its metadata say which frames, the UTC time of the
  first, the address of the viewer at that frame and the licence. To look at and to show, not to measure: the data
  are the extracts (`meteorlink/review/video.py` on the server, `app/replay/video.js` in the page: shared by both
  applications, MeteorLink Campaign offers it from its ground truth bar).
  **Drawn over the frames**, as the visitor chooses (`ov=gt,fmdt,time`, `review/overlay.py`, needs numpy): the labels
  (a box, G1..., the way it went, in the colour of its class), the meteors FMDT detected (T12..., orange), the UTC
  time of each frame. **Made in a queue** (`catalog/videojobs.py`): transcoding costs, so the server makes
  `videos.workers` at a time and keeps `videos.queue_max` waiting; the menu says whether it starts at once or how
  many wait, then follows the video (its place, how far it went) and downloads it when made (`POST /api/video/job`,
  `GET /api/video/job?id=`, `GET /api/video/file?id=`, `POST /api/video/job/cancel`). One address may have
  `videos.per_visitor` asked and not downloaded (an account `videos.per_account`), and ask `videos.visitor_daily` a
  day (`videos.account_daily`); a video made waits an hour in `cache/videos/`, then goes;
- **the whole session**, file by file, for a download tool that resumes: a manifest of their addresses
  (`/f/<dataset>/<session>/<file>`, byte ranges served), and the command
  `wget -x -nH --cut-dirs=1 -c -i "<site>/api/manifest?d=<dataset>&s=<session>"` which puts them in
  `<dataset>/<session>/`, with one `session_*.json` per start of the acquisition. The page of a dataset gives the
  manifest of all its sessions. The command is all one needs: wget reads the manifest itself (`-i URL`); the
  manifest is there for the other tools (a download manager, a script), as a list of addresses or as JSON with the
  size of each file. Without wget (Windows), curl does the same: `fmt=curl` is a config of curl (an url and its
  output per file, folders made, resumed), and the page gives `curl.exe -s "<manifest>&fmt=curl" | curl.exe -K -`
  (curl.exe: part of Windows 10 and 11; in PowerShell 5 "curl" is another command), or `curl` on macOS and Linux;
- **the small files**: FMDT detections (CSV), the published ground truth (JSON), the fmdt-check file.

**A day's downloads.** Without an account, one place (an IPv4 address, an IPv6 /56) takes at most
`downloads.visitor_daily_gb` a day (20 GB by default; 0: no limit), counted in what was sent (extracts, videos and
files); an account takes `downloads.account_daily_gb` (0 by default: no limit). The day is the UTC day. What is left
is shown in the *Download* menu of the viewer and the panel of a dataset (`/api/quota`); an extract heavier than
what is left is refused before it is made (`check=1` says it), and a request beyond it is refused (429) with
`Retry-After` until 00:00 UTC. What a download needs is held when it starts and what it did not send is given back
at its end, so that downloads at the same time cannot go beyond the limit together. The counts are in `cache/quota.json`: per place, a hash keyed by `proposals/.key`, never
the address, 20 000 places a day at most, nothing kept from the days before.

A refusal because the site is busy (503) or because of the limits (429) says when to try again (`Retry-After`). A
download still slower than 32 KB/s on average after five minutes is cut: it held a place others wait for (`wget -c`
resumes a file; an extract is asked again).

Every download is written in `CATALOG/logs/downloads.jsonl` (what, which frames or file, how many bytes; no address,
no name of a visitor): what is used.

## Accounts

The catalog never sees a password. The front server that carries HTTPS signs the team in against
the LDAP of the laboratory and passes the login in a header it sets itself, after removing any header of that name the
visitor sent; the catalog listens on this machine only and takes that header only from a connection of this machine.
`meteorlink/catalog/accounts.py` does the rest, from the table `[accounts]` of `catalog.toml` (which the site never
writes):

```toml
[accounts]
header = "X-Remote-User"                        # the header the front server sets
ldap = "ldap://ldap.example.org"                # the groups of a login: posixGroup entries with memberUid = the login
groups_base = "ou=Groups,dc=example,dc=org"     # (the directory gives no memberOf; an anonymous search is enough)
rescue_admin = "jdoe"                           # always an admin, whatever roles.yaml says: nobody is ever locked out
proxy_secret_file = "proxy.secret"              # a secret (16+ characters, chmod 600) the front server sends in X-Catalog-Proxy
ldap_ca = "/etc/ssl/certs/lab-ca.pem"           # with ldaps://: the directory is checked (else its answers are not authenticated)
login_url = "/login"                            # where the front server signs in and out (links in the header of the page)
logout_url = "/logout"
users_base = "ou=Users,dc=example,dc=org"       # optional: the names of the members (posixAccount uid=<login>, cn or displayName)
```

**The name of an account.** The LDAP gives a login, not the name a person wants to be known by: an account gives
itself its first and last name, or a pseudonym, in the menu of its account (the header). It is the name written with
the labels it proposes that the team accepts ("(proposed by NAME)"), else its login, and the box of a proposal says
so and offers to give one before sending. Kept in `people.json` of the catalog folder (`people.dev.json` with
`--dev-roles`); each change in the audit log (`POST /api/me/name`). A name is compared as written (NFKC, invisible
characters out, spaces and case aside): it may not be the login, the chosen name or the name in the directory of
someone else of the team, nor may a visitor propose under one (the members of the groups are read once at start, in
the background). Its parentheses close, one level: it is written as "(proposed by NAME)", and a credit is always
found to be masked, even an older one with parentheses that do not close.

*Administration > Accounts and roles* also lists **who is in the groups** of the roles (those of `roles.yaml` and the
three `meteorlink_*`), with their names when `users_base` is given and the role each one gets; read from the
directory at most every ten minutes (*Read again*: now).

**A simulated directory for the demonstration.** With `serve --dev-roles`, `directory.dev.yaml` in the catalog folder
is loaded into an LDAP directory in memory (ldap3, the structure of the laboratory's) and searched by the very
functions that will search the real one. The menu of the role then also offers its accounts: signed in as one of
them (header `X-Catalog-Login`, said by the page), the role comes from `roles.dev.yaml` and the groups of the account,
as on the real site; the audit log names the login. Without the file, the menu offers the roles only.

```yaml
# directory.dev.yaml
users:                               # login: name
  jdoe: Jane Doe
  asmith: Alice Smith
groups:                              # cn: [logins]
  meteorlink_admin: [jdoe]
  meteorlink_annotator: [asmith]
```

`roles.yaml`, in the catalog folder, gives the roles to logins and to groups (comments allowed); a login takes the
highest of its own and of its groups (an account in several groups takes the one with the most rights), and one in
none is a reader, as a visitor. The groups made for it in the LDAP are `meteorlink_annotator`,
`meteorlink_validator` and `meteorlink_admin`; *Administration > Accounts and roles* adds them in one click, and
changes the file there (the file before kept as `roles.yaml.bak`, comments kept):

```yaml
roles:
  admin:     {users: [jdoe], groups: [meteorlink_admin]}        # the settings of the site, the roles, the downloads, the audit log
  validator: {groups: [meteorlink_validator]}                   # descriptions, thumbnails, proposals, FMDT again on a session
  annotator: {groups: [meteorlink_annotator]}                   # proposes labels under the login, with the limits of an account
```

| may | visitor | annotator | validator | admin |
|---|---|---|---|---|
| read, download within the limits of an address, propose labels with a name | ✓ | ✓ | ✓ | ✓ |
| propose under the login, with the limits of an account | | ✓ | ✓ | ✓ |
| edit the descriptions (on the pages), choose thumbnails, decide proposals, run FMDT again | | | ✓ | ✓ |
| the settings of the site, the roles, the downloads, the audit log | | | | ✓ |
| declare a version of a dataset (its recordings as they are, to be cited) | | | | ✓ |

Each role has a colour; what a role adds to a page is drawn with a line of that colour and a badge with its name, so
that the team sees what a visitor does not.

The file is read again when it changes; one that cannot be used is never taken (the last good one stays, its error is
shown to the admins on `/admin`, *Accounts*). The groups of a login are kept 10 minutes; when the directory does not
answer, the login has its own roles only, and the admins see why. `ldap3` and `ruamel.yaml` read the directory and the
roles (`python3-ldap3`, `python3-ruamel.yaml` on Ubuntu; requirements.txt): without them every account is a reader,
the rescue admin excepted, and the server says so when it starts. `--dev-roles` and `[accounts]` never go together.
The audit log names the login that acted.

**What an account sees.** A dataset whose `visibility` is a list of groups exists for the accounts of one of these
groups and for the admins, and for nobody else: not in the lists, the timeline, the search, its files, its frames,
nor by its fingerprint (`/h/`) or a guessed address (404). The rule is one function (`web._visible`), and every
request goes through the view of the catalog it may see (`Handler.cat()`). With `--dev-roles` (anyone may say admin)
only the public datasets exist.

**Trust.** The login is taken from a connection of this machine only, and, with `proxy_secret_file`, only when the
front server sends that secret in `X-Catalog-Proxy`. Without it any process or account of the machine, and any
visitor if the front server passes their own header on (nginx does by default), could say any login: the server
refuses to start with `[accounts]` and no `proxy_secret_file`, unless `no_proxy_secret = "any process of this machine
may say any login"` says it in words (a test machine). The groups are as trustworthy as the way to the directory: `ldap://` is not
encrypted; `ldaps://` with `ldap_ca` is checked. When the directory fails, nobody asks it again for a minute (the groups
known before are used, else none) and one search at a time is made for a login, so a slow directory never holds every
request; a login whose own role is already the highest is never looked up. Group names are compared without case, as
LDAP does; logins as written: make the front server give the `uid` of the entry, not what the user typed.

**The front server** (tried by the review on Apache 2.4 with these modules, not yet on the server of the laboratory):
the session must be known on every path (the role is asked by `/api/...`), and a POST comes from the address of the
site, so give `url` in `catalog.toml` (the Origin of the page is compared with it) or keep the Host
(`ProxyPreserveHost On`; nginx: `proxy_set_header Host $host`).

```apache
# mod_authnz_ldap, mod_auth_form, mod_session_cookie, mod_session_crypto, mod_headers, mod_proxy_http
ProxyPreserveHost On
RequestHeader unset X-Remote-User early
RequestHeader unset X-Catalog-Proxy early
RequestHeader set X-Remote-User "expr=%{REMOTE_USER}"
RequestHeader set X-Catalog-Proxy "the secret of proxy.secret"
RequestHeader set X-Real-IP "expr=%{REMOTE_ADDR}"   # SET, never passed on: the limits per address count on it
RequestHeader unset X-Forwarded-Proto early        # give url in catalog.toml instead
RequestHeader unset X-Catalog-Role early
RequestHeader unset X-Catalog-Login early
RequestReadTimeout header=10-20,MinRate=500 body=10,MinRate=500   # mod_reqtimeout: a slow body never holds the catalog
LimitRequestBody 8388608                            # a proposal of labels: 6 MB at most
# and MaxRequestWorkers (mpm) to bound the connections: the catalog makes a thread for each
<LocationMatch "^/(?!dologin|login)">
  AuthType form
  AuthName team
  AuthFormProvider ldap
  AuthLDAPURL "ldaps://ldap.example.org/ou=Users,dc=example,dc=org?uid"
  AuthLDAPRemoteUserAttribute uid           # the uid of the entry, whatever case was typed
  Session On
  SessionCookieName session path=/;Secure;HttpOnly;SameSite=Strict
  SessionCryptoPassphrase "a long secret"    # mandatory: else the cookie holds the password in clear
  SessionMaxAge 28800
  <If "%{HTTP_COOKIE} =~ /(^|;) *session=./"> Require valid-user </If>
  <Else> Require all granted </Else>         # a visitor without a session: public, no login
</LocationMatch>
# /login: the form of mod_auth_form (AuthFormLoginRequiredLocation, /dologin: its handler); /logout: SessionMaxAge -1
```

`RequestHeader set ... env=REMOTE_USER` does not work (REMOTE_USER is not in the environment there); `expr=` does.

## Administration

As much as possible is administered where a visitor looks, in the colour of the role (*Accounts*; in development
`serve --dev-roles`: the role is chosen in the header, the badge *demo* says it):

- **the page of a dataset**: a pencil by the title, the summary, the licence, the DOI, the citation and the owner; the
  event and the campaign chosen among those of the catalog; the keys of the sensor, the optics, the settings and the
  position added, changed or removed in their panels. Each change is written in `datasets/<id>.toml`, the rest of
  the file as written, comments included: the file read back must be the old one with that change only, else nothing
  is written (then edit it by hand). The index changes at once, as `catalog.py index` would make it. A version is
  declared there by an admin (see Fingerprints and versions); the sessions and the visibility are edited in the file;
- **the viewer**: the thumbnail of the dataset, and **FMDT on this session** (validator and admin): the four
  settings of FMDT checked against the bounds of MeteorLink Campaign (`review/fmdtparams.py`), and more of its
  options, numbers only, each within its bounds (`FMDT_MORE`: `--trk-angle`, `--mrp-s-min`, `--mrp-s-max`,
  `--trk-meteor-min`, `--knn-k`; empty: as during the night), and **FMDT_EXTRA**, any other option of FMDT, checked
  against the `--help` of the FMDT the runner will run (`review/fmdtparams.check_fmdt_extra`: letters, digits and
  `- _ . : , + =` only; refused: what reads or writes files (any option with *path* in its name, the videos), what
  changes which frames FMDT reads, `--log-trk-end` and `--log-hexa` (the live view reads the logs), the options that
  have a field). Filled with those of the last request of the session. Not there: the options of the acquisition
  (FMDT_SHIFT, FMDT_BLACK: the frames are those of the night). The panel says which FMDT will run (what the runner
  said of it: program, tag, commits since the tag, commit, sha256 of the program, when the runner last looked at the
  queue), and shows **the exact command** the runner will run, asked to the server as it is typed
  (`/api/admin/fmdt/preview`, built by `runner.command` as the runner builds it), or what is wrong. *Draw its tracks
  live* (checked by default for a session of an hour or less): FMDT then writes a log per frame, slower on a long
  session. The same form is on *Administration > Computations*, for any session. The request waits in `requests/`, fifty at most (the site refuses more, the runner looks at no
  more), for the runner (below): the site never runs a command. Both panels are placed like
  those of the viewer: under the timeline, or left or right of the image; panels stacked at one side are parted by
  bars to drag (the share of the height of the two panels around each bar; double-click: equal shares), kept by the
  browser;
- **FMDT running, for everyone**: while the runner runs FMDT on a session, its viewer shows it to every visitor
  (`/api/run/live`, read every 3 s): a green dot, how far it went, its settings and the meteors found so far; with
  live tracks, the meteors drawn on the timeline and on the image (dashed) as FMDT finds them. Nothing of who asked.

`/admin` has a tab per subject (`/admin/<tab>`): **Datasets** (a timeline to choose one, its description),
**Proposals** (below), **Computations** (the queue: the state of each request, waiting, running and how far, done
with its tracks and meteors, failed and why, the files of its run), and for an admin **Downloads** (what was taken
away, per dataset), **Settings** (below), **Accounts and roles** and **Audit log** (every action, who, when, what it
changed, written once the action is done; when the log cannot be written, the admin sees an error).

### Settings

`settings.yaml` in the catalog folder holds the limits an admin may change, on *Administration > Settings* or by
hand (comments kept; read again within 5 s when it changes). With `serve --dev-roles`, where anyone may say admin,
the site uses `settings.dev.yaml` and `roles.dev.yaml` instead: a demonstration never changes what a real site takes. A value that is not valid is not used: its default
holds, and the page says why. Without `ruamel.yaml` the defaults hold and the page cannot change them.

```yaml
downloads:
  visitor_daily_gb: 20       # what one place (address) may download a day without an account; 0: no limit
  account_daily_gb: 0        # the same for an account; 0: no limit
  extract_max_gb: 2          # the frames of one extract (or video) at most (10 at most: four are made at once, in the cache)
  extracts_per_10min: 20     # extracts per place in ten minutes
  files_per_10min: 600       # files of a session per place in ten minutes
videos:
  workers: 1                 # videos made at the same time (ffmpeg on two cores each, and the frames read)
  queue_max: 20              # videos waiting, all visitors together
  per_visitor: 1             # asked and not downloaded yet, per place without an account
  per_account: 3             # the same for an account
  visitor_daily: 10          # videos a place may ask a day (0: none)
  account_daily: 50          # the same for an account
  max_frames: 1500           # frames in one video (a minute at 25 fps)
proposals:
  visitor_daily: 10          # proposals a place may send a day without an account
  account_daily: 50          # the same for an account
  max_objects: 2000          # objects in one proposal, stars included (10000 at most)
  max_per_minute: 6          # objects other than stars per minute of the session, on average, beyond which a proposal is not plausible
  max_in_10s: 12             # objects other than stars that start within ten seconds, at most
  waiting_max: 300           # proposals waiting in all
names:
  publish_annotators: false  # show who made and last changed each label (default: publish_annotators of catalog.toml)
  publish_proposers: true    # show "(proposed by NAME)" in the note of a new object accepted from a proposal; off: "a visitor"
  withdrawn: [Jane Doe]      # names withdrawn on their owner's request: "a visitor" wherever the site shows a label
```

The names are hidden when the site serves the labels (the viewer, the files of the labels, the extracts, the search
of the objects: all go through one function, `web.Handler.read_session`); the data are never changed.

### Proposals of labels

The only thing the public writes, and only where admins exist to read it (with `--dev-roles`
until LDAP; without roles the route does not exist): **Propose…** in the *Mine* bar of the viewer sends the labels of
the visitor with a name or pseudonym (1 to 40 characters, one line; an annotator proposes under the login), and
two things the visitor may add: an e-mail address, so that the team can thank them (never shown nor shared: it is
in the file of the proposal for the team only, never in the audit log nor in the file for Campaign), and a comment,
what was added or changed and why (1000 characters, 20 lines). The dialog says how many proposals are left today. `meteorlink/catalog/proposals.py` keeps them in
`proposals/` of the catalog folder, one small JSON file each, that only the admins see; nothing of it is shown on the
site. What is kept is checked: the dataset and the session, the name, and at most 10 000 objects of a known class with
their frames (in the session), their points, the times of their frames and a note of one line (300 characters);
nothing else of the file. The address of the visitor is not kept: only a hash keyed by `proposals/.key` (made once,
0600), to see that several proposals come from one place. Limits: `proposals.visitor_daily` a day per place (10 by default; an account:
`proposals.account_daily`), 30 tries per address and hour (counted once the request is read), 20 waiting under one
name, 20 from one place, 300 waiting in all, 600 files kept (decided ones
included: an admin removes them), 6 MB a request, 4 MB a proposal as kept. A place is the IPv4 address, or for
IPv6 its /56 (what a provider gives one home), or the IPv4 address within it (mapped, 6to4, Teredo). Names and notes
are NFKC, without control, invisible or direction characters (ZWNJ and ZWJ stay between two signs: Persian, emoji);
a name has a letter or a digit. The folder is 0750, its files 0640 (an older folder open to the others is closed).
A file of the queue that cannot be read is listed *unreadable* on `/admin`: it counts as waiting, and can only be
removed. A credit "(proposed by NAME)" that Campaign added to a note is never counted as a change of the note.
A proposal that cannot be real labels is refused before it is kept, so that the disks cannot be filled with noise:
more objects than `proposals.max_objects` (stars included), or, stars left out (they are there all night), more than
`max_per_minute` objects per minute of the session on average (at least `max_in_10s`), or more than `max_in_10s`
objects starting within ten seconds. When the queue holds `waiting_max` proposals, nobody can propose until the team
has decided some: the page says so before the dialog (`/api/quota?p=1`, the count read at most every 10 s), the
server refuses any that comes all the same, and the labels stay in the browser of the visitor (*Export* saves them).
The tries of an address and its daily limit are counted before the body of a proposal is read, two are read at once at
most, and a body is at most what `max_objects` objects take; the summaries of the queue are kept in memory while their
files do not change. Comparing a proposal with the published labels looks at a bounded number of labels per object
(`review/proposal.py`: CANDIDATES, WALK) and finds the twins of a file by cells of the tolerances: 10 000 stars take
about a second.

On `/admin`, an admin sees each proposal (when, which session, who, how many labels, its state) and its
**Differences** with the published ground truth: the comparison of MeteorLink Campaign (`review/proposal.py`), new,
changed and the same, the objects to decide first with a link to their frame. **In the viewer**
(`/d/<d>/<s>?proposal=<id>`, for the team) opens the session with the proposal over it: its objects on the image and
the timeline in the colour of their state (new, changed with the published one dashed beside it, the same), a bar to
go from one to the next (the viewer goes to its first frame). The team decides as in a merge: each object accepted
or refused (y / x in the viewer, or its buttons in *Differences*), or all at once (*Accept all*, *Refuse all*); the
proposal waits while an object is left (those already published need no decision), and is then accepted (one object
at least accepted) or refused. The file for Campaign carries the decision of each object: a refused one is refused
there from the start, the others are still accepted there, where the ground truth is written. The catalog never writes the data: the
proposal is accepted where the ground truth is written. **File** downloads it as a `meteorlink-catalog-labels` file
with `proposed_by`; *Proposal…* in the Replay of MeteorLink Campaign compares it with the night, and a new object
accepted there keeps the name of who proposed it in its note (published with it). Then **Accepted** or **Refused**
marks it here, and **Remove** (one, or all those decided) takes it out of the queue. Each step is in the audit log.

### The runner of the requests

`catalog.py run-requests CATALOG --fmdt FMDT` (`meteorlink/catalog/runner.py`) is a program apart from the site. It
takes the waiting requests one at a time, the oldest first (by their id, which carries their time), and runs FMDT
on the whole session:

- the frames are sent to FMDT as the acquisition sent them during the night: through a named pipe in its RAW-STREAM
  format, each frame converted to 8 bits as `basler_meteor_night` converts it (value minus the black level, shifted
  right, within 0..255). The shift is the one the acquisition wrote in the `session_*.json` in force for each segment
  (`fmdt_shift`: `run_night.sh` gives 2 for Mono12 and Mono12p since 12 December 2026); when it wrote none, the table
  of the acquisition (Mono8 0, Mono12 and Mono12p 4), and `run.json` says it was assumed. The black level of each
  frame is the one the acquisition used, read in `fmdt_index.csv` (column `FMDT_Black`, found by the time of the
  frame, among the levels of its own run of the acquisition, from its session file to the next one; a frame FMDT
  did not get takes the level before it, `run.json` counts each case). Without those levels: the fixed level of the
  session file when it has one, else the median of each frame (its upper middle value, as the acquisition takes
  it), and `run.json` says the run is then not the night's input;
- numpy is needed for frames larger than 640 × 480: without it the conversion is about ten times slower than the
  night, and the run is refused at once rather than failing after hours;
- not reproduced: the options changed live during the night and its restarts of FMDT (each one started its tracking
  again). A run is one FMDT over the whole session;
- the command is a list, never a shell: the program given by `--fmdt`, the four settings of the request and its
  more settings (checked again: the file of the queue is only a file), `--log-path`, and the fixed options of the
  night (`--opts`, by default those of `run_night.sh` without its videos: `--mtn-no-reg --trk-all --trk-angle 10
  --mrp-s-min 6`). FMDT keeps the first occurrence of an option: the more settings of a request override those;
- when it starts, and each time it looks at the queue, the runner asks its FMDT `--version` and `--help` and writes
  `runs/runner.json` (program, version line, tag, commits since, commit, sha256 of the program, its options and
  whether each takes a value, its fixed options, the time): what the site shows before a run is asked, and what
  FMDT_EXTRA is checked against (again by the runner, with its own reading);
- while FMDT runs, every 2 s, the runner writes `runs/<id>/live.json`, which the site shows to the visitors of the
  session: how far FMDT went and its meteors, from the line FMDT writes on its stderr for each frame (at no cost);
  with live tracks (`--log-path runs/<id>/.live`), the meteors of the tracks table of its newest complete log (with
  `--trk-all` that table holds every track since the start: a log per frame grows with the night, hence the choice),
  the older logs removed as it goes (a night would leave a million files). At the end, and for a run interrupted, the
  logs and `live.json` are removed: `tracks.txt` is what stays;
- FMDT's frames are the frames of the session (0 = its first frame): its tracks need no index;
- the results go to `runs/<request id>/` of the catalog folder: `tracks.txt`, `stderr.log`, `fmdt_params.txt` (as a
  run of the night), `run.json` (the request, the command, the shift and black levels used, frames, times, exit
  code, sha256 of the tracks). Nothing is overwritten: a request whose folder exists fails; removing a run touches
  nothing else;
- a run longer than `--max-hours` (by default twice the duration of the session, and an hour) is stopped and failed,
  even when FMDT stops reading; stopping the runner (Ctrl+C, SIGTERM) fails the request it was running; a request
  left running by a runner that stopped otherwise is failed ("interrupted") when it starts again, never run twice
  without somebody asking.

What the runner trusts. It reads only the sessions under its data root (`--data-root`, by default the `data_root`
of `catalog.toml`): the index and the descriptions are written by the site, so on a public site give it on the
command line. An entry of the queue that cannot be run as written (its id is not its file name, a dataset or a
session that is not a name, settings out of bounds) fails at once; a file of the queue that is not a plain file (a
link, a named pipe), larger than 64 KB or too deep to read is left aside, by the site too; only the fifty oldest waiting entries are looked
at (the site never makes more), the others fail. One runner at a time on a catalog (`runs/.runner.lock`): a second
one stops at once.

The two accounts. The site and the runner change the queue under one lock (`requests/.lock`, opened read-only by
both). On a public site the runner runs under an account of its own: put both accounts in one group, make
`requests/` belong to that group, writable by it, with the setgid bit (`chmod 2775`, what the site does when it
creates the folder), and let the runner own `runs/` (readable by the site). Then a site taken over gets no more than
the right to put valid requests in the queue. `--once` runs what waits and stops (for a timer); without it the
runner looks at the queue every 30 s (`--poll`).

`dev/fake_fmdt.py` stands in for FMDT on a machine that has none (tests, demonstrations): it reads the same input
and writes tracks in the same table, but it is not a detector.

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
| `/e/<event>` | the page of an event (a shower, a fireball): the same, for the datasets that recorded it, and their campaigns |
| `/d/<dataset>` | the page of a dataset: the address to cite. A former id leads to the present one (301) |
| `/d/<dataset>/v<n>` | one of its versions: date, note, fingerprints, what changed since |
| `/d/<dataset>/<session>?g=<frame>` | the viewer of a session |
| `/h/<fingerprint>` | leads (302) to what has this fingerprint: a session, a dataset, a version; 12 hex characters at least |
| `/api/catalog` | the public datasets, their events and campaigns |
| `/api/dataset?id=` | one dataset: description, sessions, how to read its files |
| `/api/campaign?id=` | one campaign: description, its public datasets and the times of their sessions, their events |
| `/objects` | the search of the labelled objects (see *The search of the labelled objects*) |
| `/api/objects?class=&min=&max=&event=&campaign=&text=&sort=duration\|time` | the labelled objects of the public sessions, 500 at most and how many in all |
| `/api/event?id=` | one event: description, its public datasets and the times of their sessions, their campaigns |
| `/api/session?d=&s=` | one session: frames, recording bands, ground truth, FMDT detections |
| `/api/thumb.png?d=` | the thumbnail of a dataset (see *Thumbnails*), made once, checked again by the browser (`ETag`) |
| `/api/frame.png?d=&s=&g=` | one frame as a PNG (`gain`, `scale`, `black`, `white`, `auto`, `stretch`) |
| `/api/replay/info?d=&s=&all=` | the viewer: what MeteorLink Campaign's `/api/replay/info` gives for a night, without folder |
| `/api/replay/frame.png?d=&s=&g=` | the viewer: the same as `/api/frame.png` |
| `/api/replay/progress?d=&s=` | the viewer: how far the first opening of a session is |
| `/api/gt?d=&s=` | the viewer: the published ground truth, read only (no file, no history) |
| `/api/gt/export?d=&s=` | the published ground truth as an fmdt-check / fmdt-visu `--gt-path` file |
| `/api/ground_truth.json?d=&s=` | the published ground truth as JSON |
| `/api/detections.csv?d=&s=` | the FMDT detections of a session as CSV |
| `/api/extract?d=&s=&a=&b=&fmt=` | an extract: frames `a` to `b`, `fmt` `bin` or `binz`, as a ZIP; `&check=1`: its weight only |
| `/api/video.mp4?d=&s=&a=&b=` (or `/api/replay/video.mp4`, the address of the page shared with Campaign) | a video of frames `a` to `b`, with `gain`, `stretch`, `auto`, `black`, `white`, `scale`, `x y w h`, `speed`; `&check=1`: its size only; 404 without ffmpeg |
| `/api/manifest?d=[&s=][&fmt=json]` | the addresses of the files of a session, or of every session of a dataset |
| `/f/<dataset>/<session>/<file>` | one file of a session: a segment, its times, `session_<time>.json` (made, not copied). Byte ranges |

Only `GET` and `HEAD`. A dataset that is not public is in none of these answers and its address answers 404.

With roles (the `[accounts]` of `catalog.toml`, or `--dev-roles` in development), each for the role it needs (`accounts.CAN`, see *Accounts*); without roles none of them exists:

| address | what |
|---|---|
| `/api/composite.png?d=&s=&a=&b=&m=` | the preview of a composite: frames `a` to `b`, mode `max`, `trail` or `time`, crop `x y w h` |
| `POST /api/thumbnail` | JSON `{"d", "session", "first", "last", "crop", "mode"}` keeps a choice; `{"d", "reset": true}` forgets it. JSON only, from the site itself |
| `/admin` | the page of the admins (see *Administration*); 404 without roles |
| `/api/admin` | what that page shows: the fields of the datasets, the queue of requests, the downloads, the audit log |
| `POST /api/admin/dataset` | `{"d", "field", "value"}`: one field of the description of a dataset (an empty value removes an optional field) |
| `POST /api/admin/request` | `{"d", "session", "fmdt": {"hyst_lo", "hyst_hi", "knn_d", "trk_ddev"}, "note"}`: a request of computation |
| `POST /api/admin/request/cancel` | `{"id"}`: a waiting request cancelled |
| `POST /api/admin/version` | `{"d", "note", "fingerprint"}`: the next version of a dataset declared (admin; see *Fingerprints and versions*) |
| `POST /api/proposal` | `{"d", "s", "name", "file"}`: the labels of a visitor (`layer.toFile`) in the queue of the admins; 405 without roles, 429 beyond 30 an hour per address |
| `/api/admin/proposal?id=` | one proposal and its differences with the published ground truth (`diff`, or `diff_error`) |
| `/api/admin/proposal/file?id=` | the proposal as a file of labels with `proposed_by`, for *Proposal…* of MeteorLink Campaign |
| `POST /api/admin/proposal/state` | `{"id", "state"}`: `waiting`, `accepted` or `refused` |
| `POST /api/admin/proposal/remove` | `{"ids": [...]}`: proposals taken out of the queue (their files removed) |
| `/api/admin/run?id=&f=` | one file a run left (`tracks.txt`, `stderr.log`, `fmdt_params.txt`, `run.json`), as an attachment |
| `/api/admin/runs?d=&s=` | the runs of a session that ended well, the newest first (the viewer of an admin offers them) |
| `/api/replay/info?d=&s=&run=` | an admin's: the tracks of that run instead of the night's (404 for a visitor, another session, or tracks changed since the run) |
| `/api/dataset?id=` | also gives the choice kept, as `thumbnail` |
The names of the annotators are sent only with `publish_annotators = true`.

## The search of the labelled objects

`/objects` lists every object labelled by hand in the public datasets: its class, its duration, its time, its
dataset and session, its note; the longest first, or the newest. Filters: the class, a duration (longer than, shorter
than), the event, the campaign, words of the note or of the dataset. Its address keeps the search
(`/objects?class=meteor&min=0.5`: every meteor of more than half a second), to keep or to send. A line opens the
viewer on the object; its number (G1, G2...) is the one the viewer shows, the rank of the object in the session.
A duration runs from the start of the first frame to the end of the last. The objects are listed by `catalog.py index` (index version 3): the search reads no night.

## What protects the data and the site

- **Nothing is written in the data.** The readers open files for reading only and compute nothing into the nights;
  the tracks shown are those the recording left (`tracks.txt`, saved trajectories). The only folder written is the
  cache of the catalog (`index.json`, the extracts being sent in `tmp/`) and the folder of the catalog: thumbnails
  chosen (`thumbnails/`), descriptions edited by an admin (`datasets/`), requests (`requests/`), logs (`logs/`). Both
  are refused inside the data.
- **A request names ids, never a path.** The ids are looked up in the index. A session whose folder was replaced by
  a link since the index was built is not served; a session holding a link that leads out of its folder is refused
  by `index`. One folder belongs to one session.
- **What is not public does not exist** for a visitor: no list, no address, no error tells it apart from nothing.
- **A file is asked by its name, never by a path**: `/f/` compares the name with the files of the session (segments
  and their times only) and never joins it to a folder. The name of a segment is its start time: it is public, as
  in the manifest; the folders are not.
- **Bounded work**: four frames decoded and two sessions read at a time, the answer of a session is made once and
  kept, the caches are bounded. An image is kept by the browser only (ten minutes).

What the Python server does not do, and **the front server must**: HTTPS, a limit of connections and of requests
per address, a time limit to receive a request (a slow client otherwise keeps a thread), buffering of the
requests. Without a front server, listen on this machine only (the default).

The limits per address (extracts, files) use the address of the connection. Behind a front server on the same
machine (a connection from 127.0.0.1 or ::1) they use `X-Real-IP`, which the front server must **set itself**, never
pass on: with nginx, `proxy_set_header X-Real-IP $remote_addr;`. An extract may take minutes to make before its
first byte: `proxy_read_timeout 600s;` on `/api/extract`, `/api/video.mp4` and `/api/replay/video.mp4`, and `proxy_max_temp_file_size 0;` so that nginx does not
copy 2 GB a second time. `system/nginx-catalog.conf` is an example of all this to adapt (not tried here: no nginx
on this machine). Set `url` in `catalog.toml`: the links of a manifest are then never made from the `Host`
a visitor sent.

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

The readers:

| `format` | what | in the site |
|---|---|---|
| `meteorlink-segments` | the frames of MeteorLink: `seg_*.bin` or `.binz`, their `.csv` times, `session_*.json` | everything: viewer, extracts, videos, files |
| `rms-ff` | RMS, the software of the Global Meteor Network: `FF_*.fits` (or the `.bin` of RMS) and `FTPdetectinfo_*.txt` | listed, fingerprinted, its files served one by one, its thumbnail the maxpixel image of the block with the most meteors; the viewer and its videos (one FF file a segment of the timeline, the meteors of RMS its tracks: `review/rmsnight.py`); no extract (its files are the data), no run of FMDT. Written too: the extract for RMS of a MeteorLink session |
| `video` | video files (H.264, H.265, MPEG, MJPEG, FFV1, AVI...: `.mp4 .mkv .avi .mov .mts .ts .webm`...), read through ffmpeg | listed, fingerprinted (the decoded frames, one piece per file), its files served one by one, its thumbnail its middle frame; the viewer and its videos (one file a segment of the timeline, 8-bit gray, no tracks); no extract, no run of FMDT |

The viewer reads a night of RMS through `review/rmsnight.py`: `RmsNight` is the night of the viewer of MeteorLink
(`replay.Night`: its segments, its times, `locate`, `frame`...) on the FF files of the folder, read with `rms.py`; the
page says "RMS" where it says "FMDT" for our nights (`detector` of the replay info). A folder is read as RMS when it
has FF files and no session file of MeteorLink. A file being written leaves the night as it was read (tried again
every 20 s); the tracks are read again when an FTPdetectinfo changes. In MeteorLink Campaign, `review.get_night` reads
such a folder the same way, but its list of nights shows ours only. The extract for RMS reads at most 8 GB of frames
(about 2 minutes at 1920×1200): its FF files weigh 1/64 of what is read.

A folder of videos is read the same way (`VideoNight`, on `formats/video.py`): ffprobe says the size, the rate, the
number of frames of each file and the time written in it (`creation_time`), else a date and time in its name
(`cam_20251213_213015.mp4`, `2025-12-13T21-30-15`), else the date of the file (approximate: `time_from` says which).
Its files follow each other in time order; ffmpeg decodes up to 32 frames at a time (64 MB at most) as 8-bit gray,
the last blocks kept (256 MB at most a session). In a container with an index (MP4, MKV, MOV, AVI, MPG, WebM) it
seeks first; a transport stream (`.ts`, `.mts`, `.m2ts`) or a bare stream (`.h264`, `.h265`, `.mjpeg`) has none and
ffmpeg's seek lands on the wrong frame there: such a file is decoded from its start, its process kept to read on
(going back starts again), exact but slower on long files. What ffprobe says of a file is kept while it does not
change. ffmpeg and ffprobe must be installed (`apt install ffmpeg`); they get their arguments as a list, never
through a shell, and a name starting with `-` is given with its folder. Colour videos are read as their gray.

An FF file of RMS is the summary of a block of frames (256 by default) in four 8-bit images: the largest value of
each pixel, the frame where it came, the mean without it, the standard deviation. `rms.py` reads the layout of
RMS's own files (FFfits, FFbin, FTPdetectinfo; it shares no code with RMS, GPL-3.0). A frame is rebuilt as RMS
rebuilds it: the largest value where it came at that frame, the mean elsewhere; the rest of each frame is not in the
file, so this format is one to read and to exchange, never to keep recordings in. Its times come from the names of
the FF files (UTC) and the frame rate of their header; the meteors of FTPdetectinfo are its `tracks()`, their frames
counted within their FF file. Its fingerprint reads one record per FF file, its four images as written.
Opening a night reads the headers only (a night is thousands of FF files): the images of a file are read when a frame
of it is asked, and only those of the last file read are kept. An FF file that cannot be read and changed less than
5 minutes ago is being written: the session waits for it (refused, no fingerprint without it). One that cannot be read
for good (cut short, empty) or of another size than the others is set aside and named in `skipped` (the index, the
output of `catalog.py index`), and its name is part of the fingerprint of the session: the fingerprint of an RMS
session with such files differs from one computed before these files were set aside. The session is refused only
when none can be read. The meteors are those of the final FTPdetectinfo of RMS
(`FTPdetectinfo_<station>_<date>_<time>[_<fraction>].txt`) when the folder has it, not again those of its copies
(`_uncalibrated`, `_unfiltered`...); without it, those of every one, each meteor once (FF file and number). A value
that is not finite leaves its point out. An FMDT request is refused for a dataset of another format than MeteorLink's,
and a session of such a dataset has no page: its address, its fingerprint and its pill on the timeline lead to the
dataset. `/f/` opens the file it serves without following a link (one put there since the index is not served) and
never waits on a named pipe.
`dev/rms_fixture.py FOLDER` makes up a small RMS night (for the tests and the demonstration).

## Tests

`python3 dev/test_catalog.py` (in the virtual environment of the README, for the composite images) builds a small catalog, indexes and serves it, and checks the descriptions, what
the site shows, what it refuses, and that the data folder is byte-identical (names, sizes, dates, contents) after
the index and a walk through every address, with the data made read-only for the walk.
The same goes for the downloads (an extract read back by `formats.open_session`, frame by frame) and the
administration (a field changed in a description file, its comments kept), and the proposals of labels (what is
kept of a file and what is refused, the limits, nothing public, the differences, the file for Campaign, the states).

`python3 dev/test_accounts.py` (with ldap3 and ruamel.yaml) checks the accounts on a mock directory like the
laboratory's: roles.yaml, the groups by memberUid, the rescue admin, a directory down, a roles file broken then
fixed, the header taken from this machine only, and what each role may see and do on the site.

`python3 dev/test_runner.py` checks the runner with `dev/fake_fmdt.py`: the 8-bit frames and their black levels, the
queue (order, claims, interrupted runs), a run and its files, a failing FMDT, a run folder that exists, settings
changed by hand in the queue, malformed entries of the queue, an FMDT that stops reading, a second runner, a session
outside the data root, and that the data are never written.

`python3 dev/test_rms.py` checks the reader of RMS on a night made up by `dev/rms_fixture.py` (the FITS and the
.bin of RMS, the frames rebuilt, the times, FTPdetectinfo, the fingerprint pieces, broken files), then an RMS
dataset in a catalog: listed, its files served as they are, its thumbnail, and no viewer, extract nor video.

`python3 dev/test_video.py` checks the videos (`meteorlink/review/video.py`): the settings refused, the frames, the
even sizes, a crop reduced, the speed, the levels of the middle frame, the metadata, read back with ffprobe; without
ffmpeg only the settings are checked.

`node dev/test_layer.mjs` checks the visitor's own labels (`static/catalog/layer.js`): its answers must be those the
viewer expects from the server (save, delete, undo, redo), and an imported file keeps only what fits the session.
The viewer itself is checked by the regression bench of MeteorLink Campaign (`dev/regress/`), which operates every
control of Camera / Replay, and by `dev/check_page.py`, which knows the modules the Catalog shares.
