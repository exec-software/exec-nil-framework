#!/usr/bin/env python3
"""Hivemind pattern matching, guarded arms, switch values and break targets."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hive"))
from hvb import (Expr, block, break_, call, case as arm, continue_, emit, field,
                 fn, forever, guard, let, log, match, match_stmt, module, node,
                 pattern, ref, ret, set_, stop, switch, switch_stmt, tuple_, when)


def program():
    state = node(0x18, field("State"), field("Idle"), field(""), field("Ready"), field("i32"))
    payload = ref("payload")
    total = ref("total")
    # Test the constructor's payload in a guard, then read it in the body.
    enum_match = match_stmt(
        ref("state"),
        arm(pattern(field("State::Idle")), log(0)),
        arm(pattern(field("State::Ready"), pattern(emit(payload))),
            guard(payload > 0), block(log(payload + 1))),
        arm(pattern(), log(-1)),
    )
    # The first arm matches the selector but its guard fails. The second arm
    # returns a switch result, nested in another arithmetic expression.
    choice = switch(
        "go",
        arm(emit("go"), block(stop(41, switch=True))),
        arm(block(stop(0))),
    )
    selected = match(
        7,
        arm(emit(7), guard(False), emit(0)),
        arm(emit(7), guard(True), choice),
        arm(emit(ref("_")), emit(-1)),
    )
    # Fall through one case. The explicit switch exit leaves the enclosing
    # loop alive. Skip the first pass, then leave the loop with break_.
    falling = switch_stmt(
        1,
        arm(emit(1), block(set_(total, total + 1))),
        arm(emit(2), block(set_(total, total + 2), stop(switch=True))),
        arm(block(set_(total, -1))),
    )
    tuple_match = match_stmt(
        tuple_(7, 12),
        arm(pattern(field(""), pattern(emit(7)), pattern(emit(payload))), log(payload)),
        arm(pattern(), log(-1)),
    )
    return module("patterns") + state + fn(
        "main", (), "i32",
        let("state", call("State::Ready", 8), "State"), enum_match,
        log(selected + 1),
        let("total", -1, "i32", mut=True),
        forever(when(total < 0, set_(total, 0), continue_()),
                falling, set_(total, total + 4), break_()),
        log(total),
        tuple_match,
        # Text "true" must retain its lexical type throughout the round trip.
        match_stmt("true", arm(pattern(emit("true")), log(23))),
        match_stmt(True, arm(pattern(emit(True)), log(24))),
        ret(0),
    )


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler, assembler, interpreter = (
        p.resolve(strict=True) for p in (args.compiler, args.assembler, args.interpreter)
    )

    with tempfile.TemporaryDirectory(prefix="hive-patterns-") as directory:
        root = Path(directory)
        source, copy = root / "patterns.hvb", root / "copy.hvb"

        def run(*command, error=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=45)
            if error is None:
                if result.returncode:
                    raise AssertionError(f"{command}: {result.stdout}{result.stderr}")
            elif result.returncode <= 0 or error not in result.stdout + result.stderr:
                raise AssertionError(f"{command} expected {error!r}, got {result!r}")
            return result.stdout

        source.write_bytes(program())
        run(assembler, "--hvb-roundtrip", source, "-o", copy)
        if copy.read_bytes() != source.read_bytes():
            raise AssertionError("pattern, guard or break target changed during round trip")
        expected = "9\n42\n7\n12\n23\n24\n"
        for mode, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            result = root / (mode + ".nil")
            run(compiler, "--no-stdlib", "--no-bundle", *flags, copy, "-o", result)
            output = run(interpreter, result)
            if output != expected:
                raise AssertionError(f"{mode} NIL returned {output!r}")
        if args.llvm == "ON":
            app = root / ("patterns.exe" if os.name == "nt" else "patterns")
            run(compiler, "--no-stdlib", "--native", copy, "-o", app)
            output = run(app)
            if output != expected:
                raise AssertionError(f"native returned {output!r}")

        for malformed in (
            node(0x87, b"\x02"),
            node(0x81, emit(7), arm(emit(7), log(1))),
            node(0x81, emit(7), arm(pattern(emit(ref("_"))), log(1))),
            node(0x81, emit(7), arm(pattern(emit(call("f"))), log(1))),
            node(0x81, emit(7), arm(pattern(), node(0x86), log(1))),
            node(0x83, emit(7), arm(emit(7), log(1))),
            log(Expr(node(0x80, emit(7), arm(emit(7), block())))),
        ):
            source.write_bytes(fn("main", (), "i32", malformed, ret(0)))
            run(assembler, "--hvb-check", source, error="byte ")

        # Well-formed wire still goes through the shared type checker.
        for invalid, message in (
            (stop(switch=True), "Switch break outside of a switch"),
            (node(0x83, emit(7), arm(block()), arm(block())), "more than one default"),
            (log(Expr(node(0x82, emit(7), arm(emit(7), block(stop(3)))))),
             "Switch expression requires a default"),
            (node(0x81, emit(7), arm(pattern(), guard(1), log(1))), "guard expression must be boolean"),
        ):
            source.write_bytes(fn("main", (), "i32", invalid, ret(0)))
            run(assembler, "--hvb-check", source)
            run(compiler, "--no-stdlib", "--no-bundle", source, "-o", "bad.nil", error=message)


if __name__ == "__main__":
    main()
