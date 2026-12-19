# Several people at once

!!! todo "To be written"
    Plan of this page:

    - **Campaign: operators and observers.** Everybody who opens the page is an observer (read only); one becomes
      operator with the operator password and a name. Several operators at once; the name signs the labels. Open
      mode when no password is set. The server enforces it: every `POST` is for operators.
    - **Labelling in parallel.** How two people label the same night at the same time: each save is one change of
      the ground truth store, kept in `ground_truth.history.jsonl`; undo and redo; what each sees of the other's
      labels, and when.
    - **Catalog: accounts and roles.** Visitor, reader, annotator, validator, admin; LDAP groups; proposals of labels by the
      visitors, reviewed by the validators.

    Until then: `README.md`, section *Several people at once*, and the [Catalog reference](../catalog.md#accounts).
