#!/usr/bin/env python3
"""Explain one changed graph input using the direct caller recorded at that visit."""
import base64
from copy import deepcopy
import json
import os
import subprocess

from probe_regression import ROOT, TIMEOUT, raises, with_sdk
from hive import Graph, LiveBuffer, capture_visits, compare_visits, module
from hive.causes import Callers, _origins, topology
from hive.visits import validate_visits


def evidence():
    # Both arms are evaluated. A changed value in the inactive arm cannot
    # explain the selected result. If the guard changes, stop at the guard.
    event = dict(root=5, hit=1, caller={"file": "host.ny", "line": 6},
                 nodes=[[5, "ret"], [4, "select"], [1, "param"], [2, "param"], [3, "param"]],
                 edges=[[4, 5, 0], [1, 4, 0], [2, 4, 1], [3, 4, 2]],
                 values={"1": True, "2": 17, "3": 8, "4": 17})
    origins, partial = _origins(event, {"2", "3", "4"})
    assert not partial and origins == [dict(id=2, op="param", path=[2, 4, 5])]
    origins, partial = _origins(event, {"1", "2", "3", "4"})
    assert partial and origins == [dict(id=1, op="param", path=[1, 4, 5])]
    assert _origins(event, {"3"})[0] == []  # The selected result did not change.
    # A shared leaf in a diamond is reported once, using a shortest path.
    diamond = dict(event, nodes=[[5, "ret"], [4, "binary"], [3, "unary"], [2, "param"]],
                   edges=[[4, 5, 0], [2, 4, 0], [3, 4, 1], [2, 3, 0]])
    assert _origins(diamond, {"2", "3", "4"}) == ([dict(id=2, op="param", path=[2, 4, 5])], False)
    # Never attribute a rewire to another caller, or reuse a different topology.
    ref = dict(topology=topology(event), caller_table=[dict(site={"file": "host.ny", "line": 7}, inputs=[])])
    calls = Callers(ref)
    calls.start(dict(probe_count=1, callers="AAE="))
    calls.observe(event)
    changed = calls.explain(event, {"2", "4"})
    assert changed["status"] == "caller_changed" and "argument" not in changed["origins"][0]
    assert calls.explain(dict(event, caller=None), {"4"})["status"] == "caller_unavailable"
    assert calls.explain(diamond, {"4"}) == dict(status="graph_changed", caller=event["caller"], origins=[])


def malformed(reference):
    for encoded in ("", "/////w==", "AAIAAQ==", "AAEAAQ==", "AAEAAg=!", False):
        invalid = deepcopy(reference)
        for frame in invalid["frames"]:
            frame["callers"] = encoded
        with raises(ValueError):
            validate_visits(invalid)
    for item in (None, {"site": None, "inputs": []}, reference["caller_table"][0],
                 {"site": {"file": "/tmp/app.ny", "line": 1}, "inputs": []},
                 {"site": reference["caller_table"][1]["site"], "inputs": [[True, None]]}):
        invalid = deepcopy(reference)
        invalid["caller_table"][1] = item
        with raises(ValueError):
            validate_visits(invalid)


def graph(sdk):
    # Both call sites reach the same instruction with the same initial input.
    # Only the second call is rewired. The first call supplies all guest output.
    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 5
    leaf.ret(total)
    main = Graph()
    old, new = main(17777), main(28888)
    first = main.call("leaf", 17777)
    second = main.call("leaf", old)
    main.print(first)
    main.ret(0)
    files = {"site.hvb": module("site") + bytes(leaf) + bytes(main)}
    with LiveBuffer("site.hvb", files, sdk=sdk, profile="counts", stdout_limit=32,
                    probe_stream=True, probe_caller=True) as live:
        vm = live.vm
        initial = live.wait(timeout=TIMEOUT)
        src = live.source("site.hvb")
        ref = capture_visits(vm, source="site.hvb", probe=("leaf", total.id), frames=2)
        assert vm.run == 3 and ref["schema"] == "nil.visits.v2"
        assert [r["site"] for r in ref["caller_table"]] == [
            dict(file="site.hvb", function="main", id=call.id) for call in (first, second)]
        for row in ref["frames"]:
            callers = base64.b64decode(row["callers"], validate=True)
            assert row["probe_count"] == 2 and len(callers) == 4 and callers[:2] != callers[2:]
        saved = json.dumps(ref, sort_keys=True)
        ref = json.loads(saved)
        malformed(ref)
        edit = src.rewire("main", second.id, 0, new.id)
        changed = live.push("site.hvb", edit, timeout=TIMEOUT)
        assert initial["stdout"] == changed["stdout"] == b"17782\n"
        result = compare_visits(vm, ref, max_differences=1)
        assert vm.run == 3 and result["counts"] == [2, 2] and not result["matched"]
        assert result["difference_count"] == 2 and result["omitted_differences"] == 1
        row, = result["differences"]
        assert (row["frame"], row["hit"], row["locals"]) == (1, 2, ["1"])
        why = row["explanation"]
        assert why["status"] == "traced"
        assert why["caller"] == dict(file="site.hvb", function="main", id=second.id)
        origin, = why["origins"]
        assert (origin["id"], origin["op"], origin["path"]) == (1, "param", [1, total.id])
        assert origin["argument"] == dict(kind="rewired", slot=0, before=old.id, after=new.id, op="int")
        assert "actual" not in row and all(str(n) not in json.dumps(result) for n in (17777, 28888))
        assert vm.probe is None and vm.probes == ()

        # Keep the original argument edge but change the producer's definition.
        # The other call still observes 17777 from a different literal node.
        live.push("site.hvb", src.edit("main", {old.id: 33333}), timeout=TIMEOUT)
        changed = compare_visits(vm, ref, details=True)
        assert vm.run == 3 and changed["difference_count"] == 2
        for index, difference in enumerate(changed["differences"], 1):
            assert (difference["frame"], difference["hit"], difference["actual"]) == (index, 2, {"1": 33333})
            origin, = difference["explanation"]["origins"]
            assert origin["argument"] == dict(kind="definition_changed", slot=0,
                                               before=old.id, after=old.id, op="int")
        live.restore(initial["generation"], timeout=TIMEOUT)
        restored = compare_visits(vm, ref)
        assert vm.run == 3 and vm.pid == initial["pid"] and restored["generation"] == 4
        assert restored["matched"] and not restored["differences"]
        assert json.dumps(ref, sort_keys=True) == saved


def packaged(root, sdk):
    def run(*options, status=0):
        cmd = [sdk / "nilprofile", "--regress", "loop.ny", "--state", "total", "--frames", "3", *options]
        proc = subprocess.run(cmd, cwd=app, env=dict(os.environ, NIL_SDK=str(root / "elsewhere")),
                              capture_output=True, timeout=TIMEOUT)
        assert proc.returncode == status and not (proc.stdout if status else proc.stderr), proc
        return json.loads(proc.stderr if status else proc.stdout)

    app = root / "original"
    app.mkdir()
    for name in ("loop.ny", "accumulator.hvb"):
        (app / name).write_bytes((ROOT / "hive/samples/host" / name).read_bytes())
    probe = ("--probe", "accumulator.hvb", "advance", "6")
    args = ("--all-visits", "--explain", *probe)
    path = root / "explained.json"
    summary = run(*args, "--save", path)
    assert summary["visits"] == 15 and "caller_table" not in summary and "callers" not in summary
    assert not path.stat().st_mode & 0o077 and os.fsencode(root) not in path.read_bytes()
    saved = json.loads(path.read_bytes())
    assert saved["schema"] == "nil.visits.v2" and len(saved["caller_table"]) == 1
    assert all(len(base64.b64decode(row["callers"], validate=True)) == 10 for row in saved["frames"])
    app = app.rename(root / "moved project")
    assert run(*args, "--against", path)["matched"]

    entry = app / "loop.ny"
    entry.write_bytes(entry.read_bytes().replace(b"then 7", b"then 9"))
    result = run(*args, "--against", path, status=1)
    assert not result["matched"] and result["difference_count"] == 1
    row, = result["differences"]
    assert (row["frame"], row["hit"], row["locals"]) == (2, 3, ["1", "5"])
    assert row["explanation"] == dict(status="traced", caller=dict(file="loop.ny", line=9),
                                      origins=[dict(id=1, op="param", path=[1, 5, 6])])
    assert "actual" not in row
    detail = run(*args, "--against", path, "--details", status=1)["differences"][0]
    assert detail["actual"] == {"1": 33, "5": 35} and detail["explanation"] == row["explanation"]

    # Reject incompatible requests and reference versions before opening the guest.
    plain = root / "plain.json"
    run("--all-visits", *probe, "--save", plain)
    entry.unlink()
    saved["frames"][0]["callers"] = ""
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert "caller" in run(*args, "--against", path, status=1)["error"]
    saved["frames"][0]["callers"] = saved["frames"][1]["callers"]
    path.write_text(json.dumps(saved), encoding="utf-8")
    for bad in (("--explain", *probe), ("--all-visits", "--explain", "--line", "loop.ny:9"),
                ("--all-visits", *probe, "--against", path), (*args, "--against", plain)):
        assert run(*bad, status=2)["error"]


def checks(root, sdk):
    evidence()
    graph(sdk)
    packaged(root, sdk)


if __name__ == "__main__":
    with_sdk(checks)
