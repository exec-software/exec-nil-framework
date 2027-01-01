#!/usr/bin/env python3
"""Exercise fixed-width edit batches against the ordinary HVA1 publisher."""

from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive.archive import DataArchive, pack_chunks
from hive.data import DataGraph

SEGMENT = 1 << 20


class ArchiveEdits(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix="batch edits ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.src = self.root / "original.hva"
        self.out = self.root / "edited.hva"

    def archive(self, data):
        pin = pack_chunks([data], self.src, size=len(data))["root_sha256"]
        return DataArchive.open(self.src, expected=pin)

    def test_shared_segments_and_boundary_edits(self):
        # The first three logical segments alias the same graph. Edit two of them
        # across their common boundary, leaving the second half of one edit unchanged.
        raw = b"A" * (3 * SEGMENT) + b"tail"
        edits = [(len(raw) - 1, b"!"), (SEGMENT - 2, b"xyAZ"), (0, b"z"),
                 (SEGMENT + 2, b"Z"), (3 * SEGMENT - 1, b"AT")]
        expected = bytearray(raw)
        for start, data in edits:
            expected[start:start + len(data)] = data
        full = self.root / "full.hva"
        pack_chunks([bytes(expected)], full, size=len(expected))
        with self.archive(raw) as source:
            self.assertEqual(source.summary()["payloads"], 2)
            original = self.src.read_bytes()
            with patch.object(DataGraph, "pack", wraps=DataGraph.pack) as pack:
                result = source.replace_many(self.out, iter(edits))
                self.assertEqual(pack.call_count, 3)
            self.assertEqual(self.src.read_bytes(), original)
            self.assertEqual(result["previous_root"], source.root_sha256)
            self.assertEqual((result["edits"], result["changed_segments"]), (5, 3))
            self.assertEqual(result["content_sha256"], sha256(expected).hexdigest())
        self.assertEqual(self.out.read_bytes(), full.read_bytes())
        with DataArchive.open(self.out, expected=result["root_sha256"]) as edited:
            self.assertEqual(edited.read(0, len(expected)), expected)
            self.assertEqual(edited.summary()["payloads"], 4)

    def test_multi_segment_edit_and_new_alias(self):
        raw = b"A" * SEGMENT + b"B" * SEGMENT + b"C" * SEGMENT + b"A"
        with self.archive(raw) as source:
            result = source.replace_many(self.out, [(3, b"A" * (len(raw) - 3))])
            self.assertEqual((result["changed_segments"], result["payloads"]), (2, 2))
            self.assertEqual(result["content_sha256"], sha256(b"A" * len(raw)).hexdigest())
            single = source.replace(self.root / "single.hva", 3, b"A" * (len(raw) - 3))
            self.assertEqual(set(result) - set(single), {"edits", "changed_segments"})
            self.assertEqual(single["root_sha256"], result["root_sha256"])

    def test_copy_and_unchanged_edits(self):
        with self.archive(b"abc") as source, patch.object(DataGraph, "pack", wraps=DataGraph.pack) as pack:
            for i, edits in enumerate(([], [(1, b"bc"), (0, b"a")])):
                path = self.root / f"same-{i}.hva"
                receipt = source.replace_many(path, edits)
                self.assertEqual(receipt["root_sha256"], source.root_sha256)
                self.assertEqual((receipt["edits"], receipt["changed_segments"]), (len(edits), 0))
                self.assertEqual(self.src.read_bytes(), path.read_bytes())
            pack.assert_not_called()

    def test_empty_archive(self):
        with self.archive(b"") as source:
            with self.assertRaises(ValueError):
                source.replace_many(self.out, [(0, b"x")])
            self.assertEqual(source.replace_many(self.out, [])["segments"], 0)
            self.assertEqual(self.out.read_bytes(), self.src.read_bytes())

    def test_invalid_edits_before_publication(self):
        def abandoned():
            yield 0, b"a"
            raise RuntimeError("cancelled")

        with self.archive(b"abcdefgh") as source:
            for edits in (None, [(0,)], [(1, b"a", b"b")], [(0, b"")], [(0, bytearray(b"a"))],
                          [(0, None)], [(True, b"x")], [(1.0, b"x")], [(-1, b"x")], [(7, b"xy")],
                          [(0, b"xx"), (0, b"xx")], [(3, b"xx"), (1, b"yyy")]):
                with self.subTest(edits=edits), self.assertRaises((TypeError, ValueError)):
                    source.replace_many(self.out, edits)
            with self.assertRaises(RuntimeError):
                source.replace_many(self.out, abandoned())
            self.assertEqual(list(self.root.iterdir()), [self.src])
            self.out.write_bytes(b"keep")
            with self.assertRaises(FileExistsError):
                source.replace_many(self.out, [(0, b"X")])
            self.assertEqual(self.out.read_bytes(), b"keep")

    def test_corruption_is_checked_even_outside_edits(self):
        with self.archive(b"A" * SEGMENT + b"tail") as source:
            pin = source.root_sha256
        wire = bytearray(self.src.read_bytes())
        wire[-1] ^= 1
        self.src.write_bytes(wire)
        with DataArchive.open(self.src, expected=pin) as source:
            for edits in ([], [(0, b"X")], [(SEGMENT, b"new!")]):
                with self.subTest(edits=edits), self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    source.replace_many(self.out, edits)
                self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_limits(self):
        # Reuse one buffer to exercise both sides of each limit with bounded storage.
        chunk = bytes(8 * SEGMENT)
        pin = pack_chunks((chunk for _ in range(9)), self.src, size=9 * len(chunk))["root_sha256"]
        with DataArchive.open(self.src, expected=pin) as source:
            for edits in ([(0, chunk + b"x")], [(i * len(chunk), chunk) for i in range(9)],
                          ((i, b"x") for i in range(65537))):
                with self.assertRaises(ValueError):
                    source.replace_many(self.out, edits)
            self.assertFalse(self.out.exists())
            result = source.replace_many(self.out, ((i * len(chunk), chunk) for i in range(8)))
            self.assertEqual(result["changed_segments"], 0)
            result = source.replace_many(self.root / "dense.hva", ((i, b"x") for i in range(65536)))
            self.assertEqual((result["edits"], result["changed_segments"]), (65536, 1))


if __name__ == "__main__":
    unittest.main()
