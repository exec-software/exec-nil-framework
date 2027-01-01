#!/usr/bin/env python3
"""Exercise segmented HVA1 archives outside the checkout using only the sealed SDK."""

from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from hive_sdk import write_hive_zip

SEGMENT = 1 << 20


def check_archive(root):
    sdk = root / "sealed sdk"
    sdk.mkdir()
    archive = sdk / "hive.zip"
    write_hive_zip(ROOT, archive)
    env = dict(os.environ, NIL_SDK=str(sdk), PYTHONPATH=str(archive))

    def cli(*args, reject=False):
        result = subprocess.run([sys.executable, "-BS", "-m", "hive.archive", *map(str, args)],
                                cwd=root, env=env, capture_output=True, timeout=60)
        if reject:
            assert result.returncode == 1 and not result.stdout and json.loads(result.stderr)["error"], result
        else:
            assert result.returncode == 0 and not result.stderr, result
            return json.loads(result.stdout)

    (root / "empty").touch()
    empty = cli("pack", "empty", "-o", "empty.hva")
    assert empty["root_sha256"] == sha256(struct.pack("<4sQ", b"HVA1", 0)).hexdigest()
    assert empty["bytes"] == empty["segments"] == empty["payloads"] == 0
    cli("export", "empty.hva", "--expect-root", empty["root_sha256"], "-o", "zero")
    assert (root / "zero").read_bytes() == b""

    # Build a complete wire fixture independently. Eight segments share one
    # graph and each of its 256 pages shares one physical 4096-byte payload.
    page, tail = bytes(range(256)) * 16, b"\x00\xff\x80tail"
    source = page * (8 * SEGMENT // len(page)) + tail
    (root / "source").write_bytes(source)
    full = struct.pack("<4sIIII", b"HVD1", 1, 0, 0, SEGMENT) + bytes(4 * 256) + page
    last = struct.pack("<4sIIIII", b"HVD1", 1, 0, 0, len(tail), 0) + tail
    index = struct.pack("<4sQ", b"HVA1", len(source)) + b"".join(
        struct.pack("<I32s", len(leaf), sha256(leaf).digest()) for leaf in [full] * 8 + [last])
    wire = index + full + last
    info = cli("pack", "source", "-o", "a.hva")
    pin = sha256(index).hexdigest()
    assert info["root_sha256"] == pin and info["content_sha256"] == sha256(source).hexdigest()
    assert (info["bytes"], info["segments"], info["payloads"]) == (len(source), 9, 2)
    assert (root / "a.hva").read_bytes() == wire
    node = cli("inspect", "a.hva", "--expect-root", pin, "--offset", SEGMENT + 3)["node"]
    assert (node["segment"], node["within"]) == (1, 3)
    assert node["wire_byte"] == len(index) + len(full) - len(page) + 3
    assert cli("verify", "a.hva", "--expect-root", pin)["content_sha256"] == info["content_sha256"]

    offset, patch = SEGMENT - 2, b"\x00\xff\x84\xfe\x04"
    end = offset + len(patch)
    (root / "patch").write_bytes(patch)
    updated = cli("replace", "a.hva", "--expect-root", pin, "--offset", offset,
                  "--from-file", "patch", "-o", "b.hva")["root_sha256"]
    report = cli("diff", "a.hva", "b.hva", "--expect-root", pin, "--expect-other", updated)
    assert report["diff"] == {"changed": [0, 1], "total": 2, "truncated": False}
    export = ("export", "b.hva", "--expect-root", updated)
    cli(*export, "--offset", offset, "--length", len(patch), "-o", "range")
    assert (root / "range").read_bytes() == patch
    cli(*export, "-o", "edited")
    assert (root / "edited").read_bytes() == source[:offset] + patch + source[end:]
    (root / "undo").write_bytes(source[offset:end])
    cli("replace", "b.hva", "--expect-root", updated, "--offset", offset,
        "--from-file", "undo", "-o", "restored.hva")
    assert (root / "restored.hva").read_bytes() == wire
    cli("export", "restored.hva", "--expect-root", pin, "-o", "restored")
    assert (root / "restored").read_bytes() == source

    cli(*export, "-o", "source", reject=True)
    assert (root / "source").read_bytes() == source
    cli("export", "b.hva", "--expect-root", pin, "-o", "bad", reject=True)
    cli("inspect", "a.hva", "--offset", len(source), reject=True)
    cli(*export, "--offset", len(source) - 1, "--length", 2, "-o", "bad", reject=True)
    for start, name in ((-1, "patch"), (len(source) - 1, "patch"), (0, "source")):
        cli("replace", "a.hva", "--expect-root", pin, "--offset", start,
            "--from-file", name, "-o", "bad", reject=True)
    # A late failure in the last graph must leave no partially restored file.
    for bad in (wire[:-1], wire + b"!", wire[:-1] + b"!"):
        (root / "damaged.hva").write_bytes(bad)
        cli("export", "damaged.hva", "--expect-root", pin, "-o", "bad", reject=True)
        assert not (root / "bad").exists()
    # Only the final payload is damaged. A range over the first graph still works.
    cli("verify", "damaged.hva", "--expect-root", pin, reject=True)
    cli("export", "damaged.hva", "--expect-root", pin, "--length", 7, "-o", "prefix")
    assert (root / "prefix").read_bytes() == source[:7]
    assert (root / "a.hva").read_bytes() == wire


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="hive archive ") as directory:
        check_archive(Path(directory).resolve())
