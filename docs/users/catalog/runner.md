# The runner of the requests

`catalog.py run-requests CATALOG --fmdt FMDT` (`meteorlink/catalog/runner.py`) is a program apart from the site. It
takes the waiting requests one at a time, the oldest first (by their id, which carries their time), and runs [FMDT](https://github.com/alsoc/fmdt)
on the whole session:

- the frames are sent to FMDT as the acquisition sent them during the night: through a named pipe in its RAW-STREAM
  format, each frame converted to 8 bits as `basler_meteor_night` converts it (value minus the black level, shifted
  right, within 0..255). The shift is the one the acquisition wrote in the `session_*.json` in force for each segment
  (`fmdt_shift`: 2 for Mono12 and Mono12p with the FMDT presets of Campaign); when it wrote none (older nights), the table
  of the acquisition (Mono8 0, Mono12 and Mono12p 4), and `run.json` says it was assumed. The black level of each
  frame is the one the acquisition used, read in `fmdt_index.csv` (column `FMDT_Black`, found by the time of the
  frame, among the levels of its own run of the acquisition, from its session file to the next one; a frame FMDT
  did not get takes the level before it, `run.json` counts each case). Without those levels: the fixed level of the
  session file when it has one, else the median of each frame (its upper middle value, as the acquisition takes
  it), and `run.json` says the run is then not the night's input;
- numpy is needed for frames larger than 640 × 480: without it the conversion is about ten times slower than the
  night, and the run is refused at once rather than failing after hours;
- not reproduced: the options changed live during the night and its restarts of FMDT (each one started its tracking
  again). A run is one FMDT over the whole session;
- the command is a list, never a shell: the program given by `--fmdt`, the four settings of the request and its
  more settings (checked again: the file of the queue is only a file), `--log-path`, and the fixed options of the
  night (`--opts`, by default those of the nights of 2026 without their videos: `--mtn-no-reg --trk-all --trk-angle 10
  --mrp-s-min 6`). FMDT keeps the first occurrence of an option: the more settings of a request override those;
- when it starts, and each time it looks at the queue, the runner asks its FMDT `--version` and `--help` and writes
  `runs/runner.json` (program, version line, tag, commits since, commit, sha256 of the program, its options and
  whether each takes a value, its fixed options, the time): what the site shows before a run is asked, and what
  FMDT_EXTRA is checked against (again by the runner, with its own reading);
- while FMDT runs, every 2 s, the runner writes `runs/<id>/live.json`, which the site shows to the visitors of the
  session: how far FMDT went and its meteors, from the line FMDT writes on its stderr for each frame (at no cost);
  with live tracks (`--log-path runs/<id>/.live`), the meteors of the tracks table of its newest complete log (with
  `--trk-all` that table holds every track since the start: a log per frame grows with the night, hence the choice),
  the older logs removed as it goes (a night would leave a million files). At the end, and for a run interrupted, the
  logs and `live.json` are removed: `tracks.txt` is what stays;
- FMDT's frames are the frames of the session (0 = its first frame): its tracks need no index;
- the results go to `runs/<request id>/` of the catalog folder: `tracks.txt`, `stderr.log`, `fmdt_params.txt` (as a
  run of the night), `run.json` (the request, the command, the shift and black levels used, frames, times, exit
  code, sha256 of the tracks). Nothing is overwritten: a request whose folder exists fails; removing a run touches
  nothing else;
- a run longer than `--max-hours` (by default twice the duration of the session, and an hour) is stopped and failed,
  even when FMDT stops reading; stopping the runner (Ctrl+C, SIGTERM) fails the request it was running; a request
  left running by a runner that stopped otherwise is failed ("interrupted") when it starts again, never run twice
  without somebody asking.

What the runner trusts. It reads only the sessions under its data root (`--data-root`, by default the `data_root`
of `catalog.toml`): the index and the descriptions are written by the site, so on a public site give it on the
command line. An entry of the queue that cannot be run as written (its id is not its file name, a dataset or a
session that is not a name, settings out of bounds) fails at once; a file of the queue that is not a plain file (a
link, a named pipe), larger than 64 KB or too deep to read is left aside, by the site too; only the fifty oldest waiting entries are looked
at (the site never makes more), the others fail. One runner at a time on a catalog (`runs/.runner.lock`): a second
one stops at once.

The two accounts. The site and the runner change the queue under one lock (`requests/.lock`, opened read-only by
both). On a public site the runner runs under an account of its own: put both accounts in one group, make
`requests/` belong to that group, writable by it, with the setgid bit (`chmod 2775`, what the site does when it
creates the folder), and let the runner own `runs/` (readable by the site). Then a site taken over gets no more than
the right to put valid requests in the queue. `--once` runs what waits and stops (for a timer); without it the
runner looks at the queue every 30 s (`--poll`).

`dev/fake_fmdt.py` stands in for FMDT on a machine that has none (tests, demonstrations): it reads the same input
and writes tracks in the same table, but it is not a detector.
