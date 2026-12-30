"""Validate the optional QR encoder across NIL encodings and an optional independent decoder."""

from argparse import ArgumentParser
from pathlib import Path
import binascii
import struct
import subprocess
import tempfile
import zlib


PAYLOAD = "NIL-QR-FIXTURE?workspace=Project%20Example&value=read-only"
PNG = b"\x89PNG\r\n\x1a\n"


def qr_chunks(encoded):
    assert encoded.startswith(PNG)
    cursor = len(PNG)
    chunks = {}
    while cursor < len(encoded):
        length, kind = struct.unpack_from(">I4s", encoded, cursor)
        start = cursor + 8
        end = start + length
        data = encoded[start:end]
        crc, = struct.unpack_from(">I", encoded, end)
        assert crc == binascii.crc32(kind + data) and kind not in chunks
        chunks[kind] = data
        cursor = end + 4
    assert cursor == len(encoded)
    return chunks


def check_image(image, width):
    encoded = image.read_bytes()
    assert len(encoded) < 32768
    chunks = qr_chunks(encoded)
    assert list(chunks) == [b"IHDR", b"PLTE", b"IDAT", b"IEND"]
    assert struct.unpack(">IIBBBBB", chunks[b"IHDR"]) == (width, width, 1, 3, 0, 0, 0)
    assert chunks[b"PLTE"] == bytes([17, 17, 17, 255, 255, 255])
    scans = zlib.decompress(chunks[b"IDAT"])
    stride = (width + 7) // 8 + 1
    assert len(scans) == width * stride and all(value == 0 for value in scans[::stride])
    assert scans[1:stride] == b"\xff" * (stride - 1)
    grayscale = bytes((scans[y * stride + 1 + x // 8] >> (7 - x % 8)) & 1
                      for y in range(width) for x in range(width))
    assert grayscale.count(0) > width * width // 6 and grayscale[-1] == 1
    assert PAYLOAD.encode() not in encoded


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--decode", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nil-qr-png-") as folder:
        room = Path(folder)
        for flags in ([], ["--emit-binary-nil"]):
            artifact = room / "qr.nil"
            subprocess.run([args.compiler.resolve(), "--quiet", "--no-bundle", *flags,
                            "-I", args.root / "nilstd/src", "-o", artifact,
                            args.root / "tests/matrix/image/qr-png.matrix"], check=True, timeout=20)

            def run(payload, width, name):
                path = room / name
                return subprocess.run([args.interpreter.resolve(), "--no-ai", artifact,
                                       "--", path, payload, str(width)], capture_output=True, timeout=5)

            image = room / "fixture.png"
            result = run(PAYLOAD, 256, image.name)
            assert result.returncode == 0 and not result.stderr, result
            check_image(image, 256)
            if args.decode:
                from PIL import Image
                from zxingcpp import read_barcode
                decoded = read_barcode(Image.open(image).convert("RGB"))
                assert decoded and decoded.text == PAYLOAD
            trimmed = run(PAYLOAD, 3, "too-small.png")
            assert trimmed.returncode == 1 and b"too small" in trimmed.stdout
            oversized = run("x" * 2049, 256, "too-long.png")
            assert oversized.returncode == 1 and b"2048" in oversized.stdout
            assert not (room / "too-small.png").exists() and not (room / "too-long.png").exists()


if __name__ == "__main__":
    main()
