#!/usr/bin/env python3
"""Deferred authoring, forward and recursive graph calls, and trace diagnostics."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import TraceError, break_if, cell, choose, current, fn, ref, show, unit


def program():
    traced = []

    @fn(defer=True)
    def main():
        traced.append("main")
        value = cell(20)
        bump(value)
        show(twice(value.v))
        show(even(8))
        show(odd(8))
        show(factorial(5))
        show(identity.of("i64")(current()(300).cast("i64")))
        return 0

    @fn(defer=True)
    def twice(x):
        traced.append("twice")
        return add(x, x)

    @fn(defer=True)
    def bump(value: ref):
        traced.append("bump")
        value.v = value.v + 1

    def add(a, b):  # Plain Python helper defined after its caller.
        return a + b

    @fn(defer=True)
    def even(n) -> int:
        traced.append("even")
        return choose(n == 0, lambda: 1, lambda: odd(n - 1))

    @fn(defer=True)
    def odd(n) -> int:
        traced.append("odd")
        return choose(n == 0, lambda: 0, lambda: even(n - 1))

    @fn(defer=True)
    def factorial(n) -> int:
        traced.append("factorial")
        return choose(n == 0, lambda: 1, lambda: n * factorial(n - 1))

    @fn(defer=True, generics=["T"])
    def identity(x: "T") -> "T":
        traced.append("identity")
        return x

    assert not traced and even.result == "i32" and identity.result == "T"
    declarations = main, even, odd, factorial, identity, twice, bump
    data = unit(*declarations)
    assert data == unit(*declarations) == b"".join(map(bytes, declarations))
    assert traced == ["main", "bump", "twice", "even", "odd", "factorial", "identity"]
    assert bump.result is None and twice.result == "i32"
    return data


def check_builder():
    def transform(x):
        return x * 9 + 2

    eager = fn(transform, public=True)
    deferred = fn(transform, public=True, defer=True)
    assert bytes(eager) == deferred.data == bytes(deferred)

    def failure(declaration):
        try:
            bytes(declaration)
        except TraceError as exc:
            d = json.loads(json.dumps(exc.diagnostic))
            assert d["path"] == __file__ and d["line"] > 0
            assert d["exception"] == type(exc.__cause__).__name__
            return d
        raise AssertionError("expected a deferred trace failure")

    @fn(defer=True)
    def caller(x):
        return callee(x)

    @fn(name="twice", defer=True)
    def callee(x):
        return later(x)

    d = failure(caller)
    assert (d["graph"], d["helper"], d["operation"], d["symbol"]) == (
        "twice", "callee", "lookup", "later"), d

    def later(x):
        return 2 * x

    # Retrying after the missing binding is in scope starts a fresh graph.
    data = unit(caller, callee)
    assert data == bytes(caller) + bytes(fn(later, name="twice"))

    @fn(defer=True)
    def malformed():
        misplaced()

    def misplaced():
        break_if(True)

    d = failure(malformed)
    assert (d["graph"], d["helper"], d["operation"]) == ("malformed", "misplaced", "break_if")
    assert d["line"] == misplaced.__code__.co_firstlineno + 1

    @fn(defer=True)
    def cycle(x):
        return cycle(x)

    assert "return type" in failure(cycle)["message"]

    @fn(defer=True)
    def wrong() -> None:
        return 1

    assert "return value" in failure(wrong)["message"]

    try:
        current()
    except RuntimeError:
        pass
    else:
        raise AssertionError("failed trace leaked its graph")


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    check_builder()
    with tempfile.TemporaryDirectory(prefix="hive-deferred-") as folder:
        root = Path(folder)
        source, copy = root / "main.hvb", root / "copy.hvb"
        source.write_bytes(program())

        def run(*cmd):
            return subprocess.check_output(cmd, cwd=root, text=True, timeout=45)

        run(args.assembler.resolve(), "--hvb-roundtrip", source, "-o", copy)
        assert source.read_bytes() == copy.read_bytes()
        compiler = args.compiler.resolve(), "-q", "--no-stdlib", source
        expected = "42\n1\n0\n120\n300\n"
        for flags in ((), ("--emit-binary-nil",)):
            artifact = root / "main.nil"
            run(*compiler, "--no-bundle", *flags, "-o", artifact)
            assert run(args.interpreter.resolve(), "--strict-bounds", artifact) == expected
        if args.llvm == "ON":
            app = root / ("program.exe" if os.name == "nt" else "program")
            run(*compiler, "--native", "-o", app)
            assert run(app) == expected


if __name__ == "__main__":
    main()
