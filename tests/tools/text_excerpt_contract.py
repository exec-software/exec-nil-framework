#!/usr/bin/env python3
"""Verify bounded text excerpts across both standalone NIL encodings."""

from argparse import ArgumentParser
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="nil-text-excerpt-") as temporary:
        room = Path(temporary)
        file_size = 2 * 1024 * 1024
        long_line = room / "long-line.txt"
        long_line.write_bytes(b"x" * (file_size - 2) + b"\nZ")
        many_lines = room / "many-lines.txt"
        many_lines.write_bytes(b"\n" * (file_size - 1) + b"Z")
        source = options.root / "tests/matrix/text-excerpt.matrix"
        stdlib = options.root / "nilstd/src"
        for encoding in ([], ["--emit-binary-nil"]):
            artifact = room / "excerpt.nil"
            subprocess.run([options.compiler, "--quiet", "--no-bundle", *encoding, "-I", stdlib,
                            "--output", artifact, source], cwd=room, check=True, timeout=20)
            subprocess.run([options.interpreter, "--no-ai", artifact, "--", long_line, many_lines],
                           cwd=room, check=True, timeout=5)


if __name__ == "__main__":
    main()
