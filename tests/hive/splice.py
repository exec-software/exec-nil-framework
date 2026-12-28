#!/usr/bin/env python3
"""Insert a computation without replaying existing definitions or renumbering."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import (Graph, Rejected, Source, choose, current, format_text, module,
                  show, state, unit)
from hive.samples.generate import multiply, points


def fails(kind, operation):
    try:
        operation()
    except kind as error:
        return error
    raise AssertionError(f"expected {kind.__name__}")


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    assembler = args.assembler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)

    with tempfile.TemporaryDirectory(prefix="hive-splice-") as folder:
        root = Path(folder)
        source = root / "main.hvb"
        artifact = root / "app.nil"
        native = root / ("app.exe" if os.name == "nt" else "app")

        def start(data):
            source.write_bytes(data)
            return Source(source, compiler=compiler, assembler=assembler)

        def run(*command):
            result = subprocess.run(command, cwd=root, capture_output=True, timeout=45,
                                    text=True, encoding="utf-8")
            assert not result.returncode and not result.stderr, result
            return result.stdout

        def test(snapshot, expected):
            candidate = root / "check.hvb"
            candidate.write_bytes(bytes(snapshot))
            run(compiler, "-q", "--no-stdlib", "--no-bundle", "--emit-binary-nil",
                candidate, "-o", artifact)
            assert run(interpreter, "--strict-bounds", artifact) == expected
            if args.llvm == "ON":
                run(compiler, "-q", "--no-stdlib", "--native", candidate, "-o", native)
                assert run(native) == expected

        s = start(multiply())
        changed = s.splice("main", 4, 0, lambda x, y: format_text("result=", x + y), 1)
        test(changed, "result=48\n")
        assert bytes(s) == source.read_bytes() == multiply()
        for n in s.nodes("main"):
            assert changed.node("main", n["id"])["op"] == n["name"][2:]
        assert changed.node("main", 4)["inputs"] == (9,)
        assert changed.node("main", 4)["effect"] == 9
        test(changed.splice("main", 7, 1, lambda x: x * 2), "result=54\n")
        assert "node" in fails(Rejected, lambda: s.splice(
            "main", 3, 1, lambda x: x + "oops")).diagnostics[0]
        fails(KeyError, lambda: s.splice("main", 3, 1, lambda x, y: x + y, 999))
        fails(ValueError, lambda: s.splice("main", 3, 1, lambda x: Graph()(0)))
        fails(ValueError, lambda: s.splice("main", 3, 1, lambda x: current().ret(x)))
        fails(RuntimeError, current)
        assert source.read_bytes() == multiply()

        # Declare a slot and splice its read into a pure operand before saving.
        # The module header stays first and the print inherits the new effect.
        header = module("calc")
        s = start(header + multiply())
        factor = state("factor", "i32", 5)
        declared = s.with_state(factor)
        assert bytes(declared) == header + bytes(factor) + multiply()
        changed = declared.splice("main", 3, 1, lambda old: old + factor.v)
        read = changed.node("main", 7)
        assert (read["op"], read["target"], read["effect"]) == ("get_global", "factor", 0)
        assert changed.node("main", 3)["inputs"] == (1, 8)
        assert changed.node("main", 4)["effect"] == 7
        test(changed, "72\n")

        text = state("factor", "text", "not a number")
        fails(TypeError, lambda: s.with_state(bytes(factor)))
        fails(ValueError, lambda: s.with_state(factor, text))
        fails(Rejected, lambda: declared.with_state(factor))
        error = fails(Rejected, lambda: s.with_state(text).splice("main", 3, 1, lambda old: text.v))
        assert any(d.get("node") == 3 for d in error.diagnostics), error.diagnostics
        assert source.read_bytes() == bytes(s) == header + multiply()

        # Effect before a pure operator. Both the enclosing choice and the
        # first effects of each child must inherit the updated predecessor.
        s = start(points())

        def log(x):
            show(x)
            return x

        for key in (28, 35):
            changed = s.splice("main", key, 0, log)
            assert changed.node("main", 35)["effect"] == 39
            assert changed.node("main", 30)["effect"] == 39
            assert changed.node("main", 34)["effect"] == 39
        test(s.splice("main", 28, 0, log), "x=6 y=8 🌊{\\}\n5\n30\n6\n48\n")
        # A new conditional in one region must never run in the sibling.
        s = s.splice("main", 32, 0, log)
        s = s.splice("main", 34, 0, lambda x: choose(x > 0, lambda: x + 1, lambda: -1))
        test(s, "x=6 y=8 🌊{\\}\n5\n30\n49\n")
        fails(ValueError, lambda: s.splice("main", 34, 0, lambda x, y: x + y, 31))

        # A repeated operand can be changed in just one position. New IDs
        # cross the one-byte boundary. The tail effect exits through the loop.
        g = Graph()
        for i in range(119):
            g(i)
        counter = g.cell(0)

        def step():
            n = counter.read()
            g.break_if(n >= 2)
            g.print(n + n)
            counter.store(n + 1)

        g.loop(step)
        g.ret(0)
        s = start(unit(bytes(g)))
        repeated = next(n for n in s.nodes("main") if len(n["inputs"]) == 2
                        and n["inputs"][0] == n["inputs"][1])

        def bump(x):
            show(format_text("old=", x))
            return x + 10

        changed = s.splice("main", repeated["id"], 1, bump)
        left, right = changed.node("main", repeated["id"])["inputs"]
        assert left == repeated["inputs"][0] and right > 127
        test(changed, "old=0\n10\nold=1\n12\n")
        changed.save()
        assert source.read_bytes() == bytes(changed)
        fails(RuntimeError, s.save)


if __name__ == "__main__":
    main()
