# Basler driver (formerly basleracq)

The camera driver of MeteorLink for **Basler monochrome cameras** (ace USB 3), through the Basler pylon SDK. It was
the repository *basleracq*; it moved here with its history (`git subtree`). The contract it follows is in
[docs/dev/camera-drivers.md](../../docs/dev/camera-drivers.md).

```bash
make basler_meteor_night            # needs the pylon SDK (PYLON_ROOT, default /opt/pylon); zstd / lz4 when installed
./meteorlink-basler probe           # the Basler cameras on USB
./meteorlink-basler check --camera 40123456
./meteorlink-basler acquire --camera 40123456 --settings basler.toml --out NIGHT --duration-min 5
```

| File | What |
|---|---|
| `driver.toml` | the manifest: settings, checks, data rates |
| `meteorlink-basler` | the driver: turns the commands of the contract into the options of `basler_meteor_night` |
| `basler_meteor_night.cpp`, `segz.hpp` | the acquisition: grab loop, raw segments (`.bin`, `.binz`), status lines, FMDT feed; `--night-dir` writes layout 2 of a night |
| `acA1920-40um_meteor.pfs`, `acA2040-55um_meteor.pfs` | the pylon settings of the two meteor cameras (each its exposure, to keep 25 frames/s) |
| `bin2binz.cpp` | test tool: a raw segment through the writer of `segz.hpp`, to check it against the reader of MeteorLink |
| `run_night.sh`, `log_gps.py` | the night as Campaign starts it today (acquisition, FMDT loop, GPS log; `log_gps.py` without gpsd). They go when Campaign runs the driver itself: their generic part moves into Campaign |

The first tools of basleracq (`basler_timed_*.cpp`, `cube2fits.py`, `cube2png.py`, `raw2png.py`, `fps_analysis.py`), its
small region-of-interest `.pfs`, `simulate_camera.sh` and `replay_video.sh` (replaced by the demo driver) and
`setup_meteor_root.sh` (replaced by the installer, `install/`) are no longer here: `git log -- drivers/basler` finds
them.

## Licence

MIT, as the rest of MeteorLink ([LICENSE](../../LICENSE)), with the agreement of the authors of basleracq.
