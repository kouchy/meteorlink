#!/usr/bin/env python3
"""The keeper of one launch: it writes the events of the launch and tells what could go. In witness mode, the
default and the one Campaign starts, IT REMOVES NOTHING. Run with --help for the options.

The code is in meteorlink/recording/keeper.py.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the copy of MeteorLink, above tools/

from meteorlink.recording.keeper import main

# nothing is written in a folder of the nights of this machine that is read only (Machine > Disks and folders): the
# keeper does not start without knowing them
from meteorlink.campaign import disks
disks.install_marks(os.environ.get("METEORLINK_CAMPAIGN_CONFIG"), os.environ.get("METEORLINK_CAMPAIGN_BASE"))

if __name__ == "__main__":
    sys.exit(main())
