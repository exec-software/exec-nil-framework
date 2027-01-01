#!/usr/bin/env python3
"""Check Unicode coordinates, streaming edits and watchpoint moves at real boundaries."""

import codecs
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive.archive import DataArchive, pack_chunks
from hive.views import AssetView

MIB = 1 << 20


class TextView(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.serial = 0

    def path(self):
        self.serial += 1
        return self.directory / f"{self.serial}.hva"

    def open(self, path, root):
        manager = DataArchive.open(path, expected=root)
        archive = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return AssetView(archive)

    def view(self, raw):
        path = self.path()
        pin = pack_chunks([raw], path, size=len(raw))["root_sha256"]
        return self.open(path, pin)

    def test_scripts_terminators_and_undo(self):
        for bom, name in ((b"", "utf-8"), (codecs.BOM_UTF8, "utf-8"),
                          (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be")):
            text = "a\r\n\r水e\u0301🌊\nZ\x00\r"
            raw = bom + text.encode(name)
            view = self.view(raw)
            self.assertEqual(view.text(3, 1).value, "\x00")
            self.assertEqual(view.text(2, 1, 2).value, "e\u0301")
            self.assertEqual(view.text(0, 0).offset, len(bom))
            old = view.text(2, 3)
            self.assertEqual(old.raw, "🌊".encode(name))
            dest = self.path()
            receipt = old.replace(dest, "波光")
            self.assertEqual(receipt["after_selector"]["count"], 2)
            new = self.open(dest, receipt["root_sha256"])
            self.assertEqual(new.read(0, new.size), bom + text.replace("🌊", "波光").encode(name))
            changed = new.text(2, 3, 2)
            self.assertTrue(old.watch(changed)["changed"])
            shifted = view.text(3, 0).watch(new.text(3, 0))
            self.assertFalse(shifted["changed"])
            self.assertEqual(shifted["moved"], len(changed.raw) != len(old.raw))
            self.assertEqual(changed.replace(self.path(), "🌊")["root_sha256"], view.archive.root_sha256)
            for args in [(1, 0), (0, 1), (0, 2), (0, 4), (2, 3, 2), (3, 2), (4, 0),
                         (0, True), (2, -1), (0, 0, 0), (0, 0, 1025), (False, 0)]:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    view.text(*args)
            for value in ("\ud800", "", "x\ny", "x\r", "x" * 1025, 9):
                path = self.path()
                with self.assertRaises(ValueError):
                    old.replace(path, value)
                self.assertFalse(path.exists())

    def test_checkpoints_and_segments(self):
        # A four-byte scalar crosses an HVD1 page, a segment and a decoder block.
        raw = b"a" * (MIB - 1) + "🌊".encode() + b"Z\r\n" + b"c" * (MIB * 2) + b"!"
        view = self.view(raw)
        with patch.object(view.archive, "segment", wraps=view.archive.segment) as verified:
            view = AssetView(view.archive)
            selection = view.text(0, MIB - 1)
            self.assertEqual(selection.value, "🌊")
            self.assertEqual(view.text(0, MIB - 3, 4).value, "aa🌊Z")
            self.assertEqual([loc["length"] for loc in selection.describe()["locations"]], [1, 3])
            self.assertEqual(verified.call_count, 2)
            self.assertEqual(view.text(1, MIB * 2).value, "!")
            self.assertEqual(view.text(0, 0).value, "a")
        path = self.path()
        changed = self.open(path, selection.replace(path, "T")["root_sha256"])
        self.assertTrue(view.text(1, 0).watch(changed.text(1, 0))["moved"])
        self.assertEqual(changed.text(0, MIB - 1).replace(self.path(), "🌊")["root_sha256"],
                         view.archive.root_sha256)
        with self.assertRaises(ValueError):
            view.text(0, 0).watch(view.text(0, 1))
        with self.assertRaises(ValueError):
            view.text(0, 0).replay(view.text(0, 0))

    def test_split_decoding(self):
        with patch("hive._text._BLOCK", 12):
            for encoding, bom in (("utf-8", b""), ("utf-16-le", codecs.BOM_UTF16_LE),
                                  ("utf-16-be", codecs.BOM_UTF16_BE)):
                for prefix in range(1, 14):
                    text = "a" * prefix + "\r\n🌅x\ry\n🐝"
                    view = self.view(bom + text.encode(encoding))
                    self.assertEqual(view.text(3, 0).value, "🐝")
                    self.assertEqual(view.text(1, 0, 2).value, "🌅x")
                    self.assertEqual(view.text(2, 0).value, "y")
                    self.assertEqual(view.text(0, prefix - 1).value, "a")
                    with self.assertRaises(ValueError):
                        view.text(0, prefix)

    def test_invalid_unicode_never_publishes(self):
        for raw in (b"", b"\xef\xbb\xbf", b"\xc0\x80", b"\xf0\x90",
                    b"\xff\xfe\x00\xd8", b"\xfe\xff\x00"):
            with self.assertRaises(ValueError):
                self.view(raw).text(0, 0)
        view = self.view(b"x" * MIB + b"\xff")
        start = view.text(0, 0)
        output = self.path()
        with self.assertRaises(UnicodeDecodeError):
            start.replace(output, "Z")
        self.assertFalse(output.exists())
        with self.assertRaises(ValueError):
            self.view(b"a").text(0, 0).replace(output, "\ufeff")

    def test_binary_splice(self):
        for raw, pos, remove, insert in ((b"", 0, 0, b"abc"), (b"abc", 3, 0, b"def"),
                                         (b"abc", 0, 3, b""), (b"abcd", 1, 2, b"xyz"),
                                         (bytes(2 * MIB), MIB, MIB, b"!")):
            view, path = self.view(raw), self.path()
            edited = view.archive.splice(path, pos, remove, insert)
            expected = self.view(raw[:pos] + insert + raw[pos + remove:])
            self.assertEqual(edited["root_sha256"], expected.archive.root_sha256)
            with self.assertRaises(FileExistsError):
                view.archive.splice(path, pos, remove, insert)


if __name__ == "__main__":
    unittest.main()
