#!/usr/bin/env python3
"""Typed graph handlers, lexical fault bindings, rethrow and cleanup."""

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


def record(name):
    return node(0x17, field(name), field("code"), field("i32"))


def divide():
    # Graph equivalent of 03-fault-recovery. Both returns cross cleanup.
    g = Graph("safe_divide", ["a", "b"])
    a, b = g.args

    def body():
        g.branch(b == 0, lambda: g.raise_(g.struct("DivFault", code=1)))
        g.ret(a // b)

    def handle(fault):
        g.ret(fault.field("code") - 1)

    g.attempt(body, [("DivFault", handle)], cleanup=lambda: g.print("cleanup"))
    g.ret(-1)
    return bytes(g)


def program():
    g = Graph()
    g.print(g.call("safe_divide", 18, 3))
    g.print(g.call("safe_divide", 18, 0))

    def fail(code):
        g.raise_(g.struct("DivFault", code=code))

    def report(fault):
        g.print(fault.field("code"))

    def forward(token):
        # A nested handler shadows the outer opaque token. Its exit must
        # restore the outer token, even after running its cleanup.
        g.attempt(lambda: g.raise_(g.struct("Other", code=12)), [("Other", report)],
                  cleanup=lambda: g.print("nested"))
        g.rethrow()

    def inner():
        g.attempt(lambda: fail(31),
                  [("Other", lambda _: g.print("wrong type")), (None, forward)],
                  cleanup=lambda: g.print("inner"))

    g.attempt(inner, [("DivFault", report)], cleanup=lambda: g.print("outer"))
    g.attempt(lambda: g.attempt(lambda: fail(32), [("DivFault", lambda _: g.rethrow())]),
              [("DivFault", report)])
    g.attempt(lambda: g.attempt(lambda: fail(33), cleanup=lambda: g.print("unmatched")),
              [("DivFault", report)])

    def selected():
        result = g.cell(0)
        g.attempt(lambda: fail(34), [("DivFault", lambda f: result.store(f.field("code")))],
                  cleanup=lambda: g.print("chosen"))
        return result.read()

    g.print(g.choose(True, selected, lambda: -1))
    g.ret(0)
    return module("faults") + record("DivFault") + record("Other") + divide() + bytes(g)


EXPECTED = "cleanup\n6\ncleanup\n0\n12\nnested\ninner\n31\nouter\n32\nunmatched\n33\nchosen\n34\n"


def host_checks():
    g = Graph()
    outer = g(1)
    captured = []
    g.attempt(lambda: None, [("DivFault", captured.append)])
    for kind, action in (
        (ValueError, g.rethrow),
        (ValueError, lambda: g.print(captured[0])),
        (ValueError, lambda: g.attempt(lambda: None)),
        (ValueError, lambda: g.attempt(lambda: None, [(None, captured.append)],
                                      cleanup=lambda: g.print(captured[-1]))),
        (ValueError, lambda: g.attempt(lambda: None, [("DivFault", captured.append),
                                                       (None, lambda _: g.print(captured[-1]))])),
        (ValueError, lambda: g.attempt(lambda: None, [(None, lambda _: (g.rethrow(), g.print(1)))])),
        (TypeError, lambda: g.attempt(lambda: None, [("", captured.append)])),
        (TypeError, lambda: g.attempt(lambda: None, [(None, None)])),
    ):
        try:
            action()
        except kind:
            continue
        raise AssertionError(f"invalid fault construction succeeded: {action!r}")
    g.print(outer)
    g.ret(0)
    return bytes(g)


def wire(payload):
    return node(0x12, field("main"), field("i32"), node(0x43, b"\x01", payload))


# These graph samples deliberately bypass the builder. The parent value is
# ID 1. Attempt 2 is followed by a handler whose binding and first effect are 3.
PARENT = bytes.fromhex("44 01 02")
HANDLER = bytes.fromhex("69 03 00") + field("DivFault")


def attempt(*handlers, body=b"", cleanup=None):
    return (bytes.fromhex("68 02 00") + node(0x5C, body) + bytes([len(handlers)]) +
            b"".join(node(0x5C, h) for h in handlers) +
            (node(0x5C, cleanup) if cleanup is not None else b""))


def invalid_streams():
    yield HANDLER, "binding outside handler entry"
    yield attempt(), "requires a handler or cleanup"
    yield attempt(b""), "requires an initial binding"
    yield attempt(bytes.fromhex("44 04 02") + HANDLER), "requires an initial binding"
    yield attempt(HANDLER + bytes.fromhex("69 04 03") + field("")), "binding outside handler entry"
    yield attempt(HANDLER + bytes.fromhex("4d 04 00 03")), "expects effect 3, got 0"
    yield attempt(HANDLER, cleanup=bytes.fromhex("4d 04 00 03")), "unavailable value 3"
    yield attempt(HANDLER) + bytes.fromhex("4d 04 02 03"), "unavailable value 3"
    yield attempt(HANDLER) + bytes.fromhex("4d 04 03 01"), "expects effect 2, got 3"
    yield attempt(HANDLER, bytes.fromhex("69 04 00") + field("") +
                  bytes.fromhex("6b 05 04 03")), "unavailable value 3"
    yield attempt(HANDLER + bytes.fromhex("6b 04 03 01")), "requires the current handler binding"
    yield bytes.fromhex("6b 02 00 01"), "requires the current handler binding"
    yield bytes.fromhex("6a 02 00 01 4e 03 02 00"), "instruction after graph raise"
    yield bytes.fromhex("68 02 00 5c 00 81 20"), "exceeds 4096 handlers"


def semantic_errors():
    g = Graph()
    g.raise_(1)
    yield bytes(g), "Fault payload must have a concrete struct type"
    g = Graph()
    g.attempt(lambda: None, [("i32", lambda _: None)])
    yield bytes(g), "Fault payload must have a concrete struct type"
    g = Graph()
    g.attempt(lambda: None, [(None, g.print)])
    yield bytes(g), "Opaque catch-all fault token"
    g = Graph()
    g.attempt(lambda: None, [(None, lambda _: None), ("DivFault", lambda _: None)])
    yield record("DivFault") + bytes(g), "Unreachable fault handler"


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler, assembler, interpreter = (
        p.resolve(strict=True) for p in (args.compiler, args.assembler, args.interpreter)
    )
    with tempfile.TemporaryDirectory(prefix="hive-faults-") as directory:
        root = Path(directory)
        source, copy = root / "faults.hvb", root / "copy.hvb"

        def run(*command, reject=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=45)
            if reject is None:
                if result.returncode:
                    raise AssertionError(f"{command}: {result.stdout}{result.stderr}")
            elif result.returncode <= 0 or reject not in result.stdout + result.stderr:
                raise AssertionError(f"{command} expected {reject!r}, got {result!r}")
            return result.stdout

        source.write_bytes(host_checks())
        run(assembler, "--hvb-check", source)
        source.write_bytes(program())
        run(assembler, "--hvb-roundtrip", source, "-o", copy)
        if source.read_bytes() != copy.read_bytes():
            raise AssertionError("fault regions changed during round trip")
        for mode, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            artifact = root / (mode + ".nil")
            run(compiler, "--no-stdlib", "--no-bundle", *flags, copy, "-o", artifact)
            actual = run(interpreter, artifact)
            if actual != EXPECTED:
                raise AssertionError(f"{mode} NIL returned {actual!r}")
        if args.llvm == "ON":
            app = root / ("faults.exe" if os.name == "nt" else "faults")
            run(compiler, "--no-stdlib", "--native", copy, "-o", app)
            actual = run(app)
            if actual != EXPECTED:
                raise AssertionError(f"native returned {actual!r}")

        source.write_bytes(wire(PARENT + attempt(HANDLER + bytes.fromhex("6b 04 03 03"))
                                + bytes.fromhex("4d 05 02 01")))
        trace = json.loads(run(assembler, "--hvb-dump", source))
        effects = [(n["id"], n["name"], n["effect"], n["inputs"])
                   for n in trace["nodes"] if "effect" in n]
        if effects != [(2, "g_attempt", 0, []), (3, "g_handler", 0, []),
                       (4, "g_rethrow", 3, [3]), (5, "g_print", 2, [1])]:
            raise AssertionError(f"bad handler trace {effects!r}")
        for payload, error in invalid_streams():
            source.write_bytes(wire(PARENT + payload))
            run(assembler, "--hvb-check", source, reject=error)
        for data, error in semantic_errors():
            source.write_bytes(data)
            run(assembler, "--hvb-check", source)
            run(compiler, "--no-stdlib", "--no-bundle", source, "-o", "bad.nil", reject=error)


if __name__ == "__main__":
    main()
