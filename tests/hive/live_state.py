#!/usr/bin/env python3
"""Migrate checked globals by name at normal returns and suspended live points."""

import argparse
from contextlib import contextmanager
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from hive import LiveSession
from hive_sdk import write_hive_zip
from live import replace


@contextmanager
def running(sdk, name, source):
    folder = sdk.parent / name
    folder.mkdir()
    entry, output = folder / "main.ny", folder / "stdout"
    replace(entry, source)
    with output.open("wb") as out, LiveSession(entry, sdk=sdk, cwd=folder, stdout=out) as vm:
        first = vm.wait(timeout=20)
        assert first["generation"] == 1 and first["run"] == 1, first
        yield vm, entry, output
        assert vm.pid == first["pid"]
    assert vm.status == 0, vm.last


def apply(vm, entry, source, preserved=0, **added):
    generation = vm.generation + 1
    replace(entry, source)
    event = vm.wait("applied", timeout=20)
    assert (event["generation"], event["run"]) == (generation, 1), event
    assert vm.state == event.get("state"), event
    if added or preserved:
        # Assert the complete public shape, excluding stored values or other payloads.
        state = event["state"]
        assert set(state) == {"preserved", "added"} and state["preserved"] == preserved, event
        expected = [{"name": key, "type": value} for key, value in sorted(added.items())]
        assert sorted(state["added"], key=lambda item: item["name"]) == expected, event
    else:
        assert "state" not in event, event
    boundary = vm.wait(timeout=20)
    assert boundary["generation"] == generation and vm.state == event.get("state"), boundary
    return boundary


def reject(vm, entry, source, message="global storage", *, reason=None, slot=None):
    before = vm.generation, vm.run, vm.pid
    state = vm.state
    replace(entry, source)
    event = vm.wait("rejected", timeout=20)
    assert message in event["message"], event
    if reason:
        assert (event["reason"], event["slot"]) == (reason, slot), event
    assert (event["generation"], event["run"], event["pid"]) == before, event
    assert "state" not in event and vm.state == state, event


def normal_return(sdk):
    original = """fn main()
    println(0)
end fn
"""
    updated = "let mut count: i32 = 40\n" + original.replace(
        "println(0)", "count = count + 1\n    println(count)")
    with running(sdk, "ordinary", original) as (vm, entry, output):
        assert apply(vm, entry, updated, count="i32")["exitCode"] == 0
        assert vm.rerun(timeout=20)["run"] == 2
        assert output.read_text() == "0\n41\n42\n"
        # Removing the only slot also removes the synthetic initializer.
        reject(vm, entry, original, reason="global_removed", slot="count")
        reject(vm, entry, updated.replace("count: i32", "count: i64"),
               reason="global_type_changed", slot="count")
        assert output.read_text() == "0\n41\n42\n"
        apply(vm, entry, updated.replace("= 40", "= 1000"), 1)
        assert output.read_text() == "0\n41\n42\n43\n"


def cooperative(sdk):
    # Inserting the first initializer shifts every main instruction, including
    # the suspended call and the loop back edge. The existing local must survive.
    original = """fn tick()
    println(0)
end fn
fn main() -> i32
    let mut turns: i32 = 0
    loop
        let generation = hotreload.point()
        if generation == 0 then
            break
        end if
        turns = turns + 1
        println(turns)
        tick()
    end loop
    return 0
end fn
"""
    updated = "let mut total: i32 = 10\n" + original.replace(
        "println(0)", "total = total + 1\n    println(total)")
    with running(sdk, "loop", original) as (vm, entry, output):
        # This slot can be staged, but the suspended main prefix is incompatible.
        # The real addition below must still be new, and start from 10, not 70.
        invalid = updated.replace("= 10", "= 70").replace(
            "    let mut turns", "    println(999)\n    let mut turns")
        reject(vm, entry, invalid, "active continuation")
        assert output.read_text() == "1\n0\n"
        assert "exitCode" not in apply(vm, entry, updated, total="i32")
        vm.rerun(timeout=20)
        apply(vm, entry, updated.replace("= 10", "= 300"), 1)
        assert output.read_text() == "1\n0\n2\n11\n3\n12\n4\n13\n"


def named_slots(sdk):
    initializer = """fn initialize() -> i32
    println("initialized")
    return 40
end fn
"""
    start = "let mut born: i32 = initialize()\n" + initializer + """fn main() -> i32
    born = born + 1
    println(born)
    return 0
end fn
"""
    fields = r'''let mut debt: i32 = -7
let mut wide: i64 = 5000000000
let mut awake: bool = true
let mut note: text = "λ \"quoted\" at 雪 ⛰"
let mut born: i32 = initialize()
'''
    body = initializer + """fn main() -> i32
    born = born + 1
    debt = debt + 1
    wide = wide + 1
    println(born)
    println(debt)
    println(wide)
    println(awake)
    println(note)
    awake = not awake
    note = note + "!"
    return 0
end fn
"""
    reordered = """let mut note: text = "replacement"
let mut born: i32 = initialize()
let mut awake: bool = true
let mut wide: i64 = 6000000000
let mut debt: i32 = 500
"""
    with running(sdk, "named slots", start) as (vm, entry, output):
        apply(vm, entry, fields + body, 1, debt="i32", wide="i64", awake="bool", note="text")
        apply(vm, entry, reordered + body, 5)
        expected = ('initialized\n41\n42\n-6\n5000000001\n1\nλ "quoted" at 雪 ⛰\n'
                    '43\n-5\n5000000002\n0\nλ "quoted" at 雪 ⛰!\n')
        assert output.read_text(encoding="utf-8") == expected

        # A valid literal precedes an unsupported new call. Neither the slot
        # nor the side effect may escape from this rejected transaction.
        candidate = "let mut extra: i32 = 77\nlet mut unsafeInit: i32 = initialize()\n"
        reject(vm, entry, candidate + reordered + body,
               reason="global_initializer_unsupported", slot="unsafeInit")
        assert output.read_text(encoding="utf-8") == expected
        repaired = "let mut extra: i32 = 88\n" + reordered + body.replace(
            "    return 0", "    println(extra)\n    return 0")
        apply(vm, entry, repaired, 5, extra="i32")
        expected += '44\n-4\n5000000003\n1\nλ "quoted" at 雪 ⛰!!\n88\n'
        assert output.read_text(encoding="utf-8") == expected


def schemas(sdk):
    old = """struct Marker
    amount: i32
end struct
fn main() -> i32
    let marker = Marker { amount: 12 }
    println(marker.amount)
    return 0
end fn
"""
    # A new definition before an old one also changes declaration indices.
    revised = """struct Extra
    value: i32
end struct
enum Phase
    Loaded(i32)
    Idle
end enum
""" + old.replace("    return 0", """    let extra = Extra { value: 7 }
    let phase = Phase.Loaded(3)
    println(extra.value)
    return 0""")
    empty = "fn main() -> i32\n    return 0\nend fn\n"
    with running(sdk, "layouts", empty) as (vm, entry, output):
        apply(vm, entry, old)
        apply(vm, entry, revised)
        reject(vm, entry, revised.replace("amount: i32", "amount: i64"), "layout")
        reject(vm, entry, revised.replace("Loaded(i32)", "Loaded(i64)"), "layout")
        assert output.read_text() == "12\n12\n7\n"
        apply(vm, entry, revised.replace("value: 7", "value: 9"))
        assert output.read_text() == "12\n12\n7\n12\n9\n"

    # Both qualified names are legal in a fresh build. A live enum must
    # not take over the short name of an existing record during lookup.
    dependency = """module other
pub enum Marker
    Ready
    Waiting
end enum
pub fn answer() -> i32
    let phase = Marker.Ready
    return 32
end fn
"""
    with running(sdk, "schema suffix", "module canvas\n" + old) as (vm, entry, output):
        other = entry.with_name("other.ny")
        replace(other, dependency)
        candidate = "module canvas\nimport other\n" + old.replace(
            "    return 0", "    println(other::answer())\n    return 0")
        reject(vm, entry, candidate, "reload changes record, enum or class layout")
        assert output.read_text() == "12\n"
        apply(vm, other, dependency.replace("Marker", "Status"))
        assert output.read_text() == "12\n12\n32\n"


def bounded_receipt(sdk):
    # The event is bounded independently of how many slots the VM installs.
    prefix = "module inventory\n"
    main = "fn main() -> i32\n    return 0\nend fn\n"
    with running(sdk, "inventory", prefix + main) as (vm, entry, output):
        fields = "".join(f"let mut slot{i}: i32 = {i + 100}\n" for i in range(65))
        reads = "".join(f"    println(slot{i})\n" for i in range(65))
        revised = main.replace("    return 0", reads + "    return 0")
        replace(entry, prefix + fields + revised)
        event = vm.wait("applied", timeout=20)
        state = event["state"]
        assert vm.state == state and state["truncated"] is True and state["added_count"] == 65, event
        assert state["preserved"] == 0 and len(state["added"]) == 64, event
        known = {f"inventory::slot{i}" for i in range(65)}
        names = {slot["name"] for slot in state["added"]}
        assert names < known and len(names) == 64, event
        assert all(slot == {"name": slot["name"], "type": "i32"} for slot in state["added"])
        vm.wait(timeout=20)
        assert output.read_text().splitlines() == [str(i + 100) for i in range(65)]


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "interpreter", "assembler"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live state ") as folder:
        sdk = Path(folder) / "flat sdk"
        sdk.mkdir()
        for tool in ("compiler", "interpreter", "assembler"):
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
        write_hive_zip(ROOT, sdk / "hive.zip")
        for case in (normal_return, cooperative, named_slots, schemas, bounded_receipt):
            case(sdk)


if __name__ == "__main__":
    main()
