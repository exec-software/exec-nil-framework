#!/usr/bin/env python3
"""Check portable debugger references against a running Ny host and a lazy graph."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests/hive")]
from hive import Graph, LiveBuffer, ProbeMismatch, capture_probes, compare_probes
from hive_sdk import write_hive_zip
from live_rerun import raises

TIMEOUT = 30
RETURN = "accumulator.hvb/advance/6"


def accumulator(sdk, files):
    with LiveBuffer("main.ny", files, sdk=sdk, profile="counts", stdout=subprocess.DEVNULL) as live:
        live.wait(timeout=TIMEOUT)
        with raises(ValueError):
            capture_probes(live.vm)
        assert live.vm.run == 1  # Reject missing capture before advancing the program.
    with LiveBuffer("main.ny", files, sdk=sdk, stdout_limit=32, profile=True) as live:
        vm = live.vm
        assert live.wait(timeout=TIMEOUT)["stdout"] == b"6\n"
        mark = vm.checkpoint("total", timeout=TIMEOUT)
        with raises(ValueError):
            capture_probes(vm, mark, max_sites=3)
        report = capture_probes(vm, mark, max_sites=4, require_all=True)
        assert report["schema"] == "nil.probes.v1"
        assert report["stdout"] == "12\n" and report["exit_code"] == 0
        assert len(report["sites"]) == len(report["matching_probes"]) == 4
        probe = report["matching_probes"][RETURN]
        assert probe["values"]["1"] == 6 and probe["values"]["5"] == 12
        assert not {"pc", "pid", "source", "run"}.intersection(probe)
        assert vm.inspect_state("total", timeout=TIMEOUT)["total"]["value"] == 12

        # Editing the Ny caller changes the values even though the graph
        # identity is unchanged. Restore it and compare across generations.
        changed = files["main.ny"].replace(b"total, 3", b"total, 4")
        live.push("main.ny", changed, timeout=TIMEOUT)
        edited = capture_probes(vm, mark)
        assert edited["graph_digests"] == report["graph_digests"]
        assert edited["stdout"] == "14\n"
        with raises(ProbeMismatch):
            compare_probes(edited, report)
        live.push("main.ny", files["main.ny"], timeout=TIMEOUT)
        restored = capture_probes(vm, mark)
        assert vm.pid == mark.pid and restored["generation"] == 3
        assert compare_probes(restored, report) is None
        # Without the checkpoint each call advances total again.
        with raises(RuntimeError):
            capture_probes(vm)
        return report


def branches(sdk):
    graph = Graph()
    selected = graph.choose(True, lambda: 7, lambda: 11)
    graph.print(selected)
    graph.print(b"\xff\0")
    graph.ret(0)
    files = {"choice.hvb": bytes(graph)}
    with LiveBuffer("choice.hvb", files, sdk=sdk, stdout_limit=32, profile="counts") as live:
        live.wait(timeout=TIMEOUT)
        report = capture_probes(live.vm)
        assert bytes.fromhex(report["stdout_hex"]) == b"7\n\xff\0\n"
        key = f"choice.hvb/main/{selected.id}"
        hit = report["matching_probes"][key]
        # The untaken arm exists in the slice but was never executed.
        unused, = [node for node in hit["nodes"] if node[1:] == ["int", 11]]
        assert str(unused[0]) not in hit["values"]
        assert f"choice.hvb/main/{unused[0]}" not in report["sites"]
        with raises(RuntimeError):
            capture_probes(live.vm, require_all=True)
    with LiveBuffer("choice.hvb", files, sdk=sdk, stdout_limit=1, profile="counts") as live:
        live.wait(timeout=TIMEOUT)
        with raises(RuntimeError):
            capture_probes(live.vm)


def packaged(root, sdk, files, report):
    for name, data in files.items():
        (root / name).write_bytes(data)
    env = dict(os.environ, NIL_SDK=str(sdk), PYTHONPATH=str(sdk / "hive.zip"))
    example = subprocess.check_output(
        [sys.executable, "-B", "-S", ROOT / "hive/samples/host/check_inputs.py"],
        cwd=root, env=env, timeout=TIMEOUT)
    assert [json.loads(line) for line in example.splitlines()] == [
        {"same_output": True, "changed_inputs_at": "accumulator.hvb/advance/4"},
        {"generation": 3, "matched": True},
    ]

    def run(*args, status=0, native=False):
        launcher = ([sdk / "nilprofile", "--regress"] if native else
                    [sys.executable, "-B", "-S", "-m", "hive.regress"])
        command = [*launcher, "main.ny", "--state", "total", *args]
        proc = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=TIMEOUT)
        assert proc.returncode == status, proc
        assert not (proc.stdout if status else proc.stderr), proc
        return json.loads(proc.stderr if status else proc.stdout)

    # Compare two independent processes, paths and profiler timing modes.
    saved = run("--details")
    private = root / "new reference.json"
    result = run("--save", private, native=True)
    assert not private.stat().st_mode & 0o077 and "stdout" not in result
    assert json.loads(private.read_bytes()) == saved
    assert run("--against", private, native=True)["matched"]
    assert run("--function", "advance", native=True)["probes"] == 4
    assert "No executed" in run("--function", "missing", status=1)["error"]
    assert "--function" in run("--function", "advance", "--against", private, status=2)["error"]
    assert run("--save", private, status=2, native=True)["error"]
    assert json.loads(private.read_bytes()) == saved
    saved["instructions"]["accumulator.hvb"] += 1
    compare_probes(report, saved)
    path = root / "saved probes.json"
    path.write_text(json.dumps(saved), encoding="utf-8")
    summary = run("--against", path)
    assert summary["matched"] is True and summary["probes"] == 4
    assert "stdout" not in summary and "matching_probes" not in summary
    assert run("--state", "total", status=2)["error"]
    assert "Truncated slice" in run("--probe-limit", "1", status=1)["error"]
    path.write_text(json.dumps(summary), encoding="utf-8")
    assert run("--against", path, status=1)["error"]

    # A malformed reference must fail before even opening the guest.
    incomplete = json.loads(private.read_bytes())
    del incomplete["matching_probes"][RETURN]["edges"]
    path.write_text(json.dumps(incomplete), encoding="utf-8")
    (root / "main.ny").unlink()
    assert "Invalid graph slice" in run("--against", path, status=1)["error"]
    (root / "main.ny").write_bytes(files["main.ny"])

    # Python equality alone would silently accept an integer as a float.
    saved["matching_probes"][RETURN]["values"]["5"] = 12.0
    path.write_text(json.dumps(saved), encoding="utf-8")
    error = run("--against", path, status=1)
    assert error["field"] == "matching_probes" and error["site"] == RETURN, error


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profiler", type=Path, required=True)
    for tool in ("compiler", "interpreter", "assembler"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="probe regression ") as folder:
        root = Path(folder).resolve()
        sdk = root / "flat sdk"
        sdk.mkdir()
        shutil.copy2(args.profiler, sdk / "nilprofile")
        for tool in ("compiler", "interpreter", "assembler"):
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
        write_hive_zip(ROOT, sdk / "hive.zip")
        files = {name: (ROOT / "hive/samples/host" / name).read_bytes()
                 for name in ("main.ny", "accumulator.hvb")}
        report = accumulator(sdk, files)
        branches(sdk)
        packaged(root, sdk, files, report)


if __name__ == "__main__":
    main()
