# Installation

MeteorLink runs on **Ubuntu 26.04** with Python 3.11 or newer (3.14 or newer reads the compressed segments without
any extra package). The scripts of `install/` set up a machine for one of two profiles:

| Profile | For | What is installed |
|---|---|---|
| `campaign` | the machine at the telescope | MeteorLink, the acquisition program (basleracq), FMDT, the GPS clock, the Wi-Fi access point, the remote desktop, the settings that keep a night alive |
| `catalog` | a server that only browses recorded nights | MeteorLink alone |

!!! info "Raspberry Pi 5"
    An installation on a Raspberry Pi 5 is planned and will be described here once it has been tried.

## Python packages

On the field machine, `install/install.sh` installs them from Ubuntu (`python3-numpy`, ...). Anywhere else, in a
virtual environment of its own:

```bash
python3 -m venv ~/.venv/meteorlink
~/.venv/meteorlink/bin/pip install -r requirements.txt
```

`requirements.txt` says what each package is for: [Cameras and dependencies](cameras.md#python-packages).

## The installation scripts

The rest of this page is `install/README.md`, the reference of the scripts.

--8<-- "install/README.md:3:"
