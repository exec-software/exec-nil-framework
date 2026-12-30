#!/usr/bin/env python3
"""Check counted graph loops against Python ranges on each NIL execution route."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import Graph, break_if, call, cell, fn, loop, ret, show, span, unit


LOW, HIGH = -(1 << 31), (1 << 31) - 1
CASES = (
    (5, 5, 1), (4, 1, 2), (1, 4, -2), (5, -3, -3),
    (HIGH - 2, HIGH, 2), (LOW + 2, LOW, -2),
    (HIGH - 3, HIGH, 2), (LOW + 3, LOW, -2),
    (LOW, HIGH, HIGH), (HIGH, LOW, LOW),
)


@contextmanager
def fails(kind):
    try:
        yield
    except kind:
        return
    raise AssertionError(f"expected {kind.__name__}")


def construction():
    g = Graph(share_literals=True)
    bound = g(2)
    before = bytes(g)
    for bad in (True, 1.5, "3", object()):
        with fails(TypeError):
            g.span(bad)
        with fails(TypeError):
            g.span(0, 4, bad)
    for step in (0, LOW - 1, HIGH + 1):
        with fails(ValueError):
            g.span(0, 4, step)
    for limit in (LOW - 1, HIGH + 1):
        with fails(ValueError):
            g.span(limit)
    with fails(TypeError):
        g.span(3, hoist_literals=1)
    with fails(ValueError):
        g.span(Graph()(2))
    with fails(TypeError):
        g.span(3)(lambda i: i + 1)
    assert bytes(g) == before

    once = g.span(bound)
    with once as outer:
        g.print(outer)
    with fails(RuntimeError):
        with once:
            pass
    with fails(ValueError):
        g.print(outer)
    with fails(ValueError):
        g.break_if(True)

    # Abort inside a hoisted loop and continue building the same graph.
    # Retired handles must stay unusable, even after more IDs are emitted.
    with g.span(2, hoist_literals=True) as row:
        head = bytes(g)
        with fails(LookupError):
            with g.span(7, hoist_literals=True) as leaked:
                g.print(7819)
                g.ret(42)
                raise LookupError("unfinished builder")
        assert bytes(g) == head
        g.print(row + 1)
        with fails(ValueError):
            g.print(leaked)
    g.ret(0)
    return bytes(g)


def identity(hoist):
    @fn(name="walk")
    def manual(stop):
        cursor = cell(0)

        @loop(hoist_literals=hoist)
        def body():
            i = cursor.v
            break_if(i >= stop)
            show(i)
            cursor.v = i + 1

    @fn(name="walk")
    def counted(stop):
        with span(stop, hoist_literals=hoist) as i:
            show(i)

    @fn(name="walk")
    def decorated(stop):
        @span(stop, hoist_literals=hoist)
        def body(i):
            show(i)

    # Preserve the hand-written graph's node IDs, effect order and literal placement.
    assert bytes(manual) == bytes(counted) == bytes(decorated)
    return counted


def program(hoist):
    walk = identity(hoist)
    raw = Graph("descending", ["start", "stop"])
    with raw.span(*raw.args, -2, hoist_literals=hoist) as i:
        raw.check(i <= raw.args[0])  # A wrapped stride would re-enter above start.
        raw.print(i)
    raw.ret(42)

    @fn
    def first(start, stop):
        with span(start, stop, hoist_literals=hoist) as i:
            ret(i)
        return -1

    @fn
    def main():
        walk(0)
        walk(3)
        show(call("descending", 6, 1))
        show(call("descending", 1, 6))
        show(call("descending", LOW + 3, LOW))
        show(first(9, 5))
        show(first(4, 8))

        @span(3, hoist_literals=hoist)
        def outer(row):
            with span(row + 1, 0, -1, hoist_literals=hoist) as column:
                break_if(column == 1)
                show(row * 10 + column)
            show(100 + row)

        for start, stop, step in CASES:
            visits = cell(0)
            with span(start, stop, step, hoist_literals=hoist) as i:
                # Keep even an erroneous wraparound finite and visible in stdout.
                break_if(visits.v >= 4)
                show(i)
                visits.v = visits.v + 1
            show(visits.v)
        return 0

    return unit(bytes(raw), walk, first, main)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler, assembler, interpreter = (
        path.resolve(strict=True) for path in (args.compiler, args.assembler, args.interpreter))
    expected = [0, 1, 2, 6, 4, 2, 42, 42, LOW + 3, LOW + 1, 42,
                -1, 4, 100, 12, 101, 23, 22, 102]
    for bounds in CASES:
        values = range(*bounds)
        expected.extend(values)
        expected.append(len(values))
    output = "".join(f"{value}\n" for value in expected)

    with tempfile.TemporaryDirectory(prefix="hive-spans-") as folder:
        root = Path(folder)
        path, copy = root / "main.hvb", root / "copy.hvb"

        def run(*cmd):
            return subprocess.check_output(cmd, cwd=root, text=True, timeout=45)

        path.write_bytes(construction())
        artifact = root / "recovered.nil"
        run(compiler, "-q", "--no-stdlib", "--no-bundle", path, "-o", artifact)
        assert run(interpreter, "--strict-bounds", artifact) == "0\n1\n1\n2\n"

        for hoist in (False, True):
            data = program(hoist)
            path.write_bytes(data)
            run(assembler, "--hvb-roundtrip", path, "-o", copy)
            assert copy.read_bytes() == data
            for flags in ((), ("--emit-binary-nil",)):
                artifact = root / "main.nil"
                run(compiler, "-q", "--no-stdlib", "--no-bundle", *flags, copy, "-o", artifact)
                actual = run(interpreter, "--strict-bounds", artifact)
                assert actual == output, (hoist, flags, actual, output)
            if args.llvm == "ON":
                app = root / ("main.exe" if os.name == "nt" else "main")
                run(compiler, "-q", "--no-stdlib", "--native", copy, "-o", app)
                actual = run(app)
                assert actual == output, (hoist, "native", actual, output)


if __name__ == "__main__":
    main()
