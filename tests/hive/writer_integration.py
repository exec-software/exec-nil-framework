#!/usr/bin/env python3
"""Fixed-width writes agree across graph v1, the checked VM and LLVM."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import (Graph, TraceError, array, branch, break_if, current, fn, layout,
                  loop, scope, show, unit, writer)


STROKE = layout("i32", "i32", "i32", "rgb")


def fails(kind, operation):
    try:
        operation()
    except kind as error:
        return error
    raise AssertionError(f"expected {kind.__name__}")


def check_builder():
    assert STROKE.width == 4
    fails(AttributeError, lambda: setattr(STROKE, "fields", ("i32",)))
    for fields in ((), ("u64",), (1,), (["i32"],)):
        fails(ValueError, lambda: layout(*fields))

    foreign = Graph()(42)
    escaped = []

    @fn
    def first():
        out = array(kind="i32")
        fails(TypeError, lambda: writer([], STROKE))
        fails(TypeError, lambda: writer(out, ("i32",)))
        fails(TypeError, lambda: writer(out, STROKE, start=False))
        fails(TypeError, lambda: writer(out, STROKE, short_circuit=1))
        fails(ValueError, lambda: writer(foreign, STROKE))
        fails(ValueError, lambda: writer(out, STROKE, start=foreign))
        rows = writer(out, STROKE)
        before = current().body()
        for fields in ((), (1, 2, 3), (1, 2, 3, 0, 4), (False, 1, 2, 3), (1, 2, 3, 0.5)):
            fails(TypeError, lambda: rows.emit(*fields))
        for fields in ((1 << 31, 2, 3, 4), (1, 2, 3, -1), (1, 2, 3, 1 << 24),
                       (1, 2, 3, foreign)):
            fails(ValueError, lambda: rows.emit(*fields))
        assert before == current().body()
        scope(lambda: escaped.append(writer(out, STROKE)))
        fails(ValueError, lambda: escaped[0].used)
        fails(ValueError, lambda: escaped[0].emit(1, 2, 3, 4))
        escaped.append(rows)

    @fn
    def second():
        fails(ValueError, lambda: escaped[-1].emit(1, 2, 3, 4))

    @fn(defer=True)
    def bad(out: "array<i32>"):
        writer(out, STROKE).emit(1, 2)

    diagnostic = fails(TraceError, lambda: bytes(bad)).diagnostic
    assert diagnostic["graph"] == "bad" and diagnostic["operation"] == "emit", diagnostic
    assert Path(diagnostic["path"]).resolve() == Path(__file__).resolve(), diagnostic


def program(**options):
    # These low bits alias valid cursor or field values after truncation.
    minimum, maximum = -(1 << 63), (1 << 63) - 1
    bad_starts = (-4, -1, 1, 12, 2147483644, 1 << 32, (1 << 32) + 4, minimum, maximum)
    bad_triples = (-3, 2, 4, 12, 3 << 32)
    bad_fields = ((1, -1), (1, 1 << 24), (1, (1 << 32) + 1), (1, minimum), (1, maximum),
                  (-2147483649, 0), (2147483648, 0), (minimum, 0), (maximum, 0))

    @fn(defer=True)
    def append(out: "array<i32>", at: "i64", x: "i64", color: "i64"):
        rows = writer(out, STROKE, start=at, **options)
        show(rows.used)
        rows.emit(x, 2, 3, color)
        # If the first attempt failed, valid data still cannot advance it.
        branch(rows.used < 0, lambda: rows.emit(0, 0, 0, 0))
        return rows.used

    @fn
    def triple(out: "array<i32>", at: "i64"):
        # Non-power-of-two widths still require a divisibility check.
        rows = writer(out, layout("i32", "i32", "rgb"), start=at, **options)
        show(rows.used)
        rows.emit(7, 8, at.cast("i32") + 6)
        return rows.used

    @fn
    def main():
        out = array(*([-9] * 10), kind="i32")
        for at in bad_starts:
            show(append(out, at, 1, 2))
        for x, color in bad_fields:
            show(append(out, 0, x, color))
        show(append(out, 8, 1, 2))  # A two-slot tail cannot fit a four-slot row.
        for i in range(10):
            show(out[i])
        show(append(out, 0, -2147483648, 0))
        show(append(out, 4, 2147483647, 0xffffff))
        for i in range(10):
            show(out[i])

        for at in (*bad_triples, 9, 3):
            show(triple(out, at))
        for i in range(10):
            show(out[i])

        # An empty or short array is smaller than the record width itself.
        short = array(-9, -9, -9, kind="i32")
        rows = writer(short, STROKE, **options)
        rows.emit(10, 20, 30, 40)
        show(rows.used)
        for i in range(3):
            show(short[i])
        for at in (-4, 1, 12, 1 << 63):
            show(writer(out, STROKE, start=at, **options).used)

        # One traced emit in a loop. Each placement samples the current length.
        target = array(kind="i32")
        empty = writer(target, STROKE, **options)
        empty.emit(0, 0, 0, 0)
        show(empty.used)
        single = writer(target, layout("i32"), **options)

        @loop
        def fill():
            break_if(single.used >= 3)
            target.invoke("push", -9)
            single.emit(single.used + 10)

        single.emit(13)
        # Growing a full buffer cannot revive a failed cursor.
        target.invoke("push", -9)
        single.emit(13)
        show(single.used)
        for i in range(4):
            show(target[i])
        return 0

    expected = ([-1, -1] * len(bad_starts) + [0, -1] * len(bad_fields) + [8, -1] + [-9] * 10
                + [0, 4, 4, 8, -2147483648, 2, 3, 0, 2147483647, 2, 3, 0xffffff, -9, -9]
                + [-1, -1] * len(bad_triples) + [9, -1, 3, 6]
                + [-2147483648, 2, 3, 7, 8, 9, 3, 0xffffff, -9, -9]
                + [-1, -9, -9, -9] + [-1] * 5 + [-1, 10, 11, 12, -9])
    return unit(append, triple, main), "".join(f"{item}\n" for item in expected)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler, assembler, interpreter = (
        tool.resolve(strict=True) for tool in (args.compiler, args.assembler, args.interpreter)
    )
    check_builder()
    with tempfile.TemporaryDirectory(prefix="hive-writer-") as folder:
        root = Path(folder)
        source, copy = root / "writer.hvb", root / "copy.hvb"

        def run(*command):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=45)
            if result.returncode:
                raise AssertionError(f"{command}: {result.stdout}{result.stderr}")
            return result.stdout

        legacy, expected = program()
        assert program(short_circuit=False)[0] == legacy
        guarded = program(short_circuit=True)[0]
        assert guarded != legacy
        for label, data in (("default", legacy), ("short_circuit", guarded)):
            source.write_bytes(data)
            run(assembler, "--hvb-roundtrip", source, "-o", copy)
            assert copy.read_bytes() == data
            ops = [n["name"] for n in json.loads(run(assembler, "--hvb-dump", source))["nodes"]]
            assert ops.count("g_typed_array") == 3 and "g_write" in ops
            assert not set(ops).intersection(("g_tuple", "g_struct", "g_array", "g_alloc"))
            for mode, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
                artifact = root / (mode + ".nil")
                run(compiler, "--no-stdlib", "--no-bundle", *flags, copy, "-o", artifact)
                actual = run(interpreter, "--strict-bounds", artifact)
                assert actual == expected, (label, mode, actual, expected)
            if args.llvm == "ON":
                app = root / ("writer.exe" if os.name == "nt" else "writer")
                run(compiler, "--no-stdlib", "--native", copy, "-o", app)
                actual = run(app)
                assert actual == expected, (label, "native", actual, expected)


if __name__ == "__main__":
    main()
