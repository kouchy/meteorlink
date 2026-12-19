# Security of the Catalog

!!! todo "To be written"
    Why MeteorLink Catalog can be opened to the public, and what it relies on. Plan:

    - **Nothing is written in the data**: readers open files for reading only; the site writes only in its own
      folder and its cache, both refused inside the data.
    - **A request names ids, never a path**; a file is asked by its name and compared with the files of the
      session; links leading out of a session are refused.
    - **What is not public does not exist** for a visitor: no list, no address, no error tells it apart.
    - **Accounts**: the login comes from the front server (LDAP); roles in `roles.yaml`; every write is checked by
      the server, not by the page; the development roles exist only with `--dev-roles`.
    - **Bounded work**: decoding, sessions, caches, downloads and proposals per place and per day, slow downloads
      cut.
    - **Privacy**: no address in the logs (keyed hashes), logs readable by the catalog's group only.
    - **What the front server must do**: HTTPS, connection limits, timeouts, `X-Real-IP`.
    - The security reviews made so far, and how a new route is protected by default.

    Until then: the [Catalog reference](../catalog.md#what-protects-the-data-and-the-site).
