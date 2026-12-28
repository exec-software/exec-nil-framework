#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Check the Windows compiler image produced by the host build."""
import argparse
from pathlib import Path
import struct


def stack_reserve(image: Path) -> int:
    with image.open("rb") as stream:
        dos = stream.read(64)
        if len(dos) != 64 or dos[:2] != b"MZ":
            raise ValueError("Expected a DOS header")
        stream.seek(struct.unpack_from("<I", dos, 60)[0])
        header = stream.read(24)
        if len(header) != 24 or header[:4] != b"PE\0\0":
            raise ValueError("Expected a PE signature and COFF header")
        size = struct.unpack_from("<H", header, 20)[0]
        optional = stream.read(size)
        if len(optional) != size or size < 80 or optional[:2] != b"\x0b\x02":
            raise ValueError("Expected a PE32+ compiler image")
        return struct.unpack_from("<Q", optional, 72)[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    reserve = stack_reserve(parser.parse_args().image)
    print(f"Windows compiler stack reserve is {reserve} bytes")
    if reserve < 8 * 1024 * 1024:
        raise SystemExit("Expected at least 8 MiB for compiling the Web fixtures")
