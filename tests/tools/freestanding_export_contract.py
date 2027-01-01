#!/usr/bin/env python3
"""Run freestanding ELF leaves and inspect their Darwin Mach-O counterparts."""

from __future__ import annotations

import argparse
from pathlib import Path
import platform
import struct
import subprocess
import sys
import tempfile

from native_symbol_surface import definitions_without_noredzone, object_profile, undefined_symbols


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
    else:
        expected = (error,) if isinstance(error, str) else error
        if process.returncode <= 0 or not any(item in process.stderr for item in expected):
            raise AssertionError((command, error, process.returncode, process.stderr))


def check_darwin(obj: Path, name: str) -> None:
    """These three leaves need just __text and a single defined C symbol."""
    if object_profile(obj) != ("Mach-O", "x86_64"):
        raise AssertionError(f"wrong Darwin object profile: {obj}")
    data = obj.read_bytes()
    count, size = struct.unpack_from("<II", data, 16)
    cursor = 32
    sections, symbols = [], []
    for _ in range(count):
        command, length = struct.unpack_from("<II", data, cursor)
        if length < 8 or cursor + length > 32 + size:
            raise AssertionError("invalid Mach-O load command")
        if command == 0x19:  # LC_SEGMENT_64, one section_64
            if length != 72 + 80 or struct.unpack_from("<I", data, cursor + 64)[0] != 1:
                raise AssertionError("unexpected sections in Darwin leaf")
            section = cursor + 72
            sect, seg, address, extent, offset, _, _, relocs = struct.unpack_from(
                "<16s16sQQIIII", data, section)
            if not extent or offset + extent > len(data):
                raise AssertionError("missing Darwin leaf code")
            sections.append((seg.rstrip(b"\0"), sect.rstrip(b"\0"), address, relocs))
        elif command == 2:  # LC_SYMTAB, one nlist_64
            start, entries, strings, span = struct.unpack_from("<IIII", data, cursor + 8)
            if length != 24 or entries != 1 or strings + span > len(data):
                raise AssertionError("unexpected Darwin leaf symbols")
            index, flags, section, _, value = struct.unpack_from("<IBBHQ", data, start)
            table = data[strings:strings + span]
            symbols.append((table[index:table.index(b"\0", index)], flags, section, value))
        cursor += length
    if cursor != 32 + size or sections != [(b"__TEXT", b"__text", 0, 0)]:
        raise AssertionError((obj, sections))
    # N_SECT | N_EXT in section 1. No imports or alternate global spellings.
    if symbols != [(("_" + name).encode("ascii"), 0x0F, 1, 0)]:
        raise AssertionError((obj, symbols))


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

            for target in ("x86_64-apple-macos11", "x86_64-apple-darwin"):
                macho = root / f"{name}.{target}.o"
                darwin = [*assemble, "--target", target]
                run(*darwin, "--emit-llvm", ir, "-o", macho, module)
                check_darwin(macho, name)
                text = ir.read_text()
                if (definitions_without_noredzone(ir) or f"define i64 @{name}(" not in text
                        or "nounwind" not in text or "call " in text):
                    raise AssertionError(text)
                run(*darwin, "-o", repeat, module)
                if macho.read_bytes() != repeat.read_bytes():
                    raise AssertionError(f"non-deterministic Darwin object for {name}")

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
        for triple in ("i386-apple-macos10.13", "x86_64-apple-ios15-simulator",
                       "x86_64-pc-windows-msvc"):
            reject("x86_64 ELF or macOS Mach-O", *flags, *export, "--target", triple)
        # An LLVM build without AArch64 rejects this before export selection.
        reject(("x86_64 ELF or macOS Mach-O", "No available targets"), *flags,
               *export, "--target", "arm64-apple-macos13")
        darwin_flags = [*flags, "--target", "x86_64-apple-macos11"]
        reject("qualified NIL name", *darwin_flags, "--export", "_reply__result")
        reject("does not support CALL", *darwin_flags, "--export", "reply__needs_call")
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
        reject("interop imports", *darwin_flags, *export, module=invalid)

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
            reject(message, *darwin_flags, *export, module=invalid)

    print("PASS: Ny and Matrix freestanding exports, ELF caller above 4 GiB and Darwin Mach-O objects")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
