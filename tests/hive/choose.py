#!/usr/bin/env python3
"""Value-producing graph regions execute one arm and join its effects and value."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hive"))
from graph import Graph
from hvb import field, module, node


def program():
    bump = Graph("bump", [("count", "i32", "ref")])
    count, = bump.args
    updated = count.read() + 1
    count.store(updated)
    bump.ret(updated)

    g = Graph()
    times = g.cell(0)

    def untaken():
        g.print("wrong arm")
        times.store(90)
        g.check(False)
        return -1

    # Reusing the selected value twice must not repeat the underlying call.
    first = g.choose(times.read() == 0, lambda: g.call("bump", times), untaken)
    g.print(first + first)
    g.print(times.read())

    def nested():
        count = g.cell(0)

        def step():
            i = count.read()
            g.break_if(i == 2)
            count.store(i + 1)

        g.loop(step)
        return g.choose(count.read() == 2,
                        lambda: g.call("bump", times) + count.read(), untaken)

    g.print(g.choose(first == 0, untaken, nested))
    g.print(times.read())

    # A different arm runs at each iteration. Both its local writes and
    # its exit value must reach the following operations in the outer loop.
    i = g.cell(0)

    def iteration():
        before = i.read()
        g.break_if(before >= 2)

        def tick():
            i.store(before + 1)
            return before + 10

        def tock():
            i.store(before + 1)
            return before + 20

        g.print(g.choose(before == 0, tick, tock))

    g.loop(iteration)
    # The shared type checker promotes the small arm to the joined i64.
    g.print(g.choose(first == 1, lambda: 7, lambda: 5_000_000_000) + 5_000_000_000)
    g.print(g.choose(first == 0, lambda: 7, lambda: 5_000_000_000))
    g.print(g.choose(first == 1, lambda: "selected", lambda: "other"))
    g.ret(0)
    return module("choices") + bytes(bump) + bytes(g)


EXPECTED = "2\n1\n4\n2\n10\n21\n5000000007\n5000000000\nselected\n"


def check_builder():
    g = Graph()
    traced = []
    inner = []

    def arm(n):
        traced.append(n)
        inner.append(g(n))
        return inner[-1]

    result = g.choose(True, lambda: arm(2), lambda: arm(3))
    if traced != [2, 3]:
        raise AssertionError(f"unexpected authoring evaluations {traced!r}")
    g.print(result)
    for exception, action in (
        (ValueError, lambda: g.print(inner[0])),
        (ValueError, lambda: g.choose(True, lambda: arm(4), lambda: inner[-1])),
        (ValueError, lambda: g.choose(True, lambda: Graph()(1), lambda: 0)),
        (TypeError, lambda: g.choose(True, lambda: g.cell(1), lambda: 0)),
        (TypeError, lambda: g.choose(True, lambda: None, lambda: 0)),
        (TypeError, lambda: g.choose(True, result, lambda: 0)),
        (ValueError, lambda: g.choose(True, lambda: g.ret(1), lambda: 0)),
        (ValueError, lambda: g.loop(lambda: g.choose(True, lambda: g.break_if(True), lambda: 0))),
    ):
        try:
            action()
        except exception:
            continue
        raise AssertionError(f"choice builder accepted {action!r}")
    # Exception paths must restore the parent region.
    g.ret(0)
    return bytes(g)


def wire(payload):
    return node(0x12, field("main"), field("i32"), node(0x43, b"\x01", payload))


# Independent wire fixtures. The choice is ID 6, its boolean selector is 1,
# and the two branches yield IDs 2 and 4 through effects 3 and 5.
PRED = bytes.fromhex("45 01 01")
YES = bytes.fromhex("44 02 0e 61 03 00 02")
NO = bytes.fromhex("44 04 10 61 05 00 04")


def choose(yes=YES, no=NO):
    return bytes.fromhex("60 06 00 01") + node(0x5C, yes) + node(0x5C, no)


def invalid_streams():
    yield bytes.fromhex("61 02 00 01"), "yield outside a choice arm"
    yield choose(yes=b""), "requires a final graph yield"
    yield choose(no=NO[:3]), "requires a final graph yield"
    yield choose(yes=YES + bytes.fromhex("61 07 03 02")), "instruction after graph yield"
    yield choose(yes=bytes.fromhex("4e 02 00 01")), "return inside a choice arm"
    yield choose(yes=bytes.fromhex("61 03 00 06")), "unavailable value 6"
    yield choose(no=bytes.fromhex("61 05 00 02")), "unavailable value 2"
    yield choose() + bytes.fromhex("4d 07 06 02"), "unavailable value 2"
    yield choose() + bytes.fromhex("4d 07 05 06"), "expects effect 6, got 5"
    yield choose(yes=bytes.fromhex("4f 02 00 01 61 03 02 02")), "explicit read"
    yield choose(yes=bytes.fromhex("4d 02 00 01 61 03 00 01")), "expects effect 2, got 0"
    yield choose(yes=bytes.fromhex("61 03 00 00")), "unavailable value 0"
    # A nested branch cannot yield on behalf of the enclosing choice.
    for tag, reason in ((0x61, "yield outside a choice arm"), (0x4E, "return inside a choice arm")):
        conditional = bytes.fromhex("56 02 00 01") + node(0x5C, bytes([tag, 3, 0, 1])) + node(0x5C)
        yield choose(yes=conditional), reason
    loop = bytes.fromhex("57 07 00") + node(0x5C, choose(yes=bytes.fromhex("58 02 00 01")))
    yield loop, "break outside loop"


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler, assembler, interpreter = (
        p.resolve(strict=True) for p in (args.compiler, args.assembler, args.interpreter)
    )
    with tempfile.TemporaryDirectory(prefix="hive-choose-") as directory:
        root = Path(directory)
        source, copy = root / "choices.hvb", root / "copy.hvb"

        def run(*command, reject=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=45)
            if reject is None:
                if result.returncode:
                    raise AssertionError(f"{command}: {result.stdout}{result.stderr}")
            elif result.returncode <= 0 or reject not in result.stdout + result.stderr:
                raise AssertionError(f"{command} expected {reject!r}, got {result!r}")
            return result.stdout

        source.write_bytes(check_builder())
        run(assembler, "--hvb-check", source)
        source.write_bytes(program())
        run(assembler, "--hvb-roundtrip", source, "-o", copy)
        if source.read_bytes() != copy.read_bytes():
            raise AssertionError("choice regions changed during round trip")
        for mode, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            artifact = root / (mode + ".nil")
            run(compiler, "--no-stdlib", "--no-bundle", *flags, copy, "-o", artifact)
            actual = run(interpreter, artifact)
            if actual != EXPECTED:
                raise AssertionError(f"{mode} NIL returned {actual!r}")
        if args.llvm == "ON":
            app = root / ("choice.exe" if os.name == "nt" else "choice")
            run(compiler, "--no-stdlib", "--native", copy, "-o", app)
            actual = run(app)
            if actual != EXPECTED:
                raise AssertionError(f"native returned {actual!r}")

        source.write_bytes(wire(PRED + choose() + bytes.fromhex("4d 07 06 06")))
        trace = json.loads(run(assembler, "--hvb-dump", source))
        effects = [(n["id"], n["name"], n["effect"], n["inputs"])
                   for n in trace["nodes"] if "effect" in n]
        if effects != [(6, "g_choose", 0, [1]), (3, "g_yield", 0, [2]),
                       (5, "g_yield", 0, [4]), (7, "g_print", 6, [6])]:
            raise AssertionError(f"bad choice trace {effects!r}")
        for payload, error in invalid_streams():
            source.write_bytes(wire(PRED + payload))
            run(assembler, "--hvb-check", source, reject=error)

        for predicate, other, error in (
            (True, "text", "Switch result types must agree"),
            (1, 7, "Switch bool case requires a bool selector"),
        ):
            bad = Graph()
            bad.ret(bad.choose(predicate, lambda: 1, lambda: other))
            source.write_bytes(bytes(bad))
            run(assembler, "--hvb-check", source)
            run(compiler, "--no-stdlib", "--no-bundle", source, "-o", "bad.nil", reject=error)


if __name__ == "__main__":
    main()
