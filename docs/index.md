---
title: MeteorLink
hide: [navigation, toc]
---

# MeteorLink

**Record meteor cameras through the night, review what was detected, and publish the recordings as citable
datasets.** MeteorLink is two web applications that share one Python package and one interface:

<div class="grid cards" markdown>

-   :lucide-telescope: **MeteorLink Campaign**

    ---

    On the machine at the telescope: start, watch and stop a whole night of acquisition with real-time meteor
    detection (FMDT), then review the detections and label them, several people at once.

    [:lucide-arrow-right: Use Campaign](users/campaign.md)

-   :lucide-library: **MeteorLink Catalog**

    ---

    On a server: browse the recorded nights as datasets, watch them in the viewer, download them, propose labels,
    and cite a dataset by its address, its fingerprint and its version.

    [:lucide-arrow-right: Use the Catalog](catalog.md)

-   :lucide-hard-drive: **Data on disk**

    ---

    How a night is stored, the formats of the frames and of the detection logs, and the Python package that reads
    them, with or without MeteorLink.

    [:lucide-arrow-right: The folder of a night](users/night-layout.md)

-   :lucide-code: **Contribute**

    ---

    The technical choices, the layout of the code, each module, the tests and the local demos that run without a
    camera.

    [:lucide-arrow-right: Developer guide](dev/index.md)

</div>

!!! note "Status"
    MeteorLink is in **beta**. It recorded the Geminids 2026 from a Basler camera on an Ubuntu 26.04 mini PC. This
    documentation is being written: pages marked *to be written* give their plan.
