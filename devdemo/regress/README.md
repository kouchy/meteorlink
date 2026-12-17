# Regression bench: the page of a reference commit against the page of the working tree

Both pages run on the demo server (`devdemo/mock_server.py`), one copy each. The same script operates every control
of every tab in both, records the requests sent to the server (method, URL, body) and the script errors, and the two
records are compared. A difference is either a deliberate change or a regression.

It found nothing to fix between `main` (e9caada) and the redesign, and it is how the redesign was checked before its
deployment. It does not look at the screen: layout and style are checked by eye.

## Run it

```bash
# 1. the reference page, on its own demo server (here: main), next to the one of the working tree (port 8765)
mkdir -p /tmp/ref && git archive main | tar -x -C /tmp/ref && cp -R devdemo /tmp/ref/
(cd /tmp/ref && python3 devdemo/mock_server.py --port 8766) &
python3 devdemo/mock_server.py --port 8765 &
# 2. the collector: gives the scripts to the pages and writes their records into devdemo/regress/res/
python3 devdemo/regress/collector.py &
```

Open `http://127.0.0.1:8766/` (reference) and `http://localhost:8765/` (working tree), each with an empty
localStorage, and run in the console of each page, with `main` then `new` as the name:

```js
(0, eval)((await (await fetch('http://127.0.0.1:8767/driver1_ids.js')).text()).replace('__NAME__', 'main'))
```

then, once `res/main.json` holds `"DONE":true`, the same with `driver2_noid_canvas.js` (same page, no reload: it needs
the harness of the first one), and after a reload `driver3_start_stop.js`. A background tab is slowed down by the
browser: count ten minutes for the first script.

```bash
python3 devdemo/regress/compare.py devdemo/regress      # driver 1
python3 devdemo/regress/compare.py devdemo/regress 2    # driver 2
python3 devdemo/regress/compare.py devdemo/regress 4    # driver 3 (start / stop; compare the keys by hand)
```

## What the scripts do

| file | what it operates |
|---|---|
| `harness.js` | wraps `fetch`, catches the errors, answers the native dialogs; `__H.run(root)` operates every control with an id |
| `driver1_ids.js` | header and the five tabs, the ground truth panel with a label then a detection selected, the keys |
| `driver2_noid_canvas.js` | the controls without an id (generated rows, menus, column headers), the timeline and the image |
| `driver3_start_stop.js` | a night started through its confirmation box and stopped, in the three modes (emulator, demo, real) |

## Reading the result

Expected noise: the periodic `GET /api/gt`, random ids of labels, the order of the keys of a JSON body (it follows
the order of the fields in the page), and whatever differs because the two demo servers are not at the same frame.
