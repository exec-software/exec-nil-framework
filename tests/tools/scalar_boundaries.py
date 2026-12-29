#!/usr/bin/env python3
"""Keep integer conversions at real width, source and explicit cast boundaries."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


# Binding, destination, initializer, instructions immediately before its store, output.
CASES = (
    ("limit", "i32", "2147483647", ("PUSH_CONST 2147483647", "CAST i32"), 2147483647),
    ("wrapped", "i32", "limit + 1", ("ADD i32",), -2147483648),
    ("negative", "i32", "-wrapped", ("NEG i32",), -2147483648),
    ("signed", "i64", "9223372036854775807 + 1", ("ADD i64",), -9223372036854775808),
    ("byte", "u8", "511 as u8", ("PUSH_CONST 511", "CAST u8"), 255),
    ("mask", "u8", "byte & (15 as u8)", ("BIT_AND u8",), 15),
    ("half", "u16", "(0 as u16) - (1 as u16)", ("SUB u16",), 65535),
    ("high", "u32", "(1 as u32) << 31", ("SHL u32",), 2147483648),
    ("word", "u64", "(1 as u64) << 63", ("SHL u64",), 9223372036854775808),
    ("shifted", "i32", "wrapped >> 2", ("SHR i32",), -536870912),
    ("product", "i32", "limit * 2", ("MUL i32",), -2),
    ("quotient", "i32", "(-7) / 3", ("DIV i32",), -2),
    ("remainder", "i32", "(-7) % 3", ("MOD i32",), -1),
    ("bits", "i32", "8 | 4", ("BIT_OR i32",), 12),
    ("toggled", "i32", "bits ^ 5", ("BIT_XOR i32",), 9),
    ("wide", "i64", "limit + 1", ("ADD i32", "CAST i64"), -2147483648),
    ("narrow", "i32", "4294967296 + 7", ("ADD i64", "CAST i32"), 7),
    ("unsigned", "u32", "(limit + 1) as u32", ("ADD i32", "CAST u32"), 2147483648),
    ("explicit", "i32", "(limit + 1) as i32", ("ADD i32", "CAST i32"), -2147483648),
    ("split", "i32", "(\n        limit + 1)", ("ADD i32", "CAST i32"), -2147483648),
)


def check_stores(text):
    instructions = [" ".join(line.partition(";")[0].split()) for line in text.splitlines()
                    if line.strip() and not line.lstrip().startswith("#")]
    for name, _, _, expected, _ in CASES:
        index = instructions.index("STORE_LOCAL " + name)
        actual = tuple(instructions[index - len(expected):index])
        assert actual == expected, (name, actual, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="scalar boundaries ") as folder:
        root = Path(folder)
        source = root / "boundaries.ny"
        lines = [f"    let {name}: {kind} = {expr}" for name, kind, expr, *_ in CASES]
        lines.extend(f"    println({name})" for name, *_ in CASES)
        source.write_text("fn main() -> i32\n" + "\n".join(lines) + "\n    return 0\nend fn\n",
                          encoding="utf-8")
        expected = "".join(f"{row[-1]}\n" for row in CASES)

        def run(*command):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=60)
            assert result.returncode == 0, (command, result.stdout, result.stderr)
            return result.stdout

        base = [compiler, "--quiet", "--no-stdlib", source]
        for binary in (False, True):
            artifact = root / ("binary.nil" if binary else "text.nil")
            flags = ["--emit-binary-nil"] if binary else []
            run(*base, "--no-bundle", "--debug-info", *flags, "-o", artifact)
            if not binary:
                check_stores(artifact.read_text(encoding="utf-8"))
            output = run(interpreter, "--no-ai", artifact)
            assert output == expected, (artifact, output, expected)
        if args.llvm == "ON":
            native = root / ("boundaries.exe" if os.name == "nt" else "boundaries")
            run(*base, "--native", "-o", native)
            output = run(native)
            assert output == expected, (native, output, expected)


if __name__ == "__main__":
    main()
