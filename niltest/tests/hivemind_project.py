#!/usr/bin/env python3
"""Build and run a binary Hivemind entry and discover its embedded test."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    for name in ("builder", "tester", "compiler", "interpreter"):
        parser.add_argument("--" + name, required=True, type=Path)
    tools = parser.parse_args()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NY_", "NIL_"))}
    with tempfile.TemporaryDirectory(prefix="hvb project ") as directory:
        root = Path(directory).resolve()
        source = root / "src" / "main.hvb"
        source.parent.mkdir()
        # The mut flag 0xf0 is deliberately invalid UTF-8 in this position.
        source.write_bytes(bytes.fromhex(
            "11 01 04 64 65 6d 6f 00 "                     # module demo
            "12 01 04 6d 61 69 6e 01 03 69 33 32 1a "      # main -> i32
            "1e 14 01 01 78 01 03 69 36 34 f0 2e 02 01 37 00 00 "  # mut x: i64 = 7
            "1c 2c 01 01 78 00 "                          # println(x)
            "1b 2e 02 01 30 00 00 00 "                    # return 0, end block, fn
            "40 01 05 70 72 6f 62 65 00 1a "              # unit test 'probe'
            "1c 2d 01 02 6f 6b 00 00 00"                  # println('ok'), end
        ))

        def run(*args):
            result = subprocess.run(
                args, cwd=root, capture_output=True, env=env, stdin=subprocess.DEVNULL,
                timeout=180, text=True, encoding="utf-8"
            )
            if result.returncode:
                raise AssertionError(result)
            return result.stdout

        compiler = ["--compiler", tools.compiler]
        vm = [*compiler, "--interpreter", tools.interpreter]
        run(tools.builder, "init", "--name", "demo", "--entry", "src/main.hvb")
        report = json.loads(run(tools.builder, "check", *compiler, "--format", "json"))
        if not report["success"]:
            raise AssertionError(report)
        output = run(tools.builder, "run", *vm)
        # A VM run writes the bundle the builder calls vmOutput. The name
        # `<project>.nil` now belongs to nilOutput, a separate artifact, so
        # this checks what `run` actually produces.
        if output != "7\n" or not (root / "build" / "demo").is_file():
            raise AssertionError(f"unexpected VM output or missing artifact: {output!r}")

        manifest = json.loads(run(tools.tester, "list", *compiler, "--format", "json", source))
        matches = [case for case in manifest["tests"] if case["name"] == "probe"]
        if len(matches) != 1 or Path(matches[0]["file"]) != source:
            raise AssertionError(manifest)
        report = json.loads(run(
            tools.builder, "test", *vm, "--tester", tools.tester,
            "--format", "json", "--test-id", matches[0]["id"]
        ))
        if (report["summary"]["passed"] != 1 or len(report["tests"]) != 1
                or report["tests"][0]["stdout"] != "ok\n"):
            raise AssertionError(report)


if __name__ == "__main__":
    main()
