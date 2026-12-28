#!/usr/bin/env python3
"""Test discovery, real failure localization and repair by graph ID."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Source, array, branch, check, fn, ret, test as graph_test, unit


def program():
    @fn
    def main():
        branch(True, lambda: ret(0))
        return 1

    @graph_test("typed push")
    def pushed():
        xs = array(kind="i32")
        xs.invoke("push", 7)
        check(xs[0] == 7)

    @graph_test("independent scope")
    def other():
        check(array(35, 42, kind="i32")[1] == 42)

    return unit(main, pushed, other)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter", "tester"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    assembler = args.assembler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    tester = args.tester.resolve(strict=True)

    def run(*cmd, status=0):
        result = subprocess.run(cmd, capture_output=True, text=True, cwd=root,
                                encoding="utf-8", timeout=60)
        assert result.returncode == status, result
        return result.stdout

    with tempfile.TemporaryDirectory(prefix="hive tests ") as folder:
        root = Path(folder)
        src, copy = root / "main.hvb", root / "copy.hvb"
        src.write_bytes(program())
        run(assembler, "--hvb-roundtrip", src, "-o", copy)
        assert src.read_bytes() == copy.read_bytes()
        run(compiler, "-q", "--no-stdlib", "--no-bundle", src, "-o", root / "case.nil")
        run(interpreter, root / "case.nil")
        snapshot = Source(src, compiler=compiler, assembler=assembler)
        assert snapshot.locate(0) is None
        case = "test:typed push"
        assert snapshot.node(case, 1)["target"] == "i32"
        assert snapshot.node("test:independent scope", 1)["value"] == 35
        broken = snapshot.edit(case, {6: 8})
        broken.save()
        command = [tester, "run", "--compiler", compiler, "--interpreter", interpreter,
                   "--format", "json", src]
        report = json.loads(run(*command, "--target", "vm", status=1))
        assert report["summary"]["failed"] == report["summary"]["passed"] == 1, report
        failure = next(t for t in report["tests"] if t["status"] == "failed")
        line = int(re.search(r"main\.hvb:(\d+):", failure["stderr"])[1])
        assert broken.locate(line - 1)["node"] == 8
        # Run with the same built tools, even under a non-default build dir.
        env = dict(os.environ, NIL_SDK=str(compiler.parent))
        result = subprocess.run([sys.executable, "-B", "-m", "hive", src, "--line", str(line),
                                 "--slice", "up", "--limit", "4"], cwd=ROOT, env=env,
                                capture_output=True, check=True, timeout=30)
        graph = json.loads(result.stdout)
        assert graph["function"] == case and graph["root"] == 8
        assert [6, "int", 8] in graph["nodes"]
        Source(src, compiler=compiler, assembler=assembler).edit(case, {6: 7}).save()
        assert src.read_bytes() == program()
        native = args.llvm == "ON"
        report = json.loads(run(*command, "--target", "all" if native else "vm"))
        assert report["summary"]["passed"] == (4 if native else 2), report


if __name__ == "__main__":
    main()
