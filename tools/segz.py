#!/usr/bin/env python3
"""Compressed raw segments (.binz): compress, decompress, verify, measure. Run with --help for the commands.

The code is in meteorlink/recording/segz.py; this file is its command (tools/README.md).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the copy of MeteorLink, above tools/

from meteorlink.recording.segz import main

if __name__ == "__main__":
    sys.exit(main())
