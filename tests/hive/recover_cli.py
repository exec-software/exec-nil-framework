#!/usr/bin/env python3
"""Inspect and freeze checked sources using only the packaged Python SDK."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from hive import LiveBuffer
from hive_sdk import write_hive_zip


def exercise(root, sdk):
    journal = root / "local history.db"
    host = ROOT / "hive/samples/host"
    main = (host / "main.ny").read_bytes()
    graph = (host / "accumulator.hvb").read_bytes()
    asset = "assets/雪"
    files = {"main.ny": main, "accumulator.hvb": graph, asset: b"\x00\xff"}
    with LiveBuffer("main.ny", files, sdk=sdk, history_limit=2,
                    journal=journal, stdout=subprocess.DEVNULL) as live:
        live.wait(timeout=15)
        for n in (4, 5):
            live.push("main.ny", main.replace(b"total, 3", f"total, {n}".encode()), timeout=15)
        assert live.revision == 3

    # The optional graph report needs only the assembler. A changed
    # literal of the same byte length still has to appear in the report.
    trail = root / "graphs.db"
    with LiveBuffer("main.ny", files, sdk=sdk, journal=trail, stdout=subprocess.DEVNULL) as live:
        live.wait(timeout=15)
        edit = live.source("accumulator.hvb").edit("advance", {3: 3})
        live.push("accumulator.hvb", edit, timeout=15)
        live.restore(1, timeout=15)
    assembler = (sdk / "nilassembler").resolve()

    # Leave hive.zip as the only SDK file and run outside the source tree.
    for tool in sdk.glob("nil*"):
        tool.unlink()
    saved = journal.read_bytes()

    def run(*args, status=0, module="hive.recover"):
        result = subprocess.run([sys.executable, "-B", "-m", module, *args], cwd=root,
                                env=dict(os.environ, PATH="", NIL_SDK=str(sdk), PYTHONPATH=str(sdk / "hive.zip")),
                                capture_output=True, timeout=10)
        assert result.returncode == status, result
        if status:
            assert not result.stdout and json.loads(result.stderr)["error"], result
        else:
            assert not result.stderr, result
            return json.loads(result.stdout)

    # A same-size edit is a real change. The JSON does not disclose source bytes.
    assert run(journal) == {"entry": "main.ny", "history": [2, 3], "snapshot": 3, "previous": 2,
                            "changes": [{"path": "main.ny", "before": len(main), "after": len(main)}]}
    target = root / "revision two"
    result = run(journal, "--snapshot", "2", "--freeze", target)
    assert result["snapshot"] == 2 and result["previous"] is None
    assert result["frozen"] == str(target)
    assert result["changes"] == [{"path": name, "before": None, "after": len(files[name])}
                                 for name in sorted(files)]
    run(journal, "--freeze", target, status=1)
    assert (target / "main.ny").read_bytes() == main.replace(b"total, 3", b"total, 4")
    assert (target / "accumulator.hvb").read_bytes() == graph
    assert (target / asset).read_bytes() == files[asset]
    run(journal, "--snapshot", "1", "--freeze", root / "expired", status=1)
    run(journal, "--snapshot", "invalid", status=2)
    run(root / "missing", status=1)
    assert not (root / "expired").exists() and not (root / "missing").exists()
    assert journal.read_bytes() == saved
    opts = ("--graph", "accumulator.hvb")
    run(trail, *opts, status=1)  # No assembler installed.
    (sdk / "nilassembler").symlink_to(assembler)
    report = run(trail, "--snapshot", "2", *opts)
    change, = report["graph"]["changes"]
    assert change["function"] == "advance" and change["id"] == 3
    assert (change["before"]["value"], change["after"]["value"]) == (2, 3)
    assert report["changes"][0]["before"] == report["changes"][0]["after"]
    assert run(trail, "--compare", "1", *opts)["graph"]["total"] == 0
    run(trail, "--snapshot", "1", *opts, status=1)
    run(trail, "--compare", "99", status=1)
    run(trail, "--graph", "main.ny", status=1)
    run(trail, "--graph", "../bad.hvb", status=1)
    run(trail, "--limit", "1", status=2)
    run(trail, *opts, "--limit", "0", status=1)
    edited = root / "edited.hvb"
    edited.write_bytes(bytes(edit))
    direct = run(host / "accumulator.hvb", "--diff", edited, "--limit", "1", module="hive")
    assert direct["changes"] == [change] and direct["total"] == 1
    assert not direct["outside_graph"] and not direct["reordered"]


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="offline recovery ") as folder:
        root = Path(folder).resolve()
        sdk = root / "flat sdk"
        sdk.mkdir()
        for tool in ("compiler", "assembler", "interpreter"):
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        write_hive_zip(ROOT, sdk / "hive.zip")
        exercise(root, sdk)


if __name__ == "__main__":
    main()
