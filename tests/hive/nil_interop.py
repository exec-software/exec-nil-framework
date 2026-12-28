#!/usr/bin/env python3
"""Handwritten NIL calls a Hivemind graph which calls back into NIL."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


SAMPLE = Path(__file__).resolve().parents[2] / "hive" / "samples" / "nil_interop"
BRIDGE = SAMPLE / "bridge.hvb"
DRIVER = SAMPLE / "driver.nil.in"
EXPECTED = "50\n30000000008\n"
UNBOUND = "unresolved @nil_import 'bridge__step'"


def malformed(driver):
    # Both directions independently check result and argument types. Local
    # argument names intentionally differ in the valid sample.
    for name in ("bridge__relay", "bridge__step"):
        param = "input" if name.endswith("relay") else "value"
        signature = f"{name}({param}: i64) -> i64"
        for bad in (f"{name}({param}: i32) -> i64", f"{name}({param}: i64) -> i32",
                    f"{name}({param}: i64, extra: i32) -> i64"):
            yield driver.replace(signature, bad), f"signature mismatch for '{name}'"
    yield driver.replace("bridge__step", "other"), UNBOUND
    yield driver.replace("@nil_import", "@nil_import()"), "bare @nil_import"
    yield driver.replace("@nil_import", "@inline\n@nil_import"), "bare @nil_import"
    yield driver.replace("end function", "    RET\nend function", 1), "bare @nil_import"
    yield driver.replace("CALL bridge__relay 1", "CALL bridge__relay 0"), "wrong CALL arity"
    yield driver.replace("CALL bridge__relay 1", "CALL bridge__ghost 1"), "unresolved NIL call 'bridge__ghost'"
    yield driver.replace("CALL println 1", "CALL array__get 1"), "wrong CALL arity for builtin"
    yield driver.replace("PUSH_CONST 7", "PUSH_FN_PTR missing"), "unresolved NIL function pointer"
    yield driver.replace("PUSH_CONST 7", "PUSH_CONST_STR missing"), "unresolved NIL constant"
    yield driver.replace("PUSH_CONST 7", "INLINE_ASM x86_64 missing 0 0"), "unresolved NIL constant"
    yield driver.replace("PUSH_CONST 7", "JMP nowhere"), "unresolved NIL label 'nowhere'"
    yield driver.replace("PUSH_CONST 7", "LABEL bridge__step"), "duplicate NIL label"
    other = driver.replace("STORE_LOCAL value", "LABEL other\n    STORE_LOCAL value")
    yield other.replace("PUSH_CONST 7", "JMP_IF other"), "unresolved NIL label 'other'"
    yield other.replace("PUSH_CONST 7", "LABEL other"), "duplicate NIL label 'other'"
    start, end = driver.index("@nil_import"), driver.index("function bridge__step")
    yield driver[:start] + driver[end:], "missing @nil_import for 'bridge__relay'"
    yield driver.replace("function main", "function bridge__step"), "duplicate NIL symbol"
    yield driver.replace("@nil_import\n", "").replace("end function", "    RET\nend function", 1), (
        "duplicate NIL definition 'bridge__relay'"
    )
    yield driver.replace("function main", "function no_entry"), "expected one NIL main"


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "interpreter", "assembler", "linker", "runtime"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--llvm", required=True, choices=("ON", "OFF"))
    args = parser.parse_args()
    compiler, interpreter, assembler, linker, runtime = (
        path.resolve(strict=True) for path in
        (args.compiler, args.interpreter, args.assembler, args.linker, args.runtime)
    )

    with tempfile.TemporaryDirectory(prefix="hive-nil-") as directory:
        root = Path(directory)

        def run(*command, error=None, output=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=60)
            if error is None:
                success = result.returncode == 0 and (output is None or result.stdout == output)
            else:
                success = result.returncode > 0 and error in result.stderr
            if not success:
                raise AssertionError(
                    f"{command} exited with {result.returncode}, expected "
                    f"output {output!r}, error {error!r}\n{result.stdout}{result.stderr}"
                )

        copy = root / "copy.hvb"
        run(assembler, "--hvb-roundtrip", BRIDGE, "-o", copy)
        if copy.read_bytes() != BRIDGE.read_bytes():
            raise AssertionError("NIL import lost during Hivemind round trip")

        if args.llvm == "ON":
            run(compiler, "--no-stdlib", "--native", BRIDGE, "-o", root / "unbound", error=UNBOUND)

        for mode, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            fragment = root / (mode + "-fragment.nil")
            program = root / (mode + "-program.nil")
            run(compiler, "--no-stdlib", "--no-bundle", *flags, BRIDGE, "-o", fragment)
            # A declaration must never turn into an executable empty function.
            run(interpreter, fragment, error=UNBOUND)
            if args.llvm == "ON":
                run(assembler, fragment, "-o", root / "unbound.o", error=UNBOUND)
            run(linker, "--bind-nil", *flags, fragment, DRIVER, "-o", program)
            for artifact in (fragment, program):
                if artifact.read_bytes().startswith(b"NIL\0") != (mode == "binary"):
                    raise AssertionError(f"expected {mode} NIL in {artifact}")
            if mode == "text":
                if "@nil_import" in program.read_text(encoding="utf-8"):
                    raise AssertionError("a declaration survived binding")
                if "function bridge__step(x: i64) -> i64:\nend function" not in fragment.read_text(encoding="utf-8"):
                    raise AssertionError("compiler added a body to a NIL import")

            run(interpreter, program, output=EXPECTED)
            if args.llvm == "ON":
                obj = root / (mode + (".obj" if os.name == "nt" else ".o"))
                exe = root / (mode + (".exe" if os.name == "nt" else ""))
                run(assembler, program, "-o", obj)
                run(linker, "--runtime", runtime, obj, "-o", exe)
                run(exe, output=EXPECTED)

        # The last fragment is binary. The raw half stays textual throughout.
        bad = root / "bad.nil"
        intact = program.read_bytes()
        driver = DRIVER.read_text(encoding="utf-8")
        for changed, error in malformed(driver):
            bad.write_text(changed, encoding="utf-8")
            run(linker, "--bind-nil", fragment, bad, "-o", program, error=error)
            if program.read_bytes() != intact:
                raise AssertionError("failed binding damaged the last good artifact")

        # The binder looks up static references, while CALL via a local slot
        # remains a runtime operation. Forward branches and shared constants
        # must still work when binding a binary fragment to a text driver.
        indirect = driver.replace("module driver", 'module driver\nconst greeting = "ready"')
        indirect = indirect.replace("PUSH_CONST 7", "JMP start\n    LABEL start\n"
                                    "    PUSH_CONST_STR greeting\n    CALL console__writeln 1\n"
                                    "    PUSH_CONST 7")
        indirect = indirect.replace("CALL bridge__relay 1", "PUSH_FN_PTR bridge__relay\n"
                                    "    STORE_LOCAL callback\n    CALL callback 1")
        callback = root / "callback.nil"
        callback.write_text(indirect, encoding="utf-8")
        bound = root / "bound.nil"
        run(linker, "--bind-nil", fragment, callback, "-o", bound)
        run(interpreter, bound, output="ready\n" + EXPECTED)

        # Invalid argument-bearing markers must never make a declaration
        # executable by bypassing the binder, even if it carries a body.
        for marker in ("@nil_import()", "@nil_import (1)"):
            bad.write_text(f"module raw\n{marker}\nfunction missing -> void:\n"
                           "    RET\nend function\nfunction main -> i32:\n"
                           "    CALL missing 0\n    PUSH_CONST 0\n    RET\nend function\n",
                           encoding="utf-8")
            error = "unresolved @nil_import 'missing'"
            run(interpreter, bad, error=error)
            if args.llvm == "ON":
                run(assembler, bad, "-o", root / "bad.o", error=error)

        run(linker, "--bind-nil", fragment, DRIVER, "-o", fragment, error="refusing to replace")
        run(linker, "--bind-nil", "--runtime", runtime, fragment, DRIVER, "-o", program,
            error="cannot use native driver options")
        run(linker, "--emit-binary-nil", fragment, DRIVER, "-o", program, error="requires --bind-nil")


if __name__ == "__main__":
    main()
