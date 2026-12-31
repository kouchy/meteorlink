# Basler driver (formerly basleracq)

The camera driver of MeteorLink for **Basler monochrome cameras** (ace USB 3), through the Basler pylon SDK. It was
the repository *basleracq*; it moved here with its history (`git subtree`). The contract it follows is in
[docs/dev/camera-drivers.md](../../docs/dev/camera-drivers.md).

```bash
make basler_acquire                 # needs the pylon SDK (PYLON_ROOT, default /opt/pylon)
./basler_acquire --list             # the cameras pylon sees (none is opened)
./meteorlink-basler probe           # the same, with their USB port and speed, and the pylon camera emulator
./meteorlink-basler check --camera 40123456
./meteorlink-basler acquire --camera 40123456 --settings basler.toml --out NIGHT --duration-min 5
```

| File | What |
|---|---|
| `driver.toml` | the manifest: settings, checks, data rates |
| `meteorlink-basler` | the driver: turns the commands of the contract into the options of `basler_acquire` |
| `basler_acquire.cpp`, `segz.hpp` | the acquisition: grab loop, raw segments (`.bin`, `.binz`), status lines, FMDT feed; `--night-dir` writes layout 2 of a night |
| `configs/acA1920-40um_meteor.pfs`, `configs/acA2040-55um_meteor.pfs` | the pylon settings of the two meteor cameras (each its exposure, to keep 25 frames/s) |
| `bin2binz.cpp` | test tool: a raw segment through the writer of `segz.hpp`, to check it against the reader of MeteorLink |

The first tools of basleracq (`basler_timed_*.cpp`, `cube2fits.py`, `cube2png.py`, `raw2png.py`, `fps_analysis.py`), its
small region-of-interest `.pfs`, `simulate_camera.sh` and `replay_video.sh` (replaced by the demo driver) and
`setup_meteor_root.sh` (replaced by the installer, `install/`), `run_night.sh` and `log_gps.py` (replaced by the night
runner of MeteorLink, `nightrun.py`, which starts any driver) are no longer here: `git log -- drivers/basler` finds
them.

## Authors

Jérémie Vaubaillon wrote the first version of the acquisition program (`basler_acquire`, then called `basler_meteor_night`), in
[basleracq](https://gitlab.com/vaubaill/basleracq). It has since been extended there, then in MeteorLink.

## Licence

MIT, as the rest of MeteorLink ([LICENSE](../../LICENSE)), with the agreement of the authors of basleracq.
