# Accounts

Your people sign in with the account they already have in the directory (LDAP) of your organisation. The Catalog never
sees a password: a front server checks it, and tells the Catalog who it is.

```mermaid
sequenceDiagram
  participant P as Person
  participant F as Front server (HTTPS)
  participant L as Directory (LDAP)
  participant C as Catalog
  P->>F: login and password
  F->>L: are they right?
  L-->>F: yes
  F->>C: the login, and a secret they share
  C->>L: which groups is this login in?
  C-->>P: the page, with the role of these groups
```

You need a front server with HTTPS (Apache in the example below), a directory, and the package `python3-ldap3`, set up by
the installer. Four steps:

| Step | Where | What |
|---|---|---|
| 1 | `catalog.toml` | say which header carries the login, and where the directory is |
| 2 | `roles.toml`, or the site | say who is annotator, validator, admin |
| 3 | the front server | sign people in, pass their login and the secret |
| 4 | the site | check what it says when it starts |

!!! tip "On a new server, the first page does step 1"
    Tick **People sign in, through the front server (nginx, Apache)** on the page of the first installation
    ([Install a Catalog server](../install-catalog.md)): it asks for the login of the first admin, the header and the
    directory, writes `[accounts]` and makes the secret `proxy.secret` itself. Steps 2 to 4 remain.

## 1. Tell the Catalog about the directory

In `catalog.toml`:

```toml
[accounts]
header = "X-Remote-User"                        # the header the front server sets
ldap = "ldap://ldap.example.org"                # the groups of a login: posixGroup entries with memberUid = the login
groups_base = "ou=Groups,dc=example,dc=org"     # (the directory gives no memberOf; an anonymous search is enough)
rescue_admin = "jdoe"                           # always an admin, whatever roles.toml says: nobody is ever locked out
proxy_secret_file = "proxy.secret"              # a secret (16+ characters, chmod 600) the front server sends in X-Catalog-Proxy
ldap_ca = "/etc/ssl/certs/lab-ca.pem"           # with ldaps://: the directory is checked (else its answers are not authenticated)
login_url = "/login"                            # where the front server signs in and out (links in the header of the page)
logout_url = "/logout"
users_base = "ou=Users,dc=example,dc=org"       # optional: the names of the members (posixAccount uid=<login>, cn or displayName)
```

Make the shared secret, a file only the Catalog reads:

```bash
(umask 077; openssl rand -hex 32 > CATALOG/proxy.secret)
```

Three keys deserve a word:

- `rescue_admin` is an admin whatever happens to the roles: put your own login.
- `proxy_secret_file` is required. Without the secret, any program of the machine could say any login; the Catalog
  refuses to start, unless you write the sentence it then prints (`no_proxy_secret = "..."`), which says you accept it.
- `[accounts]` is read when the site starts: restart the service after a change. It cannot be changed from the site.

## 2. Give the roles

In `roles.toml`, or on the page **Administration → Accounts and roles**:

```toml
[admin]
users = ["jdoe"]
groups = ["meteorlink_admin"]
[validator]
groups = ["meteorlink_validator"]
[annotator]
groups = ["meteorlink_annotator"]
```

The three `meteorlink_*` groups are a suggestion of names to create in the directory; on the page, the button
**+ meteorlink_admin** (and the two others) writes it in the card of its role. A change is taken without a restart; the
groups of a person are read again after 10 minutes. More: [Give a role](roles.md#give-a-role).

## 3. Set up the front server

It signs people in, and passes their login to the Catalog. It must **remove these headers from what visitors send**, else
anyone could say they are admin. An example for Apache 2.4, tried on a test machine, not yet on a production server:

??? example "Apache"
    ```apache
    # mod_authnz_ldap, mod_auth_form, mod_session_cookie, mod_session_crypto, mod_headers, mod_proxy_http
    ProxyPreserveHost On
    RequestHeader unset X-Remote-User early
    RequestHeader unset X-Catalog-Proxy early
    RequestHeader set X-Remote-User "expr=%{REMOTE_USER}"
    RequestHeader set X-Catalog-Proxy "the secret of proxy.secret"
    RequestHeader set X-Real-IP "expr=%{REMOTE_ADDR}"   # SET, never passed on: the limits per address count on it
    RequestHeader unset X-Forwarded-Proto early        # give url in catalog.toml instead
    RequestHeader unset X-Catalog-Role early
    RequestHeader unset X-Catalog-Login early
    RequestReadTimeout header=10-20,MinRate=500 body=10,MinRate=500   # mod_reqtimeout: a slow body never holds the catalog
    LimitRequestBody 8388608                            # a proposal of labels: 6 MB at most
    # and MaxRequestWorkers (mpm) to bound the connections: the catalog makes a thread for each
    <LocationMatch "^/(?!dologin|login)">
      AuthType form
      AuthName meteorlink
      AuthFormProvider ldap
      AuthLDAPURL "ldaps://ldap.example.org/ou=Users,dc=example,dc=org?uid"
      AuthLDAPRemoteUserAttribute uid           # the uid of the entry, whatever case was typed
      Session On
      SessionCookieName session path=/;Secure;HttpOnly;SameSite=Strict
      SessionCryptoPassphrase "a long secret"    # mandatory: else the cookie holds the password in clear
      SessionMaxAge 28800
      <If "%{HTTP_COOKIE} =~ /(^|;) *session=./"> Require valid-user </If>
      <Else> Require all granted </Else>         # a visitor without a session: public, no login
    </LocationMatch>
    # /login: the form of mod_auth_form (AuthFormLoginRequiredLocation, /dologin: its handler); /logout: SessionMaxAge -1
    ```

    `RequestHeader set ... env=REMOTE_USER` does not work: use `expr=`, as above.

For a site without accounts, `system/nginx-catalog.conf` is an example for nginx.

What the front server must do, whatever it is:

| It must | Why |
|---|---|
| remove `X-Remote-User`, `X-Catalog-Proxy`, `X-Catalog-Role` and `X-Catalog-Login` from what visitors send | else a visitor says who they are |
| set the login header only after it checked the password | the Catalog believes it |
| send the secret in `X-Catalog-Proxy` | the Catalog takes a login only with it |
| set `X-Real-IP` itself | the limits per visitor count on it |
| reach the Catalog on `127.0.0.1` | a login is taken from this machine only |

## 4. Check

Start the Catalog and read what it prints: it names what is missing (the secret, a package, the encryption of the
directory). Then sign in: your name and your role are at the top of the page.

| You see | Why |
|---|---|
| it refuses to start: *proxy_secret_file is needed* | `[accounts]` without `proxy_secret_file` |
| *WARNING: ldap3 is missing*; the members of a group are readers | the package `python3-ldap3` is not installed |
| *NOTE: … is not encrypted* | the directory is read with `ldap://`: see below |
| a person does not have the role of a group | the group was just changed (10 minutes), or the directory does not answer: **Accounts and roles** says it, and **Read again** asks it now |
| you are signed in, and still a visitor | the front server does not send the secret, or not the header named by `header` |

!!! warning "Use `ldaps://`"
    With `ldap://`, the answers of the directory travel unprotected: someone on the network could give themselves a role.
    With `ldaps://` and `ldap_ca`, they are checked.

To try the roles without a directory: [Tests and local demos](../../dev/testing.md). The exact rules:
[Inside the Catalog](../../dev/catalog-internals.md#accounts-and-trust).
