---
title: MeteorLink
hide: [navigation, toc]
---

# MeteorLink

**Record meteor cameras through the night, review what was detected, and publish the recordings as citable
datasets.** MeteorLink is two web applications that share one Python package and one interface.

<div class="ml-carousel" role="region" aria-roledescription="carousel" aria-label="Screenshots of MeteorLink" tabindex="0">
<div class="ml-viewport"><div class="ml-slides">
<figure class="ml-slide" role="group" aria-roledescription="slide" data-title="Campaign: The night as it goes"><img src="assets/screens/campaign-monitor.webp" alt="The Monitor tab of MeteorLink Campaign during a night: tiles of the camera, the disk, FMDT, the meteors, the clock, the GPS, and curves of the last hours" width="1440" height="900" loading="eager"><figcaption><b><span class="ml-tag">Campaign</span>The night as it goes</b>Camera and disk rates, losses, what FMDT detects, the hours of recording left on the disk, the clock on the GPS: refreshed every 5 s, on any phone or laptop on the Wi-Fi of the machine.</figcaption></figure>
<figure class="ml-slide" role="group" aria-roledescription="slide" data-title="Campaign: Replay and labelling"><img src="assets/screens/campaign-viewer.webp" alt="The replay of a recorded night: a star field with a labelled meteor, the timeline of the detections and of the labels underneath" width="1440" height="900" loading="lazy"><figcaption><b><span class="ml-tag">Campaign</span>Replay and labelling</b>Any recorded night, frame by frame: the meteors FMDT found are on the timeline, and the ground truth is labelled by hand, by several people at once.</figcaption></figure>
<figure class="ml-slide" role="group" aria-roledescription="slide" data-title="Campaign: Disks and folders"><img src="assets/screens/campaign-machine.webp" alt="The Disks and folders section of the Machine tab: two folders of the nights and three external disks with their state and free space" width="1440" height="900" loading="lazy"><figcaption><b><span class="ml-tag">Campaign</span>Disks and folders</b>Where the nights are recorded and read: external disks mounted from the page, automatically if you wish, and folders chosen with a browser, found again wherever the disk is mounted.</figcaption></figure>
<figure class="ml-slide" role="group" aria-roledescription="slide" data-title="Catalog: Every dataset at a glance"><img src="assets/screens/catalog-home-light.webp#only-light" alt="The home page of MeteorLink Catalog: counters, a timeline of the campaigns and datasets from 2024 to 2026, and a map of the places" width="1440" height="900" loading="lazy"><img src="assets/screens/catalog-home-dark.webp#only-dark" alt="The home page of MeteorLink Catalog: counters, a timeline of the campaigns and datasets from 2024 to 2026, and a map of the places" width="1440" height="900" loading="lazy"><figcaption><b><span class="ml-tag">Catalog</span>Every dataset at a glance</b>The published datasets on a timeline and a map: campaigns, showers, cameras on the ground, in a plane, on a balloon or in orbit.</figcaption></figure>
<figure class="ml-slide" role="group" aria-roledescription="slide" data-title="Catalog: A citable dataset"><img src="assets/screens/catalog-dataset-light.webp#only-light" alt="The page of a dataset: a thumbnail with a meteor, counters, the sessions, the versions with their fingerprints, and how to cite it" width="1440" height="900" loading="lazy"><img src="assets/screens/catalog-dataset-dark.webp#only-dark" alt="The page of a dataset: a thumbnail with a meteor, counters, the sessions, the versions with their fingerprints, and how to cite it" width="1440" height="900" loading="lazy"><figcaption><b><span class="ml-tag">Catalog</span>A citable dataset</b>Its sessions, its versions and their fingerprints, how to cite it, and what its licence allows, in plain words.</figcaption></figure>
<figure class="ml-slide" role="group" aria-roledescription="slide" data-title="Catalog: The viewer"><img src="assets/screens/catalog-viewer-light.webp#only-light" alt="The viewer of a session in the Catalog: a star field with a labelled meteor and the timeline of the labels" width="1440" height="900" loading="lazy"><img src="assets/screens/catalog-viewer-dark.webp#only-dark" alt="The viewer of a session in the Catalog: a star field with a labelled meteor and the timeline of the labels" width="1440" height="900" loading="lazy"><figcaption><b><span class="ml-tag">Catalog</span>The viewer</b>The same player as Campaign, in anyone's browser: the published labels, and labels of your own to propose to the team.</figcaption></figure>
</div></div>
<button type="button" class="ml-prev" aria-label="Previous screenshot">&#8249;</button>
<button type="button" class="ml-next" aria-label="Next screenshot">&#8250;</button>
<div class="ml-dots"></div><div class="ml-live" aria-live="polite"></div>
</div>


<div class="grid cards ml-two" markdown>

-   :lucide-telescope: **MeteorLink Campaign**

    ---

    On the machine with the camera(s): start, watch and stop a whole night of acquisition with real-time meteor
    detection ([FMDT](https://github.com/alsoc/fmdt)), then review the detections and label them, several people at once.

    [:lucide-arrow-right: Use Campaign](users/campaign/index.md)

-   :lucide-library: **MeteorLink Catalog**

    ---

    On a server: browse the recorded nights as datasets, watch them in the viewer, download them, propose labels,
    and cite a dataset by its address, its fingerprint and its version.

    [:lucide-arrow-right: Use the Catalog](users/catalog/index.md)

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

## Start here

=== "Try it, no camera"

    ```bash
    git clone https://github.com/kouchy/meteorlink && cd meteorlink
    dev/run.sh                      # http://127.0.0.1:8765/
    ```

    The real page of MeteorLink Campaign, with a simulated night that grows with the clock, its meteors and its
    labels. Nothing is installed; `dev/run.sh --scenario running` (or `finished`, `idle`, `problems`) picks the
    situation. More: [Tests and local demos](dev/testing.md#local-demos).

=== "Install the field machine"

    ```bash
    install/install.sh --check                  # where the machine stands; changes nothing
    install/install.sh --profile campaign       # asks before each step
    ```

    Ubuntu 26.04, one or several cameras, a disk with room for the nights, and a GPS receiver if there is no
    Internet in the field: [Install the field machine](users/install-campaign.md).

=== "Publish datasets"

    ```bash
    install/install.sh --profile catalog
    ./catalog.py check ~/catalog && ./catalog.py index ~/catalog
    ```

    Two small files describe a dataset; the site never writes in the recordings:
    [Install a Catalog server](users/install-catalog.md).

=== "Read the data in Python"

    ```python
    from meteorlink.recording import formats

    s = formats.open_session("/data/nights/2026-12-13/East")   # the folder of a camera in a night
    pix = s.pixels(0)               # the first frame, as 16-bit values
    ```

    No server needed: [The Python package](users/python.md).

!!! note "Status"
    MeteorLink is in **beta**: it recorded its first campaign in December 2026, with a Basler camera on an Ubuntu
    26.04 mini PC. Webcams have their driver too, and other cameras can be added: [Cameras](users/cameras.md). New words are in the [Glossary](users/glossary.md).
