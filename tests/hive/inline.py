#!/usr/bin/env python3
"""Compile raw Hivemind function definitions as part of a Ny or Matrix page."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Graph, module
from hive.graph import OP

DIRECTIVE = 'inline hive "parts/graph core.hvb"'
PAGES = {
    "ny": (
        'module host\n# inline hive "missing.hvb"\n' + DIRECTIVE + ';\n',
        'fn offset(x: i64) -> i64\n    return x + 1\nend fn\n',
        'fn main() -> i32\n    println(lift(39))\n    return 0\nend fn\n',
    ),
    "matrix": (
        'book host\n!!! inline hive "missing.hvb"\n' + DIRECTIVE + '\n',
        'offset receives x as number returns number begin paragraph\n'
        '    give x plus 1\nend paragraph\n',
        'main returns number begin paragraph\n    say LIFT with raw being 39\n'
        '    give 0\nend paragraph\n',
    ),
}


def fragment():
    add = Graph("add-two", [("raw", "i64")], "i64")
    add.ret(add.args[0] + 2)
    # The binary helper can also call a later, private host declaration.
    lift = Graph("lift", [("raw", "i64")], "i64", public=True)
    lift.ret(lift.call("offset", lift.call("add-two", lift.args[0])))
    return bytes(add) + bytes(lift)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True, type=Path)
    parser.add_argument("--interpreter", required=True, type=Path)
    parser.add_argument("--llvm", required=True, choices=("ON", "OFF"))
    args = parser.parse_args()
    compiler, interpreter = args.compiler.resolve(), args.interpreter.resolve()

    def run(*command, status=0, stdin=None):
        result = subprocess.run(command, cwd=root, capture_output=True, input=stdin, timeout=60)
        if result.returncode != status:
            raise AssertionError((command, result.returncode, result.stdout, result.stderr))
        return result

    def analyze(path, status=0, stdin=None):
        flags = ["--source-stdin"] if stdin is not None else []
        p = run(compiler, "--analyze", "--no-stdlib", "--semantic-index", *flags,
                path, status=status, stdin=stdin)
        assert not p.stderr, p
        report = json.loads(p.stdout)
        assert report["success"] == (status == 0), report
        return report

    def diagnostic(path, code, source, offset=None):
        report = analyze(path, status=1)
        assert any(d["code"] == code and d["path"] == str(source) and
                   (offset is None or d["start"] == offset) for d in report["diagnostics"]), report

    with tempfile.TemporaryDirectory(prefix="hive inline ") as folder:
        root = Path(folder).resolve()
        pages = root / "pages"
        binary = pages / "parts/graph core.hvb"
        binary.parent.mkdir(parents=True)
        prefix = [compiler, "-q", "--no-stdlib", "--no-bundle"]
        out = root / "result.nil"
        raw = fragment()
        for extension, (header, helper, entry) in PAGES.items():
            page = pages / ("host." + extension)
            binary.write_bytes(raw)
            page.write_text(header + helper + entry, encoding="utf-8")
            report = analyze(page)
            assert report["dependenciesComplete"] and report["semantic"] is None
            assert {d["path"] for d in report["dependencies"]} == {str(page), str(binary)}
            declarations = report["reflection"]["declarations"]
            assert any(d["qualified_name"] == "host::lift" and d["source_path"] == str(binary)
                       and d["is_public"] for d in declarations), declarations
            assert any(d["qualified_name"] == "host::lift::raw" and d["source_path"] == str(binary)
                       for d in declarations), declarations
            assert not analyze(page, stdin=page.read_bytes())["dependenciesComplete"]
            for flags in ([], ["--emit-binary-nil"]):
                run(*prefix, "--debug-info", *flags, page, "-o", out)
                if not flags:
                    data = out.read_bytes()
                    assert b"function host__lift(" in data and b"function host__add_two(" in data
                    assert b"graph core.hvb" in data and page.name.encode() in data
                    assert b"; line %d\n" % (raw.index(bytes([OP["g_binary"]])) + 1) in data
                assert run(interpreter, "--strict-bounds", out).stdout.splitlines() == [b"42"]
            if args.llvm == "ON":
                app = root / ("host.exe" if os.name == "nt" else "host")
                run(*prefix, "--native", page, "-o", app)
                assert run(app).stdout.splitlines() == [b"42"]

            # Errors in either half must retain their actual source identities.
            binary.write_bytes(raw[:-1])
            diagnostic(page, "HV0001", binary, len(raw) - 1)
            binary.write_bytes(module("intruder") + raw)
            diagnostic(page, "HV0002", binary, 0)
            bad = Graph("lift", [("raw", "i64")], "i64")
            bad.ret(b"\x00\xff\n" + DIRECTIVE.encode())
            binary.write_bytes(bytes(bad))
            offset = bytes(bad).rindex(bytes([OP["g_ret"]]))
            diagnostic(page, "NIL0002", binary, offset)
            err = run(*prefix, page, "-o", root / "bad.nil", status=1).stderr
            assert b"graph core.hvb: byte %d" % offset in err, err
            assert not (root / "bad.nil").exists()

            binary.write_bytes(raw)
            page.write_text(header + helper + entry + DIRECTIVE + "\n", encoding="utf-8")
            diagnostic(page, "HV0002", binary)
            page.write_text(header + helper.replace("offset", "lift" if extension == "ny" else "Li-ft")
                            + entry, encoding="utf-8")
            diagnostic(page, "HV0002", binary)
            for invalid in ('"missing.hvb"', '"parts/source.ny"', '"' + binary.as_posix() + '"'):
                page.write_text(header.replace('"parts/graph core.hvb"', invalid) + helper + entry,
                                encoding="utf-8")
                diagnostic(page, "HV0002", page)
            # A directive in a function body is never an include. Malformed
            # directives likewise fail without reading a dependency.
            for text in (header.replace(DIRECTIVE, "inline hive") + helper + entry,
                         header.replace(DIRECTIVE + (";" if extension == "ny" else ""), "")
                         + helper + entry.replace("\n", "\n    " + DIRECTIVE + "\n", 1)):
                page.write_text(text, encoding="utf-8")
                assert all(d["path"] != str(binary) for d in analyze(page, 1)["dependencies"])
            page.write_text(header + helper + entry, encoding="utf-8")
            for inputs in ((page, binary), (binary, page)):
                error = run(*prefix, *inputs, "-o", root / "duplicate.nil", status=1)
                assert b"standalone page" in error.stderr, error

            # Library consumers see a module with the original binary payload,
            # never a translated function or an independently compiled page.
            page.write_text(header + helper, encoding="utf-8")
            archive = root / "host.nil"
            run(*prefix, "--emit-binary-nil", "--emit-library", page, "-o", archive)
            assert raw in archive.read_bytes()
            binary.unlink()
            consumer = root / "consumer.ny"
            consumer.write_text("module app\nimport host\nfn main() -> i32\n"
                                "    println(host::lift(39))\n    return 0\nend fn\n", encoding="utf-8")
            run(*prefix, "-I", root, consumer, "-o", out)
            assert run(interpreter, out).stdout.splitlines() == [b"42"]


if __name__ == "__main__":
    main()
