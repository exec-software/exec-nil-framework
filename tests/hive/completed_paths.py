"""Exercise nested and sibling completed calls within one live caller."""
import json
import os
import subprocess
import sys

from probe_regression import ROOT, TIMEOUT, raises, with_sdk
from hive import Graph, LiveBuffer, capture_visits, compare_visits, module
from hive.visits import validate_visits


def graph():
    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 1
    leaf.ret(total)
    choose = Graph("choose", ["n"])
    n, = choose.args
    choose.branch(n > 0, lambda: choose.ret(n), lambda: choose.ret(-n))
    wrap = Graph("wrap", ["n"])
    wrap.ret(wrap.call("choose", wrap.args[0]))
    scale = Graph("scale", ["n"])
    scale.ret(scale.args[0] * 2)
    pair = Graph("pair", ["n"])
    first = pair.call("wrap", pair.args[0])
    shift = first + 3
    second = pair.call("scale", shift)
    result = second - 4
    pair.ret(result)
    relay = Graph("relay", ["x"])
    completed = relay.call("pair", relay.args[0])
    relay.ret(relay.call("leaf", completed))
    main = Graph()
    main.call("relay", 17)
    changed = main(17)
    site = main.call("relay", changed)
    main.ret(0)
    content = module("scene") + b"".join(map(bytes, (leaf, choose, wrap, scale, pair, relay, main)))
    return content, (total.id, changed.id, site.id, completed.id, first.id, shift.id, second.id, result.id)


def paths(sdk, depth):
    content, (total, changed, site, completed, first, shift, second, result) = graph()
    with LiveBuffer("scene.hvb", {"scene.hvb": content}, sdk=sdk, profile="counts", stdout_limit=32,
                    probe_stream=True, probe_caller=True, caller_depth=2, probe_arithmetic=True,
                    probe_returns=True, return_depth=depth) as live:
        start = live.wait(timeout=TIMEOUT)
        src = live.source("scene.hvb")
        vm = live.vm
        ref = capture_visits(vm, source="scene.hvb", probe=("leaf", total), frames=2)
        saved = json.dumps(ref, sort_keys=True)
        # Both activations start with the same numbers and share their plan.
        group, = ref["return_table"]
        parent, = group[1]
        assert parent["call"] == completed and [c["call"] for c in parent["children"]] == [first, second]
        # A corrupted argument must not impersonate a source edit. Both
        # the arithmetic plan and each sibling use the same local IDs.
        for key in (shift, 1):
            broken = json.loads(saved)
            scaled = broken["return_table"][0][1][0]["children"][1]
            scaled["inputs"][0] = [key, "c" * 64]
            with raises(ValueError):
                validate_visits(broken)
        for value in (23, -23):
            live.push("scene.hvb", src.edit("main", {changed: value}), timeout=TIMEOUT)
            report = compare_visits(vm, json.loads(saved))
            assert report["counts"] == [2, 2]
            assert [(d["frame"], d["hit"]) for d in report["differences"]] == [(1, 2), (2, 2)]
            why = report["differences"][0]["explanation"]
            origin, = why["origins"]
            # Descend into scale, then unwind to its argument. The earlier
            # sibling wrap is also at depth two and owns the call to choose.
            outer = origin["returned"]
            assert outer["site"]["function"] == "pair"
            scaled, = outer["operands"]
            assert scaled["path"] == [second, result] and scaled["returned"]["site"]["function"] == "scale"
            argument, = scaled["returned"]["operands"]
            assert argument["argument"]["after"] == shift
            wrapped, = argument["operands"]
            assert wrapped["path"] == [first, shift] and wrapped["returned"]["site"]["function"] == "wrap"
            child, = wrapped["returned"]["operands"]
            if depth == 2 or value < 0:
                assert why["status"] == "partial" and "returned" not in child
                assert child["stop"] == ("return_depth_limit" if depth == 2 else "return_changed")
            else:
                assert why["status"] == "traced" and child["returned"]["site"]["function"] == "choose"
                source, = child["returned"]["operands"]
                steps = source["upstream"]
                assert [(s["caller"]["function"], s["caller"]["id"]) for s in steps] == [
                    ("pair", first), ("relay", completed), ("main", site)]
                assert steps[-1]["argument"]["kind"] == "definition_changed"
        live.restore(start["generation"], timeout=TIMEOUT)
        assert compare_visits(vm, ref)["matched"] and vm.pid == start["pid"]
        assert json.dumps(ref, sort_keys=True) == saved


def check_paths(sdk):
    for depth in (2, 3):
        paths(sdk, depth)
    demo = ROOT / "hive/samples/host/forward.py"
    output = subprocess.check_output([sys.executable, "-B", demo, "--chain"], cwd=sdk, timeout=TIMEOUT,
                                     env=dict(os.environ, NIL_SDK=str(sdk), PYTHONPATH=str(sdk / "hive.zip")))
    report = json.loads(output)
    assert report["visits"] == 15 and report["restored"]


if __name__ == "__main__":
    with_sdk(lambda root, sdk: check_paths(sdk))
