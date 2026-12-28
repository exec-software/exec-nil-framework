#!/usr/bin/env python3
"""Exercise Hivemind object declarations through a Ny client and NIL dispatch."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile

from roundtrip import block, field, name, node, number


PUBLIC = b"\xf4"
VIRTUAL = b"\xf7"
ABSTRACT = b"\xf8"
OVERRIDE = b"\xf9"
SELF = node(0x13, field("self"))


def member(label):
    return node(0x31, name("self"), field(label))


def method(flags, label, value=None):
    body = b"" if value is None else block(node(0x1B, value))
    return node(0x12, flags, field(label), SELF, field("i64"), body)


def instruments(override="read"):
    # The ancestor calls an abstract method on self. Its result must depend on
    # the concrete instance, including fields declared in both classes.
    # Graph parameter ID 1 is self. The virtual call produces both a value
    # and effect ID 2. The arithmetic is pure, so return depends on effect 2.
    adjusted = node(
        0x43, b"\x01",
        bytes([0x5E, 2, 0, 1]), field("read"), b"\x00",
        bytes([0x44, 3, 2]),  # signed 1 in ZigZag
        bytes([0x47, 4, 0x0D, 2, 3]),
        bytes([0x4E, 5, 2, 4]),
    )
    ticks = node(0x43, b"\x01", bytes([0x5A, 2, 0, 1]), field("ticks"), bytes([0x4E, 3, 2, 2]))
    current = node(0x29, member("current"))
    return b"".join([
        node(0x11, field("instruments")),
        node(0x70, PUBLIC, ABSTRACT, field("Reader"), field("bias"), field("i64"),
             method(PUBLIC + ABSTRACT, "read"),
             node(0x12, PUBLIC, VIRTUAL, field("adjusted"), SELF, field("i64"), adjusted)),
        node(0x70, PUBLIC, field("Offset"), node(0x73, field("Reader")),
             field("level"), field("i64"),
             method(PUBLIC + OVERRIDE, override,
                    node(0x2A, b"\x0d", member("level"), member("bias")))),
        node(0x71, PUBLIC, field("Sample"),
             node(0x12, field("current"), node(0x13, field("self"), field("Self")), field("i64"))),
        node(0x17, PUBLIC, field("Meter"), field("ticks"), field("i64")),
        node(0x72, field("Meter"), field("Sample"),
             node(0x12, PUBLIC, field("current"), SELF, field("i64"), ticks)),
        node(0x72, field("Meter"), method(PUBLIC, "doubled", node(0x2A, b"\x0f", current, number(2)))),
    ])


CLIENT = """module app
import instruments.*

fn read_tick<T: Sample>(gauge: T) -> i64
    return gauge.current()
end fn

fn main() -> i32
    let sensor = Offset { bias: 2, level: 40 }
    let viewed: Reader = sensor
    println(viewed.read())
    println(viewed.adjusted())
    let gauge = Meter { ticks: 23 }
    println(read_tick(gauge))
    println(gauge.doubled())
    return 0
end fn
"""


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), default="OFF")
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    assembler = args.assembler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)

    with tempfile.TemporaryDirectory(prefix="hive-objects-") as directory:
        root = Path(directory)

        def run(*command, reject=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=30)
            if reject is None:
                if result.returncode:
                    raise AssertionError(f"{command}: {result.stdout}{result.stderr}")
            elif result.returncode <= 0 or reject not in result.stdout + result.stderr:
                raise AssertionError(f"expected {reject!r} from {command}, got {result!r}")
            return result.stdout

        source = root / "instruments.hvb"
        source.write_bytes(instruments())
        (root / "app.ny").write_text(CLIENT, encoding="utf-8")
        run(assembler, "--hvb-roundtrip", source, "-o", "copy.hvb")
        if (root / "copy.hvb").read_bytes() != source.read_bytes():
            raise AssertionError("changed class, trait or implementation declaration")

        expected = "42\n43\n23\n46\n"
        for encoding, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            artifact = root / (encoding + ".nil")
            run(compiler, "--no-stdlib", "--no-bundle", *flags, "app.ny", "-o", artifact)
            output = run(interpreter, artifact)
            if output != expected:
                raise AssertionError(f"{encoding} NIL returned {output!r}")

        if args.llvm == "ON":
            app = root / ("measure.exe" if os.name == "nt" else "measure")
            run(compiler, "--no-stdlib", "--native", "app.ny", "-o", app)
            output = run(app)
            if output != expected:
                raise AssertionError(f"native program returned {output!r}")

        # The source is well-formed, but its override must fail in the shared checker.
        source.write_bytes(instruments(override="missing"))
        run(assembler, "--hvb-check", source)
        run(compiler, "--no-stdlib", "--no-bundle", "app.ny", "-o", "bad.nil",
            reject="marked override")

        # These are wire errors, independent of semantic checking.
        for malformed in (
            node(0x70, field("C"), method(ABSTRACT, "wrong", number(1))),
            node(0x70, field("C"), method(PUBLIC, "without_body")),
            node(0x70, field("C"), node(0x73, field("A"), field("B"))),
            node(0x71, field("T"), method(b"", "default", number(1))),
            node(0x71, field("T"), node(0x12, field("bad"), SELF, node(0x43, b"\x01"))),
            node(0x72, PUBLIC, field("Meter")),
            node(0x72, field("Meter"), method(VIRTUAL, "wrong", number(1))),
            method(OVERRIDE, "free", number(1)),
        ):
            source.write_bytes(malformed)
            run(assembler, "--hvb-check", source, reject="byte ")


if __name__ == "__main__":
    main()
