#!/usr/bin/env python3
"""Exercise read-only structured inspection through the Linux interpreter CLI."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def run(executable, *arguments, cwd):
    return subprocess.run([str(executable), *map(str, arguments)], cwd=cwd,
                          capture_output=True, check=False, timeout=15)


def compile_module(compiler, root, source, output, *flags):
    result = run(compiler, "--quiet", "--no-bundle", *flags, source, "-o", output, cwd=root)
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def inspect(interpreter, root, artifact, identity=None):
    if identity is None:
        info = root.stat()
        identity = f"{info.st_dev}:{info.st_ino}"
    return run(interpreter, "--inspect-module", artifact, "--workspace-root", root,
               "--workspace-root-identity", identity, cwd=root)


def report(result):
    assert result.returncode == 0 and not result.stderr, result.stderr.decode(errors="replace")
    assert len(result.stdout) <= 16 * 1024 * 1024
    return json.loads(result.stdout.decode("utf-8"))


def rejected(result, message):
    assert result.returncode != 0 and not result.stdout, result.stdout
    assert message in result.stderr.decode(errors="replace"), result.stderr


def mapped_sources(inspection):
    return [instruction["source"] for fn in inspection["functions"]
            for instruction in fn["instructions"] if "source" in instruction]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--interpreter", required=True, type=Path)
    args = parser.parse_args()
    if not sys.platform.startswith("linux"):
        parser.exit(0, "Skipping Linux workspace module inspection.\n")
    compiler = args.compiler.resolve()
    interpreter = args.interpreter.resolve()

    with tempfile.TemporaryDirectory(prefix="nil inspection ") as scratch:
        temp = Path(scratch)
        root = temp / "project Ω"
        root.mkdir()
        source = root / "main.ny"
        source.write_text('fn main() -> i32\n    println("only during execution ✦")\n    return 0\nend fn\n',
                          encoding="utf-8")
        binary = root / "compiled.nil"
        compile_module(compiler, root, source, binary, "--emit-binary-nil", "--debug-info")
        raw = binary.read_bytes()
        original = report(inspect(interpreter, root, binary.name))
        assert original["format"] == "binary" and original["debugInfo"], original
        assert original["path"] == binary.name and original["byteLength"] == len(raw), original
        assert any(mapped.get("workspacePath") == source.name for mapped in mapped_sources(original))
        assert run(interpreter, "--no-ai", binary.name, cwd=root).stdout.decode("utf-8") == "only during execution ✦\n"

        marker = "only during execution ✦".encode()
        assert raw.count(marker) == 1
        damaged_marker = b"\xff" + marker[1:]
        binary.write_bytes(raw.replace(marker, damaged_marker))
        constants = report(inspect(interpreter, root, binary.name))["constants"]
        assert {"encoding": "hex", "byteLength": len(marker), "value": damaged_marker.hex()} in [
            {key: value for key, value in constant.items() if key != "name"} for constant in constants]

        # The inspector can show metadata paths outside the workspace. Neither
        # an escaped source path nor a link through it is a navigation target.
        outside = temp / source.name
        source.rename(outside)
        source.symlink_to(outside)
        assert all("workspacePath" not in item for item in mapped_sources(
            report(inspect(interpreter, root, binary.name))))
        external_binary = root / "external.nil"
        compile_module(compiler, root, outside, external_binary, "--emit-binary-nil", "--debug-info")
        external = mapped_sources(report(inspect(interpreter, root, external_binary.name)))
        assert any(Path(item["path"]) == outside for item in external), external
        assert all("workspacePath" not in item for item in external), external

        library_source = root / "library.ny"
        library_source.write_text("pub fn library_value() -> i32\n    return 17\nend fn\n", encoding="utf-8")
        library = root / "library.nil"
        compile_module(compiler, root, library_source, library, "--emit-library", "--emit-binary-nil")
        result = report(inspect(interpreter, root, library.name))
        assert result["library"] and result["version"] == 2, result
        assert any("library_value" in fn["name"] for fn in result["functions"]), result
        assert result["embeddedSources"] == [{"path": library_source.name,
                                               "byteLength": library_source.stat().st_size}], result
        rejected(run(interpreter, "--no-ai", library.name, cwd=root), "no 'main' entry point")

        artifact_link = root / "link.nil"
        artifact_link.symlink_to(binary)
        rejected(inspect(interpreter, root, artifact_link.name), "Cannot inspect NIL")
        rejected(inspect(interpreter, root, binary.name, "0:0"), "Cannot inspect NIL")
        oversized = root / "oversized.nil"
        with oversized.open("wb") as stream:
            stream.truncate(16 * 1024 * 1024 + 1)
        rejected(inspect(interpreter, root, oversized.name), "Cannot inspect NIL")

    print("Verified read-only NIL module inspection, rooted source links, libraries, and binary constants.")


if __name__ == "__main__":
    main()
