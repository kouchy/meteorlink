#!/usr/bin/env python3
"""Per-frame logs of FMDT in one compressed file (.logz): pack, unpack, verify. Run with --help for the commands.

The code is in meteorlink/recording/logz.py; the format is in docs/fmdt-log-format.md.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the copy of MeteorLink, above tools/

from meteorlink.recording.logz import main

if __name__ == "__main__":
    sys.exit(main())
