# Settings and administration pages

Most of the work is done where a visitor looks: a pencil on the [page of a dataset](describe.md#4-complete-it-on-the-page), a
panel in the viewer. The rest is on **Administration**, in the header once you are signed in as a validator or an admin.
Anyone else reads *For the team only.*

The picture shows the page as an admin sees it, with its first tab open. A validator has the tabs 1, 3 and 4 only.

![The page Administration of an admin: eight numbered tabs, then a timeline to choose a dataset and the description of the one chosen](../../assets/screens/catalog-administration-numbered-light.webp#only-light){ width="100%" }
![The page Administration of an admin: eight numbered tabs, then a timeline to choose a dataset and the description of the one chosen](../../assets/screens/catalog-administration-numbered-dark.webp#only-dark){ width="100%" }

| | Tab | For | Who |
|---|---|---|---|
| **1** | **Datasets** | choose a dataset on the timeline and change its description; **Open its page** for the rest | validator, admin |
| **2** | **Add and remove** | [put a dataset on the site, or take it off](#add-and-remove-datasets) | admin |
| **3** | **Proposals** | [decide the labels proposed](roles.md#decide-the-proposals) | validator, admin |
| **4** | **Computations** | ask and follow the [detections run again](runner.md) | validator, admin |
| **5** | **Downloads** | what was downloaded, dataset by dataset | admin |
| **6** | **Settings** | the title of the site and [the limits below](#settings) | admin |
| **7** | **Accounts and roles** | [who may do what](roles.md#give-a-role) | admin |
| **8** | **Audit log** | [who changed what, and when](../catalog-logs.md#the-audit-log): the last 500 lines | admin |

The tabs exist only on a site with [accounts](accounts.md). A validator sees the proposals and the computations of the
datasets they may see, never those of a dataset reserved to another group.

## Add and remove datasets

On the tab **Add and remove** (2).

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

On the tab **Settings** (6), the panel **The site**, at the top, holds the title, the line under it and the public address of the site.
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
    The values are the defaults. A **place** is an address (for IPv6, the /56 of a home).

    ```toml
    [downloads]
    # GB a place may download a day without an account; 0: no limit
    visitor_daily_gb = 20
    # the same for an account; 0: no limit
    account_daily_gb = 0
    # GB of frames in one extract (10 at most: four wait in the cache at once)
    extract_max_gb = 2
    # extracts, then files of a session, per place in ten minutes
    extracts_per_10min = 20
    files_per_10min = 600

    [videos]
    # videos made at the same time (each: ffmpeg on two cores)
    workers = 1
    # videos waiting, all visitors together
    queue_max = 20
    # asked and not downloaded yet: per place, per account
    per_visitor = 1
    per_account = 3
    # asked in a day: per place (0: none), per account
    visitor_daily = 10
    account_daily = 50
    # frames in one video (1500: a minute at 25 frames a second)
    max_frames = 1500

    [proposals]
    # sent in a day: per place without an account, per account
    visitor_daily = 10
    account_daily = 50
    # objects in one proposal, stars included (10000 at most)
    max_objects = 2000
    # beyond these a proposal is not plausible (stars left out):
    # objects per minute of the session on average,
    # objects that start within ten seconds
    max_per_minute = 6
    max_in_10s = 12
    # proposals waiting in all
    waiting_max = 300

    [names]
    # show who made and last changed each label
    # (default: publish_annotators of catalog.toml)
    publish_annotators = false
    # "(proposed by NAME)" in the note of a new object accepted;
    # false: "a visitor"
    publish_proposers = true
    # names withdrawn on their owner's request, shown as "a visitor":
    # ["Jane Doe"]
    withdrawn = []
    ```

Next: [give the roles](roles.md#give-a-role), or read what a [public site](../security.md) asks of you.
