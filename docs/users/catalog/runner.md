# Run the detection again

Would other settings of [FMDT](https://github.com/alsoc/fmdt) find more meteors in this night? A validator can try, from the
page, without touching the results of the night.

## Ask

In the viewer of the session, open the panel **FMDT on this session**. It starts from the settings of the last request.
Change what you want, read the exact command it will run, and send the request. It waits in a queue, seen in
*Administration → Computations*.

Tick *Draw its tracks live* on a short session, to see the meteors appear as they are found. While it runs, every visitor
of the session sees how far it is.

## Compare

When it is done, **Tracks**, in the viewer, shows the detections of that run in the place of those of the night: go
through them, and look at the precision and the recall in the statistics. The night keeps its own detections.

## Set up the program that runs them

The site itself never runs a command. A separate program takes the requests, one at a time:

```bash
./catalog.py run-requests CATALOG --fmdt /path/to/fmdt-detect-opt-no-fail
```

Add `--once` to run what waits and stop. The results go to `runs/` in the catalog folder: removing one touches nothing
else. It needs numpy for usual image sizes.

!!! warning "On a public site"
    Run it under an account of its own, and give it `--data-root`: a site taken over could then do no more than put
    requests in the queue. How to share the queue between the two accounts, and the exact rules:
    [Inside the Catalog](../../dev/catalog-internals.md#the-runner-of-the-requests).
