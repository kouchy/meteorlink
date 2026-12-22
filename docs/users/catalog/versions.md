# Versions

A publication cites a dataset; years later, a reader must know that the recordings are still the same. A **version** says
so.

## Declare one

1. Compute the fingerprints. It reads every recording once, about an hour per night on 8 cores; you may stop it and start
   it again:

    ```bash
    ./catalog.py fingerprint CATALOG
    ./catalog.py index CATALOG
    ```

2. On the page of the dataset, signed in as an admin, click **Declare a version** and say in a line what it holds: "First
   release: the two nights."

The version gets a number, a date and an address of its own, `https://SITE/d/gem26-b12/v1`. Cite that one.

By hand, `./catalog.py check CATALOG` prints the `[[versions]]` block to paste in the file of the dataset.

## What is a fingerprint?

A long number computed from every frame and its time (a SHA-256). Two recordings with the same fingerprint are the same.

| You… | The fingerprint |
|---|---|
| copy, move or compress the files | stays the same |
| label meteors, correct the description | stays the same |
| add a night, or change a single frame | changes |

## When the recordings change

A version stays for good. If you add a night, the page says that the recordings changed since version 1: compute the
fingerprints again and declare version 2. The page of version 1 says what changed since.

How it is computed: [the fingerprint, step by step](../../dev/catalog-internals.md#the-fingerprint).
