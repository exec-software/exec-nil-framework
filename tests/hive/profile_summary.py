#!/usr/bin/env python3
"""Check aggregate-only exports from real captures and saved live frames."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive.profile import capture, rank, save, save_summary, summary
from live_rerun import raises
from profile_nodes import counted


def check_file(path, expected):
    assert json.loads(path.read_bytes()) == expected
    if os.name == "posix":
        assert path.stat().st_mode & 0o077 == 0


def check(root, profiler):
    def run(*args, status=0):
        result = subprocess.run([profiler, "--summary", *args], cwd=root, capture_output=True, timeout=45)
        assert result.returncode == status, (result.stdout, result.stderr)
        for private in (b"activity-must-stay-private", b"private-name.hvb"):
            assert private not in result.stdout + result.stderr
        if status == 2:
            assert not result.stdout and json.loads(result.stderr)["error"]
        else:
            return json.loads(result.stdout)

    source = root / "private-name.hvb"
    source.write_bytes(counted())
    report = capture(source, profiler=profiler)
    totals = report["totals"]
    expected = dict(schema="nil.profile-summary.v1", capture="nil.profile.v1", status="completed",
                    timing=True, truncated=False, untimed_instructions=report["untimed_instructions"],
                    totals=totals.copy())
    assert summary(report) == expected
    exported = root / "direct.json"
    direct = run(source, "--save", exported)
    check_file(exported, direct)
    # Only elapsed time varies between equivalent executions.
    assert type(direct["totals"]["ns"]) is int and direct["totals"]["ns"] >= 0
    assert direct == dict(expected, totals=dict(totals, ns=direct["totals"]["ns"]))
    counts = {k: v for k, v in totals.items() if k != "ns"}
    assert run(source, "--counts-only") == dict(expected, timing=False, totals=counts,
                                                 untimed_instructions=counts["instructions"])
    source.unlink()
    run("--read", source, status=2)
    run("--read", source, "--sort", source.name, status=2)

    report["memory"]["site_limit_reached"] = True
    report["exit_code"] = 42  # Affects CLI success, but stays out of the exported data.
    totals["private-counter"] = 42
    expected["truncated"] = True
    saved = root / "standalone.json"
    save(saved, report)
    assert run("--read", saved, status=1) == expected
    for option in (("--sort", "time"), ("--limit", "10"), ("--graph-only",), ("--by-target",),
                   ("--function", "main"), ("--compare", saved)):
        run("--read", saved, *option, status=2)
    run("--read", saved, "--save", exported, status=2)
    check_file(exported, direct)
    run("--read", exported, status=2)
    invalid = root / "invalid.json"
    invalid.write_text('{"activity-must-stay-private":', encoding="utf-8")
    run("--read", invalid, "--save", root / "no-export.json", status=2)
    assert not (root / "no-export.json").exists()

    # Legacy frames have no calls or timing flag. Do not copy identity,
    # site details, unknown counters, or standalone-only heap counters.
    window = dict(ns=50, instructions=4, raises=0, rethrows=0, errors=0, allocated_bytes=8,
                  allocated_objects=1)
    frame = dict(schema="nil.frame-profile.v1", pid=123, generation=2, run=5, status="completed",
                 exit_code=0, truncated=True, untimed_instructions=1, private="notes",
                 sites=[dict(window, file="private.hvb", function="secret", id=7, line=8)],
                 totals=dict(window, live_bytes=123, private="notes"))
    view = dict(expected, capture=frame["schema"], untimed_instructions=1, totals=window)
    before, after = root / "frame.json", root / "offline.json"
    save(before, frame)
    assert run("--read", before, "--save", after) == view
    check_file(after, view)
    path = root / "python.json"
    save_summary(path, frame)
    with raises(FileExistsError):
        save_summary(path, report)
    check_file(path, view)

    for invalid in (rank(frame), view, dict(frame, status="private"), dict(frame, timing=1),
                    dict(frame, untimed_instructions=5), dict(frame, totals=dict(window, calls=5)),
                    dict(frame, truncated=0), dict(frame, sites=[]), dict(frame, exit_code="private"),
                    dict(frame, totals=dict(window, errors=1)), dict(frame, totals=dict(window, ns=51)),
                    dict(report, memory={"site_limit_reached": "false"})):
        with raises(ValueError):
            summary(invalid)
    for bad in (True, "4", 4.0, -1, 1 << 64):
        with raises(ValueError):
            summary(dict(frame, totals=dict(window, instructions=bad)))
        with raises(ValueError):
            summary(dict(frame, untimed_instructions=bad))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter", "profiler"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    with tempfile.TemporaryDirectory(prefix="hive summary ") as folder:
        check(Path(folder).resolve(), parser.parse_args().profiler.resolve(strict=True))
