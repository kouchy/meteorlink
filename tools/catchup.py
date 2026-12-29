#!/usr/bin/env python3
"""A second look of FMDT at frames it did not see while a night recorded: one passage of the segments of a launch
given to a run of FMDT of its own, at low priority. IT REMOVES NOTHING. Run without argument for its use.

The code is in meteorlink/recording/catchup.py.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the copy of MeteorLink, above tools/

from meteorlink.recording.catchup import main

# nothing is written in a folder of the nights of this machine that is read only (Machine > Disks and folders): the
# program does not start without knowing them
from meteorlink.campaign import disks
disks.install_marks(os.environ.get("METEORLINK_CAMPAIGN_CONFIG"), os.environ.get("METEORLINK_CAMPAIGN_BASE"))

if __name__ == "__main__":
    sys.exit(main())
