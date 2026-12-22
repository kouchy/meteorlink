# Propose labels

You see a meteor that nobody labelled, or a plane taken for one? Say it. No account is needed.

```mermaid
flowchart LR
  A["You label<br/><i>in your browser</i>"] -->|"Propose…"| B["A validator decides<br/><i>object by object</i>"]
  B -->|accepted| C["The team adds it<br/>to the ground truth"]
  C --> D["It is published,<br/>with your name"]
```

## Label in your browser

1. Open a session, and in the viewer switch *Labels* from **Published** to **Mine**. Start from nothing, or from a copy of
   the published labels.
2. Go to the first frame of the object, press ++a++ and click the object. Go to its last frame and click it again.
3. Give its class: ++1++ meteor, ++2++ false positive, ++3++ plane, ++4++ satellite, ++5++ star, ++6++ other.

Your labels stay **in this browser** and nobody sees them. **Export** saves them to a file, to keep them or to go on
elsewhere; a private window may forget them.

## Send them

Click **Propose…**, and give a name or a pseudonym. You may add:

- a comment: what you changed and why;
- an e-mail address, so that the team can thank you. Only the validators see it; it is never published.

The dialog says how many proposals you may still send today. If the queue is full, your labels stay in your browser: try
again later.

## What becomes of them

A validator compares your labels with the published ones, and accepts or refuses each object. Those accepted are then
written in the ground truth of the night by the team, with your name in their note, and appear on the site when it is
updated.

You want your name removed later? Ask the team: the administrator can withdraw it.

---

You are a validator? See [Decide the proposals](roles.md#decide-the-proposals).
