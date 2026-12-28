#!/usr/bin/env python3
"""Check all six directions of calls between Hivemind, Ny and Matrix."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from sdk_artifact_validation import is_nil_library

SOURCES = ROOT / "hive" / "samples" / "interop"
CHAIN = ("ny_first", "mx_first", "hive_mid", "mx_second", "ny_second", "hive_leaf")
# The leaf doubles the input. Each caller appends a digit as the stack unwinds.
# The second input exceeds 32 bits before it crosses even the first boundary.
EXPECTED = "".join(f"{2 * value}123456\n" for value in (7, 5_000_000_000))


def check_calls(module):
    """The six identically named functions must resolve to distinct symbols."""
    functions = dict(re.findall(
        r"^function (\w+)([^\n]*\n.*?)^end function", module, re.MULTILINE | re.DOTALL
    ))
    caller = "main"
    for page in CHAIN:
        callee = page + "__relay"
        if not re.match(r"\(raw: i64\) -> i64:", functions.get(callee, "")):
            raise AssertionError(f"missing or incorrect i64 signature for {callee}")
        targets = re.findall(r"^\s*CALL\s+(\w+__relay)\s+1\b", functions.get(caller, ""), re.MULTILINE)
        if targets != [callee] * (2 if caller == "main" else 1):
            raise AssertionError(f"{caller} should call {callee}, got {targets}")
        caller = callee


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--interpreter", required=True, type=Path)
    parser.add_argument("--llvm", required=True, choices=("ON", "OFF"))
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)

    with tempfile.TemporaryDirectory(prefix="hive-cross-calls-") as directory:
        root = Path(directory)

        def run(*command):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise AssertionError(
                    f"{command} exited with {result.returncode}\n{result.stdout}{result.stderr}"
                )
            return result.stdout

        def check_output(route, *command):
            actual = run(*command)
            if actual != EXPECTED:
                raise AssertionError(f"{route}: expected {EXPECTED!r}, got {actual!r}")

        # Only the entry point is supplied. Starting outside the fixture tree
        # forces resolution of all six dependencies through the include root.
        build = [compiler, "--no-stdlib", "-I", SOURCES, SOURCES / "main.hvb"]
        for route, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            artifact = root / (route + ".nil")
            run(*build, "--no-bundle", *flags, "-o", artifact)
            data = artifact.read_bytes()
            if data.startswith(b"NIL\0") != (route == "binary"):
                raise AssertionError(f"expected {route} NIL")
            if route == "text":
                check_calls(artifact.read_text(encoding="utf-8"))
            check_output(route, interpreter, artifact)

        if args.llvm == "ON":
            app = root / ("relay.exe" if os.name == "nt" else "relay")
            run(*build, "--native", "-o", app)
            check_output("native", app)

        # Consume an embedded binary source through a Ny importer. There
        # is no fallback .hvb leaf in this separate dependency directory.
        libs = root / "packaged"
        libs.mkdir()
        for file in SOURCES.iterdir():
            if file.suffix in (".ny", ".matrix", ".hvb") and file.name != "hive_leaf.hvb":
                shutil.copyfile(file, libs / file.name)
        leaf = libs / "hive_leaf.nil"
        run(compiler, "--no-stdlib", "--no-bundle", "--emit-binary-nil",
            "--emit-library", SOURCES / "hive_leaf.hvb", "-o", leaf)
        assert is_nil_library(leaf)
        packed = [compiler, "--no-stdlib", "-I", libs, libs / "main.hvb"]
        run(*packed, "--no-bundle", "--emit-binary-nil", "-o", artifact)
        check_output("embedded HVB", interpreter, artifact)
        if args.llvm == "ON":
            run(*packed, "--native", "-o", app)
            check_output("embedded HVB native", app)

        # Only HVB payloads may contain NUL. Keep the same bytes and length
        # but label this payload as Matrix so the library reader must fail.
        raw = leaf.read_bytes()
        assert b"hive_leaf.hvb" in raw
        leaf.write_bytes(raw.replace(b"hive_leaf.hvb", b"hive_leaf.mat"))
        assert not is_nil_library(leaf)
        bad = subprocess.run([*packed, "--no-bundle", "-o", artifact], cwd=root,
                             capture_output=True, timeout=30)
        assert bad.returncode == 1 and b"unsafe source entry" in bad.stderr, bad


if __name__ == "__main__":
    main()
