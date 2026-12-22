# Roles

Anyone can visit the site. The people of your organisation sign in, and their role says what they may do.

| | visitor | reader | annotator | validator | admin |
|---|:-:|:-:|:-:|:-:|:-:|
| Browse, replay, download, propose labels | ✓ | ✓ | ✓ | ✓ | ✓ |
| See the datasets reserved to one's groups | | ✓ | ✓ | ✓ | ✓ |
| Propose labels under one's account | | | ✓ | ✓ | ✓ |
| Decide the proposals of labels | | | | ✓ | ✓ |
| Change the descriptions and the thumbnails | | | | ✓ | ✓ |
| Run the detection again with other settings | | | | ✓ | ✓ |
| Declare a version of a dataset | | | | | ✓ |
| Change the settings and the roles, read the logs | | | | | ✓ |

- A **visitor** has no account. A **reader** has one, without a particular role.
- Each role has a colour. What yours adds to a page is drawn in that colour, so you always know what a visitor does not
  see.
- Signed in, you may choose the name shown with your labels, in the menu of your account: your own, or a pseudonym.

A dataset reserved to some groups (`visibility`) exists only for them and for the admins. For everyone else, even a
validator of another group, it is nowhere on the site.

## Give a role

On **Administration → Accounts and roles**, an admin gives a role to a person or to a whole group of the directory. A
person with several roles has the highest one. The page also lists who is in each group.

How people sign in: [Accounts](accounts.md).

## Decide the proposals

What visitors [propose](proposals.md) waits on **Administration → Proposals**. For each one:

1. Click **In the viewer**. The objects proposed are drawn over the image, in the colour of their state: new, changed or
   the same.
2. Accept each with ++y++ or refuse it with ++x++; the viewer goes to the next one. **Differences** gives the same choice
   in a list, with *Accept all* and *Refuse all*.
3. When everything is decided, click **File**, and open that file with **Proposal…** in the
   [Viewer of MeteorLink Campaign](../campaign/review.md#labels-made-elsewhere), on the night itself. That is where the ground
   truth is written: the Catalog never changes the data.
4. Run `./catalog.py index` once the published copy holds the new labels.

A decision may be changed until the proposal is removed from the queue. Every step is in the
[audit log](../catalog-logs.md#the-audit-log).
