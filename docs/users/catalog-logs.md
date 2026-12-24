# Logs of the Catalog

MeteorLink Catalog writes what happens in a few plain files of the **catalog folder** (never in the data). They are
JSON Lines: one JSON object per line, appended, so `tail`, `grep` and `jq` read them as they grow.

Which file answers which question:

| You ask | Read |
|---|---|
| Who changed this description, this role, this setting? | `logs/audit.jsonl`, or **Administration → Audit log** |
| What is downloaded, and how much? | `logs/downloads.jsonl`, or **Administration → Downloads** |
| Why did this detection fail? | `runs/<request>/stderr.log` and `run.json` |
| Is the runner alive, which FMDT does it run? | `runs/runner.json` |
| Why does the site not start? | the journal of the service |

The files, one by one:

| File | Written by | What |
|---|---|---|
| `logs/audit.jsonl` | the site | every action of an account that changes something, and every proposal of a visitor. It grows: keep it, or archive it yourself |
| `logs/downloads.jsonl` | the site | every download: what, which frames or file, how many bytes. Past 10 MB it is renamed `downloads.jsonl.1`: one old copy is kept, about 20 MB in all |
| `runs/<request>/stderr.log` | the runner | what FMDT printed during a run |
| `runs/<request>/run.json` | the runner | the request, the command, the levels used, frames, times, exit code |
| `runs/runner.json` | the runner | the FMDT program it runs (version, commit, SHA-256, options) and when it last looked at the queue. Rewritten at every look |
| `cache/quota.json` | the site | what each place used today (keyed hashes, no address). Forgotten at 00:00 UTC |
| standard output and error | `catalog.py serve` | its start, or why it refuses to start; with `-v`, one line per request. To the terminal, or the journal of systemd |

## Who may read them

`logs/` is created with mode `0750` and each log with mode `0640`: readable by the account of the catalog and its
group only, never by the other accounts of the machine (the audit names the signed-in users and the places that
proposed labels). The site shows the last 500 lines of the audit (**Audit log**), and what was downloaded per dataset
(**Downloads**), on *Administration*, to the admins only.

## The audit log

`logs/audit.jsonl` is never rewritten, only appended to. An action is written **once done**; if it cannot be
written, the action reports an error to the admin. Every line has `utc` (the time, UTC), `who` (the login, or
`visitor`; with `--dev-roles`, the role followed by `(dev roles)`) and `action`, then what the action changed, often as
`before` and `after`. Three actions, shown here over several
lines (each is one line in the file):

```json
{"utc":"2026-12-19T14:02:11Z", "who":"alice",
 "action":"dataset.title", "dataset":"gem26-b12",
 "before":"Camera B", "after":"Geminids 2026, camera B"}
{"utc":"2026-12-19T14:05:40Z", "who":"alice",
 "action":"dataset.version", "dataset":"gem26-b12", "version":1,
 "fingerprint":"sha256:…", "note":"First release"}
{"utc":"2026-12-19T15:30:02Z", "who":"visitor",
 "action":"proposal.add", "proposal":"p…", "dataset":"gem26-b12",
 "session":"12", "name":"Jo", "count":3, "place":"…"}
```

| Action | When |
|---|---|
| `dataset.<field>`, `dataset.<table>.<field>` | a description edited on the site (title, licence, DOI, event, sensor model, ...) |
| `dataset.version` | a [version declared](catalog/versions.md) |
| `dataset.add`, `dataset.remove`, `dataset.restore` | a dataset [added, removed or put back](catalog/administration.md#add-and-remove-datasets) (`kept`: where its description went) |
| `site.title`, `site.summary`, `site.url` | the title, the summary or the address of the site changed (**Settings**, written in `catalog.toml`) |
| `thumbnail.choose`, `thumbnail.reset` | the thumbnail of a dataset chosen, or back to the default |
| `request.add`, `request.cancel` | a computation (FMDT again) asked or cancelled |
| `proposal.add` | a visitor or a member proposed labels (`place`: a keyed hash of the address, never the address) |
| `proposal.state`, `proposal.decide`, `proposal.remove` | a proposal reviewed, its objects accepted or refused, proposals removed |
| `settings`, `roles` | the limits of the site or the roles changed |
| `account.name` | a member chose the name shown with their labels |

When the index could not be updated after an edit, the line also says `"index": "not updated"`: run
`catalog.py index`.

## The download log

`logs/downloads.jsonl` says **what is used**, never who: no address and no name. Three downloads (each is one
line in the file):

```json
{"utc":"2026-12-19T16:10:03Z", "what":"file",
 "dataset":"gem26-b12", "session":"12",
 "file":"seg_20261213_200000.000000.binz", "bytes":1073741824}
{"utc":"2026-12-19T16:12:45Z", "what":"extract",
 "dataset":"gem26-b12", "session":"12", "first":1200, "last":1450,
 "fmt":"binz", "bytes":48213456}
{"utc":"2026-12-19T16:20:00Z", "what":"video",
 "dataset":"gem26-b12", "session":"12", "first":1200, "last":1450,
 "fmt":"mp4", "bytes":5230112}
```

`what` is `file` (a file of a session, `range: true` for a part of it, as `wget -c` asks), `extract` (frames in a
zip) or `video` (an MP4 of these frames as the viewer shows them). The tab **Downloads** counts an extract and a video
alike, per dataset. A line that cannot be written never stops a download.

## Reading them

```bash
# follow the actions
tail -f CATALOG/logs/audit.jsonl | jq -c '{utc, who, action}'

# who changed the datasets
jq -r 'select(.action | startswith("dataset."))
       | [.utc, .who, .action, .dataset] | @tsv' \
  CATALOG/logs/audit.jsonl

# gigabytes per dataset
jq -s 'group_by(.dataset)
       | map({dataset: .[0].dataset, GB: (map(.bytes) | add / 1e9)})' \
  CATALOG/logs/downloads.jsonl
```

## The server's own output

| What | Where | When |
|---|---|---|
| the address of the site, what is weak in its accounts, the code of a first installation | standard output | at each start |
| `error: …`, why it refuses to start | standard error | at a start that fails |
| a line per request (the address of the connection, the path, the status), and the errors met while answering | standard error | with `-v` only |

Without `-v`, a request that fails leaves no line: start the site with it to find out why a page answers
`internal error`. It is too much for every day on a public site, where the front server keeps the access log.

The installer runs it as a service of your user, `meteorlink-catalog`; its output is then in the journal:

```bash
journalctl --user -u meteorlink-catalog -f
```

With accounts, the first lines say how the login reaches the site and what is missing (the secret, `python3-ldap3`, the
encryption of the directory): read them after each change of `[accounts]`. On a new server, the same journal gives
the code of the first installation.

See also: [Security of a public site](security.md), and the
[administration pages](catalog/administration.md) that show the audit log and the downloads.
