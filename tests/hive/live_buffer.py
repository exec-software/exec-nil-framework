#!/usr/bin/env python3
"""The live buffer publishes only verified, complete source snapshots."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from hive import LiveBuffer, LiveError
from hive_sdk import write_hive_zip
from live_rerun import raises

TIMEOUT = 15


def host(root, sdk, llvm):
    samples = ROOT / "hive/samples/host"
    main = (samples / "main.ny").read_text()
    graph = (samples / "accumulator.hvb").read_bytes()
    files = {"main.ny": main, "accumulator.hvb": graph, "assets/raw": bytes(range(256))}
    with LiveBuffer("main.ny", files, sdk=sdk, history_limit=3, source="accumulator.hvb",
                    probe=("advance", 6), stdout=subprocess.DEVNULL) as live:
        vm = live.vm
        with raises(RuntimeError):
            live.freeze(root / "too-early")
        pid = live.wait(timeout=TIMEOUT)["pid"]
        assert live.history == (1,) and vm.probe["values"]["5"] == 6
        original = live.source("accumulator.hvb")
        path = original.path
        draft = original.edit("advance", {3: 100})
        batch = {"main.ny": main.replace("total, 3", "total, 4"), "accumulator.hvb": draft}
        # Fail the second rename. The compiler must not see a mixed revision.
        real = os.replace
        def interrupt(src, dst, **kwargs):
            if Path(dst).name == "accumulator.hvb":
                raise OSError("interrupted publication")
            return real(src, dst, **kwargs)
        with patch("hive.stream.os.replace", interrupt), raises(OSError):
            live.push_many(batch)
        assert path.read_bytes() == graph and (path.parent / "main.ny").read_text() == main
        assert vm.read(0.15) is None and live.history == (1,)
        accepted = live.push_many(batch, timeout=TIMEOUT)
        assert live.history == (1, 2) and vm.probe["values"]["5"] == 406
        assert live.push_many(batch, timeout=TIMEOUT) == accepted
        assert vm.read(0.15) is None

        # A bad draft cannot leak into freeze or change the current storage.
        for _ in range(2):
            with raises(LiveError):
                live.push("accumulator.hvb", b"\xff", timeout=TIMEOUT)
        assert live.history == (1, 2) and vm.generation == 2
        assert vm.inspect_state("total")["total"]["value"] == 406
        frozen = live.freeze(root / "accepted")
        assert (frozen / "accumulator.hvb").read_bytes() == bytes(draft)
        assert (frozen / "main.ny").read_text() == batch["main.ny"]
        assert (frozen / "assets/raw").read_bytes() == files["assets/raw"]
        assert {p.relative_to(frozen).as_posix() for p in frozen.rglob("*") if p.is_file()} == set(files)
        with raises(FileExistsError):
            live.freeze(frozen)
        assert live.restore(2, timeout=TIMEOUT)["generation"] == 3
        assert vm.probe["values"]["5"] == 806
        assert live.restore(1, timeout=TIMEOUT)["generation"] == 4
        assert live.history == (2, 3, 4)
        assert vm.pid == pid and vm.probe["values"]["5"] == 812
        with raises(KeyError):
            live.restore(1)
        old = live.freeze(root / "earlier", snapshot=2)
        assert (old / "accumulator.hvb").read_bytes() == bytes(draft)
        with raises(ValueError):
            live.push("assets/raw", b"unwatched")
        for key in ("../bad", "/absolute", "a//b", "main.ny/..", "./main.ny"):
            with raises(ValueError):
                live.push(key, "bad")
        # A program modifying its scratch tree cannot redirect a subsequent save.
        path.unlink()
        path.symlink_to(frozen / "accumulator.hvb")
        with raises(ValueError):
            live.push("accumulator.hvb", draft)
        assert (frozen / "accumulator.hvb").read_bytes() == bytes(draft)
    assert not path.parent.exists()
    assert (live.freeze(root / "final") / "accumulator.hvb").read_bytes() == graph
    assert (samples / "accumulator.hvb").read_bytes() == graph
    # The frozen revision is portable. Cold starts use initial storage.
    for native in (False, True) if llvm else (False,):
        output = root / ("app" if native else "app.nil")
        subprocess.run([sdk / "nilcompiler", "-q", "--no-stdlib", "--no-bundle",
                        "--native" if native else "--emit-binary-nil",
                        "-I", frozen, frozen / "main.ny", "-o", output], check=True, timeout=45)
        cmd = [output] if native else [sdk / "nilinterpreter", output]
        assert subprocess.check_output(cmd, timeout=10) == b"400\n"


def graph_batches(root, sdk):
    # Both modules have the same exports. Entries in the history are
    # whole projects, but a restore should only pick the requested bodies.
    from hive import fn, module, unit

    def graphs(factor, offset):
        @fn(public=True)
        def scale(x):
            return x * factor

        @fn(public=True)
        def shift(x):
            return x + offset

        return {"shift": shift, "scale": scale}

    def library(name, pair):
        return unit(module(name), pair["scale"], pair["shift"])

    left, right = "left.hvb", "right.hvb"
    original, revised = graphs(2, 3), graphs(11, 7)
    files = {left: library("left", original), right: library("right", original),
             "main.ny": """import left
import right
let mut runs: i32 = 0
fn main() -> i32
    runs = runs + 1
    println(runs)
    println(left::shift(left::scale(4)))
    println(right::shift(right::scale(4)))
    return 0
end fn
"""}
    with LiveBuffer("main.ny", files, sdk=sdk, stdout_limit=64, history_limit=3) as live:
        def check(event, generation, a, b):
            assert event["generation"] == generation and event["pid"] == live.vm.pid
            assert event["stdout"] == f"{generation}\n{a}\n{b}\n".encode(), event

        batch = {left: revised, right: revised}
        with raises(RuntimeError):
            live.replace_graphs(batch)
        check(live.wait(timeout=TIMEOUT), 1, 11, 11)
        with raises(ValueError):
            live.replace_graphs({left: revised, right: {"scale": revised["shift"]}})
        assert bytes(live.source(left)) == files[left] and live.history == (1,)
        check(live.replace_graphs(batch, timeout=TIMEOUT), 2, 51, 51)
        check(live.replace_graphs(batch, timeout=TIMEOUT), 2, 51, 51)
        for error, targets in ((ValueError, {}), (ValueError, {left: []}),
                               (ValueError, {left: ["scale", "scale"]}),
                               (TypeError, {left: "scale"}), (KeyError, {right: ["unknown"]}),
                               (ValueError, {left: ["scale"], Path(left): ["shift"]})):
            with raises(error):
                live.restore_graphs(1, targets)
        assert live.history == (1, 2)
        check(live.restore_graphs(1, {left: ["scale"], right: ("shift",)}, timeout=TIMEOUT),
              3, 15, 47)
        frozen = live.freeze(root / "selected")
        assert (frozen / left).read_bytes() == library("left", graphs(2, 7))
        assert (frozen / right).read_bytes() == library("right", graphs(11, 3))
        assert (frozen / "main.ny").read_text() == files["main.ny"]
        check(live.restore_graphs(1, {left: ["shift"], right: ["scale"]}, timeout=TIMEOUT),
              4, 11, 11)
        with raises(KeyError):
            live.restore_graphs(1, {left: ["scale"]})
        with raises(LiveError):
            live.push(right, b"\xff", timeout=TIMEOUT)
        with raises(RuntimeError):
            live.restore_graphs(2, {left: ["shift"]})
        check(live.restore(4, timeout=TIMEOUT), 5, 11, 11)


def bounds(sdk):
    name = "main.ny"
    program = "fn main() -> i32\n    return 0\nend fn\n"
    for files in ({name: program, "MAIN.NY": program}, {name: program, "a": "", "a/b": ""}):
        with raises(ValueError):
            LiveBuffer(name, files, sdk=sdk)
    with LiveBuffer(name, {name: "fn incomplete("}, sdk=sdk, byte_limit=2*len(program)) as buf:
        with raises(LiveError):
            buf.wait(timeout=TIMEOUT)
        assert not buf.history
        buf.push(name, program, timeout=TIMEOUT)
        with raises(ValueError):
            buf.push(name, program + "\n")
        assert buf.history == (1,)
        for number in (2, 3, 4):
            buf.push(name, program.replace("0", str(number)), timeout=TIMEOUT)
        assert buf.history == (3, 4)
        assert buf.restore(3, timeout=TIMEOUT)["exitCode"] == 3


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live buffer ") as folder:
        root = Path(folder).resolve()
        sdk = root / "flat sdk"
        sdk.mkdir()
        for tool in ("compiler", "assembler", "interpreter"):
            (sdk / ("nil" + tool)).symlink_to(getattr(args, tool).resolve(strict=True))
        write_hive_zip(ROOT, sdk / "hive.zip")
        host(root, sdk, args.llvm == "ON")
        bounds(sdk)
        graph_batches(root, sdk)
        # Run from the isolated archive. The host, loop and helper use
        # three frontends and the bound changes without replacing the VM.
        demo = ROOT / "hive/samples/host/counted.py"
        output = subprocess.check_output([sys.executable, "-B", demo], cwd=root, timeout=60,
                                         env=dict(os.environ, NIL_SDK=str(sdk), PYTHONPATH=str(sdk / "hive.zip")))
        assert json.loads(output) == dict(bound=3, totals=[14, 30, 14], restored=True)


if __name__ == "__main__":
    main()
