#!/usr/bin/env python3
"""Distinguish changed values from changed arithmetic in suspended graph calls."""
import base64
from copy import deepcopy
import json
import os
import subprocess
import sys

from probe_regression import ROOT, TIMEOUT, raises, with_sdk
from hive import Binary, Graph, LiveBuffer, capture_visits, compare_visits, module
from hive.arithmetic import changes, valid_observation
from hive.visits import validate_visits


def evidence():
    a, b, c, d = (key * 64 for key in "abcd")
    old = {1: (None, a), 2: (None, a), 3: (c, c), 4: (d, c)}
    current = [[1, "param", None, [], None, b], [2, "param", None, [], None, a],
               [3, "binary", "+", [1, 2], c, d], [4, "binary", "+", [3, 1], d, d]]
    assert valid_observation(current)
    assert not valid_observation(current + [current[0]])
    for bad in ([True, "param", None, [], None, b], [2, "binary", "&&", [1, 2], a, b],
                [1, "param", None, [], b, b], [3, "unary", "-", [1], c, 42]):
        assert not valid_observation([bad])
    # The shorter path wins when an operand is shared. The stable second
    # input is observed, and never becomes a changed operand.
    items, stop = changes(4, old, current, (c, d))
    assert not stop and items == [(dict(id=1, op="param", path=[1, 4], kind="value_changed"), (a, b))]
    assert changes(4, old, current, (a, d)) == ([], "value_mismatch")
    assert changes(4, old, current[:-1], (c, d)) == ([], "operand_unavailable")
    sparse = deepcopy(current)
    sparse[1][-1] = None
    assert changes(4, old, sparse, (c, d)) == (items, "operand_unavailable")


def malformed(ref):
    for key, value in (("numbers", ""), ("number_count", True), ("number_count", 262145),
                       ("arithmetic", ""), ("arithmetic", False)):
        bad = deepcopy(ref)
        bad["frames"][0][key] = value
        with raises(ValueError):
            validate_visits(bad)
    for update in ("duplicate", "order", "unknown", "producer", "missing", "unused"):
        bad = deepcopy(ref)
        nodes = bad["calculation_table"]
        row = bad["frames"][0]
        if update == "duplicate":
            data = base64.b64decode(row["numbers"])
            row["numbers"] = base64.b64encode(data[:32] + data[:32] + data[64:]).decode()
        elif update in ("order", "unknown"):
            data = base64.b64decode(row["arithmetic"])
            index = 2 if update == "order" else 0xffffffff
            row["arithmetic"] = base64.b64encode(index.to_bytes(4, "big") + data[4:]).decode()
        elif update == "producer":
            nodes[0][0][1] = "e" * 64
        elif update == "missing":
            nodes.pop()
        else:
            nodes[-1] = nodes[0]
        with raises(ValueError):
            validate_visits(bad)


def graph(sdk):
    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 1
    leaf.ret(total)
    calc = Graph("calc", ["n", "bias"])
    n, bias = calc.args
    two = calc(2)
    product = n * two
    result = product + bias
    calc.ret(calc.call("leaf", result))
    outer = Graph("outer", ["bias", "value"])
    shift = outer.args[1] + 3
    middle = outer.call("calc", shift, outer.args[0])
    outer.ret(middle)
    main = Graph()
    main.call("outer", 7, 13)
    value, delta = main(17777), main(99)
    second = main.call("outer", delta, value)
    main.ret(0)
    source = module("scene") + b"".join(map(bytes, (leaf, calc, outer, main)))
    with LiveBuffer("scene.hvb", {"scene.hvb": source}, sdk=sdk, profile="counts", stdout_limit=32,
                    probe_stream=True, probe_caller=True, caller_depth=3, probe_arithmetic=True) as live:
        first = live.wait(timeout=TIMEOUT)
        vm = live.vm
        src = live.source("scene.hvb")
        ref = capture_visits(vm, source="scene.hvb", probe=("leaf", total.id), frames=2)
        assert vm.run == 3 and ref["schema"] == "nil.visits.v4"
        assert ref["caller_paths"] == [[1, 2, 3], [1, 2, 4]]
        assert [len(nodes) for nodes in ref["calculation_table"]] == [5, 3, 0, 0]
        assert all(len(base64.b64decode(row["arithmetic"])) == 2 * 8 * 4 for row in ref["frames"])
        saved = json.dumps(ref, sort_keys=True)
        assert "17777" not in saved and "caller_numbers" not in saved
        ref = json.loads(saved)
        validate_visits(ref)
        malformed(ref)
        # Reject a structurally valid older mode before advancing a frame.
        v3 = deepcopy(ref)
        v3.update(schema="nil.visits.v3")
        del v3["calculation_table"]
        for row in v3["frames"]:
            for key in ("arithmetic", "numbers", "number_count"):
                del row[key]
        validate_visits(v3)
        with raises(ValueError):
            compare_visits(vm, v3)
        assert vm.run == 3

        def explain(function, edits, *, hit=2, count=2):
            live.push("scene.hvb", src.edit(function, edits), timeout=TIMEOUT)
            diff = compare_visits(vm, ref, max_differences=1)
            assert vm.run == 3 and diff["counts"] == [2, 2] and diff["difference_count"] == count
            row, = diff["differences"]
            assert (row["frame"], row["hit"], row["field"]) == (1, hit, "values")
            assert "actual" not in row and "28888" not in json.dumps(row)
            assert row["explanation"]["status"] == "traced", row
            origin, = row["explanation"]["origins"]
            return origin

        # A single input changes in the second invocation. Follow it through
        # two different arithmetic callers and their different argument slots.
        origin = explain("main", {value.id: 28888})
        operand, = origin["operands"]
        assert operand["path"] == [n.id, product.id, result.id]
        step, = operand["upstream"]
        assert step["caller"]["id"] == middle.id and step["argument"]["slot"] == 0
        upstream, = step["operands"]
        assert upstream["path"] == [2, shift.id]
        last, = upstream["upstream"]
        assert last["caller"]["id"] == second.id and last["argument"]["slot"] == 1
        assert last["argument"]["kind"] == "definition_changed"

        both = explain("main", {value.id: 28888, delta.id: 100})
        assert [item["id"] for item in both["operands"]] == [bias.id, n.id]
        # An edited literal or operator is itself the source. Do not continue
        # through that instruction and blame one of its unchanged inputs.
        literal = explain("calc", {two.id: 3}, hit=1, count=4)
        assert literal["operands"] == [dict(id=two.id, op="int", path=[two.id, product.id, result.id],
                                           kind="definition_changed")]
        operator = explain("calc", {product.id: Binary("+", n.id, two.id)}, hit=1, count=4)
        assert operator["operands"] == [dict(id=product.id, op="binary", operator="+",
                                            path=[product.id, result.id], kind="definition_changed")]
        root = explain("calc", {result.id: Binary("-", product.id, bias.id)}, hit=1, count=4)
        assert root["argument"]["kind"] == "definition_changed" and "operands" not in root

        # A compensating change inside the helper does not change the verdict.
        live.push("scene.hvb", src.edit("main", {value.id: 17778, delta.id: 97}), timeout=TIMEOUT)
        assert compare_visits(vm, ref)["matched"]
        live.restore(first["generation"], timeout=TIMEOUT)
        assert compare_visits(vm, ref)["matched"] and vm.run == 3 and vm.pid == first["pid"]
        assert json.dumps(ref, sort_keys=True) == saved


def opaque(sdk):
    # A suspended caller can still see a returned value. Its already
    # completed callee is not part of the live call chain.
    helper = Graph("helper", ["x"])
    helper.ret(helper.args[0] + 1)
    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 1
    leaf.ret(total)
    relay = Graph("relay", ["n"])
    returned = relay.call("helper", relay.args[0])
    relay.ret(relay.call("leaf", returned))
    main = Graph()
    value = main(71)
    main.call("relay", value)
    main.ret(0)
    scene = module("scene") + b"".join(map(bytes, (helper, leaf, relay, main)))
    for arithmetic in (False, True):
        with LiveBuffer("scene.hvb", {"scene.hvb": scene}, sdk=sdk, profile="counts", stdout_limit=32,
                        probe_stream=True, probe_caller=True, caller_depth=2, probe_arithmetic=arithmetic) as live:
            live.wait(timeout=TIMEOUT)
            ref = capture_visits(live.vm, source="scene.hvb", probe=("leaf", total.id), frames=1)
            live.push("scene.hvb", live.source("scene.hvb").edit("main", {value.id: 72}), timeout=TIMEOUT)
            change, = compare_visits(live.vm, ref)["differences"]
            trace = change["explanation"]
            origin, = trace["origins"]
            assert origin["argument"]["kind"] == "same_source" and origin["argument"]["op"] == "call"
            assert "operands" not in origin and "upstream" not in origin
            if arithmetic:
                assert trace["status"] == "partial" and origin["stop"] == "unsupported_operation", trace
            else:
                assert trace["status"] == "traced" and "stop" not in origin


def packaged(root, sdk):
    entry = root / "project"
    entry.mkdir()
    leaf = Graph("leaf", [("n", "f64")], result="f64")
    total = leaf.args[0] + 1.0
    leaf.ret(total)
    relay = Graph("relay", [("raw", "f64")], result="f64", public=True)
    negated = -relay.args[0]
    relay.ret(relay.call("leaf", negated))
    (entry / "maths.hvb").write_bytes(module("maths") + bytes(leaf) + bytes(relay))
    for host, source in (("loop.ny", """import maths
fn main() -> i32
    println(maths::relay(7.0))
    return 0
end fn
"""), ("main.matrix", """book main
read maths
main returns override integer begin paragraph
    say (maths::relay with raw being 7.0)
    give 0
end paragraph
""")):
        def run(*args, status=0):
            cmd = [sdk / "nilprofile", "--regress", host, "--all-visits", "--explain",
                   "--probe", "maths.hvb", "leaf", str(total.id), *args]
            proc = subprocess.run(cmd, cwd=entry, capture_output=True, timeout=TIMEOUT)
            assert proc.returncode == status and not (proc.stdout if status else proc.stderr), proc
            return json.loads(proc.stderr if status else proc.stdout)

        (entry / host).write_text(source)
        modes = ("--caller-depth", "2", "--arithmetic")
        path = root / (host + ".json")
        assert run(*modes, "--save", path)["visits"] == 1
        assert not path.stat().st_mode & 0o077 and os.fsencode(root) not in path.read_bytes()
        entry = entry.rename(root / ("moved " + host))
        assert run(*modes, "--against", path)["matched"]
        (entry / host).write_text(source.replace("7.0", "9.0"))
        changed = run(*modes, "--against", path, "--details", status=1)
        row, = [d for d in changed["differences"] if d["field"] == "values"]
        assert type(row["actual"]["1"]) is float and row["actual"]["1"] == -9.0, row
        trace = row["explanation"]
        assert trace["status"] == "traced", trace
        operand, = trace["origins"][0]["operands"]
        assert operand["path"] == [1, negated.id] and operand["upstream"][0]["caller"]["file"] == host
        (entry / host).unlink()
        assert "--arithmetic" in run("--arithmetic", status=2)["error"]
        assert "--arithmetic" in run("--caller-depth", "2", "--against", path, status=2)["error"]
        report = json.loads(path.read_bytes())
        report["frames"][0]["arithmetic"] = ""
        path.write_text(json.dumps(report))
        assert "arithmetic" in run(*modes, "--against", path, status=1)["error"]


def checks(root, sdk):
    evidence()
    graph(sdk)
    opaque(sdk)
    packaged(root, sdk)
    demo = ROOT / "hive/samples/host/forward.py"
    output = subprocess.check_output([sys.executable, "-B", demo, "--arithmetic"], cwd=root, timeout=TIMEOUT,
                                     env=dict(os.environ, NIL_SDK=str(sdk), PYTHONPATH=str(sdk / "hive.zip")))
    report = json.loads(output)
    assert report["visits"] == 15 and report["restored"]


if __name__ == "__main__":
    with_sdk(checks)
