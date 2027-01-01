#!/usr/bin/env python3
"""Recompute fixed-layout ranges, including paths where changes stop early."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
from hive.archive import DataArchive, pack_chunks
from hive.incremental import plan, recompute
from hive.provenance import Provenance
from hive.views import AssetView
from hive_sdk import write_hive_zip
from provenance import fixture


class Incremental(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.folder = Path(self.stack.enter_context(TemporaryDirectory(prefix="incremental ")))
        self.book = Provenance()
        source, visits = fixture()
        self.book.visits("run", visits, source=source)
        self.sources = {"old": "new"}
        self.targets = {"leaf": ("next-leaf", bytes.lower), "mid": ("next-mid", bytes.upper)}

    def asset(self, name, data, book=None):
        path = self.folder / name
        pin = pack_chunks([data], path, size=len(data))["root_sha256"]
        view = AssetView(self.stack.enter_context(DataArchive.open(path, expected=pin)))
        (book or self.book).asset(name, view)
        return view

    def setup_graph(self, new=b"axcD"):
        # ab -> ax affects two possible leaf ranges, but A stays A.
        # cd -> cD gives CD again, so the third downstream transform can also be skipped.
        self.asset("old", b"abcd")
        self.asset("new", new)
        self.asset("mid", b"[AB:CD]")
        self.asset("leaf", b"a-b-cd")
        for hit, name in enumerate(("old", "new"), 1):
            self.book.record(name, 0, 4, visits="run", frame=1, hit=hit, values={"1": 2 * hit - 1})
        for i in range(2):
            self.book.derive("mid", 1 + 3*i, 2, source="old", source_offset=2*i, source_length=2)
        for pos, length, start in ((0, 1, 1), (2, 1, 2), (4, 2, 4)):
            self.book.derive("leaf", pos, length, source="mid", source_offset=start, source_length=length)

    def test_plan_then_execute(self):
        self.setup_graph()
        before = self.book.verify()
        preview = plan(self.book, sources=self.sources, targets=["leaf", "mid"], limit=3)
        first, second = (preview["targets"][k] for k in ("mid", "leaf"))
        self.assertEqual((first["candidates"], second["candidates"]), (2, 3))
        self.assertEqual((len(first["spans"]), len(second["spans"])), (2, 1))
        self.assertFalse(first["truncated"])
        self.assertTrue(second["truncated"])
        second["spans"][0]["source"]["offset"] = 999  # Never expose mutable graph entries.
        lower = Mock(side_effect=bytes.lower)
        self.targets["leaf"] = ("next-leaf", lower)
        dest = self.folder / "new.hva"
        with recompute(self.book, sources=self.sources, targets=self.targets) as (child, report):
            lower.assert_called_once_with(b"X")
            mid, leaf = (report["targets"][k] for k in ("mid", "leaf"))
            self.assertEqual((mid["recomputed"], mid["changed_ranges"], mid["changed_bytes"]), (2, 1, 1))
            self.assertEqual((leaf["recomputed"], leaf["reused"], leaf["changed_segments"]), (1, 2, 1))
            pin = child.save(dest)["root_sha256"]
        self.assertEqual(self.book.verify(), before)
        with Provenance.open(dest, expected=pin) as child:
            self.assertEqual(child.view("next-mid").read(0, 7), b"[AX:CD]")
            self.assertEqual(child.view("next-leaf").read(0, 6), b"a-x-cd")
            self.assertEqual(child.explain("next-leaf", 1)["status"], "unknown")
            self.assertEqual(child.explain("next-mid", 3)["status"], "unknown")
            for pos in (0, 2, 4, 5):
                path, = child.explain("next-leaf", pos)["spans"]
                self.assertEqual(path["writer"]["hit"], 2)
                self.assertEqual([e["asset"] for e in path["path"]], ["next-leaf", "next-mid", "new"])
            self.assertEqual(child.explain("leaf", 0)["spans"][0]["writer"]["hit"], 1)

    def test_identical_contents_new_writer(self):
        self.setup_graph(new=b"abcd")
        no_calls = Mock(side_effect=AssertionError("unchanged range was rendered"))
        targets = {k: (v[0], no_calls) for k, v in self.targets.items()}
        with recompute(self.book, sources=self.sources, targets=targets) as (child, report):
            for name, target in report["targets"].items():
                self.assertEqual(target["reused"], target["ranges"])
                self.assertEqual((target["recomputed_bytes"], target["changed_segments"]), (0, 0))
                self.assertEqual(target["root_sha256"], self.book.view(name).archive.root_sha256)
            self.assertEqual(child.explain("next-leaf", 0)["spans"][0]["writer"]["hit"], 2)

    def test_reject_incomplete_or_ambiguous_requests(self):
        self.setup_graph()
        self.asset("short", b"s")
        fn = Mock()
        for sources, targets in [
            ({}, self.targets), ({"old": "short"}, self.targets), (self.sources, {}),
            (self.sources, {"leaf": ("out", fn)}), (self.sources, {"new": ("out", fn)}),
            (self.sources, {"mid": ("old", fn)}), (self.sources, {"mid": ("out", fn), "leaf": ("out", fn)}),
            (self.sources, {"mid": ("good", fn), "leaf": ("bad/path", fn)}),
            (self.sources, {"mid": ("next", None)}), ({"old": "missing"}, self.targets),
        ]:
            with self.subTest(sources=sources, targets=targets), self.assertRaises(ValueError):
                with recompute(self.book, sources=sources, targets=targets):
                    self.fail("unexpected child")
        fn.assert_not_called()
        for option in (-1, 4097, False):
            with self.assertRaises(ValueError):
                plan(self.book, sources=self.sources, targets=["mid"], limit=option)
        with self.assertRaises(ValueError):
            plan(self.book, sources=self.sources, targets=["mid", "mid"])

    def test_bad_transform_rolls_back_and_closes_temporary_assets(self):
        self.setup_graph()
        original = self.book.verify()

        def fail(_):
            raise RuntimeError("conversion failed")

        with TemporaryDirectory(dir=self.folder) as work, patch("tempfile.tempdir", work):
            for fn in (fail, lambda _: b"xx", lambda _: b"", lambda _: bytearray(b"x")):
                with self.subTest(fn=fn), self.assertRaises((ValueError, RuntimeError)):
                    with recompute(self.book, sources=self.sources,
                                   targets=dict(self.targets, leaf=("next-leaf", fn))):
                        self.fail("invalid conversion accepted")
                self.assertEqual(list(Path(work).iterdir()), [])
                self.assertEqual(self.book.verify(), original)

    def test_many_edits_match_a_full_build(self):
        rng = random.Random(42)
        size = 1024
        original = rng.randbytes(size)
        after = bytearray(original)
        for index in rng.sample(range(size), 33):
            after[index] ^= 1
        self.asset("old", original)
        self.asset("new", bytes(after))
        self.asset("mid", original.hex().encode())
        self.book.record("old", 0, size, visits="run", frame=1, hit=1, values={"1": 1})
        self.book.record("new", 0, size, visits="run", frame=1, hit=2, values={"1": 3})
        for i in range(size):
            self.book.derive("mid", i*2, 2, source="old", source_offset=i, source_length=1)
        with recompute(self.book, sources=self.sources,
                       targets={"mid": ("hex", lambda b: b.hex().encode())}) as (child, report):
            stats = report["targets"]["mid"]
            self.assertEqual((stats["changed_segments"], stats["recomputed"], stats["changed_bytes"]),
                             (1, 33, 33))
            root = child.save(self.folder / "delta.hva")["root_sha256"]
        oracle = self.book.fork()
        self.asset("hex", after.hex().encode(), oracle)
        for i in range(size):
            oracle.derive("hex", i*2, 2, source="new", source_offset=i, source_length=1)
        self.assertEqual(oracle.save(self.folder / "full.hva")["root_sha256"], root)
        self.assertEqual((self.folder / "delta.hva").read_bytes(), (self.folder / "full.hva").read_bytes())

    def test_skip_matching_segments_and_share_comparisons(self):
        cut = 1 << 20
        original = b"x" * cut + b"0123"
        left = self.asset("old", original)
        right = self.asset("new", original[:-1] + b"4")
        self.book.record("old", 0, 1, visits="run", frame=1, hit=1, values={"1": 1})
        for name in ("a", "b"):
            self.asset(name, b"xyz")
            for i, (start, size) in enumerate(((0, 2), (cut - 1, 3), (cut + 3, 1))):
                self.book.derive(name, i, 1, source="old", source_offset=start, source_length=size)
        with patch.object(left, "read", wraps=left.read) as a, patch.object(right, "read", wraps=right.read) as b:
            report = plan(self.book, sources=self.sources, targets=["b", "a"])
        for view in (a, b):
            self.assertEqual([c.args for c in view.call_args_list], [(cut, 2), (cut + 3, 1)])
        for name in ("a", "b"):
            entry = report["targets"][name]
            self.assertEqual(entry["candidates"], 1)
            self.assertEqual(entry["spans"][0]["offset"], 2)

    def test_bounds_checked_before_evaluation(self):
        self.setup_graph()
        fn = Mock()
        with patch("hive.incremental.MAX_REPORT_BYTES", 11):
            with self.assertRaisesRegex(ValueError, "64 MiB"):
                with recompute(self.book, sources=self.sources,
                               targets={"mid": ("out", fn), "leaf": ("last", fn)}):
                    self.fail("budget accepted")
            fn.assert_not_called()

    def test_plan_from_sealed_sdk(self):
        self.setup_graph()
        path = self.folder / "test.hva"
        pin = self.book.save(path)["root_sha256"]
        sdk = self.folder / "hive.zip"
        write_hive_zip(ROOT, sdk)

        def cli(expected, *more):
            return subprocess.run([sys.executable, "-BS", "-m", "hive.incremental", path,
                                   "--expect-root", expected, "--source", "old", "new", "--target", "mid",
                                   *more], cwd=self.folder, env=dict(os.environ, PYTHONPATH=str(sdk)),
                                  capture_output=True, timeout=30)

        result = cli(pin, "--limit", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["targets"]["mid"],
                         dict(ranges=2, candidates=2, candidate_bytes=4, spans=[], truncated=True))
        for bad in (cli("0"*64), cli(pin, "--source", "old", "new"), cli(pin, "--target", "mid")):
            self.assertNotEqual(bad.returncode, 0)
            self.assertFalse(bad.stdout)
            self.assertTrue(json.loads(bad.stderr)["error"])


if __name__ == "__main__":
    unittest.main()
