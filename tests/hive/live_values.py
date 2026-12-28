#!/usr/bin/env python3
"""Probe real graph buffers and record/array shapes without inspecting raw addresses."""

import argparse
from pathlib import Path
import tempfile

from live import Graph, replace, running


def buffers(first):
    g = Graph()
    # A plain scalar matching the first VM allocation token stays a number.
    owner = g.owned("i32", 6)
    owner[0] = first
    owner[3] = -4
    moved = g.move(owner)
    octets = g.owned("u8", 3)
    octets[1] = g(255).cast("u8")
    words = g.owned("i64", 1)
    words[0] = g(5_000_000_000)
    array = g.array(11, 22, 33, 44, 55)
    raw = g.alloc("i32", 1)
    g.free(raw)
    scalar = g(0x400000000)
    g.print(scalar)
    g.print(moved[0])
    g.print(octets[1])
    g.print(words[0])
    selected = g.load(array, 1)
    g.print(selected)
    g.ret(0)
    return bytes(g), selected.id, (owner, moved, octets, words, array, raw, scalar)


PAGE = """struct Point
    x: i32
    y: i32
end struct

struct Pair
    left: Point
    right: Point
end struct

struct Container
    pair: Pair
end struct

enum State
    Loaded(i32)
    Empty
end enum

fn main() -> i32
    let a = Point { x: 3, y: 4 }
    let b = Point { x: 5, y: 6 }
    let pair = Pair { left: a, right: b }
    let deep = Container { pair: pair }
    let points = [a, b]
    let state = State.Loaded(42)
    let boxed: anything = 7
    let words = ["a", "b", "c", "d", "e"]
    let raw: ptr<i32> = allocate<i32>(2)
    println(deep.pair.left.x)
    deallocate(raw)
    return 0
end fn
"""

CYCLE = """struct Node
    value: i32
    children: array<Node>
end struct

fn main() -> i32
    let mut kids: array<Node> = []
    let node = Node { value: 9, children: kids }
    kids.push(node)
    println(node.value)
    return 0
end fn
"""


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=lambda p: Path(p).resolve())
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live preview ") as folder:
        root = Path(folder)
        path = root / "buffers.hvb"
        data, key, names = buffers(42)
        replace(path, data)
        with running(root, args, path, "--probe", "main", str(key), "--effects", "--limit", "100") as (wait, log):
            for generation, first in ((1, 42), (2, 73)):
                if generation == 2:
                    replace(path, buffers(first)[0])
                event = wait("probe", generation)
                values = event["values"]
                old, moved, octets, words, array, raw, scalar = [values[str(v.id)] for v in names]
                assert old == {"kind": "owned", "unavailable": True}, event
                assert moved == {"kind": "owned", "element_type": "i32", "length": 6,
                                 "items": [first, 0, 0, -4], "truncated": True}, event
                assert octets == {"kind": "owned", "element_type": "u8", "length": 3,
                                  "items": [0, 255, 0]}, event
                assert words == {"kind": "owned", "element_type": "i64", "length": 1,
                                 "items": [5_000_000_000]}, event
                assert array == {"kind": "array", "element_type": "i32", "length": 5,
                                 "items": [11, 22, 33, 44], "truncated": True}, event
                assert raw == "<pointer>" and scalar == 0x400000000, event
                wait("waiting", generation)
                assert log.read_text().splitlines()[-5:] == [str(scalar), str(first), "255", "5000000000", "22"]

        path = root / "shapes.ny"
        replace(path, PAGE)
        line = PAGE[:PAGE.index("println(")].count("\n") + 1
        with running(root, args, path, "--line", str(line)) as (wait, log):
            event = wait("probe", 1)
            values = event["locals"]
            assert values["a"] == {"kind": "struct", "type": "Point", "length": 2,
                                   "fields": {"x": 3, "y": 4}}, event
            assert values["points"]["items"] == [values["a"], values["b"]], event
            assert values["pair"]["fields"] == {"left": values["a"], "right": values["b"]}, event
            leaf = values["deep"]["fields"]["pair"]["fields"]["left"]
            assert leaf["truncated"] and leaf["fields"] == {}, event
            assert values["state"]["variant"].endswith("Loaded") and values["state"]["length"] == 1, event
            assert values["boxed"] == {"kind": "anything", "type": "i32"}, event
            assert values["words"]["items"] == ["a", "b", "c", "d"] and values["words"]["truncated"], event
            assert values["raw"] == "<pointer>", event
            wait("waiting", 1)
            assert log.read_text() == "3\n"

        # A real back-edge through an array must terminate at the depth cap.
        path = root / "cycle.ny"
        replace(path, CYCLE)
        line = CYCLE[:CYCLE.index("println(")].count("\n") + 1
        with running(root, args, path, "--line", str(line)) as (wait, log):
            event = wait("probe", 1)
            child = event["locals"]["node"]["fields"]["children"]["items"][0]
            assert child["truncated"] and child["fields"] == {}, event
            wait("waiting", 1)
            assert log.read_text() == "9\n"

        # Binary text is never interpreted as an address or invalid JSON.
        path = root / "binary.hvb"
        g = Graph()
        zeroed = g.owned("i32", 1)
        data = g.array(b"\xff", b"abc", b"x" * 255, b"\0")
        selected = data[1]
        g.print(selected)
        g.ret(0)
        replace(path, bytes(g))
        with running(root, args, path, "--probe", "main", str(selected.id), "--effects",
                     "--limit", "32") as (wait, log):
            event = wait("probe", 1)
            values = event["values"]
            assert values[str(data.id)]["items"] == ["<1 bytes>", "abc", "<255 bytes>", "\0"], event
            assert values[str(zeroed.id)]["length"] == 1 and values[str(zeroed.id)]["items"] == [0], event
            wait("waiting", 1)
            assert log.read_text() == "abc\n"

        path = root / "budget.ny"
        statements = [f"    let row{i} = [1, 2, 3, 4]" for i in range(40)]
        replace(path, "\n".join(["fn main() -> i32", *statements,
                                 "    println(1)", "    return 0", "end fn", ""]))
        with running(root, args, path, "--line", str(len(statements) + 2)) as (wait, log):
            rows = wait("probe", 1)["locals"].values()
            assert len(rows) == 40 and sum(len(r["items"]) for r in rows) == 96
            assert all(r["length"] == 4 and bool(r.get("truncated")) == (not r["items"]) for r in rows)
            wait("waiting", 1)
            assert log.read_text() == "1\n"


if __name__ == "__main__":
    main()
