#!/usr/bin/env python3
"""Test guarded postconditions and typed, byte-exact metadata."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import annotation, ensures, fn, show, unit
from hive import hvb as t


def build(valid):
    x, result = t.refs("x", "result")
    proof = ensures("result", result == x if valid else result != x, x >= 0)
    tags = [annotation("inline"), annotation("origin", hint='λ\n"\\', count=17, shared=True)]

    @fn(proofs=[proof], annotations=tags)
    def identity(x):
        return x

    @fn
    def main():
        show(identity(42))
        return 0

    return unit(identity, main)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--unavailable", action="store_true")
    parser.add_argument("--native", action="store_true")
    args = parser.parse_args()

    def run(*cmd, success=True):
        proc = subprocess.run(cmd, cwd=root, capture_output=True, timeout=45)
        if proc.returncode != (0 if success else 1):
            raise AssertionError(proc)
        return proc.stdout

    with tempfile.TemporaryDirectory(prefix="hive-proofs-") as directory:
        root = Path(directory)
        source, copy = root / "entry.hvb", root / "copy.hvb"
        for valid in (True, False):
            data = build(valid)
            source.write_bytes(data)
            run(args.assembler, "--hvb-roundtrip", source, "-o", copy)
            assert data == copy.read_bytes()
            good = valid and not args.unavailable
            report = json.loads(run(args.compiler, "--no-stdlib", "--analyze", source, success=good))
            assert report["success"] == good
            if not good:
                expected = "unavailable" if args.unavailable else "counterexample"
                assert any(expected in d["message"] for d in report["diagnostics"]), report
                continue
            proof, = report["reflection"]["properties"]
            assert proof["conditional"] and proof["verified"]
            app = root / "run.nil"
            run(args.compiler, "-q", "--no-stdlib", "--no-bundle", source, "-o", app)
            assert b"@origin(" in app.read_bytes()
            assert run(args.interpreter, app).strip() == b"42"
            if args.native:
                native = root / ("native.exe" if sys.platform == "win32" else "native")
                run(args.compiler, "-q", "--no-stdlib", "--native", source, "-o", native)
                assert run(native).strip() == b"42"
        for tag in (annotation("nil_import"), annotation("nil_binding_cell"),
                    t.node(0x97, t.field("invalid name"), b"\0"),
                    t.node(0x97, t.field("foo"), b"\1", t.field(""), t.field("integer"), t.field("abc"))):
            source.write_bytes(t.decorate(t.fn("main", [], "i32", t.ret(0)), tag))
            run(args.assembler, "--hvb-check", source, success=False)


if __name__ == "__main__":
    main()
