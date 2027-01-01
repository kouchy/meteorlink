#!/usr/bin/env python3
"""What the ageing of the nights would do now: which events would be encoded, in which order, and why. Nothing is written
nor removed, unless --do is given: Campaign does it by itself between the nights. Run with --help for the options.

The code is in meteorlink/recording/ageing.py.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the copy of MeteorLink, above tools/

from meteorlink.campaign import disks
from meteorlink.recording.ageing import main

# the folders of the nights of this machine, and those that are read only (Machine > Disks and folders)
disks.install_marks(os.environ.get("METEORLINK_CAMPAIGN_CONFIG"), os.environ.get("METEORLINK_CAMPAIGN_BASE"))

if __name__ == "__main__":
    sys.exit(main(roots=disks.night_bases()))
