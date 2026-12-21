# Contributing to MeteorLink

Thank you for helping. MeteorLink is small on purpose: read [the developer guide](https://kouchy.github.io/meteorlink/dev/) (also on the
documentation site) before a large change, and open an issue to discuss it.

## Set up

```bash
git clone https://github.com/kouchy/meteorlink && cd meteorlink
python3 -m venv ~/.venvs/meteorlink                        # Python 3.11 or newer
~/.venvs/meteorlink/bin/pip install -r requirements.txt
dev/run.sh                      # MeteorLink Campaign with a simulated night: http://127.0.0.1:8765/
```

No camera, FMDT or telescope is needed. ffmpeg and Node.js are optional: some tests and the check of the page use
them. Every test suite, what it covers and what it needs:
[Tests and local demos](https://kouchy.github.io/meteorlink/dev/testing/).

## A change

1. A branch of your own, from `main`.
2. One change per commit. Its message is in English: a first line in the imperative that says what changes
   (`Start: one line per acquisition above the button`), then why when it is not obvious.
3. Before each commit, with the Python of the virtual environment:

    ```bash
    PY=~/.venvs/meteorlink/bin/python
    $PY dev/check_names.py          # names and layers of the Python code: 0 problem(s)
    $PY dev/check_page.py           # the scripts of the pages (needs Node.js): 0 problem(s)
    $PY -B dev/test_segz.py         # and the test suites of what you changed
    ```

    A new behaviour comes with its checks in the matching `dev/test_*.py`. A pull request runs every suite on
    GitHub (`.github/workflows/tests.yml`, Linux); run those of what you changed before you push.
4. Update the documentation in the same commit: `docs/`, and the docstring of the module (the reference of the
   modules is read from the docstrings).
5. A change of the interface: look at it in the demo, in every theme (Outdoor and Indoor in Campaign; Light, Dark
   and Night in the Catalog), and run the
   [regression bench](https://github.com/kouchy/meteorlink/blob/main/dev/regress/README.md) for Campaign.
6. Open a pull request against `main`, saying what you changed, why, and what you checked (the suites run, the
   demo looked at, a real camera or not).

A bug, a question, an idea: open an issue. For a bug, say the version (`git rev-parse --short HEAD`), the system,
the camera driver, and what the Logs tab or the terminal says. Never attach a file that holds a password or a
key.

## Rules

- Never write in recorded data; tests use temporary folders and the demos.
- No new required package without a reason: the field machine installs from Ubuntu only.
- No disk name, night, user, host name or absolute path of your machine in the code or the documentation.
- Follow the layers and conventions of [Structure and conventions](https://kouchy.github.io/meteorlink/dev/structure/).
- A new camera is a [camera driver](https://kouchy.github.io/meteorlink/dev/camera-drivers/), not a change of
  Campaign.

## Documentation

```bash
~/.venvs/meteorlink/bin/pip install -r requirements-docs.txt
~/.venvs/meteorlink/bin/zensical serve                  # http://127.0.0.1:8000/
```

The diagrams of `docs/assets/diagrams/` are SVG files written by hand: system fonts, a `<title>` and a `<desc>`,
colours for light and dark (`prefers-color-scheme`). Look at one in both before you commit it.

Everyone who takes part follows the [code of conduct](https://github.com/kouchy/meteorlink/blob/main/CODE_OF_CONDUCT.md). A vulnerability is never reported in
a public issue: see [SECURITY.md](https://github.com/kouchy/meteorlink/blob/main/SECURITY.md). Add a line to the "Unreleased" part of
[CHANGELOG.md](https://github.com/kouchy/meteorlink/blob/main/CHANGELOG.md) for a change a user or a driver author would notice.

By contributing, you agree that your contribution is published under the [MIT licence](https://github.com/kouchy/meteorlink/blob/main/LICENSE) of the
project, code and documentation alike.
