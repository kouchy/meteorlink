# The Python package

The code that reads the recordings is a plain Python package, `meteorlink.review`, usable without the servers: in a
notebook, a script, or a pipeline of your own. It never writes in a night.

!!! info "Installation"
    Until the package is published on PyPI, use it from a clone of the repository:

    ```bash
    git clone https://github.com/kouchy/meteorlink
    export PYTHONPATH=$PWD/meteorlink
    pip install numpy zstandard      # zstandard: before Python 3.14 only
    ```

## Read a session, whatever its format

```python
from meteorlink.review import formats

s = formats.open_session("/data/geminids/2026-12-13")   # the format is recognised from the files
print(s.frames, s.width, s.height, s.fps, s.start_utc)

raw = s.frame(0)            # the bytes of one frame, as the camera gave them
pix = s.pixels(0)           # the same frame as 16-bit values (a numpy array when numpy is installed)
t = s.time_of(1000)         # UTC time of frame 1000, in seconds since 1970
i = s.index_at(s.start_utc + 60)    # the frame one minute after the start
```

## Command line tools

```bash
python3 segz.py info seg_20261213_200000.000000.binz      # what a segment holds
python3 segz.py verify NIGHT --against COPY               # two copies hold the same frames
python3 logz.py cat frame_logs.logz 1200                  # the log of FMDT for frame 1200
python3 logz.py info frame_logs.logz
```

## Reference

::: meteorlink.review.formats
    options:
      show_source: false
      members: [open_session, probe, reader, FormatError]

!!! todo "To be written"
    The reference of `segz` and `logz` (readers and writers), the ground truth (`groundtruth`) and the tracks of FMDT,
    with examples.
