#!/usr/bin/env python3
"""Check scalar-array typing, capacity guards, metadata, and intrinsic transport."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from hive import Graph, link
from native_output_staging import linked_executable_path


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60, check=False)


def module(body: str, declarations: str = "") -> str:
    return ('module scalar_array_contract\nconst word = "owned text"\n'
            + declarations + '\nfunction main() -> i32:\n' + body
            + '\nPUSH_CONST 0\nRET\nend function\n')


def fill_source_contract(compiler: str, interpreter: str | None, directory: Path) -> None:
    # Call the public Matrix declaration from a graph. A scalar loop would
    # produce the same output, so also inspect the concrete NIL operations.
    graph = Graph()
    expected_output = []
    for kind, initial, item in (("i32", 11, 25), ("text", "old", "ready")):
        values = graph.array(initial, initial, initial, initial, kind=kind)
        graph.print(graph.apply("nil::std::collections::try_fill_range",
                                values, 1, 1, item, types=kind))
        graph.print(values[1])
        graph.print(graph.apply("nil::std::collections::try_fill_rows",
                                values, 0, 1, 2, 3, item, types=kind))
        graph.print(graph.apply("nil::std::collections::try_fill_rows",
                                values, 0, 2, 2, 3, initial, types=kind))
        for index in (0, 2, 3):
            graph.print(values[index])
        expected_output.extend(("1", str(item), "1", "0", str(item), str(initial), str(item)))
    graph.ret(0)
    source, output = directory / "fill.hvb", directory / "fill.nil"
    source.write_bytes(link("nil.std.collections") + bytes(graph))
    for flags in ([], ["--emit-binary-nil"]):
        result = run([compiler, "--quiet", "--no-stdlib", "--no-bundle", "--sdk-path",
                      str(ROOT / "nilstd/src"), *flags, "-o", str(output), str(source)])
        if result.returncode or result.stderr:
            raise AssertionError(f"graph fill compilation failed ({flags}): {result}")
        if not flags:
            instructions = {tuple(line.partition(";")[0].split())
                            for line in output.read_text(encoding="utf-8").splitlines()}
            for kind in ("i32", "text"):
                for operation, arity in (("array.try_fill_range", "4"), ("array.try_fill_rows", "6")):
                    expected = ("INTEROP_CALL", "intrinsic", operation, arity, "bool", kind)
                    if expected not in instructions:
                        raise AssertionError(f"missing typed fill operation: {expected}")
        if interpreter:
            result = run([interpreter, "--strict-bounds", str(output)])
            if result.returncode or result.stdout != "\n".join(expected_output) + "\n" or result.stderr:
                raise AssertionError(f"graph fill VM control failed ({flags}): {result}")


def source_contract(compiler: str, interpreter: str | None, directory: Path) -> int:
    invalid = {
        "capacity-integer-receiver": ("let values: i32 = 3", "values.capacity()",
                                      "has no member 'capacity'"),
        "reserve-integer-receiver": ("let values: i32 = 3", "values.reserve(8)",
                                     "has no member 'reserve'"),
        "capacity-text-receiver": ('let values: text = "text"', "values.capacity()",
                                   "has no member 'capacity'"),
        "reserve-text-receiver": ('let values: text = "text"', "values.reserve(8)",
                                  "has no member 'reserve'"),
        "capacity-extra-argument": ("let values: array<i32> = []", "values.capacity(1)",
                                    "'array.capacity' expects 0 arguments, got 1"),
        "reserve-missing-argument": ("let values: array<i32> = []", "values.reserve()",
                                    "'array.reserve' expects 1 arguments, got 0"),
        "reserve-extra-argument": ("let values: array<i32> = []", "values.reserve(1, 2)",
                                  "'array.reserve' expects 1 arguments, got 2"),
        "reserve-float": ("let values: array<i32> = []", "values.reserve(1.5)",
                           "Array.reserve capacity must be an integer"),
        "reserve-bool": ("let values: array<i32> = []", "values.reserve(true)",
                          "Array.reserve capacity must be an integer"),
        "reserve-text": ("let values: array<i32> = []", 'values.reserve("8")',
                          "Array.reserve capacity must be an integer"),
        "capacity-type-argument": ("let values: array<i32> = []", "values.capacity<i32>()",
                                   "'array.capacity' does not accept type arguments"),
        "reserve-type-argument": ("let values: array<i32> = []", "values.reserve<i32>(8)",
                                  "'array.reserve' does not accept type arguments"),
    }
    source, output = directory / "capacity.ny", directory / "capacity.nil"
    base = [compiler, "--quiet", "--no-stdlib", "--no-bundle"]
    for name, (declaration, expression, diagnostic) in invalid.items():
        source.write_text(f"fn main() -> i32\n{declaration}\n{expression}\nreturn 0\nend fn\n",
                          encoding="utf-8", newline='\n')
        for flags in ([], ["--emit-binary-nil"]):
            sentinel = b"preserve existing NIL\n"
            output.write_bytes(sentinel)
            result = run([*base, *flags, "-o", str(output), str(source)])
            if result.returncode <= 0 or diagnostic not in result.stderr:
                raise AssertionError(f"{name}: missing source rejection ({flags}): {result}")
            if output.read_bytes() != sentinel:
                raise AssertionError(f"{name}: damaged existing NIL")
    source.write_text(
        "fn main() -> i32\nlet values: array<i32> = [7]\n"
        "values.reserve(8)\nvalues.reserve(16 as i64)\nvalues.reserve(32 as u8)\n"
        "let capacity: i32 = values.capacity()\n"
        "println(capacity >= 32 and values.len() == 1 and values[0] == 7)\n"
        "return 0\nend fn\n", encoding="utf-8", newline='\n')
    for flags in ([], ["--emit-binary-nil"]):
        result = run([*base, *flags, "-o", str(output), str(source)])
        if result.returncode or result.stderr:
            raise AssertionError(f"capacity source control failed ({flags}): {result}")
        if interpreter:
            result = run([interpreter, str(output)])
            if result.returncode or result.stdout != "1\n" or result.stderr:
                raise AssertionError(f"capacity source VM control failed ({flags}): {result}")
    return len(invalid)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assembler", type=Path, required=True)
    parser.add_argument("--linker", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path)
    parser.add_argument("--compiler", type=Path)
    args = parser.parse_args()
    assembler = str(args.assembler.resolve(strict=True))
    linker = str(args.linker.resolve(strict=True))
    runtime = str(args.runtime.resolve(strict=True))
    interpreter = str(args.interpreter.resolve(strict=True)) if args.interpreter else None
    compiler = str(args.compiler.resolve(strict=True)) if args.compiler else None
    row_operands = "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 0\nPUSH_CONST 1\nPUSH_CONST 2\n"
    invalid = {
        "method-set-wrong-f64": (
            "NEW_ARRAY_LITERAL 0 f64\nPUSH_CONST 0\nPUSH_CONST 1\nCALL array__set 3",
            "requires an exact f64 element"),
        "method-set-wrong-text": (
            "NEW_ARRAY_LITERAL 0 text\nPUSH_CONST 0\nPUSH_CONST 1\nCALL array__set 3",
            "requires an exact text element"),
        "method-get-pointer": (
            "PUSH_CONST 1\nALLOC i32\nPUSH_CONST 0\nCALL array__get 2\nPOP",
            "GET_INDEX cannot index native handle"),
        "method-set-pointer": (
            "PUSH_CONST 1\nALLOC i32\nPUSH_CONST 0\nPUSH_CONST 1\nCALL array__set 3",
            "SET_INDEX cannot index native handle"),
        "method-length-pointer": (
            "PUSH_CONST 1\nALLOC i32\nCALL array__length 1\nPOP",
            "LEN requires a typed array handle"),
        "method-get-wrong-count": (
            "NEW_ARRAY_LITERAL 0 i32\nCALL array__get 1\nPOP", "expected 2"),
        "method-set-wrong-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 0\nCALL array__set 2", "expected 3"),
        "method-length-wrong-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 0\nCALL array__length 2\nPOP", "expected 1"),
        "capacity-forged-handle": (
            "PUSH_CONST 1\nCALL array__capacity 1\nPOP", "requires a supported typed array"),
        "capacity-pointer": (
            "PUSH_CONST 1\nALLOC i32\nCALL array__capacity 1\nPOP",
            "requires a supported typed array"),
        "capacity-text": (
            "PUSH_CONST_STR word\nCALL array__capacity 1\nPOP", "requires a supported typed array"),
        "capacity-missing-receiver": ("CALL array__capacity 0\nPOP", "expected 1"),
        "capacity-wrong-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 1\nCALL array__capacity 2\nPOP", "expected 1"),
        "reserve-forged-handle": (
            "PUSH_CONST 1\nPUSH_CONST 8\nCALL array__reserve 2", "requires a supported typed array"),
        "reserve-pointer": (
            "PUSH_CONST 1\nALLOC i32\nPUSH_CONST 8\nCALL array__reserve 2",
            "requires a supported typed array"),
        "reserve-text": (
            "PUSH_CONST_STR word\nPUSH_CONST 8\nCALL array__reserve 2",
            "requires a supported typed array"),
        "reserve-missing-count": ("NEW_ARRAY_LITERAL 0 i32\nCALL array__reserve 1", "expected 2"),
        "reserve-extra-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 8\nPUSH_CONST 8\nCALL array__reserve 3", "expected 2"),
        "reserve-float-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 1.5\nCALL array__reserve 2", "and an integer capacity"),
        "reserve-text-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST_STR word\nCALL array__reserve 2", "and an integer capacity"),
        "reserve-pointer-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 1\nALLOC i32\nCALL array__reserve 2", "and an integer capacity"),
        "reserve-bool-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 1\nCAST bool\nCALL array__reserve 2", "integer capacity"),
        "text-substr-wrong-count": (
            "PUSH_CONST_STR word\nPUSH_CONST 0\nCALL String__substr 2\nPOP", "expected 3"),
        "text-substr-forged-text": (
            "PUSH_CONST 1\nPUSH_CONST 0\nPUSH_CONST 1\nCALL String__substr 3\nPOP",
            "String__substr requires text and two integer bounds"),
        "text-substr-floating-bound": (
            "PUSH_CONST_STR word\nPUSH_CONST 0.5\nPUSH_CONST 1\nCALL String__substr 3\nPOP",
            "String__substr requires text and two integer bounds"),
        "panic-nontext-message": ("PUSH_CONST 1\nCALL panic 1", "panic requires a typed text message"),
        "panic-wrong-count": ("CALL panic 0", "expected 1"),
        "unrecognized-array-method": (
            "NEW_ARRAY_LITERAL 0 i32\nCALL array__unknown 1", "names undefined callee"),
        "integer-as-f64": ("PUSH_CONST 1\nNEW_ARRAY_LITERAL 1 f64\nPOP",
                           "requires an exact f64 element"),
        "integer-as-text": ("PUSH_CONST 1\nNEW_ARRAY_LITERAL 1 text\nPOP",
                            "requires an exact text element"),
        "text-as-integer": ("PUSH_CONST_STR word\nNEW_ARRAY_LITERAL 1 i64\nPOP",
                            "requires an integer element"),
        "float-as-integer": ("PUSH_CONST 1.5\nNEW_ARRAY_LITERAL 1 i64\nPOP",
                             "requires an integer element"),
        "wrong-f64-set": ("NEW_ARRAY_LITERAL 0 f64\nPUSH_CONST 0\n"
                          "PUSH_CONST 1\nSET_INDEX", "requires an exact f64 element"),
        "wrong-text-set": ("NEW_ARRAY_LITERAL 0 text\nPUSH_CONST 0\n"
                           "PUSH_CONST 1\nSET_INDEX", "requires an exact text element"),
        "wrong-f64-push": ("NEW_ARRAY_LITERAL 0 f64\nPUSH_CONST 1\n"
                           "CALL array__push 2", "requires an exact f64 element"),
        "wrong-text-push": ("NEW_ARRAY_LITERAL 0 text\nPUSH_CONST 1\n"
                            "CALL array__push 2", "requires an exact text element"),
        "nested-unsupported-width": ("NEW_ARRAY_LITERAL 0 array<i16>\nPOP",
                         "pointer-valued array elements are not implemented"),
        "unsupported-width": ("NEW_ARRAY_LITERAL 0 i16\nPOP",
                              "has no supported native scalar layout"),
        "direct-result-mismatch": (
            "PUSH_CONST 1\nPUSH_CONST 1.25\n"
            "INTEROP_CALL intrinsic array.new_with_value 2 i64 f64\nPOP",
            "array intrinsic arity/result metadata mismatch"),
        "direct-count-mismatch": (
            "PUSH_CONST 1\nPUSH_CONST 1.25\nPUSH_CONST 0\n"
            "INTEROP_CALL intrinsic array.new_with_value 3 array<f64> f64\nPOP",
            "array intrinsic arity/result metadata mismatch"),
        "direct-fixed-kind-mismatch": (
            "PUSH_CONST 1\nPUSH_CONST 1.25\n"
            "INTEROP_CALL intrinsic array.new_u8 2 array<f64> f64\nPOP",
            "array intrinsic element metadata disagrees"),
        "direct-unsupported-kind": (
            "PUSH_CONST 1\nPUSH_CONST 1.25\n"
            "INTEROP_CALL intrinsic array.new_with_value 2 array<i16> i16\nPOP",
            "array intrinsic has unsupported element type"),
        "direct-forged-handle": (
            "PUSH_CONST 1\nPUSH_CONST 0\n"
            "INTEROP_CALL intrinsic array.get 2 f64 f64\nPOP",
            "array intrinsic requires a matching typed array handle"),
        "direct-wrong-kind": (
            "NEW_ARRAY_LITERAL 0 f64\nPUSH_CONST 0\n"
            "INTEROP_CALL intrinsic array.get 2 i64 i64\nPOP",
            "array intrinsic requires a matching typed array handle"),
        "direct-boolean-size": (
            "PUSH_CONST 1\nCAST bool\nPUSH_CONST 1.25\n"
            "INTEROP_CALL intrinsic array.new_with_value 2 array<f64> f64\nPOP",
            "array intrinsic requires an integer size/index"),
        "direct-fill-result": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 0\nPUSH_CONST 0\nPUSH_CONST 1\n"
            "INTEROP_CALL intrinsic array.try_fill_range 4 i32 i32\nPOP",
            "array intrinsic arity/result metadata mismatch"),
        "direct-fill-arity": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 0\nPUSH_CONST 0\n"
            "INTEROP_CALL intrinsic array.try_fill_range 3 bool i32\nPOP",
            "array intrinsic arity/result metadata mismatch"),
        "direct-fill-wrong-array": (
            "NEW_ARRAY_LITERAL 0 f64\nPUSH_CONST 0\nPUSH_CONST 0\nPUSH_CONST 1\n"
            "INTEROP_CALL intrinsic array.try_fill_range 4 bool i32\nPOP",
            "array intrinsic requires a matching typed array handle"),
        "direct-fill-wrong-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 0\nPUSH_CONST 0.5\nPUSH_CONST 1\n"
            "INTEROP_CALL intrinsic array.try_fill_range 4 bool i32\nPOP",
            "array intrinsic requires an integer size/index"),
        "direct-rows-result": (
            row_operands + "PUSH_CONST 2\nPUSH_CONST 1\n"
            "INTEROP_CALL intrinsic array.try_fill_rows 6 i32 i32\nPOP",
            "array intrinsic arity/result metadata mismatch"),
        "direct-rows-arity": (
            row_operands + "PUSH_CONST 1\nINTEROP_CALL intrinsic array.try_fill_rows 5 bool i32\nPOP",
            "array intrinsic arity/result metadata mismatch"),
        "direct-rows-wrong-array": (
            row_operands + "PUSH_CONST 2\nPUSH_CONST 1.5\n"
            "INTEROP_CALL intrinsic array.try_fill_rows 6 bool f64\nPOP",
            "array intrinsic requires a matching typed array handle"),
        "direct-rows-wrong-stride": (
            row_operands + "PUSH_CONST 1.5\nPUSH_CONST 1\n"
            "INTEROP_CALL intrinsic array.try_fill_rows 6 bool i32\nPOP",
            "requires an integer"),
    }
    declarations = '\n'.join((
        '@intrinsic("array.new_with_value")\n'
        'function fill_float(count: i32, value: f64) -> array<f64>:\nend function',
        '@intrinsic("array.get")\n'
        'function get_float(values: array<f64>, index: i32) -> f64:\nend function',
        '@intrinsic("array.set")\n'
        'function set_float(values: array<f64>, index: i32, value: f64) -> void:\nend function',
        '@intrinsic("array.new_with_value")\n'
        'function fill_text(count: i32, value: text) -> array<text>:\nend function',
        '@intrinsic("array.get")\n'
        'function get_text(values: array<text>, index: i32) -> text:\nend function',
        '@intrinsic("array.set")\n'
        'function set_text(values: array<text>, index: i32, value: text) -> void:\nend function',
        '@intrinsic("array.try_fill_range")\n'
        'function fill_window(values: array<f64>, offset: i32, count: i32, value: f64) -> bool:\nend function',
        '@intrinsic("array.try_fill_rows")\n'
        'function fill_rows(values: array<f64>, offset: i32, width: i32, rows: i32, '
        'stride: i32, value: f64) -> bool:\nend function',
        '@intrinsic("array.length")\n'
        'function length_text(values: array<text>) -> i32:\nend function',
    ))

    def row_probe(instruction: str) -> str:
        # Both controls own two floats. A rejected second row must leave
        # the first element from the successful call in place.
        return (
            '\nLOAD_LOCAL floats\nPUSH_CONST 0\nPUSH_CONST 1\nPUSH_CONST 2\nPUSH_CONST 1\n'
            f'PUSH_CONST 3.75\n{instruction}\nCALL println 1\n'
            'LOAD_LOCAL floats\nPUSH_CONST 0\nPUSH_CONST 1\nPUSH_CONST 2\nPUSH_CONST 2\n'
            f'PUSH_CONST 4.25\n{instruction}\nCALL println 1\n'
            'LOAD_LOCAL floats\nPUSH_CONST 0\nINTEROP_CALL intrinsic array.get 2 f64 f64\n'
            'PUSH_CONST 3.75\nCMP_EQ\nCALL println 1')

    row_expected = "1\n0\n1\n"
    control = module(
        'PUSH_CONST 2\nPUSH_CONST 1.25\nCALL fill_float 2\nSTORE_LOCAL floats\n'
        'LOAD_LOCAL floats\nPUSH_CONST 1\nCALL get_float 2\n'
        'PUSH_CONST 1.25\nCMP_EQ\nCALL println 1\n'
        'LOAD_LOCAL floats\nPUSH_CONST 0\nPUSH_CONST -2.5\nCALL set_float 3\n'
        'LOAD_LOCAL floats\nPUSH_CONST 0\nCALL get_float 2\n'
        'PUSH_CONST -2.5\nCMP_EQ\nCALL println 1\n'
        'LOAD_LOCAL floats\nPUSH_CONST 99\nCALL get_float 2\n'
        'PUSH_CONST 0.0\nCMP_EQ\nCALL println 1\n'
        'PUSH_CONST 2\nPUSH_CONST_STR word\nCALL fill_text 2\nSTORE_LOCAL texts\n'
        'LOAD_LOCAL texts\nPUSH_CONST 1\nCALL get_text 2\nCALL println 1\n'
        'LOAD_LOCAL texts\nPUSH_CONST 0\nPUSH_CONST_STR word\nCALL set_text 3\n'
        'LOAD_LOCAL texts\nPUSH_CONST 0\nCALL get_text 2\nCALL println 1\n'
        'LOAD_LOCAL texts\nCALL length_text 1\nCALL println 1\n'
        'LOAD_LOCAL texts\nPUSH_CONST 99\nCALL get_text 2\nCALL println 1\n'
        'LOAD_LOCAL floats\nPUSH_CONST 0\nPUSH_CONST 2\nPUSH_CONST 6.5\nCALL fill_window 4\nCALL println 1\n'
        'LOAD_LOCAL floats\nPUSH_CONST 1\nPUSH_CONST 2\nPUSH_CONST 1.0\nCALL fill_window 4\nCALL println 1\n'
        'LOAD_LOCAL floats\nPUSH_CONST 1\nCALL get_float 2\nPUSH_CONST 6.5\nCMP_EQ\nCALL println 1'
        + row_probe('CALL fill_rows 6'),
        declarations)
    direct_control = module(
        'PUSH_CONST 2\nPUSH_CONST 1.25\n'
        'INTEROP_CALL intrinsic array.new_with_value 2 array<f64> f64\nSTORE_LOCAL floats\n'
        'LOAD_LOCAL floats\nINTEROP_CALL intrinsic array.length 1 i32 f64\nCALL println 1\n'
        'LOAD_LOCAL floats\nPUSH_CONST 1\nINTEROP_CALL intrinsic array.get 2 f64 f64\n'
        'PUSH_CONST 1.25\nCMP_EQ\nCALL println 1\n'
        'LOAD_LOCAL floats\nPUSH_CONST 0\nPUSH_CONST -2.5\n'
        'INTEROP_CALL intrinsic array.set 3 void f64\n'
        'LOAD_LOCAL floats\nPUSH_CONST 0\nINTEROP_CALL intrinsic array.get 2 f64 f64\n'
        'PUSH_CONST -2.5\nCMP_EQ\nCALL println 1\n'
        'PUSH_CONST 2\nPUSH_CONST_STR word\n'
        'INTEROP_CALL intrinsic array.new_with_value 2 array<text> text\nSTORE_LOCAL texts\n'
        'LOAD_LOCAL texts\nPUSH_CONST 1\nINTEROP_CALL intrinsic array.get 2 text text\nCALL println 1\n'
        'LOAD_LOCAL texts\nINTEROP_CALL intrinsic array.length 1 i64\nCALL println 1\n'
        # The second window overlaps the last valid element. A rejected
        # write must leave the first fill visible through the alias.
        'LOAD_LOCAL floats\nSTORE_LOCAL alias\n'
        'LOAD_LOCAL floats\nPUSH_CONST 0\nPUSH_CONST 2\nPUSH_CONST 7.75\n'
        'INTEROP_CALL intrinsic array.try_fill_range 4 bool f64\nCALL println 1\n'
        'LOAD_LOCAL floats\nPUSH_CONST 1\nPUSH_CONST 2\nPUSH_CONST 0.5\n'
        'INTEROP_CALL intrinsic array.try_fill_range 4 bool f64\nCALL println 1\n'
        'LOAD_LOCAL alias\nPUSH_CONST 1\nINTEROP_CALL intrinsic array.get 2 f64 f64\n'
        'PUSH_CONST 7.75\nCMP_EQ\nCALL println 1'
        + row_probe('INTEROP_CALL intrinsic array.try_fill_rows 6 bool f64'))
    direct_expected = "2\n1\n1\nowned text\n2\n1\n0\n1\n" + row_expected
    capacity_control = module(
        'PUSH_CONST 7\nNEW_ARRAY_LITERAL 1 i32\nSTORE_LOCAL values\n'
        'LOAD_LOCAL values\nSTORE_LOCAL alias\n'
        'LOAD_LOCAL values\nPUSH_CONST 64\nCALL array__reserve 2\n'
        'LOAD_LOCAL values\nCALL array__capacity 1\nSTORE_LOCAL capacity\n'
        'LOAD_LOCAL capacity\nPUSH_CONST 64\nCMP_GE\nCALL println 1\n'
        'LOAD_LOCAL alias\nCALL array__capacity 1\nLOAD_LOCAL capacity\nCMP_EQ\nCALL println 1\n'
        'LOAD_LOCAL values\nPUSH_CONST 3\nCALL array__reserve 2\n'
        'LOAD_LOCAL values\nCALL array__capacity 1\nLOAD_LOCAL capacity\nCMP_EQ\nCALL println 1\n'
        'LOAD_LOCAL values\nCALL array__length 1\nPUSH_CONST 1\nCMP_EQ\nCALL println 1\n'
        'LOAD_LOCAL values\nPUSH_CONST 11\nCALL array__push 2\n'
        'LOAD_LOCAL alias\nCALL array__capacity 1\nLOAD_LOCAL capacity\nCMP_EQ\nCALL println 1\n'
        'LOAD_LOCAL alias\nPUSH_CONST 0\nCALL array__get 2\nPUSH_CONST 7\nCMP_EQ\nCALL println 1\n'
        'LOAD_LOCAL alias\nPUSH_CONST 1\nCALL array__get 2\nPUSH_CONST 11\nCMP_EQ\nCALL println 1\n'
        'NEW_ARRAY_LITERAL 0 text\nSTORE_LOCAL texts\n'
        'LOAD_LOCAL texts\nPUSH_CONST 32\nCALL array__reserve 2\n'
        'LOAD_LOCAL texts\nCALL array__length 1\nPUSH_CONST 0\nCMP_EQ\nCALL println 1\n'
        'LOAD_LOCAL texts\nPUSH_CONST_STR word\nCALL array__push 2\n'
        'LOAD_LOCAL texts\nPUSH_CONST 128\nCALL array__reserve 2\n'
        'LOAD_LOCAL texts\nPUSH_CONST 0\nCALL array__get 2\nCALL println 1')
    capacity_expected = "1\n" * 8 + "owned text\n"
    capacity_runtime_errors = {
        "reserve-negative": "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST -1\nCALL array__reserve 2",
        "reserve-overwide": "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 2147483648\nCALL array__reserve 2",
    }
    runtime_errors = {
        "negative-size": ("PUSH_CONST -1\nPUSH_CONST 1.25\n"
                          "INTEROP_CALL intrinsic array.new_with_value 2 array<f64> f64\nPOP",
                          "array size must be between 0 and 2147483647"),
        "overwide-size": ("PUSH_CONST 2147483648\nPUSH_CONST 1.25\n"
                          "INTEROP_CALL intrinsic array.new_with_value 2 array<f64> f64\nPOP",
                          "array size must be between 0 and 2147483647"),
        "overwide-index": ("NEW_ARRAY_LITERAL 0 text\nPUSH_CONST 2147483648\n"
                           "INTEROP_CALL intrinsic array.get 2 text text\nPOP",
                           "array index is outside the i32 range"),
        "overwide-fill-count": (
            "NEW_ARRAY_LITERAL 0 i32\nPUSH_CONST 0\nPUSH_CONST 2147483648\nPUSH_CONST 1\n"
            "INTEROP_CALL intrinsic array.try_fill_range 4 bool i32\nPOP",
            "array fill count is outside the i32 range"),
    }
    for index, name in enumerate(("offset", "width", "rows", "stride")):
        dimensions = [0, 1, 2, 2]
        dimensions[index] = 2147483648 if index % 2 else -2147483649
        runtime_errors[f"overwide-rows-{name}"] = (
            "NEW_ARRAY_LITERAL 0 i32\n" + "".join(f"PUSH_CONST {value}\n" for value in dimensions)
            + "PUSH_CONST 1\nINTEROP_CALL intrinsic array.try_fill_rows 6 bool i32\nPOP",
            "outside the i32 range")
    with tempfile.TemporaryDirectory(prefix="ny-native-array-") as temporary:
        directory = Path(temporary)
        source_rejections = source_contract(compiler, interpreter, directory) if compiler else 0
        if compiler:
            fill_source_contract(compiler, interpreter, directory)
        source, output = directory / "probe.nil", directory / "probe.o"
        if interpreter:
            for name, (body, diagnostic) in invalid.items():
                # The raw VM erases bool to int64_t; source typing and native
                # NIL metadata cover bool rejection without pretending the VM
                # retains a distinction it does not have.
                if not name.startswith(("capacity-", "reserve-")) or name == "reserve-bool-count":
                    continue
                if "expected " not in diagnostic:
                    diagnostic = ("array.reserve capacity must be between 0 and 2147483647"
                                  if name in ("reserve-float-count", "reserve-text-count", "reserve-pointer-count")
                                  else "array capacity operation requires a typed array handle")
                else:
                    diagnostic = diagnostic.replace("expected ", "expects ")
                source.write_text(module(body), encoding="utf-8", newline='\n')
                result = run([interpreter, str(source)])
                if result.returncode <= 0 or result.stdout or diagnostic not in result.stderr:
                    raise AssertionError(f"{name}: interpreter accepted invalid capacity ABI: {result}")
            for name, body in capacity_runtime_errors.items():
                source.write_text(module(body), encoding="utf-8", newline='\n')
                result = run([interpreter, str(source)])
                if (result.returncode <= 0 or result.stdout or
                        "array.reserve capacity must be between 0 and 2147483647" not in result.stderr):
                    raise AssertionError(f"{name}: interpreter reservation guard failed: {result}")
            source.write_text(capacity_control, encoding="utf-8", newline='\n')
            result = run([interpreter, str(source)])
            if result.returncode or result.stdout != capacity_expected or result.stderr:
                raise AssertionError(f"capacity interpreter control failed: {result}")
            for name, (body, diagnostic) in {**invalid, **runtime_errors}.items():
                if not name.startswith("direct-") and name not in runtime_errors:
                    continue
                # The VM intentionally represents all integer widths/bool as
                # int64_t. Source typing and native metadata reject bool sizes;
                # the erased raw VM value cannot distinguish true from one.
                if name == "direct-boolean-size":
                    continue
                source.write_text(module(body), encoding="utf-8", newline='\n')
                result = run([interpreter, str(source)])
                if result.returncode <= 0 or result.stdout or diagnostic not in result.stderr:
                    raise AssertionError(f"{name}: interpreter accepted invalid array ABI: {result}")
            source.write_text(direct_control, encoding="utf-8", newline='\n')
            result = run([interpreter, str(source)])
            if result.returncode or result.stdout != direct_expected or result.stderr:
                raise AssertionError(f"direct interpreter control failed: {result}")
        source.write_text(module(""), encoding="utf-8", newline='\n')
        result = run([assembler, "-o", str(output), str(source)])
        if result.returncode and "llvm" in result.stderr.lower() and any(
                marker in result.stderr.lower()
                for marker in ("not available", "unavailable", "no llvm backend")):
            print("skip: nilassembler has no LLVM backend")
            return 77
        if result.returncode:
            raise AssertionError(f"valid NIL rejected: {result.stderr}")
        for name, (body, diagnostic) in invalid.items():
            source.write_text(module(body), encoding="utf-8", newline='\n')
            sentinel = b"preserve existing object\n"
            output.write_bytes(sentinel)
            result = run([assembler, "-o", str(output), str(source)])
            if result.returncode <= 0 or diagnostic not in result.stderr:
                raise AssertionError(f"{name}: missing rejection: {result}")
            if output.read_bytes() != sentinel:
                raise AssertionError(f"{name}: damaged existing object")
        source.write_text(control, encoding="utf-8", newline='\n')
        result = run([assembler, "-o", str(output), str(source)])
        if result.returncode:
            raise AssertionError(f"intrinsic control assembly failed: {result.stderr}")
        executable = linked_executable_path(directory / "control")
        result = run([linker, "--runtime", runtime, "-o", str(executable), str(output)])
        if result.returncode:
            raise AssertionError(f"intrinsic control link failed: {result.stderr}")
        result = run([str(executable)])
        expected = "1\n1\n1\nowned text\nowned text\n2\n\n1\n0\n1\n" + row_expected
        if result.returncode or result.stdout != expected or result.stderr:
            raise AssertionError(f"intrinsic control result mismatch: {result}")
        native_runtime_errors = {**runtime_errors, **{
            name: (body, "NIL native runtime error: array reservation failed")
            for name, body in capacity_runtime_errors.items()}}
        for name, (body, diagnostic) in native_runtime_errors.items():
            source.write_text(module(body), encoding="utf-8", newline='\n')
            result = run([assembler, "-o", str(output), str(source)])
            if result.returncode:
                raise AssertionError(f"{name}: assembly failed: {result.stderr}")
            result = run([linker, "--runtime", runtime, "-o", str(executable), str(output)])
            if result.returncode:
                raise AssertionError(f"{name}: link failed: {result.stderr}")
            result = run([str(executable)])
            if result.returncode <= 0 or result.stdout or diagnostic not in result.stderr:
                raise AssertionError(f"{name}: native runtime guard failed: {result}")
        source.write_text(direct_control, encoding="utf-8", newline='\n')
        result = run([assembler, "-o", str(output), str(source)])
        if result.returncode:
            raise AssertionError(f"direct control assembly failed: {result.stderr}")
        result = run([linker, "--runtime", runtime, "-o", str(executable), str(output)])
        if result.returncode:
            raise AssertionError(f"direct control link failed: {result.stderr}")
        result = run([str(executable)])
        if result.returncode or result.stdout != direct_expected or result.stderr:
            raise AssertionError(f"direct native control failed: {result}")
        source.write_text(capacity_control, encoding="utf-8", newline='\n')
        result = run([assembler, "-o", str(output), str(source)])
        if result.returncode:
            raise AssertionError(f"capacity control assembly failed: {result.stderr}")
        result = run([linker, "--runtime", runtime, "-o", str(executable), str(output)])
        if result.returncode:
            raise AssertionError(f"capacity control link failed: {result.stderr}")
        result = run([str(executable)])
        if result.returncode or result.stdout != capacity_expected or result.stderr:
            raise AssertionError(f"capacity native control failed: {result}")
    print(f"native scalar arrays: {len(invalid)} rejected NIL shapes, "
          f"{source_rejections} rejected source shapes, capacity and intrinsic controls passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
