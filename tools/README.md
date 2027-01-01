# Command line tools

Small programs for the files MeteorLink writes, run by hand from a copy of the repository. Each is a thin entry point
into the package `meteorlink` (the code and its tests live there), so it runs from anywhere:
`python3 tools/segz.py ...` from the repository, or `python3 /path/to/meteorlink/tools/segz.py ...`.

None of them deletes or overwrites a file of a night, unless its option says so (`logz.py --remove-logs`, `ageing.py --do`): they write new
files next to the old ones, or a journal that undoes what they did. They take the folder of a camera (`2026-12-13/East`) or a whole night (every camera of it).

On a machine that runs MeteorLink Campaign, none of them writes in a folder of the nights that is read only (Machine →
Disks and folders, *write* not ticked): the command says so and changes nothing; reading (`info`, `verify`, `cat`,
`--dry-run`) is never refused. They read the folders from the file of Campaign of the account that runs them
(`~/.config/meteorlink/campaign.toml`): run them from the account Campaign runs in. When Campaign was started with
`--config FILE`, give the same file in `METEORLINK_CAMPAIGN_CONFIG`; with `--base FOLDER`, the same folder in
`METEORLINK_CAMPAIGN_BASE`. While one of them writes in a folder, Campaign refuses to mark that folder read only.
`night.py migrate` moves a whole night: it is refused too when a folder that is read only is inside the night.

| Tool | What | Code | Reference |
|---|---|---|---|
| `segz.py` | compressed raw segments (`.binz`): compress, decompress, verify, recover a file cut by a crash, measure | `meteorlink/recording/segz.py` | [Raw segments](https://kouchy.github.io/meteorlink/segment-format/) |
| `logz.py` | FMDT per-frame logs in one file (`.logz`): pack a run or a whole night, unpack, verify, print one frame | `meteorlink/recording/logz.py` | [FMDT logs](https://kouchy.github.io/meteorlink/fmdt-log-format/) |
| `night.py` | the folder of a night: `migrate` moves a night of layout 1 or 2 into layout 3, and back with `--undo` | `meteorlink/recording/layout.py` | [The folder of a night](https://kouchy.github.io/meteorlink/users/night-layout/) |
| `ageing.py` | which events of the nights that asked for it are to be encoded now, and why: printed, nothing is done without `--do` | `meteorlink/recording/ageing.py` | |

Every tool prints its commands with `--help`. The ones used most:

```sh
python3 tools/segz.py info seg_20261213_200000.000000.binz          # what a segment holds
python3 tools/segz.py compress NIGHT --codec zstd --jobs 8 --verify # .bin -> .binz, the .bin kept
python3 tools/segz.py verify NIGHT/East --against RAW/East/recording
python3 tools/logz.py pack-night NIGHT --jobs 8                     # pack and verify the frame logs of FMDT of each run
python3 tools/logz.py pack-night NIGHT --remove-logs                # ... then remove them: what the night runner does
python3 tools/logz.py cat frame_logs.logz 1200                      # the log of FMDT for frame 1200
python3 tools/night.py migrate --dry-run --camera East NIGHT        # what would be done
```

Python 3.11 or newer, standard library only, except the codecs: `zstd` needs Python 3.14 (`compression.zstd`) or the
package `zstandard`, `lz4` the package `lz4`.

The same code is a library too: [The Python package](https://kouchy.github.io/meteorlink/users/python/).
A new tool goes here when it is a command of its own; its code goes into the package, with its tests in `dev/`.
