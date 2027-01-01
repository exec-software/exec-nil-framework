#!/usr/bin/env python3
"""Compare borrowed HVA1 snapshots with the ordinary file publisher."""

import gc
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import weakref

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive.archive import DataArchive, pack_chunks
from hive.data import DataGraph

SEGMENT = 1 << 20


class ArchiveOverlay(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="archive overlay ")
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = self.folder / "source.hva"

    def archive(self, raw):
        receipt = pack_chunks([raw], self.source, size=len(raw))
        return DataArchive.open(self.source, expected=receipt["root_sha256"])

    def test_lazy_cross_segment_patch_matches_publication(self):
        raw = b"a" * (2 * SEGMENT) + b"b" * SEGMENT + b"tail"
        edits = [(2 * SEGMENT + 18, b"z"), (2 * SEGMENT - 2, b"12345"), (SEGMENT, b"x")]
        expected = bytearray(raw)
        for offset, data in edits:
            expected[offset:offset + len(data)] = data
        with self.archive(raw) as archive:
            with patch("hive.archive._stage", side_effect=AssertionError("unexpected publication")), \
                    patch.object(archive, "segment", wraps=archive.segment) as read, \
                    patch.object(DataGraph, "pack", wraps=DataGraph.pack) as pack:
                current = archive.overlay(iter(edits))
                self.assertEqual([call.args[0] for call in read.call_args_list], [1, 2])
                self.assertEqual(pack.call_count, 2)
                self.assertEqual(current.read(2 * SEGMENT - 2, 5), b"12345")
                self.assertEqual(read.call_count, 2)
                self.assertEqual(current.read(3 * SEGMENT, 4), b"tail")
                self.assertEqual(read.call_args.args, (3,))
            self.assertEqual(archive.read(0, len(raw)), raw)
            self.assertEqual(current.verify(), sha256(expected).hexdigest())
            self.assertEqual(archive.diff(current), dict(changed=[1, 2], total=2, truncated=False))
            batch = self.folder / "batch.hva"
            receipt = archive.replace_many(batch, edits)
            full = self.folder / "full.hva"
            pack_chunks([bytes(expected)], full, size=len(expected))
            self.assertEqual(full.read_bytes(), batch.read_bytes())
            self.assertEqual(b"".join(current.wire_chunks()), full.read_bytes())
            with DataArchive.open(batch, expected=receipt["root_sha256"]) as frozen:
                self.assertEqual(current.summary(), frozen.summary())
                for offset in (0, SEGMENT, 2 * SEGMENT, len(raw) - 1):
                    self.assertEqual(current.locate(offset), frozen.locate(offset))
            current.export(self.folder / "export.bin")
            self.assertEqual((self.folder / "export.bin").read_bytes(), expected)

    def test_aliasing_and_reverting(self):
        block = b"A" * SEGMENT
        with self.archive(block * 2 + b"B" * SEGMENT) as source:
            # The first two original positions alias. Editing only one must preserve the other.
            first = source.overlay([(0, b"*")])
            self.assertEqual(first.summary()["payloads"], 3)
            second = first.overlay([(SEGMENT, b"*")])
            self.assertEqual(second.summary()["payloads"], 2)
            self.assertIs(second.segment(0), second.segment(1))
            self.assertEqual(first.read(SEGMENT, 1), b"A")
            self.assertIs(second.overlay([(0, b"*")]), second)
            third = second.overlay([(2 * SEGMENT, b"*" + block[1:])])
            self.assertEqual(third.summary()["payloads"], 1)
            self.assertEqual(third.locate(0)["wire_byte"], third.locate(2 * SEGMENT)["wire_byte"])
            self.assertIs(second.overlay([(0, b"A"), (SEGMENT, b"A")]), source)
            # A disk replacement of the overlay must publish its current data.
            path = self.folder / "again.hva"
            third.replace(path, SEGMENT + 1, b"!")
            self.assertEqual(path.read_bytes(), b"".join(third.overlay([(SEGMENT + 1, b"!")]).wire_chunks()))

    def test_snapshots_do_not_retain_discarded_history(self):
        with self.archive(b"old") as source:
            refs = []
            current = source
            for i in range(100):
                current = current.overlay([(0, bytes([i]))])
                refs.append((weakref.ref(current), weakref.ref(current.segment(0))))
            gc.collect()
            self.assertTrue(all(snapshot() is None and leaf() is None for snapshot, leaf in refs[:-1]))
            self.assertEqual(current.read(0, 3), b"cld")
            self.assertEqual(source.read(0, 3), b"old")

    def test_validate_whole_batch_before_reading(self):
        with self.archive(b"12345") as source, patch.object(source, "segment") as load:
            self.assertIs(source.overlay([]), source)
            for edits in ([(0, b"abc"), (2, b"!")], [(0, b""), (2, b"b")],
                          [(False, b"!")], [(5, b"?")], [(-1, b"z")], [(0, bytearray(b"?"))]):
                with self.subTest(edits=edits), self.assertRaises(ValueError):
                    source.overlay(edits)
            load.assert_not_called()
        empty = self.folder / "empty.hva"
        pin = pack_chunks([], empty, size=0)["root_sha256"]
        with DataArchive.open(empty, expected=pin) as source:
            self.assertIs(source.overlay([]), source)
            with self.assertRaises(ValueError):
                source.overlay([(0, b"?")])

    def test_size_cap(self):
        block = b"A" * SEGMENT
        for count in (64, 65):
            path = self.folder / str(count)
            pin = pack_chunks((block for _ in range(count)), path, size=count * SEGMENT)["root_sha256"]
            with DataArchive.open(path, expected=pin) as source:
                if count == 64:
                    new = source.overlay([(source.size - 1, b"Z")])
                    self.assertEqual(new.read(new.size - 1, 1), b"Z")
                else:
                    with self.assertRaisesRegex(ValueError, "64 MiB"):
                        source.overlay([(0, b"Z")])

    def test_corrupt_leaf_fails_only_when_referenced(self):
        with self.archive(b"A" * SEGMENT + b"tail") as source:
            pin = source.root_sha256
        wire = bytearray(self.source.read_bytes())
        wire[-1] ^= 1
        self.source.write_bytes(wire)
        with DataArchive.open(self.source, expected=pin) as source:
            overlay = source.overlay([(1, b"B")])
            self.assertEqual(overlay.read(0, 2), b"AB")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                overlay.verify()
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                overlay.overlay([(SEGMENT, b"tail")])
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                list(overlay.wire_chunks())


if __name__ == "__main__":
    unittest.main()
