#!/usr/bin/env python3
"""Map individual bytes back to zero-based text coordinates without flattening the archive."""

import codecs
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive._text import TextIndex
from hive.archive import DataArchive, pack_chunks
from hive.views import AssetView


class ReverseText(unittest.TestCase):
    def index(self, raw):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "text.hva"
        root = pack_chunks([raw], path, size=len(raw))["root_sha256"]
        manager = DataArchive.open(path, expected=root)
        archive = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return TextIndex(AssetView(archive))

    def test_containing_scalar_and_gaps(self):
        for bom, encoding in ((b"", "utf-8"), (codecs.BOM_UTF8, "utf-8"),
                              (codecs.BOM_UTF16_LE, "utf-16-le"),
                              (codecs.BOM_UTF16_BE, "utf-16-be")):
            for prefix in range(1, 14):
                with self.subTest(encoding=encoding, prefix=prefix), patch("hive._text._BLOCK", 13):
                    lines = ["q" * prefix + "🌊", "", "\ufeff水e\u0301", "🥝\x00", "z"]
                    endings = ["\r\n", "\r", "\n", "\r\n", ""]
                    raw = bytearray(bom)
                    expected = [None] * len(bom)
                    for line, (text, ending) in enumerate(zip(lines, endings)):
                        for col, scalar in enumerate(text):
                            encoded = scalar.encode(encoding)
                            raw.extend(encoded)
                            expected.extend([(line, col)] * len(encoded))
                        raw.extend(ending.encode(encoding))
                        expected.extend([None] * len(ending.encode(encoding)))
                    index = self.index(bytes(raw))
                    # Seek past the two cached blocks, then walk back across them.
                    for offset in reversed(range(len(raw))):
                        coord = index.at(offset)
                        self.assertEqual(coord, expected[offset])
                        if coord is not None:
                            start, codec = index.locate(*coord, 1)
                            self.assertLessEqual(start, offset)
                            self.assertLess(offset, start + codec.width)

    def test_stride_and_archive_boundaries(self):
        mib = 1 << 20
        prefix = "a" * 1023 + "水🌊"
        raw = prefix.encode().ljust(mib - 1, b".") + "🌊\r\n".encode() + b"b" * mib
        index = self.index(raw)
        col = mib - 1 - (len(prefix.encode()) - len(prefix))
        for byte in range(mib - 1, mib + 3):
            self.assertEqual(index.at(byte), (0, col))
        for byte in range(1023, 1030):
            self.assertEqual(index.at(byte), (0, 1023 if byte < 1026 else 1024))
        self.assertEqual(index.at(len(raw) - 1), (1, mib - 1))
        self.assertEqual(index.at(1), (0, 1))

    def test_lazy_validation_and_offsets(self):
        with patch("hive._text._BLOCK", 12):
            index = self.index(b"a" * 12 + b"\xff")
            self.assertEqual(index.at(11), (0, 11))
            with self.assertRaises(UnicodeDecodeError):
                index.at(12)
            self.assertEqual(index.at(0), (0, 0))
        for raw in (b"", b"A", codecs.BOM_UTF8):
            index = self.index(raw)
            for offset in (-1, len(raw), True, False, 0.0, None):
                with self.assertRaises(ValueError):
                    index.at(offset)
        for raw in (b"\xf0\x90", b"\xc0\x80", b"\xff\xfe\x00\xd8", b"\xfe\xff\x00"):
            with self.assertRaises(UnicodeDecodeError):
                self.index(raw).at(len(raw) - 1)


if __name__ == "__main__":
    unittest.main()
