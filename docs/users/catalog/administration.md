# Administration

As much as possible is administered where a visitor looks, in the colour of the role ([Accounts](accounts.md); in development
`serve --dev-roles`: the role is chosen in the header, the badge *demo* says it):

- **the page of a dataset**: a pencil by the title, the summary, the licence, the DOI, the citation and the owner; the
  event and the campaign chosen among those of the catalog; the keys of the sensor, the optics, the settings and the
  position added, changed or removed in their panels. Each change is written in `datasets/<id>.toml`, the rest of
  the file as written, comments included: the file read back must be the old one with that change only, else nothing
  is written (then edit it by hand). The index changes at once, as `catalog.py index` would make it. A version is
  declared there by an admin (see [Fingerprints and versions](describe.md#fingerprints-and-versions)); the sessions and the visibility are edited in the file;
- **the viewer**: the thumbnail of the dataset, and **[FMDT](https://github.com/alsoc/fmdt) on this session** (validator and admin): the four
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
  more), for [the runner](runner.md): the site never runs a command. Both panels are placed like
  those of the viewer: under the timeline, or left or right of the image; panels stacked at one side are parted by
  bars to drag (the share of the height of the two panels around each bar; double-click: equal shares), kept by the
  browser;
- **FMDT running, for everyone**: while the runner runs FMDT on a session, its viewer shows it to every visitor
  (`/api/run/live`, read every 3 s): a green dot, how far it went, its settings and the meteors found so far; with
  live tracks, the meteors drawn on the timeline and on the image (dashed) as FMDT finds them. Nothing of who asked.

`/admin` has a tab per subject (`/admin/<tab>`): **Datasets** (a timeline to choose one, its description),
**Proposals** ([Proposals of labels](proposals.md)), **Computations** (the queue: the state of each request, waiting, running and how far, done
with its tracks and meteors, failed and why, the files of its run), and for an admin **Downloads** (what was taken
away, per dataset), **Settings** (below), **Accounts and roles** and **Audit log** (every action, who, when, what it
changed, written once the action is done; when the log cannot be written, the admin sees an error).

## Settings

`settings.yaml` in the catalog folder holds the limits an admin may change, on *Administration > Settings* or by
hand (comments kept; read again within 5 s when it changes). With `serve --dev-roles`, where anyone may say admin,
the site uses `settings.dev.yaml` and `roles.dev.yaml` instead: a demonstration never changes what a real site takes. A value that is not valid is not used: its default
holds, and the page says why. Without `ruamel.yaml` the defaults hold and the page cannot change them.

```yaml
downloads:
  visitor_daily_gb: 20       # what one place (address) may download a day without an account; 0: no limit
  account_daily_gb: 0        # the same for an account; 0: no limit
  extract_max_gb: 2          # the frames of one extract at most (a video: videos.max_frames) (10 at most: four are made at once, in the cache)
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
