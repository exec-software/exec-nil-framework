#!/usr/bin/env python3
"""Compare Linux root admission and identity-bound snapshot reads on hosted routes."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
RELATIVE = "nested/bytes-λ.bin"
CONTENT = bytes(range(256))


def run(command, directory):
    result = subprocess.run(command, cwd=directory, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=30)
    if result.returncode or result.stderr:
        raise AssertionError((command, result.returncode, result.stdout, result.stderr))
    return result.stdout


def identity(directory):
    info = directory.stat()
    return f"{info.st_dev}:{info.st_ino}"


def snapshots(root, previous):
    yield (str(root) + "/.",), [root.resolve(), identity(root)]
    yield (".",), ["file.inspect_rooted_directory: invalid absolute root directory"]
    for relative, content in ((RELATIVE, CONTENT), ("empty", b"")):
        stamp = (root / relative).stat().st_mtime_ns // 1_000_000
        yield (root, identity(root), relative, len(content)), [
            stamp, hashlib.sha256(content).hexdigest(), *content,
        ]
    # An earlier directory occupied the exact same path. Its identity must
    # never admit the replacement, even when the requested file exists.
    for token, limit, error in (
        (previous, 256, "file.read_rooted_snapshot: root identity changed"),
        ("", 256, "file.read_rooted_snapshot: invalid arguments"),
        (identity(root), 255, "file.read_rooted_snapshot: input exceeds maximum_bytes"),
        (identity(root), -1, "file.read_verified_rooted_snapshot: invalid arguments"),
        (identity(root), 536870913, "file.read_verified_rooted_snapshot: invalid arguments"),
    ):
        yield (root, token, RELATIVE, limit), [error]


def routes(args, directory, lang):
    source = HERE / ("verified_rooted_snapshot." + lang)
    compiler = [args.compiler, "--quiet", "--no-stdlib", "--sdk-path", args.nilstd]
    flags = ["--emit-binary-nil"] if lang == "matrix" else []
    artifact = directory / (lang + ".nil")
    run([*compiler, "--no-bundle", *flags, "-o", artifact, source], directory)
    yield "vm", [args.interpreter, "--strict-bounds", "--no-ai", artifact, "--"]
    bundle = directory / (lang + "-bundle")
    run([*compiler, *flags, "-o", bundle, source], directory)
    yield "bundle", [bundle, "--strict-bounds", "--no-ai", "--"]
    if args.llvm == "ON":
        obj = directory / (lang + ".o")
        linked = directory / (lang + "-linked")
        run([args.assembler, "-o", obj, artifact], directory)
        run([args.linker, "--runtime", args.runtime, "-o", linked, obj], directory)
        yield "linked", [linked]
        native = directory / (lang + "-native")
        run([*compiler, "--native", "-o", native, source], directory)
        yield "native", [native]
        yield "jit", [*compiler, "--native", "--jit", "-o", directory / (lang + "-jit"), source, "--"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ("compiler", "interpreter", "assembler", "linker", "runtime", "nilstd"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nil verified ") as temp:
        directory = Path(temp)
        root = directory / "workspace-ω"
        root.mkdir()
        previous = identity(root)
        root.rename(directory / "old workspace")
        (root / RELATIVE).parent.mkdir(parents=True)
        (root / RELATIVE).write_bytes(CONTENT)
        (root / "empty").touch()
        cases = list(snapshots(root, previous))
        for lang in ("ny", "matrix"):
            for route, command in routes(args, directory, lang):
                for arguments, lines in cases:
                    expected = "".join(f"{line}\n" for line in lines).encode()
                    output = run([*command, *map(str, arguments)], directory)
                    if output != expected:
                        raise AssertionError((lang, route, arguments, output, expected))
                print(lang, route, "verified rooted snapshots passed")


if __name__ == "__main__":
    main()
