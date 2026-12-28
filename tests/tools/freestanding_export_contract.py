#!/usr/bin/env python3
"""Link two independently selected NIL functions without an entry or runtime."""

from __future__ import annotations

import argparse
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

from native_symbol_surface import definitions_without_noredzone, undefined_symbols


NY = """module reply

pub fn result(value: i64, carry: i64, slot: ptr<i32>) -> i64
    if carry != 0 then
        slot[0] = value as i32
        return -1
    end if
    return value
end fn

pub fn read_slot(slot: ptr<i32>) -> i64
    return slot[0] as i64
end fn

pub fn needs_call(slot: ptr<i32>) -> i64
    return read_slot(slot)
end fn
"""

MATRIX = """book checked
public preserve receives input as number returns number begin paragraph
    give input
end paragraph
"""

# Use no startup files, libc or runtime archive. Adjacent words distinguish
# a four-byte store from an accidental native word store. A second object
# from the same module must link without another copy of the first export.
HOST = r"""
.text
.globl _start
_start:
    subq $16, %rsp
    movl $11, 0(%rsp)
    movl $99, 4(%rsp)
    movl $22, 8(%rsp)
    movabs $0x100000007, %rdi
    call checked__preserve
    movq %rax, %rdi
    xor %esi, %esi
    leaq 4(%rsp), %rdx
    call reply__result
    movabs $0x100000007, %rdi
    cmpq %rdi, %rax
    jne .Lfail
    cmpl $99, 4(%rsp)
    jne .Lfail
    movl $5, %edi
    movl $1, %esi
    leaq 4(%rsp), %rdx
    call reply__result
    cmpq $-1, %rax
    jne .Lfail
    leaq 4(%rsp), %rdi
    call reply__read_slot
    cmpq $5, %rax
    jne .Lfail
    cmpl $11, 0(%rsp)
    jne .Lfail
    cmpl $22, 8(%rsp)
    jne .Lfail
    xor %edi, %edi
    jmp .Lexit
.Lfail:
    movl $1, %edi
.Lexit:
    movl $60, %eax
    syscall
    ud2
.section .note.GNU-stack,"",@progbits
"""


def run(*command, error=None):
    process = subprocess.run(command, capture_output=True, text=True, timeout=30,
                             stdin=subprocess.DEVNULL)
    if error is None:
        if process.returncode != 0:
            raise AssertionError((command, process.returncode, process.stdout, process.stderr))
    elif process.returncode <= 0 or error not in process.stderr:
        raise AssertionError((command, error, process.returncode, process.stderr))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--assembler", type=Path, required=True)
    parser.add_argument("--cxx", required=True)
    args = parser.parse_args()
    if sys.platform != "linux" or platform.machine().lower() not in ("x86_64", "amd64"):
        print("The freestanding export caller requires Linux x86-64")
        return 77

    flags = ["--unmanaged", "--freestanding", "--no-red-zone"]
    with tempfile.TemporaryDirectory(prefix="nil-export-") as directory:
        root = Path(directory)
        compiler = [args.compiler, "--unmanaged", "--no-stdlib", "--no-bundle"]
        source = root / "reply.ny"
        source.write_text(NY)
        matrix = root / "checked.matrix"
        matrix.write_text(MATRIX)
        nil = root / "reply.nil"
        checked = root / "checked.nil"
        run(*compiler, "-o", nil, source)
        run(*compiler, "-o", checked, matrix)

        objects = []
        for module, name in [(nil, "reply__result"), (nil, "reply__read_slot"),
                             (checked, "checked__preserve")]:
            obj = root / (name + ".o")
            ir = obj.with_suffix(".ll")
            assemble = [args.assembler, *flags, "--code-model", "large", "--export", name]
            run(*assemble, "--emit-llvm", ir, "-o", obj, module)
            if undefined_symbols(obj) != (set(), {name}):
                raise AssertionError((name, undefined_symbols(obj)))
            text = ir.read_text()
            if (definitions_without_noredzone(ir) or text.count("define ") != 1 or
                    "call " in text or "nyrt_" in text or "__ny_entry" in text):
                raise AssertionError(text)
            repeat = root / "repeat.o"
            run(*assemble, "-o", repeat, module)
            if obj.read_bytes() != repeat.read_bytes():
                raise AssertionError(f"non-deterministic object for {name}")
            objects.append(obj)

        host = root / "caller.S"
        host.write_text(HOST)
        exe = root / "caller"
        run(args.cxx, "-static", "-nostdlib", "-Wl,--build-id=none,-Ttext=0x100000168",
            host, *objects, "-o", exe)
        run(exe)

        target = root / "untouched.o"
        target.write_bytes(b"keep")
        export = ["--export", "reply__result"]

        def reject(message, *options, module=nil):
            run(args.assembler, *options, "-o", target, module, error=message)
            if target.read_bytes() != b"keep":
                raise AssertionError(f"failed export replaced output: {options}")

        for required in flags:
            reject("--export requires", *[f for f in flags if f != required], *export)
        reject("--export requires", *flags, *export, "--embed-context")
        reject("exactly one", *flags, *export, *export)
        reject("qualified NIL name", *flags, "--export", "result")
        reject("was not found", *flags, "--export", "reply__absent")
        reject("does not support CALL", *flags, "--export", "reply__needs_call")
        reject("x86_64 ELF", *flags, *export, "--target", "x86_64-apple-macos13")
        reject("distinct", *flags, *export, "--emit-llvm", nil)
        reject("distinct", *flags, *export, "--emit-llvm", target)
        missing = root / "missing.o"
        run(args.assembler, *flags, *export, "--emit-llvm", missing, "-o", missing, nil,
            error="distinct")
        if missing.exists():
            raise AssertionError("IR and object alias was created")
        for options in ([], ["--emit-library"]):
            binary = root / "binary.nil"
            run(*compiler, "--emit-binary-nil", *options, "-o", binary, source)
            reject("requires textual NIL", *flags, *export, module=binary)

        interop = root / "interop.ny"
        interop.write_text(NY + '\n@interop("host")\nfn external_import() -> i64\nend fn\n')
        invalid = root / "invalid.nil"
        run(*compiler, "-o", invalid, interop)
        reject("interop imports", *flags, *export, module=invalid)

        original = nil.read_text()
        for message, contents in [
            ("ambiguous", original + original[original.index("function "):]),
            ("i64 result", original.replace("-> i64:", "-> i32:", 1)),
            ("up to six", original.replace("slot: ptr<i32>", "slot: ptr<i64>", 1)),
            ("up to six", original.replace("value: i64", "a: i64, b: i64, c: i64, d: i64, value: i64", 1)),
            ("globals", original + "\nfunction __globals_init__ -> void:\n    RET\nend function\n"),
            ("unresolved", original + "\n@nil_import\nfunction host__call -> i64:\nend function\n"),
        ]:
            invalid.write_text(contents)
            reject(message, *flags, *export, module=invalid)

    print("PASS: Ny and Matrix freestanding exports, callable above 4 GiB without a runtime")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
