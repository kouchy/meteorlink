#!/usr/bin/env python3
"""The night runner of MeteorLink Campaign: records the night Campaign planned (camera driver, FMDT, GPS log), in its
own systemd user unit, meteorlink-night@<runner>.service (one per camera that records), so that the night never
depends on the dashboard.

    nightrun.py run --state-dir ~/.local/state/meteorlink --runner east      (what the unit runs; Campaign starts it)

The code is in meteorlink/campaign/nightrun.py (standard library only).
"""

import sys

from meteorlink.campaign.nightrun import main

if __name__ == "__main__":
    sys.exit(main())
