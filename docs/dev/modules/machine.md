# meteorlink.machine: the computer

The computer itself, for Campaign: audio and Bluetooth, the network (Wi-Fi access point, remote desktop), the file indexer, the time source (GPS and chrony).

| Module | Role |
|---|---|
| [`meteorlink.machine.machine`](#meteorlink.machine.machine) | Machine tab: meteor's own settings that the dashboard can change without sudo. |
| [`meteorlink.machine.sounds`](#meteorlink.machine.sounds) | Sounds of the dashboard: one bank of sounds, played by meteor itself (its audio output: Bluetooth speaker, jack...) and/or by the browsers, as set in the sound mixer (Machine tab). |
| [`meteorlink.machine.timesource`](#meteorlink.machine.timesource) | Time source of the machine (Machine tab, section Chrony): what chrony can follow, what it is set to follow, and the change of one for the other. |

!!! todo "To be written"
    For each module: its role in a few lines, a diagram where it helps, and an example of use; then the
    reference below, read from the docstrings.

## Reference

::: meteorlink.machine.machine
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.machine.sounds
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.machine.timesource
    options:
      show_root_heading: true
      heading_level: 3
