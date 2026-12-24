# Roles

Anyone can visit the site. The people of your organisation sign in, and their role says what they may do.

Read the picture from left to right: each role has the rights of those before it.

![Five roles in a row: visitor, reader, annotator, validator, admin, with what each one adds](../../assets/diagrams/catalog-roles.svg){ width="100%" }

| What | From the role |
|---|---|
| Browse, replay, download, propose labels under a name | visitor |
| See the datasets reserved to one's groups; have the larger limits of an account | reader |
| Propose labels under one's account | annotator |
| Decide the proposals of labels | validator |
| Change the descriptions and the thumbnails | validator |
| Run the detection again with other settings | validator |
| Declare a version of a dataset | admin |
| Add a dataset, remove one from the site | admin |
| Change the settings and the roles, read the downloads and the audit log | admin |

- A **visitor** has no account. A **reader** has one, without a particular role.
- Each role has a colour. What yours adds to a page is drawn in that colour, with a badge, so you always know what a
  visitor does not see.
- Signed in, you may choose the name shown with your labels, in the menu of your account: **Your name on the labels**,
  then **Save**. Your own name, or a pseudonym.
- The server checks every right itself. A button that is not shown is a comfort, not the protection.

A dataset reserved to some groups (`visibility`) exists only for them and for the admins. For everyone else, even a
validator of another group, it is nowhere on the site: not in the list, not in the search, not in the proposals.

## Give a role

On **Administration → Accounts and roles**, an admin gives a role to a person or to a whole group of the directory:

1. In the card of the role (annotator, validator or admin), write the groups in **LDAP groups** and the persons in
   **Logins**, separated by commas.
2. Click **Save**. The change is taken at once, without a restart; the file before the change is kept beside it
   (`roles.toml.bak`).

A person with several roles has the highest one. A person in none is a reader. Lower on the page:

- **Members of the groups** lists who is in each group, as the directory says it. The list is read every ten minutes;
  **Read again** refreshes it now.
- **What each role may do** gives the rights the server checks. It has no column for the reader, who has those of a
  visitor.

!!! note "Someone was just added to a group of the directory"
    Their role comes within ten minutes: the site keeps the groups of each person that long. **Read again** refreshes the
    list only, it does not give the role sooner; restarting the service does.

The login written as `rescue_admin` in `catalog.toml` is always an admin: it cannot be changed from the page.

How people sign in: [Accounts](accounts.md).

## Decide the proposals

What visitors [propose](proposals.md) waits on **Administration → Proposals**, one row per proposal. A validator or an admin
decides it:

1. Click **In the viewer**. The objects proposed are drawn over the image and the timeline, in the colour of what they
   are to the published labels: *new*, *changed* (the published one is dashed beside it) or *same*.
2. Decide the object shown: **Accept** (++y++) or **Refuse** (++x++). The viewer goes to the next one to decide. The
   arrows go from one object to the other; the small arrow *To decide again* takes a decision back.
3. Or decide in a list: **Differences**, in the row of the proposal, gives the same buttons for every object.
   **Accept all** and **Refuse all** decide the whole proposal at once.
4. When everything is decided, click **File**, in the row. Open that file with **Proposal…** in the
   [Viewer of MeteorLink Campaign](../campaign/review.md#labels-made-elsewhere), on the night itself. That is where the
   ground truth is written: the Catalog never changes the data.
5. Run `./catalog.py index CATALOG` once the published copy holds the new labels.
6. Clean the queue: the bin of a row removes one proposal, **Remove the N decided** all those accepted or refused.

!!! note "Accepting on the site writes nothing in the data"
    A decision on the site is a mark on the proposal: it tells the team what to take in step 4. Until the proposal is
    removed from the queue, a decision may be changed.

Every step is in the [audit log](../catalog-logs.md#the-audit-log).
