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
| `acA1920-40um_meteor.pfs`, `acA2040-55um_meteor.pfs`, `acA1920-40um_roi.pfs` | camera settings (pylon) for the meteor cameras, and a small region of interest |
| `run_night.sh` | the night as Campaign starts it today (acquisition, FMDT loop, GPS log): its generic part moves into Campaign when Campaign uses the drivers |
| `simulate_camera.sh`, `replay_video.sh` | videos through the pylon camera emulator, or straight to FMDT: replaced by the demo driver (`drivers/demo/`) |
| `bin2binz.cpp` | test tool: a raw segment through the writer of `segz.hpp` |
| `setup_meteor_root.sh` | the one-time root setup of the Geminids 2026 machine (gpsd, chrony on the GPS, usbfs memory, tmux): replaced by the installer of MeteorLink (`install/`) |
| `basler_timed_acquisition.cpp`, `basler_timed_config_acquisition.cpp`, `basler_timed_config_cube.cpp`, `cube2fits.py`, `cube2png.py`, `raw2png.py`, `fps_analysis.py`, `log_gps.py` | the first acquisition and analysis tools, before `basler_meteor_night` (`log_gps.py` is still used by `run_night.sh` without gpsd) |

## Licence

MIT ([LICENSE](LICENSE)) for the files written by Adrien Cassagne: `basler_meteor_night.cpp`, `segz.hpp`,
`bin2binz.cpp`, `meteorlink-basler`, `driver.toml`, `run_night.sh`, `simulate_camera.sh`, `replay_video.sh`,
`setup_meteor_root.sh`, this README.

The following files were written by another author of basleracq (wholly or mostly, see `git log`); they are **not
covered by the MIT licence until that author agrees**: `basler_timed_acquisition.cpp`,
`basler_timed_config_acquisition.cpp`, `basler_timed_config_cube.cpp`, `cube2fits.py` (with changes by Adrien
Cassagne), `cube2png.py`, `raw2png.py`, `fps_analysis.py`, `log_gps.py`, the three `.pfs` files, and the first
version of the `Makefile` and `.gitignore`.
