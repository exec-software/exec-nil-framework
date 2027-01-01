#!/usr/bin/env python3
"""Compare the installed Matrix graph reader and its binary VM program on pinned HVD1 fixtures."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase


def exercise(args, root):
    sys.path.insert(0, str(args.zip))
    from hive import data

    check = TestCase()
    check.assertEqual(Path(data.__loader__.archive).resolve(), args.zip)
    commands = ([args.tool], [args.vm, "--no-ai", "--strict-bounds", args.program, "--"])

    def run(arguments, status, expected):
        for command in commands:
            result = subprocess.run([*command, *map(str, arguments)], cwd=root, capture_output=True,
                                    text=True, timeout=30)
            case = (command[0].name, arguments)
            check.assertEqual(result.returncode, status, (case, result.stderr[:300]))
            check.assertEqual(result.stderr, "", case)
            check.assertEqual(len(result.stdout.splitlines()), 1, case)
            if isinstance(expected, str):
                check.assertEqual(result.stdout, expected + "\n", case)
            else:
                # Compare the entire record, including value types. In particular
                # a rejection must echo neither file paths nor partial data.
                actual = json.loads(result.stdout)
                check.assertEqual(json.dumps(actual, sort_keys=True), json.dumps(expected, sort_keys=True), case)

    def query(op, *arguments, **fields):
        run((op, *arguments), 0, dict(schema="hive.pick.v1", op=op, **fields))

    def refuse(reason, *arguments):
        status = 64 if reason in ("usage", "arguments") else 1
        run(arguments, status, dict(schema="hive.pick.v1", error=reason))

    def fixture(name, graph):
        path = root / (name + ".hvd")
        wire = bytes(graph)
        path.write_bytes(wire)
        return path, sha256(wire).hexdigest()

    run(("--version",), 0, "hivepick " + args.version)
    refuse("usage")
    refuse("usage", "owner", "missing")
    refuse("usage", "unknown", "ignored", "ignored", 0)

    # Repeated page, different page, backward reference, short final page.
    page = bytes(range(256)) * 16
    raw = page + page + page[::-1] + page + b"\x00\xfe"
    graph = data.DataGraph.pack(raw)
    blob = fixture("shared pages", graph)
    query("byte", *blob, len(raw) - 1, value=254)
    for offset, size in ((4095, 3), (8191, 4096), (12286, 4), (16383, 3)):
        query("bytes", *blob, offset, size, value=raw[offset:offset + size].hex())
    refuse("graph", "byte", blob[0], "0" * 64, 0)
    refuse("graph", "bytes", *blob, len(raw) - 1, 2)
    for invalid in ("", "+1", "-1", "1x", " 1", "１２", "8388608", "99999999999999999999"):
        refuse("arguments", "byte", *blob, invalid)
    for invalid in (0, 4097):
        refuse("arguments", "bytes", *blob, 0, invalid)

    # Pin the malformed layout itself. A valid first byte cannot hide an
    # invalid reference beyond the requested range or an incomplete payload.
    wire = bytes(graph)
    bad = bytearray(wire)
    struct.pack_into("<I", bad, 20 + 3 * 4, 0xffffffff)
    for invalid in (bad, wire[:19], wire[:-1], wire + b"!", data.DataGraph.pack(b"abc", kind="utf8")):
        refuse("graph", "byte", *fixture("invalid", invalid), 0)
    missing = root / "private source.hvd"
    refuse("read", "byte", missing, blob[1], 0)
    with missing.open("xb") as stream:
        stream.truncate(20 + 16384 * 4 + (8 << 20) + 1)
    refuse("read", "byte", missing, blob[1], 0)

    row = bytes.fromhex("9098bd255263")
    image = data.DataGraph.bgr24(2, 3, row + row[::-1] + row)
    picture = fixture("raster", image)
    query("pixel", *picture, 0, 2, value=0xbd9890)
    query("pixel", *picture, 1, 1, value=0x9098bd)
    refuse("graph", "pixel", *picture, 2, 0)
    refuse("graph", "pixel", *blob, 0, 0)
    refuse("graph", "byte", *picture, 0)
    for width in (0, 3, 16385):
        bad = bytearray(bytes(image))
        struct.pack_into("<I", bad, 8, width)
        refuse("graph", "pixel", *fixture("dimensions", bad), 0, 0)

    span = struct.Struct("<4i").pack
    first = span(2, 2, 7, 100)
    spans = fixture("overlap", data.DataGraph.pack(first + span(7, 2, 5, -200)))
    query("owner", *spans, 16, 5, 6, 2, record=0, value=100, offset=0, length=16)
    query("owner", *spans, 16, 5, 7, 2, record=1, value=-200, offset=16, length=16)
    query("owner", *spans, 16, 5, 12, 2, record=None, value=None, offset=None, length=0)
    refuse("graph", "owner", spans[0], blob[1], 16, 5, 7, 2)
    for coordinates in ((0, 5, 0, 0), (16, 16385, 0, 0), (16, 5, 16, 2), (16, 5, 7, 5)):
        refuse("arguments", "owner", *spans, *coordinates)
    for invalid in (b"", first[:-1], first * 2049):
        refuse("graph", "owner", *fixture("size", data.DataGraph.pack(invalid)), 16, 5, 7, 2)
    for later in (span(-1, 3, 1, 0), span(1, 3, 0, 0), span(1, 3, 2147483647, 0)):
        refuse("spans", "owner", *fixture("off row", data.DataGraph.pack(first + later)), 16, 5, 7, 2)

    # Eight windows include aliased payloads and the final signed tag.
    full = first * 2047 + span(0, 16383, 16384, -2147483648)
    query("owner", *fixture("maximum", data.DataGraph.pack(full)), 16384, 16384, 16383, 16383,
          record=2047, value=-2147483648, offset=32752, length=16)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("tool", "zip", "vm", "program"):
        parser.add_argument("--" + option, type=lambda path: Path(path).resolve(strict=True), required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="hive native pick ") as folder:
        exercise(args, Path(folder))


if __name__ == "__main__":
    main()
