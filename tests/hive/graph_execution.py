#!/usr/bin/env python3
"""Graph v1 execution, trace identities, wire validation and binding checks."""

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


def swap_function():
    swap = Graph("swap", [("a", "i32", "ref"), ("b", "i32", "ref")], "void")
    a, b = swap.args
    previous = a.read()
    a.store(b.read())
    b.store(previous)
    swap.ret()
    return bytes(swap)


def execution_program():
    bump = Graph("bump", [("count", "i32", "ref")])
    count, = bump.args
    updated = count.read() + 1
    count.store(updated)
    bump.ret(updated)

    forward = Graph("forward", [("count", "i32", "ref")])
    forward.ret(forward.call("bump", forward.args[0]))

    g = Graph()
    left, right = g.cell(3), g.cell(9)
    g.invoke("swap", left, right)
    g.print(left.read() * 10 + right.read())

    # Forward a binding twice. Reusing the result must not repeat the call.
    counter = g.cell(0)
    once = g.call("forward", counter)
    g.print(once + once)
    g.print(counter.read())
    g.check(counter.read() == 1)

    # Each branch writes to the same buffer, then the loop reads that slot.
    # The six values are 0, -1, 4, -3, 16, -5.
    buffer = g.alloc("i32", 6)
    cursor, total = g.cell(0), g.cell(0)

    def step():
        i = cursor.read()
        g.break_if(i >= 6)
        g.branch(i % 2 == 0, lambda: g.write(buffer, i, i * i), lambda: g.write(buffer, i, -i))
        total.store(total.read() + buffer[i])
        cursor.store(i + 1)

    g.loop(step)
    g.print(total.read())
    g.print(buffer[4])
    g.free(buffer)
    g.print(g(True).select(g(3.5) * 2.0, g(0.0)).cast("i32"))
    g.print('raw "quote" and \\ slash')
    g.print(-(1 << 63))
    g.print((1 << 63) - 1)
    # Narrowing keeps low bits. Widening an i32(-1) to a u64 preserves the
    # entire signed word, which plain println displays as -1 on both routes.
    for width in ("u16", "u32", "u64"):
        g.print(g(-1).cast("i32").cast(width))
    g.print(g(4_294_967_297).cast("u64"))
    g.ret(0)
    return module("graph_test") + swap_function() + bytes(bump) + bytes(forward) + bytes(g)


EXPECTED = '93\n2\n1\n11\n16\n7\nraw "quote" and \\ slash\n-9223372036854775808\n9223372036854775807\n65535\n4294967295\n18446744073709551615\n4294967297\n'


def wire(payload, version=1, params=b""):
    # Deliberately independent of the Graph builder and instruction table.
    return node(0x12, field("main"), params, field("i32"), node(0x43, bytes([version]), payload))


def invalid_streams():
    yield wire(b"", version=2), "unsupported graph version"
    yield wire(b"\x44\x00\x00"), "zero or duplicate graph ID 0"
    yield wire(b"\x44\x07\x00" * 2), "duplicate graph ID 7"
    argument = node(0x13, field("arg"), field("i32"))
    yield wire(b"\x44\x01\x00", params=argument), "duplicate graph ID 1"
    yield wire(b"\x44\x81\x00\x01"), "noncanonical graph integer"
    yield wire(b"\x44\x80\x80\x80\x80\x10"), "overflowing"
    yield wire(b"\x44\x01" + b"\xff" * 9 + b"\x02"), "overflowing"
    yield wire(b"\x45\x01\x02"), "invalid graph boolean"
    yield wire(b"\x59\x01" + bytes.fromhex("00 00 00 00 00 00 f0 7f")), "finite graph float"
    yield wire(b"\x46\x01\x7fabc"), "past end"
    yield wire(b"\x47\x01\xff"), "invalid graph operator"
    yield wire(b"\x4b\x01\x00" + field("f") + b"\x81\x20"), "4096 arguments"
    yield wire(b"\x4c\x01\x00" + field("__hvb_1") + b"\x00"), "reserved graph identifier"
    yield wire(b"\x4d\x01\x00\x02"), "unavailable value 2"
    yield wire(b"\x4e\x01\x00\x00\x44\x02\x00"), "instruction after graph return"
    yield wire(b"\x58\x01\x00\x01"), "break outside loop"

    value = bytes.fromhex("44 01 02")
    cell = bytes.fromhex("4f 02 00 01")
    yield wire(value + bytes.fromhex("50 02 00 01")), "requires a mutable cell"
    yield wire(value + cell + bytes.fromhex("4d 03 02 02")), "explicit read"
    yield wire(value + cell + bytes.fromhex("50 03 00 02")), "expects effect 2, got 0"
    # The same ID cannot escape a region or be rebound in its sibling.
    branch = bytes.fromhex("45 01 01 56 02 00 01") + node(0x5C, bytes.fromhex("44 03 06"))
    yield wire(branch + node(0x5C, bytes.fromhex("4d 04 00 03"))), "unavailable value 3"
    yield wire(branch + node(0x5C) + bytes.fromhex("4d 04 02 03")), "unavailable value 3"
    yield wire(branch + node(0x5C, bytes.fromhex("44 03 00"))), "duplicate graph ID 3"


def check_builder():
    # Reject invalid host-language operations before producing source. The
    # independent wire tests exercise the same boundaries without the builder.
    g = Graph()
    value = g(1)
    cell = g.cell(value)
    foreign = Graph()(2)
    local = []
    g.branch(True, lambda: local.append(g(42)))
    for exception, operation in (
        (TypeError, lambda: bool(value)),
        (TypeError, lambda: value.read()),
        (TypeError, lambda: cell + 1),
        (ValueError, lambda: value + foreign),
        (ValueError, lambda: g.print(local[0])),
        (ValueError, lambda: g.break_if(True)),
        (ValueError, lambda: g(1 << 63)),
        (ValueError, lambda: g(float("nan"))),
    ):
        try:
            operation()
        except exception:
            continue
        raise AssertionError(f"graph builder accepted {operation!r}")


def check_trace(run, assembler, source):
    # Sparse, nonmonotonic IDs include the maximum u32. A trace reports wire
    # IDs, never byte positions or the order in which the AST was built.
    rows = [
        ("44 82 01 54", "g_int", 130, None, []),
        ("4d 81 10 00 82 01", "g_print", 2049, 0, [130]),
        ("44 07 00", "g_int", 7, None, []),
        ("4e ff ff ff ff 0f 81 10 07", "g_ret", 0xFFFFFFFF, 2049, [7]),
    ]
    data = wire(b"".join(bytes.fromhex(r[0]) for r in rows))
    source.write_bytes(data)
    output = source.with_name("sparse.hvb")
    run(assembler, "--hvb-roundtrip", source, "-o", output)
    if output.read_bytes() != data:
        raise AssertionError("round trip rewrote sparse graph IDs")
    trace = json.loads(run(assembler, "--hvb-dump", output))
    nodes = [n for n in trace["nodes"] if "id" in n]
    if len(nodes) != len(rows):
        raise AssertionError(nodes)
    for item, (raw, op, key, effect, inputs) in zip(nodes, rows):
        actual = item["name"], item["id"], item.get("effect"), item["inputs"]
        if actual != (op, key, effect, inputs):
            raise AssertionError(item)
        if data[item["offset"]:item["end"]] != bytes.fromhex(raw):
            raise AssertionError(f"invalid trace span: {item}")


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    assembler = args.assembler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)

    with tempfile.TemporaryDirectory(prefix="hive-graph-") as directory:
        root = Path(directory)
        source = root / "program.hvb"

        def run(*command, reject=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=30)
            if reject is None:
                if result.returncode:
                    raise AssertionError(f"{command}: {result.stdout}{result.stderr}")
            elif result.returncode <= 0 or reject not in result.stderr or "byte " not in result.stderr:
                raise AssertionError(f"expected {reject!r} and a byte offset from {command}, got {result!r}")
            return result.stdout

        check_builder()
        check_trace(run, assembler, source)
        # Raw payloads can contain every opcode, NUL, and non-UTF-8 bytes.
        raw = Graph()
        raw(bytes(range(256)))
        raw.ret(0)
        source.write_bytes(bytes(raw))
        copy = root / "raw.hvb"
        run(assembler, "--hvb-roundtrip", source, "-o", copy)
        if copy.read_bytes() != bytes(raw):
            raise AssertionError("raw byte payload changed during a round trip")

        data = execution_program()
        source.write_bytes(data)
        copied = root / "copy.hvb"
        run(assembler, "--hvb-roundtrip", source, "-o", copied)
        if copied.read_bytes() != data:
            raise AssertionError("graph body changed during a round trip")
        for route, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            artifact = root / (route + ".nil")
            run(compiler, "--no-stdlib", "--no-bundle", *flags, copied, "-o", artifact)
            if artifact.read_bytes().startswith(b"NIL\0") != (route == "binary"):
                raise AssertionError(f"expected {route} NIL")
            actual = run(interpreter, artifact)
            if actual != EXPECTED:
                raise AssertionError(f"{route} NIL printed {actual!r}")
        if args.llvm == "ON":
            app = root / ("graph.exe" if os.name == "nt" else "graph")
            run(compiler, "--no-stdlib", "--native", copied, "-o", app)
            actual = run(app)
            if actual != EXPECTED:
                raise AssertionError(f"native executable printed {actual!r}")

        # Well-formed graph arguments still obey NIL's reference rules.
        for wrong_type, diagnostic in (
            (False, "explicit reference to a mutable local binding"),
            (True, "Reference argument requires the exact type"),
        ):
            main_graph = Graph()
            first = main_graph.cell(1)
            second = main_graph.cell(True) if wrong_type else first.read()
            main_graph.invoke("swap", first, second)
            main_graph.ret(0)
            source.write_bytes(module("bad_ref") + swap_function() + bytes(main_graph))
            run(assembler, "--hvb-check", source)
            run(compiler, "--no-stdlib", "--no-bundle", source, "-o", "bad.nil", reject=diagnostic)
        for data, diagnostic in invalid_streams():
            source.write_bytes(data)
            run(assembler, "--hvb-check", source, reject=diagnostic)


if __name__ == "__main__":
    main()
