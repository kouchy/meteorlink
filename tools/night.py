#!/usr/bin/env python3
"""The folder of a night: night.py migrate moves a night recorded in layout 1 or 2 into layout 3 (docs/users/night-layout.md).
Run with --help for the commands.

The code is in meteorlink/recording/layout.py (standard library only).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the copy of MeteorLink, above tools/

from meteorlink.recording.layout import main

if __name__ == "__main__":
    sys.exit(main())
