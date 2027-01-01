#!/usr/bin/env python3
"""Exercise the real live launcher, including recovery and live debug location rebinding."""

from contextlib import contextmanager
import argparse
import json
import os
from pathlib import Path
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import (Graph, Source, attempt, branch, cell, fn, live_enabled, loop,
                  owned, reload_point, reload_run, reload_version, ret, show, unit)


def cooperative(amount=40, mismatch=False):
    @fn
    def add(value):
        return value + amount

    @fn
    def pause():
        return reload_point()

    @fn
    def main():
        counter = cell(0)
        p = owned("i32", 1)
        if mismatch:
            show("changed active prefix")

        def tick():
            generation = pause()
            branch(generation == 0, lambda: ret(0))
            counter.v = counter.v + 1
            p[0] = p[0] + 2
            show(add(counter.v))
            show(p[0])
            show(reload_version())

        # A running caller can be in a protected region, with a live owner.
        loop(lambda: attempt(tick, cleanup=lambda: show("done")))
        return 0

    return unit(add, pause, main)


def basic():
    @fn
    def main():
        show(live_enabled())
        show(reload_version())
        show(reload_run())
        show(reload_point())
        return 0
    return unit(main)


def replace(path, data):
    tmp = path.with_suffix(".writing")
    tmp.write_bytes(data if isinstance(data, bytes) else data.encode())
    tmp.replace(path)


@contextmanager
def running(root, args, path, *options):
    events = root / (path.name + ".events")
    log = root / (path.name + ".log")
    stdout = root / (path.name + ".out")
    command = [sys.executable, "-B", "-m", "hive.live", path, "--events", events,
               "--compiler", args.compiler, "--assembler", args.assembler,
               "--interpreter", args.interpreter, "--debounce-ms", "25", *options]
    env = dict(os.environ, NIL_SDK=str(ROOT), PYTHONPATH=str(ROOT))
    with stdout.open("wb") as out, log.open("wb") as err:
        process = subprocess.Popen(command, cwd=root, stdout=out, stderr=err, env=env)
        seen = 0
        pid = None

        def wait(kind, gen):
            nonlocal seen, pid
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                rows = events.read_bytes().split(b"\n")[:-1] if events.exists() else []
                for line in rows[seen:]:
                    event = json.loads(line)
                    seen += 1
                    if pid is None:
                        pid = event["pid"]
                    assert event["pid"] == pid and pid != process.pid, event
                    if event["event"] == kind:
                        assert event["generation"] == gen, event
                        return event
                    assert event["event"] != "rejected", event
                if process.poll() is not None:
                    break
                time.sleep(.025)
            raise AssertionError((kind, gen, log.read_text()[-4000:]))

        try:
            wait("ready", 1)
            assert events.stat().st_mode & 0o777 == 0o600
            yield wait, stdout
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise
        assert process.returncode == 0, log.read_text()
        assert json.loads(events.read_text().splitlines()[-1])["event"] == "stopped"


def profile_options(root, args):
    for flag, order in (("--profile", "time"), ("--counts-only", "instructions")):
        source = root / (order + ".hvb")
        source.write_bytes(cooperative())
        # A standalone CLI uses its own bound for both the probe and ranking.
        with patch.dict(os.environ, NIL_HIVE_PROBE_LIMIT="128"), running(
                root, args, source, flag, "--limit", "1", "--probe", "add", "4") as (wait, _):
            probe = wait("probe", 1)
            assert len(probe["nodes"]) == 1 and probe["truncated"]
            report = wait("waiting", 1)["profile"]
            assert report["sort"] == order and len(report["sites"]) == 1
            timed = order == "time"
            assert report.get("timing", True) is timed
            assert ("ns" in report["totals"]) == timed


def ordinary(root, args):
    source = root / "ordinary.ny"
    original = """let mut count: i32 = 0
fn increment(ref value: i32) -> void
    value = value + 1
end fn
fn main() -> i32
    let mut local: i32 = count
    increment(ref local)
    count = local
    println(40 + count)
    return 0
end fn
"""
    replace(source, original)
    with running(root, args, source, "--line", "9") as (wait, stdout):
        wait("probe", 1)
        wait("waiting", 1)
        assert stdout.read_text() == "41\n"
        replace(source, original.replace("count: i32", "count: i64"))
        assert "global storage" in wait("rejected", 1)["message"]
        replace(source, original.replace("40 + count", "50 + count + 10"))
        wait("probe", 2)
        wait("waiting", 2)
        assert stdout.read_text() == "41\n62\n"

    # The SDK must not overwrite an existing event file, even through a link.
    saved = (root / (source.name + ".events")).read_bytes()
    proc = subprocess.run([sys.executable, "-B", "-m", "hive.live", source, "--events",
                           root / (source.name + ".events")], cwd=ROOT,
                          capture_output=True, timeout=15)
    assert proc.returncode == 1 and (root / (source.name + ".events")).read_bytes() == saved


def nested(root, args):
    path = root / "nested.hvb"
    replace(path, cooperative())
    with running(root, args, path, "--probe", "add", "4") as (wait, stdout):
        first = wait("probe", 1)
        assert first["values"]["3"] == 41 and first["values"]["1"] == 1, first
        wait("waiting", 1)
        replace(path, b"\xff")
        issue = wait("rejected", 1)["diagnostics"][0]
        assert issue["code"] == "HV0001" and issue["path"] == str(path), issue
        bad = Graph("main")
        bad.ret(bad.call("misspelled"))
        replace(path, bytes(bad))
        issue = wait("rejected", 1)["diagnostics"][0]
        assert issue.get("function") == "main" and issue.get("node") == 1, issue
        replace(path, cooperative(mismatch=True))
        assert "active continuation" in wait("rejected", 1)["message"]
        assert stdout.read_text() == "41\n2\n1\ndone\n"
        # A longer ZigZag varint moves the source position. The logical
        # probe remains on the same graph node in the new program.
        replace(path, cooperative(5000))
        second = wait("probe", 2)
        assert second["line"] != first["line"] and second["values"]["3"] == 5002, second
        wait("waiting", 2)
        replace(path, cooperative(70))
        wait("waiting", 3)
        assert stdout.read_text().endswith("5002\n4\n2\ndone\n73\n6\n3\ndone\n")
    assert stdout.read_text().endswith("done\ndone\n"), stdout.read_text()


def host(root, args):
    # Ordinary Ny reruns retain host state. The imported operation has no
    # hidden instance storage, and a wider literal can move its return PC.
    fixture = ROOT / "hive/samples/host"
    entry, source = root / "host.ny", root / "accumulator.hvb"
    replace(entry, (fixture / "main.ny").read_bytes())
    replace(source, (fixture / source.name).read_bytes())
    with running(root, args, entry, "--source", source, "--probe", "advance", "6") as (wait, stdout):
        first = wait("probe", 1)
        wait("waiting", 1)
        graph = Source(source, compiler=args.compiler, assembler=args.assembler)
        assert graph.parameters("advance") == ("total", "delta")
        graph.edit("advance", {3: 100}).save()
        second = wait("probe", 2)
        wait("waiting", 2)
        assert first["line"] != second["line"]
        assert first["values"]["5"] == second["values"]["1"] == 6, second
        assert second["values"]["5"] == 306 and stdout.read_text() == "6\n306\n"


def repair(root, args):
    entry = root / "repair.ny"
    (root / "parts").mkdir()
    source = "fn main() -> i32\n    println(1)\n    return 0\nend fn\n"
    replace(entry, source)
    with running(root, args, entry) as (wait, stdout):
        wait("waiting", 1)
        replace(entry, 'inline hive "parts/new.hvb"\n' + source.replace("println(1)", "println(answer())"))
        wait("rejected", 1)
        helper = Graph("answer")
        helper.ret(42)
        replace(root / "parts/new.hvb", bytes(helper))
        wait("waiting", 2)
        assert stdout.read_text() == "1\n42\n"


def protocol(root, args):
    source, image = root / "safe.hvb", root / "program.nil"
    source.write_bytes(cooperative())
    subprocess.run([args.compiler, "-q", "--debug-info", "--no-bundle", "--emit-binary-nil",
                    source, "-o", image], cwd=root, check=True, timeout=30)
    parent, child = socket.socketpair()
    with parent, child, parent.makefile("rb") as events:
        parent.settimeout(15)
        with subprocess.Popen([args.interpreter, "--live-fd", str(child.fileno()), image],
                              cwd=root, pass_fds=(child.fileno(),), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as vm:
            child.close()
            try:
                parent.sendall(bytes(12))
                assert json.loads(events.readline())["event"] == "ready"
                assert json.loads(events.readline())["event"] == "waiting"
                parent.sendall(struct.pack("!III", 4, 0, 0) + b"oops")
                event = json.loads(events.readline())
                assert event["event"] == "rejected" and event["generation"] == 1
                data = image.read_bytes()
                parent.sendall(struct.pack("!III", len(data), 0, 0) + data)
                assert json.loads(events.readline())["event"] == "applied"
                assert json.loads(events.readline())["generation"] == 2
                parent.shutdown(socket.SHUT_WR)
                out, err = vm.communicate(timeout=10)
                assert vm.returncode == 0 and b"42\n4\n2\n" in out, (out, err)
            finally:
                if vm.poll() is None:
                    vm.kill()


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live SDK ") as folder:
        root = Path(folder).resolve(strict=True)
        app = root / "ordinary"
        for name, data in [
            ("main.hvb", basic()),
            ("main.ny", b"fn main() -> i32\n    println(hotreload.is_enabled())\n    println(hotreload.version())\n    println(hotreload.run())\n    println(hotreload.point())\n    return 0\nend fn\n"),
            ("main.matrix", b"book probe\nmain returns number begin paragraph\n    say hotreload.is-enabled with nothing\n    say hotreload.version with nothing\n    say hotreload.run with nothing\n    say hotreload.point with nothing\n    give 0\nend paragraph\n")
        ]:
            path = root / name
            path.write_bytes(data)
            for native in ([False, True] if args.llvm == "ON" else [False]):
                subprocess.run([args.compiler, "-q", "--no-stdlib",
                                "--native" if native else "--no-bundle", path, "-o", app],
                               cwd=root, check=True, timeout=30)
                cmd = [app] if native else [args.interpreter, app]
                assert subprocess.check_output(cmd, cwd=root, timeout=20) == b"0\n0\n0\n0\n"
        nested(root, args)
        profile_options(root, args)
        ordinary(root, args)
        host(root, args)
        repair(root, args)
        protocol(root, args)


if __name__ == "__main__":
    main()
