#!/usr/bin/env python3
"""Aggregate nodes, typed calls, checked buffers and native graph asm."""

import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import (Graph, Source, asm, attempt, borrow, cell, current, fn, free,
                  move, owned, raise_, record, rethrow, scope, show, struct, unit)
from hive.graph import OP, instruction, uint
from hive.hvb import node, field
from hive.samples.generate import ownership, points


def invalid_owner(mode):
    @fn
    def main():
        p = owned("i32", 3)
        if mode == "alias":
            scope(lambda: (borrow(p, mutable=True), show(p[0])))
        elif mode == "manual":
            free(p)
        elif mode == "move":
            move(p)
            show(p[0])
        return 0
    return unit(main)


def fault():
    # An owner survives an inner borrow's fault unwind. Both cleanups run.
    @fn
    def fail():
        raise_(struct("Fault", code=19))

    @fn
    def main():
        p = owned("i64", 1)

        def fill():
            view = borrow(p, mutable=True)
            view[0] = current()(42).cast("i64")
            fail()

        def retry():
            attempt(fill, [(None, lambda _: rethrow())], cleanup=lambda: show("inner"))

        attempt(retry, [("Fault", lambda err: show(err.field("code")))],
                cleanup=lambda: show("outer"))
        show(p[0])
        return 0
    return unit(record("Fault", code="i32"), fail, main)


def native_add(target, template):
    @fn
    def main():
        def wide(n):
            return current()(n).cast("i64")
        result = cell(wide(0))
        asm(target, "nop")
        asm(target, template, wide(40), wide(2), output=result)
        show(result.v)
        return 0
    return unit(main)


def malformed():
    # Each node starts after one scalar. No previous effect exists.
    tag = field("X")
    for operation, payload, message in (
        ("g_array", uint(65537), "aggregate element count"),
        ("g_tuple", b"\0", "aggregate element count"),
        ("g_struct", tag + b"\2" + (field("a") + b"\1") * 2, "duplicate graph struct"),
        ("g_format", b"\1\3", "unavailable value"),
        ("g_apply", b"\x08", "call flags"),
        ("g_apply", b"\0" + tag + uint(4097), "type arguments"),
        ("g_apply", b"\4" + tag + b"\0\0", "argument count"),
        ("g_asm", field("x86_64") + field("nop") + b"\1\0", "mutable cell"),
        ("g_asm", field("x86_64") + field("nop") + b"\0" + uint(4097), "assembly inputs"),
        ("g_scope", node(OP["g_region"], instruction("g_print", 3, b"\2\1")), "expects effect"),
    ):
        yield node(OP["function_decl"], field("main"), field("i32"),
                   node(OP["graph"], b"\1", instruction("g_int", 1, b"\0"),
                        instruction(operation, 2, b"\0", payload))), message


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    assembler = args.assembler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    host = {"amd64": "x86_64", "arm64": "aarch64"}.get(platform.machine().lower(),
                                                       platform.machine().lower())

    with tempfile.TemporaryDirectory(prefix="hive-graph-values-") as folder:
        root = Path(folder)
        source, copied, artifact = (root / name for name in ("main.hvb", "copy.hvb", "main.nil"))
        native = root / ("main.exe" if os.name == "nt" else "main")

        def run(*command, reject=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True,
                                    encoding="utf-8", timeout=45)
            if reject:
                assert result.returncode > 0 and reject in result.stderr, result
            elif result.returncode or result.stderr:
                raise AssertionError(result)
            return result.stdout

        def execute(data, expected, target=None):
            source.write_bytes(data)
            run(assembler, "--hvb-roundtrip", source, "-o", copied)
            assert copied.read_bytes() == data
            graph = Source(source, compiler=compiler, assembler=assembler)
            for n in graph.nodes("main"):
                for key, pos in zip(n["inputs"], n["input_offsets"]):
                    assert data[pos:pos + len(uint(key))] == uint(key)
            for flags in ((), ("--emit-binary-nil",)):
                run(compiler, "-q", "--no-stdlib", "--no-bundle", *flags, copied, "-o", artifact)
                if target:
                    run(interpreter, "--no-ai", artifact, reject="INLINE_ASM requires")
                else:
                    assert run(interpreter, "--strict-bounds", artifact) == expected
            if args.llvm == "ON" and (not target or host == target):
                run(compiler, "-q", "--no-stdlib", "--native", copied, "-o", native)
                assert run(native) == expected
            return graph

        graph = execute(points(), "x=6 y=8 🌊{\\}\n5\n30\n48\n")
        operations = {n["name"] for n in graph.nodes("main")}
        assert {"g_array", "g_tuple", "g_struct", "g_format", "g_apply", "g_choose"} <= operations
        execute(ownership(), "42\n43\n")
        execute(fault(), "inner\n19\nouter\n42\n")
        for target, code in (("x86_64", "movq $1, $0\n\taddq $2, $0"),
                             ("aarch64", "mov $0, $1\n\tadd $0, $0, $2")):
            execute(native_add(target, code), "42\n", target)

        for data, message in malformed():
            source.write_bytes(data)
            run(assembler, "--hvb-check", source, reject=message)
        for mode, message in (("move", "use after move"), ("alias", "is borrowed"),
                              ("manual", "Deallocate expects a pointer")):
            source.write_bytes(invalid_owner(mode))
            artifact.write_bytes(b"prior")
            run(compiler, "-q", "--no-stdlib", "--no-bundle", source, "-o", artifact,
                reject=message)
            assert artifact.read_bytes() == b"prior"

        graph, escaped = Graph(), []
        graph.scope(lambda: escaped.append(graph.owned("u8", 1)))
        try:
            graph.print(escaped[0])
        except ValueError as error:
            assert "outside" in str(error)
        else:
            raise AssertionError("scoped owner escaped")


if __name__ == "__main__":
    main()
