#!/usr/bin/env python3
"""Inspect and atomically update named globals through the live SDK."""

import argparse
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from hive import (LiveError, LiveSession, Source, break_if, cell, fn, loop, module,
                  reload_point, show, state, unit)
from hive_sdk import write_hive_zip
from live_rerun import raises

TIMEOUT = 20


def checkpoint(vm):
    return deepcopy((vm.pid, vm.generation, vm.run, vm.probe, vm.state))


@contextmanager
def rejected(vm, event, reason, slot):
    before = checkpoint(vm)
    try:
        yield
    except LiveError as failure:
        detail = failure.event
        assert (detail["event"], detail["reason"], detail["slot"]) == (event, reason, slot), detail
        assert checkpoint(vm) == before, detail
    else:
        raise AssertionError(f"expected {reason} for {slot}")


def check_snapshot(actual, expected):
    assert actual == expected, actual
    # Equality alone cannot distinguish 1, True and 1.0.
    for name, slot in expected.items():
        assert type(actual[name]["value"]) is type(slot["value"]), actual[name]
        assert actual[name]["mutable"] is slot["mutable"], actual[name]


def slot(kind, value, mutable=True):
    return {"type": kind, "value": value, "mutable": mutable}


def invalid_requests(vm):
    # Local failures must leave the request channel available.
    before = checkpoint(vm)
    invalid = (ValueError, TypeError, OverflowError)
    for names in ((), ("",), (42,), ("count", "count"), ("bad\0name",), ("π" * 129,),
                  tuple(f"extra{i}" for i in range(65))):
        with raises(invalid):
            vm.request_inspect_state(*names)
    for updates in ({}, {f"extra{i}": i for i in range(65)}, {42: 1},
                    {"count": None}, {"count": 1 << 63}, {"bad\0name": 5},
                    {"π" * 129: 3}, {"settings::label": b"x" * 65536},
                    {"settings::gain": float("inf")}, {"settings::gain": float("nan")}):
        with raises(invalid):
            vm.request_rerun(updates=updates)
    assert checkpoint(vm) == before


def ordinary(root, sdk, tools):
    app = root / "mixed state"
    app.mkdir()
    source, entry, output = app / "settings.hvb", app / "main.ny", app / "stdout"
    total = state("total", "i64", 5_000_000_000)

    @fn(public=True)
    def sample() -> "i64":
        return total.v

    source.write_bytes(unit(module("settings"), total, state("gain", "f64", 1.25),
                            state("enabled", "bool", False), state("label", "text", b"raw\0\xff"),
                            sample))
    entry.write_text("""import nil.std.system
import settings

let fixedLimit: i32 = 71
let mut count: i32 = 4
fn main() -> i32
    println(nil::std::system::arg(0))
    println(count)
    println(settings::sample())
    count = count + 1
    return 0
end fn
""")
    with output.open("wb") as out, LiveSession(
            entry, sdk=sdk, cwd=app, args=["initial"], stdout=out, wait_for_fix=False,
            source=source, probe=("sample", 2)) as vm:
        with raises(RuntimeError):
            vm.request_inspect_state("count")
        first = vm.wait("ready", timeout=TIMEOUT)
        with raises(RuntimeError):
            vm.request_inspect_state("count")
        vm.wait(timeout=TIMEOUT)

        # A preceding real migration gives us both a receipt and a probe to
        # preserve. None of the inspection or tuning calls may compile again.
        graph = Source(source, compiler=tools["compiler"], assembler=tools["assembler"])
        vm.apply(graph.with_state(state("octet", "u8", 255)), timeout=TIMEOUT)
        assert vm.generation == 2 and vm.run == 1
        assert vm.state["added"] == [{"name": "settings::octet", "type": "u8"}]
        assert vm.probe["root"] == 2 and vm.probe["values"]["1"] == 5_000_000_000
        receipt = deepcopy(vm.state)
        (sdk / "nilcompiler").unlink()
        invalid_requests(vm)
        expected = {
            "count": slot("i32", 6), "fixedLimit": slot("i32", 71, False),
            "settings::total": slot("i64", 5_000_000_000), "settings::gain": slot("f64", 1.25),
            "settings::enabled": slot("bool", False), "settings::label": slot("text", b"raw\0\xff"),
            "settings::octet": slot("u8", 255),
        }
        before = checkpoint(vm)
        vm.request_inspect_state(*expected)
        with raises(RuntimeError):
            vm.request_inspect_state("count")
        with raises(RuntimeError):
            vm.request_rerun(updates={"count": 10})
        event = vm.wait("state_snapshot", timeout=TIMEOUT)
        check_snapshot(event["slots"], expected)
        for _ in range(3):
            check_snapshot(vm.inspect_state("count", timeout=TIMEOUT), {"count": expected["count"]})
        assert checkpoint(vm) == before
        with rejected(vm, "state_rejected", "global_unknown", "missing"):
            vm.inspect_state("count", "missing", timeout=TIMEOUT)

        # All validation failures follow at least one valid write. A single
        # rejected request may not publish *any* state, args or probe change.
        for name, value, reason in (
            ("missing", 1, "global_unknown"),
            ("fixedLimit", 5, "global_immutable"),
            ("settings::enabled", 1, "global_type_mismatch"),
            ("settings::total", True, "global_type_mismatch"),
            ("settings::label", 12, "global_type_mismatch"),
            ("settings::octet", -1, "global_out_of_range"),
            ("settings::octet", 256, "global_out_of_range"),
            ("count", 1 << 31, "global_out_of_range"),
            ("count", -(1 << 31) - 1, "global_out_of_range"),
        ):
            updates = {"settings::gain": 2.75, name: value}
            with rejected(vm, "rerun_rejected", reason, name):
                vm.rerun(updates=updates, args=["discarded"], probe=("sample", 1), timeout=TIMEOUT)
            check_snapshot(vm.inspect_state(*expected, timeout=TIMEOUT), expected)
        assert checkpoint(vm) == before
        vm.rerun(timeout=TIMEOUT)
        assert vm.run == 2 and vm.probe["root"] == 2
        assert output.read_bytes() == b"".join(
            f"initial\n{i}\n5000000000\n".encode() for i in (4, 5, 6))

        label = "π\0snow 雪"
        updates = {"count": 7, "settings::total": -(1 << 63), "settings::octet": 0,
                   "settings::enabled": True, "settings::label": label, "settings::gain": -0.125}
        frame = vm.rerun(updates=updates, args=["accepted argument"], probe=("sample", 1),
                         timeout=TIMEOUT)
        assert (frame["pid"], frame["generation"], frame["run"]) == (first["pid"], 2, 3)
        assert vm.probe["root"] == 1 and vm.state == receipt
        assert output.read_bytes().endswith(b"accepted argument\n7\n-9223372036854775808\n")
        for name, value in updates.items():
            expected[name]["value"] = value
        expected["count"]["value"] = 8  # The new main ran after publication.
        expected["settings::label"]["value"] = label.encode()
        check_snapshot(vm.inspect_state(*expected, timeout=TIMEOUT), expected)

        # Bytes are opaque, even for a full range of invalid UTF-8 and NULs.
        raw = bytes(range(256)) * 16
        vm.request_rerun(updates={"settings::label": raw, "settings::total": (1 << 63) - 1,
                                  "settings::octet": 255, "count": -(1 << 31)})
        with raises(RuntimeError):
            vm.request_inspect_state("count")
        assert vm.wait("rerun", timeout=TIMEOUT)["compile_ms"] == 0
        with raises(RuntimeError):
            vm.request_inspect_state("count")
        vm.wait(timeout=TIMEOUT)
        expected["settings::label"]["value"] = raw
        expected["settings::octet"]["value"] = 255
        expected["settings::total"]["value"] = (1 << 63) - 1
        expected["count"]["value"] = -(1 << 31) + 1
        check_snapshot(vm.inspect_state(*expected, timeout=TIMEOUT), expected)
        assert vm.state == receipt and vm.probe["root"] == 1
        assert output.read_bytes().endswith(b"accepted argument\n-2147483648\n9223372036854775807\n")

        # Exactly 64 KiB including count, name length, name, tag and text length.
        name = "settings::label"
        limit = 65536 - (4 + 2 + len(name) + 1 + 4)
        raw = b"\xff" * limit
        with raises(ValueError):
            vm.request_rerun(updates={name: raw + b"!"})
        vm.rerun(updates={name: raw}, timeout=TIMEOUT)
        assert vm.inspect_state(name, timeout=TIMEOUT)[name] == slot("text", raw)
    assert vm.status == 0
    with raises(RuntimeError):
        vm.request_inspect_state("count")


def suspended(root, sdk):
    level = state("level", "i32", 1)

    @fn
    def main():
        turns = cell(0)

        def tick():
            break_if(reload_point() == 0)
            turns.v = turns.v + 1
            level.v = level.v + turns.v
            show(turns.v)
            show(level.v)

        loop(tick)
        return 0

    # The request and final qualified name hit their exact supported bounds.
    extra = [state("x" + str(i), "i32", i) for i in range(62)]
    extra.append(state("s" * 251, "i32", 62))
    names = ["lab::" + var.name for var in (level, *extra)]
    entry, output = root / "lab.hvb", root / "loop.out"
    entry.write_bytes(unit(module("lab"), level, *extra, main))
    with output.open("wb") as out, LiveSession(entry, sdk=sdk, cwd=root, stdout=out,
                                               wait_for_fix=False) as vm:
        first = vm.wait(timeout=TIMEOUT)
        assert "exitCode" not in first
        values = vm.inspect_state(*names, timeout=TIMEOUT)
        assert values[names[0]] == slot("i32", 2)
        assert [values[name]["value"] for name in names[1:]] == list(range(63))
        vm.rerun(updates={names[0]: 10, names[-1]: 99}, timeout=TIMEOUT)
        with rejected(vm, "rerun_rejected", "global_unknown", "unknown"):
            vm.rerun(updates={names[0]: 30, "unknown": 1}, timeout=TIMEOUT)
        check_snapshot(vm.inspect_state(names[0], names[-1], timeout=TIMEOUT),
                       {names[0]: slot("i32", 12), names[-1]: slot("i32", 99)})
        vm.rerun(timeout=TIMEOUT)
        assert (vm.pid, vm.generation, vm.run) == (first["pid"], 1, 3)
        assert vm.inspect_state(names[0], timeout=TIMEOUT)[names[0]] == slot("i32", 15)
        assert output.read_text() == "1\n2\n2\n12\n3\n15\n"
    assert vm.status == 0


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "interpreter", "assembler"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    tools = {k: v.resolve(strict=True) for k, v in vars(parser.parse_args()).items() if k != "llvm"}
    with tempfile.TemporaryDirectory(prefix="live tune ") as folder:
        root = Path(folder)
        sdk = root / "flat SDK"
        sdk.mkdir()
        for name, path in tools.items():
            (sdk / ("nil" + name)).symlink_to(path)
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
        write_hive_zip(ROOT, sdk / "hive.zip")
        suspended(root, sdk)
        ordinary(root, sdk, tools)


if __name__ == "__main__":
    main()
