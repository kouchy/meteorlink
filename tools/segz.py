#!/usr/bin/env python3
"""Compressed raw segments (.binz): compress, decompress, verify, measure. Run with --help for the commands.

The code is in meteorlink/recording/segz.py; this file is its command (tools/README.md).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the copy of MeteorLink, above tools/

from meteorlink.recording.segz import main

try:   # nothing is written in a folder of the nights of this machine that is read only (Machine > Disks and folders)
    from meteorlink.campaign import disks
    disks.install_marks(os.environ.get("METEORLINK_CAMPAIGN_CONFIG"), os.environ.get("METEORLINK_CAMPAIGN_BASE"))
except ImportError:   # a copy of the tools without Campaign: no folder of the nights is known here
    pass

if __name__ == "__main__":
    sys.exit(main())
