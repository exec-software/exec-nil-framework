#!/usr/bin/env python3
"""Compare every visit across real live edits and relocated, packaged SDK runs."""
from copy import deepcopy
from itertools import repeat
from unittest.mock import patch
import json
import os
import subprocess

from probe_regression import ROOT, TIMEOUT, raises, with_sdk
from hive import LiveBuffer, VisitIndex, capture_visits, compare_visits, visit_matches
from hive.visits import _append, _Differences, validate_visits


def visibility():
    # Separate absent locals, null, integer, Boolean and floating-point values.
    columns = {}
    for i, values in enumerate(({}, {"x": None}, {"x": 1}, {"x": True}, {"x": 1.0}, {}), 1):
        _append(columns, i, values, 1024)
    diff = _Differences(8, True)
    for i, values in enumerate(({"x": None}, {}, {"x": True}, {"x": 1.0}, {"x": 1}, {}), 1):
        diff.compare(1, i, "locals", values, columns)
    import base64
    row = dict(columns={k: base64.b64encode(v).decode("ascii") for k, v in columns.items()},
               probe_count=6, state={}, instructions=7, exit_code=0, stdout="0" * 64)
    ref = dict(schema="nil.visits.v1", generation=1, frames=[row],
               target=dict(file="example.ny", line=1))
    assert visit_matches(ref, 1, 2, {"x": None})
    assert visit_matches(ref, 1, 3, {"x": 1})
    assert not visit_matches(ref, 1, 3, {"x": True})
    assert not visit_matches(ref, 1, 3, {"x": 1.0})
    assert not visit_matches(ref, 1, 1, {"x": None})
    assert not visit_matches(ref, 1, 2, {"x": None, "missing": None})
    for frame, hit, values in ((0, 1, {"x": 0}), (1, 7, {"x": 0}), (1, True, {"x": 1}),
                               (1, 1, {}), (1, 1, {1: 0})):
        with raises(ValueError):
            visit_matches(ref, frame, hit, values)
    with raises(ValueError):
        visit_matches(dict(ref, frames=[dict(row, columns={"x": "invalid"})]), 1, 1, {"x": 0})
    index = VisitIndex(ref)
    ref["target"]["line"] = 200
    row["columns"].clear()
    with patch("hive.visits._decode", side_effect=AssertionError("repeated column decode")):
        assert index.resolve(1, "x", (0, 1, -2)) == [None, None, 1, None, None, None]
        assert index.resolve(1, "missing", [1]) == [None] * 6
        assert index.matches(1, 2, {"x": None})
        assert not index.matches(1, 1, {"x": None})
        site = index.site(1, 3)
        assert site == dict(target=dict(file="example.ny", line=1), generation=1, graph=None,
                            frame=1, hit=3, callers=[])
        site["target"]["line"] = 7
        assert index.site(1, 3)["target"]["line"] == 1
    for bad in ([True], [1.0], repeat(1)):
        with raises(ValueError):
            index.resolve(1, "x", bad)
    for frame, hit in ((0, 1), (1, 7), (1, True)):
        with raises(ValueError):
            index.site(frame, hit)
    with raises(ValueError):
        VisitIndex(dict(ref, frames=[dict(row, columns={"x": "invalid"})]))
    assert [d["hit"] for d in diff.rows] == [1, 2, 3, 4, 5]
    assert diff.rows[0]["actual"] == {"x": None} and diff.rows[1]["actual"] == {}
    with raises(ValueError):
        _append({}, 65536, {"x": 0}, 64)


def late(sdk, files):
    # Keep the same output and final value even when a late argument changes.
    source = files["loop.ny"].replace(b"i < 5", b"i < 200").replace(b"total == 24", b"total == 1196")
    with LiveBuffer("loop.ny", {**files, "loop.ny": source}, sdk=sdk, stdout_limit=32,
                    profile="counts", probe_stream=True) as live:
        vm = live.vm
        first = live.wait(timeout=TIMEOUT)
        mark = vm.checkpoint("total")
        ref = capture_visits(vm, mark, source="accumulator.hvb", probe=("advance", 6), frames=3)
        assert vm.run == 4 and vm.probes == () and vm.probe is None
        assert [f["probe_count"] for f in ref["frames"]] == [200] * 3
        assert ref["schema"] == "nil.visits.v1"
        assert set(ref["frames"][0]["columns"]) == {"1", "2", "3", "4", "5"}
        for bad in (-1, 129, 1.5, False):
            with raises(ValueError):
                compare_visits(vm, ref, mark, max_differences=bad)
        with raises(ValueError):
            compare_visits(vm, ref)
        with raises(ValueError):
            compare_visits(vm, ref, mark, retain=1)
        assert vm.run == 4
        live.push("loop.ny", source.replace(b"then 7", b"then 9"), timeout=TIMEOUT)
        result = compare_visits(vm, ref, mark, details=True, retain=True)
        assert vm.run == 4
        current = result.pop("reference")
        assert current["generation"] == vm.generation == 2
        assert VisitIndex(current).matches(2, 199, {"1": 1205, "5": 1207})
        assert not VisitIndex(ref).matches(2, 199, {"1": 1205, "5": 1207})
        assert result["visits"] == 600 and not result["matched"]
        assert result["difference_count"] == 1 and result["omitted_differences"] == 0
        assert result["differences"] == [dict(frame=2, hit=199, field="values",
                                              locals=["1", "5"], actual={"1": 1205, "5": 1207})], result
        assert vm.probes == () and vm.probe is None
        live.restore(first["generation"], timeout=TIMEOUT)
        ref["frames"][0]["instructions"] += 1
        restored = compare_visits(vm, json.loads(json.dumps(ref)), mark)
        assert "reference" not in restored
        assert restored["generation"] == 3 and vm.pid == first["pid"]
        assert restored["matched"] and restored["differences"] == []
        assert restored["difference_count"] == restored["omitted_differences"] == 0
        changed = deepcopy(ref)
        changed["graph"] = "0" * 64
        changed["frames"][0].update(stdout="0" * 64, exit_code=1, state={"total": "0" * 64})
        delta = compare_visits(vm, changed, mark)
        assert [x["field"] for x in delta["differences"]] == ["graph", "exit_code", "stdout", "state"]
        for name, value in (("probe_count", True), ("columns", {"1": "a!"}),
                            ("state", {}), ("instructions", -1), ("stdout", "wrong")):
            invalid = deepcopy(ref)
            invalid["frames"][1][name] = value
            with raises(ValueError):
                validate_visits(invalid)


def intermittent(sdk):
    source = """let mut tick = 0
fn main() -> i32
    tick = tick + 1
    if tick == 3 then
        let mut i = 0
        while i < 4 do
            i = i + 1
        end while
    end if
    return 0
end fn
"""
    with LiveBuffer("pulse.ny", {"pulse.ny": source}, sdk=sdk, profile="counts",
                    probe_stream=True, stdout_limit=32) as live:
        live.wait(timeout=TIMEOUT)
        vm = live.vm
        mark = vm.checkpoint("tick")
        ref = capture_visits(vm, mark, source="pulse.ny", line=7, frames=3)
        assert [r["probe_count"] for r in ref["frames"]] == [0, 4, 0]
        assert compare_visits(vm, ref, mark)["matched"]
        for limit, field, count, first in ((6, "added", 2, 5), (1, "removed", 3, 2), (0, "removed", 4, 1)):
            live.push("pulse.ny", source.replace("i < 4", f"i < {limit}"), timeout=TIMEOUT)
            diff = compare_visits(vm, ref, mark, max_differences=1, retain=bool(limit))
            if limit:
                index = VisitIndex(diff["reference"])
                assert index.resolve(1, "i", range(limit)) == []
                assert index.resolve(2, "i", range(limit)) == list(range(limit))
            assert diff["difference_count"] == count and diff["omitted_differences"] == count - 1
            row, = diff["differences"]
            assert (row["frame"], row["field"], row["hit"]) == (2, field, first)
        with raises(RuntimeError):
            compare_visits(vm, ref, mark, retain=True)
        with raises(RuntimeError):
            capture_visits(vm, mark, source="pulse.ny", line=7, frames=3)


def matrix(sdk):
    source = (ROOT / "hive/samples/lines/main.matrix").read_bytes()
    with LiveBuffer("main.matrix", {"main.matrix": source}, sdk=sdk, profile="counts",
                    probe_stream=True, stdout_limit=32) as live:
        live.wait(timeout=TIMEOUT)
        vm = live.vm
        mark = vm.checkpoint("main::total")
        ref = capture_visits(vm, mark, source="main.matrix", line=6, frames=2)
        live.push("main.matrix", source.replace(b" 3", b" 4"), timeout=TIMEOUT)
        diff = compare_visits(vm, ref, mark, details=True, retain=True)
        assert VisitIndex(diff["reference"]).matches(2, 1, {"bias": 7})
        assert diff["counts"] == [1, 1]
        assert diff["differences"] == [
            dict(frame=n, field="locals", hit=1, locals=["bias"], actual={"bias": n + 5})
            for n in (1, 2)]


def packaged(root, sdk, files):
    def run(*options, status=0):
        cmd = [sdk / "nilprofile", "--regress", "loop.ny", "--state", "total", *options]
        proc = subprocess.run(cmd, cwd=root, env=dict(os.environ, NIL_SDK=str(root / "elsewhere")),
                              capture_output=True, timeout=TIMEOUT)
        assert proc.returncode == status and not (proc.stdout if status else proc.stderr), proc
        return json.loads(proc.stderr if status else proc.stdout)

    for name, data in files.items():
        (root / name).write_bytes(data)
    args = ("--all-visits", "--line", "loop.ny:9", "--frames", "3")
    path = root / "private.json"
    summary = run(*args, "--save", path)
    assert summary["schema"] == "nil.visits-summary.v1" and summary["visits"] == 15
    assert summary["counts"] == [5, 5, 5] and "columns" not in summary
    assert not path.stat().st_mode & 0o077
    assert run(*args, "--against", path)["matched"]
    ref = json.loads(path.read_bytes())
    assert ref["frames"][0]["columns"].keys() == {"bias", "i"}
    assert run("--all-visits", "--probe", "accumulator.hvb", "advance", "6")["visits"] == 5
    for bad in (("--all-visits", "--lines"), (*args, "--hits", "3"),
                (*args, "--max-differences", "1"), (*args, "--against", path, "--max-differences", "129"),
                ("--line", "loop.ny:9", "--against", path), (*args, "--save", path),
                (*args, "--against", path, "--save", root / "other.json")):
        assert run(*bad, status=2)["error"]
    entry = root / "loop.ny"
    entry.write_bytes(files["loop.ny"].replace(b"then 7", b"then 9"))
    diff = run(*args, "--against", path, status=1)
    assert diff["differences"] == [dict(frame=2, hit=3, field="locals", locals=["bias"])]
    assert run(*args, "--against", path, "--details", status=1)["differences"][0]["actual"] == {"bias": 9}
    entry.write_bytes(files["loop.ny"].replace(b"else 0", b"else 8"))
    many = run(*args, "--against", path, "--max-differences", "2", status=1)
    assert many["difference_count"] == 14 and len(many["differences"]) == 2
    assert many["omitted_differences"] == 12
    count = run(*args, "--against", path, "--max-differences", "0", status=1)
    assert count["omitted_differences"] == 14 and not count["matched"] and not count["differences"]
    # Reject malformed columns and a mismatched target before opening the guest.
    entry.unlink()
    assert run("--all-visits", "--line", "loop.ny:6", "--against", path, status=2)["error"]
    ref["frames"][1]["columns"]["bias"] = ""
    path.write_text(json.dumps(ref), encoding="utf-8")
    assert "column" in run(*args, "--against", path, status=1)["error"]


def visits(root, sdk):
    files = {name: (ROOT / "hive/samples/host" / name).read_bytes()
             for name in ("loop.ny", "accumulator.hvb")}
    visibility()
    late(sdk, files)
    intermittent(sdk)
    matrix(sdk)
    packaged(root, sdk, files)


if __name__ == "__main__":
    with_sdk(visits)
