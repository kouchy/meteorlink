# Several people at once

Both applications are used by several people at the same time, from their own browsers:

- **MeteorLink Campaign** has one dashboard per machine. Everybody on the Wi-Fi of the machine may open it. A
  password separates the people who act (operators) from the people who look (observers). Several operators can
  label the same night at the same time.
- **MeteorLink Catalog** is a public site. Authenticated users sign in with the accounts of their organisation (LDAP)
  and get a role. Visitors make their own labels in their browser and may propose them to the validators: see
  [Roles](catalog/roles.md).

## MeteorLink Campaign: operators and observers

Module `meteorlink/roles.py` (server), `static/app/roles.js` (page).

| Role | May |
|---|---|
| **observer** | look at everything but modify nothing: Monitor, Camera / Replay, logs, frames, clips, downloads |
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
(the page asks the status every 5 seconds, or at the period chosen in ⚙). Its bubble lists the operators by name, with the time they logged in, and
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
