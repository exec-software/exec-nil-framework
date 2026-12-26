#!/usr/bin/env python3
"""Interpreter selection and persisted execution semantics in app bundles."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "routes"))
from ny_route_matrix import validate_bundle


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith(("NIL_", "NY_"))}
    checks = 0
    with tempfile.TemporaryDirectory(prefix="nil bundle contract ; ") as directory:
        root = Path(directory)
        source = root / "main.ny"
        source.write_text("fn main() -> i32\nlet values: array<i32> = [1, 2, 3]\n"
                          "println(values[99])\nprintln(\"REACHED-END\")\n"
                          "return 0\nend fn\n", encoding="utf-8", newline="\n")
        suffix = ".exe" if os.name == "nt" else ""
        stub = root / ("selected interpreter" + suffix)
        shutil.copy2(interpreter, stub)
        # Distinguish the explicitly selected image from the compiler's sibling.
        with stub.open("ab") as stream:
            stream.write(b"selected-bundle-stub-contract\0")
        stub_bytes = stub.read_bytes()
        assert os.access(stub, os.X_OK)

        def run(command, *, env=environment):
            return subprocess.run(list(map(str, command)), cwd=root, env=env,
                                  stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, timeout=30)

        def rejected(flags, diagnostic):
            nonlocal checks
            output = root / ("preserved" + suffix)
            sentinel = b"existing caller output\n"
            output.write_bytes(sentinel)
            result = run([compiler, "--quiet", "--no-stdlib", *flags,
                          "-o", output, source])
            assert result.returncode == 1 and diagnostic in result.stderr, result
            assert output.read_bytes() == sentinel
            assert not list(root.glob(".ny-bundle-*"))
            checks += 1

        # Incompatible switches never silently change output route or ignore
        # the requested interpreter. The default sibling is deliberately valid.
        rejected(["--interpreter", root / "missing"], "cannot execute specified nilinterpreter")
        rejected(["--interpreter", root], "cannot execute specified nilinterpreter")
        for flag in ("--no-bundle", "--native"):
            rejected(["--interpreter", stub, flag], "require bundled executable output")
            rejected(["--bundle-strict-bounds", flag], "require bundled executable output")
        rejected(["--interpreter", stub, "--interpreter", stub], "exactly one nonempty path")
        rejected(["--bundle-strict-bounds", "--bundle-strict-bounds"], "more than once")

        for binary in (False, True):
            encoding = "binary" if binary else "text"
            common = [compiler, "--quiet", "--no-stdlib", "--interpreter", stub]
            if binary:
                common.append("--emit-binary-nil")
            for strict in (False, True):
                output = root / (encoding + ("-strict" if strict else "-original") + suffix)
                flags = ["--bundle-strict-bounds"] if strict else []
                compiled = run([*common, *flags, "-o", output, source])
                assert compiled.returncode == 0 and not compiled.stderr, compiled
                data = output.read_bytes()
                trailer_size = 24 if strict else 16
                payload_size = int.from_bytes(data[-16:-8], "little")
                assert data[-8:] == (b"NYBNDL02" if strict else b"NYBUNDLE")
                assert data[:len(data) - trailer_size - payload_size] == stub_bytes
                validated = validate_bundle(output, encoding)
                assert validated["valid"] and validated["metadata"]["strict_bounds"] == strict, validated
                # The copied executable carries its semantics without the
                # builder, sidecar files, environment opt-in or SDK on PATH.
                isolated = root / (encoding + ("-strict-run" if strict else "-original-run"))
                isolated.mkdir()
                app = isolated / ("app" + suffix)
                shutil.copy2(output, app)
                executed = subprocess.run([str(app)], cwd=isolated,
                    env=dict(environment, PATH=str(isolated), NIL_STRICT_BOUNDS="0"),
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
                if strict:
                    assert executed.returncode == 1 and "out of bounds" in executed.stderr, executed
                    assert "REACHED-END" not in executed.stdout, executed
                else:
                    assert executed.returncode == 0 and executed.stdout == "0\nREACHED-END\n" and not executed.stderr, executed
                checks += 1

            # Both the runner and artifact validator reject unknown semantics
            # and impossible payload sizes before attempting to parse NIL.
            good = root / (encoding + "-strict" + suffix)
            good_data = good.read_bytes()
            for label, flags, size, diagnostic in (
                    ("unknown-flags", 2, len(good_data) - len(stub_bytes) - 24, "unsupported execution flags"),
                    ("empty-payload", 1, 0, "invalid bytecode size"),
                    ("oversized-payload", 1, 256 * 1024 * 1024 + 1, "invalid bytecode size")):
                malformed = root / (encoding + "-" + label + suffix)
                shutil.copy2(good, malformed)
                malformed.write_bytes(good_data[:-24] + flags.to_bytes(8, "little") +
                                      size.to_bytes(8, "little") + b"NYBNDL02")
                result = run([malformed])
                assert result.returncode == 1 and "Invalid embedded NIL bundle:" in result.stderr and diagnostic in result.stderr, result
                assert not validate_bundle(malformed, encoding)["valid"]
                checks += 1

        # A command-name override follows PATH; it never becomes an implicit
        # compiler-sibling selection. Relative paths retain caller semantics.
        for selected, selected_env in ((stub.name, dict(environment, PATH=str(root))),
                                       ("./" + stub.name, environment)):
            output = root / ("selected-command" + suffix)
            result = run([compiler, "--quiet", "--no-stdlib", "--interpreter", selected,
                          "-o", output, source], env=selected_env)
            assert result.returncode == 0 and not result.stderr, result
            data = output.read_bytes()
            size = int.from_bytes(data[-16:-8], "little")
            assert data[:-16-size] == stub_bytes
            checks += 1

    print(f"bundle contract: {checks} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
