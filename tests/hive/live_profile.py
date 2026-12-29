#!/usr/bin/env python3
"""Check frame attribution across reruns, hot reload, rejection and recovery."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from hive import FrameWindow, LiveBuffer, LiveError, NodeCosts, Source, fn, owned, show, trace_origins, unit
from hive.profile import _Frame, _Sources, call_targets, compare, rank, read, save, summary
from hive_sdk import write_hive_zip
from live import cooperative
from live_rerun import raises
from profile_nodes import check_call_diff, check_calls, check_counts_only, guarded_calls, pure, typed


TIMEOUT = 20


def transport():
    # Old VMs and old readers use the same seven-element rows. A partial
    # extension on a newer connection must never synthesize zero calls.
    identity = dict(pid=123, generation=1, run=1)
    chunk = dict(identity, event="profile_chunk", file="", rows=[[0, 100, 2, 0, 0, 0, 0]])
    end = dict(identity, event="profile_end", untimed_instructions=0, truncated=False)

    def decode(first, last):
        frame = _Frame(_Sources(Path("demo.hvb"), None, None, None), identity)
        frame.consume(first)
        frame.consume(last)
        return frame.finish(identity)

    old = decode(chunk, end)
    assert "calls" not in old["totals"] and "calls" not in old["sites"][0]
    assert "boundary" not in old
    assert rank(old)["sort"] == "time"
    assert rank(old, sort="instructions")["totals"]["instructions"] == 2
    untimed = dict(chunk, rows=[[0, 0, 2, 0, 0, 0, 0]])
    counts_end = dict(end, timing=False, untimed_instructions=2)
    old_counts = decode(untimed, counts_end)
    check_counts_only(old, old_counts)
    assert "boundary" not in old_counts
    # A counts-only VM can measure elapsed time once per frame, even though
    # the instruction rows must still carry zeroes in their timing column.
    boundary = dict(elapsed_ns=123, live_bytes=4, live_objects=1, collections=0)
    assert decode(untimed, dict(counts_end, **boundary))["boundary"] == boundary
    for key in boundary:
        partial = dict(end, **boundary)
        del partial[key]
        with raises(ValueError):
            decode(chunk, partial)
    with raises(ValueError):
        decode(chunk, counts_end)
    with raises(ValueError):
        decode(untimed, dict(counts_end, untimed_instructions=1))

    measured = dict(chunk, calls=[1])
    assert decode(measured, dict(end, calls=1))["totals"]["calls"] == 1
    for first, last in [(chunk, dict(end, calls=0)), (measured, end),
                        (measured, dict(end, calls=2))]:
        with raises(ValueError):
            decode(first, last)
    for bad in (None, [], [0, 0], [-1], [True], [3]):
        with raises(ValueError):
            decode(dict(chunk, calls=bad), dict(end, calls=0))


def frame(vm, receipt):
    report = vm.profile
    assert report["schema"] == "nil.frame-profile.v1" and not report["truncated"]
    for key in ("pid", "generation", "run"):
        assert report[key] == receipt[key] == getattr(vm, key)
    boundary = report["boundary"]
    assert set(boundary) == {"elapsed_ns", "live_bytes", "live_objects", "collections"}
    assert all(type(n) is int and n >= 0 for n in boundary.values())
    assert boundary["elapsed_ns"] >= report["totals"]["ns"]
    assert boundary.keys().isdisjoint(report["totals"])
    assert "activity-must-stay-private" not in json.dumps(report)
    for field in ("instructions", "calls", "ns", "allocated_bytes", "allocated_objects",
                  "raises", "rethrows", "errors"):
        values = [row[field] for row in report["sites"]]
        assert all(type(n) is int and n >= 0 for n in values)
        assert sum(values) == report["totals"][field], field
    hot = rank(report, sort="instructions", limit=1)
    assert hot["sites"][0]["instructions"] == max(r["instructions"] for r in report["sites"]) > 0
    return report


def counted_frame(vm, receipt, count):
    report = frame(vm, receipt)
    # Each loop trip allocates four i32s, raises, then rethrows through
    # a typed handler. The last array is allocated once after the loop.
    owner, = rank(report, sort="allocated", limit=1)["sites"]
    assert (owner["function"], owner["id"], owner["op"]) == ("main", 8, "owned"), owner
    assert (owner["allocated_objects"], owner["allocated_bytes"]) == (count, 16 * count)
    assert report["totals"]["allocated_bytes"] == 16 * count + 8
    assert report["totals"]["errors"] == 2 * count
    events = {r["id"]: (r["raises"], r["rethrows"]) for r in report["sites"] if r["errors"]}
    assert events == {12: (count, 0), 14: (0, count)}, events
    return owner


def comparison(sdk, before, after):
    left, right = sdk.parent / "before.json", sdk.parent / "after.json"
    save(left, before)
    save(right, after)
    with raises(FileExistsError):
        save(left, after)
    diff = compare(read(left), read(right), sort="allocated")
    assert (diff["before"], diff["after"], diff["delta"]) == (56, 1048, 992)
    owner, = diff["changes"]
    assert (owner["id"], owner["before"], owner["after"]) == (8, 48, 1040)
    assert compare(after, before, sort="allocated")["delta"] == -992
    assert compare(after, after)["changes"] == []
    assert compare(before, after, function="absent")["total"] == 0
    faults = compare(before, after, sort="errors", limit=1)
    assert faults["truncated"] and faults["total"] == 2 and faults["changes"][0]["id"] == 12
    assert compare(before, after, sort="errors")["delta"] == 124
    for invalid in ({**before, "truncated": True}, rank(before),
                    {**before, "schema": "nil.profile.v1"},
                    {**before, "unresolved_graphs": ["main.hvb"]},
                    {**before, "sites": before["sites"][:-1]}):
        with raises(ValueError):
            compare(before, invalid)
    with raises(ValueError):
        compare(before, after, sort="peak")


def normal(sdk):
    name = "main.hvb"
    with LiveBuffer(name, {name: pure()}, sdk=sdk, stdout=subprocess.DEVNULL) as live:
        live.wait(timeout=TIMEOUT)
        assert live.vm.profile is None
        with raises(RuntimeError):
            live.vm.profile_frames()

    with LiveBuffer(name, {name: typed()}, sdk=sdk, profile=True, stdout=subprocess.DEVNULL) as live:
        vm = live.vm
        assert vm.profile is None
        first = counted_frame(vm, live.wait(timeout=TIMEOUT), 3)
        original = vm.profile
        frozen = json.dumps(original, sort_keys=True)
        counted_frame(vm, vm.rerun(timeout=TIMEOUT), 3)
        repeated = vm.profile
        assert (vm.generation, vm.run) == (1, 2)
        history = vm.profile(budget_ms=1)
        assert history == vm.profile_frames(budget_ms=1)
        assert (history["first_run"], history["last_run"], history["frames"]) == (1, 2, 2)
        elapsed = [report["boundary"]["elapsed_ns"] for report in (original, repeated)]
        assert history["metrics"]["elapsed_ns"]["max"] == max(elapsed) > 0
        assert history["missed"] == sum(n > 1_000_000 for n in elapsed)
        assert vm.profile(frames=1)["first_run"] == 2
        assert original()["frames"] == 1

        # A wider integer shifts subsequent debug positions while preserving IDs.
        candidate = live.source(name).edit("main", {4: 65})
        changed = counted_frame(vm, live.push(name, candidate, timeout=TIMEOUT), 65)
        edited = vm.profile
        assert changed["line"] > first["line"]
        assert (vm.generation, vm.run) == (2, 1)
        comparison(sdk, original, vm.profile)
        window = vm.profile(sort="allocated")
        assert (window["frames"], window["previous"]["frames"]) == (1, 2)
        assert window["mean_delta"]["allocated_bytes"] == 992
        change, = window["changes"]
        assert (change["function"], change["before"], change["after"]) == ("main", 56, 1048)
        accepted = json.dumps(vm.profile, sort_keys=True)
        with raises(LiveError):
            live.push(name, b"\xff", timeout=TIMEOUT)
        assert json.dumps(vm.profile, sort_keys=True) == accepted
        assert vm.profile(sort="allocated") == window
        restored = counted_frame(vm, live.restore(1, timeout=TIMEOUT), 3)
        assert restored["line"] == first["line"]
        assert (vm.pid, vm.generation, vm.run) == (original["pid"], 3, 1)
        restored_window = vm.profile(sort="allocated")
        assert restored_window["previous"]["generation"] == 2
        assert restored_window["mean_delta"]["allocated_bytes"] == -992
        assert repeated(budget_ms=1) == history
        assert json.dumps(original, sort_keys=True) == frozen

    # Compare corresponding windows. The cold VM entry can add an
    # instruction, so a fresh frame must not be compared with a rerun.
    with LiveBuffer(name, {name: typed()}, sdk=sdk, profile="counts", stdout=subprocess.DEVNULL) as live:
        vm = live.vm
        first = live.wait(timeout=TIMEOUT)
        check_counts_only(original, vm.profile)
        vm.rerun(timeout=TIMEOUT)
        assert (vm.pid, vm.generation, vm.run) == (first["pid"], 1, 2)
        check_counts_only(repeated, vm.profile)
        candidate = live.source(name).edit("main", {4: 65})
        live.push(name, candidate, timeout=TIMEOUT)
        assert (vm.pid, vm.generation, vm.run) == (first["pid"], 2, 1)
        check_counts_only(edited, vm.profile)
        counts = vm.profile(budget_ms=1)
        assert counts["metric"] == "instructions" and "ns" not in counts["metrics"]
        assert counts["metrics"]["elapsed_ns"]["max"] == vm.profile["boundary"]["elapsed_ns"] > 0
        assert counts["mean_delta"]["allocated_bytes"] == 992
        assert counts["mean_delta"]["errors"] == 124
        with raises(ValueError):
            vm.profile(paired=True)  # Run 1 after reload, runs 1 and 2 before.
        assert compare(repeated, vm.profile, sort="errors")["delta"] == 124
        exported = summary(vm.profile)
        assert exported["timing"] is False and exported["totals"] == vm.profile["totals"]
        assert "pid" not in exported and "sites" not in exported
        vm.rerun(timeout=TIMEOUT)
        paired = vm.profile_frames(paired=True, budget_ms=1)["paired"]
        assert paired["frames"] == 2 and sum(paired["budget"].values()) == 2
        assert paired["metrics"]["allocated_bytes"]["min"] == 992
        assert paired["metrics"]["errors"]["higher"] == 2
        assert "elapsed_ns" in paired["metrics"] and "ns" not in paired["metrics"]
        latest = vm.profile
        focus = vm.profile_frames(frames=1, end_run=1, sort="allocated", paired=True)
        assert focus == latest(frames=1, end_run=1, sort="allocated", paired=True)
        assert focus["last_run"] == focus["previous"]["last_run"] == 1
        assert focus["paired"]["metrics"]["allocated_bytes"]["max"] == 992
        assert focus["previous"]["total"] == original["totals"]["allocated_bytes"]
        assert focus["total"] == edited["totals"]["allocated_bytes"]
        for window in (focus, focus["previous"]):
            assert (sum(row["total"] for row in window["hotspots"]) + window["remainder"]
                    + window["unattributed"] == window["total"])
        assert vm.profile is latest
        assert vm.run == 2 and vm.generation == 2


def calls(sdk):
    name = "calls.hvb"
    with LiveBuffer(name, {name: guarded_calls(3)}, sdk=sdk, profile=True,
                    stdout=subprocess.DEVNULL) as live:
        vm = live.vm
        # Warm runs avoid counting the VM's synthetic entry in only one frame.
        cold = frame(vm, live.wait(timeout=TIMEOUT))
        before = frame(vm, vm.rerun(timeout=TIMEOUT))
        check_calls(rank(before, sort="calls", function="main"), 3)
        identity = dict(file=name, function="main", target="accept")
        targets = vm.profile(group="target")
        assert targets["hotspots"] == [dict(identity, total=6, mean=3)]
        assert targets["unattributed"] == cold["totals"]["calls"] + before["totals"]["calls"] - 6
        assert vm.run == 2
        # Change only the threshold. The call still exists at node 9, but
        # none of the five loop iterations should execute it after this edit.
        candidate = live.source(name).edit("main", {1: 0})
        assert candidate.node("main", 9)["target"] == "accept"
        after = frame(vm, live.push(name, candidate, timeout=TIMEOUT))
        assert (after["pid"], after["generation"]) == (before["pid"], before["generation"] + 1)
        check_calls(rank(after, sort="calls", function="main"), 0)
        check_call_diff(compare(before, after, sort="calls"))
        edited = vm.profile(group="target")
        assert edited["hotspots"] == [] and edited["unattributed"] == after["totals"]["calls"]
        assert edited["changes"] == [dict(identity, before=3, after=0, delta=-3)]
        assert before(group="target") == targets
        # Regenerating a graph can renumber or split the same call. The
        # target view can still answer whether the number of calls changed.
        split = json.loads(json.dumps(before))
        site = next(s for s in split["sites"] if s.get("target") == "accept")
        site.update(id=101, calls=1)
        split["sites"].append({**site, "id": 102, "calls": 2})
        split["site_count"] += 1
        assert call_targets(split, before=before)["targets"] == []
        assert call_targets(after, before=split)["targets"] == [
            {"target": "accept", "before": 3, "after": 0, "delta": -3}]

        # A partial report is unusable even when the missing site is outside
        # the selected function. Other metrics remain available.
        partial = json.loads(json.dumps(before))
        callee = next(s for s in partial["sites"] if s["function"] == "accept")
        for item in (partial["totals"], callee):
            value = item.pop("calls")
            assert rank(partial, sort="instructions")["total"] > 0
            with raises(ValueError):
                rank(partial, sort="calls", function="main")
            with raises(ValueError):
                compare(after, partial, sort="calls")
            item["calls"] = value


def suspended(sdk):
    # The owner is allocated before the first reload point. Subsequent
    # windows retain its storage without charging another allocation.
    name = "counter.hvb"
    with LiveBuffer(name, {name: cooperative()}, sdk=sdk, profile=True,
                    probe=("add", 4), stdout=subprocess.DEVNULL) as live:
        vm = live.vm
        first = frame(vm, live.wait(timeout=TIMEOUT))
        assert first["totals"]["allocated_bytes"] == 4
        assert vm.probe["values"]["3"] == 41
        second = frame(vm, vm.rerun(timeout=TIMEOUT))
        assert second["totals"]["allocated_bytes"] == 0
        assert vm.probe["values"]["3"] == 42
        third = frame(vm, live.push(name, cooperative(50), timeout=TIMEOUT))
        assert third["totals"]["allocated_bytes"] == 0
        assert vm.probe["values"]["3"] == 53
        assert (vm.pid, vm.generation, vm.run) == (first["pid"], 2, 1)
        for report in (first, second, third):
            boundary = report["boundary"]
            assert (boundary["live_bytes"], boundary["live_objects"]) == (4, 1)
        window = vm.profile(sort="allocated")
        assert window["mean_delta"]["live_bytes"] == 0
        assert window["mean_delta"]["allocated_bytes"] == -2


def growth(sdk):
    program = b"""fn main() -> i32
    let mut items: array<i32> = []
    items.push(1)
    items.push(2)
    println(items[1])
    return 0
end fn
"""
    with LiveBuffer("growth.ny", {"growth.ny": program}, sdk=sdk, profile=True,
                    stdout=subprocess.DEVNULL) as live:
        report = frame(live.vm, live.wait(timeout=TIMEOUT))
        for line in (3, 4):
            site, = [r for r in report["sites"] if r["file"] == "growth.ny" and r["line"] == line]
            assert site["id"] is None
            assert (site["allocated_bytes"], site["allocated_objects"]) == (4, 0)


def origins(sdk):
    name = "scene.hvb"
    assembler = sdk / "nilassembler"

    def pixels(count):
        return owned("i32", count)

    def build(count):
        with trace_origins(root=Path(__file__).parent) as trace:
            @fn
            def main():
                data = pixels(count)
                show(data[0])
                return 0

            path = sdk.parent / name
            path.write_bytes(unit(main))
        source = Source(path, assembler=assembler)
        return bytes(source), trace.bind(source)

    initial, small = build(1)
    changed, large = build(5)
    unknown, _ = build(3)
    maps = {name: (small, large)}
    spot = dict(file=name, function="main", path=Path(__file__).name,
                helper="pixels", line=pixels.__code__.co_firstlineno + 1)
    with raises(ValueError):
        LiveBuffer(name, {name: initial}, sdk=sdk, origins=maps)
    with LiveBuffer(name, {name: initial}, sdk=sdk, profile="counts", origins=maps,
                    stdout=subprocess.DEVNULL) as live:
        vm = live.vm
        live.wait(timeout=TIMEOUT)
        assert vm.profile["graph_digests"] == {name: small.digest}
        assert "graph_digests" not in summary(vm.profile)
        saved = sdk.parent / "generator.json"
        save(saved, vm.profile)
        assert "pixels" not in saved.read_text()
        costs = NodeCosts(origins=maps, sort="allocated")
        costs.record(read(saved))
        vm.rerun(timeout=TIMEOUT)
        costs.record(vm.profile)
        before = vm.profile(group="origin", sort="allocated")
        assert before["hotspots"] == [dict(spot, total=8, mean=4)]
        detail = costs.at(before["hotspots"][0])
        node, = detail["nodes"]
        assert (node["op"], node["total"], node["mean"], detail["remainder"]) == ("owned", 8, 4, 0)
        assert small.locate("main", node["id"])["line"] == spot["line"]
        live.push(name, changed, timeout=TIMEOUT)
        with raises(ValueError):
            costs.record(vm.profile)
        assert costs.at(before["hotspots"][0]) == detail
        assert vm.profile["graph_digests"] == {name: large.digest}
        after = vm.profile(group="origin", sort="allocated")
        assert after["changes"] == [dict(spot, before=4, after=20, delta=16)]
        assert after["previous"]["frames"] == 2

        live.push(name, unknown, timeout=TIMEOUT)
        with raises(ValueError):
            vm.profile(group="origin")
        assert vm.profile(sort="allocated")["mean_delta"]["allocated_bytes"] == -8
        live.restore(1, timeout=TIMEOUT)
        # A stale preceding generation only matters when comparison is requested.
        with raises(ValueError):
            vm.profile(group="origin")
        restored = vm.profile(group="origin", sort="allocated", compare=False)
        assert restored["hotspots"] == [dict(spot, total=4, mean=4)]
        assert (vm.generation, vm.run) == (4, 1)

    replay = FrameWindow(origins={name: small}).record(read(saved))
    assert replay(group="origin", sort="allocated")["hotspots"] == [dict(spot, total=4, mean=4)]

    # A project path and a library path can share a display name. Neither
    # digest can safely identify every row if the two graphs differ.
    project, library = sdk.parent / "project", sdk.parent / "library"
    local, external = project / "nilstd" / name, library / name
    local.parent.mkdir(parents=True)
    library.mkdir()
    local.write_bytes(initial)
    external.write_bytes(changed)
    sources = _Sources(project / "main.ny", assembler, library, None,
                       digests={local: small.digest, external: large.digest})
    for path in (local, external):
        assert sources.location(str(path), 0)["file"] == "nilstd/" + name
    identity = dict(pid=1, generation=1, run=1)
    capture = _Frame(sources, identity)
    capture.consume(dict(identity, event="profile_chunk", file=str(local),
                         rows=[[0, 100, 2, 0, 0, 0, 0]]))
    capture.consume(dict(identity, event="profile_end", untimed_instructions=0, truncated=False))
    assert not capture.finish(identity).get("graph_digests")


def main():
    parser = argparse.ArgumentParser()
    tools = ("compiler", "assembler", "interpreter")
    for tool in tools:
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    transport()
    with tempfile.TemporaryDirectory(prefix="live profile ") as folder:
        sdk = Path(folder).resolve() / "flat sdk"
        sdk.mkdir()
        for tool in tools:
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        write_hive_zip(ROOT, sdk / "hive.zip")
        normal(sdk)
        calls(sdk)
        suspended(sdk)
        growth(sdk)
        origins(sdk)


if __name__ == "__main__":
    main()
