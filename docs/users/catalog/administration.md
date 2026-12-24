# Settings and administration pages

Most of the work is done where a visitor looks: a pencil on the [page of a dataset](describe.md#4-complete-it-on-the-page), a
panel in the viewer. The rest is on **Administration**, in the header once you are signed in as a validator or an admin.
Anyone else reads *For the team only.*

| Tab | For | Who |
|---|---|---|
| **Datasets** | find a dataset and its description | validator, admin |
| **Add and remove** | [put a dataset on the site, or take it off](#add-and-remove-datasets) | admin |
| **Proposals** | [decide the labels proposed](roles.md#decide-the-proposals) | validator, admin |
| **Computations** | ask and follow the [detections run again](runner.md) | validator, admin |
| **Downloads** | what was downloaded, dataset by dataset | admin |
| **Settings** | the title of the site and [the limits below](#settings) | admin |
| **Accounts and roles** | [who may do what](roles.md#give-a-role) | admin |
| **Audit log** | [who changed what, and when](../catalog-logs.md#the-audit-log): the last 500 lines | admin |

The tabs exist only on a site with [accounts](accounts.md). A validator sees the proposals and the computations of the
datasets they may see, never those of a dataset reserved to another group.

## Add and remove datasets

### Add a dataset

1. In **Data folder**, choose one of the folders of the recordings. Walk through its folders (**Up** goes back) and tick
   the recordings of **one camera**: in a night of Campaign, `2026-12-12/East`, not the night itself. A recording
   already on the site is marked with its dataset and cannot be ticked.
2. Each recording ticked is a session: correct its id (it is in its address) and give it a title if you wish.
3. Fill in **Title**, and **Its address on the site**: lower-case letters, digits and `-`. Publications cite it, and it
   does not change: choose it short.
4. Under **Who sees it**, choose **Everyone** or **The members of some groups only**, then write the groups, one a line.
   Nothing is chosen for you.
5. Click **Add the dataset**. The site opens every recording before it accepts, writes `datasets/<id>.toml`, and
   answers *The dataset is on the site*.

Then complete it [on its page](describe.md#4-complete-it-on-the-page): the licence, the sensor, the position.

A dataset added this way has no fingerprint yet. To be able to [declare a version](versions.md), run on the machine
`./catalog.py fingerprint CATALOG`, then `./catalog.py index CATALOG`.

### Remove a dataset

1. Under **Remove a dataset**, choose it and click **Remove…**.
2. In the dialog, write its id to confirm, then **Remove**.

The dataset leaves the site at once and its address answers "does not exist". **The recordings are never touched**, and
the description is kept in `removed/` of the catalog folder: under **Removed datasets**, **Put back** restores it as it
was. Its id is not given to another dataset. Avoid removing a dataset that publications cite.

### What stays on the machine

The data folders (`data_roots`) and the way people sign in (`[accounts]`) are changed in `catalog.toml` only, in a
terminal. Someone who takes over an admin account cannot make the site read another folder.

## Settings

The panel **The site**, at the top of the tab, holds the title, the line under it and the public address of the site.
**Save** writes each one in `catalog.toml`, the rest of the file as it was.

Under it, four panels hold the limits: **Downloads**, **Videos**, **Proposals of labels**, **Names of the people**. Each
line shows its default and its bounds. **Save** keeps one value; the round arrow puts its default back.

You may also write `settings.toml` by hand; either way a change is taken within seconds, without a restart. A value that
is not valid is ignored: its default is used, and the page says why.

The most useful ones:

| You want to | Setting | Default |
|---|---|---|
| spare your network | `downloads.visitor_daily_gb`: what a visitor may download a day | 20 GB |
| allow larger extracts | `downloads.extract_max_gb` | 2 GB |
| make more videos at once, on a strong server | `videos.workers` | 1 |
| receive fewer proposals | `proposals.visitor_daily`: per visitor and per day | 10 |
| show who made each label | `names.publish_annotators` | no |
| hide a name, at the request of its owner | `names.withdrawn` | none |

!!! note "A site set up before the files were TOML"
    `roles.yaml` and `settings.yaml` are not read any more. When one is still there without its `.toml`, the
    administration pages say so: write what it says, as TOML, in `roles.toml` or `settings.toml`.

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
