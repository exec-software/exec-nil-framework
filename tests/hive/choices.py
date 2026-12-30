#!/usr/bin/env python3
"""Check eager values and lazy choice regions through the SDK, VM and LLVM."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import (Graph, TraceError, attempt, branch, cell, choose, fn, module,
                  raise_, record, select, show, struct, unit)


def program(bound):
    traced = []

    @fn
    def checked(x):
        branch(x == 0, lambda: raise_(struct("ArmFault", code=91)))
        return 42 // x

    @fn
    def visit(x):
        test = x > 0
        log = cell(0)

        def mark(digit):
            traced.append(digit)
            log.v = log.v * 10 + digit
            return digit + 10

        def lazy(yes, no):
            return test.choose(yes, no) if bound else choose(test, yes, no)

        def eager(yes, no):
            return test.select(yes, no) if bound else select(test, yes, no)

        show(lazy(lambda: mark(1), lambda: mark(2)))
        show(log.v)
        log.v = 0
        show(eager(mark(3), mark(4)))
        show(log.v)

        handlers = [("ArmFault", lambda fault: show(fault.field("code")))]
        attempt(lambda: show(lazy(lambda: 7, lambda: checked(0))), handlers)
        attempt(lambda: show(eager(7, checked(0))), handlers)

    @fn
    def main():
        visit(1)
        visit(0)
        return 0

    # Both Python builders run once when tracing, even for a lazy choice.
    assert traced == [1, 2, 3, 4], traced
    return unit(module("choices"), record("ArmFault", code="i32"), checked, visit, main)


# Lazy value and write log, eager value and write log, lazy and eager fault probes.
EXPECTED = (
    "11\n1\n13\n34\n7\n91\n"  # True skips the fault only in the lazy form.
    "12\n2\n14\n34\n91\n91\n"  # False reaches the fault in both forms.
)


def check_builder():
    def unexpected():
        raise AssertionError("arm executed before argument validation")

    def valid_graph():
        g = Graph("pick", ["x"])
        test = g.args[0] > 0
        g.ret(g.select(test, g.choose(test, lambda: 1, lambda: 2), 3))
        return bytes(g)

    g = Graph("pick", ["x"])
    test = g.args[0] > 0
    for operation, args, arm, alternative in (
        (test.choose, (1, unexpected), "yes_fn", "select("),
        (test.choose, (unexpected, test), "no_fn", "select("),
        (test.select, (unexpected, 2), "yes", "choose("),
        (test.select, (1, unexpected), "no", "choose("),
    ):
        try:
            operation(*args)
        except TypeError as error:
            assert f"for {arm}" in str(error) and alternative in str(error), error
        else:
            raise AssertionError(f"accepted invalid {arm}")
    # Rejected pairs must leave node IDs and effects intact, including when
    # the eager first arm was a literal and the second arm was invalid.
    g.ret(test.select(test.choose(lambda: 1, lambda: 2), 3))
    assert bytes(g) == valid_graph()

    @fn(defer=True)
    def eager(x):
        return select(x > 0, unexpected, unexpected)

    @fn(defer=True)
    def lazy(x):
        return choose(x > 0, x, 0)

    for body, graph, operation, hint in (
        (eager, "eager", "select", "choose("), (lazy, "lazy", "choose", "select(")
    ):
        try:
            bytes(body)
        except TraceError as error:
            d = error.diagnostic
            assert isinstance(error.__cause__, TypeError)
            assert (d["graph"], d["operation"]) == (graph, operation), d
            assert hint in d["message"], d
        else:
            raise AssertionError(f"accepted invalid {operation} arms")


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    check_builder()
    with tempfile.TemporaryDirectory(prefix="hive-choices-") as folder:
        root = Path(folder)
        source, copy = root / "main.hvb", root / "copy.hvb"
        source.write_bytes(program(bound=True))
        assert source.read_bytes() == program(bound=False)

        def run(*cmd):
            return subprocess.check_output(cmd, cwd=root, text=True, timeout=45)

        run(args.assembler.resolve(), "--hvb-roundtrip", source, "-o", copy)
        assert source.read_bytes() == copy.read_bytes()
        compiler = args.compiler.resolve(), "-q", "--no-stdlib", source
        for flags in ((), ("--emit-binary-nil",)):
            artifact = root / "main.nil"
            run(*compiler, "--no-bundle", *flags, "-o", artifact)
            result = run(args.interpreter.resolve(), "--strict-bounds", artifact)
            assert result == EXPECTED, (flags, result)
        if args.llvm == "ON":
            app = root / ("program.exe" if os.name == "nt" else "program")
            run(*compiler, "--native", "-o", app)
            result = run(app)
            assert result == EXPECTED, result


if __name__ == "__main__":
    main()
