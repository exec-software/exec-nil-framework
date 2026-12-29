#!/usr/bin/env python3
"""Check repeated source and graph probes against a stateful loop and a late edit."""
import json
import os
import subprocess

from probe_regression import ROOT, TIMEOUT, raises, with_sdk
from hive import LiveBuffer, ProbeMismatch, capture_trace, compare_probes


def loop(sdk, files):
    with LiveBuffer("loop.ny", files, sdk=sdk, profile="counts", probe_hits=3, stdout_limit=32) as live:
        vm = live.vm
        assert live.wait(timeout=TIMEOUT)["stdout"] == b"10\n"
        mark = vm.checkpoint("total")
        for bad in (0, 121, 1.5, True):
            with raises(ValueError):
                capture_trace(vm, mark, source="loop.ny", line=9, frames=bad)
        assert vm.run == 1

        def capture():
            return capture_trace(vm, mark, source="accumulator.hvb", probe=("advance", 6), frames=3)

        before = capture()
        assert vm.run == 4  # No hidden discovery, replay or extra warmup.
        assert before["schema"] == "nil.trace.v1"
        frames = before["frames"]
        assert [r["stdout"] for r in frames] == ["20\n", "30\n", "40\n"]
        assert [r["state"]["total"]["before"] for r in frames] == [10, 20, 30]
        assert all(r["probe_count"] == 5 and len(r["hits"]) == 3 for r in frames)
        assert frames[1]["hits"][2]["values"]["1"] == 31
        # Only the third hit in the second frame observes the changed input.
        live.push("loop.ny", files["loop.ny"].replace(b"then 7", b"then 9"), timeout=TIMEOUT)
        changed = capture()
        for left, right in zip(frames, changed["frames"]):
            assert left["hits"][:2] == right["hits"][:2]
            assert left["stdout"] == right["stdout"] and left["state"] == right["state"]
        try:
            compare_probes(changed, before)
        except ProbeMismatch as error:
            assert (error.frame, error.hit, error.local) == (2, 3, "1")
        else:
            raise AssertionError("missed changed accumulator input")
        live.push("loop.ny", files["loop.ny"], timeout=TIMEOUT)
        restored = capture()
        assert vm.pid == mark.pid and restored["generation"] == 3
        compare_probes(restored, before)

        # Visits beyond the saved prefix still count, even if every preview matches.
        extra = json.loads(json.dumps(before))
        extra["frames"][2]["probe_count"] += 1
        try:
            compare_probes(extra, before)
        except ProbeMismatch as error:
            assert (error.frame, error.hit, error.field) == (3, None, "probe_count")
        else:
            raise AssertionError("missed change in total visits")


def packaged(root, sdk, files):
    def run(*args, status=0):
        proc = subprocess.run([sdk / "nilprofile", "--regress", "loop.ny", "--state", "total", *args],
                              cwd=root, env=dict(os.environ, NIL_SDK=str(root / "other")),
                              capture_output=True, timeout=TIMEOUT)
        assert proc.returncode == status and not (proc.stdout if status else proc.stderr), proc
        return json.loads(proc.stderr if status else proc.stdout)

    for name, data in files.items():
        (root / name).write_bytes(data)
    target = ("--line", "loop.ny:9", "--hits", "3", "--frames", "3")
    path = root / "trace.json"
    summary = run(*target, "--save", path)
    assert summary["schema"] == "nil.trace-summary.v1"
    assert (summary["frames"], summary["visits"], summary["sampled_hits"], summary["omitted_hits"]) == (3, 15, 9, 6)
    assert not {"stdout", "state", "hits", "locals", "values"}.intersection(summary)
    assert not path.stat().st_mode & 0o077
    assert run(*target, "--against", path)["matched"]
    detail = json.loads(path.read_bytes())
    assert detail["frames"][1]["hits"][2]["locals"] == {"i": 2, "bias": 7}
    assert run("--probe", "accumulator.hvb", "advance", "6", "--hits", "128")["sampled_hits"] == 5
    assert run("--hits", "3", "--lines", status=2)["error"]
    assert run("--line", "loop.ny:9", "--hits", "129", status=2)["error"]
    assert run("--line", "loop.ny:9", "--frames", "0", status=2)["error"]
    original = root / "loop.ny"
    original.write_bytes(files["loop.ny"].replace(b"then 7", b"then 9"))
    diff = run(*target, "--against", path, status=1)
    assert (diff["frame"], diff["hit"], diff["local"]) == (2, 3, "bias")
    assert "locals" not in diff
    original.unlink()
    assert run("--line", "loop.ny:9", "--hits", "2", "--against", path, status=2)["error"]
    detail["frames"][1]["hits"].pop()
    path.write_text(json.dumps(detail), encoding="utf-8")
    assert "coverage" in run(*target, "--against", path, status=1)["error"]


def intermittent(sdk):
    source = """let mut tick = 0
fn main() -> i32
    tick = tick + 1
    if tick == 3 then
        println(tick)
    end if
    return 0
end fn
"""
    with LiveBuffer("pulse.ny", {"pulse.ny": source}, sdk=sdk, profile="counts",
                    probe_hits=2, stdout_limit=32) as live:
        live.wait(timeout=TIMEOUT)
        trace = capture_trace(live.vm, source="pulse.ny", line=5, frames=3)
        assert [row["probe_count"] for row in trace["frames"]] == [0, 1, 0]
        compare_probes(trace, json.loads(json.dumps(trace)))
        with raises(RuntimeError):
            capture_trace(live.vm, source="pulse.ny", line=5)


def traces(root, sdk):
    files = {name: (ROOT / "hive/samples/host" / name).read_bytes()
             for name in ("loop.ny", "accumulator.hvb")}
    loop(sdk, files)
    intermittent(sdk)
    packaged(root, sdk, files)


if __name__ == "__main__":
    with_sdk(traces)
