# Versions

A publication cites a dataset; years later, a reader must know that the recordings are still the same. A **version** says
so: it freezes the fingerprint of every session, at a date, under an address that never changes.

The picture shows the whole life of a dataset. The first row is done once; the second each time the recordings change.

![A dataset is described, indexed, fingerprinted, then version 1 is declared; when the recordings change, version 2](../../assets/diagrams/catalog-dataset-life.svg){ width="100%" }

## Declare one

1. **Compute the fingerprints**, on the server. It reads every recording once: count about an hour for a night of a
   1920 × 1200 camera, on 8 cores. You may stop it and start it again, it goes on where it stopped:

    ```bash
    ./catalog.py fingerprint CATALOG
    ./catalog.py index CATALOG
    ```

    A file changed less than 5 minutes ago is left for later: it may still be written.

2. **Open the page of the dataset**, signed in as an admin. The panel **Declare a version** says where the dataset
   stands:

    | The panel says | What to do |
    |---|---|
    | *The fingerprints of its sessions are not all known yet* | step 1 |
    | *No version declared yet*, or *The recordings changed since version N* | click **Declare version N** |
    | *The recordings served are version N: nothing to declare* | nothing |

3. **Say in a line what it holds**, in the dialog ("First release: the two nights."), and confirm with
   **Declare version N**. The page answers *Version N is declared.*

The version gets a number, the date of today (UTC) and an address of its own, `https://SITE/d/gem26-b12/v1`. Cite that
one. It is written at the end of `datasets/<id>.toml` and **cannot be taken back from the site**.

!!! note "Without accounts, or by hand"
    `./catalog.py check CATALOG` prints the `[[versions]]` block to paste at the end of the file of the dataset. Run
    `./catalog.py index CATALOG` after.

## What is a fingerprint?

A long number computed from every frame and its time (a SHA-256). Two recordings with the same fingerprint are the same.

| You… | The fingerprint |
|---|---|
| copy, move or compress the files | stays the same |
| label meteors, correct the description | stays the same |
| rename a session, change the order of the sessions | stays the same (the one of the dataset) |
| add a night, or change a single frame | changes |

The pages show its first 12 characters. The address `https://SITE/h/` followed by these 12 characters (or more) leads to
what has this fingerprint: a session, a dataset or a version.

## When the recordings change

A version stays for good. If you add a night, the tile **Version** of the page says *changed since v1*: compute the
fingerprints again, index, and declare version 2.

The page of a version, `/d/<dataset>/v1`, lists the **Recordings of this version** and says what became of each:

| Chip | Meaning |
|---|---|
| *unchanged, served* | the session served now is exactly the one of this version |
| *changed since* | a session of this name is served, with other frames |
| *no longer served* | the session is no longer in the dataset |

**The dataset now** leads back to what is served today.

How it is computed: [the fingerprint, step by step](../../dev/catalog-internals.md#the-fingerprint).
