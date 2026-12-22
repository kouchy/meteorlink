# Proposals of labels

The only thing the public writes, and only where admins exist to read it (with accounts, or `--dev-roles`
in development; without roles the route does not exist): **Propose…** in the *Mine* bar of the viewer sends the labels of
the visitor with a name or pseudonym (1 to 40 characters, one line; an annotator proposes under the name of the account, else its login), and
two things the visitor may add: an e-mail address, so that the validators can thank them (never shown nor shared: it is
in the file of the proposal for the validators only, never in the audit log nor in the file for Campaign), and a comment,
what was added or changed and why (1000 characters, 20 lines). The dialog says how many proposals are left today. `meteorlink/catalog/proposals.py` keeps them in
`proposals/` of the catalog folder, one small JSON file each, that only the admins see; nothing of it is shown on the
site. What is kept is checked: the dataset and the session, the name, and at most 10 000 objects of a known class with
their frames (in the session), their points, the times of their frames and a note of one line (300 characters);
nothing else of the file. The address of the visitor is not kept: only a hash keyed by `proposals/.key` (made once,
0600), to see that several proposals come from one place. Limits: `proposals.visitor_daily` a day per place (10 by default; an account:
`proposals.account_daily`), 30 tries per address and hour (counted once the request is read), 20 waiting under one
name, 20 from one place, 300 waiting in all, 600 files kept (decided ones
included: an admin removes them), 6 MB a request, 4 MB a proposal as kept. A place is the IPv4 address, or for
IPv6 its /56 (what a provider gives one home), or the IPv4 address within it (mapped, 6to4, Teredo). Names and notes
are NFKC, without control, invisible or direction characters (ZWNJ and ZWJ stay between two signs: Persian, emoji);
a name has a letter or a digit. The folder is 0750, its files 0640 (an older folder open to the others is closed).
A file of the queue that cannot be read is listed *unreadable* on `/admin`: it counts as waiting, and can only be
removed. A credit "(proposed by NAME)" that Campaign added to a note is never counted as a change of the note.
A proposal that cannot be real labels is refused before it is kept, so that the disks cannot be filled with noise:
more objects than `proposals.max_objects` (stars included), or, stars left out (they are there all night), more than
`max_per_minute` objects per minute of the session on average (at least `max_in_10s`), or more than `max_in_10s`
objects starting within ten seconds. When the queue holds `waiting_max` proposals, nobody can propose until a validator
has decided some: the page says so before the dialog (`/api/quota?p=1`, the count read at most every 10 s), the
server refuses any that comes all the same, and the labels stay in the browser of the visitor (*Export* saves them).
The tries of an address and its daily limit are counted before the body of a proposal is read, two are read at once at
most, and a body is at most what `max_objects` objects take; the summaries of the queue are kept in memory while their
files do not change. Comparing a proposal with the published labels looks at a bounded number of labels per object
(`review/proposal.py`: CANDIDATES, WALK) and finds the twins of a file by cells of the tolerances: 10 000 stars take
about a second.

On `/admin`, an admin sees each proposal (when, which session, who, how many labels, its state) and its
**Differences** with the published ground truth: the comparison of MeteorLink Campaign (`review/proposal.py`), new,
changed and the same, the objects to decide first with a link to their frame. **In the viewer**
(`/d/<d>/<s>?proposal=<id>`, for the validators) opens the session with the proposal over it: its objects on the image and
the timeline in the colour of their state (new, changed with the published one dashed beside it, the same), a bar to
go from one to the next (the viewer goes to its first frame). The validator decides as in a merge: each object accepted
or refused (y / x in the viewer, or its buttons in *Differences*), or all at once (*Accept all*, *Refuse all*); the
proposal waits while an object is left (those already published need no decision), and is then accepted (one object
at least accepted) or refused. The file for Campaign carries the decision of each object: a refused one is refused
there from the start, the others are still accepted there, where the ground truth is written. The catalog never writes the data: the
proposal is accepted where the ground truth is written. **File** downloads it as a `meteorlink-catalog-labels` file
with `proposed_by`; *Proposal…* in the Replay of MeteorLink Campaign compares it with the night, and a new object
accepted there keeps the name of who proposed it in its note (published with it). Then **Accepted** or **Refused**
marks it here, and **Remove** (one, or all those decided) takes it out of the queue. Each step is in the audit log.
