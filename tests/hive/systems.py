#!/usr/bin/env python3
"""Check structural tuples and native-only bounded assembly through actual NIL tools."""

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

from roundtrip import block, field, name, node, number, statement, text


def program(*body):
    return node(0x11, field("systems")) + node(
        0x12, field("main"), field("i32"), block(*body, node(0x1B, number(0)))
    )


def binding(label, flags=b""):
    return node(0x13, field(label), flags)


def unpack(labels, value, mutable=False):
    return node(0x1E, node(0x8A, b"\xf0" if mutable else b"",
                           *(binding(label) for label in labels), value))


def pair(*items):
    return node(0x89, *items)


def show(expr):
    return node(0x1C, expr)


def add(label, expr):
    return statement(node(0x25, name(label), node(0x2A, b"\x0d", name(label), expr)))


def tuples():
    rows = node(0x33, pair(number(1), text("up")), pair(number(2), text("down")))
    singles = node(0x33, pair(number(5)), pair(number(6)))
    words = node(0x33, text("plain"))
    return program(
        unpack(("total", "_"), pair(number(1), text("discard")), mutable=True),
        unpack(("nested", "single"), pair(pair(number(40), text("nested")), pair(number(7)))),
        show(node(0x31, name("nested"), field("1"))),
        unpack(("item",), name("single")),
        add("total", name("item")),
        node(0x1E, node(0x14, field("rows"), rows)),
        node(0x8B, binding("score", b"\xf0"), binding("label"), name("rows"),
             block(add("score", number(10)), add("total", name("score")), show(name("label")))),
        node(0x1E, node(0x14, field("singles"), singles)),
        node(0x8B, binding("only"), name("singles"), block(add("total", name("only")))),
        show(name("total")),
        # A plain loop binds the element itself. A one-slot tuple loop unpacks it.
        node(0x1E, node(0x14, field("words"), words)),
        node(0x21, field("word"), name("words"), block(show(name("word")))),
    )


def assembly(target, template, *inputs, output=None):
    return node(0x88, field(target), field(template), field(output) if output else b"", *inputs)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    assembler = args.assembler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    host = {"x86_64": "x86_64", "amd64": "x86_64",
            "arm64": "aarch64", "aarch64": "aarch64"}.get(platform.machine().lower())

    with tempfile.TemporaryDirectory(prefix="hive-systems-") as directory:
        root = Path(directory)
        source = root / "source.hvb"
        copied = root / "copy.hvb"
        artifact = root / "program.nil"
        native = root / ("app.exe" if os.name == "nt" else "app")
        base = [compiler, "--no-stdlib", "--quiet"]

        def run(*command, reject=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=30)
            if reject is not None:
                assert result.returncode > 0 and reject in result.stderr, result
            elif result.returncode or result.stderr:
                raise AssertionError(result)
            return result.stdout

        def roundtrip(data):
            source.write_bytes(data)
            run(assembler, "--hvb-roundtrip", source, "-o", copied)
            assert copied.read_bytes() == data, "wire payload changed"
            return json.loads(run(assembler, "--hvb-dump", copied))["nodes"]

        def execute(data, output, target=None):
            spans = roundtrip(data)
            for flags in ([], ["--emit-binary-nil"]):
                run(*base, "--no-bundle", *flags, copied, "-o", artifact)
                if target:
                    if not flags:
                        lines = artifact.read_text(encoding="utf-8").splitlines()
                        operations = [line.split() for line in lines if line.lstrip().startswith("INLINE_ASM")]
                        assert [(op[1], op[3:5]) for op in operations] == [
                            (target, ["0", "0"]), (target, ["2", "1"])
                        ]
                    run(interpreter, "--no-ai", artifact,
                        reject="INLINE_ASM requires a matching LLVM native route")
                else:
                    assert run(interpreter, "--no-ai", artifact) == output
            if args.llvm == "ON" and (not target or host == target):
                run(*base, "--native", copied, "-o", native)
                assert run(native) == output
            return spans

        spans = execute(tuples(), "nested\nup\ndown\n42\nplain\n")
        assert {"tuple_lit", "tuple_decl", "for_tuple", "for_in"} <= {s["name"] for s in spans}
        output = node(0x1E, node(0x14, field("result"), field("i64"), b"\xf0", number(0)))
        inputs = [node(0x32, number(x), field("i64")) for x in (40, 2)]
        for target, code in (("x86_64", "movq $1, $0\n\taddq $2, $0"),
                             ("aarch64", "mov $0, $1\n\tadd $0, $0, $2")):
            asm = assembly(target, code, *inputs, output="result")
            data = program(assembly(target, "nop"), output, asm, show(name("result")))
            spans = execute(data, "42\n", target)
            assert [data[s["offset"]:s["end"]] for s in spans if s["name"] == "asm_stmt"] == [
                assembly(target, "nop"), asm
            ]

        # Structural validation and canonical export preserve the template as
        # data. NIL's existing checker and bounded instruction contract reject
        # invalid operations before publishing any artifact.
        for data, diagnostic in (
            (program(assembly("x86_64", "nop\0" + "x" * 256)), "non-NUL bytes"),
            (program(assembly("unknown", "nop")), "explicit target"),
            (program(assembly("x86_64", "ret")), "outside the bounded"),
            (program(assembly("x86_64", "nop", number(1))), "inputs must have type i64"),
            (program(assembly("x86_64", "nop", output="missing")), "mutable i64 local"),
            (program(unpack(("a", "b"), pair(number(1)))), "Tuple destructuring requires"),
            (program(node(0x8B, binding("a"), node(0x33, pair(number(1), number(2))),
                          block())), "Tuple loop binding arity"),
        ):
            roundtrip(data)
            artifact.write_bytes(b"previous")
            run(*base, "--no-bundle", copied, "-o", artifact, reject=diagnostic)
            assert artifact.read_bytes() == b"previous"

        for data in (
            program(show(pair())),
            program(unpack((), pair(number(1)))),
            program(node(0x1E, node(0x8A, binding("x", b"\xf0"), pair(number(1))))),
            program(node(0x1E, node(0x8A, binding("x")))),
            node(0x8A, b"\xf4", binding("x"), pair(number(1))),
            program(node(0x8B, name("rows"), block())),
            program(node(0x8B, binding("x", field("i32")), name("rows"), block())),
            program(node(0x8B, binding("x", b"\xf6"), name("rows"), block())),
            program(node(0x88, field("x86_64"))),
            program(node(0x88, field("x86_64"), field("nop"), field(""))),
        ):
            source.write_bytes(data)
            run(assembler, "--hvb-check", source, reject="byte ")


if __name__ == "__main__":
    main()
