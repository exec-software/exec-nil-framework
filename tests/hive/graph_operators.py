#!/usr/bin/env python3
"""Graph operator surface: reflected host literals, and no false short-circuit.

A graph instruction's operands are bindings the graph has already evaluated,
so the short-circuiting spelled by operator bytes 28 and 30 cannot happen.
The identically spelled tree operators still short-circuit and must keep
working. Guarding an operand is g_choose; a strict boolean is g_select.
"""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Binary, Source, choose, fn, show, unit
from hive.graph import Graph, Value
from hive.hvb import binary as tree_binary, field, fn as tree_fn, module, node
from hive.hvb import ret as tree_ret

# Every binary operator a host literal may sit to the left of. Python only
# consults the reflected method when the left operand is not a Value.
REFLECTED = {
    "__radd__", "__rsub__", "__rmul__", "__rtruediv__", "__rfloordiv__",
    "__rmod__", "__rlshift__", "__rrshift__", "__rand__", "__ror__", "__rxor__",
}

EXPECTED = "0\n1\n338\n50\n"


def program():
    @fn
    def guarded(x):
        # The divide belongs to the taken arm, so x == 0 never reaches it.
        return choose(x != 0, lambda: (100 / x > 0).cast("i32"), lambda: 0)

    @fn
    def reflected(x):
        return ((100 / x) + (256 % x) + (1 << x) + (0xFF & x)
                + (0x10 | x) + (0b1010 ^ x) + (1024 >> x))

    @fn
    def floored(x):
        return 100 // x

    @fn
    def main():
        show(guarded(0))
        show(guarded(4))
        show(reflected(2))
        show(floored(2))
        return 0

    return unit(guarded, reflected, floored, main)


def wire(payload):
    return node(0x12, field("main"), field("i32"), node(0x43, b"\x01", payload))


# Two boolean bindings, one binary instruction over them, then a return.
OPERANDS = bytes.fromhex("45 01 01 45 02 00")
RETURN = bytes.fromhex("4e 04 00 03")


def binary(operator):
    return wire(OPERANDS + bytes.fromhex("47 03") + bytes([operator]) + b"\x01\x02" + RETURN)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler, assembler, interpreter = (
        p.resolve(strict=True) for p in (args.compiler, args.assembler, args.interpreter)
    )

    missing = REFLECTED - set(vars(Value))
    if missing:
        raise AssertionError(f"Value is missing reflected operators {sorted(missing)}")

    with tempfile.TemporaryDirectory(prefix="hive-operators-") as directory:
        root = Path(directory)
        source = root / "operators.hvb"

        def run(*command, reject=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=45)
            if reject is None:
                if result.returncode:
                    raise AssertionError(f"{command}: {result.stdout}{result.stderr}")
            elif result.returncode <= 0 or reject not in result.stdout + result.stderr:
                raise AssertionError(f"{command} expected {reject!r}, got {result!r}")
            return result.stdout

        # A host literal on the left of every operator, and a guarded arm that
        # keeps its faulting operand out of the untaken path.
        source.write_bytes(program())
        run(assembler, "--hvb-check", source)
        for mode, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            artifact = root / (mode + ".nil")
            run(compiler, "--no-stdlib", "--no-bundle", *flags, source, "-o", artifact)
            actual = run(interpreter, artifact)
            if actual != EXPECTED:
                raise AssertionError(f"{mode} NIL returned {actual!r}")
        if args.llvm == "ON":
            app = root / ("operators.exe" if os.name == "nt" else "operators")
            run(compiler, "--no-stdlib", "--native", source, "-o", app)
            actual = run(app)
            if actual != EXPECTED:
                raise AssertionError(f"native returned {actual!r}")

        # The decoder names the operator it refused and the node to use instead.
        for operator, spelling in ((28, "&&"), (30, "||")):
            source.write_bytes(binary(operator))
            for reject in (f"graph '{spelling}' cannot short-circuit", "g_select", "g_choose"):
                run(assembler, "--hvb-check", source, reject=reject)
            run(compiler, "--no-stdlib", "--analyze", source, reject=reject)

        # A strict operator over the same operands stays accepted.
        source.write_bytes(binary(19))
        run(assembler, "--hvb-check", source)

        # The authoring and editing layers refuse the same bytes up front, so
        # a builder never has to compile to learn that the guard would not hold.
        for operator, spelling in ((28, "&&"), (30, "||")):
            g = Graph()
            try:
                g.binary(operator, g(True), g(False))
            except ValueError as error:
                if "cannot short-circuit" not in str(error):
                    raise AssertionError(f"unclear builder rejection: {error}")
            else:
                raise AssertionError(f"the builder accepted graph {spelling}")

        edited = root / "edited.hvb"
        edited.write_bytes(program())
        snapshot = Source(edited, compiler=compiler, assembler=assembler)
        for spelling in ("&&", "||"):
            try:
                snapshot.edit("reflected", {3: Binary(spelling, 1, 2)})
            except ValueError as error:
                if "short-circuiting is unavailable" not in str(error):
                    raise AssertionError(f"unclear editor rejection: {error}")
            else:
                raise AssertionError(f"the editor accepted graph {spelling}")

        # Control: the tree operators keep short-circuiting. Ny must still
        # leave the guarded divide unevaluated and return its false arm.
        text = root / "guard.ny"
        text.write_text("fn guarded(x: i32) -> i32\n"
                        "    return if x != 0 && (100 / x) > 0 then 1 else 0 end if\n"
                        "end fn\n\n"
                        "fn main() -> i32\n"
                        "    println(guarded(0))\n"
                        "    return 0\n"
                        "end fn\n", encoding="utf-8")
        run(compiler, "--no-stdlib", "--no-bundle", text, "-o", root / "guard.nil")
        actual = run(interpreter, root / "guard.nil")
        if actual != "0\n":
            raise AssertionError(f"tree short-circuit regressed, returned {actual!r}")

        # The binary tree form keeps accepting the operator the graph refuses.
        # Only g_binary is restricted; tag 0x2a still carries 28 and 30.
        tree = root / "tree.hvb"
        for operator in (28, 30):
            tree.write_bytes(module("tree") + tree_fn(
                "both", [], "bool", tree_ret(tree_binary(operator, True, False))))
            run(assembler, "--hvb-check", tree)
            run(compiler, "--no-stdlib", "--analyze", tree)


if __name__ == "__main__":
    main()
