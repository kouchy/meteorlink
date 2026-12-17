#!/usr/bin/env python3
"""Compressed raw segments (.binz): compress, decompress, verify, measure. Run with --help for the commands.

The code is in meteorlink/review/segz.py; this file keeps the command where it has always been.
"""

import sys

from meteorlink.review.segz import main

if __name__ == "__main__":
    sys.exit(main())
