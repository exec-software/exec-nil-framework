"""Check the interpreter's zlib codec against Python's standard implementation."""

from argparse import ArgumentParser
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import zlib


def verify(args, room):
    binary = room / "zlib-stream.nil"
    run([args.compiler, "--quiet", "--no-bundle", "-I", str(args.root / "nilstd/src"),
         "--emit-binary-nil", "-o", str(binary), str(args.root / "tests/matrix/io/zlib-stream.matrix")], check=True)
    source = room / "input"
    target = room / "output"

    def invoke(operation, data, limit, succeeds=True):
        target.unlink(missing_ok=True)
        source.write_bytes(data)
        result = run([args.interpreter, "--no-ai", str(binary), "--", operation, str(source), str(target), str(limit)],
                     capture_output=True, timeout=5)
        if result.returncode == 77:
            raise SystemExit(77)
        assert result.returncode == (0 if succeeds else 1), result
        return target.read_bytes() if succeeds else b""

    data = bytes(range(256)) * 4096
    packed = invoke("compress", data, len(data))
    assert zlib.decompress(packed) == data
    for raw in (b"", data, b"\x00\x02\x01", bytes(range(256))):
        packed = zlib.compress(raw)
        assert invoke("decompress", packed, len(raw)) == raw
        if raw:
            invoke("decompress", packed, len(raw) - 1, False)
        for invalid in (packed[:-1], packed + b"trailing", packed + packed, packed[:-1] + bytes([packed[-1] ^ 128])):
            invoke("decompress", invalid, len(raw), False)
    invoke("compress", data, 1, False)
    invoke("compress", data, 64 * 1024 * 1024 + 1, False)
    assert zlib.decompress(invoke("compress", b"", 32)) == b""


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--root", type=Path, required=True)
    with TemporaryDirectory(prefix="nil-zlib-contract-") as temporary:
        verify(parser.parse_args(), Path(temporary))
