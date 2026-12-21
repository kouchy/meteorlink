# MeteorLink Catalog

A site to browse, replay and download recorded datasets. It never writes in the data: what the site writes (the
labels proposed, the descriptions, the thumbnails, the settings, the videos made on request) goes in the catalog
folder or its cache, a request never carries a path, and the data folders can be mounted read-only.

To set up a server from nothing, follow [Install a Catalog server](../install-catalog.md) first. These pages are the
reference:

| To | Read |
|---|---|
| write the descriptions of the datasets, declare a version, check and index | [Describe the datasets](describe.md) |
| know what the pages show: timelines, map, viewer, search, thumbnails | [What visitors see](site.md) |
| know what a visitor can take away, and the limits | [Downloads](downloads.md) |
| know what each role of the team may do, what a visitor may do, how proposals of labels reach the team | [Roles of the team](roles.md) |
| sign the team in through the LDAP, give roles, set up the front server | [Accounts and the front server](accounts.md) |
| edit descriptions on the pages, change the limits of the site | [Administration](administration.md) |
| receive the labels of the visitors and decide them | [Proposals of labels](proposals.md) |
| run FMDT again on a session, with other settings | [The runner of the requests](runner.md) |
| look up an address of the site, or what protects the data | [Addresses and protections](served.md) |
| open RMS nights or video files as datasets, or read the files in Python | [Formats it reads](readers.md) |
| follow what the site does | [The logs of the Catalog](../catalog-logs.md) |
| decide whether it is safe to open to the Internet | [Security](../security.md) |
