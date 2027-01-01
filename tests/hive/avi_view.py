#!/usr/bin/env python3
"""Check sparse AVI indexing independently of the HVA1 transport."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive._avi import parse_avi


class Reader:
    def __init__(self, data):
        self.data = data
        self.size = len(data)
        self.reads = []

    def read(self, offset, length):
        assert 0 <= offset <= offset + length <= self.size
        self.reads.append((offset, offset + length))
        return self.data[offset:offset + length]


def chunk(tag, data):
    return struct.pack("<4sI", tag, len(data)) + data + bytes(len(data) % 2)


def fixture(*, height=-2, index="movi", tag=b"00db", codec=b"DIB ", extra=b""):
    # One pixel per row. The fourth byte is DIB padding, outside the pixel.
    frames = (bytes.fromhex("33221155 66554455"), bytes.fromhex("99887755 ccbbaa55"))
    main = struct.pack("<14I", 40000, 0, 0, 16 if index else 0, 2, 0, 1, 0, 1, 2, 0, 0, 0, 0)
    stream = struct.pack("<4s4sIHH8I4h", b"vids", codec, 0, 0, 0, 0, 1, 25, 0, 2, 8,
                         0xffffffff, 0, 0, 0, 1, 2)
    fmt = struct.pack("<IiiHHIIiiII", 40, 1, height, 1, 24, 0, 8, 0, 0, 0, 0)
    streams = chunk(b"LIST", b"strl" + chunk(b"strh", stream) + chunk(b"strf", fmt))
    headers = chunk(b"LIST", b"hdrl" + chunk(b"avih", main) + streams + extra)
    prefix = b"AVI " + headers + chunk(b"JUNK", b"x")
    movie = chunk(b"LIST", b"movi" + b"".join(chunk(tag, f) for f in frames))
    start = 8 + len(prefix) + 12
    table = b""
    if index:
        base = start if index == "file" else 4
        table = chunk(b"idx1", b"".join(struct.pack("<4sIII", tag, 16, base + i * 16, 8)
                                        for i in range(2)))
    return chunk(b"RIFF", prefix + movie + table), (start + 8, start + 24)


class AviView(unittest.TestCase):
    def test_both_origins_and_index_conventions(self):
        for height, index in ((-2, "movi"), (2, "file"), (-2, None)):
            with self.subTest(height=height, index=index):
                data, offsets = fixture(height=height, index=index)
                reader = Reader(data)
                video = parse_avi(reader)
                self.assertEqual((video.width, video.height, video.stride), (1, 2, 4))
                self.assertEqual((video.fps_num, video.fps_den), (25, 1))
                self.assertEqual(video.top_down, height < 0)
                self.assertEqual(video.offsets, offsets)
                for pos in offsets:
                    self.assertTrue(all(end <= pos or start >= pos + 8 for start, end in reader.reads))

    def test_ffmpeg_style_raw_frame_labels(self):
        data, offsets = fixture(tag=b"00dc", codec=bytes(4))
        self.assertEqual(parse_avi(Reader(data)).offsets, offsets)

    def test_inconsistent_headers_and_index(self):
        data, _ = fixture()
        for tag, offset, value in (
            (b"avih", 0, 1), (b"avih", 16, 65537), (b"avih", 24, 2),
            (b"strh", 0, b"auds"), (b"strh", 8, 0x10000), (b"strh", 20, 0),
            (b"strh", 24, 0), (b"strh", 32, 1), (b"strf", 4, 2),
            (b"strf", 8, 0), (b"strf", 12, 32 << 16 | 1), (b"strf", 16, 1),
            (b"strf", 20, 6), (b"strf", 32, 1), (b"00db", -4, 7),
            (b"idx1", 0, b"00pc"), (b"idx1", 4, 0x100), (b"idx1", 8, 0xffffffff),
            (b"idx1", 12, 9), (b"idx1", 24, 4),
        ):
            with self.subTest(tag=tag, offset=offset, value=value):
                pos = data.index(tag) + 8 + offset
                new = value if isinstance(value, bytes) else struct.pack("<I", value)
                with self.assertRaises(ValueError):
                    parse_avi(Reader(data[:pos] + new + data[pos + 4:]))

    def test_unsupported_streams_and_missing_declared_index(self):
        data, _ = fixture()
        for bad in (fixture(codec=b"MJPG")[0], fixture(tag=b"00pc")[0],
                    fixture(tag=b"01db")[0], fixture(extra=chunk(b"LIST", b"strl"))[0],
                    chunk(b"RIFF", data[8:data.index(b"idx1")]), data[:-1]):
            with self.assertRaises(ValueError):
                parse_avi(Reader(bad))


if __name__ == "__main__":
    unittest.main()
