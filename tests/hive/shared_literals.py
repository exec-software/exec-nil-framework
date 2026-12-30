#!/usr/bin/env python3
"""Check optional literal reuse, local editing and graph region lifetimes."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import Graph, Source, branch, break_if, cell, current, fn, loop, select, show, unit


def rejects(kind, operation):
    try:
        operation()
    except kind:
        return
    raise AssertionError(f"expected {kind.__name__}")


def builders():
    rejects(TypeError, lambda: Graph(share_literals=1))
    rejects(TypeError, lambda: fn(share_literals=1))

    def build(**options):
        g = Graph("pair", ("x",), **options)
        g.ret(g.args[0] + 3 + 3)
        return bytes(g)

    def pair(x):
        return x + 3 + 3

    # Before sharing, each implicit 3 was a distinct binding in evaluation order.
    explicit = Graph("pair", ("x",))
    explicit.ret(explicit.args[0] + explicit(3) + explicit(3))
    original = build()
    assert original == bytes(explicit) == build(share_literals=False) == bytes(fn(pair))
    shared = build(share_literals=True)
    assert len(shared) < len(original)
    assert shared == bytes(fn(pair, share_literals=True))
    assert shared == bytes(fn(pair, share_literals=True, defer=True))

    g = Graph(share_literals=True)
    escaped = []
    g.branch(True, lambda: escaped.append(g(9) + 9))
    rejects(ValueError, lambda: g.print(escaped[0]))
    rejects(ValueError, lambda: g.print(Graph(share_literals=True)(9)))
    g.print(9)
    g.ret(9)
    sealed = bytes(g)
    rejects(ValueError, lambda: g.print(9))
    assert bytes(g) == sealed


WIDE = (1 << 47) + 1


def program(**options):
    @fn(defer=True, **options)
    def visit(x):
        # The outer 1 is visible in both arms. A 37 in one arm is
        # unavailable to its sibling or to the parent after the join.
        show(select(True, 1, 0))
        branch(x > 0, lambda: show(x + 37 + 37 + 1), lambda: show(x - 37 - 37 - 1))
        show(select(True, 37, 1))
        show((x > 0).choose(lambda: 42, lambda: 42))

    @fn(**options)
    def main():
        visit(1)
        visit(-1)
        i = cell(0)

        @loop
        def repeat():
            break_if(i.v >= 2)
            show(i.v + 8 + 8)
            i.v = i.v + 1

        show(8)
        show(WIDE)
        show(WIDE)
        show(-WIDE)
        show(-WIDE)
        show(current()(17))
        show(17)
        show(current()(17))
        show(17)
        return 0

    return unit(visit, main)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler, assembler, interpreter = (
        path.resolve(strict=True) for path in (args.compiler, args.assembler, args.interpreter))
    builders()

    with tempfile.TemporaryDirectory(prefix="shared-literals-") as folder:
        root = Path(folder)
        path, copy = root / "main.hvb", root / "copy.hvb"

        def run(*cmd):
            return subprocess.check_output(cmd, cwd=root, text=True, timeout=45)

        def inspect(data):
            path.write_bytes(data)
            return Source(path, compiler=compiler, assembler=assembler)

        def execute(data, expected):
            path.write_bytes(data)
            run(assembler, "--hvb-roundtrip", path, "-o", copy)
            assert copy.read_bytes() == data
            for flags in ((), ("--emit-binary-nil",)):
                artifact = root / "main.nil"
                run(compiler, "-q", "--no-stdlib", "--no-bundle", *flags, copy, "-o", artifact)
                actual = run(interpreter, "--strict-bounds", artifact)
                assert actual == expected, (flags, actual, expected)
            if args.llvm == "ON":
                native = root / ("program.exe" if os.name == "nt" else "program")
                run(compiler, "-q", "--no-stdlib", "--native", copy, "-o", native)
                assert run(native) == expected

        # Host equality alone would conflate 1 with True and 1.0.
        g = Graph("excluded", share_literals=True)
        for value in (1, True, 1.0, "a", 1, True, 1.0, "a"):
            g.print(value)
        g.ret(0)
        excluded = inspect(bytes(g))
        for value, count in ((1, 1), (True, 1), (1.0, 2), ("a", 2)):
            assert len(excluded.literal_ids("excluded", value)) == count

        original = program()
        assert original == program(share_literals=False)
        shared = program(share_literals=True)
        assert len(shared) < len(original)
        src = inspect(shared)
        for value, count in ((True, 1), (1, 1), (37, 3), (42, 2)):
            assert len(src.literal_ids("visit", value)) == count, value
        for value, count in ((8, 2), (WIDE, 1), (-WIDE, 1)):
            assert len(src.literal_ids("main", value)) == count, value

        # Explicit operands remain independently editable on either side of a shared one.
        first, common, last = src.literal_ids("main", 17)
        assert [len(src.users("main", key)) for key in (first, common, last)] == [1, 2, 1]
        edited = src.edit("main", {first: 1700})
        assert edited.literal_ids("main", 17) == (common, last)
        assert bytes(src) == shared
        values = (1, 76, 37, 42, 1, -76, 37, 42, 16, 17, 8, WIDE, WIDE, -WIDE, -WIDE)
        prefix = "".join(f"{n}\n" for n in values)
        for data in (original, shared):
            execute(data, prefix + "17\n" * 4)
        execute(bytes(edited), prefix + "1700\n" + "17\n" * 3)


if __name__ == "__main__":
    main()
