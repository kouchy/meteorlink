# MeteorLink Catalog

A web site where recorded nights are browsed, replayed, downloaded and cited. Anyone may visit it; the people of your
organisation sign in to describe the data and to decide what visitors propose.

![The home page of the Catalog](../../assets/screens/catalog-home-light.webp#only-light){ width="100%" }
![The home page of the Catalog](../../assets/screens/catalog-home-dark.webp#only-dark){ width="100%" }

## You are…

=== "A visitor"

    You want to see meteors, or to use the data.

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

```mermaid
flowchart LR
  C["Campaign<br/><i>who observed, where, when</i>"] --> D["Dataset<br/><i>one camera, one licence, one address</i>"]
  E["Event<br/><i>a shower, a fireball</i>"] --> D
  D --> S1["Session<br/><i>one night</i>"]
  D --> S2["Session<br/><i>another night</i>"]
```

A **dataset** is what a publication cites. It holds **sessions**, one per continuous recording. A **campaign** and an
**event** gather datasets, by who made them and by what they saw.

!!! success "The recordings are never modified"
    The site only reads them. Everything it writes goes to a folder of its own.

How it works inside is for developers: [Inside the Catalog](../../dev/catalog-internals.md),
[its HTTP API](../../dev/catalog-api.md).
