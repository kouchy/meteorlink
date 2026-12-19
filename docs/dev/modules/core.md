# The shared core

Configuration, the state folder, JSON files written atomically, commands: what every part of MeteorLink uses.

| Module | Role |
|---|---|
| [`meteorlink.core`](#meteorlink.core) | Shared state and small helpers of the dashboard: configuration, state folder, JSON files, commands. |
| [`meteorlink.roles`](#meteorlink.roles) | Roles of the dashboard: who may change things, who is connected, who signs the annotations. |
| [`meteorlink.web`](#meteorlink.web) | HTTP side of the dashboard: who sends a request, the routes, the answers. |

!!! todo "To be written"
    For each module: its role in a few lines, a diagram where it helps, and an example of use; then the
    reference below, read from the docstrings.

## Reference

::: meteorlink.core
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.roles
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.web
    options:
      show_root_heading: true
      heading_level: 3
