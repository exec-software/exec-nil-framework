#!/usr/bin/env python3
"""Prove which completed graph call fed a live numeric argument."""
import base64
from copy import deepcopy
import json
import os
import struct
import subprocess
import sys

from probe_regression import ROOT, TIMEOUT, raises, with_sdk
from hive import Binary, Graph, LiveBuffer, capture_visits, compare_visits, link, module
from hive import arithmetic, returns
from hive.visits import validate_visits


def widths():
    # V5 promotes all earlier indices in the frame on the first wide index.
    recorder = arithmetic.Recording(returns.Groups())
    recorder.start()
    recorder._numbers([[None], ["0" * 64], ["1" * 64]])
    assert recorder.codes == struct.pack("!HHH", 0, 1, 2)
    recorder._numbers([[f"{i:064x}"] for i in range(2, 65535)])
    assert len(recorder.index) == 65535
    row = {}
    recorder.finish(row)
    arithmetic.validate_frame([65536], row, b"\0\0")
    recorder._numbers([["f" * 64], ["0" * 64]])
    recorder.finish(row)
    assert len(recorder.index) == 65536
    assert recorder.codes[:12] == struct.pack("!III", 0, 1, 2)
    assert recorder.codes[-12:] == struct.pack("!III", 65535, 65536, 1)
    arithmetic.validate_frame([65538], row, b"\0\0")
    recorder.start()
    recorder._numbers([["e" * 64]])
    assert recorder.codes == b"\0\1"


def malformed(reference):
    for field in ("missing", "count", "owner", "unknown", "duplicate", "column", "site", "unused",
                  "root", "unrelated", "nodes", "producer", "order", "extra"):
        ref = deepcopy(reference)
        row = ref["frames"][0]
        spec = ref["return_table"][0]
        item = spec[1][0]
        if field == "missing":
            del ref["return_table"]
        elif field == "count":
            row["returns"] = ""
        elif field == "owner":
            spec[0] += 1
        elif field == "unknown":
            row["returns"] = base64.b64encode(b"\xff\xff" * 4).decode()
        elif field == "duplicate":
            ref["return_table"].append(deepcopy(spec))
        elif field == "column":
            row["arithmetic"] = ""
        elif field == "site":
            item["site"]["file"] = "/not/relative.hvb"
        elif field == "unused":
            new = deepcopy(spec)
            new[1][0]["site"]["id"] += 10
            ref["return_table"].append(new)
        elif field == "root":
            item["root"] = True
        elif field == "unrelated":
            item["call"] = 999999
        elif field == "nodes":
            item["nodes"].append(item["nodes"][0])
        elif field == "producer":
            item["inputs"][0][1] = "?"
        elif field == "order":
            spec[1].reverse()
        else:
            item["numbers"] = {"x": 12}
        with raises(ValueError):
            validate_visits(ref)


def scene(sdk):
    leaf = Graph("leaf", ["row", "column"])
    total = leaf.args[0] + leaf.args[1]
    leaf.ret(total)
    helper = Graph("adjust", ["bias", "value"])
    bias, value = helper.args
    result = value + bias
    helper.ret(result)
    relay = Graph("relay", ["x", "y"])
    x, y = relay.args
    shift = y + 2
    first = relay.call("adjust", 3, shift)
    second = relay.call("adjust", 3, x)
    product = first * 2
    relay.ret(relay.call("leaf", product, second))
    wrapper = Graph("wrapper", ["y", "x"])
    wrapper.ret(wrapper.call("relay", wrapper.args[1], wrapper.args[0]))
    main = Graph()
    main.call("wrapper", 23, 11)
    row, column = main(33331), main(33333)
    call = main.call("wrapper", row, column)
    main.ret(0)
    content = module("scene") + b"".join(map(bytes, (leaf, helper, relay, wrapper, main)))
    opts = dict(sdk=sdk, profile="counts", stdout_limit=32, probe_stream=True, probe_caller=True,
                caller_depth=3, probe_arithmetic=True, probe_returns=True)
    with LiveBuffer("scene.hvb", {"scene.hvb": content}, **opts) as live:
        start = live.wait(timeout=TIMEOUT)
        vm = live.vm
        src = live.source("scene.hvb")
        reference = capture_visits(vm, source="scene.hvb", probe=("leaf", total.id), frames=2)
        saved = json.dumps(reference, sort_keys=True)
        assert not any(s in saved for s in ('"caller_returns"', '"33331"', '"__hvb_', '"caller_numbers"'))
        ref = json.loads(saved)
        assert ref["schema"] == "nil.visits.v5" and vm.run == 3
        validate_visits(ref)
        group, = ref["return_table"]
        assert group[0] == 1 and [item["call"] for item in group[1]] == [first.id, second.id]
        assert all(base64.b64decode(r["returns"]) == struct.pack("!4H", 1, 0, 1, 0) for r in ref["frames"])
        malformed(ref)

        def edit(function, edits):
            live.push("scene.hvb", src.edit(function, edits), timeout=TIMEOUT)
            diff = compare_visits(vm, ref, max_differences=1)
            assert vm.run == 3 and diff["counts"] == [2, 2]
            change, = diff["differences"]
            assert "actual" not in change and change["frame"] == 1 and change["field"] == "values"
            assert change["explanation"]["status"] == "traced", change
            return change

        # The two calls return the same number in the baseline. The earlier
        # result alone changes, inside an arithmetic expression in the caller.
        change = edit("main", {row.id: 44441})
        assert change["hit"] == 2
        origin, = change["explanation"]["origins"]
        produced, = origin["operands"]
        assert produced["op"] == "call" and produced["path"] == [first.id, product.id]
        returned = produced["returned"]
        assert returned["root"] == result.id and returned["site"]["function"] == "adjust"
        source, = returned["operands"]
        assert source["path"] == [value.id, result.id] and source["argument"]["after"] == shift.id
        operand, = source["operands"]
        assert operand["path"] == [y.id, shift.id]
        outer, last = operand["upstream"]
        assert outer["caller"]["function"] == "wrapper" and outer["argument"]["slot"] == 1
        assert last["caller"]["id"] == call.id and last["argument"]["slot"] == 0
        assert last["argument"]["kind"] == "definition_changed"
        live.push("scene.hvb", src.edit("main", {row.id: 44442}), timeout=TIMEOUT)
        brief = compare_visits(vm, ref, max_differences=0)
        assert not brief["differences"] and brief["omitted_differences"] == 2

        both = edit("main", {row.id: 44441, column.id: 44443})
        a, b = both["explanation"]["origins"]
        assert a["operands"][0]["id"] == first.id and b["argument"]["after"] == second.id
        assert b["returned"]["operands"][0]["upstream"][-1]["argument"]["slot"] == 1

        # Editing the return expression itself ends the trace at its root.
        operator = edit("adjust", {result.id: Binary("-", value.id, bias.id)})
        root = operator["explanation"]["origins"][1]["returned"]["operands"][0]
        assert root == dict(id=result.id, op="binary", operator="-", path=[result.id], kind="definition_changed")
        live.restore(start["generation"], timeout=TIMEOUT)
        assert compare_visits(vm, ref)["matched"] and vm.pid == start["pid"]
        assert json.dumps(ref, sort_keys=True) == saved


def branch(sdk):
    leaf = Graph("leaf", ["n"])
    output = leaf.args[0] + 1
    leaf.ret(output)
    choose = Graph("choose", ["n"])
    n, = choose.args
    choose.branch(n > 0, lambda: choose.ret(n), lambda: choose.ret(-n))
    relay = Graph("relay", ["n"])
    relay.ret(relay.call("leaf", relay.call("choose", relay.args[0])))
    main = Graph()
    value = main(17)
    main.call("relay", value)
    main.ret(0)
    content = module("scene") + b"".join(map(bytes, (leaf, choose, relay, main)))
    with LiveBuffer("scene.hvb", {"scene.hvb": content}, sdk=sdk, profile="counts", stdout_limit=32,
                    probe_stream=True, probe_caller=True, caller_depth=2, probe_arithmetic=True,
                    probe_returns=True) as live:
        live.wait(timeout=TIMEOUT)
        src = live.source("scene.hvb")
        ref = capture_visits(live.vm, source="scene.hvb", probe=("leaf", output.id))
        for changed in (23, -23):
            live.push("scene.hvb", src.edit("main", {value.id: changed}), timeout=TIMEOUT)
            row, = compare_visits(live.vm, ref)["differences"]
            why = row["explanation"]
            origin, = why["origins"]
            if changed > 0:
                assert why["status"] == "traced" and origin["returned"]["operands"][0]["path"] == [1]
                # Both weaker references are structurally valid. A missing
                # return and a value mismatch must not fabricate an input.
                for stop in ("return_unavailable", "value_mismatch"):
                    weak = deepcopy(ref)
                    frame = weak["frames"][0]
                    if stop == "return_unavailable":
                        weak["return_table"].clear()
                        frame.update(returns="AAA=", arithmetic="", numbers="", number_count=0)
                    else:
                        frame["numbers"] = base64.b64encode(bytes(32)).decode()
                    validate_visits(weak)
                    difference, = compare_visits(live.vm, weak)["differences"]
                    explanation = difference["explanation"]
                    partial, = explanation["origins"]
                    assert explanation["status"] == "partial" and partial["stop"] == stop
                    assert "returned" not in partial
            else:
                assert why["status"] == "partial" and origin["stop"] == "return_changed"
                assert "returned" not in origin


def packaged(root, sdk):
    entry = root / "project"
    entry.mkdir()
    leaf = Graph("leaf", [("n", "f64")], result="f64")
    total = leaf.args[0] + 1.0
    leaf.ret(total)
    negate = Graph("negate", [("value", "f64")], result="f64", public=True)
    negate.ret(-negate.args[0])
    relay = Graph("relay", [("raw", "f64")], result="f64", public=True)
    relay.ret(relay.call("leaf", relay.call("offsets::negate", relay.args[0])))
    (entry / "offsets.hvb").write_bytes(module("offsets") + bytes(negate))
    (entry / "maths.hvb").write_bytes(module("maths") + link("offsets") + bytes(leaf) + bytes(relay))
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
        modes = ("--caller-depth", "2", "--returns")
        path = root / (host + ".json")
        assert run(*modes, "--save", path)["visits"] == 1
        assert not path.stat().st_mode & 0o077 and os.fsencode(root) not in path.read_bytes()
        entry = entry.rename(root / ("moved " + host))
        assert run(*modes, "--against", path)["matched"]
        (entry / host).write_text(source.replace("7.0", "9.0"))
        changed = run(*modes, "--against", path, "--details", status=1)
        row, = [d for d in changed["differences"] if d["field"] == "values"]
        assert type(row["actual"]["1"]) is float and row["actual"]["1"] == -9.0
        why = row["explanation"]
        assert why["status"] == "traced", why
        returned = why["origins"][0]["returned"]
        assert returned["site"] == dict(file="offsets.hvb", function="negate", id=3)
        operand, = returned["operands"]
        assert operand["path"] == [1, 2] and operand["upstream"][0]["caller"]["file"] == host
        (entry / host).unlink()
        assert "--returns" in run("--caller-depth", "2", "--arithmetic", "--against", path, status=2)["error"]
        malformed = json.loads(path.read_bytes())
        malformed["frames"][0].update(number_count=0, numbers="", arithmetic="AAAAAA==")
        path.write_text(json.dumps(malformed))
        assert "Missing completed return result" in run(*modes, "--against", path, status=1)["error"]


def checks(root, sdk):
    widths()
    scene(sdk)
    branch(sdk)
    packaged(root, sdk)
    demo = ROOT / "hive/samples/host/forward.py"
    output = subprocess.check_output([sys.executable, "-B", demo, "--returns"], cwd=root, timeout=TIMEOUT,
                                     env=dict(os.environ, NIL_SDK=str(sdk), PYTHONPATH=str(sdk / "hive.zip")))
    report = json.loads(output)
    assert report["visits"] == 15 and report["restored"]


if __name__ == "__main__":
    with_sdk(checks)
