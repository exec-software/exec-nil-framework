#!/usr/bin/env python3
"""Check Y4M indexing, native plane coordinates and strict framing."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive._y4m import parse_y4m


class Reader:
    def __init__(self, data):
        self.data = data
        self.size = len(data)
        self.reads = []

    def read(self, offset, length):
        assert 0 <= offset <= offset + length <= self.size
        self.reads.append((offset, offset + length))
        return self.data[offset:offset + length]


class Y4mView(unittest.TestCase):
    def test_planes_and_frame_offsets(self):
        # FFmpeg's 3x3 rawvideo layouts, including the odd subsampling edges.
        for chroma, width, height in (("420jpeg", 2, 2), ("420mpeg2", 2, 2),
                                      ("420paldv", 2, 2), ("420", 2, 2),
                                      ("422", 2, 3), ("444", 3, 3), ("mono", 0, 0)):
            with self.subTest(chroma=chroma):
                extension = "XCOLORRANGE=FULL" if chroma == "mono" else "XYSCSS=" + chroma.upper()
                header = f"YUV4MPEG2 W3 H3 F30000:1001 Ip A0:0 C{chroma} {extension}\n".encode()
                size = 9 + width * height * 2
                first, second = b"FRAME\n", b"FRAME Xtag=2\n"
                a = len(header) + len(first)
                b = a + size + len(second)
                # Newlines and frame markers inside a plane are ordinary data.
                data = header + first + b"FRAME\n" + bytes(size - 6) + second + bytes(range(size))
                reader = Reader(data)
                video = parse_y4m(reader)
                self.assertEqual((video.width, video.height, video.chroma), (3, 3, chroma))
                self.assertEqual((video.fps_num, video.fps_den), (30000, 1001))
                self.assertEqual(video.offsets, (a, b))
                for pos in video.offsets:
                    self.assertTrue(all(end <= pos or start >= pos + size for start, end in reader.reads))
                self.assertEqual(video.dimensions("Y"), (3, 3))
                self.assertEqual(video.plane(0, "Y", 2, 2), a + 8)
                self.assertEqual(video.plane(1, "Y", 0, 0), b)
                for label, start in (("U", 9), ("V", 9 + width * height)):
                    if chroma == "mono":
                        with self.assertRaises(ValueError):
                            video.plane(0, label, 0, 0)
                    else:
                        self.assertEqual(video.dimensions(label), (width, height))
                        self.assertEqual(data[video.plane(1, label, 0, 0)], start)
                        self.assertEqual(data[video.plane(1, label, width - 1, height - 1)],
                                         start + width * height - 1)

    def test_plane_coordinates(self):
        video = parse_y4m(Reader(b"YUV4MPEG2 W6 H2 F25:1 C420jpeg\nFRAME\n" + bytes(18)))
        for coords in ((-1, "Y", 0, 0), (1, "Y", 0, 0), (True, "Y", 0, 0),
                       (0, "Y", 6, 0), (0, "U", 3, 0), (0, "V", 0, 1),
                       (0, "U", -1, 0), (0, "V", 0, False), (0, "A", 0, 0)):
            with self.subTest(coords=coords), self.assertRaises(ValueError):
                video.plane(*coords)

    def test_invalid_stream_fields(self):
        for fields in (b"W1 H1 F1:1", b"H1 F1:1 Cmono", b"W1 F1:1 Cmono", b"W1 H1 Cmono",
                       b"W1 H1 F1:1 C444alpha", b"W1 H1 F1:1 C420p10", b"W1 H1 F1:1 Cmono16",
                       b"W0 H1 F1:1 Cmono", b"W+1 H1 F1:1 Cmono", b"W1 H16385 F1:1 Cmono",
                       b"W1 H1 F0:1 Cmono", b"W1 H1 F1:0 Cmono", b"W1 H1 F1:1:1 Cmono",
                       b"W1 H1 F1:1 Cmono Im", b"W1 H1 F1:1 Cmono A0:1", b"W1 H1 F1:1 Cmono H1",
                       b"W1 H1 F1:1 Cmono XYSCSS=444", b"W1 H1 F1:1 Cmono XYSCSS=MONO XYSCSS=MONO",
                       b"W1 H1 F1:1 Cmono X\xff", b"W1 H1 F1:1 Cmono X\x00", b"W1 H1 F1:1 Cmono D1",
                       b"W1 H1 F1:1 Cmono X" + b"a" * 1024):
            with self.subTest(fields=fields[:48]), self.assertRaises(ValueError):
                parse_y4m(Reader(b"YUV4MPEG2 " + fields + b"\nFRAME\n\0"))

    def test_invalid_or_incomplete_frames(self):
        header = b"YUV4MPEG2 W1 H1 F1:1 Cmono\n"
        frame = b"FRAME\n\x80"
        for data in (b"", b"YUV4MPEG1" + header[9:] + frame, header, header + b"FRAM",
                     header + b"FRAME Xtag", header + frame[:-1], header + frame + b"\n",
                     header + b"FRAME X" + bytes(128) + b"\n\0", header + b"FRAME W2\n\0",
                     header + b"FRAME XYSCSS=444\n\0", header + frame + b"FRAME\n"):
            with self.subTest(data=data[:48]), self.assertRaises(ValueError):
                parse_y4m(Reader(data))
        with patch("hive._y4m._MAX_FRAMES", 2):
            self.assertEqual(len(parse_y4m(Reader(header + frame * 2)).offsets), 2)
            with self.assertRaises(ValueError):
                parse_y4m(Reader(header + frame * 3))


if __name__ == "__main__":
    unittest.main()
