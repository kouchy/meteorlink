# Propose labels

You see a meteor that nobody labelled, or a plane taken for one? Say it. No account is needed.

The picture follows your labels from your browser to the published ground truth. Steps 1 and 2 are yours; the team does
the rest.

![The labels go from the browser of the visitor to a queue, are decided by a validator, written in the ground truth with MeteorLink Campaign, then published](../../assets/diagrams/catalog-proposal-flow.svg){ width="100%" }

## 1. Label in your browser

1. Open a session. In the viewer, the bar **Labels** shows **Published**: switch it to **Mine**.
2. The first time, choose **Copy the published labels** (to correct and complete them) or **Start from nothing**.
3. Go to the first frame of the object, press ++a++ and click the object. Go to its last frame and click it again.
4. Give its class: ++1++ meteor, ++2++ false positive, ++3++ plane, ++4++ satellite, ++5++ star, ++6++ other.

Your labels are **kept in this browser only**: nobody sees them, and a private window may forget them.

| Button | What it does |
|---|---|
| **Export** | saves them to a file, to keep them or to go on elsewhere |
| **Import** | loads a file exported here; it replaces your labels of this session |
| **Start again** | a new copy of the published labels, or nothing |
| **Propose…** | sends them to the team |

## 2. Send them

Click **Propose…**. The dialog *Propose your labels to the team* asks for:

- **Your name or a pseudonym** (40 characters at most): required;
- **What you added or changed, and why**: optional, and useful to the person who decides;
- **Your e-mail address**: optional, so that the team can thank you. Only the team sees it; it is never published.

**Send them** sends the proposal. The site answers *Sent: 3 labels. Thank you!* and how many you may still send today.
Your labels stay in your browser too.

| The site says | Why |
|---|---|
| *proposals a day at most from one address* | the limit of the day is reached (10 by default); it starts again at 00:00 UTC |
| *None can be sent now* | the queue of the team is full: export your labels and try again in a few days |
| *this name is that of someone of the team* | choose another name, or sign in |
| *Not sent:* and a reason | the file is not plausible for this session: too many objects, or objects outside the night |

Of your connection, the site keeps only a keyed fingerprint, to limit abuse: never your address.

## 3. What becomes of them

A validator compares your labels with the published ones, and accepts or refuses each object. Those accepted are then
written in the ground truth of the night by the team, and appear on the site when it is updated.

With each **new object** accepted from your proposal, the note of the label says *(proposed by* your name*)*, on the site
and in the files it gives. The dialog tells you so before you send. You want your name removed later? Ask the team: the
administrator can withdraw it, and the site then shows *a visitor*.

## With an account

Signed in as an annotator, a validator or an admin, you propose under your account: the dialog asks no name. The name
shown is the one you chose in the menu of your account (**Your name on the labels**, then **Save**); without one, your
login is written. An account may send more proposals a day (50 by default).

---

You are a validator? See [Decide the proposals](roles.md#decide-the-proposals).
