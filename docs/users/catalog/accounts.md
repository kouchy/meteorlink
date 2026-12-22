# Accounts and the front server

The catalog never sees a password. The front server that carries HTTPS signs people in against
the LDAP directory of your organisation and passes the login in a header it sets itself, after removing any header of that name the
visitor sent; the catalog listens on this machine only and takes that header only from a connection of this machine.
`meteorlink/catalog/accounts.py` does the rest, from the table `[accounts]` of `catalog.toml` (which the site never
writes):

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

**The name of an account.** The LDAP gives a login, not the name a person wants to be known by: an account gives
itself its first and last name, or a pseudonym, in the menu of its account (the header). It is the name written with
the labels it proposes that are accepted ("(proposed by NAME)"), else its login, and the box of a proposal says
so and offers to give one before sending. Kept in `people.json` of the catalog folder (`people.dev.json` with
`--dev-roles`); each change in the audit log (`POST /api/me/name`). A name is compared as written (NFKC, invisible
characters out, spaces and case aside): it may not be the login, the chosen name or the name in the directory of
someone else who has an account, nor may a visitor propose under one (the members of the groups are read once at start, in
the background). Its parentheses close, one level: it is written as "(proposed by NAME)", and a credit is always
found to be masked, even an older one with parentheses that do not close.

*Administration > Accounts and roles* also lists **who is in the groups** of the roles (those of `roles.yaml` and the
three `meteorlink_*`), with their names when `users_base` is given and the role each one gets; read from the
directory at most every ten minutes (*Read again*: now).

**A simulated directory for the demonstration.** With `serve --dev-roles`, `directory.dev.yaml` in the catalog folder
is loaded into an LDAP directory in memory (ldap3, with the usual structure: `posixGroup` entries and `memberUid`) and searched by the very
functions that will search the real one. The menu of the role then also offers its accounts: signed in as one of
them (header `X-Catalog-Login`, said by the page), the role comes from `roles.dev.yaml` and the groups of the account,
as on the real site; the audit log names the login. Without the file, the menu offers the roles only.

```yaml
# directory.dev.yaml
users:                               # login: name
  jdoe: Jane Doe
  asmith: Alice Smith
groups:                              # cn: [logins]
  meteorlink_admin: [jdoe]
  meteorlink_annotator: [asmith]
```

`roles.yaml`, in the catalog folder, gives the roles to logins and to groups (comments allowed); a login takes the
highest of its own and of its groups (an account in several groups takes the one with the most rights), and one in
none is a reader, as a visitor. The groups made for it in the LDAP are `meteorlink_annotator`,
`meteorlink_validator` and `meteorlink_admin`; *Administration > Accounts and roles* adds them in one click, and
changes the file there (the file before kept as `roles.yaml.bak`, comments kept):

```yaml
roles:
  admin:     {users: [jdoe], groups: [meteorlink_admin]}        # the settings of the site, the roles, the downloads, the audit log
  validator: {groups: [meteorlink_validator]}                   # descriptions, thumbnails, proposals, FMDT again on a session
  annotator: {groups: [meteorlink_annotator]}                   # proposes labels under the login, with the limits of an account
```

| may | visitor | annotator | validator | admin |
|---|---|---|---|---|
| read, download within the limits of an address, propose labels with a name | ✓ | ✓ | ✓ | ✓ |
| propose under the login, with the limits of an account | | ✓ | ✓ | ✓ |
| edit the descriptions (on the pages), choose thumbnails, decide proposals, run FMDT again | | | ✓ | ✓ |
| the settings of the site, the roles, the downloads, the audit log | | | | ✓ |
| declare a version of a dataset (its recordings as they are, to be cited) | | | | ✓ |

Each role has a colour; what a role adds to a page is drawn with a line of that colour and a badge with its name, so
that an authenticated user sees what a visitor does not.

The file is read again when it changes; one that cannot be used is never taken (the last good one stays, its error is
shown to the admins on `/admin`, *Accounts*). The groups of a login are kept 10 minutes; when the directory does not
answer, the login has its own roles only, and the admins see why. `ldap3` and `ruamel.yaml` read the directory and the
roles (`python3-ldap3`, `python3-ruamel.yaml` on Ubuntu; requirements.txt): without them every account is a reader,
the rescue admin excepted, and the server says so when it starts. `--dev-roles` and `[accounts]` never go together.
The audit log names the login that acted.

**What an account sees.** A dataset whose `visibility` is a list of groups exists for the accounts of one of these
groups and for the admins, and for nobody else: not in the lists, the timeline, the search, its files, its frames,
nor by its fingerprint (`/h/`) or a guessed address (404). The rule is one function (`web._visible`), and every
request goes through the view of the catalog it may see (`Handler.cat()`). With `--dev-roles` (anyone may say admin)
only the public datasets exist.

**Trust.** The login is taken from a connection of this machine only, and, with `proxy_secret_file`, only when the
front server sends that secret in `X-Catalog-Proxy`. Without it any process or account of the machine, and any
visitor if the front server passes their own header on (nginx does by default), could say any login: the server
refuses to start with `[accounts]` and no `proxy_secret_file`, unless `no_proxy_secret = "any process of this machine
may say any login"` says it in words (a test machine). The groups are as trustworthy as the way to the directory: `ldap://` is not
encrypted; `ldaps://` with `ldap_ca` is checked. When the directory fails, nobody asks it again for a minute (the groups
known before are used, else none) and one search at a time is made for a login, so a slow directory never holds every
request; a login whose own role is already the highest is never looked up. Group names are compared without case, as
LDAP does; logins as written: make the front server give the `uid` of the entry, not what the user typed.

**The front server** (tried by the review on Apache 2.4 with these modules, not yet on a production server):
the session must be known on every path (the role is asked by `/api/...`), and a POST comes from the address of the
site, so give `url` in `catalog.toml` (the Origin of the page is compared with it) or keep the Host
(`ProxyPreserveHost On`; nginx: `proxy_set_header Host $host`).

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

`RequestHeader set ... env=REMOTE_USER` does not work (REMOTE_USER is not in the environment there); `expr=` does.
