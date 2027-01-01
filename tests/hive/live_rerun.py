#!/usr/bin/env python3
"""Rerun the packaged VM, switch languages and inspect state without a new build."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from hive import Graph, LiveBuffer, LiveError, LiveSession, Source, fn, module, reload_run, show, unit
from hive import _rerun
from hive.live import _resolve_callers, _take_numbers, _vm_lines
from hive.session import _confirmed_depth, _confirmed_option
from hive_sdk import write_hive_zip
from live import cooperative


@contextmanager
def raises(error):
    try:
        yield
    except error:
        return
    raise AssertionError(f"expected {error}")


def framing():
    # A large probe and part of its successor can arrive together.
    with patch("hive.live._VM_EVENT_LIMIT", 8):
        buf = bytearray(b"12345678")
        assert not list(_vm_lines(buf))
        buf.extend(b"\nnext\npart")
        assert list(_vm_lines(buf)) == [b"12345678", b"next"] and buf == b"part"
        for suffix in (b"", b"\n"):
            with raises(RuntimeError):
                list(_vm_lines(bytearray(b"123456789" + suffix)))
    raw = _rerun.encode(2, 7, [b"\xff", "", "λ\n"], "a b.hvb", ("abc", 5), None)
    parent, child = socket.socketpair()
    with parent, child:
        reader = _rerun.Reader(child)
        for byte in raw:
            parent.sendall(bytes([byte]))
            assert not reader.closed()
        request = reader.take()
        assert request[:5] == (2, 7, "a b.hvb", ("abc", 5), 0), request
        assert request.arguments[4:] == b"\xff\0\0\xce\xbb\n\0"
        parent.shutdown(socket.SHUT_WR)
        assert reader.closed()
    for bad in (b"????" + raw[4:], raw[:-1] + b"x", raw + raw):
        parent, child = socket.socketpair()
        with parent, child, raises(ValueError):
            parent.sendall(bad)
            _rerun.Reader(child).closed()


def ordinary(root, sdk, tools):
    app = root / "host with spaces"
    shutil.copytree(ROOT / "hive/samples/host", app)
    entry, dep = app / "main.ny", app / "accumulator.hvb"
    saved = dep.read_bytes()
    output = app / "stdout"
    with output.open("wb") as out, LiveSession(entry, sdk=sdk, cwd=app,
            source=dep.name, probe=("advance", 6), stdout=out) as vm:
        with raises(RuntimeError):
            vm.rerun()
        first = vm.wait()
        assert first["run"] == 1 and vm.probe["values"]["5"] == 6
        # Missing compiler proves no hidden invocation, including when moving probes.
        compiler = sdk / "nilcompiler"
        compiler.unlink()
        for options in (dict(args="one"), dict(args=["x\0"]), dict(args=["x" * 65536]),
                        dict(args=[""] * 257), dict(line=False), dict(probe=("fn", -1)),
                        dict(probe=("fn", 1), line=8), dict(source="unbound")):
            with raises((ValueError, TypeError)):
                vm.request_rerun(**options)
        for options in (dict(source="not-in-program.ny", line=1), dict(probe=("advance", 200))):
            with raises(LiveError):
                vm.rerun(**options)
            assert vm.last["event"] == "rerun_rejected" and vm.run == 1
            assert vm.probe["values"]["5"] == 6
        vm.request_rerun(args=[""] * 256)
        with raises(RuntimeError):
            vm.request_rerun()
        ack = vm.wait("rerun")
        assert ack["compile_ms"] == 0 and vm.probe is None
        assert vm.wait()["run"] == 2 and vm.probe["values"]["5"] == 12
        assert vm.rerun(source=entry.name, line=7)["run"] == 3
        assert vm.probe["source"] == str(entry) and vm.probe["line"] == 7
        assert vm.rerun(probe=None)["run"] == 4 and vm.probe is None
        result = vm.rerun(probe=("advance", 6), source=dep.name)
        assert result["generation"] == 1 and result["run"] == 5
        assert result["pid"] == first["pid"] and vm.probe["values"]["5"] == 30
        assert saved == dep.read_bytes()
        compiler.symlink_to(tools["compiler"])
        image = Source(dep, compiler=compiler, assembler=tools["assembler"])
        frame = vm.apply(image.edit("advance", {3: 100}))
        assert (frame["generation"], frame["run"]) == (2, 1)
        assert vm.probe["values"]["5"] == 330 and vm.pid == first["pid"]
        assert vm.rerun()["run"] == 2 and vm.probe["values"]["5"] == 630
        # A caller holding an old frame cannot re-execute a newer revision.
        dep.write_bytes(saved)
        vm.request_rerun()
        with raises(LiveError):
            vm.wait("rerun")
        assert vm.last["event"] == "rerun_rejected", vm.last
        if not vm._at_boundary or vm.generation < 3:
            vm.wait()
        assert vm.generation == 3 and vm.probe["values"]["5"] == 636
        assert vm.rerun()["run"] == 2 and vm.probe["values"]["5"] == 642
    assert output.read_bytes() == b"6\n12\n18\n24\n30\n330\n630\n636\n642\n"


def repeated(sdk):
    source = """import accumulator
let mut total: i64 = 0
fn main() -> i32
    let mut i = 0
    while i < 5 do
        total = accumulator::advance(total, 1)
        i = i + 1
    end while
    println(total)
    return 0
end fn
"""
    graph = "accumulator.hvb"
    files = {"main.ny": source, graph: (ROOT / "hive/samples/host" / graph).read_bytes()}
    options = dict(sdk=sdk, stdout_limit=32, source=graph, probe=("advance", 6))
    for bad in (True, 0, -1, 129, 2.0, "2"):
        with raises(ValueError):
            LiveSession("main.ny", probe_hits=bad, **options)
    # The ordinary single-hit protocol remains compatible even with a stray
    # inherited setting. A multi-hit request explicitly replaces it.
    with patch.dict(os.environ, NIL_HIVE_PROBE_HITS_LIMIT="bogus", NIL_HIVE_PROBE_STREAM="bogus",
                    NIL_HIVE_PROBE_CALLER="bogus", NIL_HIVE_CALLER_DEPTH_LIMIT="bogus",
                    NIL_HIVE_PROBE_ARITHMETIC="bogus", NIL_HIVE_PROBE_RETURNS="bogus",
                    NIL_HIVE_RETURN_DEPTH_LIMIT="bogus"):
        with LiveBuffer("main.ny", files, **options) as live:
            vm = live.vm
            assert "probe_count" not in live.wait(timeout=30)
            assert vm.probe_hits == 1 and vm.probes == (vm.probe,)
            assert not vm.probe_caller and "caller" not in vm.probe
            assert not vm.probe_arithmetic and "_arithmetic" not in vm.probe
            assert not vm.probe_returns and "_returns" not in vm.probe
            assert vm.return_depth == 1
            assert "hit" not in vm.probe and vm.probe["values"]["5"] == 2
            with raises(RuntimeError), vm.consume_probes(print):
                pass
        with LiveBuffer("main.ny", files, probe_hits=3, **options) as live:
            vm = live.vm
            assert vm.wait("ready", timeout=30)["probe_hits"] == vm.probe_hits == 3
            assert vm.probes == ()
            first = vm.wait("probe", timeout=30)
            assert vm.probes == (first,) and vm.probe is first
            # A missing prefix or a duplicate event cannot pass as a shorter run.
            for bad in (first, dict(first, hit=3), dict(first, hit=2, pc=first["pc"] + 1),
                        {"event": "waiting"}, {"event": "waiting", "probe_count": True},
                        {"event": "waiting", "probe_count": 2}):
                with raises(LiveError):
                    vm._record(bad)
            frame = live.wait(timeout=30)
            assert frame["probe_count"] == 5 and frame["stdout"] == b"10\n"
            assert vm.probe is first and [p["hit"] for p in vm.probes] == [1, 2, 3]
            assert [p["values"]["5"] for p in vm.probes] == [2, 4, 6]
            retained = vm.probes
            mark = vm.checkpoint("total")
            with raises(LiveError):
                vm.rerun(source="missing.ny", line=1)
            assert vm.probes == retained and vm.probe is first
            # A single source line emits several instructions per iteration.
            frame = vm.replay(mark, source="main.ny", line=6)
            assert frame["probe_count"] == 5 and frame["stdout"] == b"20\n"
            assert [p["locals"]["i"] for p in vm.probes] == [0, 1, 2]
            assert vm.probe is vm.probes[0] and vm.probe["run"] == 2
            changed = live.push("main.ny", source.replace("i < 5", "i < 2"), timeout=30)
            assert changed["generation"] == 2 and changed["probe_count"] == 2
            assert [p["hit"] for p in vm.probes] == [1, 2]
            assert vm.rerun(line=9)["probe_count"] == 1 and len(vm.probes) == 1
            assert vm.rerun(probe=None)["probe_count"] == 0
            assert vm.probe is None and vm.probes == ()
            assert [p["values"]["5"] for p in retained] == [2, 4, 6]

    files["main.ny"] = source.replace("i < 5", "i < 130")
    with LiveBuffer("main.ny", files, probe_hits=128, profile="counts", **options) as live:
        assert live.wait(timeout=30)["probe_count"] == 130
        assert [p["hit"] for p in live.vm.probes] == list(range(1, 129))
        assert live.vm.probes[-1]["values"]["5"] == 256
        assert live.vm.profile["status"] == "completed"

    streamed(files, options)
    callers(files, options)

    # Emulate an older watcher that ignores the new setting. The pending
    # single-hit event must not mask the missing receipt during shutdown.
    launch = subprocess.Popen

    def legacy(*args, env, **kwargs):
        for name in ("RETURN_DEPTH_LIMIT", "PROBE_RETURNS", "PROBE_ARITHMETIC", "CALLER_DEPTH_LIMIT", "PROBE_CALLER",
                     "PROBE_STREAM", "PROBE_HITS_LIMIT"):
            if env.pop("NIL_HIVE_" + name, None):
                break
        return launch(*args, env=env, **kwargs)

    with patch.object(subprocess, "Popen", legacy):
        for option, settings in (("probe_hits", dict(probe_hits=2)),
                                 ("probe_stream", dict(probe_stream=True)),
                                 ("probe_caller", dict(probe_caller=True, probe_stream=True, profile="counts")),
                                 ("caller_depth", dict(probe_caller=True, probe_stream=True,
                                                       profile="counts", caller_depth=2)),
                                 ("probe_arithmetic", dict(probe_caller=True, probe_stream=True,
                                                           profile="counts", caller_depth=2, probe_arithmetic=True)),
                                 ("probe_returns", dict(probe_caller=True, probe_stream=True, profile="counts",
                                                        caller_depth=2, probe_arithmetic=True, probe_returns=True)),
                                 ("return_depth", dict(probe_caller=True, probe_stream=True, profile="counts",
                                                       caller_depth=2, probe_arithmetic=True, probe_returns=True,
                                                       return_depth=2))):
            try:
                with LiveBuffer("main.ny", files, **settings, **options) as live:
                    live.wait(timeout=30)
            except LiveError as error:
                assert option in str(error), error
            else:
                raise AssertionError(f"unconfirmed {option} request accepted")


def callers(files, options):
    for bad in (dict(probe_caller=1, probe_stream=True, profile=True),
                dict(caller_depth=2, probe_stream=True, profile=True),
                dict(probe_arithmetic=True, probe_caller=True, probe_stream=True, profile=True),
                dict(probe_arithmetic=1, caller_depth=2, probe_caller=True, probe_stream=True, profile=True),
                dict(probe_arithmetic=0),
                dict(probe_returns=True, caller_depth=2, probe_caller=True, probe_stream=True, profile=True),
                dict(probe_returns=1, probe_arithmetic=True, caller_depth=2, probe_caller=True,
                     probe_stream=True, profile=True),
                dict(probe_returns=0),
                dict(return_depth=2, probe_arithmetic=True, caller_depth=2, probe_caller=True,
                     probe_stream=True, profile=True),
                dict(probe_caller=True, profile="counts"), dict(probe_caller=True, probe_stream=True)):
        with raises(ValueError):
            LiveSession("main.ny", **bad, **options)
    for bad in (True, False, 0, -1, 9, 2.0, "2"):
        with raises(ValueError):
            LiveSession("main.ny", probe_stream=True, probe_caller=True, caller_depth=bad,
                        profile="counts", **options)
        with raises(ValueError):
            LiveSession("main.ny", probe_stream=True, probe_caller=True, caller_depth=2, profile="counts",
                        probe_arithmetic=True, probe_returns=True, return_depth=bad, **options)
    with LiveBuffer("main.ny", files, probe_stream=True, probe_caller=True,
                    profile="counts", **options) as live:
        vm = live.vm
        ready = vm.wait("ready", timeout=30)
        assert ready["probe_caller"] is vm.probe_caller is True
        assert "caller_depth" not in ready and vm.caller_depth == 1
        assert "probe_arithmetic" not in ready and vm.probe_arithmetic is False
        first = vm.wait("probe", timeout=30)
        assert first["caller"] == {"file": "main.ny", "line": 6}, first
        assert "ancestors" not in first
        with raises(LiveError):
            vm._record(dict(first, hit=2, ancestors=[]))
        with raises(LiveError):
            vm._record(dict(first, hit=2, _arithmetic=[]))
        next_event = dict(first, hit=2)
        del next_event["caller"]
        with raises(LiveError):
            vm._record(next_event)
        for bad in (False, {}, {"file": "/main.ny", "line": 6}, {"file": "main.ny", "line": True},
                    {"file": "main.hvb", "function": "run", "id": 0},
                    {"file": "main.hvb", "function": "run", "id": 1, "line": 2}):
            with raises(LiveError):
                vm._record(dict(next_event, caller=bad))
        seen = []
        with vm.consume_probes(lambda event: seen.append(event["caller"])):
            assert live.wait(timeout=30)["probe_count"] == 130
            assert seen == [first["caller"]] * 129
            seen.clear()
            assert vm.rerun(source="main.ny", line=6)["probe_count"] == 130
            assert seen == [None] * 130


def nested_callers(sdk):
    # An unresolvable direct call must not hide malformed VM locations.
    with raises(ValueError):
        _resolve_callers(dict(caller=dict(file="/unknown.ny", line=7),
                              ancestors=[dict(file="/main.ny", line=False)]), None, 2, {})
    long_path = dict(file="/" + "a" * 8192, line=7)
    with raises(ValueError):
        _resolve_callers(dict(caller=long_path, ancestors=[long_path]), None, 2, {})
    raw = dict(file="/app.ny", line=7)
    cached = {}
    with patch("hive.live._caller", return_value=dict(file="app.ny", line=7)) as resolve:
        for _ in range(3):
            _resolve_callers(dict(caller=raw, ancestors=[raw]), None, 2, cached)
        resolve.assert_called_once_with(raw, None)
    # Repeated activations share one graph binding, even inside the same
    # event. A second entry point adds only its own inputs, at index 3.
    leaf = Graph("leaf", ["value"])
    total = leaf.args[0] + 1
    leaf.ret(total)
    relay = Graph("relay", ["n"])
    n, = relay.args
    relay.branch(n > 0, lambda: relay.ret(relay.call("relay", n - 1)))
    call = relay.call("leaf", n)
    relay.ret(call)
    main = Graph()
    entries = [main.call("relay", 3) for _ in range(2)]
    main.ret(0)
    files = {"path.hvb": module("path") + bytes(leaf) + bytes(relay) + bytes(main)}
    with LiveBuffer("path.hvb", files, sdk=sdk, source="path.hvb", probe=("leaf", total.id),
                    profile="counts", probe_stream=True, probe_caller=True, caller_depth=8) as live:
        vm = live.vm
        assert vm.wait("ready", timeout=30)["caller_depth"] == vm.caller_depth == 8
        first = vm.wait("probe", timeout=30)
        assert first["caller"] == dict(file="path.hvb", function="relay", id=call.id)
        assert first["_caller_inputs"] == [[1, None, "param", None]]
        assert set(first["_ancestor_inputs"]) == {"0", "3"}
        recursive = first["ancestors"][0]
        assert recursive["function"] == "relay" and recursive["id"] != call.id
        assert first["ancestors"] == [recursive] * 3 + [dict(file="path.hvb", function="main", id=entries[0].id)]
        invalid = dict(first, hit=2)
        del invalid["ancestors"]
        for bad in (invalid, dict(invalid, ancestors=None), dict(invalid, ancestors=[None]),
                    dict(invalid, ancestors=[recursive] * 8), dict(invalid, ancestors=[dict(recursive, id=False)]),
                    dict(first, hit=2, caller=None), dict(first, hit=2, _ancestor_inputs={"00": []}),
                    dict(first, hit=2, _ancestor_inputs={"4": []}), dict(first, hit=2, _ancestor_inputs={"0": [[]]})):
            with raises(LiveError):
                vm._record(bad)
        second = vm.wait("probe", timeout=30)
        assert "_caller_inputs" not in second and set(second["_ancestor_inputs"]) == {"3"}
        assert second["ancestors"][-1]["id"] == entries[1].id
        assert live.wait(timeout=30)["probe_count"] == 2
        seen = []
        with vm.consume_probes(seen.append):
            assert vm.rerun()["probe_count"] == 2
        assert len(seen) == 2
        for old, new in zip((first, second), seen):
            assert old["ancestors"] == new["ancestors"] and old["_ancestor_inputs"] == new["_ancestor_inputs"]
            assert old.get("_caller_inputs") == new.get("_caller_inputs")


def arithmetic(sdk):
    site = dict(file="/demo.hvb", line=1)
    numbers = [{"a": -(1 << 63), "b": (1 << 63) - 1, "c": -0.0}]
    raw = dict(caller_numbers=numbers)
    assert _take_numbers(raw, [site, site]) == numbers and not raw
    for bad in (None, [], [{}, {}], [None], [{"x": True}], [{"x": None}], [{"x": 1 << 63}],
                [{"x": -(1 << 63) - 1}], [{"x": float("nan")}], [{"x": float("inf")}],
                [{"": 1}], [{"a\0b": 1}], [{"é" * 65: 1}], [{str(i): i for i in range(65)}]):
        with raises(ValueError):
            _take_numbers(dict(caller_numbers=bad), [site, site])
    with raises(ValueError):
        _take_numbers(dict(caller_numbers=numbers), [dict(site, file="/demo.ny"), site])

    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 1
    leaf.ret(total)
    relay = Graph("relay", ["raw", "other"])
    operand = relay.args[0] * 2
    relay.ret(relay.call("leaf", operand))
    main = Graph()
    for value in (7, 13):
        main.call("relay", value, 912345)
    main.ret(0)
    files = {"demo.hvb": module("demo") + bytes(leaf) + bytes(relay) + bytes(main)}
    with LiveBuffer("demo.hvb", files, sdk=sdk, source="demo.hvb", probe=("leaf", total.id),
                    profile="counts", probe_stream=True, probe_caller=True, caller_depth=2,
                    probe_arithmetic=True) as live:
        vm = live.vm
        ready = vm.wait("ready", timeout=30)
        assert ready["probe_arithmetic"] is vm.probe_arithmetic is True
        assert "probe_returns" not in ready and vm.probe_returns is False
        first = vm.wait("probe", timeout=30)
        assert "_returns" not in first and "caller_returns" not in first
        for field in ("_returns", "caller_returns"):
            with raises(LiveError):
                vm._record(dict(first, hit=2, **{field: [[]]}))
        missing = dict(first, hit=2)
        del missing["_arithmetic"]
        for bad in (missing, dict(first, hit=2, caller_numbers=numbers), dict(missing, _arithmetic=[]),
                    dict(missing, _arithmetic=[[None]]), dict(missing, _arithmetic=[[], []]),
                    dict(missing, _arithmetic=numbers)):
            with raises(LiveError):
                vm._record(bad)
        second = vm.wait("probe", timeout=30)
        for event, value in zip((first, second), (7, 13)):
            assert "caller_numbers" not in event
            records, = event["_arithmetic"]
            # Distinct activations of the same call must use fresh numbers.
            hashes = {row[0]: row[-1] for row in records}
            assert hashes[1] == hashlib.sha256(str(value).encode()).hexdigest(), records
            assert hashes[operand.id] == hashlib.sha256(str(2 * value).encode()).hexdigest()
            assert 2 not in hashes and "other" not in json.dumps(records)
        assert live.wait(timeout=30)["probe_count"] == 2


def completed_calls(sdk):
    for flag in (True, False, 1, "true", None):
        receipt = {"probe_returns": flag}
        assert _confirmed_option(receipt, "probe_returns", True) is (flag is True)
        assert not _confirmed_option(receipt, "probe_returns", False)

    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 1
    leaf.ret(total)
    helper = Graph("helper", ["original", "unused"])
    doubled = helper.args[0] * 2
    helper.ret(doubled)
    relay = Graph("relay", ["raw"])
    operand = relay.call("helper", relay.args[0], 912345)
    relay.ret(relay.call("leaf", operand))
    main = Graph()
    for value in (7, 13):
        main.call("relay", value)
    main.ret(0)
    files = {"demo.hvb": module("demo") + b"".join(map(bytes, (leaf, helper, relay, main)))}
    with LiveBuffer("demo.hvb", files, sdk=sdk, source="demo.hvb", probe=("leaf", total.id),
                    profile="counts", probe_stream=True, probe_caller=True, caller_depth=2,
                    probe_arithmetic=True, probe_returns=True) as live:
        vm = live.vm
        ready = vm.wait("ready", timeout=30)
        assert ready["probe_returns"] is vm.probe_returns is True
        assert "return_depth" not in ready and vm.return_depth == 1
        first = vm.wait("probe", timeout=30)
        missing = dict(first, hit=2)
        del missing["_returns"]
        for bad in (missing, dict(first, hit=2, caller_returns=[[]]), dict(missing, _returns=[]),
                    dict(missing, _returns=[[None]]), dict(missing, _returns=[[], []])):
            with raises(LiveError):
                vm._record(bad)
        second = vm.wait("probe", timeout=30)
        for event, value in zip((first, second), (7, 13)):
            assert "caller_returns" not in event and "caller_numbers" not in event
            rows, = event["_returns"]
            match, = rows
            assert "children" not in match
            assert match["call"] == operand.id and match["root"] == doubled.id
            assert match["site"] == dict(file="demo.hvb", function="helper", id=doubled.id + 1)
            hashes = {node[0]: node[-1] for node in match["nodes"]}
            assert hashes[doubled.id] == hashlib.sha256(str(value * 2).encode()).hexdigest()
            assert hashes[1] == hashlib.sha256(str(value).encode()).hexdigest()
            assert 2 not in hashes
            encoded = json.dumps(rows)
            assert "unused" not in encoded and "original" not in encoded and "912345" not in encoded
        assert live.wait(timeout=30)["probe_count"] == 2
        repeated = []
        with vm.consume_probes(lambda event: repeated.append(event["_returns"])):
            assert vm.rerun()["probe_count"] == 2
        assert repeated == [first["_returns"], second["_returns"]]


def nested_returns(sdk):
    assert _confirmed_depth({}, 1, "return_depth")
    assert not _confirmed_depth({}, 2, "return_depth")
    for value in (True, False, "2", 2.0, None, 1, 2, 3):
        receipt = {"return_depth": value}
        assert not _confirmed_depth(receipt, 1, "return_depth")
        assert _confirmed_depth(receipt, 2, "return_depth") is (type(value) is int and value == 2)

    # Even an unresolved caller must consume and validate all private VM data.
    owner = dict(file="/missing.hvb", line=4)
    child = dict(line=1, file="/inner.hvb", return_line=5, value=4, numbers={"private_value": 2}, children=[])
    parent = dict(child, line=3, file="/outer.hvb", children=[child])
    for item in (parent, dict(parent, children=[dict(child, value=True)]),
                 dict(parent, children=[dict(child, children=[child])])):
        hit = dict(caller=owner, ancestors=[owner], caller_numbers=[{}], caller_returns=[[item]])
        if item is parent:
            _resolve_callers(hit, SimpleNamespace(digests={}), 2, {}, {}, return_depth=2)
            assert hit == dict(caller=None, ancestors=[], _arithmetic=[], _returns=[])
        else:
            with raises(ValueError):
                _resolve_callers(hit, SimpleNamespace(digests={}), 2, {}, {}, return_depth=2)

    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 1
    leaf.ret(total)
    inner = Graph("inner", ["private_unused", "private_source"])
    doubled = inner.args[1] * 2
    inner.ret(doubled)
    outer = Graph("outer", ["private_value", "private_other"])
    nested = outer.call("inner", outer.args[1], outer.args[0])
    outer.ret(nested)
    relay = Graph("relay", ["n"])
    operand = relay.call("outer", relay.args[0], 912345)
    relay.ret(relay.call("leaf", operand))
    main = Graph()
    values = (901237, 991853)
    for value in values:
        main.call("relay", value)
    main.ret(0)
    files = {"demo.hvb": module("demo") + b"".join(map(bytes, (leaf, inner, outer, relay, main)))}
    with LiveBuffer("demo.hvb", files, sdk=sdk, source="demo.hvb", probe=("leaf", total.id),
                    profile="counts", probe_stream=True, probe_caller=True, caller_depth=2,
                    probe_arithmetic=True, probe_returns=True, return_depth=2) as live:
        vm = live.vm
        ready = vm.wait("ready", timeout=30)
        assert ready["return_depth"] == vm.return_depth == 2
        first = vm.wait("probe", timeout=30)
        parent, = first["_returns"][0]
        child, = parent["children"]
        missing = dict(child)
        del missing["children"]
        mismatched = [child["nodes"][0][:-1] + ["0" * 64], *child["nodes"][1:]]
        for bad in ([missing], [child, child], [dict(child, numbers={"private_source": values[0]})],
                    [dict(child, nodes=mismatched)], [dict(child, children=[child])], [dict(child, call=99999)]):
            with raises(LiveError):
                vm._record(dict(first, hit=2, _returns=[[dict(parent, children=bad)]]))
        second = vm.wait("probe", timeout=30)
        for event, value in zip((first, second), values):
            assert "caller_returns" not in event and "caller_numbers" not in event
            group, = event["_returns"]
            parent, = group
            child, = parent["children"]
            assert child["children"] == []
            assert parent["call"] == operand.id and parent["root"] == nested.id
            assert parent["site"] == dict(file="demo.hvb", function="outer", id=nested.id + 1)
            assert child["call"] == nested.id and child["root"] == doubled.id
            assert child["site"] == dict(file="demo.hvb", function="inner", id=doubled.id + 1)
            hashes = {node[0]: node[-1] for node in child["nodes"]}
            assert hashes[doubled.id] == hashlib.sha256(str(value * 2).encode()).hexdigest()
            assert hashes[2] == hashlib.sha256(str(value).encode()).hexdigest()
            assert 1 not in hashes
            # The target probe still owns its public values. Only fingerprints
            # of helper operands may travel in the extra observation columns.
            encoded = json.dumps([group, event["_arithmetic"]])
            assert "private_" not in encoded and "__hvb_" not in encoded
            assert not re.search(rf"\b(912345|{value}|{value * 2})\b", encoded)
        assert live.wait(timeout=30)["probe_count"] == 2
        repeated = []
        with vm.consume_probes(lambda event: repeated.append(event["_returns"])):
            assert vm.rerun()["probe_count"] == 2
        assert repeated == [first["_returns"], second["_returns"]]

        # Editing only the deepest helper must refresh both the child and
        # the forwarding parent's fingerprints in the same live VM.
        edited = Graph("inner", ["private_unused", "private_source"])
        edited.ret(edited.args[1] * 3)
        revision = module("demo") + b"".join(map(bytes, (leaf, edited, outer, relay, main)))
        updated = []
        with vm.consume_probes(lambda event: updated.append(event["_returns"][0][0])):
            frame = live.push("demo.hvb", revision, timeout=30)
        assert frame["generation"] == 2 and frame["probe_count"] == len(updated) == 2
        for item, value in zip(updated, values):
            expected = hashlib.sha256(str(value * 3).encode()).hexdigest()
            assert item["nodes"][0][-1] == item["children"][0]["nodes"][0][-1] == expected

    # A two-site caller chain can still request eight levels of completed
    # calls. The recursive helper reuses a single call ID at every level.
    helper = Graph("helper", ["n"])
    n, = helper.args
    helper.branch(n > 0, lambda: helper.ret(helper.call("helper", n - 1)))
    helper.ret(n + 1)
    relay = Graph("relay", ["n"])
    relay.ret(relay.call("leaf", relay.call("helper", relay.args[0])))
    main = Graph()
    main.call("relay", 9)
    main.ret(0)
    files = {"demo.hvb": module("demo") + b"".join(map(bytes, (leaf, helper, relay, main)))}
    with LiveBuffer("demo.hvb", files, sdk=sdk, source="demo.hvb", probe=("leaf", total.id),
                    profile="counts", probe_stream=True, probe_caller=True, caller_depth=2,
                    probe_arithmetic=True, probe_returns=True, return_depth=8) as live:
        vm = live.vm
        ready = vm.wait("ready", timeout=30)
        assert ready["return_depth"] == vm.return_depth == 8 and vm.caller_depth == 2
        group, = vm.wait("probe", timeout=30)["_returns"]
        for _ in range(8):
            item, = group
            assert item["site"]["function"] == "helper"
            group = item["children"]
        assert group == []
        assert live.wait(timeout=30)["probe_count"] == 1


def streamed(files, options):
    for bad in (dict(probe_stream=1), dict(probe_stream="1"), dict(probe_stream=True, probe_hits=2)):
        with raises(ValueError):
            LiveSession("main.ny", **bad, **options)

    # The private watcher must reject a persistent log before it creates the file.
    sdk = options["sdk"]
    log = sdk / "events.jsonl"
    parent, child = socket.socketpair()
    with parent, child:
        command = [sys.executable, "-B", "-S", "-m", "hive.live", "main.ny",
                   "--events-fd", str(child.fileno())]
        env = dict(os.environ, PYTHONPATH=str(sdk / "hive.zip"), NIL_SDK=str(sdk), NIL_HIVE_PROBE_STREAM="1")
        result = subprocess.run([*command, "--events", log], cwd=sdk, env=env, pass_fds=(child.fileno(),),
                                capture_output=True, timeout=10)
        assert result.returncode == 2 and b"probe_stream" in result.stderr and not log.exists()
        for depth in ("9", "02", "2", "NaN"):
            result = subprocess.run(command, cwd=sdk, pass_fds=(child.fileno(),), capture_output=True,
                                    env=dict(env, NIL_HIVE_CALLER_DEPTH_LIMIT=depth), timeout=10)
            assert result.returncode == 2 and b"caller_depth" in result.stderr
        for flag, depth in (("1", "1"), ("0", "2"), ("true", "2")):
            invalid = dict(env, NIL_HIVE_PROBE_ARITHMETIC=flag, NIL_HIVE_CALLER_DEPTH_LIMIT=depth,
                           NIL_HIVE_PROBE_CALLER="1", NIL_HIVE_PROFILE="counts")
            result = subprocess.run(command, cwd=sdk, pass_fds=(child.fileno(),), capture_output=True,
                                    env=invalid, timeout=10)
            assert result.returncode == 2 and b"probe_arithmetic" in result.stderr
        for flag in ("1", "0", "true"):
            invalid = dict(env, NIL_HIVE_PROBE_RETURNS=flag, NIL_HIVE_CALLER_DEPTH_LIMIT="2",
                           NIL_HIVE_PROBE_CALLER="1", NIL_HIVE_PROFILE="counts")
            if flag != "1":
                invalid["NIL_HIVE_PROBE_ARITHMETIC"] = "1"
            result = subprocess.run(command, cwd=sdk, pass_fds=(child.fileno(),), capture_output=True,
                                    env=invalid, timeout=10)
            assert result.returncode == 2 and b"probe_returns" in result.stderr
        for depth in ("9", "02", "2", "NaN", "0"):
            invalid = dict(env, NIL_HIVE_RETURN_DEPTH_LIMIT=depth, NIL_HIVE_CALLER_DEPTH_LIMIT="2",
                           NIL_HIVE_PROBE_CALLER="1", NIL_HIVE_PROFILE="counts", NIL_HIVE_PROBE_ARITHMETIC="1")
            if depth != "2":
                invalid["NIL_HIVE_PROBE_RETURNS"] = "1"
            result = subprocess.run(command, cwd=sdk, pass_fds=(child.fileno(),), capture_output=True,
                                    env=invalid, timeout=10)
            assert result.returncode == 2 and b"return_depth" in result.stderr

    with LiveBuffer("main.ny", files, probe_stream=True, **options) as live:
        vm = live.vm
        ready = vm.wait("ready", timeout=30)
        assert ready["probe_stream"] is vm.probe_stream is True and vm.probe_hits == 0
        first = vm.wait("probe", timeout=30)
        assert "caller" not in first
        assert first["hit"] == 1 and vm.last is ready
        # Malformed visits fail even when no consumer is installed.
        waiting = {k: first[k] for k in ("pid", "generation", "run")}
        waiting["event"] = "waiting"
        for bad in (first, dict(first, hit=3), dict(first, hit=2, pc=first["pc"] + 1),
                    dict(first, hit=2, line=False), dict(first, hit=2, values=None),
                    dict(first, hit=2, generation=None), waiting, dict(waiting, probe_count=True),
                    dict(waiting, probe_count=2), dict(waiting, probe_count=65537)):
            with raises(LiveError):
                vm._record(bad)
        assert live.wait(timeout=30)["probe_count"] == 130
        assert vm.probe is None and vm.probes == ()
        mark = vm.checkpoint("total")
        seen = []
        with raises(TypeError), vm.consume_probes(None):
            pass
        with vm.consume_probes(lambda event: seen.append((event["hit"], event["values"]["5"]))):
            with raises(RuntimeError), vm.consume_probes(print):
                pass
            assert vm.rerun()["probe_count"] == 130
        assert seen == [(n, 260 + 2 * n) for n in range(1, 131)]
        assert vm.probe is None and vm.probes == ()

        def fail(event):
            raise ValueError("stop consuming")

        with raises(ValueError), vm.consume_probes(fail):
            vm.rerun()
        # Drain the interrupted frame, then install a fresh consumer for a line.
        assert vm.wait()["probe_count"] == 130
        seen.clear()
        with vm.consume_probes(lambda event: seen.append(event["locals"]["i"])):
            assert vm.replay(mark, source="main.ny", line=6)["probe_count"] == 130
        assert seen == list(range(130))
        assert vm.rerun(probe=None)["probe_count"] == 0
        assert vm.probe is None and vm.probes == ()


def extend(root, sdk):
    # Run the shipped example in a fresh interpreter so both the editor and
    # the live watcher must use the flat SDK's archive, even in a checkout.
    sample = ROOT / "hive/samples/host/extend.py"
    launch = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
              "runpy.run_path(sys.argv.pop(1), run_name='__main__')")
    done = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", launch, sdk / "hive.zip", sample],
        cwd=root, env=dict(os.environ, NIL_SDK=str(sdk)), capture_output=True,
        text=True, timeout=45,
    )
    assert done.returncode == 0, done.stderr
    rows = [json.loads(line) for line in done.stdout.splitlines()]
    assert len(rows) == 3 and len({row["pid"] for row in rows}) == 1, rows
    assert [(row["generation"], row["run"]) for row in rows] == [(1, 1), (2, 1), (2, 2)], rows
    assert [row["host_total"] for row in rows] == [0, 6, 13], rows
    assert [row["result"] for row in rows] == [6, 13, 21], rows
    assert [row["return_input"] for row in rows] == [5, 12, 12], rows
    receipt = {"preserved": 1, "added": [{"name": "accumulator::visits", "type": "i64"}]}
    assert [row["state"] for row in rows] == [None, receipt, receipt], rows


def arguments(root, sdk):
    entry = root / "args.ny"
    entry.write_text("""import nil.std.system
fn main() -> i32
    let count = nil::std::system::arg_count()
    println(count)
    if count > 0 then
        println(nil::std::system::arg(0))
    end if
    return 0
end fn
""")
    output = root / "out"
    with output.open("wb") as out, LiveSession(entry, cwd=root, sdk=sdk,
                                               args=["base"], stdout=out) as vm:
        vm.wait()
        payload = 'café 🏔 " $() ;\n\\'.encode()
        vm.rerun(args=[payload, ""])
        vm.rerun()
        vm.rerun(args=[""])
        vm.rerun(args=[])
        vm.rerun(args=[b"Z" * 65535])
        vm.rerun(args=[b"\xff"])
        entry.write_text(entry.read_text().replace("return 0", "return 4"))
        assert vm.wait()["exitCode"] == 4
        assert vm.rerun(args=[])["exitCode"] == 4
    assert output.read_bytes() == (b"1\nbase\n" + (b"2\n" + payload + b"\n") * 2 +
                                   b"1\n\n0\n1\n" + b"Z" * 65535 + b"\n1\n\xff\n1\n\xff\n0\n")


def languages(root, sdk):
    app = root / "interop"
    shutil.copytree(ROOT / "hive/samples/interop", app)

    @fn(public=True)
    def relay(raw: "i64") -> "i64":
        return raw * 2

    leaf = app / "hive_leaf.hvb"
    leaf.write_bytes(unit(module("hive_leaf"), relay))
    with LiveSession("main.hvb", cwd=app, sdk=sdk, stdout=subprocess.DEVNULL) as vm:
        first = vm.wait()
        for path in ("ny_first.ny", "mx_first.matrix", "ny_second.ny", "mx_second.matrix"):
            frame = vm.rerun(source=path, line=6)
            assert frame["pid"] == first["pid"] and vm.generation == 1
            assert vm.probe["source"] == str(app / path) and vm.probe["locals"]["raw"] == 7
        vm.rerun(source=leaf, probe=("relay", 4))
        assert vm.probe["values"]["3"] == 14 and vm.run == 6

    with LiveSession("main.hvb", cwd=app, sdk=sdk, stdout=subprocess.DEVNULL,
                     profile="counts", probe_stream=True, probe_caller=True, caller_depth=8,
                     probe_arithmetic=True, probe_returns=True) as vm:
        vm.wait()
        seen = []
        # Both relay chains start in a tree-form function without graph IDs.
        with vm.consume_probes(lambda event: seen.append(event["caller"])):
            for path, caller in (("ny_first.ny", None),
                                 ("mx_first.matrix", {"file": "ny_first.ny", "line": 6}),
                                 ("ny_second.ny", {"file": "mx_second.matrix", "line": 6})):
                seen.clear()
                assert vm.rerun(source=path, line=6)["probe_count"] == 2
                assert seen == [caller, caller], seen
        # The tree-form Hivemind relay between the Matrix modules has no
        # graph call ID. Never jump that gap to a different Ny caller.
        seen.clear()
        with vm.consume_probes(seen.append):
            assert vm.rerun(source=leaf, probe=("relay", 4))["probe_count"] == 2
        for event in seen:
            assert event["caller"] == {"file": "ny_second.ny", "line": 6}
            assert event["ancestors"] == [{"file": "mx_second.matrix", "line": 6}]
            assert event["_arithmetic"] == [[]] and "caller_numbers" not in event
            assert event["_returns"] == [[]] and "caller_returns" not in event
            assert "_ancestor_inputs" not in event

    @fn
    def main():
        show(reload_run())
        return 0

    for filename, source in (
        ("index.hvb", unit(main)),
        ("index.ny", b"fn main() -> i32\n    println(hotreload.run())\n    return 0\nend fn\n"),
        ("index.matrix", b"book index\nmain returns number begin paragraph\n"
                         b"    say hotreload.run with nothing\n    give 0\nend paragraph\n"),
    ):
        entry = app / filename
        entry.write_bytes(source)
        output = app / "index.out"
        with output.open("wb") as out, LiveSession(entry, cwd=app, sdk=sdk, stdout=out) as vm:
            vm.wait()
            vm.rerun()
            vm.rerun()
        assert output.read_bytes() == b"1\n2\n3\n", filename
        entry.unlink()

    # A cooperative rerun retains the suspended caller's counters, active
    # ownership scopes and fault handlers, even though code did not change.
    entry = app / "loop.hvb"
    entry.write_bytes(cooperative())
    with LiveSession(entry, cwd=app, sdk=sdk, probe=("add", 4), stdout=subprocess.DEVNULL) as vm:
        vm.wait()
        for i in range(2, 11):
            assert vm.rerun()["run"] == i
            assert vm.probe["values"]["3"] == 40 + i
        entry.write_bytes(cooperative(50))
        assert vm.wait()["run"] == 1 and vm.probe["values"]["3"] == 61

    # A wider literal moves the caller's byte offset. Keep its graph identity.
    with LiveSession(entry, cwd=app, sdk=sdk, probe=("add", 4), stdout=subprocess.DEVNULL,
                     profile="counts", probe_stream=True, probe_caller=True) as vm:
        seen = []
        with vm.consume_probes(lambda event: seen.append(event["caller"])):
            assert vm.wait()["probe_count"] == 1
            entry.write_bytes(cooperative(333))
            assert vm.wait()["generation"] == 2
            assert vm.rerun()["probe_count"] == 1
        assert seen == [{"file": "loop.hvb", "function": "main", "id": 22}] * 3, seen


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "interpreter", "assembler"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--llvm")
    tools = {k: v.resolve(strict=True) for k, v in vars(parser.parse_args()).items() if k != "llvm"}
    framing()
    with tempfile.TemporaryDirectory(prefix="rerun ") as directory:
        root = Path(directory).resolve(strict=True)
        sdk = root / "flat SDK"
        sdk.mkdir()
        for name, path in tools.items():
            (sdk / ("nil" + name)).symlink_to(path)
        (sdk / "nilstd").symlink_to(ROOT / "nilstd/src", target_is_directory=True)
        write_hive_zip(ROOT, sdk / "hive.zip")
        ordinary(root, sdk, tools)
        repeated(sdk)
        nested_callers(sdk)
        arithmetic(sdk)
        completed_calls(sdk)
        nested_returns(sdk)
        extend(root, sdk)
        languages(root, sdk)
        arguments(root, sdk)


if __name__ == "__main__":
    main()
