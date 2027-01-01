#!/usr/bin/env python3
"""Check AIFF and AIFF-C sample locations against independently written files."""

from pathlib import Path
import struct
import sys
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive._aiff import AiffLayout, parse_aiff

CHECK = TestCase()


class Reader:
    def __init__(self, data):
        self.data = data
        self.size = len(data)
        self.reads = []

    def read(self, offset, length):
        assert 0 <= offset <= offset + length <= self.size
        self.reads.append((offset, length))
        return self.data[offset:offset + length]


def chunk(tag, body):
    return struct.pack(">4sI", tag, len(body)) + body + bytes(len(body) % 2)


def form(*chunks, kind=b"AIFF"):
    return chunk(b"FORM", kind + b"".join(chunks))


VERSION = chunk(b"FVER", bytes.fromhex("a2805140"))
RATE = bytes.fromhex("400e ac44 0000 0000 0000")


def common(channels=1, frames=3, bits=16, rate=RATE, extra=b""):
    return chunk(b"COMM", struct.pack(">hIh", channels, frames, bits) + rate + extra)


def sound(data=bytes(6), skip=0, block=0):
    return chunk(b"SSND", struct.pack(">II", skip, block) + data)


def check_writers():
    # FFmpeg's AIFF output from three signed 8-bit samples, rescaled to the
    # indicated width. Keep the short files inline to avoid a codec dependency.
    for bits, raw in (
        (8, "464f524d0000003241494646434f4d4d000000120001000000030008400eac44000000000000"
            "53534e440000000b000000000000000000aaff00"),
        (16, "464f524d0000003441494646434f4d4d000000120001000000030010400eac44000000000000"
             "53534e440000000e00000000000000000000aa00ff00"),
        (24, "464f524d0000003841494646434f4d4d000000120001000000030018400eac44000000000000"
             "53534e44000000110000000000000000000000aa0000ff000000"),
        (32, "464f524d0000003a41494646434f4d4d000000120001000000030020400eac44000000000000"
             "53534e4400000014000000000000000000000000aa000000ff000000"),
    ):
        reader = Reader(bytes.fromhex(raw))
        layout = parse_aiff(reader)
        assert layout == AiffLayout(1, 44100, bits, 3, 54, "big", "aiff")
        assert reader.reads == [(0, 12), (12, 8), (20, 18), (38, 8), (46, 8)]
        width = bits // 8
        data = reader.data[layout.offset:layout.offset + width * layout.frames]
        samples = [int.from_bytes(data[i:i + width], layout.order, signed=True)
                   for i in range(0, len(data), width)]
        assert samples == [0, -86 << (bits - 8), -1 << (bits - 8)]

    # FFmpeg 16-bit little-endian output and CPython 3.12 aifc stereo output.
    little = bytes.fromhex(
        "464f524d00000046414946434656455200000004a2805140434f4d4d000000180001000000030010"
        "400eac44000000000000736f7774000053534e440000000e0000000000000000000000aa00ff")
    big = bytes.fromhex(
        "464f524d0000005a414946434656455200000004a2805140434f4d4d000000260002000000030010"
        "400ebb800000000000004e4f4e450e6e6f7420636f6d707265737365640053534e44000000140000"
        "0000000000001234ffff80007fff00010000")
    for data, expected, value in (
        (little, AiffLayout(1, 44100, 16, 3, 72, "little", "aifc"), -22016),
        (big, AiffLayout(2, 48000, 16, 3, 86, "big", "aifc"), -32768),
    ):
        reader = Reader(data)
        layout = parse_aiff(reader)
        assert layout == expected
        assert max(offset + length for offset, length in reader.reads) == layout.offset
        second = layout.offset + 2 * layout.channels
        assert int.from_bytes(data[second:second + 2], layout.order, signed=True) == value


def check_bounds():
    # Sound data can precede COMM. Skip unknown metadata, SSND alignment
    # bytes and block fill without reading them as samples.
    data = form(chunk(b"ANNO", b"odd"), sound(bytes(11), skip=3, block=4),
                common(extra=b"NONE\x03PCM"), VERSION, kind=b"AIFC")
    reader = Reader(data)
    assert parse_aiff(reader) == AiffLayout(1, 44100, 16, 3, 43, "big", "aifc")
    assert reader.reads[3:5] == [(32, 8), (52, 8)]
    # CPython aifc includes the odd zero pad in the SSND length.
    data = form(common(bits=8), sound(b"\0\xaa\xff\0"))
    assert parse_aiff(Reader(data)) == AiffLayout(1, 44100, 8, 3, 54, "big", "aiff")
    for rate, encoded in ((1, "3fff8000000000000000"), (4294967295, "401effffffff00000000")):
        data = form(common(rate=bytes.fromhex(encoded)), sound())
        assert parse_aiff(Reader(data)).rate == rate


def check_invalid():
    fmt, samples = common(), sound()
    good = form(fmt, samples)
    with patch("hive._aiff._MAX_CHUNKS", 1), CHECK.assertRaises(ValueError):
        parse_aiff(Reader(good))
    for data in (good[:11], good[:-1], good + b"xx", b"RIFF" + good[4:],
                 form(fmt, samples, kind=b"ILBM"), form(), form(fmt), form(samples),
                 form(fmt, samples, fmt), form(fmt, samples, samples), form(fmt, samples, VERSION),
                 form(fmt, samples, b"xx"), form(fmt, samples, b"JUNK\xff\xff\xff\xff"),
                 form(fmt, chunk(b"SSND", bytes(7))), form(fmt, sound(skip=7)),
                 form(fmt, sound(bytes(5))), form(fmt, sound(bytes(7))),
                 form(fmt, sound(bytes(9), block=4)), form(common(bits=8), sound(b"abcd")),
                 form(chunk(b"COMM", bytes(17)), samples), form(common(extra=bytes(2)), samples)):
        with CHECK.assertRaises(ValueError):
            parse_aiff(Reader(data))
    for field in (common(channels=-1), common(channels=0), common(frames=0), common(bits=12),
                  common(frames=0xffffffff)):
        with CHECK.assertRaises(ValueError):
            parse_aiff(Reader(form(field, samples)))
    for rate in (bytes(10), b"\xc0" + RATE[1:], RATE[:2] + bytes(8), RATE[:-1] + b"\x01",
                 b"\x40\x1f" + RATE[2:], b"\x7f\xff" + RATE[2:]):
        with CHECK.assertRaises(ValueError):
            parse_aiff(Reader(form(common(rate=rate), samples)))
    aifc = common(extra=b"NONE\0\0")
    for children in ((aifc, samples), (VERSION, VERSION, aifc, samples),
                     (chunk(b"FVER", bytes(4)), aifc, samples), (VERSION, fmt, samples),
                     (VERSION, common(bits=8, extra=b"sowt\0\0"), sound(bytes(3)))):
        with CHECK.assertRaises(ValueError):
            parse_aiff(Reader(form(*children, kind=b"AIFC")))
    for extra in (b"ulaw\0\0", b"NONE", b"NONE\x05a", b"NONE\0\x01", b"NONE\0\0xx"):
        with CHECK.assertRaises(ValueError):
            parse_aiff(Reader(form(VERSION, common(extra=extra), samples, kind=b"AIFC")))


if __name__ == "__main__":
    check_writers()
    check_bounds()
    check_invalid()
