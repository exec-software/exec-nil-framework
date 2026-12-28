#!/usr/bin/env python3
"""Exercise the Hivemind source operations independently of the LLVM backend."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--assembler", required=True, type=Path)
    assembler = parser.parse_args().assembler.resolve(strict=True)

    with tempfile.TemporaryDirectory(prefix="nilassembler-hvb-") as directory:
        root = Path(directory)

        def run(*args: str, expect: int = 0) -> bytes:
            process = subprocess.run(
                [assembler, *args], cwd=root, capture_output=True, timeout=10
            )
            if process.returncode != expect or (not expect and process.stderr):
                raise AssertionError(f"{args}: {process!r}")
            if expect and (not process.stderr or process.stdout):
                raise AssertionError(f"{args}: expected diagnostics only: {process!r}")
            return process.stdout

        # Raw source bytes are independent of the encoder under test. The text
        # contains a quote, backslash, NUL and LF among ordinary characters.
        original = bytes.fromhex(
            "11 01 04 74 65 73 74 00 "                 # module test
            "12 01 04 6d 61 69 6e 01 03 69 33 32 1a "  # main -> i32, block
            "1c 2d 01 06 61 22 5c 00 0a 62 00 "        # println(string)
            "1b 2e 02 01 30 00 00 00"                  # return 0, end block, fn
        )
        source = root / "test.hvb"
        source.write_bytes(original)
        if run("--hvb-check", source.name):
            raise AssertionError("--hvb-check should be silent on success")
        dump = json.loads(run("--hvb-dump", source.name))
        nodes = dump["nodes"]
        if dump["bytes"] != len(original) or any(
            not (0 <= n["offset"] < n["end"] <= len(original))
            or original[n["offset"]] != n["opcode"]
            for n in nodes
        ):
            raise AssertionError(f"invalid node byte ranges: {dump}")
        spans = {n["name"]: (n["offset"], n["end"], n["depth"]) for n in nodes}
        if (spans["module_decl"] != (0, 8, 0)
                or spans["function_decl"] != (8, len(original), 0)
                or spans["string_lit"] != (22, 31, 3)):
            raise AssertionError(f"unexpected node boundaries: {dump}")

        out = root / "out.hvb"
        run("--hvb-roundtrip", source.name, "-o", out.name)
        if out.read_bytes() != original:
            raise AssertionError("round trip changed a canonical stream")
        run("--hvb-roundtrip", source.name, "-o", source.name, expect=2)
        alias = root / "alias.hvb"
        os.link(source, alias)
        run("--hvb-roundtrip", source.name, "-o", alias.name, expect=2)

        out.write_bytes(b"preserve")
        bad = root / "bad.hvb"
        bad.write_bytes(original[:-1])
        run("--hvb-check", bad.name, expect=1)
        run("--hvb-dump", bad.name, expect=1)
        run("--hvb-roundtrip", bad.name, "-o", out.name, expect=1)
        run("--hvb-check", "--hvb-dump", source.name, expect=2)
        run("--hvb-roundtrip", source.name, expect=2)
        run("--hvb-check", source.name, "-o", out.name, expect=2)
        run("--target", "unknown", "--hvb-dump", source.name, expect=2)
        if source.read_bytes() != original or out.read_bytes() != b"preserve":
            raise AssertionError("failed operation modified a file")


if __name__ == "__main__":
    main()
