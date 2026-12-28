#!/usr/bin/env python3
"""Exercise the .hvb wire grammar independently of the C++ encoder.

These are structural fixtures. Their declarations deliberately combine features
without requiring type-checking, imported modules or a particular native backend.
"""

import argparse
from pathlib import Path
import subprocess
import tempfile


# Keep the expected wire IDs independent of the implementation. A renumbering
# must fail here even when the encoder and decoder change in lockstep.
def node(opcode, *parts):
    return bytes([opcode]) + b"".join(parts) + b"\0"


def field(value):
    data = value.encode("utf-8")
    if len(data) <= 255:
        return bytes([1, len(data)]) + data
    return b"\x04" + len(data).to_bytes(4, "little") + data


def number(value):
    digits = str(value).encode("ascii")
    return bytes([0x2E, 2, len(digits)]) + digits


def text(value):
    return b"\x2d" + field(value)


def name(value):
    return b"\x2c" + field(value)


def block(*statements):
    return node(0x1A, *statements)


def statement(expr):
    return node(0x1D, expr)


def variable(expr):
    return node(0x14, field("value"), expr)


def coverage_stream():
    def public(value):
        return b"\xf4" + field(value)

    def type_arg(value):
        return b"\xf5" + field(value)

    def call(function):
        return node(0x29, name(function), type_arg("i64"), type_arg("text"), number(3), text("a"))

    def test(kind):
        assertion = node(0x39, field("equal"), number(42), number(42))
        return node(0x40, field("test"), bytes([kind]), block(statement(assertion)))

    generic = node(0x42, field("T"), field("Trait"), field("Bound"))
    parameter = node(0x13, field("x"), field("i64"), b"\xf0\xf6")
    true, false = b"\x30\x03\x01", b"\x30\x03\x00"
    index = name("i")
    array = node(0x33, number(1), number(2), number(3))
    increment = node(0x2A, b"\x0d", index, node(0x2B, b"\x0e", number(1)))
    branch = node(0x1F, false, block(node(0x1B, number(2))), block(node(0x1B)))
    attempt = node(
        0x27,
        block(node(0x26, call("fail"))),
        node(0x41, field("Error"), field("e"), true, block(node(0x26))),
        node(0x41, field(""), field("_"), block(statement(call("handle")))),
        block(node(0x1C, text("always"))),
    )
    body = block(
        node(0x1E, node(0x14, field("i"), field("i64"), b"\xf0", number(2))),
        node(
            0x1C,
            text('"\\\n\t\0'),
            text("a" * 255),
            text("b" * 256),
            text("λ" * 65536),
            b"\x3d" + field("*"),
            number("3.141592653589793238462643383279"),
            number("-1.234500e-12"),
            number("0xdeadbeef"),
        ),
        node(0x1F, true, block(node(0x1B, number(1))), branch),
        node(0x20, true, block(node(0x23))),
        node(0x21, field("i"), array, block(node(0x24))),
        node(0x22, block(node(0x23))),
        statement(node(0x25, index, increment)),
        statement(node(0x31, name("point"), field("x"))),
        statement(node(0x32, number(5), field("i64"))),
        statement(node(0x34, field("Point"), type_arg("i64"), field("x"), number(0),
                       field("y"), number(10))),
        statement(node(0x35, true, number(42), number(0))),
        statement(node(0x36, array, number(1))),
        statement(node(0x37, parameter, field("i64"), block(node(0x1B, name("x"))))),
        statement(node(0x38, call("a"))),
        statement(node(0x3A, index)),
        statement(node(0x3B, field("u8"), number(16))),
        node(0x3C, name("p")),
        attempt,
        node(0x28, test(1)),
        node(0x1B, number(0)),
    )
    return b"".join([
        node(0x11, public("matrix::test")),
        node(0x15, public("nil::std::math"), field("sin"), field("cos")),
        node(0x15, field("nil::std::io"), b"\xf3"),
        node(0x16, public("geom"), field("geometry::point")),
        node(0x17, public("Point"), generic, field("x"), field("T"), field("y"), field("T")),
        node(0x18, public("Maybe"), generic, field("None"), field(""),
             field("Result"), field("T"), field("Missing"), field("")),
        node(0x19, public("Callback"), generic, field("fn(T) -> T")),
        node(0x14, public("limit"), field("i64"), b"\xf2", number("9223372036854775807")),
        node(0x12, public("example"), generic, parameter,
             node(0x13, field("v"), field("i64"), number(11)),
             node(0x13, field("args"), field("text"), b"\xf1"), field("i32"), body),
        test(0), test(2), test(3),
    ])


def malformed_streams():
    # No non-empty proper prefix of a single declaration is a complete unit.
    function = node(0x12, field("f"), block(node(0x1C, text("a\0b")), node(0x1B)))
    for length in range(1, len(function)):
        yield f"truncated at {length}", function[:length]
    yield "empty source", b""
    yield "mut and const", node(0x14, field("x"), b"\xf0\xf2", number(1))
    yield "invalid module path", node(0x11, field("a..b"))
    yield "invalid name encoding", node(0x14, b"\x01\x01\xff")
    yield "stray close", function + b"\0"
    yield "unknown opcode", function + b"\xfe"
    yield "missing block", node(0x12, field("f"))
    yield "missing variant type", node(0x18, field("E"), field("A"))
    yield "truncated long string", variable(b"\x2d\x04\xff\xff\xff\xff")
    yield "invalid boolean", variable(b"\x30\x03\x02")
    yield "invalid character", variable(b"\x3d" + field("xy"))
    yield "invalid number", variable(number("1.2.3"))
    yield "invalid exponent", variable(number("1.0e+"))
    yield "out-of-range integer", variable(number("9223372036854775808"))
    yield "empty number", variable(number(""))
    yield "invalid operator", variable(node(0x2A, b"\xff", number(1), number(2)))
    yield "missing operand", variable(node(0x2A, b"\x0d", number(1)))
    yield "invalid test type", node(0x40, field("t"), b"\xff", block())
    yield "excessive nesting", variable(b"\x2b\x0e" * 2048 + number(1) + b"\0" * 2048)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--assembler", required=True, type=Path)
    assembler = parser.parse_args().assembler.resolve(strict=True)

    with tempfile.TemporaryDirectory(prefix="hive-roundtrip-") as directory:
        source = Path(directory) / "source.hvb"
        output = Path(directory) / "output.hvb"

        def roundtrip(data, expected):
            source.write_bytes(data)
            result = subprocess.run(
                [assembler, "--hvb-roundtrip", source, "-o", output],
                capture_output=True, timeout=15,
            )
            if result.returncode:
                raise AssertionError(f"round trip failed: {result.stderr!r}")
            actual = output.read_bytes()
            if actual != expected:
                limit = min(len(actual), len(expected))
                offset = next((i for i in range(limit) if actual[i] != expected[i]), limit)
                raise AssertionError(f"unexpected encoding at byte {offset}")

        canonical = coverage_stream()
        roundtrip(canonical, canonical)
        # byte_lit, like number_lit, lowers to an ordinary NIL number.
        roundtrip(variable(b"\x2f\x03\xff"), variable(number(255)))
        # Compact local declarations/assignments acquire explicit statement
        # wrappers. Qualified names normalize without changing raw payloads.
        local = variable(text("hello-world"))
        assignment = node(0x25, name("value"), number(3))
        roundtrip(
            node(0x11, field("a.b-c")) + node(0x12, field("f"), block(local, assignment)),
            node(0x11, field("a::b_c")) + node(
                0x12, field("f"), block(node(0x1E, local), statement(assignment))
            ),
        )
        # All 256 byte values, including opcodes and non-UTF-8, are data here.
        raw = variable(b"\x2d\x04\x00\x01\x00\x00" + bytes(range(256)))
        roundtrip(raw, raw)
        for label, data in malformed_streams():
            source.write_bytes(data)
            result = subprocess.run(
                [assembler, "--hvb-check", source], capture_output=True, timeout=10,
            )
            if result.returncode != 1 or b"byte " not in result.stderr:
                raise AssertionError(f"{label}: expected a diagnostic, got {result!r}")


if __name__ == "__main__":
    main()
