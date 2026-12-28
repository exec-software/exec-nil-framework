#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Verify the assembled checkout using the command in the unit guides."""
import argparse
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["verify"])
    parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    return subprocess.call([sys.executable, "-I", str(root / "scripts/check_unit_drift.py"),
                            "--local"], cwd=root)


if __name__ == "__main__":
    sys.exit(main())
