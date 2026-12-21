# Several people at once

Both applications are used by several people at the same time, from their own browsers:

- **MeteorLink Campaign** has one dashboard per machine. Everybody on the Wi-Fi of the machine may open it. A
  password separates the people who act (operators) from the people who look (observers). Several operators can
  label the same night at the same time.
- **MeteorLink Catalog** is a public site. The team signs in with the accounts of its organisation (LDAP) and gets a
  role. Visitors make their own labels in their browser and may propose them to the team.

## MeteorLink Campaign: operators and observers

Module `meteorlink/roles.py` (server), `static/app/roles.js` (page).

| Role | May |
|---|---|
| **observer** | look at everything: Monitor, Camera / Replay, logs, frames, clips, downloads |
| **operator** | everything: start and stop a night, change the settings, save labels, change the password |

### Becoming an operator

Everybody who opens the page is an **observer**. To act, click the role button in the header (next to the
notifications), then give the **operator password** and a **name**.

- Several operators may be connected at the same time.
- Two connected operators cannot have the same name. Case and extra spaces are ignored: `Jo` and ` jo ` are the
  same name. A name has 24 characters at most.
- A name stays taken for 2 minutes after its page was last seen (a page in a background tab is slowed down by the
  browser). After that, somebody else may take it, and the old session ends.
- The name **signs the labels** of the ground truth (see [Labelling a night together](#labelling-a-night-together)).
- *Log out* in the same bubble makes the browser an observer again.

The header also shows **how many people are connected**: a page counts while it was seen in the last 15 seconds
(the page asks the status every 5 seconds). Its bubble lists the operators by name, with the time they logged in, and
counts the observers.

### Open mode

When **no password is defined**, everybody can do everything, as before the roles existed. The role button says
`open`. A name is optional: typed in the role bubble, it is kept by this browser and signs the labels.

The **first** password is set on the machine, never from the page. Otherwise anybody on the Wi-Fi could set one and
lock the others out in the middle of a night:

```bash
python3 campaign.py set-operator-password      # asked twice on the terminal, or one line on the standard input
```

An empty password (typed in a terminal) removes it: back to open mode. A running dashboard takes the change at once,
and every operator logs in again. Once a password exists, an operator may change or remove it from the page; the
other operators then log in again.

### Sessions

- A browser is known by a random token in a cookie (`HttpOnly`: the page script never sees it; `SameSite=Strict`:
  another site cannot make the browser act with it).
- Each login and each logout gives a **new token**: the token used before the login is never promoted.
- The sessions live in the **memory** of the dashboard. After a restart, the operators are observers again and the
  page says so. An operator not seen for 24 hours logs in again.
- The password is stored as a salted hash (scrypt, else PBKDF2) in
  `~/.local/state/meteorlink/operator_password.json`, mode `0600`. It is never logged nor returned.
- Five wrong passwords from one address within a minute, sent one after the other or all at once: that address is
  refused until a minute has passed since the first of them. Each wrong password also waits half a second.

!!! warning "The password travels unencrypted"
    The dashboard is served in plain HTTP on the WPA2 hotspot of the machine. This protects a night from a wrong
    click, not from an attacker on the Wi-Fi. Do not reuse a password of yours.

### What the server enforces

The page dims the main action buttons for an observer, but the **server** decides:

- every `POST` is for operators. An observer gets `403 {"error": "operator only", "need": "operator"}`, and the page
  shows one dialog that offers to log in;
- the exceptions are a short list, `roles.OPEN_POST`: `/api/auth/login`, `/api/auth/logout`, and
  `/api/start/check` (it only checks the options of the Start form);
- a `POST` route added later is protected without anything to remember;
- the `GET` routes only read, and stay open to observers;
- the name that signs a label is set by the server: the operator's login name, never a name sent by the page. In
  open mode only, the server takes the name the page sends.

The local demo (`dev/mock_server.py`) uses the same module, with the password kept in memory
(`dev/run.sh --operator-password secret`, see [Tests and local demos](../dev/testing.md)).

## Labelling a night together

Two operators (or two people in open mode) may label the same night at the same time, each on their own screen.
The server side is `meteorlink/review/groundtruth.py` (class `Store`) and `meteorlink/review/review.py` (routes
`/api/gt/*`); the page side is `static/app/replay/groundtruth.js`.

### Where the labels are

| File | What |
|---|---|
| `<night>/<camera>/ground_truth/ground_truth.json` | the labels of the camera for that night (one entry per object) |
| `<night>/<camera>/ground_truth/ground_truth.history.jsonl` | every change, one JSON line each, never rewritten |
| `~/.local/state/meteorlink/ground_truth/night_<name>.json` | a copy on the internal disk, with its own history |

A label carries `author` (who saved it last) and `created_by` (who made it). Every history line carries `seq` (its
number), `time_utc`, `action` (`add`, `update`, `delete`, `undo`, `redo`); an add, update or delete carries the label
`before` and `after`, an undo or redo the `seq` it reverses (`of`) and what it was (`undone` / `redone`); and
`author` (who made that change, an undo included) when the name is known. Labels written before the names existed have no author: they
stay valid.

### One change at a time

Each save, delete, undo or redo is **one change** of the store:

1. the server takes the lock of the store: two requests at the same moment are done one after the other, none is
   lost;
2. it reads the file again if it changed on disk since its last reading (another dashboard, a copy, an edit by hand);
3. it writes the whole file atomically (temporary file, `fsync`, rename), then the copy;
4. it appends the line of the history.

If the file cannot be written, the change is forgotten and the page gets an error. A damaged file is never replaced
by an empty one: reading it fails, and nothing is written over it.

### When you see the labels of the others

There is no push from the server. The page **asks** for the labels:

- after each of its own changes (the answer carries the whole list);
- every **5 seconds** while the *Camera / Replay* tab is shown (during a running night, with the refresh of the
  timeline), unless a save of this page is under way.

So a label saved by somebody else appears on your screen within about 5 seconds. While another tab of the dashboard
is shown, nothing is asked; back on *Camera / Replay*, the labels are asked again within 5 seconds.

### Two people on the same label

There is **no lock on a label and no version check**. A save replaces the whole label (class, frames, points,
note, links): **the last save wins**. The version it replaced is not lost: it is the `before` of that line of the
history, with the name of who saved it.

If the label you are editing was deleted by somebody else meanwhile, your save is refused ("this ground truth entry
does not exist any more"), and the page loads the labels again.

### Undo and redo

The history of the file is one list for everybody. `Ctrl+Z` (`Cmd+Z` on macOS; `Ctrl+Shift+Z` or `Ctrl+Y` to redo)
works on it with two rules:

- the page undoes **only its own changes**, the last 10 made since it was opened: a `Ctrl+Z` too many never undoes
  older work;
- the server undoes only the **most recent change of the file** that is not undone yet. The page sends the number
  (`seq`) of the change it means. If somebody else changed the ground truth since, the server refuses: "the ground
  truth was changed elsewhere meanwhile: nothing was undone". The page then forgets its undo and redo steps and loads
  the labels again. It never undoes the change of somebody else by mistake.

Any new change, by anybody, empties the redo list. An undo puts the label back as it was, with the author it had; the
history line of the undo names who undid.

With no change made in the page yet, the *Undo* button offers (after a question) to undo the last change recorded
in the file, whoever made it.

### What is guaranteed, and what is not

| Guaranteed | Not guaranteed |
|---|---|
| two changes at the same moment are both kept, one after the other | two edits of the same label are not merged: the last save wins |
| every change is in the history, with who made it and when | the labels of the others appear only when the page asks (about 5 s) |
| an undo never undoes another change than the one the page meant | |
| the numbers G1, G2... are given once and never reused, even after a delete | |
| the file is never half-written, and never replaced by an empty one | |
| the labels are signed by the server, not by the page | |
| a note being typed stays as it is (text and caret) when the labels of the others arrive, and goes into any save of its label made before it is saved | |
| one MeteorLink Campaign per user: a second `campaign.py serve` is refused (it would write the same nights, and the lock of the labels holds inside one process) | two machines writing the same night folder (a shared network disk) are not supported |

### Labels proposed from the Catalog

*Proposal…* in the ground truth bar of the Replay compares a file of labels (a proposal downloaded from MeteorLink
Catalog, or a ground truth of another machine) with the ground truth of the night. It writes nothing. The operator
accepts what they choose, one object at a time, through the usual save: the label is signed by the operator, and a
new object keeps the name of who proposed it in its note ("(proposed by NAME)").

## MeteorLink Catalog: accounts and roles

Module `meteorlink/catalog/accounts.py`; configuration in the [Catalog reference](catalog/accounts.md).

The Catalog never sees a password. The front server (Apache or nginx, the one with HTTPS) signs the team in against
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

### Who may do what

The server checks one table, `accounts.CAN`: for each action, the lowest role that may do it (a higher role may
too). The page shows the same table on *Administration > Accounts and roles*.

| Action (`CAN` key) | visitor | reader | annotator | validator | admin |
|---|:-:|:-:|:-:|:-:|:-:|
| `propose`: propose labels to the team under a name (a visitor: within the limits of an address; a reader: those of an account) | ✓ | ✓ | ✓ | ✓ | ✓ |
| `propose_signed`: propose under the account, with the limits of an account | | | ✓ | ✓ | ✓ |
| `review`: decide the proposals; see the queue of the computations and their tracks | | | | ✓ | ✓ |
| `describe`: change the descriptions of the datasets and their thumbnails | | | | ✓ | ✓ |
| `fmdt`: ask FMDT again on a session, with other settings | | | | ✓ | ✓ |
| `version`: declare a version of a dataset, to be cited | | | | | ✓ |
| `admin`: the settings of the site, the roles, the downloads, the audit log | | | | | ✓ |

Besides this table:

- everybody may read, and download within the daily limits (an account has its own limits:
  [Settings](catalog/administration.md#settings));
- any account signed in may give itself a name (first and last name, or a pseudonym), written with the labels it
  proposes instead of its login;
- a dataset whose `visibility` is a list of groups exists only for the accounts of these groups and for the admins.
  Its requests, runs and proposals are hidden in the same way, even from a validator of another group.

Every change made by the team is written in the [audit log](catalog-logs.md#the-audit-log), with the login.

!!! info "Development roles"
    `catalog.py serve CATALOG --dev-roles` lets the page choose its role, and reads a simulated directory
    (`directory.dev.yaml`) and `roles.dev.yaml` instead of LDAP. Anybody may then say admin: only the public
    datasets exist, and the site uses `settings.dev.yaml`. It never runs together with `[accounts]`.
    See [Tests and local demos](../dev/testing.md).

### The visitor's own labels

In the viewer of a session, the *Mine* bar lets anybody make **their own labels**, with the same tools as the Replay
of MeteorLink Campaign (`static/catalog/layer.js`).

- They are kept **in this browser only** (IndexedDB), one set per session, and never sent to the server unless
  proposed. A private window may keep nothing.
- Undo and redo keep the last 200 changes of the session.
- They start from nothing or from a copy of the published labels.
- *Export* saves them to a file (`meteorlink-catalog-labels`); importing a file brings them back. A file of another
  session is refused.

### Proposals of labels

**Propose…** in the *Mine* bar sends these labels to the team. It is the only thing the public writes, and it exists
only where a team can read it (accounts, or `--dev-roles`). Module `meteorlink/catalog/proposals.py`; details and
limits in the [Catalog reference](catalog/proposals.md).

- **Who.** A visitor or a reader proposes under a name or pseudonym (1 to 40 characters). It may not be the login or
  the name of someone of the team. An annotator, a validator or an admin proposes under the account.
- **What may come with it.** An e-mail address, so that the team can thank them, and a comment. Both are seen by the
  team only, never published, never in the audit log.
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
where the ground truth is written: the team downloads the proposal (**File**, with the decision of each object) and
opens it with *Proposal…* in the Replay of MeteorLink Campaign (see
[Labels proposed from the Catalog](#labels-proposed-from-the-catalog)). Each step is in the audit log.
