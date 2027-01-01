#!/usr/bin/env python3
"""Keep checked integer records nominal and immutable on every source-checking route."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


LENGTH = """@range(0, 4096)
struct Length
    value: i64
end struct
"""
TYPES = LENGTH + """
type Size = Length

@range(0, 4096)
struct Offset
    value: i64
end struct

struct Box<T>
    item: T
end struct

struct Ordinary
    value: i64
end struct
"""


def program(body: str, types: str = TYPES) -> str:
    return types + "\nfn main() -> i32\n" + body + "\nreturn 0\nend fn\n"


def valid_cases():
    yield "replace-whole", program("""let mut current: Length = Length { value: 0 }
let last: Size = Size { value: 4096 }
current = last
let items: array<Length> = []
items.push(current)
items[0] = Length { value: 12 }
let box = Box<Length> { item: last }
box.item = items[0]
let ordinary = Ordinary { value: 1 }
ordinary.value = 4097
println(box.item.value)
println(ordinary.value)""")
    yield "positional", program("let item: Length = Length(4096)\nprintln(item.value)")
    yield "constant", program("""let lower: i64 = 0
let upper: i64 = 4096
let minimum = Length { value: lower }
let maximum: Length = Length(upper)
println(minimum.value)
println(maximum.value)""")
    yield "wide", program("let item = Length { value: 9007199254740992 }\nprintln(item.value)",
                          LENGTH.replace("0, 4096", "0, 9007199254740992"))
    yield "signed", program("let item = Length { value: -7 }\nprintln(item.value)",
                            LENGTH.replace("0, 4096", "-7, 7"))


def invalid_cases():
    for label, bounds in (
        ("backwards", "2, 1"), ("missing", "0"), ("noninteger", "0, 1.5"),
        ("quoted", '0, "4096"'),
    ):
        yield label, program("", LENGTH.replace("0, 4096", bounds))
    for helper in ('main', 'return', 'println', 'TRY', '9first', 'bad-name', '', 'a' * 64):
        yield "helper-" + helper, program("", LENGTH.replace("0, 4096", f'0, 4096, "{helper}"'))
    yield "duplicate", program("", "@range(0, 4096)\n" + LENGTH)
    yield "wrong-field", program("", LENGTH.replace("i64", "i32"))
    yield "extra-field", program("", LENGTH.replace("end struct", "other: i64\nend struct"))
    yield "generic", program("", LENGTH.replace("struct Length", "struct Length<T>"))
    yield "wrong-declaration", program("", '@range(0, 4096)\nfn unrelated() -> i64\nreturn 1\nend fn\n')
    for label, expression in (
        ("negative", "Length { value: -1 }"), ("above", "Length { value: 4097 }"),
        ("alias", "Size { value: 4097 }"), ("positional-above", "Length(4097)"),
        ("positional-negative", "Length(-1)"), ("positional-empty", "Length()"),
        ("positional-extra", "Length(1, 2)"), ("missing-field", "Length {}"),
    ):
        yield label, program("let item: Length = " + expression)
    yield "nested-invalid", program("let box = Box<Length> { item: Length { value: 4097 } }")
    # Consecutive integers beyond the exact f64 range must remain distinct.
    yield "wide-above", program("let item = Length { value: 9007199254740993 }",
                                LENGTH.replace("0, 4096", "0, 9007199254740992"))
    yield "constant-above", program("let n: i64 = 4097\nlet item = Length { value: n }")
    yield "dynamic", program("let mut n: i64 = 2\nlet item = Length { value: n }")
    yield "positional-dynamic", program("", LENGTH + """
fn from_input(n: i64) -> Length
    return Length(n)
end fn
""")
    yield "uninitialized", program("let mut item: Length")
    yield "nested-uninitialized", program("let mut holder: Box<Size>")
    yield "raw-uninitialized", program("let items = allocate<Length>(1)\ndeallocate(items)")
    yield "raw-integer", program("let item: Length = 3")
    yield "cast", program("let item = 3 as Length")
    yield "nominal", program("let item: Length = Offset { value: 3 }")
    yield "erased", program("let n: any = 7\nlet item: Length = n")
    yield "array-mismatch", program("let items: array<Length> = [Offset { value: 0 }]")
    yield "array-wildcard", program("let raw: array<any> = []\nlet items: array<Length> = raw")
    for label, body in (
        ("direct", "x.value = 1"),
        ("copy", "let alias: Size = x\nalias.value = 4097"),
        ("reference", "let alias = ref x\nalias.value = 4097"),
        ("element", "let items = [x]\nitems[0].value = 4097"),
        ("nested", "let box = Box<Length> { item: x }\nbox.item.value = 4097"),
        ("indexed-write", "let items = [x]\nitems[0] = 7"),
        ("push", "let items = [x]\nitems.push(7)"),
    ):
        yield label, program("let mut x = Length { value: 0 }\n" + body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    compiler = parser.parse_args().compiler.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("NIL_", "NY_"))}
    sentinel = b"preserve existing artifact"
    checks = 0
    with tempfile.TemporaryDirectory(prefix="nil-refinement-") as directory:
        work = Path(directory)
        artifact = work / "result.nil"
        for valid, cases in ((True, valid_cases()), (False, invalid_cases())):
            for label, source in cases:
                path = work / (label + ".ny")
                path.write_text(source, encoding="utf-8")
                for mode in ("analysis", "checked", "diagnostic-continuation"):
                    artifact.write_bytes(sentinel)
                    flags = ["--analyze"] if mode == "analysis" else ["--quiet", "--no-bundle", "-o", artifact]
                    if mode == "diagnostic-continuation":
                        flags.append("--no-typecheck")
                    result = subprocess.run([compiler, "--no-stdlib", *flags, path], cwd=work, env=env,
                                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
                    context = (label, mode, result.returncode, result.stderr, result.stdout[:800])
                    assert result.returncode == (0 if valid else 1), context
                    if mode == "analysis":
                        report = json.loads(result.stdout)
                        assert report["success"] is valid, context
                        if not valid:
                            assert any(d["severity"] == "error" for d in report["diagnostics"]), context
                    elif not valid:
                        assert result.stderr, context
                        if label == "wrong-declaration":
                            assert "@range" in result.stderr, context
                        else:
                            assert "Parse error" not in result.stderr, context
                    assert (artifact.read_bytes() != sentinel) == (valid and mode != "analysis"), context
                    checks += 1
    print(f"{checks} refinement invariant checks passed")


if __name__ == "__main__":
    main()
