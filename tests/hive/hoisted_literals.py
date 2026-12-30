#!/usr/bin/env python3
"""Check literal placement, origin lookup and behavior of opted-in graph loops."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import (Graph, Source, branch, break_if, cell, check, current, fn, loop,
                  select, show, trace_origins, unit)


def first(x):
    return x + 41


def program(hoist):
    @fn
    def bump(x):
        show(x)
        return x + 1

    @fn(defer=True, share_literals=True)
    def ticks():
        show(13)
        i = cell(0)

        @loop(hoist_literals=hoist)
        def outer():
            break_if(i.v >= 2)
            branch(i.v == 0, lambda: show(first(i.v)), lambda: show(i.v + 41))
            show(select(True, 1, 13))
            show(current()(13))
            check(i.v < 2)

            @loop(hoist_literals=hoist)
            def inner():
                show(71)
                break_if(True)

            i.v = bump(i.v)

        # Neither the parent nor a sibling loop may reuse a hoisted ID.
        show(41)

        @loop(hoist_literals=hoist)
        def sibling():
            show(71)
            break_if(True)

    @fn
    def main():
        ticks()
        return 0

    return unit(bump, ticks, main)


def raw(**options):
    # Standalone loop hoisting does not require function-wide sharing.
    class Tagged(int):
        pass

    g = Graph("raw")
    def body():
        g.print(9)
        g.print(9)
        g.print(g(9))
        g.print(Tagged(19))
        g.print("inside")
        g.print(2.5)
        g.break_if(True)
    g.loop(body, **options)
    g.ret(0)
    return bytes(g)


def check_raw(inspect):
    assert raw() == raw(hoist_literals=False)
    src = inspect(raw(hoist_literals=True))
    loop_node, = [n for n in src.nodes("raw") if n["name"] == "g_loop"]
    def offsets(value):
        return [src.node("raw", key)["offset"] for key in src.literal_ids("raw", value)]
    shared, explicit = offsets(9)
    assert shared < loop_node["offset"] < explicit < loop_node["end"]
    for value in (19, "inside", 2.5):
        offset, = offsets(value)
        assert loop_node["offset"] < offset < loop_node["end"]

    g = Graph()
    def unexpected():
        raise AssertionError("ran loop before validating hoist_literals")
    for op in (lambda: g.loop(unexpected, hoist_literals=1), lambda: loop(hoist_literals=1)):
        try:
            op()
        except TypeError:
            pass
        else:
            raise AssertionError("accepted a non-boolean setting")

    before = bytes(g)
    def broken():
        g.print(33)
        raise RuntimeError("unfinished builder")
    try:
        g.loop(broken, hoist_literals=True)
    except RuntimeError as error:
        assert str(error) == "unfinished builder"
    else:
        raise AssertionError("lost builder error")
    assert bytes(g) == before
    g.ret(33)
    assert len(inspect(bytes(g)).literal_ids("main", 33)) == 1


def check_placement(src, points):
    nodes = src.nodes("ticks")
    outer, inner, sibling = [n for n in nodes if n["name"] == "g_loop"]
    assert outer["offset"] < inner["offset"] < outer["end"] <= sibling["offset"]
    cell_node, = [n for n in nodes if n["name"] == "g_cell"]

    def offsets(value):
        return [src.node("ticks", key)["offset"] for key in src.literal_ids("ticks", value)]

    # The outermost selected loop owns a first use in either a nested loop
    # or a branch arm. Its bindings fall after the last preceding effect.
    one, = offsets(1)
    two, = offsets(2)
    flag, next_flag = offsets(True)
    early, late = offsets(41)
    nested, other = offsets(71)
    for offset in (one, two, flag, early, nested):
        assert cell_node["end"] <= offset < outer["offset"]
    assert outer["end"] <= late < next_flag < sibling["offset"]
    assert late < other < sibling["offset"]
    parent, explicit = offsets(13)
    assert parent < cell_node["offset"] < outer["offset"] < explicit < outer["end"]
    assert len(src.users("ticks", src.literal_ids("ticks", 13)[0])) == 2

    for op in ("g_call", "g_assert", "g_store"):
        node, = [n for n in nodes if n["name"] == op]
        assert outer["offset"] < node["offset"] < outer["end"], op
    moved, _ = src.literal_ids("ticks", 41)
    assert len(src.users("ticks", moved)) == 2
    where = points.locate("ticks", moved)
    assert where["helper"] == "first" and where["line"] == first.__code__.co_firstlineno + 1


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler, assembler, interpreter = (
        path.resolve(strict=True) for path in (args.compiler, args.assembler, args.interpreter))

    with tempfile.TemporaryDirectory(prefix="hoisted-literals-") as folder:
        root = Path(folder)
        path, copy = root / "main.hvb", root / "copy.hvb"

        def inspect(data):
            path.write_bytes(data)
            return Source(path, compiler=compiler, assembler=assembler)

        def run(*cmd):
            return subprocess.check_output(cmd, cwd=root, text=True, timeout=45)

        check_raw(inspect)
        with trace_origins(root=Path(__file__).resolve().parent) as trace:
            optimized = program(True)
        src = inspect(optimized)
        check_placement(src, trace.bind(src))
        expected = "13\n41\n1\n13\n71\n0\n42\n1\n13\n71\n1\n41\n71\n"
        for data in (program(False), optimized):
            path.write_bytes(data)
            run(assembler, "--hvb-roundtrip", path, "-o", copy)
            assert copy.read_bytes() == data
            for flags in ((), ("--emit-binary-nil",)):
                artifact = root / "main.nil"
                run(compiler, "-q", "--no-stdlib", "--no-bundle", *flags, copy, "-o", artifact)
                actual = run(interpreter, "--strict-bounds", artifact)
                assert actual == expected, (flags, actual, expected)
            if args.llvm == "ON":
                app = root / ("main.exe" if os.name == "nt" else "main")
                run(compiler, "-q", "--no-stdlib", "--native", copy, "-o", app)
                assert run(app) == expected


if __name__ == "__main__":
    main()
