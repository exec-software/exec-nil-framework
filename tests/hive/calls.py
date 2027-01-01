#!/usr/bin/env python3
"""Find named graph calls without resolving, compiling or running the guest."""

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
from hive import Graph, Source, hvb, invoke, test as graph_test, trace_origins


def paint():
    g = Graph("paint", [("ok", "bool")])
    ok, = g.args
    data = g.call("nil::std::text::to_bytes", "private payload")
    g.invoke("log", data)
    size = data.method("size")
    data.invoke("clear")
    g.apply("push", size, types="i32", receiver=data, discard=True)
    g.apply("sort", named={"value": data}, discard=True)
    g.apply("size", receiver=data)
    g.apply("size", types="i32")
    g.ret(g.choose(ok, lambda: g.call("size"), lambda: g.call("tool::size")))
    return bytes(g)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--assembler", type=Path, required=True)
    assembler = parser.parse_args().assembler.resolve()
    with tempfile.TemporaryDirectory(prefix="graph calls ") as folder:
        path = Path(folder) / "scene.hvb"
        sidecar = path.with_suffix(".origins.json")
        with trace_origins(root=Path(__file__).resolve().parent) as trace:
            graph = paint()

        @graph_test("other scope")
        def other():
            invoke("size")

        tree = hvb.fn("tree", (), "i32", hvb.ret(hvb.call("size")))
        original = graph + tree + bytes(other)
        path.write_bytes(original)
        source = Source(path, assembler=assembler)
        mapping = trace.bind(source, functions=("paint",))
        mapping.save(sidecar)
        with patch("subprocess.run", side_effect=AssertionError("query started a tool")):
            report = source.calls()
            assert report["schema"] == "nil.calls.v1"
            assert report["total"] == 11 and not report["truncated"], report
            rows = report["calls"]
            assert [(r["call"], r["op"], r["target"], r["receiver"], r["discard"])
                    for r in rows] == [
                (3, "call", "nil::std::text::to_bytes", None, False),
                (4, "invoke", "log", None, True),
                (5, "method", "size", 3, False),
                (6, "do_method", "clear", 3, True),
                (7, "apply", "push", 3, True),
                (8, "apply", "sort", None, True),
                (9, "apply", "size", 3, False),
                (10, "apply", "size", None, False),
                (11, "call", "size", None, False),
                (13, "call", "tool::size", None, False),
                (1, "invoke", "size", None, True),
            ], rows
            assert rows[-1]["function"] == "test:other scope"
            assert "private payload" not in json.dumps(report)
            assert source.calls("tree")["total"] == 0
            assert source.calls("paint")["calls"] == rows[:-1]
            assert source.calls(target="to_bytes")["total"] == 0
            assert source.calls(target="size")["total"] == 5
            page = source.calls("paint", target="size", skip=1, limit=2)
            assert page["calls"] == rows[6:8] and page["total"] == 4 and page["truncated"]
            assert not source.calls(target="size", skip=5, limit=0)["truncated"]
            with patch.object(source, "_call_details", side_effect=AssertionError("decoded a skipped row")):
                assert source.calls(limit=0)["total"] == 11
            for opts in (dict(skip=True), dict(limit=-1), dict(target=""), dict(target=1)):
                try:
                    source.calls(**opts)
                except ValueError:
                    continue
                raise AssertionError(opts)

        def query(*args, status=0):
            result = subprocess.run(
                [sys.executable, "-B", "-m", "hive", path, *args],
                cwd=folder, capture_output=True, timeout=30,
                env=dict(os.environ, PYTHONPATH=str(ROOT), NIL_SDK=str(assembler.parent)))
            assert result.returncode == status, (args, result.stdout, result.stderr)
            if not status:
                return json.loads(result.stdout)
            assert not result.stdout

        assert query("--calls") == report
        assert query("paint", "--calls", "--target", "size", "--skip", "1", "--limit", "2") == page
        found = query("--calls", "--target", "size", "--origins", sidecar)["calls"]
        assert found[0]["origin"] == mapping.locate("paint", 5)
        assert found[0]["origin"]["helper"] == "paint" and found[-1]["origin"] is None
        for args in (("--target", "size"), ("--calls", "--apply"), ("--calls", "--line", "1"),
                     ("paint", "5", "--calls"), ("--calls", "--eager-calls")):
            query(*args, status=2)
        assert path.read_bytes() == original
        path.write_bytes(graph)
        query("--calls", "--origins", sidecar, status=1)
        path.write_bytes(graph + graph)
        query("--calls", status=1)  # Ambiguous function names cannot identify stable sites.

        # IDs, previous effects and receiver references can all span multiple bytes.
        g = Graph()
        for i in range(136):
            g.invoke("record", i)
        receiver = g.call("get-buffer")
        g.apply("set-byte", 7, receiver=receiver, discard=True)
        g.ret(0)
        path.write_bytes(bytes(g))
        wide = Source(path, assembler=assembler)
        first = wide.calls()
        assert first["truncated"] and len(first["calls"]) == 32 and first["total"] == 138
        assert wide.calls(target="set_byte")["calls"][0]["receiver"] == receiver.id > 127


if __name__ == "__main__":
    main()
