#!/usr/bin/env python3
"""Check scalar and text conversion semantics across Ny and Matrix execution routes."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    base = [compiler, "--quiet", "--no-stdlib"]
    environment = os.environ.copy()
    for key in ("NY_LIBRARY_PATH", "NIL_LIBRARY_PATH", "NY_LEX_DUMP", "NY_PARSE_TRACE", "NY_STDLIB_PATH"):
        environment.pop(key, None)
    sentinel = b"previous artifact must survive rejected conversion\n"

    with tempfile.TemporaryDirectory(prefix="ny-cast-contract-") as temporary:
        root = Path(temporary)

        def run(argv):
            return subprocess.run([str(part) for part in argv], cwd=root,
                                  stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, timeout=60, env=environment)

        def success(result, expected="", *, allow_diagnostics=False):
            assert (result.returncode == 0 and result.stdout == expected and
                    (allow_diagnostics or not result.stderr)), (
                result.args, result.returncode, result.stdout, result.stderr, expected)

        def rejection(result, diagnostic):
            assert (result.returncode == 1 and not result.stdout and
                    diagnostic in result.stderr), (
                result.args, result.returncode, result.stdout, result.stderr, diagnostic)

        def fixture(filename, content):
            path = root / filename
            path.write_bytes(content.encode("utf-8"))
            return path

        def source(name, body, declarations=""):
            return fixture(name + ".ny", declarations + "\nfn main() -> i32\n" +
                           body + "\nreturn 0\nend fn\n")

        exe = ".exe" if os.name == "nt" else ""
        native = args.llvm == "ON"
        if native:
            control = source("control", "")
            binary = root / ("control" + exe)
            result = run([*base, "--native", "--output", binary, control])
            if result.returncode and any(text in result.stderr.lower() for text in (
                    "no llvm backend", "llvm backend not available", "llvm backend is not available")):
                native = False
            else:
                success(result)
                success(run([binary]))

        record = "struct Record\nvalue: i32\nend struct\n"
        other = "struct Other\nvalue: i32\nend struct\n"
        generic = "struct Box<T>\nvalue: T\nend struct\n"
        invalid_source = {
            "integer_pointer": ("let value = 7 as ptr<i32>", ""),
            "text_pointer": ('let value = "wrong" as ptr<i32>', ""),
            "pointer_integer": ("let p = allocate<i32>(1)\nlet value = p as i64", ""),
            "pointer_retype": ("let p = allocate<i32>(1)\nlet value = p as ptr<i64>", ""),
            "array_retype": ("let value = [1, 2] as array<i64>", ""),
            "array_integer": ("let value = [1, 2] as i64", ""),
            "record_integer": ("let value = Record { value: 7 } as i64", record),
            "record_text": ("let value = Record { value: 7 } as text", record),
            "record_other": ("let value = Record { value: 7 } as Other", record + other),
            "generic_retype": ("let value = Box<i32> { value: 7 } as Box<i64>", generic),
            "enum_retype": ("let value = Choice.One as OtherChoice",
                            "enum Choice\nOne\nend enum\nenum OtherChoice\nOne\nend enum\n"),
            "enum_integer": ("let value = Choice.One as i32", "enum Choice\nOne\nend enum\n"),
            "unknown_target": ("let value = 1 as NotAType", ""),
            "unknown_identity": ("", "fn identity(value: NotAType) -> NotAType\n"
                                  "return value as NotAType\nend fn\n"),
            "any_erasure": ("let value = 1 as any", ""),
            "any_recovery": ("let value: any = 1\nlet scalar = value as i32", ""),
            "any_identity": ("let value: any = 1\nlet erased = value as any", ""),
        }
        modes = [["--no-bundle"], ["--no-bundle", "--emit-binary-nil"]]
        if native:
            modes.append(["--native"])

        def reject_source(path, diagnostic):
            for flags in modes:
                output = root / ("protected-output" + (exe if "--native" in flags else ".nil"))
                output.write_bytes(sentinel)
                rejection(run([*base, *flags, "--output", output, path]), diagnostic)
                assert output.read_bytes() == sentinel, (path, flags)

        for name, (body, declarations) in invalid_source.items():
            reject_source(source(name, body, declarations), "Cannot cast '")

        function = "fn number() -> i64\nreturn 7\nend fn\n"
        static_function = (record + "impl Record\npub fn number() -> i64\n"
                           "return 7\nend fn\nend impl\ntype Alias = Record\n")
        invalid_values = {
            "function_bool": ("let value = number as bool", function,
                              "Cannot cast a function value to scalar type 'bool'"),
            "aliased_static_function_bool": ("let value = Alias::number as bool", static_function,
                                             "Cannot cast a function value to scalar type 'bool'"),
            "builtin_function_bool": ("let value = read_i32 as bool", "",
                                      "Cannot cast a function value to scalar type 'bool'"),
            "not_function": ("println(not number)", function,
                             "Logical 'not' requires a boolean operand"),
            "not_integer": ("println(not 1)", "", "Logical 'not' requires a boolean operand"),
            "not_float": ("println(not 1.5)", "", "Logical 'not' requires a boolean operand"),
            "not_text": ('println(not "text")', "", "Logical 'not' requires a boolean operand"),
            "not_record": ("println(not Record { value: 7 })", record,
                           "Logical 'not' requires a boolean operand"),
        }
        for name, (body, declarations, diagnostic) in invalid_values.items():
            reject_source(source(name, body, declarations), diagnostic)

        # A receiver's concrete generic arguments must reach the method return
        # and then the matched payload. A bare Maybe<T> return would make both
        # valid casts below fail, or could conceal the array-type mismatch.
        provider = fixture("generic_member_provider.ny",
            "module cast_members\npub enum Maybe<T>\nSome(T)\nNone\nend enum\n"
            "pub struct Box<T>\npub value: T\nend struct\n"
            "impl<T> Box<T>\npub fn get(self) -> Maybe<T>\n"
            "return Maybe.Some(self.value)\nend fn\nend impl\n")
        consumer = fixture("generic_member_consumer.ny",
            "module cast_member_client\nimport cast_members.{Box, Maybe}\n"
            "fn byte_value(value: Box<u8>) -> i32\nmatch value.get()\n"
            "Maybe.Some(item) -> return item as i32\n"
            "Maybe.None -> return 0\nend match\nend fn\n"
            "fn text_value(value: Box<text>) -> text\nmatch value.get()\n"
            "Maybe.Some(item) -> return item as text\n"
            'Maybe.None -> return ""\nend match\nend fn\n'
            "fn main() -> i32\n"
            "println(byte_value(Box<u8> { value: 251 as u8 }))\n"
            'println(text_value(Box<text> { value: "concrete" }))\n'
            "return 0\nend fn\n")
        rejected_consumer = fixture("generic_member_retype.ny",
            "module cast_member_retype\nimport cast_members.{Box, Maybe}\n"
            "fn retype(value: Box<array<u8>>) -> array<i32>\n"
            "match value.get()\nMaybe.Some(item) -> return item as array<i32>\n"
            "Maybe.None -> return []\nend match\nend fn\n"
            "fn main() -> i32\nreturn 0\nend fn\n")
        for binary in (False, True):
            flags = ["--emit-binary-nil"] if binary else []
            output = root / "generic_member.nil"
            success(run([*base, "--no-bundle", *flags, "--output", output,
                         provider, consumer]))
            success(run([interpreter, "--no-ai", output]), "251\nconcrete\n")
            output.write_bytes(sentinel)
            rejection(run([*base, "--no-bundle", *flags, "--output", output,
                           provider, rejected_consumer]),
                      "Cannot cast 'array<u8>' to 'array<i32>'")
            assert output.read_bytes() == sentinel

        def programs(path, *, unchecked=False):
            """Build each artifact once, including for parameterized invalid inputs."""
            for binary in (False, True):
                flags = ["--emit-binary-nil"] if binary else []
                if unchecked:
                    flags.append("--no-typecheck")
                nil = root / "conversion.nil"
                success(run([*base, *flags, "--no-bundle", "--output", nil, path]),
                        allow_diagnostics=unchecked)
                yield False, [interpreter, "--no-ai", nil, "--"]
                yield False, [interpreter, "--no-ai", "--strict-bounds", nil, "--"]
                bundle = root / ("conversion-bundle" + exe)
                success(run([*base, *flags, "--interpreter", interpreter, "--output", bundle, path]),
                        allow_diagnostics=unchecked)
                yield False, [bundle, "--no-ai", "--"]
            if native and not unchecked:
                output = root / ("conversion-native" + exe)
                success(run([*base, "--native", "--output", output, path]))
                yield True, [output]
                yield True, [*base, "--native", "--jit", "--output", root / "jit", path, "--"]

        def across_routes(path, expected):
            for _, command in programs(path):
                success(run(command), expected)

        # Text first converts to a signed i64, even for unsigned targets.
        # Narrowing keeps low bits. Floating text converts to finite f64 and
        # f32 rounds that result, including signed zero and overflow.
        valid = source("valid_text", """
println("+42" as i64)
println("-9223372036854775808" as i64)
println("9223372036854775807" as i64)
println("-2147483648" as i32)
println("2147483647" as i32)
println("4294967297" as i32)
println("-2147483649" as i32)
println("-1" as u8)
println("-1" as u16)
println("-1" as u32)
println("-1" as u64)
println(("1.25e2" as f64) == 125.0)
println(("16777217" as f32) as text)
println(("16777217" as f64) as text)
println(("-0" as f32) as text)
println(("-0" as f64) as text)
println(("1.2345678" as f32) as text)
println(("+1.25e-2" as f64) as text)
println(("1e39" as f32) as text)
println(("-1e39" as f32) as text)
println(("-1.7976931348623157e308" as f64) as text)
println("bool=" + (true as text) + (false as text))
println("float=" + (2.5 as text))
""")
        matrix = fixture("valid_text.matrix", """book tests.scalar-text

main returns override integer begin paragraph
    say "+42" becomes number
    say "-9223372036854775808" becomes number
    say "9223372036854775807" becomes number
    say "-2147483648" becomes override integer
    say "2147483647" becomes override integer
    say "4294967297" becomes override integer
    say "-2147483649" becomes override integer
    say "-1" becomes override byte
    say "-1" becomes override unsigned short
    say "-1" becomes override unsigned integer
    say "-1" becomes override unsigned long
    say ("1.25e2" becomes floating) equals 125.0
    say ("16777217" becomes override single) becomes text
    say ("16777217" becomes floating) becomes text
    say ("-0" becomes override single) becomes text
    say ("-0" becomes floating) becomes text
    say ("1.2345678" becomes override single) becomes text
    say ("+1.25e-2" becomes floating) becomes text
    say ("1e39" becomes override single) becomes text
    say ("-1e39" becomes override single) becomes text
    say ("-1.7976931348623157e308" becomes floating) becomes text
    say "bool=" plus (yes becomes text) plus (no becomes text)
    say "float=" plus (2.5 becomes text)
    give 0
end paragraph
""")
        expected = ("42\n-9223372036854775808\n9223372036854775807\n"
                    "-2147483648\n2147483647\n1\n2147483647\n"
                    "255\n65535\n4294967295\n18446744073709551615\n1\n"
                    "16777216.000000\n16777217.000000\n-0.000000\n-0.000000\n"
                    f"1.234568\n0.012500\ninf\n-inf\n{-sys.float_info.max:.6f}\n"
                    "bool=10\nfloat=2.500000\n")
        for path in (valid, matrix):
            across_routes(path, expected)

        # Concatenation requires actual text, even when the decimal output
        # would look the same if a cast were silently dropped before println.
        signed_ny = source("signed_ny", """
let small_min: i32 = -2147483647 - 1
let small_max: i32 = 2147483647
let wide_min: i64 = -9223372036854775807 - 1
let wide_max: i64 = 9223372036854775807
println("i32=" + (small_min as text) + "," + (small_max as text))
println("i64=" + (wide_min as text) + "," + (wide_max as text))
println("literal=" + (12 as text))
""")
        signed_matrix = fixture("signed_matrix.matrix", """book nil.tests.signed_text_casts

main returns override integer begin paragraph
    value small-min as override integer is minus 2147483647 minus 1
    value small-max as override integer is 2147483647
    value wide-min as number is minus 9223372036854775807 minus 1
    value wide-max as number is 9223372036854775807
    say "i32=" plus (small-min becomes text) plus "," plus (small-max becomes text)
    say "i64=" plus (wide-min becomes text) plus "," plus (wide-max becomes text)
    say "literal=" plus (12 becomes text)
    give 0
end paragraph
""")
        expected_signed = ("i32=-2147483648,2147483647\n"
                           "i64=-9223372036854775808,9223372036854775807\nliteral=12\n")
        for path in (signed_ny, signed_matrix):
            across_routes(path, expected_signed)

        # Supply input at runtime. Every rejection must occur at the cast
        # itself, with no bogus value printed before the diagnostic.
        integer_error = "text is not a complete decimal i64 value"
        invalid_text = [("i64", value, integer_error) for value in (
            "", "12tail", " 12", "12 ", "0x10", "9223372036854775808",
            "-9223372036854775809", "+", "1_000")]
        for target in ("i32", "u8", "u16", "u32", "u64"):
            invalid_text.append((target, "9223372036854775808", integer_error))
        for target in ("f32", "f64"):
            for value in ("", "1.2tail", " 1.2", "1.2 ", "NaN", "inf", "1e999"):
                invalid_text.append((target, value, f"text is not a complete finite {target} value"))
        for value in ("", "truthy", "2", " true", "false "):
            invalid_text.append(("bool", value, "text is not a recognized bool value"))

        targets = sorted({target for target, _, _ in invalid_text})
        invalid = source("invalid_text", "let kind = arg(0)\nlet value = arg(1)\n" + "\n".join(
            f'if kind == "{target}" then println(value as {target}) end if' for target in targets),
            '@interop("std_sys")\nfn arg(index: i64) -> text\nend fn\n')
        for is_native, command in programs(invalid):
            success(run([*command, "i64", "+123"]), "123\n")
            for target, value, diagnostic in invalid_text:
                prefix = "" if is_native and target == "bool" else "CAST: "
                rejection(run([*command, target, value]), prefix + diagnostic)

        # A literal must still fail at run time, without Matrix folding the
        # numeric prefix or moving the failure into type checking.
        invalid_matrix = fixture("invalid_text.matrix", """book tests.invalid-text

main returns override integer begin paragraph
    say "1.25tail" becomes override single
    give 0
end paragraph
""")
        for _, command in programs(invalid_matrix):
            rejection(run(command), "CAST: text is not a complete finite f32 value")

        boolean_spellings = ("true", "TRUE", "Yes", "1", "on",
                             "false", "FALSE", "No", "0", "off")
        boolean_text = source("valid_boolean_text", "\n".join(
            f'println("{text}" as bool)' for text in boolean_spellings))
        across_routes(boolean_text, "1\n" * 5 + "0\n" * 5)

        # Bypass source checking deliberately to exercise the VM's independent
        # fail-closed behavior in textual, binary, and bundled executable NIL.
        runtime_rejections = [
            ("let value = 1 as any", "", "CAST: unsupported target 'any'"),
            ("let value = 1 as Missing", "", "CAST: unsupported target 'Missing'"),
            ("let value = 1 as ptr<i32>", "", "CAST: unsupported target 'ptr<i32>'"),
            ("let value = 0 as array<i32>", "", "CAST: unsupported target 'array<i32>'"),
        ]
        for target in ("i64", "i32", "u8", "f64", "bool", "text"):
            runtime_rejections.append(("let value = Record { value: 7 } as " + target,
                                       record, "CAST: value cannot be converted to '"))
        for index, (body, declarations, diagnostic) in enumerate(runtime_rejections):
            unchecked = source(f"unchecked_{index}", body, declarations)
            for _, command in programs(unchecked, unchecked=True):
                rejection(run(command), diagnostic)

        for name, instruction, diagnostic in (
                ("missing", "CAST", "expects 1 operand(s)"),
                ("extra", "CAST i32 i64", "expects 1 operand(s)"),
                ("empty", 'CAST ""', "CAST: exactly one nonempty target type is required")):
            nil = fixture("raw_" + name + ".nil",
                          "function main() -> i32:\nPUSH_CONST 1\n" + instruction +
                          "\nRET\nend function\n")
            rejection(run([interpreter, "--no-ai", nil]), diagnostic)

        if native:
            # The new text conversions must not accept arbitrary handles.
            for name, expression, declarations in (
                    ("record_to_text", "Record { value: 7 } as text", record),
                    ("array_to_text", "[1, 2] as text", ""),
                    ("array_to_scalar", "[1, 2] as i64", "")):
                path = source(name, "println(" + expression + ")", declarations)
                output = root / ("protected-native" + exe)
                output.write_bytes(sentinel)
                rejection(run([*base, "--no-typecheck", "--native", "--output", output, path]),
                          "ordinary CAST cannot convert")
                assert output.read_bytes() == sentinel

    print(f"cast contracts passed: {len(invalid_source)} source rejections, "
          f"{len(invalid_values)} function/boolean source rejections, "
          f"{len(invalid_text) + 1} malformed text conversions, "
          f"{len(runtime_rejections)} unchecked runtime rejections, "
          "3 raw NIL operand rejections, concrete generic member controls, "
          "Ny and Matrix integer, floating-point and Boolean text controls" +
          ("; native boundaries tested" if native else "; native routes unavailable"))


if __name__ == "__main__":
    main()
