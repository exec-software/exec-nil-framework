#!/usr/bin/env python3
"""Check strict Boolean reductions on existing bindings through both NIL encodings and LLVM."""

import argparse
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import Graph, Source, all_of_values, any_of_values, current, fn, show, unit


def program(bound):
    def both(*values):
        return (current().all_of_values if bound else all_of_values)(*values)

    def either(*values):
        return (current().any_of_values if bound else any_of_values)(*values)

    @fn
    def together(a: bool, b: bool, c: bool) -> bool:
        return both(a, b, c)

    @fn
    def apart(a: bool, b: bool, c: bool) -> bool:
        return either(a, b, c)

    @fn
    def visit(digit, flag: bool) -> bool:
        show(digit)
        return flag

    @fn
    def main():
        for values in product((False, True), repeat=3):
            show(together(*values).select(1, 0))
            show(apart(*values).select(1, 0))
        # Even when the first term decides the result, each guest call must
        # happen once in source order. Also exercise an implicit bool literal.
        show(both(visit(1, False), visit(2, True), visit(3, True)).select(1, 0))
        show(either(visit(4, True), visit(5, False), visit(6, False)).select(1, 0))
        show(both(True, visit(7, True)).select(1, 0))
        show(either(visit(8, False), False).select(1, 0))
        show(both(True, False).select(1, 0))
        show(either(False, True).select(1, 0))
        return 0

    return unit(together, apart, visit, main)


def check_rejection():
    def unexpected():
        raise AssertionError("a strict reduction executed a callback")

    def build(reject):
        g = Graph(share_literals=True)
        slot = g.cell(True)
        hidden = []
        g.scope(lambda: hidden.append(g(False)))
        if reject:
            foreign = Graph()(True)
            for op in (g.all_of_values, g.any_of_values):
                for error, values in (
                    (TypeError, ()), (TypeError, (False,)),
                    (TypeError, (True, False, unexpected)), (TypeError, (True, False, 0)),
                    (TypeError, (True, False, slot)), (ValueError, (True, False, foreign)),
                    (ValueError, (True, False, hidden[0])),
                ):
                    before = bytes(g)
                    try:
                        op(*values)
                    except error:
                        assert bytes(g) == before
                    else:
                        raise AssertionError(f"{op.__name__} accepted {values!r}")
        g.print(g.any_of_values(False, slot.read()))
        g.ret(0)
        return bytes(g)

    # No reserved IDs, effects or cached literals survive a rejected call.
    assert build(True) == build(False)


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    check_rejection()
    truth = [int(op(values)) for values in product((False, True), repeat=3) for op in (all, any)]
    expected = "".join(f"{n}\n" for n in truth + [1, 2, 3, 0, 4, 5, 6, 1, 7, 1, 8, 0, 0, 1])
    with tempfile.TemporaryDirectory(prefix="strict conditions ") as folder:
        root = Path(folder)
        source, copy = root / "main.hvb", root / "copy.hvb"
        source.write_bytes(program(bound=True))
        assert source.read_bytes() == program(bound=False)

        def run(*cmd):
            return subprocess.check_output(cmd, cwd=root, text=True, timeout=45)

        assembler = args.assembler.resolve()
        run(assembler, "--hvb-roundtrip", source, "-o", copy)
        assert source.read_bytes() == copy.read_bytes()
        snapshot = Source(copy, assembler=assembler)
        for name in ("together", "apart"):
            # Three already-bound inputs need two selects and no new literals.
            assert [row["name"] for row in snapshot.nodes(name)] == ["g_select", "g_select", "g_ret"]

        compiler = args.compiler.resolve(), "-q", "--no-stdlib", source
        for flags in ((), ("--emit-binary-nil",)):
            image = root / "main.nil"
            run(*compiler, "--no-bundle", *flags, "-o", image)
            actual = run(args.interpreter.resolve(), "--strict-bounds", image)
            assert actual == expected, (flags, actual)
        if args.llvm == "ON":
            app = root / ("program.exe" if os.name == "nt" else "program")
            run(*compiler, "--native", "-o", app)
            actual = run(app)
            assert actual == expected, actual

        # A symbolic integer passes handle validation. NIL must still reject
        # it as a Boolean even if an earlier operand decides the result.
        g = Graph()
        g.print(g.all_of_values(False, g(1)))
        g.ret(0)
        source.write_bytes(bytes(g))
        checked = subprocess.run([args.compiler.resolve(), "--no-stdlib", "--analyze", source],
                                 cwd=root, capture_output=True, timeout=45)
        assert checked.returncode == 1, checked
        assert any("bool" in d["message"] for d in json.loads(checked.stdout)["diagnostics"])


if __name__ == "__main__":
    main()
