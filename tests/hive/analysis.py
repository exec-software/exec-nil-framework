#!/usr/bin/env python3
"""Exercise Hivemind's raw analysis input and zero-based diagnostic ranges."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hive"))
from graph import Graph
from hvb import module as hvb_module


def field(data):
    return bytes((1, len(data))) + data


def program(module, function, result):
    # Neither NULs nor the invalid UTF-8, newline and preprocessor spelling
    # in a string payload should change subsequent source coordinates.
    literal = b"\x2d" + field(b'\x00\xff\n@include "path"\r\n  ')
    return (b"\x11" + field(module) + b"\0"
            + b"\x12" + field(function) + field(b"i32") + b"\x1a"
            + b"\x1c" + literal + b"\0"
            + b"\x1b" + result + b"\0\0\0")


def void_calls():
    # Each pair changes just the call opcode. A void invocation has an effect
    # but produces no value for the compiler to store in a local binding.
    for result in ("void", None):
        tick = Graph("tick", result=result)
        tick.ret()
        main = Graph()
        main.call("tick")
        main.ret(0)
        yield hvb_module("app") + bytes(tick) + bytes(main), 0x4B, 0x4C, "g_invoke"

    append = Graph("append", [("items", "array<i32>")])
    append.args[0].method("push", 1)
    append.ret(0)
    main = Graph()
    main.ret(0)
    yield hvb_module("app") + bytes(append) + bytes(main), 0x5E, 0x5F, "g_do_method"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    compiler = parser.parse_args().compiler.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="hive-analysis-") as directory:
        root = Path(directory).resolve()

        def analyze(source, stdin=None, status=0):
            command = [compiler, "--analyze", "--no-stdlib", "--semantic-index",
                       "--completion-at", "1", "--signature-at", "1", "--warnings-as-errors"]
            if stdin is not None:
                command.append("--source-stdin")
            result = subprocess.run([*command, source], cwd=root, input=stdin,
                                    capture_output=True, timeout=30)
            if result.returncode != status or result.stderr:
                raise AssertionError(result)
            report = json.loads(result.stdout.decode("utf-8"))
            assert report["success"] == (status == 0), report
            assert report["source"] == str(source), report
            for key in ("semantic", "completion", "signature"):
                assert report[key] is None, report
            assert not report["sources"], report
            return report

        def check_range(report, path, code, start, length):
            errors = [d for d in report["diagnostics"] if d["code"] == code]
            assert any(d["path"] == str(path) and d["start"] == start
                       and d["length"] == length and not d["message"].startswith("byte ")
                       for d in errors), report

        zero = b"\x2e\x02\x010"
        unknown = b"\x2c" + field(b"missing_value")
        good = program(b"app", b"main", zero)
        bad = program(b"app", b"main", unknown)
        source = root / "entry.HVB"
        source.write_bytes(good)
        valid = analyze(source)
        assert valid["language"] == "hive" and not valid["diagnostics"], valid
        assert valid["dependenciesComplete"], valid
        assert valid["reflection"]["declarations"][0]["line"] == good.index(b"\x12") + 1
        unsaved = root / "unsaved.hvb"
        assert not analyze(unsaved, good)["dependenciesComplete"]
        for data, code, offset, length in (
                (b"\xfe", "HV0001", 0, 1),
                (good[:-1], "HV0001", len(good) - 1, 0),
                (bad, "NIL0002", bad.index(unknown), 1)):
            source.write_bytes(data)
            check_range(analyze(source, status=1), source, code, offset, length)
            check_range(analyze(unsaved, data, 1), unsaved, code, offset, length)
        assert not unsaved.exists()

        def compile_source(path, reject=False):
            output = root / "checked.nil"
            output.unlink(missing_ok=True)
            result = subprocess.run([compiler, "--no-stdlib", "--no-bundle", path, "-o", output],
                                    cwd=root, capture_output=True, timeout=30)
            assert result.returncode == (1 if reject else 0), result
            assert output.exists() == (not reject), result
            if reject:
                assert b"Cannot bind the result of a void call" in result.stderr, result
            return result.stderr

        for data, call, invoke, hint in void_calls():
            offset = data.index(bytes([call]))
            source.write_bytes(data)
            report = analyze(source, status=1)
            check_range(report, source, "NIL0002", offset, 1)
            assert len(report["diagnostics"]) == 1, report
            assert hint in report["diagnostics"][0]["hint"], report
            errors = compile_source(source, reject=True)
            assert hint.encode() in errors, errors
            valid = data[:offset] + bytes([invoke]) + data[offset + 1:]
            analyze(source, valid)
            source.write_bytes(valid)
            compile_source(source)

        # The same check applies to Ny. Valid calls as statements and
        # bindings of non-void calls must remain accepted.
        ny = root / "bindings.ny"
        for prefix in ("let invalid = ", ""):
            ny.write_text("module bindings\nfn tick()\nend fn\n"
                          "fn answer() -> i32\n return 42\nend fn\n"
                          f"fn main() -> i32\n {prefix}tick()\n"
                          " let result = answer()\n return result\nend fn\n", encoding="utf-8")
            errors = compile_source(ny, reject=bool(prefix))
            if prefix:
                assert b"standalone statement" in errors and b"g_invoke" not in errors, errors

        # A Ny primary importing HVB must keep the dependency's digest and
        # byte offsets without attempting to serialize its bytes as text.
        primary = root / "app.ny"
        primary.write_text("module app\nimport dep\nfn main() -> i32\n return 0\nend fn\n",
                           encoding="utf-8")
        dep = root / "dep.hvb"
        dep.write_bytes(program(b"dep", b"helper", zero))
        report = analyze(primary)
        assert any(d["path"] == str(dep) and d["digest"] for d in report["dependencies"])
        dep.write_bytes(program(b"dep", b"helper", unknown))
        check_range(analyze(primary, status=1), dep, "NIL0002", dep.read_bytes().index(unknown), 1)
        dep.write_bytes(b"\xff")
        check_range(analyze(primary, status=1), dep, "HV0001", 0, 1)


if __name__ == "__main__":
    main()
