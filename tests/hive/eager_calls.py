#!/usr/bin/env python3
"""Eager choice review follows data edges only and never executes the graph."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Graph, Source


def program():
    g = Graph("motion", [("bright", "bool")])
    bright, = g.args
    call = g.call("blend", 1)
    # A later effect depends on this call's effect token. Only the data
    # result matters for whether both values must be computed.
    g.invoke("log", 3)
    other = g.apply("mix", 4, types=("i32",))
    joined = ((other + other) * 2).cast("i32")
    choice = bright.select(call, joined)
    g.print(choice)

    # These values have other consumers, or feed both arms or the test.
    shared = g.call("shared")
    g.print(bright.select(shared + 1, shared - 1))
    used = g.call("used")
    g.print(used)
    g.print(bright.select(used, 0))
    test = g.call("predicate")
    g.print(test.select(test, False))
    g.print(bright.choose(lambda: g.call("lazy"), lambda: 0))
    outside = g.call("outside")

    def nested():
        inner = g.call("inside")
        return bright.select(outside, -inner)

    g.print(bright.choose(nested, lambda: 7))
    g.ret(0)
    b = Graph("size", [("out", "array<i32>")])
    out, = b.args
    b.ret(b.select(True, out.method("len"), 0))
    return bytes(g) + bytes(b), [
        dict(function="motion", select=choice.id, predicate=bright.id, arm="yes",
             input=call.id, call=call.id, op="call", target="blend"),
        dict(function="motion", select=choice.id, predicate=bright.id, arm="no",
             input=joined.id, call=other.id, op="apply", target="mix"),
    ]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--assembler", type=Path, required=True)
    assembler = parser.parse_args().assembler.resolve()
    with tempfile.TemporaryDirectory(prefix="eager choices ") as folder:
        path = Path(folder) / "scene.hvb"
        original, direct = program()
        path.write_bytes(original)
        src = Source(path, assembler=assembler)
        with patch("subprocess.run", side_effect=AssertionError("query ran a tool")):
            report = src.eager_calls()
            assert report["schema"] == "nil.eager-calls.v1"
            assert report["total"] == 4 and not report["truncated"], report
            assert report["calls"][:2] == direct
            assert [r["target"] for r in report["calls"][2:]] == ["inside", "len"]
            assert report["calls"][-1]["op"] == "method"
            assert src.eager_calls("motion")["total"] == 3
            assert src.eager_calls("size")["calls"] == report["calls"][-1:]
            assert src.eager_calls(skip=2, limit=1)["calls"] == report["calls"][2:3]
            assert src.eager_calls(skip=4, limit=0)["truncated"] is False
            assert src.eager_calls(limit=0)["truncated"] is True
            for opts in (dict(skip=True), dict(skip=-1), dict(limit=-1), dict(limit=False)):
                try:
                    src.eager_calls(**opts)
                except ValueError:
                    continue
                raise AssertionError(opts)

        def query(*args, status=0):
            result = subprocess.run([sys.executable, "-B", "-m", "hive", path, *args],
                                    capture_output=True, timeout=30, cwd=folder,
                                    env=dict(os.environ, PYTHONPATH=str(ROOT), NIL_SDK=str(assembler.parent)))
            assert result.returncode == status, (result.stdout, result.stderr)
            if not status:
                return json.loads(result.stdout)

        assert query("--eager-calls") == report
        assert query("motion", "--eager-calls", "--skip", "1", "--limit", "1")["calls"] == direct[1:]
        assert query("--eager-calls", "--limit", "0")["calls"] == []
        query("--eager-calls", "--apply", status=2)
        query("--eager-calls", "--line", "3", status=2)
        query("motion", "1", "--eager-calls", status=2)
        query("motion", "--find-int", "2", "--eager-calls", status=2)
        assert path.read_bytes() == original

        # A very deep chain and repeated data uses require no recursion or
        # path expansion. A paged-out target need not even be decoded.
        g = Graph()
        n = g.call("deep")
        for _ in range(1600):
            n = n + n
        g.ret(g.select(False, 1, n))
        path.write_bytes(bytes(g))
        deep = Source(path, assembler=assembler)
        with patch.object(deep, "_details", side_effect=AssertionError("decoded a skipped row")):
            assert deep.eager_calls(limit=0)["total"] == 1
        assert deep.eager_calls()["calls"][0]["target"] == "deep"


if __name__ == "__main__":
    main()
