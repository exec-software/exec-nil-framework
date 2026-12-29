#!/usr/bin/env python3
"""Replay selected live inputs across a source edit without rewinding the VM."""

import argparse
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests/hive")]
from hive import LiveBuffer, LiveCheckpoint, LiveError, module, state, unit
from hive_sdk import write_hive_zip
from live_rerun import raises

TIMEOUT = 30
SOURCE = """import nil.std.system
import settings
let fixedLimit: i32 = 71
let mut count: i32 = 0
let mut visits: i32 = 0
fn main() -> i32
    count = count + 1
    visits = visits + 1
    println(count)
    println(visits)
    println(nil::std::system::arg(0))
    return 0
end fn
"""


def edits(sdk):
    settings = unit(module("settings"), state("raw", "text", b"opaque\x00\xff"),
                    state("gain", "f64", -0.125), state("flag", "bool", False),
                    state("total", "i64", 5_000_000_000), state("octet", "u8", 255))
    files = {"main.ny": SOURCE, "settings.hvb": settings}
    with LiveBuffer("main.ny", files, sdk=sdk, args=["first"], stdout_limit=64) as live:
        vm = live.vm
        with raises(RuntimeError):
            vm.checkpoint("count")
        first = live.wait(timeout=TIMEOUT)
        assert first["stdout"] == b"1\n1\nfirst\n"
        for names in ((), ("count", "count"), ("count", "fixedLimit")):
            with raises(ValueError):
                vm.checkpoint(*names, timeout=TIMEOUT)
        with raises(LiveError):
            vm.checkpoint("missing", timeout=TIMEOUT)
        changes = {"settings::raw": b"changed", "count": 7, "settings::gain": 3.75,
                   "settings::flag": True, "settings::total": -3, "settings::octet": 0}
        original = vm.inspect_state(*changes, timeout=TIMEOUT)
        mark = vm.checkpoint(*changes, timeout=TIMEOUT)
        assert isinstance(mark, LiveCheckpoint)
        assert (mark.pid, mark.generation, mark.run) == (first["pid"], 1, 1)
        assert mark.names == tuple(changes) and "opaque" not in repr(mark)
        assert mark["settings::raw"] == b"opaque\x00\xff" and mark["count"] == 1
        with raises(KeyError):
            mark["visits"]
        with raises(TypeError):
            mark["count"] = 2
        with raises(AttributeError):
            mark.run = 2
        with raises(TypeError):
            vm.replay(original, timeout=TIMEOUT)

        # Inspection fits, but adding a second slot makes the write too large.
        raw = b"x" * (65536 - 11 - len("settings::raw"))
        vm.rerun(updates={"settings::raw": raw}, timeout=TIMEOUT)
        assert vm.inspect_state("settings::raw", timeout=TIMEOUT)["settings::raw"]["value"] == raw
        with raises(ValueError):
            vm.checkpoint("settings::raw", "count", timeout=TIMEOUT)
        assert vm.rerun(updates=changes, timeout=TIMEOUT)["stdout"] == b"8\n3\nfirst\n"
        edited = SOURCE.replace("count + 1", "count + 10")
        assert live.push("main.ny", edited, timeout=TIMEOUT)["stdout"] == b"18\n4\nfirst\n"
        (sdk / "nilcompiler").unlink()  # Replay must use the loaded image.
        with raises(LiveError):
            vm.replay(mark, source="missing.ny", line=9, args=["discarded"], timeout=TIMEOUT)
        assert vm.inspect_state("count", timeout=TIMEOUT)["count"]["value"] == 18
        frame = vm.replay(mark, line=9, args=["second"], timeout=TIMEOUT)
        assert (frame["pid"], frame["generation"], frame["run"]) == (first["pid"], 2, 2)
        assert frame["stdout"] == b"11\n5\nsecond\n" and vm.probe["line"] == 9
        assert set(frame["updated"]) == set(changes)
        original["count"]["value"] = 11  # The new main ran after restoration.
        assert vm.inspect_state(*changes, timeout=TIMEOUT) == original
        again = vm.replay(mark, probe=None, timeout=TIMEOUT)
        assert again["stdout"] == b"11\n6\nsecond\n" and vm.probe is None
        assert live.history == (1, 2)
        for value in (-0.0, 1e16, 5e-324, sys.float_info.max):
            name = "settings::gain"
            vm.rerun(updates={name: value}, timeout=TIMEOUT)
            saved = vm.checkpoint(name, timeout=TIMEOUT)
            vm.rerun(updates={name: 1.0}, timeout=TIMEOUT)
            vm.replay(saved, timeout=TIMEOUT)
            assert vm.inspect_state(name, timeout=TIMEOUT)[name]["value"].hex() == value.hex()


def suspended(sdk):
    source = """let mut count: i32 = 0
fn main() -> i32
    let mut turn: i32 = 0
    loop
        if hotreload.point() == 0 then
            break
        end if
        turn = turn + 1
        count = count + 1
        println(count)
        println(turn)
    end loop
    return 0
end fn
"""
    with LiveBuffer("loop.ny", {"loop.ny": source}, sdk=sdk, stdout_limit=32) as live:
        assert live.wait(timeout=TIMEOUT)["stdout"] == b"1\n1\n"
        vm = live.vm
        mark = vm.checkpoint("count", timeout=TIMEOUT)
        with LiveBuffer("loop.ny", {"loop.ny": source}, sdk=sdk, stdout_limit=32) as other:
            other.wait(timeout=TIMEOUT)
            with raises(ValueError):
                other.vm.replay(mark, timeout=TIMEOUT)
            assert other.vm.run == 1
        vm.request_rerun()
        with raises(RuntimeError):
            vm.replay(mark)
        assert vm.wait(timeout=TIMEOUT)["stdout"] == b"2\n2\n"
        # The suspended local keeps advancing independently of the global.
        assert vm.replay(mark, timeout=TIMEOUT)["stdout"] == b"2\n3\n"


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "interpreter", "assembler"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live checkpoint ") as directory:
        sdk = Path(directory)
        for tool in ("compiler", "interpreter", "assembler"):
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
        write_hive_zip(ROOT, sdk / "hive.zip")
        suspended(sdk)
        edits(sdk)


if __name__ == "__main__":
    main()
