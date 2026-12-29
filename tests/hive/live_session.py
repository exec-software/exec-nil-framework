#!/usr/bin/env python3
"""Exercise a persistent client against the actual packaged SDK and VM."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from hive import LiveError, LiveSession, Source
import hive.live as watcher
from hive_sdk import write_hive_zip


def interrupted_channel(entry, sdk):
    # Simulate a full socket without waiting for the watcher's real timeout.
    attempts = []
    sendall = socket.socket.sendall

    def partial(peer, data):
        attempts.append(data)
        sendall(peer, data[:12])
        raise TimeoutError("blocked peer")

    def emit_profile(project, emit, *args):
        try:
            emit({"event": "profile_rows", "sites": ["private"]})
        finally:
            emit({"event": "stopped", "status": 1})

    parent, child = socket.socketpair()
    with parent, child, patch.dict(os.environ, NIL_SDK=str(sdk)), \
            patch.object(watcher, "_watch", emit_profile), patch.object(socket.socket, "sendall", partial):
        parent.settimeout(5)
        assert watcher.main([str(entry), "--events-fd", str(child.detach())]) == 1
        assert len(attempts) == 1
        prefix = parent.recv(1024)
        assert prefix == attempts[0][:12] and parent.recv(1024) == b""

    # A truncated final record and an older watcher's concatenated records
    # both fail cleanly. No guest bytes appear in the SDK diagnostic.
    for packet, diagnostic in ((prefix, "closed mid-event"),
                               (prefix + b'{"event":"error","message":"private"}\n', "malformed JSON"),
                               (b'\xff\n', "malformed JSON"), (b'[]\n', "malformed JSON")):
        def launch(*args, pass_fds, **kwargs):
            os.write(pass_fds[0], packet)
            return Mock()

        with patch.object(subprocess, "Popen", launch), LiveSession(entry, sdk=sdk) as vm:
            try:
                vm.wait(timeout=5)
            except LiveError as error:
                assert diagnostic in str(error) and "private" not in str(error), error
            else:
                raise AssertionError("accepted a malformed live event")


def run(root, tools):
    sdk = root / "flat sdk"
    sdk.mkdir()
    for name, path in tools.items():
        (sdk / ("nil" + name)).symlink_to(path)
    write_hive_zip(ROOT, sdk / "hive.zip")
    app = root / "a 'project' $with spaces"
    shutil.copytree(ROOT / "hive/samples/host", app)
    (app / "hive.py").write_text("raise RuntimeError('unexpected application import')")
    entry, dep = app / "main.ny", app / "accumulator.hvb"
    interrupted_channel(entry, sdk)
    code = entry.read_text()
    original = dep.read_bytes()

    def graph():
        return Source(dep, compiler=tools["compiler"], assembler=tools["assembler"])

    def session(**options):
        return LiveSession(entry.name, sdk=sdk, cwd=app, **options)

    driver = root / "unavailable driver"
    driver.write_text("#!/bin/sh\nexit 1\n")
    driver.chmod(0o700)
    with LiveSession(project=app, djinn=driver, sdk=sdk) as vm:
        try:
            vm.wait(timeout=15)
        except LiveError as error:
            assert "djinn audit" in str(error), error
        else:
            raise AssertionError("expected a Djinn startup diagnostic")

    entry.write_text(code.replace("println(total)", "println(undefinedValue)"))
    with session(wait_for_fix=False, stdout=subprocess.DEVNULL) as vm:
        try:
            vm.wait(timeout=15)
        except LiveError as e:
            assert e.event["event"] == "error" and e.event["diagnostics"], e.event
        else:
            raise AssertionError("expected a terminal diagnostic")

    with (root / "stdout").open("w") as output:
        with session(source=dep.name, probe=("advance", 6), stdout=output) as vm:
            bad = vm.wait("rejected", timeout=15)
            assert bad["generation"] == 0 and bad["pid"] is None
            assert bad["diagnostics"][0]["path"] == str(entry)
            assert bad["diagnostics"][0]["line"] == 7
            # Output with the same spelling as an event must remain ordinary text.
            entry.write_text(code.replace("println(total)", r'println("{\"event\":\"stopped\"}")' +
                                          "\n    println(total)"))
            first = vm.wait("ready", timeout=15)
            assert first["image_bytes"] and first["compile_ms"] >= 0
            assert vm.wait(timeout=15)["elapsed_ms"] >= 0
            assert vm.probe["values"]["5"] == 6 and vm.probe["source"] == str(dep)
            pid = vm.pid
            # Same saved bytes must not invoke the host again.
            dep.write_bytes(original)
            assert vm.read(0.6) is None
            old = graph().edit("advance", {3: 5})
            new = graph().edit("advance", {3: 100})
            request = vm.apply(new, timeout=15)
            assert request["generation"] == 2 and vm.pid == pid
            assert vm.probe["values"]["5"] == 306
            try:
                vm.apply(old, timeout=15)
            except RuntimeError as e:
                assert "changed since inspection" in str(e)
            else:
                raise AssertionError("stale source accepted")
            dep.write_bytes(b"\xff")
            try:
                vm.wait(timeout=15)
            except LiveError as e:
                assert e.event["event"] == "rejected" and e.event["generation"] == 2
            else:
                raise AssertionError("malformed graph accepted")
            assert vm.probe["values"]["5"] == 306
            dep.write_bytes(original)
            applied = vm.wait("applied", timeout=15)
            assert applied["changes"] == [str(dep)]
            assert applied["digests"][str(dep)] == hashlib.sha256(original).hexdigest()
            assert vm.probe is None
            assert vm.wait(timeout=15)["generation"] == 3
            assert vm.probe["values"]["5"] == 312 and vm.pid == pid
            vm.stop()
            assert vm.wait("stopped", timeout=10)["status"] == 0
        assert vm.status == 0 and vm.done
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            pass
        else:
            raise AssertionError("VM still running after stopped")
    assert (root / "stdout").read_text().splitlines() == [
        '{"event":"stopped"}', "6", '{"event":"stopped"}', "306", '{"event":"stopped"}', "312"
    ]
    # Closing a pending repair must not create an interpreter.
    entry.write_text("fn unfinished(")
    with session() as vm:
        vm.wait("rejected", timeout=15)
        # Generating an unrelated sibling must not repeat the previous error.
        (app / "unrelated.txt").write_text("unrelated")
        assert vm.read(0.75) is None
    assert vm.pid is None and vm.status == 0
    # Reject unrelated descriptors before attempting to start a VM.
    with (root / "untouched").open("wb") as file:
        proc = subprocess.run([sys.executable, "-B", "-m", "hive.live", entry, "--events-fd",
                               str(file.fileno())], pass_fds=(file.fileno(),), cwd=ROOT,
                              capture_output=True, timeout=10)
        assert proc.returncode == 1 and file.tell() == 0, proc


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("compiler", "interpreter", "assembler"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--llvm")
    args = vars(parser.parse_args())
    args.pop("llvm")
    with tempfile.TemporaryDirectory(prefix="live session ") as folder:
        run(Path(folder), {k: p.resolve(strict=True) for k, p in args.items()})
