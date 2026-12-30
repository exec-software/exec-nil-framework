#!/usr/bin/env python3
"""Compare two immutable Hivemind graphs by operation identity, independent of offsets."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import Binary, Graph, Source, kernel, module, show
from hive.graph import OP, instruction, uint
from hive.hvb import field, node
from hive.samples.generate import multiply


def fails(kind, operation):
    try:
        operation()
    except kind:
        return
    raise AssertionError(f"expected {kind}")


def single(diff, function, key):
    assert diff["changed"] and not diff["outside_graph"] and not diff["truncated"], diff
    assert diff["total"] == len(diff["changes"]) == 1, diff
    change, = diff["changes"]
    assert (change["function"], change["id"]) == (function, key), change
    return change["before"], change["after"]


def nested_text(start):
    # The first text node is in a choice inside another choice. Growing it
    # shifts both enclosing region ends, the sibling arms and the final print.
    g = Graph()
    old = b"copper"
    word = g.choose(True, lambda: g.choose(False, lambda: old, lambda: b"jackal"),
                    lambda: b"osprey")
    g.print(word)
    g.ret(0)
    source = start(bytes(g))
    for replacement in (b"indigo", b"marsh\0\xff" + b"reed" * 48):
        candidate = source.edit("main", {3: replacement})
        assert source.same_except(candidate, "main")
        assert not source.same_except(candidate)
        report = source.diff(candidate)
        before, after = single(report, "main", 3)
        for node, data in ((before, old), (after, replacement)):
            assert node["op"] == "text" and node["bytes"] == len(data)
            encoded = json.dumps(report)
            assert data[:5].decode("ascii") not in encoded
            assert hashlib.sha256(data).hexdigest() not in encoded
            assert not {"value", "text", "payload", "hash", "digest"} & node.keys()
        if len(replacement) == len(old):
            assert len(bytes(source)) == len(bytes(candidate))
            assert report["changes"][0]["payload_changed"]
        else:
            assert candidate.node("main", 12)["offset"] > source.node("main", 12)["offset"]
    assert source.path.read_bytes() == bytes(source) == bytes(g)


def edges(start):
    source = start(multiply())
    # Only the consumer changes. A producer's derived list of users is not an edit.
    before, after = single(source.diff(source.rewire("main", 3, 1, 1)), "main", 3)
    assert tuple(before["inputs"]) == (1, 2) and tuple(after["inputs"]) == (1, 1)
    before, after = single(source.diff(source.edit("main", {3: Binary("+", 1, 2)})), "main", 3)
    assert (before["operator"], after["operator"]) == ("*", "+")

    def tap(x):
        show(x)
        return x + 1

    # A splice preserves the old IDs but inserts 7..9 ahead of 3 in wire order.
    # The next print keeps its data input and gains an effect predecessor.
    candidate = source.splice("main", 3, 1, tap)
    forward = source.diff(candidate)
    changes = {item["id"]: item for item in forward["changes"]}
    assert forward["total"] == 5 and set(changes) == {3, 4, 7, 8, 9}, forward
    assert not forward["outside_graph"] and not forward["reordered"]
    assert all(changes[k]["before"] is None for k in (7, 8, 9))
    assert tuple(changes[3]["after"]["inputs"]) == (1, 9)
    assert changes[4]["before"]["effect"] == 0 and changes[4]["after"]["effect"] == 7
    reverse = candidate.diff(source)
    assert reverse["total"] == 5
    for item in reverse["changes"]:
        opposite = changes[item["id"]]
        assert (item["before"], item["after"]) == (opposite["after"], opposite["before"])


def named_calls(start):
    def document(target):
        g = Graph()
        result = g.call(target, amount=7)
        g.ret(result)
        return start(bytes(g))

    before, after = single(document("scale").diff(document("shift")), "main", 2)
    assert before["op"] == after["op"] == "apply"
    assert (before["target"], after["target"]) == ("scale", "shift")


def regions(start):
    # Keep every ID and instruction byte constant. Moving a literal across
    # arms changes its region, while swapping two siblings changes only order.
    def literal(key):
        return instruction("g_int", key, uint(2 * key))

    def graph(left, right, first, second):
        body = node(OP["graph"], b"\x01", instruction("g_bool", 1, b"\x01"),
                    instruction("g_branch", 4, b"\x00\x01",
                                node(OP["g_region"], literal(left)),
                                node(OP["g_region"], literal(right))),
                    literal(first), literal(second), instruction("g_ret", 7, b"\x04\x05"))
        return start(node(OP["function_decl"], field("main"), field("i32"), body))

    source = graph(2, 3, 5, 6)
    swapped = source.diff(graph(3, 2, 5, 6))
    assert swapped["changed"] and not swapped["reordered"] and not swapped["outside_graph"]
    assert swapped["total"] == 2
    assert {item["id"]: (tuple(item["before"]["region"]), tuple(item["after"]["region"]))
            for item in swapped["changes"]} == {2: ((4, 0), (4, 1)), 3: ((4, 1), (4, 0))}
    moved = source.diff(graph(2, 3, 6, 5))
    assert moved["changed"] and moved["reordered"] and not moved["outside_graph"]
    assert moved["total"] == 0 and moved["changes"] == []


def bounds(start):
    g = Graph()
    for i in range(40):
        g(i)
    g.ret(0)
    source = start(bytes(g))
    candidate = source.edit("main", {i: i + 1000 for i in range(1, 41)})
    all_changes = source.diff(candidate, limit=40)
    assert not all_changes["truncated"] and len(all_changes["changes"]) == 40
    for report, count in ((source.diff(candidate), 32), (source.diff(candidate, limit=2), 2)):
        assert report["total"] == 40 and report["truncated"]
        assert report["changes"] == all_changes["changes"][:count]
    for limit in (True, 0, -1, 1.5):
        fails(ValueError, lambda: source.diff(candidate, limit=limit))


def declarations(start):
    # Each function has its own ID space. Reuse one file path to verify that
    # comparison uses the captured bytes, even after the file has changed.
    def helper(name, arg, increment):
        return kernel(name, [arg], lambda x: x + increment)

    def document(header="coast", parameter="p", amount=7):
        return module(header) + helper("west", "x", 5) + helper("east", parameter, amount)

    source = start(document())
    assert source.same_except(start(document()))
    east = start(document(amount=19000))
    assert source.same_except(east, "east")
    assert not source.same_except(east, "west")
    both = start(module("coast") + helper("west", "x", 700) + helper("east", "p", 999))
    assert source.same_except(both, "east", "west")
    assert not source.same_except(both, "east")
    assert not source.same_except(both, "west")
    reordered = start(module("coast") + helper("east", "p", 7) + helper("west", "x", 5))
    assert not source.same_except(reordered, "west", "east")
    fails(KeyError, lambda: source.same_except(east, "missing"))
    fails(TypeError, lambda: source.same_except(bytes(east), "east"))
    same = source.diff(start(document()))
    assert not same["changed"] and not same["outside_graph"] and not same["truncated"]
    assert same["total"] == 0 and same["changes"] == []
    before, after = single(source.diff(start(document(amount=19))), "east", 2)
    assert (before["value"], after["value"]) == (7, 19)
    for data in (document(header="new_coast"), document(parameter="distance")):
        assert not source.same_except(start(data), "east", "west")
        result = source.diff(start(data))
        assert result["changed"] and result["outside_graph"]
        assert result["total"] == 0 and result["changes"] == []
    ambiguous = start(document() + helper("east", "z", 1))
    fails(KeyError, lambda: source.same_except(ambiguous, "east"))
    fails(KeyError, lambda: ambiguous.same_except(source, "east"))
    fails((KeyError, ValueError), lambda: source.diff(ambiguous))
    fails((KeyError, ValueError), lambda: ambiguous.diff(source))


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    tools = dict(compiler=args.compiler.resolve(strict=True), assembler=args.assembler.resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix="hive diff ") as folder:
        path = Path(folder) / "snapshot.hvb"

        def start(data):
            path.write_bytes(data)
            return Source(path, **tools)

        for check in (nested_text, edges, named_calls, regions, bounds, declarations):
            check(start)


if __name__ == "__main__":
    main()
