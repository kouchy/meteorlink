#!/usr/bin/env python3
"""The encoder of a night: the raw file of each event, or of each segment of a full recording, is replaced by a checked
video of its 8 high bits, for the launches that asked for it, and no other. Run with --help for the options.

The code is in meteorlink/recording/encoder.py.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the copy of MeteorLink, above tools/

from meteorlink.recording.encoder import main

# nothing is written nor removed in a folder of the nights of this machine that is read only (Machine > Disks and
# folders): the encoder does not start without knowing them
from meteorlink.campaign import disks
disks.install_marks(os.environ.get("METEORLINK_CAMPAIGN_CONFIG"), os.environ.get("METEORLINK_CAMPAIGN_BASE"))

if __name__ == "__main__":
    sys.exit(main())
