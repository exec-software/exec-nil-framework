#!/usr/bin/env python3
"""Run a counter from each frontend, then edit and freeze it in one live VM."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from hive import LiveBuffer, LiveError, scratchpad, show, state
from hive_sdk import write_hive_zip


def graph(offset):
    visits = state("visits", "i32", 40)
    with scratchpad(visits) as pad:
        visits.v = visits.v + 1
        show(visits.v + offset)
    return pad


def programs():
    ny = """let mut visits: i32 = 40
visits = visits + 1
let later = visits + 0
println(later)
"""
    matrix = """variable visits is 40
set visits to visits plus 1
value later is visits plus 0
say later
"""
    yield "probe.ny", ny, ny.replace("+ 0", "+ 10"), "println(\n"
    yield "probe.matrix", matrix, matrix.replace("plus 0", "plus 10"), "say (\n"
    yield "probe.hvb", graph(0), graph(10), b"\xff"


def encoded(value):
    return value.encode("utf-8") if isinstance(value, str) else bytes(value)


class Execution(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="scratch execution ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve(strict=True)

    def test_cold_start(self):
        def run(*command):
            return subprocess.check_output(command, cwd=self.root, text=True, timeout=45)

        for name, initial, _, _ in programs():
            with self.subTest(entry=name):
                (self.root / name).write_bytes(encoded(initial))
                for flags in ([], ["--emit-binary-nil"]):
                    run(TOOLS.compiler, "--quiet", "--no-stdlib", "--no-bundle",
                        *flags, name, "-o", "counter.nil")
                    self.assertEqual(run(TOOLS.interpreter, "--strict-bounds", "counter.nil"), "41\n")
                if TOOLS.llvm == "ON":
                    app = self.root / "counter.exe"
                    run(TOOLS.compiler, "--quiet", "--no-stdlib", "--native", name, "-o", app)
                    self.assertEqual(run(app), "41\n")

    @unittest.skipUnless(os.name == "posix", "Live sessions require a POSIX host")
    def test_rerun_and_edit(self):
        sdk = self.root / "sdk"
        sdk.mkdir()
        for tool in ("compiler", "interpreter", "assembler"):
            (sdk / ("nil" + tool)).symlink_to(getattr(TOOLS, tool).resolve(strict=True))
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
        write_hive_zip(ROOT, sdk / "hive.zip")
        for name, initial, edited, invalid in programs():
            with self.subTest(entry=name), tempfile.TemporaryFile() as output:
                with LiveBuffer(name, {name: initial}, sdk=sdk, profile="counts", stdout=output) as live:
                    runs = [live.wait(timeout=20), live.vm.rerun(timeout=20)]
                    with self.assertRaises(LiveError):
                        live.push(name, invalid, timeout=20)
                    self.assertEqual(live.history, (1,))
                    frozen = live.freeze(self.root / (name + ".first"))
                    self.assertEqual((frozen / name).read_bytes(), encoded(initial))
                    runs.extend([live.push(name, edited, timeout=20), live.vm.rerun(timeout=20)])
                    self.assertEqual({r["pid"] for r in runs}, {runs[0]["pid"]})
                    self.assertEqual([(r["generation"], r["run"], r["exitCode"]) for r in runs],
                                     [(1, 1, 0), (1, 2, 0), (2, 1, 0), (2, 2, 0)])
                    self.assertEqual(live.history, (1, 2))
                    self.assertEqual(live.vm.profile(frames=1, end_run=1, paired=True)["first_run"], 1)
                    frozen = live.freeze(self.root / (name + ".second"))
                    self.assertEqual((frozen / name).read_bytes(), encoded(edited))
                output.seek(0)
                self.assertEqual(output.read(), b"41\n42\n53\n54\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "interpreter", "assembler"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    TOOLS = parser.parse_args()
    unittest.main(argv=[__file__])
