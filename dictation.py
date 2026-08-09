#!/usr/bin/env python3
"""Entry point.

The implementation moved into the ``voicedictation`` package (TASK-315 Slice 1).
This shim is kept so `python dictation.py`, run.bat, and existing shell aliases
keep working unchanged.
"""

import sys

from voicedictation.app import main

if __name__ == "__main__":
    sys.exit(main())
