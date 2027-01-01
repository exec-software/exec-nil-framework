#!/usr/bin/env python3
"""Check cross-builder calls, deferred names and rejected argument lists."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import (Graph, Source, TraceError, check, current, fn, nil_import, scratchpad,
                  show, test as graph_test, unit)


def program(objects):
    name = bytearray(b"plus_one")
    add = Graph(name, ["x"])
    name[:] = b"changed"
    add.ret(add.args[0] + 1)
    log = Graph("log_number", ["x"], result="void")
    log.print(log.args[0])
    log.ret()
    original = bytes(add), bytes(log)
    traced = []

    @fn(name="double_it", defer=True)
    def twice(x):
        traced.append("twice")
        return x * 2

    @fn(name="say_number")
    def say(x):
        show(x)

    # Use the declared symbol even when the Python binding has another name.
    inc, emit, scale, display = ((add, log, twice, say) if objects else
                                 (b"plus_one", "log_number", "double_it", "say_number"))
    g = Graph()
    x = g.call(inc, 20)
    y = g.apply(scale, args=(x,)) if objects else g.apply(scale, x)
    g.invoke(emit, y)
    xs = g.array(kind="i32")
    if objects:
        g.apply("push", receiver=xs, args=[y], discard=True)
    else:
        g.apply("push", y, receiver=xs, discard=True)
    g.invoke(display, g.apply(inc, xs[0]))
    g.ret(0)

    @graph_test("independent caller")
    def from_test():
        local = current()
        check(local.call(scale, local.call(inc, 20)) == 42)

    assert not traced and original == (bytes(add), bytes(log))
    data = (unit(add, log, twice, say, g, from_test) if objects else
            unit(*original, twice, say, bytes(g), from_test))
    assert traced == ["twice"]
    return data


def names():
    # A mutable buffer reused by the author must not redirect future calls.
    for defer in (False, True):
        name = bytearray(b"adjust")

        @fn(name=name, defer=defer)
        def helper(x):
            return x + 1

        external = nil_import(name, ["x"])
        name[:] = b"other"
        for declaration in (helper, external):
            g = Graph()
            g.ret(g.call(declaration, 20))
            reference = Graph()
            reference.ret(reference.call("adjust", 20))
            assert bytes(reference) == bytes(g)
            assert b"adjust" in bytes(declaration)

    try:
        scratchpad(Graph("main"))
    except ValueError as error:
        assert "main" in str(error)
    else:
        raise AssertionError("scratchpad accepted a second main")


def rejected_calls():
    g = Graph(share_literals=True)
    value = g(7)
    foreign = Graph()(8)
    before = bytes(g)
    for operation, kind in (
        (lambda: g.call(value, 1), TypeError),
        (lambda: g.invoke(value), TypeError),
        (lambda: g.apply(value, receiver=2), TypeError),
        (lambda: g.apply("f", 1, args=(2,)), TypeError),
        (lambda: g.apply("f", args=1), TypeError),
        (lambda: g.apply("f", args="ab"), TypeError),
        (lambda: g.apply("f", args=value), TypeError),
        (lambda: g.apply("f", receiver=2, types=("i32", value)), TypeError),
        (lambda: g.apply("f", receiver=2, named={"first": 1, "": 2}), ValueError),
        (lambda: g.call("f", 1, object()), TypeError),
        (lambda: g.invoke("f", 1, foreign), ValueError),
        (lambda: g.apply("f", receiver=2, args=(1, foreign)), ValueError),
        (lambda: g.call("f", first=1, last=foreign), ValueError),
    ):
        try:
            operation()
        except kind:
            assert bytes(g) == before
        else:
            raise AssertionError(f"expected {kind.__name__}")

    # Reuse the literal from rejected calls to expose stale IDs or effect edges.
    # args stays an ordinary named NIL parameter in call(), unlike apply().
    g.ret(g.call("f", args=1))
    reference = Graph(share_literals=True)
    reference(7)
    reference.ret(reference.apply("f", named={"args": 1}))
    assert bytes(g) == bytes(reference)

    try:
        g.call("f")
    except ValueError as error:
        assert "instruction after return" in str(error) and "current().call" in str(error)
    else:
        raise AssertionError("emitted a call on a completed graph")

    @fn(defer=True)
    def wrong_target(x):
        return current().call(x, 2)

    try:
        bytes(wrong_target)
    except TraceError as error:
        diagnostic = error.diagnostic
        assert isinstance(error.__cause__, TypeError)
        assert diagnostic["operation"] == "call" and "target" in diagnostic["message"], diagnostic
    else:
        raise AssertionError("accepted a symbolic call target")


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter", "tester"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    assembler = args.assembler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    tester = args.tester.resolve(strict=True)
    names()
    rejected_calls()
    data = program(objects=True)
    assert data == program(objects=False)
    with tempfile.TemporaryDirectory(prefix="hive author calls ") as folder:
        root = Path(folder)

        def run(*command):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=60)
            assert result.returncode == 0, result
            return result.stdout

        source, copy = root / "main.hvb", root / "copy.hvb"
        source.write_bytes(data)
        run(assembler, "--hvb-roundtrip", source, "-o", copy)
        assert copy.read_bytes() == data
        graph = Source(source, compiler=compiler, assembler=assembler)
        calls = graph.calls("test:independent caller")["calls"]
        assert [site["target"] for site in calls] == ["plus_one", "double_it"]
        for flags in ((), ("--emit-binary-nil",)):
            image = root / "main.nil"
            run(compiler, "-q", "--no-stdlib", "--no-bundle", *flags, source, "-o", image)
            assert run(interpreter, "--strict-bounds", image) == "42\n43\n"
        native = args.llvm == "ON"
        if native:
            app = root / ("program.exe" if os.name == "nt" else "program")
            run(compiler, "-q", "--no-stdlib", "--native", source, "-o", app)
            assert run(app) == "42\n43\n"
        report = json.loads(run(tester, "run", "--compiler", compiler, "--interpreter", interpreter,
                                "--target", "all" if native else "vm", "--format", "json", source))
        assert report["summary"]["passed"] == (2 if native else 1), report


if __name__ == "__main__":
    main()
