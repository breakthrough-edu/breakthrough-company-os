#!/usr/bin/env python3
"""A stand-in for `pmset -g batt`: a desktop on AC power, or a laptop when FAKE_PMSET_BATTERY=1."""
import os
import sys

if sys.argv[1:] != ["-g", "batt"]:
    sys.exit(1)
print("Now drawing from 'AC Power'")
if os.environ.get("FAKE_PMSET_BATTERY") == "1":
    print(" -InternalBattery-0 (id=4653155)\t100%; charged; 0:00 remaining present: true")
