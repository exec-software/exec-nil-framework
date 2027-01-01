#!/usr/bin/env python3
"""Exercise an integer-only edit stream against a real packaged VM."""

import argparse
from pathlib import Path
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from hive_sdk import write_hive_zip

LEFT, RIGHT = "left.hvb", "right.hvb"
ENTRY = b"""import left
import right
let mut runs: i32 = 0
fn main() -> i32
    runs = runs + 1
    println(runs)
    println(left::score())
    println(right::score())
    return 0
end fn
"""
CHECK = TestCase()


def exercise(root, sdk):
    from hive import Graph, LiveBuffer, LiveJournal, module

    def score(a=2, b=3, c=5):
        graph = Graph("score", public=True)
        x, y, z = graph(a), graph(b), graph(c)
        graph.ret(x * y + z)
        return bytes(graph)

    def left(*values):
        return module("left") + score(*values)

    def right(*values):
        return module("right") + score(*values)

    files = {"main.ny": ENTRY, LEFT: left(), RIGHT: right(), "note": b"unchanged"}
    first, second = (LEFT, "score", 1), (LEFT, "score", 2)
    limits = {second: (-64, 90), first: (-9000, 100), (RIGHT, "score", 1): (0, 12)}
    journal = root / "limited.hivejournal"
    with LiveBuffer("main.ny", files, sdk=sdk, stdout_limit=64, journal=journal,
                    integer_limits=limits, history_limit=3) as live:
        limits.clear()  # Caller changes to the mapping cannot change the policy.
        initial = live.wait()
        pid = initial["pid"]

        def frame(event, generation, a, b):
            assert event["pid"] == pid and event["generation"] == generation, event
            assert event["stdout"] == f"{generation}\n{a}\n{b}\n".encode(), event
            assert live.revision == generation

        frame(initial, 1, 11, 11)
        original = live.source(LEFT)
        # Change two adjacent operands in opposite wire order. Both grow.
        edited = original.edit("score", {2: 90, 1: -9000})
        frame(live.push_many({LEFT: edited, RIGHT: right(12)}), 2, -809995, 41)
        frame(live.push(LEFT, bytes(edited)), 2, -809995, 41)

        def refuse(reason, operation, *args):
            with patch.object(live, "_write", side_effect=AssertionError("published refused edit")):
                with CHECK.assertRaisesRegex(PermissionError, reason) as denied:
                    operation(*args)
            assert "private" not in str(denied.exception) and "123456" not in str(denied.exception)
            assert live.history == (1, 2) and live.revision == 2
            assert (live.vm.generation, live.vm.run) == (2, 1)

        refuse("score node 1: integer outside", live.push, LEFT, left(123456))
        refuse("score node 2: integer outside", live.push, LEFT, left(100, -65))
        refuse("score node 3: outside", live.push, LEFT, left(100, -64, 123456))
        refuse("score node 1: outside", live.push, LEFT, left(b"private"))
        refuse("outside", live.push, LEFT, module("private") + score(100))
        refuse("extra bytes", live.push, LEFT, left(100) + b"private")
        refuse("read-only", live.push_many, {LEFT: left(99), "main.ny": ENTRY + b"# private\n"})
        refuse("read-only", live.push_many, {LEFT: left(99), "note": b"private"})
        refuse("right.hvb score node 1", live.push_many, {LEFT: left(99), RIGHT: right(13)})
        refuse("score node 3", live.replace_graphs, {LEFT: {"score": score(100, -64, 9)}})
        refuse("LiveBuffer.push", live.vm.apply, original)

        # The trusted ID is one byte, as is the original literal payload.
        pos = original.node("score", 1)["offset"] + 2
        raw = bytes(original)
        refuse("malformed", live.push, LEFT, raw[:pos] + b"\x80" * 10)
        refuse("noncanonical", live.push, LEFT, raw[:pos] + b"\x84\0" + raw[pos + 1:])
        refuse("noncanonical", live.push, LEFT, raw[:pos] + b"\xff" * 9 + b"\x02" + raw[pos + 1:])
        assert not live.vm.read(0.1)
        assert original.path.read_bytes() == bytes(edited)
        assert live.source(RIGHT).path.read_bytes() == right(12)
        assert LiveJournal(journal).history == (1, 2)
        assert (live.freeze(root / "accepted") / LEFT).read_bytes() == bytes(edited)
        frame(live.restore_graphs(1, {LEFT: ["score"]}), 3, 11, 41)
        frame(live.replace_graphs({LEFT: {"score": score(100, -64)}}), 4, -6395, 41)
        assert live.history == (2, 3, 4)
        frame(live.restore(2), 5, -809995, 41)

    with LiveBuffer("main.ny", files, sdk=sdk, stdout_limit=64, integer_limits={}) as lock:
        lock.wait()
        with CHECK.assertRaisesRegex(PermissionError, "read-only"):
            lock.push(LEFT, left(3))

    # Evict the original generation while keeping the baseline within budget.
    budget = sum(map(len, files.values())) + len(left())
    with LiveBuffer("main.ny", files, sdk=sdk, stdout_limit=64, integer_limits={first: (1, 4)},
                    history_limit=1, byte_limit=budget) as tight:
        tight.wait()
        tight.push(LEFT, left(3))
        assert tight.history == (2,)
        with CHECK.assertRaisesRegex(ValueError, "byte_limit"):
            tight.push(LEFT, left(4))
        assert tight.push(LEFT, left())["generation"] == 3

    with patch("hive.stream._BufferedSession", side_effect=AssertionError("launched VM")):
        for bad in ([], {"node": (0, 3)}, {first: (False, 3)}, {first: (3, 2)},
                    {first: (3, 4)}, {first: (0, 1 << 63)}, {first: (-(1 << 63) - 1, 4)},
                    {(LEFT, "score", True): (0, 3)}, {(LEFT, "score", 4): (0, 3)},
                    {(LEFT, "score", 88): (0, 3)}, {(LEFT, "absent", 1): (0, 3)},
                    {("unknown.hvb", "score", 1): (0, 3)}, {("main.ny", "score", 1): (0, 3)},
                    {first: (1, 3), (Path(LEFT), "score", 1): (0, 5)}):
            with CHECK.assertRaises((TypeError, ValueError)):
                LiveBuffer("main.ny", files, sdk=sdk, integer_limits=bad)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live policy ") as folder:
        root = Path(folder).resolve()
        sdk = root / "flat sdk"
        sdk.mkdir()
        for tool in ("compiler", "assembler", "interpreter"):
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        write_hive_zip(ROOT, sdk / "hive.zip")
        sys.path.insert(0, str(sdk / "hive.zip"))
        exercise(root, sdk)


if __name__ == "__main__":
    main()
