#!/usr/bin/env python3
"""Short-circuit graph predicates preserve order, effects and fault guards."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import Graph, all_of, any_of, call, cell, fn, ref, show, unit


def program():
    @fn
    def mark(path: ref, digit, answer: bool) -> bool:
        path.v = path.v * 10 + digit
        return answer

    @fn
    def visit(a: bool, b: bool, c: bool):
        path = cell(0)
        accepted = all_of(
            mark(path, 1, a),
            lambda: any_of(mark(path, 2, b), lambda: mark(path, 3, c),
                           lambda: mark(path, 4, False)),
            lambda: mark(path, 5, True),
        )
        # The sign records the result. Each executed call must contribute
        # exactly one digit before the next predicate reads the same cell.
        digits = path.v
        return accepted.select(digits, -digits)

    guarded = Graph("guarded", ["x"])
    x, = guarded.args
    above_one = guarded.all_of(x != 0, lambda: 100 // x > 1)
    zero_or_negative = guarded.any_of(x == 0, lambda: 100 // x < 0)
    guarded.ret(above_one.select(1, 0) + zero_or_negative.select(2, 0))

    @fn
    def wide(stop):
        count = cell(0)

        def tick():
            count.v = count.v + 1
            return count.v < stop

        # A linear nesting of 129 terms can exhaust the region depth limit.
        # Stop on both sides of the split, at the end, or never.
        passed = all_of(tick(), *([tick] * 128))
        total = count.v
        return passed.select(total, -total)

    @fn
    def main():
        show(visit(False, True, True))    # Stop at the first outer term.
        show(visit(True, True, True))     # Skip the remaining inner terms.
        show(visit(True, False, True))    # Continue the outer chain.
        show(visit(True, False, False))   # Exhaust the inner chain and stop.
        # Either unguarded division would fault at zero.
        for divisor in (0, 4, -4, 100):
            show(call("guarded", divisor))
        for stop in (64, 65, 129, 130):
            show(wide(stop))
        return 0

    return unit(mark, visit, bytes(guarded), wide, main)


def check_builder():
    for method in ("all_of", "any_of"):
        g = Graph()
        predicate = getattr(g, method)
        eager = g(True)
        for rest in ((), (eager,), (lambda: True, False), (lambda: None,), (lambda: 1,)):
            try:
                predicate(eager, *rest)
            except TypeError:
                continue
            raise AssertionError(f"{method} accepted missing or eager operands")

        # Builders trace every callback once, including a runtime-skipped
        # suffix. A temporary from that suffix cannot escape its region.
        terms = []

        def term(n):
            terms.append(g(n))
            return terms[-1] > 0

        predicate(g(method == "any_of"), lambda: term(1), lambda: term(2))
        assert len(terms) == 2
        try:
            g.print(terms[-1])
        except ValueError:
            continue
        raise AssertionError(f"{method} leaked a deferred operand")


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler, assembler, interpreter = (
        p.resolve(strict=True) for p in (args.compiler, args.assembler, args.interpreter)
    )

    check_builder()
    with tempfile.TemporaryDirectory(prefix="hive-guards-") as folder:
        root = Path(folder)
        source, copy = root / "guards.hvb", root / "copy.hvb"

        def run(*command):
            result = subprocess.run(command, cwd=root, text=True, capture_output=True, timeout=45)
            if result.returncode:
                raise AssertionError(f"{command}: {result.stdout}{result.stderr}")
            return result.stdout

        source.write_bytes(program())
        run(assembler, "--hvb-roundtrip", source, "-o", copy)
        assert source.read_bytes() == copy.read_bytes(), "guard regions changed during round trip"
        nodes = json.loads(run(assembler, "--hvb-dump", copy))["nodes"]
        # Eight levels suffice for 129 terms. Each choice and region add one level.
        assert max(n["depth"] for n in nodes if n["name"] == "g_choose") <= 16
        expected = "-1\n125\n1235\n-1234\n2\n1\n2\n0\n-64\n-65\n-129\n129\n"
        for mode, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            artifact = root / (mode + ".nil")
            run(compiler, "--no-stdlib", "--no-bundle", *flags, copy, "-o", artifact)
            actual = run(interpreter, artifact)
            assert actual == expected, (mode, actual)
        if args.llvm == "ON":
            app = root / ("guards.exe" if os.name == "nt" else "guards")
            run(compiler, "--no-stdlib", "--native", copy, "-o", app)
            actual = run(app)
            assert actual == expected, ("native", actual)

        # A graph value's type is checked by NIL, even in a skipped term.
        for method, stop in (("all_of", False), ("any_of", True)):
            g = Graph()
            g.print(getattr(g, method)(stop, lambda: g(42)))
            g.ret(0)
            source.write_bytes(bytes(g))
            run(assembler, "--hvb-check", source)
            result = subprocess.run([compiler, "--no-stdlib", "--no-bundle", source,
                                     "-o", root / "bad.nil"], cwd=root, text=True,
                                    capture_output=True, timeout=45)
            assert result.returncode > 0 and "bool" in result.stdout + result.stderr, result


if __name__ == "__main__":
    main()
