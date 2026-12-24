# MeteorLink Catalog

A web site where recorded nights are browsed, replayed, downloaded and cited. Anyone may visit it; the people of your
organisation sign in to describe the data and to decide what visitors propose.

![The home page of the Catalog: figures of the whole site, the timeline of the datasets, then the map of the places](../../assets/screens/catalog-home-light.webp#only-light){ width="100%" }
![The home page of the Catalog: figures of the whole site, the timeline of the datasets, then the map of the places](../../assets/screens/catalog-home-dark.webp#only-dark){ width="100%" }

The pictures of these pages come from a demonstration, with made-up data: the badge *DEMO* and the button *Visitor* of
its header are not on a real site.

## You are…

=== "A visitor"

    You want to see meteors, or to use the data. You need a browser, nothing else.

    - [Visit the site](visit.md): find a dataset, a meteor, and look at it.
    - [Download](downloads.md): one meteor, a video, or a whole night.
    - [Propose labels](proposals.md): mark what you see and send it to the team.

=== "The person who publishes"

    You have recordings and want others to use them.

    - [Publish a dataset](describe.md): describe it, check it, put it online.
    - [Versions](versions.md): make it citable for good.
    - [Run the detection again](runner.md), with other settings.

=== "The administrator"

    You run the server.

    - [Install a Catalog server](../install-catalog.md), first.
    - [Roles](roles.md): who may do what.
    - [Accounts](accounts.md): sign people in with your directory.
    - [Settings and administration pages](administration.md).
    - [Logs](../catalog-logs.md) and [security](../security.md).

## Four words to know

The picture reads from left to right: a campaign and an event gather datasets, a dataset holds sessions.

![A campaign and an event lead to a dataset, which holds one session per night](../../assets/diagrams/catalog-words.svg){ width="100%" }

| Word | What it is | Its address |
|---|---|---|
| **Dataset** | one camera, one format, one licence. It is what a publication cites | `/d/<dataset>` |
| **Session** | one continuous recording of a dataset: a night, a flight | `/d/<dataset>/<session>` |
| **Campaign** | who observed, where and when. Optional | `/c/<campaign>` |
| **Event** | what was observed: a shower and its year, a fireball. Optional | `/e/<event>` |

!!! success "The recordings are never modified"
    The site only reads them. Everything it writes goes to a folder of its own, the **catalog folder**
    ([what it holds](describe.md#the-catalog-folder)).

## The three places where things happen

| Where | What you do there | Who |
|---|---|---|
| The pages of the site | browse, replay, download, propose labels | everyone |
| The same pages, signed in | describe a dataset, choose its thumbnail, declare a version, run the detection again | the team |
| A terminal on the server | `./catalog.py check`, `index`, `fingerprint`, `run-requests` | the administrator |

How it works inside is for developers: [Inside the Catalog](../../dev/catalog-internals.md),
[its HTTP API](../../dev/catalog-api.md).
