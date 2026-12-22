# Settings and administration pages

Most of the work is done where a visitor looks: a pencil on the [page of a dataset](describe.md#4-complete-it-on-the-page), a
panel in the viewer. The rest is on **Administration**, in the header once you are signed in.

| Tab | For | Who |
|---|---|---|
| Datasets | find a dataset and its description | validator, admin |
| Add and remove | [put a dataset on the site, or take it off](#add-and-remove-datasets) | admin |
| Proposals | [decide the labels proposed](roles.md#decide-the-proposals) | validator, admin |
| Computations | follow the [detections run again](runner.md) | validator, admin |
| Downloads | what is used, dataset by dataset | admin |
| Settings | the limits below | admin |
| Accounts and roles | [who may do what](roles.md#give-a-role) | admin |
| Audit log | who changed what, and when | admin |

## Add and remove datasets

**Add.** Open the folders and tick the recordings, one camera per dataset (`2026-12-12/East`, not the night itself). Give
a title, the address of the dataset, the id of each session, and say who sees it: everyone, or the members of some
groups. The site opens every recording before it accepts, then shows the dataset at once. Complete it
[on its page](describe.md#4-complete-it-on-the-page).

A dataset added this way has no fingerprint yet. To be able to [declare a version](versions.md), run on the machine
`./catalog.py fingerprint CATALOG`, then `./catalog.py index CATALOG`.

**Remove.** The dataset leaves the site at once and its address answers "does not exist". **The recordings are never
touched**, and the description is kept in `removed/` of the catalog folder: *Put back* restores it as it was. Its id
is not given to another dataset. Avoid it for a dataset that publications cite.

**On the machine only**: the data folders (`data_roots`) and the way people sign in (`[accounts]`), in `catalog.toml`.
Someone who takes over an admin account cannot make the site read another folder.

## Settings

The title, the summary and the address of the site are at the top of the page; they are written in `catalog.toml`.

Change them on the page, or in `settings.toml` by hand; either way they are taken within seconds. A value that is not valid
is ignored: its default is used, and the page says why.

The most useful ones:

| You want to | Setting | Default |
|---|---|---|
| spare your network | `downloads.visitor_daily_gb`: what a visitor may download a day | 20 GB |
| allow larger extracts | `downloads.extract_max_gb` | 2 GB |
| make more videos at once, on a strong server | `videos.workers` | 1 |
| receive fewer proposals | `proposals.visitor_daily`: per visitor and per day | 10 |
| show who made each label | `names.publish_annotators` | no |
| hide a name, at the request of its owner | `names.withdrawn` | none |

??? note "All the settings"
    ```toml
    [downloads]
    visitor_daily_gb = 20        # what one place (address) may download a day without an account; 0: no limit
    account_daily_gb = 0         # the same for an account; 0: no limit
    extract_max_gb = 2           # the frames of one extract at most (a video: videos.max_frames) (10 at most: four are made at once, in the cache)
    extracts_per_10min = 20      # extracts per place in ten minutes
    files_per_10min = 600        # files of a session per place in ten minutes
    [videos]
    workers = 1                  # videos made at the same time (ffmpeg on two cores each, and the frames read)
    queue_max = 20               # videos waiting, all visitors together
    per_visitor = 1              # asked and not downloaded yet, per place without an account
    per_account = 3              # the same for an account
    visitor_daily = 10           # videos a place may ask a day (0: none)
    account_daily = 50           # the same for an account
    max_frames = 1500            # frames in one video (a minute at 25 fps)
    [proposals]
    visitor_daily = 10           # proposals a place may send a day without an account
    account_daily = 50           # the same for an account
    max_objects = 2000           # objects in one proposal, stars included (10000 at most)
    max_per_minute = 6           # objects other than stars per minute of the session, on average, beyond which a proposal is not plausible
    max_in_10s = 12              # objects other than stars that start within ten seconds, at most
    waiting_max = 300            # proposals waiting in all
    [names]
    publish_annotators = false   # show who made and last changed each label (default: publish_annotators of catalog.toml)
    publish_proposers = true     # show "(proposed by NAME)" in the note of a new object accepted from a proposal; off: "a visitor"
    withdrawn = ["Jane Doe"]     # names withdrawn on their owner's request: "a visitor" wherever the site shows a label
    ```
