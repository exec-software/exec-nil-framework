#!/usr/bin/env python3
"""Recover a checked project after its editor exits without closing the journal."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests/hive")]
from hive import LiveBuffer, LiveError, LiveJournal
from hive_sdk import write_hive_zip
from live_rerun import raises

TIMEOUT = 15
HOST = ROOT / "hive/samples/host"
ASSET = "assets/Zoë 雪.bin"
RAW = b"sample asset\0" + bytes(range(256))
JOURNAL = "source history.sqlite"


def interrupt():
    """Run from the installed archive in a child that skips all exit handlers."""
    files = {name: (HOST / name).read_bytes() for name in ("main.ny", "accumulator.hvb")}
    files[ASSET] = RAW
    live = LiveBuffer("main.ny", files, sdk=Path.cwd() / "flat sdk",
                      journal=Path.cwd() / JOURNAL, history_limit=2, stdout=subprocess.DEVNULL)
    try:
        live.vm.wait(timeout=TIMEOUT)
        assert LiveJournal(Path.cwd() / JOURNAL).history == (1,)
        live.vm.rerun(timeout=TIMEOUT)
        assert live.revision == 1
        batch = {"main.ny": files["main.ny"].replace(b"total, 3", b"total, 4"),
                 "accumulator.hvb": live.source("accumulator.hvb").edit("advance", {3: 100})}
        live.push_many(batch, timeout=TIMEOUT)
        live.push_many(batch, timeout=TIMEOUT)
        assert live.revision == 2 and live.vm.inspect_state("total")["total"]["value"] == 412
        with raises(LiveError):
            live.push_many({"accumulator.hvb": b"\xff", ASSET: b"rejected"}, timeout=TIMEOUT)
        assert live.revision == 2
    finally:
        live.vm.close()  # Reap the VM, but leave the editor and its journal open.
    os._exit(73)


def recover(root, sdk):
    # Import from the archive first, even with a checkout on the test runner's path.
    launch = ("import runpy, sys; sys.path.insert(0, sys.argv[1]); import hive; "
              "runpy.run_path(sys.argv[2])['interrupt']()")
    result = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", launch,
                             sdk / "hive.zip", Path(__file__).resolve()],
                            cwd=root, env=dict(os.environ, TMPDIR=str(root)), timeout=60)
    assert result.returncode == 73
    path = root / JOURNAL
    assert path.stat().st_mode & 0o077 == 0
    with raises(FileExistsError):
        with LiveBuffer("main.ny", {"main.ny": ""}, sdk=sdk, journal=path):
            pass
    with patch("subprocess.Popen", side_effect=AssertionError("offline recovery launched a tool")):
        saved = LiveJournal(path)
        assert saved.entry == "main.ny" and saved.history == (1, 2)
        first = saved.freeze(root / "initial", snapshot=1)
        latest = saved.freeze(root / "latest")
        for name in ("main.ny", "accumulator.hvb"):
            assert (first / name).read_bytes() == (HOST / name).read_bytes()
        assert (latest / "main.ny").read_bytes() == (first / "main.ny").read_bytes().replace(
            b"total, 3", b"total, 4")
        assert (first / ASSET).read_bytes() == (latest / ASSET).read_bytes() == RAW
        with raises(TypeError):
            saved.files()[ASSET] = b"edited"
        with raises(FileExistsError):
            saved.freeze(first)

    # VM generations and storage start fresh. The durable ID only advances on an edit.
    with saved.resume(sdk=sdk, stdout=subprocess.DEVNULL) as live:
        assert live.wait(timeout=TIMEOUT)["generation"] == 1
        assert live.history == (1,) and live.revision == 2
        assert live.vm.inspect_state("total")["total"]["value"] == 400
        with raises(RuntimeError):
            with LiveJournal(path).resume(sdk=sdk, stdout=subprocess.DEVNULL):
                pass
    assert LiveJournal(path).history == (1, 2)
    with LiveJournal(path).resume(snapshot=1, sdk=sdk, stdout=subprocess.DEVNULL) as live:
        live.wait(timeout=TIMEOUT)
        assert live.history == (1,) and live.revision == 3
        assert live.vm.inspect_state("total")["total"]["value"] == 6
    with raises(RuntimeError):
        with saved.resume(sdk=sdk, stdout=subprocess.DEVNULL) as live:
            live.wait(timeout=TIMEOUT)
    current = LiveJournal(path)
    assert current.history == (2, 3)
    assert saved.history == (1, 2) and saved.files(1) == current.files(3)
    with raises(KeyError):
        current.freeze(root / "expired", snapshot=1)
    assert not (root / "expired").exists()

    # Change one byte of the stored asset without damaging SQLite's framing.
    damaged = root / "damaged.sqlite"
    shutil.copy(path, damaged)
    data = damaged.read_bytes()
    assert b"sample asset\0" in data
    damaged.write_bytes(data.replace(b"sample asset\0", b"sample asseT\0"))
    with raises((ValueError, RuntimeError)):
        LiveJournal(damaged).freeze(root / "corrupt")
    assert not (root / "corrupt").exists()


def bounds(root, sdk):
    # A shared asset counts once. Only two different source bodies can fit beside it.
    path = root / "bounded.sqlite"
    program = "fn main() -> i32\n    return 0\nend fn\n"
    with LiveBuffer("main.ny", {"main.ny": "fn incomplete(", ASSET: RAW}, sdk=sdk,
                    journal=path, byte_limit=len(RAW) + 2 * len(program)) as live:
        with raises(LiveError):
            live.wait(timeout=TIMEOUT)
        empty = LiveJournal(path)
        assert empty.history == () and live.revision is None
        with raises(RuntimeError):
            empty.freeze(root / "unverified")
        for number in range(3):
            live.push("main.ny", program.replace("0", str(number)), timeout=TIMEOUT)
            assert live.revision == number + 1
    assert LiveJournal(path).history == (2, 3)


def transactions(root, sdk):
    from contextlib import closing, contextmanager
    from hive import journal
    import sqlite3

    path = root / "atomic.hivejournal"
    code = b"fn main() -> i32\n    return 6\nend fn\n"
    assets = {ASSET: bytes(range(256)) * 4096}
    with LiveBuffer("main.ny", {"main.ny": code, **assets}, sdk=sdk, journal=path,
                    history_limit=1) as live:
        first = live.wait(timeout=TIMEOUT)
        database = journal._database

        @contextmanager
        def interrupted(*args, **kwargs):
            with database(*args, **kwargs) as db:
                yield db
                raise OSError("interrupted before commit")

        # The VM has already accepted the edit. Failure must roll back the
        # whole save including eviction. Retrying wait must not rerun code.
        with patch.object(journal, "_database", interrupted), raises(OSError):
            live.push("main.ny", code.replace(b"6", b"7"), timeout=TIMEOUT)
        assert live.revision == 1 and live.vm.generation == 2
        previous = LiveJournal(path)
        assert previous.history == (1,) and previous.files()["main.ny"] == code
        second = live.wait(timeout=TIMEOUT)
        assert second["pid"] == first["pid"] and second["exitCode"] == 7
        assert live.revision == 2 and live.vm.generation == 2
        assert live.vm.read(0.1) is None
        assert LiveJournal(path).history == (2,)

    # Force uncommitted pages out of SQLite's cache, then lose the process
    # while the rollback journal is hot. The next open must recover the DB.
    interrupt_write = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA cache_size=2")
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE blobs SET data=zeroblob(length(data))")
os._exit(74)
"""
    saved = path.read_bytes()
    child = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", interrupt_write, path],
                           timeout=TIMEOUT)
    assert child.returncode == 74 and Path(str(path) + "-journal").exists()
    assert path.read_bytes() != saved
    recovered = LiveJournal(path)
    assert recovered.history == (2,) and recovered.files()[ASSET] == assets[ASSET]
    assert recovered.files()["main.ny"] == code.replace(b"6", b"7")
    assert not Path(str(path) + "-journal").exists()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live journal ") as folder:
        root = Path(folder).resolve()
        sdk = root / "flat sdk"
        sdk.mkdir()
        for tool in ("compiler", "assembler", "interpreter"):
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        write_hive_zip(ROOT, sdk / "hive.zip")
        recover(root, sdk)
        bounds(root, sdk)
        transactions(root, sdk)


if __name__ == "__main__":
    main()
