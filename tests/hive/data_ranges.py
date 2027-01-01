#!/usr/bin/env python3
"""Probe one checked HVD1 range from each frontend, including aliased pages."""

import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Graph, link
from hive.data import DataGraph

READER = "nil::std::hive::hive_data_bytes"
PAGE = bytes(range(256)) * 16
DATA = PAGE + PAGE + PAGE[::-1] + PAGE + b"\xfe\x00"
GRAPH = DataGraph.pack(DATA)
PIN = GRAPH.sha256
WIRE = bytes(GRAPH)
# Same payload twice, a backwards reference, the short page, a stale pin.
PROBES = [(4095, 4, PIN), (12286, 5, PIN), (16383, 3, PIN), (0, 1, "0" * 64)]


def programs():
    graph = Graph()
    blob = graph.call("nil::std::core::Convert::hex_to_bytes", WIRE.hex())
    matrix = ["book range-reader", "read everything from nil.std.core", "read nil.std.hive.data",
              "main returns override integer begin paragraph",
              f'    value blob is Convert.hex-to-bytes with "{WIRE.hex()}"']
    ny = ["import nil.std.core", "import nil.std.hive.data", "fn main() -> i32",
          f'    let blob = Convert.hex_to_bytes("{WIRE.hex()}")']
    for n, (offset, length, pin) in enumerate(PROBES):
        value = graph.call(READER, blob, pin, offset, length)
        graph.print(graph.call("nil::std::core::Convert::bytes_to_hex", value))
        matrix.append(f'    value item{n} is nil.std.hive::hive-data-bytes with blob, "{pin}", {offset}, {length}')
        matrix.append(f"    say Convert.bytes-to-hex with item{n}")
        ny.append(f'    println(Convert.bytes_to_hex({READER}(blob, "{pin}", {offset}, {length})))')
    graph.ret(0)
    matrix.extend(["    give 0", "end paragraph"])
    expected = "".join((DATA[o:o + n].hex() if pin == PIN else "") + "\n" for o, n, pin in PROBES)
    yield "hvb", link("nil.std.core", public=True, glob=True) + link("nil.std.hive.data") + bytes(graph), expected
    yield "matrix", ("\n".join(matrix) + "\n").encode(), expected

    # A full-width read crosses two pages. Editing the copy must leave the
    # graph and the other logical users of its first physical page untouched.
    ny.extend([f'    let copied = {READER}(blob, "{PIN}", 1, 4096)',
               '    println(copied.len())', '    println(copied[4095] as i32)',
               '    copied[0] = 19 as u8',
               f'    println(nil::std::hive::hive_data_byte(blob, "{PIN}", 4097))'])
    expected += "4096\n0\n1\n"
    for offset, length in ((-1, 1), (0, -1), (0, 0), (0, 4097), (len(DATA) - 1, 2), (2147483647, 2)):
        ny.append(f'    println({READER}(blob, "{PIN}", {offset}, {length}).len())')
        expected += "0\n"
    # Re-pin each malformed layout to exercise checks after the first page.
    short_alias = WIRE[:36] + bytes(4) + WIRE[40:-2]
    for data in (short_alias, WIRE[:-1], WIRE + b"!", bytes(DataGraph.pack(b"abc", kind="utf8")),
                 bytes(DataGraph.bgr24(1, 1, b"abc")), bytes(DataGraph.pack(b""))):
        ny.append(f'    println({READER}(Convert.hex_to_bytes("{data.hex()}"), '
                  f'"{sha256(data).hexdigest()}", 0, 1).len())')
        expected += "0\n"
    ny.extend(["    return 0", "end fn"])
    yield "ny", ("\n".join(ny) + "\n").encode(), expected


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    modes = {"text": ["--no-bundle"], "binary": ["--no-bundle", "--emit-binary-nil"]}
    if args.llvm == "ON":
        modes["native"] = ["--native"]
    with tempfile.TemporaryDirectory(prefix="hive ranges ") as tmp:
        root = Path(tmp).resolve()
        for ext, data, expected in programs():
            source = root / ("ranges." + ext)
            source.write_bytes(data)
            for mode, flags in modes.items():
                dest = root / ("reader.exe" if mode == "native" else "reader.nil")
                subprocess.run([args.compiler.resolve(), "-q", "--no-stdlib", "-I", ROOT / "nilstd/src",
                                *flags, source, "-o", dest], cwd=root, check=True, timeout=60)
                command = [dest] if mode == "native" else [args.interpreter.resolve(), "--strict-bounds", dest]
                result = subprocess.check_output(command, cwd=root, timeout=30, text=True)
                assert result == expected, (ext, mode, result, expected)


if __name__ == "__main__":
    main()
