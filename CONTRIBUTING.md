# Contributing to MeteorLink

Thank you for helping. MeteorLink is small on purpose: read [the developer guide](https://kouchy.github.io/meteorlink/dev/) (also on the
documentation site) before a large change, and open an issue to discuss it.

## Set up

```bash
git clone https://github.com/kouchy/meteorlink && cd meteorlink
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
dev/run.sh                      # MeteorLink Campaign with a simulated night: http://127.0.0.1:8765/
```

No camera, FMDT or telescope is needed: see [Tests and local demos](https://kouchy.github.io/meteorlink/dev/testing/).

## A change

1. A branch of your own, from `dev`.
2. One change per commit; the message says what and why, in English.
3. Before each commit: `python3 dev/check_names.py`, `python3 dev/check_page.py`, and the test suites of what you
   changed. A new behaviour comes with its checks.
4. Update the documentation in the same commit: `docs/`, and the docstring of the module.
5. A change of the interface: look at it in the demo, in the three themes, and run the
   [regression bench](https://github.com/kouchy/meteorlink/blob/main/dev/regress/README.md) for Campaign.
6. Open a pull request against `dev`, saying what you checked.

## Rules

- Never write in recorded data; tests use temporary folders and the demos.
- No new required package without a reason: the field machine installs from Ubuntu only.
- Follow the layers and conventions of [Structure and conventions](https://kouchy.github.io/meteorlink/dev/structure/).

## Documentation

```bash
pip install -r requirements-docs.txt
zensical serve                  # http://127.0.0.1:8000/
```

By contributing, you agree that your contribution is published under the MIT licence of the project (code) and
CC-BY-4.0 (documentation).
