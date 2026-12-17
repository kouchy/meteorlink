# Regression bench: the page of a reference commit against the page of the working tree

Both pages run on the demo server (`devdemo/mock_server.py`), one copy each. The same script operates every control
of every tab in both, records the requests sent to the server (method, URL, body) and the script errors, and the two
records are compared. A difference is either a deliberate change or a regression.

It does not look at the screen: layout and style are checked by eye. It is one of three nets, with the static
checks of the names (`devdemo/check_names.py`, `devdemo/check_page.py`) and the snapshot of what the real server
answers (`devdemo/snapshot_api.py`).

## Run it

```bash
devdemo/run.sh                    # the page of the working tree, http://localhost:8765/
devdemo/regress/run.sh main       # the reference page, http://127.0.0.1:8766/, and the collector
```

In the console of each page, one after the other **in the same visible tab** (`ref` on the reference page, `new` on
the working tree):

```js
localStorage.clear(); location.reload()
(0, eval)(await (await fetch('http://127.0.0.1:8767/bench.js')).text()); await __bench('ref')
```

```bash
python3 devdemo/regress/compare.py          # res/ref.json against res/new.json
```

One page takes about five minutes. The browser slows down or pauses a page that is not shown: a run in a background
tab takes much longer and its timers fall differently, which shows up as false differences. Start both demo servers
afresh before a run, so that the two pages see the same state.

`__bench('new', [1])` runs one part only (1, 2 or 3).

## What it operates

| part | what |
|---|---|
| 1 | every control with an id: header and the five tabs, the ground truth panel with a label then a detection selected, the keys of Camera / Replay; the list of the ids of the page |
| 2 | the controls without an id (generated rows, menus, column headers), the timeline and the image, previous / next meteor with and without the false positives, the date and time picker |
| 3 | a night started through its confirmation box and stopped, in the three modes (emulator, demo, real) |

Not operated: full screen and the downloads (the browser asks the person), the login with a password, the sounds.

## Reading the result

`0 difference(s)` and no script error: the two pages did the same thing. Otherwise each difference names the part,
the control, and what each page sent.

What `compare.py` leaves out, because it differs between two runs of the same page: readings asked on a timer
(`/api/gt`, the clock, the progress of a night being opened), the same reading asked several times in a row, the
random ids of the labels, the hours left until the end of the night, and the rows that the page redraws before the
script reaches them (their number is printed).
