#!/usr/bin/env python3
"""Exercise semantic selections across HVA1 segments and the sealed SDK CLI."""

import argparse
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
from avi_view import fixture
from wav_view import chunk, riff
from hive.archive import DataArchive, pack, pack_chunks
from hive.data import DataGraph
from hive.views import AssetView, pack_video
from hive_sdk import write_hive_zip

CHECK = TestCase()
SEGMENT = 1 << 20


def write(root, name, data):
    raw = root / (name + ".bin")
    raw.write_bytes(data)
    return pack(raw, root / (name + ".hva"))["root_sha256"]


def check_reader(root):
    page = bytes(range(256)) * 16
    raw = page + page[::-1] + page + page[:7]
    graph = DataGraph.pack(raw)
    with patch.object(DataGraph, "raw", side_effect=AssertionError("unexpected full expansion")):
        for offset, length in ((0, 0), (4094, 5), (8191, 4101), (12287, 8), (len(raw), 0)):
            assert graph.read(offset, length) == raw[offset:offset + length]
        for args in ((-1, 0), (len(raw), 1), (False, 1), (0, True), (3, -1)):
            with CHECK.assertRaises(ValueError):
                graph.read(*args)

    # An encoder can deliver partial or multi-segment chunks. The archive is canonical.
    data = page * 513 + b"tail"
    pin = write(root, "flat", data)
    chunks = [b"", data[:12], data[12:-3], data[-3:]]
    assert pack_chunks(iter(chunks), root / "stream", size=len(data))["root_sha256"] == pin
    assert (root / "stream").read_bytes() == (root / "flat.hva").read_bytes()
    for chunks, size in (([b"a"], 2), ([b"aa"], 1), ([bytearray(b"a")], 1), ([], -1)):
        with CHECK.assertRaises(ValueError):
            pack_chunks(chunks, root / "bad", size=size)
        assert not (root / "bad").exists()


def check_records(root):
    layout = "when:u32be,temp:i24le,flag:u8"
    data = b"head" + bytes(4096 - 6) + b"\x01\x02\x03\x04\xfe\xff\xff\x00" * 2
    pin = write(root, "fields", data)
    with DataArchive.open(root / "fields.hva", expected=pin) as archive:
        with patch.object(archive, "segment", wraps=archive.segment) as checked:
            view = AssetView(archive)
            word = view.field(layout, 0, "when", start=4094)
            assert word.value == 0x01020304
            info = word.describe()
            assert [s["length"] for s in info["locations"]] == [2, 2]
            assert [s["page"] for s in info["locations"]] == [0, 1]
            assert view.field(layout, 1, "temp", start=4094).value == -2
            assert view.field(layout, 1, "flag", start=4094).value == 0
            assert checked.call_count == 1
            for loc in info["locations"]:
                pos = loc["wire_byte"]
                start = loc["offset"]
                assert (root / "fields.hva").read_bytes()[pos:pos + 2] == data[start:start + 2]
        for bad in ("", "a:i32", "x:u8,x:u8", "x:utf8", "a:u8,", "2bad:u8", "x:u32le"*500):
            with CHECK.assertRaises(ValueError):
                view.field(bad, 0, "x")
        for idx, key, start in ((2, "temp", 4094), (0, "missing", 4094), (0, "flag", 4095)):
            with CHECK.assertRaises(ValueError):
                view.field(layout, idx, key, start=start)
        for invalid in (True, 1.25, -1, 1 << 32):
            with CHECK.assertRaises((ValueError, TypeError)):
                word.replace(root / "bad", invalid)
        assert not (root / "bad").exists()


def check_wave(root):
    for width in range(1, 5):
        fmt = struct.pack("<HHIIHH", 1, 2, 48000, 96000 * width, width * 2, width * 8)
        low = 0 if width == 1 else -(1 << (width * 8 - 1))
        high = 255 if width == 1 else -low - 1
        audio = bytes(width) + low.to_bytes(width, "little", signed=width > 1)
        raw = riff(chunk(b"JUNK", b"z"), chunk(b"fmt ", fmt), chunk(b"data", audio))
        pin = write(root, f"pcm{width}", raw)
        with DataArchive.open(root / f"pcm{width}.hva", expected=pin) as original:
            view = AssetView(original)
            sample = view.sample(0, 1)
            assert sample.value == low and view.sample(0, 0).value == 0
            for coords in ((-1, 0), (1, 0), (0, 2), (0, True)):
                with CHECK.assertRaises(ValueError):
                    view.sample(*coords)
            with CHECK.assertRaises(ValueError):
                sample.replace(root / "bad", high + 1)
            path = root / f"new{width}"
            receipt = sample.replace(path, high)
            with DataArchive.open(path, expected=receipt["root_sha256"]) as changed:
                assert AssetView(changed).sample(0, 1).value == high
                assert changed.read(0, sample.offset) == raw[:sample.offset]
                assert sample.value == low


def check_video(root):
    raw, starts = fixture(height=2)
    pin = write(root, "video", raw)
    with DataArchive.open(root / "video.hva", expected=pin) as source:
        view = AssetView(source)
        cell = view.pixel(1, 0, 0)
        assert cell.value == "aabbcc" and cell.offset == starts[1] + 4
        assert view.frame(1).raw() == bytes.fromhex("ccbbaa998877")
        for coords in ((2, 0, 0), (0, 1, 0), (1, 0, -1)):
            with CHECK.assertRaises(ValueError):
                view.pixel(*coords)
        changed = root / "change"
        report = cell.replace(changed, "FF0000")
        with DataArchive.open(changed, expected=report["root_sha256"]) as edited:
            data = edited.read(0, edited.size)
            assert data == raw[:cell.offset] + b"\0\0\xff" + raw[cell.offset + 3:]
            assert AssetView(edited).pixel(1, 0, 0).value == "ff0000"
        frames = [view.frame(i) for i in range(2)]
        result = pack_video(iter(frames), root / "movie", count=2, fps=25)
        with DataArchive.open(root / "movie", expected=result["root_sha256"]) as movie:
            recovered = AssetView(movie)
            assert [recovered.frame(i) for i in range(2)] == frames
            assert recovered.avi.fps_num == 25
        for seq, n, fps in ((frames, 0, 1), (frames, 2, 0), (frames, 1, 1), (frames, 3, 1),
                            ([frames[0], DataGraph.pack(b"")], 2, 1),
                            ([frames[0], DataGraph.bgr24(1, 1, bytes(3))], 2, 1)):
            with CHECK.assertRaises(ValueError):
                pack_video(seq, root / "bad", count=n, fps=fps)
            assert not (root / "bad").exists()


def check_cli(root, tools):
    sdk = root / "sealed SDK"
    sdk.mkdir()
    write_hive_zip(ROOT, sdk / "hive.zip")
    env = dict(os.environ, PYTHONPATH=str(sdk / "hive.zip"), NIL_SDK=str(sdk))

    def cli(*args, reject=False):
        proc = subprocess.run([sys.executable, "-BS", "-m", "hive.views", *map(str, args)],
                              cwd=root, env=env, capture_output=True, timeout=90)
        if reject:
            assert proc.returncode == 1 and not proc.stdout and json.loads(proc.stderr)["error"], proc
        else:
            assert proc.returncode == 0 and not proc.stderr, proc
            return json.loads(proc.stdout)

    clip = cli("inspect", "video.hva", "--pixel", 1, 0, 0)
    assert clip["value"] == "aabbcc"
    args = ["video.hva", "--expect-root", clip["root_sha256"], "--frame", 1]
    for fmt in ("hvd", "png", "tga"):
        cli("frame", *args, "--format", fmt, "-o", fmt)
        cli("frame", *args, "--format", fmt, "-o", fmt, reject=True)
    expected = DataGraph.load(root / "hvd")
    assert expected == DataGraph.from_png((root / "png").read_bytes())
    assert expected == DataGraph.from_tga((root / "tga").read_bytes())
    assert cli("inspect", "pcm3.hva", "--sample", 0, 1)["value"] == -(1 << 23)

    # The first two bytes keep their old digest. Reject the entire word when only
    # the second fragment has a stale pin, without emitting the good prefix.
    original = bytes(SEGMENT - 2) + b"\x01\x02\x03\x04"
    pin = write(root, "split", original)
    selector = ["--layout", "n:u32be", "--start", SEGMENT - 2, "--field", 0, "n"]
    info = cli("inspect", "split.hva", *selector)
    assert [loc["segment"] for loc in info["locations"]] == [0, 1]
    edit = ["replace", "split.hva", *selector, "--value", 0x0102dead, "-o", "new.hva"]
    cli(*edit, "--expect-root", "0" * 64, reject=True)
    assert not (root / "new.hva").exists()
    after = cli(*edit, "--expect-root", pin)
    assert (after["before"], after["after"]) == (0x01020304, 0x0102dead)
    cli(*edit, "--expect-root", pin, reject=True)
    undo = cli("replace", "new.hva", *selector, "--expect-root", after["root_sha256"],
               "--value", 0x01020304, "-o", "undo.hva")
    assert undo["root_sha256"] == pin
    assert (root / "undo.hva").read_bytes() == (root / "split.hva").read_bytes()
    if sys.platform in ("linux", "darwin"):
        for name, path in tools.items():
            (sdk / ("nil" + name)).symlink_to(path.resolve())
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
        result = cli("replay", "split.hva", "new.hva", *selector, "--expect-root", pin,
                     "--expect-other", after["root_sha256"])
        assert [r["value"] for r in result["runs"]] == [0x01020304, None, 0x0102dead, 0x01020304]
        assert len({(r["pid"], r["generation"]) for r in result["runs"]}) == 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    opts = parser.parse_args()
    with TemporaryDirectory(prefix="asset views ") as tmp:
        directory = Path(tmp)
        check_reader(directory)
        check_records(directory)
        check_wave(directory)
        check_video(directory)
        check_cli(directory, {k: v for k, v in vars(opts).items() if k != "llvm"})
