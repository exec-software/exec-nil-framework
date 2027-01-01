#!/usr/bin/env python3
"""Replay completed graph calls across modules and through Ny and Matrix hosts."""
import base64
from copy import deepcopy
import json
import os
import struct
import subprocess

from probe_regression import TIMEOUT, raises, with_sdk
from hive import Graph, LiveBuffer, VisitIndex, capture_visits, compare_visits, link, module
from hive.visits import validate_visits


def column(*indices):
    return base64.b64encode(struct.pack(f"!{len(indices)}H", *indices)).decode("ascii")


def budgets(reference):
    # Four direct calls with seven children each fill all three budgets
    # exactly. Each test increases only one total and adjusts the payload.
    for excess in (None, "records", "nodes", "inputs"):
        ref = deepcopy(reference)
        table = ref["calculation_table"][0]
        group = ref["return_table"][0][1]
        parent = group.pop()
        child, = parent["children"]
        start, digest = table[0]
        table[:] = [[start + i, digest] for i in range(4)]
        count = 4
        for i, (call, _) in enumerate(table):
            inputs = [[1, None]] * (2 if excess == "records" else 32)
            nodes = [[key, digest] for key in range(33, 41)]
            children = []
            width = 8 if i == 0 and excess == "records" else 7
            for key, _ in nodes[:width]:
                first = i == 0 and not children
                size = 1 if excess == "records" else 8
                if first and excess == "nodes":
                    size += 1
                args = inputs + ([[1, None]] if first and excess == "inputs" else [])
                body = [[j, digest] for j in range(33, 33 + size)]
                children.append(dict(child, call=key, root=33, nodes=body, inputs=args))
                count += size - 1
            group.append(dict(parent, call=call, root=33, nodes=nodes, inputs=inputs, children=children))
            count += len(nodes) - 1
        ref["frames"][0]["arithmetic"] = column(1, 2, *([1] * (count - 2)))
        if excess is None:
            validate_visits(ref)
        else:
            with raises(ValueError):
                validate_visits(ref)


def malformed(reference):
    for depth in (True, False, 1, 9, "2", 2.0, None):
        with raises(ValueError):
            validate_visits(dict(reference, return_depth=depth))

    for field in ("missing_depth", "legacy", "parent", "child", "extra", "unrelated", "depth",
                  "duplicate", "root", "site", "parent_parameter", "truncated", "redundant", "nested_zero"):
        ref = deepcopy(reference)
        row = ref["frames"][0]
        parent, = ref["return_table"][0][1]
        child, = parent["children"]
        if field == "missing_depth":
            del ref["return_depth"]
        elif field == "legacy":
            del ref["return_depth"]
            ref["schema"] = "nil.visits.v5"
        elif field == "parent":
            del parent["children"]
        elif field == "child":
            del child["children"]
        elif field == "extra":
            child["numbers"] = {"private_value": 7.0}
        elif field == "unrelated":
            child["call"] = 1000
        elif field == "depth":
            child["children"] = [deepcopy(child)]
        elif field == "duplicate":
            parent["children"].append(deepcopy(child))
        elif field == "root":
            child["root"] += 1
        elif field == "site":
            child["site"]["file"] = "/absolute.hvb"
        elif field == "parent_parameter":
            parent["root"] = child["call"] = 1
            parent["nodes"][0] = [1, None]
        elif field == "truncated":
            row["arithmetic"] = column(1)
        elif field == "redundant":
            # The two returned roots share the caller's index. Reject a v5
            # payload that repeats the root at each level.
            row["arithmetic"] = column(1, 1, 1, 2)
        else:
            # Keep the outer alias and number pool valid. Only the nested
            # root, now the second calculation in its parent, is missing.
            parent["nodes"].append([11, parent["nodes"][0][1]])
            child["call"] = 11
            row["arithmetic"] = column(1, 0, 2)
        with raises(ValueError):
            validate_visits(ref)


def retain_chains(entry, sdk, host, source, root, call):
    files = {p.name: p.read_bytes() for p in entry.iterdir() if p.suffix == ".hvb"}
    files[host] = source.encode()
    with LiveBuffer(host, files, sdk=sdk, stdout_limit=32, profile="counts", probe_stream=True,
                    probe_caller=True, caller_depth=2, probe_arithmetic=True,
                    probe_returns=True, return_depth=2) as live:
        live.wait(timeout=TIMEOUT)
        vm = live.vm
        target = dict(source="maths.hvb", probe=("leaf", root), frames=2)
        original = capture_visits(vm, **target)
        live.push(host, source.replace("7.0", "9.0"), timeout=TIMEOUT)
        report = compare_visits(vm, original, retain=True)
        assert vm.run == 3 and vm.generation == 2 and not report["matched"]
        assert all("actual" not in row for row in report["differences"])
        retained = report["reference"]
        assert retained["schema"] == "nil.visits.v6"
        # A fresh recording of this stateless graph must reproduce each column,
        # caller path, calculation, and completed call from the earlier comparison.
        assert retained == capture_visits(vm, **target)
        assert compare_visits(vm, retained)["matched"]
        index = VisitIndex(retained)
        site = index.site(2, 1)
        line = next(i for i, text in enumerate(source.splitlines(), 1) if "maths::relay" in text)
        assert site["callers"] == [dict(file="maths.hvb", function="relay", id=call),
                                   dict(file=host, line=line)]
        assert site["graph"] == retained["graph"] and site["topology"] == retained["topology"]
        assert site["generation"] == 2 and index.matches(2, 1, {"1": -9.0})
        site["callers"][0].clear()
        retained["caller_table"].clear()
        retained["caller_paths"].clear()
        assert index.site(2, 1)["callers"][0]["id"] == call


def checks(root, sdk):
    entry = root / "project"
    entry.mkdir()
    leaf = Graph("leaf", [("n", "f64")], result="f64")
    total = leaf.args[0] + 1.0
    leaf.ret(total)
    inner = Graph("negate", [("private_unused", "f64"), ("private_value", "f64")], result="f64", public=True)
    negative = -inner.args[1]
    inner.ret(negative)
    outer = Graph("flip", [("private_source", "f64"), ("private_pad", "f64")], result="f64", public=True)
    forwarded = outer.call("offsets::negate", outer.args[1], outer.args[0])
    outer.ret(forwarded)
    relay = Graph("relay", [("raw", "f64")], result="f64", public=True)
    result = relay.call("bridge::flip", relay.args[0], 345.5)
    leaf_call = relay.call("leaf", result)
    relay.ret(leaf_call)
    (entry / "offsets.hvb").write_bytes(module("offsets") + bytes(inner))
    (entry / "bridge.hvb").write_bytes(module("bridge") + link("offsets") + bytes(outer))
    (entry / "maths.hvb").write_bytes(module("maths") + link("bridge") + bytes(leaf) + bytes(relay))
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
            cmd = [sdk / "nilprofile", "--regress", host, "--all-visits", "--explain", "--caller-depth", "2",
                   "--probe", "maths.hvb", "leaf", str(total.id), *args]
            proc = subprocess.run(cmd, cwd=entry, capture_output=True, timeout=TIMEOUT)
            assert proc.returncode == status and not (proc.stdout if status else proc.stderr), proc
            return json.loads(proc.stderr if status else proc.stdout)

        (entry / host).write_text(source)
        modes = ("--returns", "--return-depth", "2")
        path = root / (host + ".json")
        assert run(*modes, "--save", path)["visits"] == 1
        saved = path.read_bytes()
        assert not path.stat().st_mode & 0o077 and os.fsencode(root) not in saved
        ref = json.loads(saved)
        assert ref["schema"] == "nil.visits.v6" and ref["return_depth"] == 2
        assert not any(token in saved for token in (b"private_", b"345.5", b"caller_returns",
                                                    b"caller_numbers", b"__hvb_"))
        validate_visits(ref)
        spec, = ref["return_table"]
        parent, = spec[1]
        child, = parent["children"]
        assert parent["call"] == result.id and parent["root"] == forwarded.id
        assert child["call"] == forwarded.id and child["root"] == negative.id
        assert child["inputs"] == [[2, None], [1, None]] and child["children"] == []
        # Both returned roots alias the relay's call. The only other word
        # belongs to the single argument read by the inner helper.
        frame, = ref["frames"]
        assert frame["arithmetic"] == column(1, 2) and frame["number_count"] == 2
        assert base64.b64decode(frame["numbers"])[:32] == base64.b64decode(frame["columns"]["1"])
        if host.endswith(".ny"):
            retain_chains(entry, sdk, host, source, total.id, leaf_call.id)
            budgets(ref)
            malformed(ref)
            shallow = root / "shallow.json"
            assert run("--returns", "--return-depth", "1", "--save", shallow)["visits"] == 1
            legacy = json.loads(shallow.read_bytes())
            assert legacy["schema"] == "nil.visits.v5" and "return_depth" not in legacy
            assert "--return-depth" in run(*modes, "--against", shallow, status=2)["error"]
        entry = entry.rename(root / ("moved " + host))
        assert run(*modes, "--against", path)["matched"]
        (entry / host).write_text(source.replace("7.0", "9.0"))
        changed = run(*modes, "--against", path, "--details", status=1)
        row, = [d for d in changed["differences"] if d["field"] == "values"]
        assert row["actual"] == {"1": -9.0}
        why = row["explanation"]
        assert why["status"] == "traced", why
        origin, = why["origins"]
        first = origin["returned"]
        assert first["site"] == dict(file="bridge.hvb", function="flip", id=forwarded.id + 1)
        call, = first["operands"]
        assert call["op"] == "call" and call["path"] == [forwarded.id]
        second = call["returned"]
        assert second["site"] == dict(file="offsets.hvb", function="negate", id=negative.id + 1)
        operand, = second["operands"]
        assert operand["path"] == [2, negative.id]
        assert operand["argument"]["slot"] == 1 and operand["argument"]["after"] == 1
        upstream, caller = operand["upstream"]
        assert upstream["caller"] == dict(file="maths.hvb", function="relay", id=result.id)
        line = next(i for i, text in enumerate(source.splitlines(), 1) if "maths::relay" in text)
        assert upstream["argument"]["slot"] == 0 and caller["caller"] == dict(file=host, line=line)
        assert path.read_bytes() == saved
        (entry / host).unlink()
        if not host.endswith(".ny"):
            continue

        # Reject option mismatches and corrupt evidence before launching
        # the project. The entry point no longer exists.
        for options in (("--return-depth", "2"), ("--returns",), ("--returns", "--return-depth", "3"),
                        ("--returns", "--return-depth", "0"), ("--returns", "--return-depth", "9")):
            assert "--return-depth" in run(*options, "--against", path, status=2)["error"]
        frame.update(arithmetic=column(0, 1), numbers=frame["columns"]["1"], number_count=1)
        path.write_text(json.dumps(ref))
        assert "Missing completed return result" in run(*modes, "--against", path, status=1)["error"]

    from completed_paths import check_paths
    check_paths(sdk)


if __name__ == "__main__":
    with_sdk(checks)
