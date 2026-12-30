#!/usr/bin/env python3
"""Check public Unicode scalar conversions and their hosted native ABI."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


# Both sides of each UTF-8 width transition and of the surrogate gap.
SCALARS = (1, 65, 0x7F, 0x80, 0x7FF, 0x800, 0xD7FF, 0xE000,
           0xFFFF, 0x10000, 0x1F680, 0x10FFFF)
ENCODE_ERROR = "convert.i32_to_char: value is not a Unicode scalar"
DECODE_ERROR = "convert.char_to_i32: expected exactly one valid Unicode scalar"
INVALID_CODES = (-1, 0xD800, 0xDFFF, 0x110000)
INVALID_TEXT = {"empty": "", "multiple": "ab", "combining": "e\u0301", "trailing": "🚀a"}


def client(language):
    """Use the real Convert wrappers. Only the scenario name travels via argv."""
    if language == "ny":
        code = """module nil.tests.unicode_scalar
import nil.std.core
import nil.std.system
import nil.std.text
import nil.std.io

fn main() -> i32
    let mode = arg(0)
    if mode == "zero" then
        let zero = Convert.i32_to_char(0)
        println(zero)
        println(Convert.char_to_i32(zero))
        writeln("A\\0B")
        println($"[{zero}]")
        return 0
    end if
    if mode == "suffix" then println(Convert.char_to_i32("A" + from_byte(0))) end if
    if mode == "prefix" then println(Convert.char_to_i32(from_byte(0) + "A")) end if
    if mode == "partial" then println(Convert.char_to_i32(from_byte(195))) end if
"""
        for n in INVALID_CODES:
            code += f'    if mode == "code{n}" then println(Convert.i32_to_char({n})) end if\n'
        for name, text in INVALID_TEXT.items():
            code += f'    if mode == "{name}" then println(Convert.char_to_i32("{text}")) end if\n'
        for n in SCALARS:
            code += (f"    let char{n} = Convert.i32_to_char({n})\n"
                     f"    println(char{n})\n    println(Convert.char_to_i32(char{n}))\n")
        return code + '    println(Convert.char_to_i32("🚀"))\n    return 0\nend fn\n'

    code = """book nil.tests.unicode-scalar
read nil.std.core
read arg from nil.std.system
read from_byte from nil.std.text

main returns override integer begin paragraph
    value mode is arg with 0
    when mode equals "zero" then
        value zero-code is nil.std.core::Convert.i32_to_char with code being 0
        say zero-code
        say nil.std.core::Convert.char_to_i32 with c being zero-code
        say "A" plus zero-code plus "B"
        say formatted "[{zero-code}]"
        give 0
    end when
    when mode equals "suffix" then
        say nil.std.core::Convert.char_to_i32 with c being ("A" plus (from_byte with 0))
    end when
    when mode equals "prefix" then
        say nil.std.core::Convert.char_to_i32 with c being ((from_byte with 0) plus "A")
    end when
    when mode equals "partial" then
        say nil.std.core::Convert.char_to_i32 with c being (from_byte with 195)
    end when
"""
    for n in INVALID_CODES:
        literal = "minus 1" if n == -1 else str(n)
        code += (f'    when mode equals "code{n}" then\n'
                 f'        say nil.std.core::Convert.i32_to_char with code being {literal}\n    end when\n')
    for name, text in INVALID_TEXT.items():
        code += (f'    when mode equals "{name}" then\n'
                 f'        say nil.std.core::Convert.char_to_i32 with c being "{text}"\n    end when\n')
    for n in SCALARS:
        code += (f"    value char{n} is nil.std.core::Convert.i32_to_char with code being {n}\n"
                 f"    say char{n}\n    say nil.std.core::Convert.char_to_i32 with c being char{n}\n")
    return code + '    say nil.std.core::Convert.char_to_i32 with c being "🚀"\n    give 0\nend paragraph\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ("compiler", "interpreter", "assembler", "linker", "runtime", "nilstd"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    native = args.llvm == "ON"
    exe = ".exe" if os.name == "nt" else ""
    obj_suffix = ".obj" if os.name == "nt" else ".o"
    tools = [args.compiler.resolve(), "--quiet", "--no-stdlib"]
    base = [*tools, "--sdk-path", args.nilstd.resolve()]
    vm = args.interpreter.resolve()
    assembler = args.assembler.resolve()
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("NY_", "NIL_"))}
    expected = "".join(f"{chr(n)}\n{n}\n" for n in SCALARS).encode("utf-8") + b"128640\n"
    with tempfile.TemporaryDirectory(prefix="nil scalar ") as directory:
        root = Path(directory)

        def check(command, output=b"", error=None):
            result = subprocess.run(list(map(str, command)), cwd=root, env=environment,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            # Compare bytes, including embedded zero, independently of host locale.
            stdout = result.stdout.replace(b"\r\n", b"\n") if os.name == "nt" else result.stdout
            diagnostics_ok = error.encode() in result.stderr if error else not result.stderr
            if result.returncode != int(bool(error)) or (output is not None and stdout != output) or not diagnostics_ok:
                raise AssertionError((result.args, result.returncode, result.stdout[:512],
                                      result.stderr[:1500], output, error))

        def exercise(command):
            check([*command, "valid"], expected)
            check([*command, "zero"], b"\0\n0\nA\0B\n[\0]\n")
            for n in INVALID_CODES:
                check([*command, f"code{n}"], error=ENCODE_ERROR)
            for name in (*INVALID_TEXT, "partial", "prefix", "suffix"):
                check([*command, name], error=DECODE_ERROR)

        for language in ("ny", "matrix"):
            source = root / ("scalar." + language)
            source.write_bytes(client(language).encode("utf-8"))
            for wire in ("text", "binary"):
                prefix = language + "-" + wire
                module = root / (prefix + ".nil")
                flags = ["--emit-binary-nil"] if wire == "binary" else []
                check([*base, *flags, "--no-bundle", "-o", module, source])
                exercise([vm, "--no-ai", "--strict-bounds", module, "--"])
                if native:
                    obj = root / (prefix + obj_suffix)
                    linked = root / (prefix + exe)
                    check([assembler, "-o", obj, module], output=None)
                    check([args.linker.resolve(), "--runtime", args.runtime.resolve(), "-o", linked, obj], output=None)
                    exercise([linked])
            bundle = root / (language + "-bundle" + exe)
            check([*base, "--interpreter", vm, "-o", bundle, source])
            exercise([bundle, "--no-ai", "--strict-bounds", "--"])
            if native:
                binary = root / (language + "-native" + exe)
                check([*base, "--native", "-o", binary, source])
                exercise([binary])
                exercise([*base, "--native", "--jit", "-o", root / "jit", source, "--"])
            print(language, "Unicode scalar conversions passed on strict text/binary VM and bundle" +
                  (", native, linked text/binary and JIT" if native else ""))

        if native:
            # Isolate each intrinsic and keep its call site consistent with the
            # declaration. A different unsupported host operation cannot mask it.
            source, module = root / "abi.ny", root / "abi.nil"
            obj = root / ("abi" + obj_suffix)
            previous = b"previous object\n"
            for operation, arg, result, literal in (
                    ("convert.i32_to_char", "i32", "text", "65"),
                    ("convert.char_to_i32", "text", "i32", '"A"')):
                for params, returned, values, valid in (
                        (arg, result, literal, True),
                        ("i64", result, "65", False),
                        (arg, "i64", literal, False),
                        (arg + ", extra: i32", result, literal + ", 1", False)):
                    source.write_bytes(f"""@intrinsic("{operation}")
fn scalar(value: {params}) -> {returned}
end fn
fn main() -> i32
    let answer = scalar({values})
    return 0
end fn
""".encode("utf-8"))
                    check([*tools, "--no-bundle", "-o", module, source])
                    assemble = [assembler, "-o", obj, module]
                    if valid:
                        check(assemble, output=None)
                        if not obj.stat().st_size:
                            raise AssertionError((operation, "empty control object"))
                        assemble.append("--freestanding")
                    obj.write_bytes(previous)
                    check(assemble, error=operation + " requires")
                    if obj.read_bytes() != previous:
                        raise AssertionError((operation, params, returned, "object replaced on failure"))
            print("Unicode scalar ABI and freestanding rejections passed")


if __name__ == "__main__":
    main()
