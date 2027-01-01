#!/usr/bin/env python3
"""Exercise archived media edits and the debugger through the installed-style SDK."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
from aiff_view import common, form, sound, VERSION
from hive.archive import DataArchive, pack_chunks
from hive.views import AssetView
from hive_sdk import write_hive_zip

CHECK = TestCase()


def check(root, tools):
    sdk = root / "sealed sdk"
    sdk.mkdir()
    write_hive_zip(ROOT, sdk / "hive.zip")
    live = sys.platform in ("linux", "darwin")
    if live:
        for name, path in tools.items():
            (sdk / ("nil" + name)).symlink_to(path.resolve())
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
    env = dict(os.environ, PYTHONPATH=str(sdk / "hive.zip"), NIL_SDK=str(sdk), PYTHONUTF8="1")

    def cli(*args, reject=False):
        proc = subprocess.run([sys.executable, "-BS", "-m", "hive.views", *map(str, args)],
                              cwd=root, env=env, capture_output=True, timeout=90)
        if reject:
            assert proc.returncode == 1 and not proc.stdout and json.loads(proc.stderr)["error"], proc
        else:
            assert not proc.returncode and not proc.stderr, proc
            return json.loads(proc.stdout)

    def exercise(name, raw, selector, initial, value, *, new_count=None, literal=None):
        original, revised, restored = (root / (name + ext) for ext in (".hva", ".edit", ".undo"))
        pin = pack_chunks([raw], original, size=len(raw))["root_sha256"]
        approval = ["--expect-root", pin]
        if literal is not None:
            (root / "literal").write_bytes(literal)
            replacement = ["--value-file", root / "literal"]
        else:
            replacement = ["--value", value]
        result = cli("replace", original, *approval, *selector, *replacement, "-o", revised)
        assert (result["before"], result["after"]) == (initial, value)
        new_pin = result["root_sha256"]
        pair = [original, revised, *approval, "--expect-other", new_pin, *selector]
        other = list(selector)
        if new_count is not None:
            pair += ["--other-count", new_count]
            other += ["--count", new_count]
        report = cli("watch", *pair)
        assert report["changed"] and not report["moved"] and report["schema"] == "hive.data-watch.v1"
        assert (report["before"]["value"], report["after"]["value"]) == (initial, value)
        if live:
            replay = cli("replay", *pair)
            assert [r["value"] for r in replay["runs"]] == [initial, None, value, initial]
            assert len({(r["pid"], r["generation"]) for r in replay["runs"]}) == 1
        undo = cli("replace", revised, "--expect-root", new_pin, *other, "--value", initial, "-o", restored)
        assert undo["root_sha256"] == pin and restored.read_bytes() == original.read_bytes()
        return original, revised, pin, new_pin

    # Original selection ends exactly at a segment boundary. The new selection
    # needs both leaves, including a newly created one.
    prefix = b"x" * (2**20 - 1)
    exercise("new leaf", prefix + b"Z", ["--text", 0, len(prefix)], "Z", "🌊")
    # The second revision retains a byte-identical first leaf. A different
    # address plan must not be approved by the prefix's matching pin.
    text = prefix + b"AB"
    pin = pack_chunks([text], root / "prefix", size=len(text))["root_sha256"]
    args = ["--text", 0, len(prefix), "--count", 2, "--expect-root", pin]
    changed = cli("replace", "prefix", *args, "--value", "A", "-o", "short")
    if live:
        runs = cli("replay", "prefix", "short", *args, "--other-count", 1,
                   "--expect-other", changed["root_sha256"])["runs"]
        assert [r["value"] for r in runs] == ["AB", None, "A", "AB"]

    raw = "\ufeff雪\r\nsubtitle".encode("utf-16-le")
    original, revised, pin, after = exercise("caption", raw, ["--text", 0, 0], "雪", "a\x00🌊",
                                             new_count=3, literal="a\x00🌊".encode())
    args = [original, revised, "--expect-root", pin, "--text", 1, 0, "--count", 8]
    moved = cli("watch", *args, "--expect-other", after)
    assert not moved["changed"] and moved["moved"]
    cli("watch", *args, "--expect-other", pin, reject=True)
    cli("inspect", original, "--text", 0, 0, "--layout", "a:i8", reject=True)
    cli("inspect", original, "--field", 0, "a", "--layout", "a:i8", "--count", 2, reject=True)
    cli("replace", original, "--field", 0, "a", "--layout", "a:i8", "--expect-root", pin,
        "--value-file", "literal", "-o", "invalid", reject=True)
    assert not (root / "invalid").exists()

    movie = b"YUV4MPEG2 W3 H3 F24:1 C420jpeg\nFRAME\n" + bytes(range(17))
    exercise("movie", movie, ["--plane", 0, "V", 1, 1], 16, 221)

    # Exact timestamps, including a fractional number of samples per frame.
    video = b"YUV4MPEG2 W1 H1 F30000:1001 Cmono\n" + b"FRAME\nX" * 4
    pcm = form(common(frames=4415), sound(bytes(4415 * 2)))
    pins = [pack_chunks([raw], root / path, size=len(raw))["root_sha256"]
            for raw, path in ((video, "track"), (pcm, "audio"))]
    window = ["window", "track", "--expect-root", pins[0], "--audio", "audio", "--expect-audio"]
    intervals = [cli(*window, pins[1], "--frame", i) for i in range(3)]
    assert [(w["start"], w["stop"]) for w in intervals] == [(0, 1472), (1472, 2943), (2943, 4415)]
    cli(*window, pins[1], "--frame", 3, reject=True)
    cli(*window, pins[0], "--frame", 0, reject=True)
    exercise("color", bytes.fromhex("00bbcc"), ["--field", 0, "c", "--layout", "c:bgr24"],
             "ccbb00", "ffeedd")
    for bits in (8, 16, 24, 32):
        low = -(1 << (bits - 1))
        audio = form(common(frames=1, bits=bits), sound(low.to_bytes(bits // 8, "big", signed=True)))
        path = root / f"signed-{bits}"
        pack_chunks([audio], path, size=len(audio))
        with DataArchive.open(path) as archive:
            sample = AssetView(archive).sample(0, 0)
            assert sample.value == low and sample.layout["format"] == "aiff"
            with CHECK.assertRaises(ValueError):
                sample.replace(root / "invalid", -low)
    wave = form(VERSION, common(frames=1, extra=b"sowt\0\0"), sound(b"\x00\x80"), kind=b"AIFC")
    exercise("little", wave, ["--sample", 0, 0], -32768, 32767)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    opts = parser.parse_args()
    with TemporaryDirectory(prefix="watch archived media ") as tmp:
        check(Path(tmp), {k: v for k, v in vars(opts).items() if k != "llvm"})
