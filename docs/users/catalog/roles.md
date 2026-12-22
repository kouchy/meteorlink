# Roles

What each role may do on the site, what a visitor may do, and how the labels of the visitors reach the validators.
Module `meteorlink/catalog/accounts.py`; its configuration (the LDAP, the front server) is in
[Accounts and the front server](accounts.md).

The Catalog never sees a password. The front server (Apache or nginx, the one with HTTPS) signs people in against
the LDAP of the organisation and passes the login in a header. `roles.yaml`, in the catalog folder, gives roles to
logins and to LDAP groups; a login takes the **highest** of its own role and the roles of its groups.
`rescue_admin` in `catalog.toml` is always an admin, so that nobody is ever locked out.

| Role | Who |
|---|---|
| **visitor** | anybody without an account |
| **reader** | an account in no role: reads as a visitor, sees the datasets of its groups, has the limits of an account |
| **annotator** | proposes labels under the account (the logins and groups `roles.yaml` gives it, e.g. the LDAP group `meteorlink_annotator`, added in one click on *Accounts and roles*) |
| **validator** | publishes: descriptions, thumbnails, decisions on proposals, FMDT again on a session |
| **admin** | everything, and the settings of the site, the roles, the downloads and the audit log |

## Who may do what

The server checks one table, `accounts.CAN`: for each action, the lowest role that may do it (a higher role may
too). The page shows the same table on *Administration > Accounts and roles*.

| Action (`CAN` key) | visitor | reader | annotator | validator | admin |
|---|:-:|:-:|:-:|:-:|:-:|
| `propose`: propose labels to the validators under a name (a visitor: within the limits of an address; a reader: those of an account) | ✓ | ✓ | ✓ | ✓ | ✓ |
| `propose_signed`: propose under the account, with the limits of an account | | | ✓ | ✓ | ✓ |
| `review`: decide the proposals; see the queue of the computations and their tracks | | | | ✓ | ✓ |
| `describe`: change the descriptions of the datasets and their thumbnails | | | | ✓ | ✓ |
| `fmdt`: ask FMDT again on a session, with other settings | | | | ✓ | ✓ |
| `version`: declare a version of a dataset, to be cited | | | | | ✓ |
| `admin`: the settings of the site, the roles, the downloads, the audit log | | | | | ✓ |

Besides this table:

- everybody may read, and download within the daily limits (an account has its own limits:
  [Settings](administration.md#settings));
- any account signed in may give itself a name (first and last name, or a pseudonym), written with the labels it
  proposes instead of its login;
- a dataset whose `visibility` is a list of groups exists only for the accounts of these groups and for the admins.
  Its requests, runs and proposals are hidden in the same way, even from a validator of another group.

Every change made from the site is written in the [audit log](../catalog-logs.md#the-audit-log), with the login.

!!! info "Development roles"
    `catalog.py serve CATALOG --dev-roles` lets the page choose its role, and reads a simulated directory
    (`directory.dev.yaml`) and `roles.dev.yaml` instead of LDAP. Anybody may then say admin: only the public
    datasets exist, and the site uses `settings.dev.yaml`. It never runs together with `[accounts]`.
    See [Tests and local demos](../../dev/testing.md).

## The visitor's own labels

In the viewer of a session, the *Mine* bar lets anybody make **their own labels**, with the same tools as the Replay
of MeteorLink Campaign (`static/catalog/layer.js`).

- They are kept **in this browser only** (IndexedDB), one set per session, and never sent to the server unless
  proposed. A private window may keep nothing.
- Undo and redo keep the last 200 changes of the session.
- They start from nothing or from a copy of the published labels.
- *Export* saves them to a file (`meteorlink-catalog-labels`); importing a file brings them back. A file of another
  session is refused.

## Proposals of labels

**Propose…** in the *Mine* bar sends these labels to the validators. It is the only thing the public writes, and it exists
only where someone can read it (accounts, or `--dev-roles`). Module `meteorlink/catalog/proposals.py`; details and
limits in [Proposals of labels](proposals.md).

- **Who.** A visitor or a reader proposes under a name or pseudonym (1 to 40 characters). It may not be the login or
  the name of someone who has an account. An annotator, a validator or an admin proposes under the account.
- **What may come with it.** An e-mail address, so that the validators can thank them, and a comment. Both are seen by the
  validators and the admins only, never published, never in the audit log.
- **What is kept.** One small JSON file in `proposals/` of the catalog folder. Only checked fields are kept: the
  dataset, the session, the name, and the objects (class, frames, points, times, a note of one line). The address of
  the visitor is not kept, only a keyed hash, to count the proposals of one place.
- **Limits.** Per day and per place or account (`proposals.visitor_daily`, `proposals.account_daily`), per name and
  per place while they wait, in all (`proposals.waiting_max`), and a check that the objects look like a real night.
  When the queue is full, the labels stay in the browser.

The validators and admins see the queue on *Administration > Proposals*: each proposal, its **Differences** with the
published ground truth, and a view **In the viewer**. They decide **object by object**, as in a merge (`y` / `x` in
the viewer), or all at once (*Accept all*, *Refuse all*). Objects already published need no decision.

```mermaid
stateDiagram-v2
  [*] --> waiting: Propose…
  waiting --> waiting: some objects decided, others left
  waiting --> accepted: every object decided, one at least accepted (or Accept all)
  waiting --> refused: every object refused (or Refuse all)
  accepted --> refused: Refuse all, or every object refused
  refused --> accepted: Accept all, or one object accepted
  accepted --> waiting: a decision taken back
  refused --> waiting: a decision taken back
  waiting --> [*]: Remove
  accepted --> [*]: Remove
  refused --> [*]: Remove
```

A file of the queue that cannot be read is listed as *unreadable*: it counts as waiting, and can only be removed.

**The Catalog never writes the data.** A decision here is a mark on the proposal. The labels themselves are written
where the ground truth is written: a validator downloads the proposal (**File**, with the decision of each object) and
opens it with *Proposal…* in the Replay of MeteorLink Campaign (see
[Labels proposed from the Catalog](../multi-user.md#labels-proposed-from-the-catalog)). Each step is in the audit log.
