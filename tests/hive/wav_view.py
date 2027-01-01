#!/usr/bin/env python3
"""Verify RIFF bounds and integer PCM addressing without audio dependencies."""

from io import BytesIO
from pathlib import Path
import struct
import sys
from unittest import TestCase
from unittest.mock import patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive._riff import WaveLayout, chunks, form_end, parse_wav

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


def chunk(tag, payload):
    return struct.pack("<4sI", tag, len(payload)) + payload + bytes(len(payload) % 2)


def riff(*children):
    return chunk(b"RIFF", b"WAVE" + b"".join(children))


def check_layout():
    # Compare against an independent writer for each width and varied channel counts.
    for width, channels in ((1, 1), (2, 2), (3, 6), (4, 3)):
        output = BytesIO()
        with wave.open(output, "wb") as wav:
            wav.setparams((channels, width, 44100, 0, "NONE", ""))
            wav.writeframes(bytes(10 * width * channels))
        reader = Reader(output.getvalue())
        assert parse_wav(reader) == WaveLayout(channels, 44100, width * 8, 10, 44)
        assert reader.reads == [(0, 12), (12, 8), (20, 16), (36, 8)]

    header = struct.pack("<HHIIHH", 1, 1, 48000, 48000, 1, 8)
    body = riff(chunk(b"JUNK", b"abc"), chunk(b"fmt ", header + bytes(2)),
                chunk(b"data", b"\x00\x80\xff"), chunk(b"LIST", b"INFO"))
    reader = Reader(body)
    assert parse_wav(reader) == WaveLayout(1, 48000, 8, 3, 58)
    assert reader.reads[-1] == (62, 8)  # Check trailing chunks, skipping the odd sample pad.
    end = form_end(reader, b"WAVE")
    assert list(chunks(reader, 12, end)) == [
        (b"JUNK", 20, 3), (b"fmt ", 32, 18), (b"data", 58, 3), (b"LIST", 70, 4)]
    with CHECK.assertRaises(ValueError):
        form_end(reader, b"AVI ")
    for start, stop in ((-2, end), (12, end + 2), (13, end), (12, 21), (20, 12),
                        (12, 16), (12, 22)):
        with CHECK.assertRaises(ValueError):
            list(chunks(reader, start, stop))
    with patch("hive._riff._MAX_CHUNKS", 3), CHECK.assertRaises(ValueError):
        list(chunks(reader, 12, end))


def check_invalid():
    fields = (1, 2, 48000, 192000, 4, 16)
    header = struct.pack("<HHIIHH", *fields)
    fmt = chunk(b"fmt ", header)
    data = chunk(b"data", bytes(4))
    good = riff(fmt, data)
    for bad in (good[:11], good[:-1], good + b"xx", b"RF64" + good[4:],
                good[:4] + b"\xff" * 4 + good[8:], riff(), riff(fmt), riff(data),
                riff(data, fmt), riff(fmt, data, fmt), riff(fmt, data, data),
                riff(fmt, chunk(b"data", b"")), riff(fmt, chunk(b"data", b"abc")),
                riff(fmt, data, b"xx"), riff(fmt, data, b"JUNK\xff\xff\xff\xff"),
                riff(chunk(b"JUNK", b"") * 16383, fmt, data)):
        with CHECK.assertRaises(ValueError):
            parse_wav(Reader(bad))
    for payload in (header[:-1], header + b"x", header + b"\x01\x00", header + bytes(24)):
        with CHECK.assertRaises(ValueError):
            parse_wav(Reader(riff(chunk(b"fmt ", payload), data)))
    for index, value in ((0, 3), (0, 65534), (1, 0), (2, 0), (3, 191999), (4, 3), (5, 12)):
        changed = list(fields)
        changed[index] = value
        with CHECK.assertRaises(ValueError):
            parse_wav(Reader(riff(chunk(b"fmt ", struct.pack("<HHIIHH", *changed)), data)))


if __name__ == "__main__":
    check_layout()
    check_invalid()
