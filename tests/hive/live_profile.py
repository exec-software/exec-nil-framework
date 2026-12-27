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
from hive import LiveBuffer, LiveError
from hive.profile import compare, rank, read, save
from hive_sdk import write_hive_zip
from live import cooperative
from live_rerun import raises
from profile_nodes import pure, typed


TIMEOUT = 20


def frame(vm, receipt):
    report = vm.profile
    assert report["schema"] == "nil.frame-profile.v1" and not report["truncated"]
    for key in ("pid", "generation", "run"):
        assert report[key] == receipt[key] == getattr(vm, key)
    assert "activity-must-stay-private" not in json.dumps(report)
    for field in ("instructions", "ns", "allocated_bytes", "allocated_objects",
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

    with LiveBuffer(name, {name: typed()}, sdk=sdk, profile=True, stdout=subprocess.DEVNULL) as live:
        vm = live.vm
        assert vm.profile is None
        first = counted_frame(vm, live.wait(timeout=TIMEOUT), 3)
        original = vm.profile
        frozen = json.dumps(original, sort_keys=True)
        counted_frame(vm, vm.rerun(timeout=TIMEOUT), 3)
        assert (vm.generation, vm.run) == (1, 2)

        # A wider integer shifts subsequent debug positions while preserving IDs.
        candidate = live.source(name).edit("main", {4: 65})
        changed = counted_frame(vm, live.push(name, candidate, timeout=TIMEOUT), 65)
        assert changed["line"] > first["line"]
        assert (vm.generation, vm.run) == (2, 1)
        comparison(sdk, original, vm.profile)
        accepted = json.dumps(vm.profile, sort_keys=True)
        with raises(LiveError):
            live.push(name, b"\xff", timeout=TIMEOUT)
        assert json.dumps(vm.profile, sort_keys=True) == accepted
        restored = counted_frame(vm, live.restore(1, timeout=TIMEOUT), 3)
        assert restored["line"] == first["line"]
        assert (vm.pid, vm.generation, vm.run) == (original["pid"], 3, 1)
        assert json.dumps(original, sort_keys=True) == frozen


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


def main():
    parser = argparse.ArgumentParser()
    tools = ("compiler", "assembler", "interpreter")
    for tool in tools:
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live profile ") as folder:
        sdk = Path(folder).resolve() / "flat sdk"
        sdk.mkdir()
        for tool in tools:
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        write_hive_zip(ROOT, sdk / "hive.zip")
        normal(sdk)
        suspended(sdk)
        growth(sdk)


if __name__ == "__main__":
    main()
