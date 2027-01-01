#!/usr/bin/env python3
"""Capture one bounded stdout prefix per live VM boundary."""

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "tests/hive")]
from hive import LiveBuffer, LiveError, LiveJournal, LiveSession, scratchpad, show
from hive_sdk import write_hive_zip
from live import cooperative, replace
from live_rerun import raises

TIMEOUT = 30
FIELDS = {"stdout", "stdout_bytes", "stdout_truncated"}
LINE = "x" * 2048
BURST = f"""fn burst()
    let mut n = 0
    while n < 513 do
        println("{LINE}")
        n = n + 1
    end while
end fn
"""


def check(event, expected, limit):
    assert event["event"] == "waiting", event["event"]
    assert type(event["stdout"]) is bytes
    assert event["stdout"] == expected[:limit], (len(event["stdout"]), len(expected))
    assert event["stdout_bytes"] == len(expected), event["stdout_bytes"]
    assert event["stdout_truncated"] is (len(expected) > limit)


def options(root, sdk):
    entry = root / "normal.ny"
    entry.write_text("println(42)\n")
    for limit in (False, True, 0, -1, 65537, 1.0, "4"):
        with raises(ValueError), LiveSession(entry, sdk=sdk, stdout_limit=limit):
            pass
    with raises(ValueError), LiveSession(entry, sdk=sdk, stdout=subprocess.DEVNULL, stdout_limit=8):
        pass
    output = root / "ordinary stdout"
    with output.open("wb") as stream, LiveSession(entry, sdk=sdk, stdout=stream) as vm:
        assert FIELDS.isdisjoint(vm.wait(timeout=TIMEOUT))
        assert FIELDS.isdisjoint(vm.rerun(timeout=TIMEOUT))
    assert output.read_bytes() == b"42\n42\n"


def edits(root, sdk):
    name = "visit.matrix"
    source = "variable visits is 40\nset visits to visits plus 1\nsay visits\n"
    edited = source.replace("plus 1", "plus 10")
    journal = root / "visits.sqlite"
    with LiveBuffer(name, {name: source}, sdk=sdk, stdout_limit=3,
                    journal=journal, profile="counts") as live:
        first = live.wait(timeout=TIMEOUT)
        check(first, b"41\n", 3)
        check(live.vm.rerun(timeout=TIMEOUT), b"42\n", 3)
        # Inspecting or re-reading the boundary must not consume its bytes.
        live.vm.inspect_state("visits", timeout=TIMEOUT)
        assert FIELDS.isdisjoint(live.vm.last)
        check(live.wait(timeout=TIMEOUT), b"42\n", 3)
        with raises(LiveError):
            live.push(name, "say (\n", timeout=TIMEOUT)
        assert FIELDS.isdisjoint(live.vm.last) and live.history == (1,)
        check(live.push(name, edited, timeout=TIMEOUT), b"52\n", 3)
        check(live.push(name, edited, timeout=TIMEOUT), b"52\n", 3)
        check(live.restore(1, timeout=TIMEOUT), b"53\n", 3)
        check(first, b"41\n", 3)
        assert live.vm.pid == first["pid"] and live.history == (1, 2, 3)
    assert LiveJournal(journal).files() == {name: source.encode()}


def large_and_silent(root, sdk):
    # More than a pipe can hold, with the prefix ending mid-line.
    # The second frame must be empty even after discarding excess bytes.
    entry = root / "large.ny"
    entry.write_text(BURST + """if hotreload.run() == 1 then
    burst()
end if
""")
    with LiveSession(entry, sdk=sdk, stdout_limit=65536) as vm:
        assert FIELDS.isdisjoint(vm.wait("ready", timeout=TIMEOUT))
        check(vm.wait(timeout=TIMEOUT), (LINE.encode() + b"\n") * 513, 65536)
        vm.request_rerun()
        assert FIELDS.isdisjoint(vm.wait("rerun", timeout=TIMEOUT))
        check(vm.wait(timeout=TIMEOUT), b"", 65536)
    assert vm.status == 0 and FIELDS.isdisjoint(vm.last)


def cleanup(root, sdk):
    # After the last point there is no more waiting event. The launcher
    # must still drain stdout until the guest completes its cleanup.
    entry = root / "cleanup.ny"
    entry.write_text(BURST + """fn main() -> i32
    loop
        if hotreload.point() == 0 then
            break
        end if
        println(42)
    end loop
    burst()
    return 0
end fn
""")
    with LiveSession(entry, sdk=sdk, stdout_limit=3) as vm:
        check(vm.wait(timeout=TIMEOUT), b"42\n", 3)
    assert vm.status == 0 and vm.last["event"] == "stopped" and FIELDS.isdisjoint(vm.last)


def binary(sdk):
    with scratchpad() as pad:
        show(bytes(range(256)))
    for limit in (1, 256, 257):
        with LiveBuffer("bytes.hvb", {"bytes.hvb": pad}, sdk=sdk, stdout_limit=limit) as live:
            check(live.wait(timeout=TIMEOUT), bytes(range(256)) + b"\n", limit)


def explicit_points(sdk):
    name = "loop.hvb"
    with LiveBuffer(name, {name: cooperative()}, sdk=sdk, stdout_limit=64) as live:
        first = live.wait(timeout=TIMEOUT)
        assert "exitCode" not in first
        check(first, b"41\n2\n1\ndone\n", 64)
        check(live.vm.rerun(timeout=TIMEOUT), b"42\n4\n1\ndone\n", 64)
        check(live.push(name, cooperative(50), timeout=TIMEOUT), b"53\n6\n2\ndone\n", 64)


def running_edit(root, sdk):
    # This program cannot finish until its active loop accepts the edit.
    # Its single waiting interval includes output from both generations.
    path = root / "active.ny"
    code = """println(41)
while hotreload.version() == 1 do
    let version = hotreload.version()
end while
println(42)
"""
    path.write_text(code)
    with LiveSession(path, sdk=sdk, stdout_limit=16) as vm:
        vm.wait("ready", timeout=TIMEOUT)
        replace(path, code.replace("(42)", "(43)"))
        vm.wait("applied", timeout=TIMEOUT)
        mixed = vm.wait(timeout=TIMEOUT)
        check(mixed, b"41\n43\n", 16)
        assert mixed["generation"] == 2 and mixed["stdout_from"] == {"generation": 1, "run": 1}
        again = vm.rerun(timeout=TIMEOUT)
        check(again, b"41\n43\n", 16)
        assert "stdout_from" not in again


def event_log(root, sdk):
    path, log = root / "log.ny", root / "events.jsonl"
    path.write_text('println("a guest message")\n')
    env = dict(os.environ, PYTHONPATH=str(sdk / "hive.zip"), NIL_SDK=str(sdk),
               NIL_HIVE_STDOUT_LIMIT="40", NIL_HIVE_PROBE_LIMIT="32")
    parent, child = socket.socketpair()
    with parent, child, parent.makefile("rb") as stream:
        parent.settimeout(TIMEOUT)
        command = [sys.executable, "-B", "-S", "-m", "hive.live", path, "--events", log,
                   "--events-fd", str(child.fileno())]
        for invalid in ("0", "129", "8.0", "３", "0001"):
            bad = subprocess.run(command, cwd=root, env=dict(env, NIL_HIVE_PROBE_LIMIT=invalid),
                                 pass_fds=(child.fileno(),), capture_output=True, timeout=TIMEOUT)
            assert bad.returncode == 2 and b"invalid live probe limit" in bad.stderr
            assert not log.exists()
        with subprocess.Popen(command, env=env, cwd=root, pass_fds=(child.fileno(),),
                              stdout=subprocess.DEVNULL) as process:
            child.close()
            try:
                ready = json.loads(stream.readline())
                assert ready["stdout_limit"] == 40 and ready["probe_limit"] == 32
                frame = json.loads(stream.readline())
                assert bytes.fromhex(frame["_stdout_hex"]) == b"a guest message\n"
            finally:
                parent.shutdown(socket.SHUT_WR)
                process.wait(timeout=TIMEOUT)
            assert process.returncode == 0
    logged = [json.loads(line) for line in log.read_bytes().splitlines()]
    assert [row["event"] for row in logged] == ["ready", "waiting", "stopped"]
    assert all("_stdout_hex" not in row and "stdout" not in row for row in logged)
    assert logged[1]["stdout_bytes"] == len(b"a guest message\n")


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "interpreter", "assembler"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live stdout ") as directory:
        root = Path(directory).resolve(strict=True)
        sdk = root / "flat sdk"
        sdk.mkdir()
        for tool in ("compiler", "interpreter", "assembler"):
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
        write_hive_zip(ROOT, sdk / "hive.zip")
        options(root, sdk)
        edits(root, sdk)
        large_and_silent(root, sdk)
        cleanup(root, sdk)
        binary(sdk)
        explicit_points(sdk)
        running_edit(root, sdk)
        event_log(root, sdk)


if __name__ == "__main__":
    main()
