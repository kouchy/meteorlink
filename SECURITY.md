# Security

## Reporting a vulnerability

Do not open a public issue. Use the private report of GitHub:
[Report a vulnerability](https://github.com/kouchy/meteorlink/security/advisories/new) (Security tab of the
repository). Say:

- which application (MeteorLink Campaign or MeteorLink Catalog) and which commit (`git rev-parse --short HEAD`);
- how it is served: alone on a private network, or behind a front server, with or without accounts;
- what one can do that one should not, and the steps to see it again.

Never put a real password, key or token in a report, nor data that is not yours. You will get an answer, and credit
in the changelog when the fix is published unless you ask not to be named.

There are no numbered releases yet: fixes go to the default branch, and that is the only version supported.

## What each application is built for

The two applications do not face the same threats. What protects each one, and what does not, is described in the
documentation: [Security](https://kouchy.github.io/meteorlink/users/security/).

- **MeteorLink Campaign** runs on the field machine and is meant for a private network (the Wi-Fi of the campaign).
  It is served in plain HTTP. Without an operator password, everybody who reaches the page can start and stop a
  night: that is its open mode, not a vulnerability. With one, a visitor who is not an operator changing anything
  is one. Do not put Campaign on the Internet.
- **MeteorLink Catalog** is made to be public, behind a front server that carries HTTPS
  (`system/nginx-catalog.conf`). Reading a file outside the catalog, acting with a role one does not have, getting
  past the quotas, or making the site write where it should not are all vulnerabilities.

Out of scope: a machine an attacker already has a shell on, and the third-party programs MeteorLink starts (FMDT,
ffmpeg, the pylon SDK), whose issues go to their own projects.
