# Run the detection again

Would other settings of [FMDT](https://github.com/alsoc/fmdt) find more meteors in this night? A validator can try, from the
page, without touching the results of the night.

The picture shows who does what: the page only asks, a separate program runs FMDT, and the results are kept apart.

![The page puts a request in a queue; a separate program, the runner, runs FMDT on the frames of the night; the results go to runs and the viewer shows them](../../assets/diagrams/catalog-runner.svg){ width="100%" }

It works on the nights of MeteorLink Campaign (`format = "meteorlink-segments"`), not on RMS nights or videos.

## Ask

1. Open the session in the viewer, signed in as a validator or an admin, and open the panel **FMDT on this session**.
   The first line says which FMDT will run, and whether a runner is there to run it.
2. Change the four settings of the detection. The panel starts from those of the last request of this session.

    | Field | Bounds |
    |---|---|
    | `--ccl-hyst-lo`, `--ccl-hyst-hi` | the low and the high threshold of light: whole numbers, 0 to 255 |
    | `--knn-d` | the largest distance of an object from one frame to the next: 1 to 1000 |
    | `--trk-ddev` | the tolerance on the motion of a track: 0.1 to 100 |

    What each one does to the detection is in the help of FMDT (`fmdt-detect --help`).

3. If you need more, open **More settings**: five other options with their bounds, and `FMDT_EXTRA` for any other
   option of FMDT. What reads or writes files, or changes which frames are read, is refused.
4. Tick **Draw its tracks live for the visitors** on a short session, to see the meteors appear as they are found. It is
   slower on a long session; the box is ticked by itself up to an hour of recording.
5. Write a **Note**: why you ask. It is shown in the queue.
6. Read **The command the runner will run**: it is the exact one, checked by the server as you type. If a value is
   wrong, the reason stands there and the button is off.
7. Click **Run FMDT on this session**.

The request waits in a queue, seen in **Administration → Computations** (*Queue of requests*): its state is *waiting*,
*running*, then *done*, or *failed* with the reason. **Cancel** takes back a request that still waits: it is then
*cancelled*. The same tab asks a run on any session (**Ask FMDT again**), and gives the files of each run: *tracks*,
*run*, *log*, *settings*.

While it runs, every visitor of the session sees a bar, *FMDT is running on this session*, with how far it is and how
many meteors it found so far.

## Compare

When it is done, the bar **Tracks**, in the viewer, offers the run beside *of the night (FMDT during the acquisition)*.
Choose it: its detections are drawn in the place of those of the night. Go through them, and look at the precision and
the recall in the statistics.

The night keeps its own detections, and visitors go on seeing those: the tracks of a run are for the validators and the
admins.

## Set up the program that runs them

The site itself never runs FMDT. A separate program, **the runner**, takes the requests, one at a time:

```bash
./catalog.py run-requests CATALOG --fmdt /path/to/fmdt-detect-opt-no-fail
```

No service is installed for it: you start it, in a terminal or a service of your own.

| Option | What |
|---|---|
| `--fmdt PROGRAM` | the FMDT program, the one the nights ran. Required |
| `--once` | run what waits now, then stop. Without it, it waits for more |
| `--poll SECONDS` | time between two looks at the queue (30) |
| `--max-hours H` | a longer run is stopped and failed. Default: twice the length of the session, and an hour |
| `--data-root FOLDER` | the only folder whose sessions it reads; repeat it for several. Default: `data_roots` of `catalog.toml` |
| `--opts "…"` | the fixed options of FMDT, when yours differ from those of the night runner |

Good to know:

- The results go to `runs/<request>/` in the catalog folder. Nothing is overwritten, and removing a run touches nothing
  else.
- It needs numpy for usual image sizes: without it, only small frames (640 × 480 at most) are converted.
- Only one runner works on a catalog at a time; a second one stops with *another runner is running on this catalog*.
- A request that was running when the runner stopped becomes *failed*, "interrupted". It is never run twice by itself:
  ask again.
- At most 50 requests wait.

!!! warning "On a public site"
    Run it under an account of its own, and give it `--data-root`: a site taken over could then do no more than put
    requests in the queue. How to share the queue between the two accounts, and the exact rules:
    [Inside the Catalog](../../dev/catalog-internals.md#the-runner-of-the-requests).
