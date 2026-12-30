#!/usr/bin/env python3
"""Follow an unchanged parameter through the observed callers of one graph visit."""
from copy import deepcopy
import json
import os
import subprocess
import sys

from probe_regression import ROOT, TIMEOUT, raises, with_sdk
from hive import Graph, LiveBuffer, capture_visits, compare_visits, module
from hive.causes import Callers, topology
from hive.visits import validate_visits


def evidence():
    site = dict(file="wrap.hvb", function="forward", id=6)
    host = dict(file="app.ny", line=7)
    event = dict(root=3, hit=1, caller=site, nodes=[[3, "ret"], [1, "param"]],
                 edges=[[1, 3, 0]], values={"1": 18}, _caller_inputs=[[1, None, "param", None]])

    def explain(old, new, depth=3, **updates):
        ref = dict(topology=topology(event), caller_table=[dict(site=site, inputs=[[1, None]]),
                                                          dict(site=host, inputs=[])], caller_paths=[old])
        calls = Callers(ref, depth)
        calls.start(dict(probe_count=1, callers="AAE="))
        current = dict(event, ancestors=new, **updates)
        calls.observe(current)
        return calls.explain(current, {"1"})

    # The same call site can be observed in more than one activation.
    result = explain([1, 1, 2], [site, host])
    assert result["status"] == "traced"
    origin, = result["origins"]
    assert origin["upstream"] == [dict(caller=site, argument=origin["argument"]), dict(caller=host)]
    for old, new, depth, reason in (([1, 1, 2], [site], 3, "caller_unavailable"),
                                    ([1, 1], [site, host], 3, "caller_unavailable"),
                                    ([1, 1, 2], [site, dict(host, line=9)], 3, "caller_changed"),
                                    ([1, 1], [site], 2, "depth_limit")):
        result = explain(old, new, depth)
        origin, = result["origins"]
        assert result["status"] == "partial" and origin["stop"] == reason
        assert origin["upstream"] == [dict(caller=site, argument=origin["argument"])]
    # Stop at the rewire itself even if the new source is also a parameter.
    result = explain([1, 2], [host], _caller_inputs=[[2, None, "param", None]])
    origin, = result["origins"]
    assert result["status"] == "traced" and origin["argument"]["kind"] == "rewired"
    assert "upstream" not in origin
    # A computed value must never be followed into an outer argument by ID.
    result = explain([1, 2], [host], _caller_inputs=[[1, "f" * 64, "binary", "+"]])
    origin, = result["origins"]
    assert origin["argument"]["kind"] == "definition_changed" and "upstream" not in origin

    # Matching caller identity cannot establish a slot across an arity change.
    outer = dict(file="wrap.hvb", function="second", id=8)
    ref = dict(topology=topology(event), caller_paths=[[1, 2]],
               caller_table=[dict(site=site, inputs=[[1, None]]), dict(site=outer, inputs=[[1, None]])])
    calls = Callers(ref, 2)
    calls.start(dict(probe_count=1, callers="AAE="))
    changed = dict(event, ancestors=[outer], _ancestor_inputs={"0": [[1, None, "param", None],
                                                                      [2, None, "param", None]]})
    calls.observe(changed)
    result = calls.explain(changed, {"1"})
    origin, = result["origins"]
    assert result["status"] == "partial" and origin["stop"] == "argument_unavailable"
    assert origin["upstream"] == [dict(caller=outer)]


def malformed(ref):
    for changes in (dict(caller_depth=9), dict(caller_depth=True), dict(caller_depth=1),
                    dict(caller_paths=None), dict(caller_paths=[[1, 2, 3], [1, 2, 3]]),
                    dict(caller_paths=[[1, 2, 3], [1, 2, 5]]),
                    dict(caller_paths=[[1, 3, 2], [1, 2, 4]]),
                    dict(caller_paths=[[True, 2, 3], [1, 2, 4]]),
                    dict(caller_paths=[[1, 2, 3], [1, 2, 0]]),
                    dict(caller_paths=[[1, 2, 3], [1, 2, 4, 4]]),
                    dict(caller_paths=[[1, 2, 3], []]),
                    dict(caller_paths=[[1, 2, 3], [1, 2, 4], [1]])):
        with raises(ValueError):
            validate_visits(dict(ref, **changes))
    for encoded in ("AAEAAw==", "AAIAAQ==", "AAEAAQ=="):
        invalid = deepcopy(ref)
        for row in invalid["frames"]:
            row["callers"] = encoded
        with raises(ValueError):
            validate_visits(invalid)


def graph(sdk):
    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 5
    leaf.ret(total)
    relay = Graph("relay", ["a", "b"])
    direct = relay.call("leaf", relay.args[1])
    relay.ret(direct)
    bridge = Graph("bridge", ["left", "right"])
    middle = bridge.call("relay", bridge.args[1], bridge.args[0])
    bridge.ret(middle)
    main = Graph()
    old, new = main(17777), main(28888)
    first = main.call("bridge", old, 111)
    second = main.call("bridge", old, 222)
    main.print(first)
    main.ret(0)
    source = module("site") + b"".join(map(bytes, (leaf, relay, bridge, main)))
    with LiveBuffer("site.hvb", {"site.hvb": source}, sdk=sdk, profile="counts", stdout_limit=32,
                    probe_stream=True, probe_caller=True, caller_depth=3) as live:
        vm = live.vm
        initial = live.wait(timeout=TIMEOUT)
        src = live.source("site.hvb")
        ref = capture_visits(vm, source="site.hvb", probe=("leaf", total.id), frames=2)
        assert ref["schema"] == "nil.visits.v3" and ref["caller_depth"] == 3
        assert ref["caller_paths"] == [[1, 2, 3], [1, 2, 4]]
        assert all(row["callers"] == "AAEAAg==" for row in ref["frames"])
        assert [item["site"]["id"] for item in ref["caller_table"]] == [
            direct.id, middle.id, first.id, second.id]
        saved = json.dumps(ref, sort_keys=True)
        ref = json.loads(saved)
        malformed(ref)
        with raises(ValueError):
            compare_visits(vm, dict(ref, caller_depth=4))
        assert vm.run == 3
        live.push("site.hvb", src.rewire("main", second.id, 0, new.id), timeout=TIMEOUT)
        result = compare_visits(vm, ref, max_differences=1)
        assert result["difference_count"] == 2 and result["omitted_differences"] == 1 and vm.run == 3
        row, = result["differences"]
        assert (row["frame"], row["hit"], row["locals"]) == (1, 2, ["1"])
        assert "actual" not in row and all(str(n) not in json.dumps(result) for n in (17777, 28888))
        why = row["explanation"]
        assert why["status"] == "traced" and why["caller"] == ref["caller_table"][0]["site"]
        origin, = why["origins"]
        assert origin["argument"] == dict(slot=0, kind="same_source", before=2, after=2, op="param")
        assert origin["upstream"] == [
            dict(caller=ref["caller_table"][1]["site"],
                 argument=dict(slot=1, kind="same_source", before=1, after=1, op="param")),
            dict(caller=ref["caller_table"][3]["site"],
                 argument=dict(slot=0, kind="rewired", before=old.id, after=new.id, op="int"))]
        # A literal edit retains its ID and the forwarded argument order.
        live.push("site.hvb", src.edit("main", {old.id: 33333}), timeout=TIMEOUT)
        edited = compare_visits(vm, ref, details=True)
        changes = [d for d in edited["differences"] if d["field"] == "values"]
        assert len(changes) == 4 and vm.run == 3
        for row in changes:
            step = row["explanation"]["origins"][0]["upstream"][-1]
            assert step["argument"]["kind"] == "definition_changed" and row["actual"] == {"1": 33333}
            assert step["caller"]["id"] == (first.id if row["hit"] == 1 else second.id)
        live.restore(initial["generation"], timeout=TIMEOUT)
        assert compare_visits(vm, ref)["matched"] and vm.run == 3 and vm.pid == initial["pid"]
        assert json.dumps(ref, sort_keys=True) == saved


def packaged(root, sdk):
    leaf = Graph("leaf", [("n", "i64")], result="i64")
    total = leaf.args[0] + 5
    leaf.ret(total)
    relay = Graph("relay", [("raw", "i64")], result="i64", public=True)
    relay.ret(relay.call("leaf", relay.args[0]))
    for entry, source in (("main.ny", """import forward
fn main() -> i32
    println(forward::relay(17777))
    return 0
end fn
"""), ("main.matrix", """book main
read forward
main returns override integer begin paragraph
    say (forward::relay with raw being 17777)
    give 0
end paragraph
""")):
        def run(*options, status=0):
            cmd = [sdk / "nilprofile", "--regress", entry, "--probe", "forward.hvb", "leaf", str(total.id),
                   "--all-visits", *options]
            proc = subprocess.run(cmd, cwd=app, env=dict(os.environ, NIL_SDK=str(root / "elsewhere")),
                                  capture_output=True, timeout=TIMEOUT)
            assert proc.returncode == status and not (proc.stdout if status else proc.stderr), proc
            return json.loads(proc.stderr if status else proc.stdout)

        app = root / "original"
        app.mkdir()
        (app / entry).write_text(source)
        (app / "forward.hvb").write_bytes(module("forward") + bytes(leaf) + bytes(relay))
        path = root / (entry + ".json")
        args = ("--explain", "--caller-depth", "8")
        assert run(*args, "--save", path)["visits"] == 1
        assert not path.stat().st_mode & 0o077 and os.fsencode(root) not in path.read_bytes()
        app = app.rename(root / ("moved " + entry))
        assert run(*args, "--against", path)["matched"]
        (app / entry).write_text(source.replace("17777", "28888"))
        result = run(*args, "--against", path, status=1)
        row, = [d for d in result["differences"] if d["field"] == "values"]
        why = row["explanation"]
        assert why["status"] == "traced" and why["caller"]["function"] == "relay", why
        line = source[:source.index("17777")].count("\n") + 1
        assert why["origins"][0]["upstream"] == [dict(caller=dict(file=entry, line=line))]
        (app / entry).unlink()
        for bad in (("--explain",), ("--caller-depth", "3"), ("--explain", "--caller-depth", "2"),
                    ("--explain", "--caller-depth", "0"), ("--explain", "--caller-depth", "9")):
            assert "caller-depth" in run(*bad, "--against", path, status=2)["error"]
        ref = json.loads(path.read_bytes())
        ref["caller_paths"][0][0] = 0
        path.write_text(json.dumps(ref))
        assert "caller path" in run(*args, "--against", path, status=1)["error"]


def checks(root, sdk):
    evidence()
    graph(sdk)
    packaged(root, sdk)
    demo = ROOT / "hive/samples/host/forward.py"
    output = subprocess.check_output([sys.executable, "-B", demo], cwd=root, timeout=TIMEOUT,
                                     env=dict(os.environ, NIL_SDK=str(sdk), PYTHONPATH=str(sdk / "hive.zip")))
    report = json.loads(output)
    assert report["visits"] == 15 and report["restored"] and report["change"]["hit"] == 3


if __name__ == "__main__":
    with_sdk(checks)
