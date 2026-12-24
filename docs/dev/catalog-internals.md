# Inside the Catalog

How each part of MeteorLink Catalog works, with its exact limits, files and rules: for whoever changes it, or runs a
site and wants to know precisely what it does. How to use it is in the [user guide](../users/catalog/index.md); the
modules are in [meteorlink.catalog](modules/catalog.md), the routes in [the HTTP API](catalog-api.md), the
protections in [Security of the Catalog](catalog-security.md).

| You want to know | Section |
|---|---|
| how a page is drawn, how the viewer gets its frames | [Timelines, map, viewer, thumbnails](#timelines-map-viewer-thumbnails) |
| what a download holds, and its limits | [Downloads](#downloads) |
| what becomes of the labels a visitor sends | [Proposals of labels](#proposals-of-labels) |
| what is hashed, how a version is declared | [The fingerprint](#the-fingerprint) |
| how a page changes a description, a new server is set up, a dataset is added | [The editing on the pages](#the-editing-on-the-pages) |
| how FMDT is run again | [The runner of the requests](#the-runner-of-the-requests) |
| who is believed, and why | [Accounts and trust](#accounts-and-trust) |
| how RMS nights and videos are read | [The readers](#the-readers-of-rms-nights-and-videos) |

## The files, and who writes them

Three programs share the catalog folder. The recordings are read by all three and written by none.

| Program | Reads | Writes |
|---|---|---|
| `catalog.py index`, `fingerprint` | the descriptions, the recordings | `cache/index.json`, `cache/fingerprints.json` |
| `catalog.py serve` (the site) | the index, the recordings, `settings.toml`, `roles.toml` | the descriptions, `catalog.toml` (title, summary, address), `settings.toml` and `roles.toml` when a page changes them; `thumbnails/`, `proposals/`, `requests/`, `removed/`, `people.json`, `logs/`, `cache/` |
| `catalog.py run-requests` (the runner) | `requests/`, the index, the recordings | `runs/`, the state of each request |

The site loads the index once, and again when its file changes (`Catalog.fresh`, looked at every 5 s): it never walks the data folders
while it answers a visitor. `index.VERSION` (5 now) is written in the index; an index of another version is refused,
with the command to run.

## Timelines, map, viewer, thumbnails

### Timelines

The home page shows the datasets in time, over whole years: a campaign is a band of its colour, from its `start` to
its `end` stretched to its recordings (the same period on its page), holding its datasets; a dataset of no campaign stands alone, in
orange; the events (showers) are shaded behind, from their `start` to their `end`. The pointer or the focus on one of
them shows a bubble (the thumbnail and the figures of a dataset; the place, the team and the datasets of a campaign;
the dates of an event), never over the item. A click, or a touch, on a dataset or a campaign keeps the bubble open with
its links: its page, its campaign, and *Show on the map*, which centres the map on its place (that of its campaign when
the dataset has none of its own) and marks it for 8 seconds. Escape, a click elsewhere or a second click on the item closes
it. A click on an event shows its datasets in the list, a second one shows them all again; on a touch screen its first
touch shows the bubble only.
The `start` and `end` of an event or a campaign are dates (`2026-12-13`, without quotes): `check` refuses others. The filters of the
list fade what they leave out. Zoom with the buttons or ⌘/Ctrl + wheel, from the whole period to the hours of a night.

The page of a campaign has its own timeline: one line per dataset, its nights on it, a click opening the viewer of
that night (on a touch screen: a first touch shows the bubble, a second one opens). A campaign is shown only if one of its datasets is public.

### The map of the places

On the home page and on the page of a campaign or an event (`static/catalog/map.js`):
the campaigns that say where they were, and the datasets whose `[position]` says it (on the home page, those whose
campaign has no coordinates; on the page of a campaign, its datasets: the stations of a triangulation). Places
closer than 18 pixels at the zoom shown are one pin with their number, which lists them when clicked; a click on a pin
of one place opens its page. Dragged with the mouse or a finger (or moved with the arrow keys), zoomed with its buttons,
Ctrl / ⌘ + wheel or + and − (the wheel alone scrolls the page). With the tiles of `[map]` it is a
map; without, a grid of latitudes and longitudes in the same projection (Mercator). *Places* frames the map on the
places, *World* shows the whole world, *3D* the Earth as a globe (WebGL, drawn by the page: `globe.js`), turned with
the mouse, the places on the side seen; the choice is kept for the next pages. The bar under the map sets its
height (dragged, or ↑ / ↓; a double-click: its usual height), kept for each map. On the home page the map shows the places of the period
the timeline above shows (zoomed or scrolled; *All*: every place), and says how many of them it shows. When none
is in that period it says so on the map. Without tiles, the land under the grid and on the globe is Natural Earth 1:110m (public domain, `static/catalog/world.js`, made by `dev/world_map.py`).

### The viewer of a session

The picture shows how a frame comes to the page: by the ids of the dataset and the session, never by a path.

![The browser asks the information once and each frame; the server turns the ids into a folder when the dataset is visible to who asks, limits the decoders to four, and answers JSON or the pixels](../assets/diagrams/dev-catalog-viewer-frames.svg){ width="100%" }

1. The page `/d/<dataset>/<session>` mounts the viewer (`static/catalog/viewer.js`, `open()`), with the source
   `{kind: 'catalog', d, s}`.
2. `/api/replay/info?d=&s=` gives what the viewer needs of the session. `Catalog.session` finds the folder in the index;
   `Handler.read_session` reads it, two sessions at a time at most (`web.SESSIONS`), and keeps what it read while the
   index does not change (`web.READ`, 6 sessions). The whole answer of `/api/session`, the other route that reads a
   session, is kept too (`web.BODIES`, 8 answers).
3. `/api/replay/frame.png?d=&s=&g=` gives one frame. Its parameters must be numbers (400 otherwise), four frames are
   decoded at a time (`web.DECODERS`; 503 when none is free within 20 s), and `review.replay_frame` reads the frame
   from its segment: the code MeteorLink Campaign runs, given the folder.
4. The answer is a PNG, or with `pack=zstd` or `deflate` the same pixels packed, which the page unpacks itself
   (`static/app/vendor/`). `X-Frame-Meta` carries the frame, its time, its size and its levels. The browser keeps it
   10 minutes (`Cache-Control: private`): a dataset that stops being public stops being shown.

The viewer is the one of MeteorLink Campaign (tab Viewer): the same image and its settings, the same timeline,
the same list of objects and statistics, the same ground truth panel, the same keys (`?` lists them). The files are
shared, not copied: `static/app/base/` and `static/app/replay/` serve both pages, the markup of the viewer is in
`static/app/replay/markup.js`, and `static/catalog/viewer.js` mounts it in the Catalog. What differs:

- the source is named by ids, `{kind: 'catalog', d, s}`, and the server finds the folder: the viewer asks
  `/api/replay/info`, `/api/replay/frame.png`, `/api/replay/progress` and `/api/gt` with `d=` and `s=` where
  MeteorLink Campaign sends `folder=`;
- the ground truth is **read only**: no button that changes it, no key, no drag of a label; a click selects. Its panel
  shows what the label is, where it starts and ends, and which [FMDT](https://github.com/alsoc/fmdt) tracks are the same object;
- the address follows the frame shown (`?g=`), so that a publication can cite it;
- *Labels: Published | Mine*: with *Mine* the visitor labels the session with every tool of MeteorLink Campaign, and
  the labels stay in the browser (`static/catalog/layer.js`, IndexedDB, answering the requests of the ground truth
  through the hook `gtApi`). **Export** writes them as a `meteorlink-catalog-labels` file, with the time of each
  first and last frame. Given to an operator of Campaign, this file is what MeteorLink Campaign takes as a **proposal**
  (tab Viewer, *Proposal…*): compared with the ground truth of the night, every object accepted or refused by an operator,
  never written by itself. Where roles exist, **Propose…** sends them to the validators under a name or pseudonym
  the visitor types (kept in their browser for the next time): see [Proposals of labels](../users/catalog/proposals.md);
- *Tracks* (a validator or an admin, when the session has runs of the runner): the tracks drawn, listed and paired with the labels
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

### The search of the labelled objects

`/objects` lists every object labelled by hand in the public datasets: its class, its duration, its time, its
dataset and session, its note; the longest first, or the newest. Filters: the class, a duration (longer than, shorter
than), the event, the campaign, words of the note or of the dataset. Its address keeps the search
(`/objects?class=meteor&min=0.5`: every meteor of more than half a second), to keep or to send. A line opens the
viewer on the object; its number (G1, G2...) is the one the viewer shows, the rank of the object in the session.
A duration runs from the start of the first frame to the end of the last. The objects are listed by `catalog.py index`
(`index.measure`, in the index since its version 3): the search reads no night. One answer holds 500 objects at most
(`web.OBJECTS_MAX`) and says how many there are in all; a name withdrawn is masked before the words are compared, so it
is not found either.

### Thumbnails

The card and the page of a dataset show its thumbnail, by order of preference:

1. **the one a validator or an admin chose**, in the viewer of a session (panel *Thumbnail of the dataset*): a stretch
   of frames (*From* and *To*: **Here** takes the frame shown, or Shift+`[` and Shift+`]`; `[` and `]` alone set the
   ends of a label), a crop drawn on the image (4:3), and a composite image of these frames:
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

**Roles.** Choosing is for a validator or an admin (the right `describe` of `accounts.CAN`;
[Accounts](../users/catalog/accounts.md)). For development, `serve --dev-roles` lets the header of the page choose the
role (visitor, annotator, validator, admin): anyone may then be admin, for development only, never on an open site
(the server says so when it starts). Without roles (`[accounts]`, or `--dev-roles`), no route of the team exists.

## Downloads

A night weighs from hundreds of gigabytes to a few terabytes: nothing makes it into an archive on demand. The *Download* menu of the viewer offers:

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
  and the standard deviation of the others), of the 8-bit frames [FMDT](https://github.com/alsoc/fmdt) got during the night (the black level and the
  shift of the acquisition: `runner.frame8`, the same as the runner of requests); an FTPdetectinfo of the meteors of
  the published ground truth (one per FF file they cross, their points along the line from the first to the last,
  uncalibrated); the times, the labels, a README and the sums. The tools of RMS open it as it is, and so does the
  reader `rms-ff` (`dev/test_catalog.py` reads it back). The station code of the names comes from the id of the
  dataset (not an RMS station). Needs numpy on the server (`meteorlink/recording/formats/rms_write.py`, shared);
- **a video** (MP4, H.264 when ffmpeg has it, else MPEG-4), when the server has `ffmpeg` (a program apart, on the
  PATH; without it the menu offers none): the same frames as the viewer shows them, 8 bits with the gain, the curve
  and the automatic levels of *Image* (taken once, on the middle frame, so that the sky does not flicker), the whole
  image (reduced as little as needed to fit 1920×1200 pixels) or the part around the object selected (4:3, with a
  margin, 320 pixels wide at least), at the
  speed of the night or slowed ×½, ×¼. At most a minute of frames. Its metadata say which frames, the UTC time of the
  first, the address of the viewer at that frame and the licence. To look at and to show, not to measure: the data
  are the extracts (`meteorlink/recording/video.py` on the server, `app/replay/video.js` in the page: shared by both
  applications, MeteorLink Campaign offers it from its ground truth bar).
  **Drawn over the frames**, as the visitor chooses (`ov=gt,fmdt,time`, `recording/overlay.py`, needs numpy): the labels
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

## Proposals of labels

The picture gives the whole way of a proposal; the text under it gives each rule.

![The labels go from the browser of the visitor to a queue, are decided by a validator, written in the ground truth with MeteorLink Campaign, then published](../assets/diagrams/catalog-proposal-flow.svg){ width="100%" }

| Step | Code | Where it is kept |
|---|---|---|
| 1. Labels of the visitor | `static/catalog/layer.js` | the browser (IndexedDB) |
| 2. Sent | `Handler.post_proposal`, `proposals.submit` | `proposals/p<UTC>-<hex>.json` |
| 3. Compared and decided | `recording/proposal.py`, `proposals.decide`, `proposals.set_state` | the same file, with `decisions` |
| 4. The file for Campaign | `proposals.as_file` | downloaded by the validator |
| 5. Written in the ground truth | *Proposal…* of MeteorLink Campaign | the night itself |
| 6. Published | `catalog.py index` | the index |

The only thing the public writes, and only where a team exists to read it (with accounts, or `--dev-roles`
in development; without roles the route does not exist): **Propose…** in the *Mine* bar of the viewer sends the labels of
the visitor with a name or pseudonym (1 to 40 characters, one line; an annotator proposes under the name of the account, else its login), and
two things the visitor may add: an e-mail address, so that the validators can thank them (never shown nor shared: it is
in the file of the proposal for the validators only, never in the audit log nor in the file for Campaign), and a comment,
what was added or changed and why (1000 characters, 20 lines). The dialog says how many proposals are left today. `meteorlink/catalog/proposals.py` keeps them in
`proposals/` of the catalog folder, one small JSON file each, that only the validators and the admins see; nothing of it
is shown on the site. What is kept is checked: the dataset and the session, the name, and at most 10 000 objects of a known class with
their frames (in the session), their points, the times of their frames and a note of one line (300 characters);
nothing else of the file. The address of the visitor is not kept: only a hash keyed by `proposals/.key` (made once,
0600), to see that several proposals come from one place. Limits: `proposals.visitor_daily` a day per place (10 by default; an account:
`proposals.account_daily`), 30 tries per address and hour (counted before the body is read), 20 waiting under one
name, 20 from one place, 300 waiting in all, 600 files kept (decided ones
included: a validator removes them), 6 MB a request, 4 MB a proposal as kept. A place is the IPv4 address, or for
IPv6 its /56 (what a provider gives one home), or the IPv4 address within it (mapped, 6to4, Teredo). Names and notes
are NFKC, without control, invisible or direction characters (ZWNJ and ZWJ stay between two signs: Persian, emoji);
a name has a letter or a digit. The folder is 0750, its files 0640 (an older folder open to the others is closed).
A file of the queue that cannot be read is listed *unreadable* on `/admin`: it counts as waiting, and can only be
removed. A credit "(proposed by NAME)" that Campaign added to a note is never counted as a change of the note.
A proposal that cannot be real labels is refused before it is kept, so that the disks cannot be filled with noise:
more objects than `proposals.max_objects` (stars included), or, stars left out (they are there all night), more than
`max_per_minute` objects per minute of the session on average (at least `max_in_10s`), or more than `max_in_10s`
objects starting within ten seconds. When the queue holds `waiting_max` proposals, nobody can propose until a validator
has decided some: the page says so before the dialog (`/api/quota?p=1`, the count read at most every 10 s), the
server refuses any that comes all the same, and the labels stay in the browser of the visitor (*Export* saves them).
The tries of an address and its daily limit are checked first, two bodies are parsed at once at
most, and a body is at most what `max_objects` objects take; the summaries of the queue are kept in memory while their
files do not change. Comparing a proposal with the published labels looks at a bounded number of labels per object
(`recording/proposal.py`: CANDIDATES, WALK) and finds the twins of a file by cells of the tolerances: 10 000 stars take
about a second.

On `/admin/proposals`, a validator or an admin sees each proposal (when, which session, who, how many labels, its state) and its
**Differences** with the published ground truth: the comparison of MeteorLink Campaign (`recording/proposal.py`), new,
changed and the same, the objects to decide first with a link to their frame. **In the viewer**
(`/d/<d>/<s>?proposal=<id>`, for the validators) opens the session with the proposal over it: its objects on the image and
the timeline in the colour of their state (new, changed with the published one dashed beside it, the same), a bar to
go from one to the next (the viewer goes to its first frame). The validator decides as in a merge: each object accepted
or refused (y / x in the viewer, or its buttons in *Differences*), or all at once (*Accept all*, *Refuse all*); the
proposal waits while an object is left (those already published need no decision), and is then accepted (one object
at least accepted) or refused. The file for Campaign carries the decision of each object: a refused one is refused
there from the start, the others are still accepted there, where the ground truth is written. The catalog never writes the data: the
proposal is accepted where the ground truth is written. **File** downloads it as a `meteorlink-catalog-labels` file
with `proposed_by`; *Proposal…* in the Viewer of MeteorLink Campaign compares it with the night, and a new object
accepted there keeps the name of who proposed it in its note (published with it). The bin of its row (one proposal), or
**Remove the N decided** (all those accepted or refused), then takes it out of the queue. Each step is in the audit
log (`proposal.add`, `proposal.decide`, `proposal.state`, `proposal.remove`).

### The states of a proposal

```mermaid
stateDiagram-v2
  [*] --> waiting: Propose…
  waiting --> waiting: some objects decided, others left
  waiting --> accepted: every object decided, one at least accepted (or Accept all)
  waiting --> refused: every object refused (or Refuse all)
  accepted --> refused: Refuse all, or every object refused
  refused --> accepted: Accept all, or one object accepted
  accepted --> waiting: a decision taken back
  refused --> waiting: a decision taken back
  waiting --> [*]: Remove
  accepted --> [*]: Remove
  refused --> [*]: Remove
```

## The fingerprint

The **fingerprint** of a session is a SHA-256 of its frames as the camera gave them (decoded: the same for a raw
`.bin` and for its lossless `.binz`) and of the time of each frame. It does not change as long as the recordings do
not change, whatever is done to the files (compressed, copied, moved). The fingerprint of a dataset, or of a
version, combines those of its sessions, sorted: a session added, removed or changed gives another one.

The picture shows the three levels, and exactly what goes through SHA-256 at each one.

![Three levels: a piece hashes the time and the bytes of every frame; a session hashes a header, the hash of every piece and the names of the files set aside; a set hashes the sorted fingerprints of its sessions](../assets/diagrams/dev-catalog-fingerprint.svg){ width="100%" }

    piece    = hex(sha256(for each frame, in order: int64 LE of round(utc * 1e6) + its bytes))
    session  = "sha256:" + sha256("meteorlink-fingerprint 1\n<width> <height> <pixel format> <frames>\n"
                                  + for each piece, in order: piece + "\n"
                                  + for each file set aside: "skipped <name>\n")
    set      = "sha256:" + sha256(the session fingerprints, sorted, each followed by "\n")

| Level | Function | What it depends on |
|---|---|---|
| a piece: what the reader gives as one (a segment, an FF file, a video file) | `fingerprint.hash_piece` | the frames and their times, decoded |
| a session | `fingerprint.session_fp` | its pieces in order, its image size and format, the files its reader set aside |
| a set: a dataset, or one of its versions | `fingerprint.combine` | the fingerprints of its sessions; neither their names nor their order |

Computing them reads everything once (about an hour for a night of a 1920 × 1200 camera, on 8 cores). `catalog.py fingerprint` does it, in one
process per core (`--jobs`), and keeps the result per piece in `cache/fingerprints.json`, with the size and date of
each file: a piece that did not change is not read again (`fingerprint.known`). The cache is saved every minute, so it
can be stopped and started again; it never writes in the data.

A fingerprint kept must be that of finished files. A piece whose files changed less than 5 minutes ago
(`fingerprint.SETTLED_S`), or changed during the read, is not kept: the command says so, and the session has no
fingerprint until it is run again.

The pages show the first 12 hex characters (`fingerprint.SHORT`, 48 bits); `/h/<hex>` takes 12 or more and leads to
what has this fingerprint (`Catalog.resolve`).

### How a version is declared

The picture follows `admin.declare_version`: four checks, then the write, each step under one lock.

![The request passes four checks, then the versions block is appended, read back, the file replaced, the index updated and the audit log written](../assets/diagrams/dev-catalog-version.svg){ width="100%" }

What says where a dataset stands is `index.versions`, run when the index is built and after each declaration:

| Field of the index | Meaning |
|---|---|
| `fingerprint` of the dataset | the set of its sessions now; none while a session has no fingerprint |
| `fingerprint` of a version | the set of the session fingerprints written in its `[[versions]]` block |
| `current` of a version | its fingerprint is the one of the dataset now |
| `still` of a version, per session | the session of that id served now has the fingerprint of the version |
| `version_now` | the version that is what is served, none when the recordings changed since |

A **version** is declared by hand, in the description, when the recordings are ready to be cited: its number, its
date, a note, and the fingerprint of each of its sessions. `catalog.py check` says where each dataset stands: the
recordings served are version N, or they changed since the last one, and then it gives the `[[versions]]` block to
paste to declare the next one. An admin may also declare it from the page of the dataset (*Declare a version*, role
`version`): the same block, dated today (UTC), with a note, added at the end of `datasets/<id>.toml` (the rest of the
file as written; the file read back must be the old one with this version only, else nothing is written), refused
while a fingerprint is not known, when the recordings already are a version, or when they changed since the page
was shown; in the audit log (`POST /api/admin/version`). A version stays in the description for good, even when its
recordings are no longer served: its page says what changed since.

## The editing on the pages

As much as possible is administered where a visitor looks, in the colour of the role ([Accounts](../users/catalog/accounts.md); in development
`serve --dev-roles`: the role is chosen in the header, the badge *demo* says it):

- **the page of a dataset**: a pencil by the title, the summary, the licence, the DOI, the citation and the owners; the
  event and the campaign chosen among those of the catalog; the keys of the sensor, the optics, the settings and the
  position added, changed or removed in their panels. Each change is written in `datasets/<id>.toml`, the rest of
  the file as written, comments included: the file read back must be the old one with that change only, else nothing
  is written (then edit it by hand). The index changes at once, as `catalog.py index` would make it. A version is
  declared there by an admin (see [Fingerprints and versions](#the-fingerprint)); the sessions and the visibility are edited in the file;
- **the viewer**: the thumbnail of the dataset, and **[FMDT](https://github.com/alsoc/fmdt) on this session** (validator and admin): the four
  settings of FMDT checked against the bounds of MeteorLink Campaign (`recording/fmdtparams.py`), and more of its
  options, numbers only, each within its bounds (`FMDT_MORE`: `--trk-angle`, `--mrp-s-min`, `--mrp-s-max`,
  `--trk-meteor-min`, `--knn-k`; empty: as during the night), and **FMDT_EXTRA**, any other option of FMDT, checked
  against the `--help` of the FMDT the runner will run (`recording/fmdtparams.check_fmdt_extra`: letters, digits and
  `- _ . : , + =` only; refused: what reads or writes files (any option with *path* in its name, the videos), what
  changes which frames FMDT reads, `--log-trk-end` and `--log-hexa` (the live view reads the logs), the options that
  have a field). Filled with those of the last request of the session. Not there: the options of the acquisition
  (FMDT_SHIFT, FMDT_BLACK: the frames are those of the night). The panel says which FMDT will run (what the runner
  said of it: program, tag, commits since the tag, commit, sha256 of the program, when the runner last looked at the
  queue), and shows **the exact command** the runner will run, asked to the server as it is typed
  (`/api/admin/fmdt/preview`, built by `runner.command` as the runner builds it), or what is wrong. *Draw its tracks
  live* (checked by default for a session of an hour or less): FMDT then writes a log per frame, slower on a long
  session. The same form is on *Administration > Computations*, for any session. The request waits in `requests/`, fifty at most (the site refuses more, the runner looks at no
  more), for [the runner](../users/catalog/runner.md): the site never runs FMDT. Both panels are placed like
  those of the viewer: under the timeline, or left or right of the image; panels stacked at one side are parted by
  bars to drag (the share of the height of the two panels around each bar; double-click: equal shares), kept by the
  browser;
- **FMDT running, for everyone**: while the runner runs FMDT on a session, its viewer shows it to every visitor
  (`/api/run/live`, read every 3 s): a green dot, how far it went, its settings and the meteors found so far; with
  live tracks, the meteors drawn on the timeline and on the image (dashed) as FMDT finds them. Nothing of who asked.

`/admin` has a tab per subject (`/admin/<tab>`), each for the right it needs (`TABS` of `static/catalog/main.js`; the
server checks again):

| Tab | Right of `accounts.CAN` | What |
|---|---|---|
| **Datasets** | `describe` | a timeline to choose one, its description |
| **Add and remove** | `datasets` | a dataset added from the data folders, removed, put back (below) |
| **Proposals** | `review` | [Proposals of labels](#proposals-of-labels) |
| **Computations** | `fmdt` | the queue: the state of each request, waiting, running and how far, done with its tracks and meteors, failed and why, the files of its run |
| **Downloads** | `admin` | what was taken away, per dataset |
| **Settings** | `admin` | the title, the summary and the address of the site; the limits ([Settings](../users/catalog/administration.md#settings)) |
| **Accounts and roles** | `admin` | the roles and the members of the groups |
| **Audit log** | `admin` | every action, who, when, what it changed, written once the action is done; when the log cannot be written, the admin sees an error |

### The settings

`settings.toml` holds the limits (`settings.SPEC`: a default, a type and bounds for each key). The site reads it again
when it changes, at most every 5 s. A value that is missing, of the wrong type or out of bounds takes its default, and
the page says why. A change from the page is one key written in the file, the rest as it was
(`Settings.set`). The title, the summary and the address of the site are three keys of `catalog.toml`
(`admin.SITE`, `admin.set_site`): the only keys of that file a page changes.

### The first installation

A catalog folder without `catalog.toml` cannot be served: `catalog.py serve` then runs `setup.run`, a small server of
its own, and starts the site once it ends.

1. `setup.new_code` makes a code of 12 characters (60 bits), printed on the standard output: the journal of the
   service. It is another one at each start.
2. The page (`static/catalog/setup.html`) sends the code to `POST /api/setup/check`. Only then does the server say the
   folder of the catalog and the account it runs under.
3. `POST /api/setup` carries the title, the data folders and, when people sign in, the `[accounts]` table.
   `setup.write` checks the text it is about to write as `catalog.py check` would, makes `proxy.secret` (mode 0600)
   with accounts, creates `catalog.toml`, and builds the index. What it made is removed if a step fails.
4. The server stops, and `catalog.py serve` goes on as on any start.

It never replaces a file, and it is not started with `--dev-roles`.

### Datasets added and removed from the site

`manage.py` does what a terminal does, for an admin:

- `manage.browse` lists the sub-folders of one data root and says which hold a recording, and of which format (no
  link followed, 500 folders at most in an answer);
- `manage.add` writes `datasets/<id>.toml` from the recordings ticked. The description goes through the checks of a
  file written by hand, with the whole catalog, and every session is opened before the file is created; the index is
  updated at once. `visibility` must be given;
- `manage.remove` asks the id twice and moves the description to `removed/<id>.<UTC>.toml`; `manage.restore` puts it
  back. The id of a removed dataset is refused to a new one: an address that was published never leads to something
  else.

No recording is touched by any of them. With `--dev-roles` they answer the machine itself only (`Handler.not_local`).

## The runner of the requests

The picture shows the way of a request, from the page to the tracks of its run. The site and the runner only share
two folders: `requests/` and `runs/`.

![The site writes a request file; the runner claims it, checks the folder of the session, converts the frames to 8 bits and sends them through a named pipe to FMDT; the results go to the folder of the run](../assets/diagrams/dev-catalog-runner.svg){ width="100%" }

| State of a request | Set by | When |
|---|---|---|
| `waiting` | the site, `admin.add_request` | the settings are valid and fewer than 50 wait |
| `running` | the runner, `runner.claim` | it is the oldest waiting one |
| `done` | the runner, `runner.run` | FMDT ended well: `tracks`, `meteors`, `seconds` |
| `failed` | the runner | FMDT failed, the run was too long, the runner stopped (`interrupted`), or the entry cannot be run as written |
| `cancelled` | the site, `admin.cancel_request` | **Cancel**, while it waits |

`catalog.py run-requests CATALOG --fmdt FMDT` (`meteorlink/catalog/runner.py`) is a program apart from the site. It
takes the waiting requests one at a time, the oldest first (by their id, which carries their time), and runs [FMDT](https://github.com/alsoc/fmdt)
on the whole session:

- the frames are sent to FMDT as the acquisition sent them during the night: through a named pipe in its RAW-STREAM
  format, each frame converted to 8 bits as `basler_meteor_night` converts it (value minus the black level, shifted
  right, within 0..255). The shift is the one the acquisition wrote in the `session_*.json` in force for each segment
  (`fmdt_shift`: 2 for Mono12 and Mono12p with the FMDT presets of Campaign); when it wrote none (older nights), the table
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
- the command is a list, never a shell (`runner.command`): the program given by `--fmdt`, `--vid-in-dec RAW-STREAM
  --vid-in-path` and the pipe, the four settings of the request, its more settings and its FMDT_EXTRA (checked again:
  the file of the queue is only a file), `--log-path` with live tracks, and the fixed options of the
  night (`--opts`, by default those of the nights of 2026 without their videos: `--mtn-no-reg --trk-all --trk-angle 10
  --mrp-s-min 6`). FMDT keeps the first occurrence of an option (`src/common/args.c` of FMDT stops at the first one it
  finds): the more settings of a request override those;
- when it starts, the runner asks its FMDT `--version` and `--help`, once (`runner.probe`): after a new build of FMDT,
  start the runner again. It writes the answer in `runs/runner.json` (program, version line, tag, commits since, commit,
  sha256 of the program, its options and whether each takes a value, its fixed options, the time), and writes it again
  with a new time at each look at the queue: the time says that it is alive. This is what the site shows before a run is
  asked, and what FMDT_EXTRA is checked against (again by the runner, with its own reading);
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

What the runner trusts. It reads only the sessions under its data roots (`--data-root`, repeated for several, by default the
`data_roots` of `catalog.toml`): the index and the descriptions are written by the site, so on a public site give it on the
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

## Accounts and trust

**The name of an account.** The LDAP gives a login, not the name a person wants to be known by: an account gives
itself its first and last name, or a pseudonym, in the menu of its account (the header). It is the name written with
the labels it proposes that are accepted ("(proposed by NAME)"), else its login, and the box of a proposal says
so and offers to give one before sending. Kept in `people.json` of the catalog folder (`people.dev.json` with
`--dev-roles`); each change in the audit log (`POST /api/me/name`). A name is compared as written (NFKC, invisible
characters out, spaces and case aside): it may not be the login, the chosen name or the name in the directory of
someone else who has an account, nor may a visitor propose under one (the members of the groups are read once at start, in
the background). Its parentheses close, one level: it is written as "(proposed by NAME)", and a credit is always
found to be masked, even an older one with parentheses that do not close.

*Administration > Accounts and roles* also lists **who is in the groups** of the roles (those of `roles.toml` and the
three `meteorlink_*`), with their names when `users_base` is given and the role each one gets; read from the
directory at most every ten minutes (*Read again*: now). This list and the groups that give a role are two caches
(`Accounts.members`, `Accounts.groups`, ten minutes each): *Read again* renews the first only.

**A simulated directory for the demonstration.** With `serve --dev-roles`, `directory.dev.toml` in the catalog folder
is loaded into an LDAP directory in memory (ldap3, with the usual structure: `posixGroup` entries and `memberUid`) and searched by the very
functions that will search the real one. The menu of the role then also offers its accounts: signed in as one of
them (header `X-Catalog-Login`, said by the page), the role comes from `roles.dev.toml` and the groups of the account,
as on the real site; the audit log names the login. Without the file, the menu offers the roles only.

```toml
# directory.dev.toml
[users]                              # login = name
jdoe = "Jane Doe"
asmith = "Alice Smith"
[groups]                             # cn = [logins]
meteorlink_admin = ["jdoe"]
meteorlink_annotator = ["asmith"]
```

`roles.toml`, in the catalog folder, gives the roles to logins and to groups (comments allowed); a login takes the
highest of its own and of its groups (an account in several groups takes the one with the most rights), and one in
none is a reader, as a visitor. The groups made for it in the LDAP are `meteorlink_annotator`,
`meteorlink_validator` and `meteorlink_admin`; *Administration > Accounts and roles* adds them in one click, and
changes the file there (the file before kept as `roles.toml.bak`, comments kept):

```toml
# versions, datasets added and removed, settings, roles, logs
[admin]
users = ["jdoe"]
groups = ["meteorlink_admin"]
# descriptions, thumbnails, proposals, FMDT again on a session
[validator]
groups = ["meteorlink_validator"]
# proposes labels under the account
[annotator]
groups = ["meteorlink_annotator"]
```

The picture and the table are `accounts.CAN`: for each right, the lowest role that has it. A higher role has it too.

![Five roles in a row: visitor, reader, annotator, validator, admin, with what each one adds](../assets/diagrams/catalog-roles.svg){ width="100%" }

| Right of `accounts.CAN` | From the role | What |
|---|---|---|
| `propose` | visitor | propose labels under a name, within the limits of an address |
| `propose_signed` | annotator | propose under the account |
| `review` | validator | decide the proposals; see the queue of the computations and their tracks |
| `describe` | validator | edit the descriptions on the pages, choose thumbnails |
| `fmdt` | validator | ask FMDT again on a session |
| `version` | admin | declare a version of a dataset |
| `datasets` | admin | add a dataset from the data folders, remove one from the site |
| `admin` | admin | the settings of the site, the roles, the downloads, the audit log |

A reader is an account in no role: it has the rights of a visitor, the limits of an account, and sees the datasets
reserved to its groups.

Each role has a colour; what a role adds to a page is drawn with a line of that colour and a badge with its name, so
that a signed-in user sees what a visitor does not.

The file is read again when it changes; one that cannot be used is never taken (the last good one stays, its error is
shown to the admins on `/admin`, *Accounts and roles*). The groups of a login are kept 10 minutes; when the directory does not
answer, the groups known before are used, and a login not seen before has its own roles only; the admins see why. `ldap3` reads the directory
(`python3-ldap3` on Ubuntu; requirements.txt): without it a role given to a group is given to nobody, those given to
logins hold. `--dev-roles` and `[accounts]` never go together.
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

## The readers of RMS nights and videos

The readers of the site are a Python package of their own (`meteorlink/recording/formats`), with no other need than
Python 3.11 (numpy is used when it is installed):

```python
from meteorlink.recording import formats

s = formats.open_session("/data/nights/2026-12-13")
print(s.frames, s.width, s.height, s.pixel_format, s.fps)
pixels = s.pixels(0)                 # first frame: one value per pixel
utc = s.time_of(0)                   # its UTC time, seconds since 1970
i = s.index_at(utc + 60)             # the frame recorded one minute later
```

A new format is a module of that folder with the same `Reader` and `Session` (see its `__init__.py`), added to
`NAMES`. The format of the compressed segments is described in [Raw segments](../segment-format.md); every format a night can hold: [Recording formats](../users/formats.md).

The readers:

| `format` | what | in the site |
|---|---|---|
| `meteorlink-segments` | the frames of MeteorLink: `seg_*.bin` or `.binz`, their `.csv` times, `session_*.json` | everything: viewer, extracts, videos, files |
| `rms-ff` | RMS, the software of the Global Meteor Network: `FF_*.fits` (or the `.bin` of RMS) and `FTPdetectinfo_*.txt` | listed, fingerprinted, its files served one by one, its thumbnail the maxpixel image of the block with the most meteors; the viewer and its videos (one FF file a segment of the timeline, the meteors of RMS its tracks: `recording/rmsnight.py`); no extract (its files are the data), no run of FMDT. Written too: the extract for RMS of a MeteorLink session |
| `video` | video files (H.264, H.265, MPEG, MJPEG, FFV1, AVI...: `.mp4 .mkv .avi .mov .mts .ts .webm`...), read through ffmpeg | listed, fingerprinted (the decoded frames, one piece per file), its files served one by one, its thumbnail its middle frame; the viewer and its videos (one file a segment of the timeline, 8-bit gray, no tracks); no extract, no run of FMDT |

The viewer reads a night of RMS through `recording/rmsnight.py`: `RmsNight` is the night of the viewer of MeteorLink
(`replay.Night`: its segments, its times, `locate`, `frame`...) on the FF files of the folder, read with `rms.py`; the
page says "RMS" where it says "[FMDT](https://github.com/alsoc/fmdt)" for the nights of MeteorLink (`detector` of the replay info). A folder is read as RMS when it
has FF files and no session file of MeteorLink. A file being written leaves the night as it was read (tried again
every 20 s); the tracks are read again when an FTPdetectinfo changes. In MeteorLink Campaign, `review.get_night` reads
such a folder the same way, but its list of nights shows only those of MeteorLink. The extract for RMS reads at most 8 GB of frames
(about 2 minutes at 1920×1200), and never more than the setting `downloads.extract_max_gb` (2 GB by default): its FF files weigh 1/64 of what is read.

A folder of videos is read the same way (`VideoNight`, on `formats/video.py`): ffprobe says the size, the rate, the
number of frames of each file and the time written in it (`creation_time`), else a date and time in its name
(`cam_20251213_213015.mp4`, `2025-12-13T21-30-15`), else the date of the file (approximate: `time_from` says which).
Its files follow each other in time order; ffmpeg decodes up to 32 frames at a time (64 MB at most) as 8-bit gray,
the last blocks kept (256 MB at most a session). In a container with an index (MP4, MKV, MOV, AVI, MPG, WebM) it
seeks first; a transport stream (`.ts`, `.mts`, `.m2ts`) or a bare stream (`.h264`, `.h265`, `.mjpeg`) has none and
ffmpeg's seek lands on the wrong frame there: such a file is decoded from its start, its process kept to read on
(going back starts again), exact but slower on long files. What ffprobe says of a file is kept while it does not
change. ffmpeg and ffprobe must be installed (`apt install ffmpeg`); how they are started, and within which limits:
[The programs the site starts](catalog-security.md#the-programs-the-site-starts). Colour videos are read as their gray.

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
and such a session has no extract of raw segments: its files are the data. `/f/` opens the file it serves without following a link (one put there since the index is not served) and
never waits on a named pipe.
`dev/rms_fixture.py FOLDER` makes up a small RMS night (for the tests and the demonstration).
