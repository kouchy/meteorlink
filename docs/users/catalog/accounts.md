# Accounts

Your people sign in with the account they already have in the directory (LDAP) of your organisation. The Catalog never
sees a password.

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

You need a front server with HTTPS (Apache in the example below), a directory, and the packages `python3-ldap3` and
`python3-ruamel.yaml`, set up by the installer.

## 1. Tell the Catalog about the directory

In `catalog.toml`:

```toml
[accounts]
header = "X-Remote-User"                        # the header the front server sets
ldap = "ldap://ldap.example.org"                # the groups of a login: posixGroup entries with memberUid = the login
groups_base = "ou=Groups,dc=example,dc=org"     # (the directory gives no memberOf; an anonymous search is enough)
rescue_admin = "jdoe"                           # always an admin, whatever roles.yaml says: nobody is ever locked out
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

`rescue_admin` is an admin whatever happens to the roles: put your own login.

## 2. Give the roles

In `roles.yaml`, or on the page **Administration → Accounts and roles**:

```yaml
roles:
  admin:     {users: [jdoe], groups: [meteorlink_admin]}
  validator: {groups: [meteorlink_validator]}
  annotator: {groups: [meteorlink_annotator]}
```

The three `meteorlink_*` groups are a suggestion of names to create in the directory; the page adds them in one click. A
change is taken without a restart; the groups of a person are read again after 10 minutes.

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

## 4. Check

Start the Catalog and read what it prints: it names what is missing (the secret, a package, the encryption of the
directory). Then sign in: your name and your role are at the top of the page.

| You see | Why |
|---|---|
| it refuses to start | `[accounts]` without `proxy_secret_file` |
| everyone is a reader | `python3-ldap3` or `python3-ruamel.yaml` is missing |
| a person does not have the role of a group | the group was just changed (10 minutes), or the directory does not answer: *Accounts and roles* says it |

!!! warning "Use `ldaps://`"
    With `ldap://`, the answers of the directory travel unprotected: someone on the network could give themselves a role.
    With `ldaps://` and `ldap_ca`, they are checked.

To try the roles without a directory: [Tests and local demos](../../dev/testing.md). The exact rules:
[Inside the Catalog](../../dev/catalog-internals.md#accounts-and-trust).
