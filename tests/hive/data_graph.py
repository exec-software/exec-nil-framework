#!/usr/bin/env python3
"""Check HVD1 spans, sealed CLI, three frontend readers and live asset replay."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from unittest import TestCase
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from hive import Graph, link
from hive.data import DataGraph
from hive_sdk import write_hive_zip

CHECK = TestCase()
ROW = bytes.fromhex("332211c0b0a0")
OTHER = bytes.fromhex("ffffff000000")
IMAGE = DataGraph.bgr24(2, 3, ROW + OTHER + ROW)
PIN = "ae95aa53f918a57d58a96ed091faba5826e905e03fac63c92ec487582e38fbc2"
WIRE = bytes.fromhex("4856443103000000020000000300000012000000000000000100000000000000") + ROW + OTHER


def invalid():
    yield from (WIRE[:n] for n in range(len(WIRE)))
    yield WIRE + b"!"
    for offset, value in ((0, 0), (4, 4), (8, 0), (8, 16385), (12, 0xffffffff),
                          (16, 17), (20, 1), (24, 2), (28, 3), (28, 0xffffffff)):
        yield WIRE[:offset] + struct.pack("<I", value) + WIRE[offset + 4:]
    yield struct.pack("<4sIIII", b"HVD1", 3, 1024, 4096, 3 * 1024 * 4096)


def check_graph():
    assert bytes(IMAGE) == WIRE and IMAGE.sha256 == PIN
    assert IMAGE == DataGraph.decode(WIRE, expected=PIN)
    assert IMAGE.pixel(0, 2) == dict(x=0, y=2, row=2, span=2, payload=0,
                                     offset=12, wire_offset=32, rgb="112233")
    assert IMAGE.inspect(0)["users"] == [0, 2] and IMAGE.inspect(2, limit=1)["truncated"]
    assert IMAGE.replace(2, ROW) is IMAGE
    edited = IMAGE.replace(2, OTHER)
    assert edited.raw() == ROW + OTHER * 2 and IMAGE.raw() == ROW + OTHER + ROW
    assert IMAGE.diff(edited) == dict(total=1, changed=[2], truncated=False)
    assert IMAGE.diff(edited, limit=0) == dict(total=1, changed=[], truncated=True)
    # A new payload need not be unique. Edges identify physical storage.
    duplicate = DataGraph.decode(WIRE[:28] + struct.pack("<I", 2) + WIRE[32:] + ROW)
    assert duplicate.sha256 != PIN and not IMAGE.diff(duplicate)["total"]
    for bad in invalid():
        with CHECK.assertRaises(ValueError):
            DataGraph.decode(bad, expected=hashlib.sha256(bad).hexdigest())
    for pin in ("", PIN.upper(), PIN[:-1], "0" * 64):
        with CHECK.assertRaises(ValueError):
            DataGraph.decode(WIRE, expected=pin)
    for op, args in ((IMAGE.pixel, (-1, 0)), (IMAGE.pixel, (2, 0)), (IMAGE.pixel, (1, 3)),
                     (IMAGE.replace, (0, b"")), (IMAGE.span, (True,)), (IMAGE.inspect, (-1,))):
        with CHECK.assertRaises(ValueError):
            op(*args)
    text = b"a" * 4095 + "🌊\0".encode()
    utf = DataGraph.pack(text, kind="utf8")
    assert DataGraph.decode(bytes(utf)).raw() == text
    with CHECK.assertRaises(UnicodeError):
        utf.replace(1, b"x" * 4)
    with CHECK.assertRaises(UnicodeError):
        DataGraph.pack(b"\xff", kind="utf8")
    empty = DataGraph.pack(b"")
    for size in (0, 1, 4095, 4096, 4097, 8192, 8193, 8 * 1024 * 1024):
        page = DataGraph.pack(b"z" * size)
        assert page.raw() == b"z" * size
        assert empty.diff(page)["total"] == (size + 4095) // 4096
    with CHECK.assertRaises(ValueError):
        DataGraph.pack(b"z" * (8 * 1024 * 1024 + 1))
    # The last short page must not alias a longer one.
    short = bytes(DataGraph.pack(b"x" * 4097))
    with CHECK.assertRaises(ValueError):
        DataGraph.decode(short[:24] + bytes(4) + short[28:-1])


def check_images():
    tga = bytes.fromhex("000002000000000000000000020003001820") + ROW + OTHER + ROW
    assert IMAGE.tga() == tga and DataGraph.from_tga(tga) == IMAGE
    for bad in (tga[:17], tga[:-1], tga + b"!", tga[:17] + b"\0" + tga[18:],
                tga[:2] + b"\x0a" + tga[3:], tga[:16] + b"\x20" + tga[17:]):
        with CHECK.assertRaises(ValueError):
            DataGraph.from_tga(bad)
    assert DataGraph.from_png(IMAGE.png()) == IMAGE
    # Independent RGB fixture with filters None, Sub, Up, Average and Paeth.
    # Split the zlib header between two consecutive IDAT chunks.
    scanlines = bytes.fromhex("00112233a0b0c0 01fafbfc0d0e0f 02172025101328 0380808080fef7 04d49128009ff8")
    expected = bytes.fromhex("332211c0b0a0 fcfbfa0b0907 211b11331c17 908d885852cf b81e5c88bd88")
    compressed = zlib.compress(scanlines)

    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))

    def fixture(data=compressed, *, color=2, interlace=0, width=2, extra=b""):
        header = struct.pack(">IIBBBBB", width, 5, 8, color, 0, 0, interlace)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", data[:1])
                + extra + chunk(b"IDAT", data[1:]) + chunk(b"IEND", b""))

    png = fixture()
    assert DataGraph.from_png(png) == DataGraph.bgr24(2, 5, expected)
    for bad in (png[1:], png[:-1], png + b"!", png[:-1] + b"\0", fixture(color=6),
                fixture(interlace=1), fixture(width=0), fixture(width=16385),
                fixture(extra=chunk(b"tEXt", b"key\0value")), fixture(compressed[:-1]),
                fixture(compressed + zlib.compress(b"")), fixture(zlib.compress(scanlines[:-1])),
                fixture(zlib.compress(scanlines + b"!")), fixture(zlib.compress(b"\5" + scanlines[1:]))):
        with CHECK.assertRaises(ValueError):
            DataGraph.from_png(bad)

    edited = IMAGE.with_pixel(1, 2, "DeAf70")
    assert edited.raw() == ROW + OTHER + ROW[:3] + bytes.fromhex("70afde")
    assert edited.pixel(1, 2)["rgb"] == "deaf70" and IMAGE.diff(edited)["changed"] == [2]
    assert IMAGE.inspect(0)["users"] == [0, 2] and edited.inspect(0)["users"] == [0]
    assert edited.with_pixel(1, 2, "a0b0c0") == IMAGE
    assert DataGraph.from_png(edited.png()) == DataGraph.from_tga(edited.tga()) == edited
    for rgb in ("abc", "#ffcc00", "01234567", "zzzzzz", "aa bb cc", "11 223"):
        with CHECK.assertRaises(ValueError):
            IMAGE.with_pixel(0, 0, rgb)
    for x, y in ((-1, 0), (2, 0), (1, 3), (True, 1)):
        with CHECK.assertRaises(ValueError):
            IMAGE.with_pixel(x, y, "000000")
    with CHECK.assertRaises(ValueError):
        DataGraph.pack(ROW).with_pixel(0, 0, "ffffff")


def check_cli(root, sdk, tools):
    archive = sdk / "hive.zip"
    write_hive_zip(ROOT, archive)
    env = dict(os.environ, NIL_SDK=str(sdk), PYTHONPATH=str(archive))

    def cli(*args, reject=False):
        result = subprocess.run([sys.executable, "-BS", "-m", "hive.data", *args],
                                cwd=root, env=env, capture_output=True, timeout=60)
        if reject:
            assert result.returncode == 1 and not result.stdout and json.loads(result.stderr)["error"], result
        else:
            assert result.returncode == 0 and not result.stderr, result
            return json.loads(result.stdout)

    (root / "pixels").write_bytes(IMAGE.raw())
    info = cli("pack", "pixels", "--kind", "bgr24", "--width", "2", "--height", "3", "-o", "a.hvd")
    assert info["sha256"] == PIN and (root / "a.hvd").read_bytes() == WIRE
    assert cli("inspect", "a.hvd", "--pixel", "0", "2")["pixel"] == IMAGE.pixel(0, 2)
    assert cli("inspect", "a.hvd", "--span", "2")["node"]["users"] == [0, 2]
    location = cli("inspect", "a.hvd", "--offset", "13")["node"]
    assert (location["span"], location["within"], location["wire_byte"]) == (2, 1, 33)
    cli("export", "a.hvd", "--format", "raw", "--span", "1", "-o", "row")
    assert (root / "row").read_bytes() == OTHER
    change = ["replace", "a.hvd", "--span", "2", "--from-file", "row", "-o", "b.hvd"]
    cli(*change, "--expect", "0" * 64, reject=True)
    assert not (root / "b.hvd").exists()
    updated = cli(*change, "--expect", PIN)["sha256"]
    assert cli("diff", "a.hvd", "b.hvd")["diff"]["changed"] == [2]
    cli("export", "a.hvd", "--format", "raw", "-o", "b.hvd", reject=True)
    assert DataGraph.load(root / "b.hvd", expected=updated).span(2) == OTHER
    cli("export", "a.hvd", "--format", "png", "--expect", PIN, "-o", "a.png")
    png = (root / "a.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    chunks = {}
    pos = 8
    while pos < len(png):
        length, name = struct.unpack_from(">I4s", png, pos)
        end = pos + 8 + length
        assert zlib.crc32(png[pos + 4:end]) == struct.unpack_from(">I", png, end)[0]
        chunks[name] = png[pos + 8:end]
        pos = end + 4
    assert list(chunks) == [b"IHDR", b"IDAT", b"IEND"] and pos == len(png)
    assert chunks[b"IHDR"] == struct.pack(">IIBBBBB", 2, 3, 8, 2, 0, 0, 0)
    assert zlib.decompress(chunks[b"IDAT"]) == bytes.fromhex("00112233a0b0c000ffffff00000000112233a0b0c0")
    cli("export", "a.hvd", "--format", "tga", "--expect", PIN, "-o", "a.tga")
    assert (root / "a.tga").read_bytes() == IMAGE.tga()
    for kind in ("png", "tga"):
        out = kind + ".hvd"
        assert cli("pack", "a." + kind, "--kind", kind, "-o", out)["sha256"] == PIN
        assert (root / out).read_bytes() == WIRE
        cli("pack", "pixels", "--kind", kind, "-o", "bad", reject=True)
        assert not (root / "bad").exists()
    change = ["set-pixel", "a.hvd", "--pixel", "1", "2", "--rgb", "DeAf70"]
    cli(*change, "--expect", updated, "-o", "edited.hvd", reject=True)
    assert not (root / "edited.hvd").exists()
    cli(*change, "--expect", PIN, "-o", "a.hvd", reject=True)
    assert (root / "a.hvd").read_bytes() == WIRE
    result = cli(*change, "--expect", PIN, "-o", "edited.hvd")
    assert DataGraph.load(root / "edited.hvd", expected=result["sha256"]) == IMAGE.with_pixel(1, 2, "deaf70")
    for kind, fmt, data in (("utf8", "txt", "café\n波\0".encode()), ("bytes", "raw", bytes(range(256)))):
        (root / kind).write_bytes(data)
        cli("pack", kind, "--kind", kind, "-o", kind + ".hvd")
        cli("export", kind + ".hvd", "--format", fmt, "-o", fmt)
        assert (root / fmt).read_bytes() == data
        cli("export", kind + ".hvd", "--format", "png", "-o", "bad", reject=True)
    if sys.platform in ("linux", "darwin"):
        for name, tool in tools.items():
            (sdk / ("nil" + name)).symlink_to(tool)
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
        report = cli("replay", "a.hvd", "b.hvd", "--expect", PIN, "--expect-other", updated,
                     "--pixel", "0", "2")
        runs = report["runs"]
        assert len({e["pid"] for e in runs}) == 1 and all(e["generation"] == 1 for e in runs)
        assert [e["accepted"] for e in runs] == [True, False, True, True]
        assert [e["pixel"] and e["pixel"]["rgb"] for e in runs] == ["112233", None, "ffffff", "112233"]

        # Preserve a zero byte as a successful sample. Only the stale pin returns -1.
        alternate = DataGraph.pack(b"\xff" + bytes(range(1, 256)))
        alternate.save(root / "alternate.hvd")
        original = DataGraph.load(root / "bytes.hvd")
        report = cli("replay", "bytes.hvd", "alternate.hvd", "--expect", original.sha256,
                     "--expect-other", alternate.sha256, "--offset", "0")
        assert [r["byte"] for r in report["runs"]] == [0, None, 255, 0]
        assert len({r["pid"] for r in report["runs"]}) == 1

        from hive.archive import pack
        first = pack(root / "bytes", root / "bytes.hva")
        (root / "alternate").write_bytes(alternate.raw())
        second = pack(root / "alternate", root / "alternate.hva")
        proc = subprocess.run([sys.executable, "-BS", "-m", "hive.archive", "replay",
                               "bytes.hva", "alternate.hva", "--expect-root", first["root_sha256"],
                               "--expect-other", second["root_sha256"], "--offset", "0"],
                              cwd=root, env=env, capture_output=True, timeout=60)
        assert proc.returncode == 0, proc.stderr
        result = json.loads(proc.stdout)
        assert (result["segment"], result["within"]) == (0, 0)
        assert [r["byte"] for r in result["runs"]] == [0, None, 255, 0]


def check_languages(root, tools, llvm):
    name = "nil::std::hive::hive_data_pixel"
    sample = DataGraph.pack(b"\x00\xff")
    reader = "nil::std::hive::hive_data_byte"
    g = Graph()
    blob = g.array(*WIRE, kind="u8")
    g.print(g.call(name, blob, PIN, 0, 2))
    g.print(g.call(name, blob, "0" * 64, 0, 2))
    raw = g.array(*bytes(sample), kind="u8")
    g.print(g.call(reader, raw, sample.sha256, 1))
    g.print(g.call(reader, raw, PIN, 1))
    g.ret(0)
    programs = {
        "hvb": link("nil.std.core", public=True, glob=True) + link("nil.std.hive.data") + bytes(g),
        "ny": f"""import nil.std.core
import nil.std.hive.data
fn main() -> i32
    let blob = Convert.hex_to_bytes("{WIRE.hex()}")
    println({name}(blob, "{PIN}", 0, 2))
    println({name}(blob, "{'0' * 64}", 0, 2))
    let raw = Convert.hex_to_bytes("{bytes(sample).hex()}")
    println({reader}(raw, "{sample.sha256}", 1))
    println({reader}(raw, "{PIN}", 1))
    return 0
end fn
""".encode(),
        "matrix": f"""book image-reader
read everything from nil.std.core
read nil.std.hive.data
main returns override integer begin paragraph
    value blob is Convert.hex-to-bytes with "{WIRE.hex()}"
    say nil.std.hive::hive-data-pixel with blob, "{PIN}", 0, 2
    say nil.std.hive::hive-data-pixel with blob, "{'0' * 64}", 0, 2
    value octets is Convert.hex-to-bytes with "{bytes(sample).hex()}"
    say nil.std.hive::hive-data-byte with octets, "{sample.sha256}", 1
    say nil.std.hive::hive-data-byte with octets, "{PIN}", 1
    give 0
end paragraph
""".encode(),
    }
    # Recompute pins for malformed files so the guest must check the structure.
    malformed = list(invalid())
    statements = [f'    println({name}(Convert.hex_to_bytes("{bad.hex()}"), '
                  f'"{hashlib.sha256(bad).hexdigest()}", 0, 0))' for bad in malformed]
    repeated = bytes(DataGraph.pack(b"x" * 8192 + b"\xfe"))
    wrong_size = repeated[:28] + bytes(4) + repeated[32:-1]
    probes = [(repeated, 4096, 120), (repeated, 8192, 254), (repeated, 8193, -1),
              (repeated, -1, -1), (wrong_size, 0, -1), (WIRE, 0, -1),
              (bytes(DataGraph.pack(b"a", kind="utf8")), 0, -1),
              (bytes(DataGraph.pack(b"")), 0, -1), (bytes(sample) + b"!", 0, -1)]
    statements.extend(f'    println({reader}(Convert.hex_to_bytes("{data.hex()}"), '
                      f'"{hashlib.sha256(data).hexdigest()}", {offset}))'
                      for data, offset, _ in probes)
    programs["ny"] = programs["ny"].replace(b"    return 0", ("\n".join(statements) + "\n    return 0").encode())
    for ext, data in programs.items():
        source = root / ("sample." + ext)
        source.write_bytes(data)
        expected = b"1122867\n-1\n255\n-1\n"
        if ext == "ny":
            expected += b"-1\n" * len(malformed)
            expected += b"".join(f"{value}\n".encode() for _, _, value in probes)
        for mode in ["text", "binary"] + (["native"] if llvm else []):
            dest = root / ("reader.exe" if mode == "native" else "reader.nil")
            flags = {"text": ["--no-bundle"], "binary": ["--no-bundle", "--emit-binary-nil"],
                     "native": ["--native"]}[mode]
            subprocess.run([tools["compiler"], "-q", "--no-stdlib", "-I", ROOT / "nilstd/src",
                            *flags, source, "-o", dest], cwd=root, check=True, timeout=60)
            command = [dest] if mode == "native" else [tools["interpreter"], "--strict-bounds", dest]
            result = subprocess.check_output(command, cwd=root, timeout=30).replace(b"\r\n", b"\n")
            assert result == expected, (ext, mode, result)


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    tools = {k: v.resolve(strict=True) for k, v in vars(args).items() if k != "llvm"}
    with tempfile.TemporaryDirectory(prefix="hive data ") as directory:
        root = Path(directory).resolve()
        sdk = root / "sealed sdk"
        sdk.mkdir()
        check_graph()
        check_images()
        check_cli(root, sdk, tools)
        check_languages(root, tools, args.llvm == "ON")


if __name__ == "__main__":
    main()
