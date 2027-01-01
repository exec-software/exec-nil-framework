#!/usr/bin/env python3
"""Invert typed selections at every byte, including gaps between values."""

import codecs
from contextlib import contextmanager
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE)]
from aiff_view import VERSION, common, form, sound
from avi_view import fixture
from wav_view import chunk, riff
from hive._avi import video_headers
from hive.archive import DataArchive, pack_chunks
from hive.views import AssetView


@contextmanager
def opened(raw):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "asset.hva"
        receipt = pack_chunks([raw], path, size=len(raw))
        with DataArchive.open(path, expected=receipt["root_sha256"]) as archive:
            yield AssetView(archive)


class AssetCoordinates(unittest.TestCase):
    def check_inverse(self, view, kind, selections, **options):
        # Exhaust the small fixtures so every header, alignment byte, inter-frame
        # marker and trailing index must return None, even after a cached lookup.
        expected = [None] * view.size
        for cell in selections:
            for pos in range(cell.offset, cell.offset + len(cell.raw)):
                self.assertIsNone(expected[pos])
                expected[pos] = cell
        for pos, cell in enumerate(expected):
            self.assertEqual(view.at(pos, kind, **options), cell, (kind, pos))

    def test_at_cli(self):
        import contextlib
        import io
        import json
        from hive.views import main

        with TemporaryDirectory() as folder:
            path = Path(folder) / "raw.hva"
            raw = "🌊\n".encode()
            pin = pack_chunks([raw], path, size=len(raw))["root_sha256"]
            for offset in (2, 4):
                stream = io.StringIO()
                with contextlib.redirect_stdout(stream):
                    self.assertEqual(main(["at", str(path), "--kind", "text", "--expect-root", pin,
                                           "--offset", str(offset)]), 0)
                report = json.loads(stream.getvalue())
                self.assertEqual(report["offset"], offset)
                if offset == 2:
                    self.assertEqual(report["selection"]["value"], "🌊")
                else:
                    self.assertIsNone(report["selection"])

    def test_text(self):
        for bom, codec in ((b"", "utf-8"), (codecs.BOM_UTF16_BE, "utf-16-be")):
            with self.subTest(codec=codec), opened(bom + "水🌊\r\nZ".encode(codec)) as view:
                self.check_inverse(view, "text", [view.text(0, 0), view.text(0, 1), view.text(1, 0)])

    def test_interleaved_samples(self):
        fmt = struct.pack("<HHIIHH", 1, 2, 48000, 288000, 6, 24)
        data = bytes(range(18))
        wav = riff(chunk(b"fmt ", fmt), chunk(b"data", data), chunk(b"LIST", b"INFO"))
        # SSND with three leading alignment bytes and two bytes of block fill.
        aiff = form(sound(b"abc" + data + bytes(2), skip=3, block=4), common(channels=2, bits=24))
        aifc = form(VERSION, common(channels=2, extra=b"sowt\x00\x00"), sound(data[:12]), kind=b"AIFC")
        for raw in (wav, aiff, aifc):
            with self.subTest(container=raw[8:12]), opened(raw) as view:
                self.check_inverse(view, "sample", (view.sample(i, c) for i in range(3) for c in range(2)))
        fmt = struct.pack("<HHIIHH", 1, 1, 8000, 8000, 1, 8)
        with opened(riff(chunk(b"fmt ", fmt), chunk(b"data", b"abc"))) as view:
            self.check_inverse(view, "sample", (view.sample(i, 0) for i in range(3)))

    def test_dib_origins_and_padding(self):
        for height in (-2, 2):
            raw, starts = fixture(height=height)
            with self.subTest(height=height), opened(raw) as view:
                self.assertEqual(view.pixel(1, 0, 0).offset, starts[1] + (4 if height > 0 else 0))
                self.check_inverse(view, "pixel", (view.pixel(i, 0, y) for i in range(2) for y in range(2)))
        # Three pixels followed by three padding bytes. The pad must not become a fourth pixel.
        _, header, frame, stride, index = video_headers(3, 2, 1, 24)
        with opened(header + frame + bytes(stride * 2) + index) as view:
            self.check_inverse(view, "pixel", (view.pixel(0, x, y) for y in range(2) for x in range(3)))

    def test_plane_boundaries(self):
        for chroma, w, h in (("mono", 0, 0), ("420jpeg", 2, 2), ("422", 2, 3), ("444", 3, 3)):
            header = f"YUV4MPEG2 W3 H3 F25:1 C{chroma}\n".encode()
            samples = bytes(range(9 + 2 * w * h))
            raw = header + b"FRAME\n" + samples + b"FRAME Xtag=2\n" + samples
            with self.subTest(chroma=chroma), opened(raw) as view:
                planes = (("Y", 3, 3), ("U", w, h), ("V", w, h))
                self.check_inverse(view, "plane", (view.plane(i, p, x, y) for i in range(2)
                                                   for p, width, height in planes
                                                   for y in range(height) for x in range(width)))

    def test_prefixed_records(self):
        layout = "tag:u8,n:i24le,color:bgr24"
        with opened(b"abc" + bytes(range(14))) as view:
            fields = (view.field(layout, i, key, start=3) for i in range(2) for key in ("tag", "n", "color"))
            self.check_inverse(view, "field", fields, layout=layout, start=3)
            with self.assertRaises(ValueError):  # incomplete last record
                view.at(2, "field", layout=layout, start=2)

    def test_invalid_requests(self):
        with opened(b"abc") as view:
            for pos in (-1, True, 1.0, view.size):
                with self.subTest(pos=pos), self.assertRaises(ValueError):
                    view.at(pos, "text")
            for kind, opts in (("unknown", {}), ("text", dict(layout="x:u8")), ("text", dict(start=1)),
                               ("field", {}), ("field", dict(layout="x:u8", start=-1)),
                               ("field", dict(layout="x:u8", start=4)), ("field", dict(layout="x:i7"))):
                with self.subTest(kind=kind, opts=opts), self.assertRaises(ValueError):
                    view.at(0, kind, **opts)
            for kind in ("sample", "pixel", "plane"):
                with self.subTest(kind=kind), self.assertRaises(ValueError):
                    view.at(0, kind)


if __name__ == "__main__":
    unittest.main()
