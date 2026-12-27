#!/usr/bin/env python3
"""Bounded graph queries and byte-preserving rewires through the SDK and CLI."""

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
from hive import Graph, Rejected, Source, module
from hive.graph import OP, instruction, uint
from hive.hvb import field, node


LONG_ID = 0x12345


def example():
    add = Graph("add-two", ["left", "right"])
    add.ret(add.args[0] + add.args[1])
    empty = Graph("no-value", result="void")
    empty.ret()
    # Sparse, nonmonotonic IDs. The two operands are identical. The callee
    # spelling differs from the compiler's normalized name. Only one byte
    # range may change, even when it changes length.
    records = (
        instruction("g_int", 1, uint(8)),
        instruction("g_int", LONG_ID, uint(76)),
        instruction("g_text", 2, b"\x03\x01\x01\xff"),
        instruction("g_cell", 3, b"\x00\x01"),
        instruction("g_bool", 4, b"\x00"),
        instruction("g_branch", 5, b"\x03\x04",
                    node(OP["g_region"], instruction("g_int", 6, uint(2))),
                    node(OP["g_region"])),
        instruction("g_bool", 11, b"\x01"),
        instruction("g_select", 12, b"\x04\x04\x04"),
        instruction("g_call", 7, uint(5), field("add-two"), b"\x02\x01\x01"),
        instruction("g_print", 8, b"\x07\x07"),
        instruction("g_int", 9, uint(0)),
        instruction("g_ret", 10, b"\x08\x09"),
    )
    main = node(OP["function_decl"], field("main"), field("i32"),
                node(OP["graph"], b"\1", *records))
    return module("slice_test") + bytes(add) + bytes(empty) + main


def fails(kind, operation):
    try:
        operation()
    except kind as error:
        return error
    raise AssertionError(f"expected {kind.__name__}")


def check_regions(path, tools):
    # A yield is linked to its immediate choice, including for a nested arm.
    g = Graph()
    chosen = g.choose(True, lambda: g.choose(False, lambda: 1, lambda: 2), lambda: 3)
    g.print(chosen)
    g.ret(0)
    path.write_bytes(bytes(g))
    src = Source(path, **tools)
    src.check()
    up = src.slice("main", chosen.id)
    assert [edge for edge in up["edges"] if isinstance(edge[2], str)] == [
        [8, 11, "y0"], [10, 11, "y1"], [4, 7, "y0"], [6, 7, "y1"]]
    assert sorted(n[2] for n in up["nodes"] if n[1] == "int") == [1, 2, 3]
    assert src.slice("main", 5, "down")["edges"] == [
        [5, 6, 0], [6, 7, "y1"], [7, 8, 0], [8, 11, "y0"], [11, 12, 0]]
    assert src.slice("main", chosen.id, limit=3)["truncated"]
    assert src.node("main", chosen.id)["inputs"] == (1,)
    for slot in (1, "y0", "y1"):
        fails(ValueError, lambda: src.rewire("main", chosen.id, slot, 1))

    # An effect-free true region still reserves r0. The second region's
    # loop, not its nested break, is the effect visible to the branch.
    g = Graph()
    g.attempt(lambda: g.branch(False, lambda: g(0), lambda: g.loop(lambda: g.break_if(True))),
              [("Fault-kind", lambda fault: g.print(fault)), (None, lambda fault: None)],
              cleanup=lambda: g.print(1))
    g.scope(lambda: g.owned("i32", 2))
    g.ret(0)
    path.write_bytes(bytes(g))
    src = Source(path, **tools)
    assert src.slice("main", 12)["edges"] == []
    up = src.slice("main", 15, effects=True)
    assert [edge for edge in up["edges"] if str(edge[2]).startswith("r")] == [
        [14, 15, "r0"], [6, 12, "r0"], [8, 12, "r1"], [9, 12, "r2"],
        [11, 12, "r3"], [5, 6, "r1"], [4, 5, "r0"]]
    assert [12, 15, "e"] in up["edges"] and [14, "owned", "i32"] in up["nodes"]
    assert [7, "handler", "Fault-kind"] in up["nodes"] and [9, "handler", ""] in up["nodes"]
    assert src.slice("main", 4, "down", effects=True)["edges"][:3] == [
        [4, 5, "r0"], [5, 6, "r1"], [6, 12, "r0"]]

    # Structural inspection needs no external method/type definitions.
    g = Graph()
    point = g.struct("Point", x=2)
    value = g.apply("value-at", receiver=point, named={"index": 1})
    g.asm("x86-64", "nop", g.apply("sum", value))
    g.ret(0)
    path.write_bytes(bytes(g))
    src = Source(path, **tools)
    assert src.slice("main", 6)["nodes"][:4] == [
        [6, "asm", "x86-64"], [5, "apply", "sum"], [4, "apply", "value_at"],
        [2, "struct", "Point"]]


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    options = parser.parse_args()
    compiler = options.compiler.resolve(strict=True)
    assembler = options.assembler.resolve(strict=True)
    interpreter = options.interpreter.resolve(strict=True)
    tools = dict(compiler=compiler, assembler=assembler)

    def run(*args, status=0, env=None):
        proc = subprocess.run(args, cwd=root, capture_output=True, timeout=60, env=env)
        assert proc.returncode == status, (args, proc.returncode, proc.stdout, proc.stderr)
        return (proc.stderr if status else proc.stdout).replace(b"\r\n", b"\n")

    def cli(*args, status=0):
        env = dict(os.environ, NIL_SDK=str(compiler.parent), PYTHONPATH=str(ROOT))
        return json.loads(run(sys.executable, "-B", "-m", "hive", path, "main", "7",
                              *args, status=status, env=env))

    def cli_at(*args, status=0):
        """The same CLI without the fixed function and node of cli()."""
        env = dict(os.environ, NIL_SDK=str(compiler.parent), PYTHONPATH=str(ROOT))
        return json.loads(run(sys.executable, "-B", "-m", "hive", path, *args,
                              status=status, env=env))

    def execute(source, expected):
        out = root / "sample.nil"
        run(compiler, "-q", "--no-stdlib", "--no-bundle", "--emit-binary-nil", source, "-o", out)
        assert run(interpreter, "--strict-bounds", out) == expected
        if options.llvm == "ON":
            app = root / ("sample.exe" if os.name == "nt" else "sample")
            run(compiler, "-q", "--no-stdlib", "--native", source, "-o", app)
            assert run(app) == expected

    with tempfile.TemporaryDirectory(prefix="hive slice ") as folder:
        root = Path(folder)
        check_regions(root / "regions.hvb", tools)
        path = root / "before.hvb"
        original = example()
        path.write_bytes(original)
        src = Source(path, **tools)
        execute(path, b"8\n")
        assert src.slice("add_two", 3)["nodes"] == [[3, "binary", "+"], [1, "param"], [2, "param"]]
        assert src.slice("add_two", 1, "down")["edges"] == [[1, 3, 0], [3, 4, 0]]
        assert src.rewire("add_two", 3, 1, 1).node("add_two", 3)["inputs"] == (1, 1)
        assert src.slice("no_value", 1, effects=True)["edges"] == []
        assert src.slice("main", 2)["nodes"] == [[2, "text", 3]]
        # A function listing carries the same detail a slice row does, so
        # reading a function costs one query, not one per node. The sparse
        # ID survives, and the cap reports the untruncated total.
        listed = src.listing("add_two")
        assert listed == {"function": "add_two", "total": 2, "truncated": False,
                          "nodes": [[3, "binary", "+"], [4, "ret"]]}, listed
        full = src.listing("main")
        assert full["total"] == 13 and not full["truncated"]
        assert full["nodes"][:3] == [[1, "int", 4], [LONG_ID, "int", 38], [2, "text", 3]]
        assert [2, "text", 3] in full["nodes"] and src.slice("main", 2)["nodes"][0] in full["nodes"]
        bounded = src.listing("main", limit=3)
        assert bounded["truncated"] and bounded["nodes"] == full["nodes"][:3]
        assert bounded["total"] == full["total"]
        assert src.listing("main", limit=99) == full
        # The command and the API report one listing, not two shapes.
        assert cli_at("add_two") == listed and cli_at("main", "--limit", "3") == bounded
        functions = [list(f) for f in src.functions()]
        assert cli_at() == {"functions": functions}
        assert cli_at("--limit", "1") == {
            "functions": functions[:1], "total": len(functions), "truncated": True}
        assert cli_at("--skip", "1", "--limit", "2") == {
            "functions": functions[1:], "total": len(functions), "truncated": False}
        assert cli_at("main", "--limit", "0") == {
            "function": "main", "nodes": [], "total": 13, "truncated": True}
        # Row two follows a large, sparse ID. A page must not decode the
        # skipped prefix or the tail, and pages must reassemble exactly.
        with patch.object(src, "_details", wraps=src._details) as details:
            middle = src.listing("main", skip=2, limit=3)
            assert details.call_count == 3
        assert middle == cli_at("main", "--skip", "2", "--limit", "3")
        assert middle["nodes"] == full["nodes"][2:5] and middle["truncated"]
        pages = [src.listing("main", skip=i, limit=4) for i in range(0, 13, 4)]
        assert [row for page in pages for row in page["nodes"]] == full["nodes"]
        assert [page["truncated"] for page in pages] == [True, True, True, False]
        end = src.listing("main", skip=99)
        assert end["nodes"] == [] and end["total"] == 13 and not end["truncated"]
        for invalid in (-1, True, 1.5):
            fails(ValueError, lambda: src.listing("main", limit=invalid))
            fails(ValueError, lambda: src.listing(skip=invalid))
        for option in ("--skip", "--limit"):
            assert "nonnegative" in cli_at("main", option, "-1", status=1)["error"]
            assert "nonnegative" in cli_at(option, "-1", status=1)["error"]
        for args in (("--offset", "0", "--limit", "1"), ("--line", "1", "--skip", "1"),
                     ("main", "7", "--skip", "2"), ("main", "7", "--slice", "up", "--skip", "1"),
                     ("--diff", path, "--skip", "1")):
            error = run(sys.executable, "-B", "-m", "hive", path, *args, status=2,
                        env=dict(os.environ, PYTHONPATH=str(ROOT)))
            assert b"listing" in error
        # Three uses of one value must also honor the independent edge cap.
        repeated = src.slice("main", 12, limit=2)
        assert repeated["nodes"] == [[12, "select"], [4, "bool", False]]
        assert repeated["truncated"] and repeated["edges"] == [[4, 12, 0], [4, 12, 1]]
        assert src.rewire("main", 12, 2, 11).node("main", 12)["inputs"] == (4, 4, 11)
        up = src.slice("main", 7, limit=2)
        assert up["nodes"] == [[7, "call", "add_two"], [1, "int", 4]]
        assert up["edges"] == [[1, 7, 0], [1, 7, 1]] and not up["truncated"]
        assert src.slice("main", 7, "down")["edges"] == [[7, 8, 0]]
        down = src.slice("main", 7, "down", effects=True, limit=3)
        assert down["nodes"] == [[7, "call", "add_two"], [8, "print"], [10, "ret"]]
        assert down["edges"] == [[7, 8, 0], [7, 8, "e"], [8, 10, "e"]]
        assert not down["truncated"] and down == cli("--slice", "down", "--effects", "--limit", "3")
        truncated = cli("--slice", "up", "--effects", "--limit", "2")
        assert truncated["truncated"] and truncated["edges"] == up["edges"]
        assert [5, 7, "e"] in src.slice("main", 7, effects=True)["edges"]
        fails(ValueError, lambda: src.slice("main", 7, limit=0))
        fails(ValueError, lambda: src.slice("main", 7, "wrong"))
        fails(KeyError, lambda: src.slice("main", 99))

        # A nonexistent, self, forward, or branch-local target must be
        # rejected by the graph reader, even before the type check.
        for target in (99, 7, 9, 6):
            error = fails(ValueError, lambda: src.rewire("main", 7, 1, target))
            assert f"unavailable value {target}" in str(error), error
        error = fails(ValueError, lambda: src.rewire("main", 8, 0, 3))
        assert "explicit read" in str(error), error
        for slot, target in ((-1, 1), (2, 1), (False, 1), (1, True), (0, 0), (0, 1 << 32)):
            fails(ValueError, lambda: src.rewire("main", 7, slot, target))
        fails(ValueError, lambda: src.rewire("no_value", 1, 0, 1))
        fails(Rejected, lambda: src.rewire("main", 7, 1, 2))
        assert "diagnostics" in cli("--rewire", "1", "2", "--apply", status=1)
        assert "unavailable" in cli("--rewire", "1", "6", "--apply", status=1)["error"]
        assert path.read_bytes() == original

        old = {n["id"]: n for n in src.nodes("main")}
        start = old[7]["input_offsets"][1]
        assert original[start - 1:start + 1] == b"\1\1"
        assert old[8]["input_offsets"] == (old[8]["end"] - 1,)
        candidate = src.rewire("main", 7, 1, LONG_ID)
        expected = original[:start] + uint(LONG_ID) + original[start + 1:]
        assert bytes(candidate) == expected
        assert bytes(candidate.rewire("main", 7, 1, 1)) == original
        assert candidate.node("main", 7)["inputs"] == (1, LONG_ID)
        assert candidate.node("main", 8)["offset"] == old[8]["offset"] + 2
        assert [(n["id"], n.get("effect")) for n in candidate.nodes("main")] == [
            (n["id"], n.get("effect")) for n in old.values()]
        assert candidate.rewire("main", 8, 0, 1).node("main", 8)["effect"] == 7
        edit = ("--rewire", "1", str(LONG_ID))
        assert cli(*edit)["saved"] is None
        sibling = root / "sibling.hvb"
        assert cli(*edit, "-o", sibling)["saved"] == str(sibling)
        assert path.read_bytes() == original and sibling.read_bytes() == expected
        assert "error" in cli(*edit, "-o", sibling, status=1)
        assert cli(*edit, "--apply")["inputs"] == [1, LONG_ID]
        fails(RuntimeError, src.save)
        assert path.read_bytes() == expected
        execute(path, b"42\n")


if __name__ == "__main__":
    main()
